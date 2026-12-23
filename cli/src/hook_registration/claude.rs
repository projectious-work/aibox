//! The Claude Code hook file.

use crate::hook_registration::scripts::COMPLIANCE_SCRIPT_REL;
use crate::hook_registration::scripts::MANAGED_MARKER;
use crate::hook_registration::scripts::ProcesskitHooks;
use crate::hook_registration::scripts::ROUTE_GUARD_SCRIPT_REL;
use crate::hook_registration::scripts::claude_cmd;
use anyhow::Context;
use anyhow::Result;
use std::fs;
use std::path::Path;

// ---------------------------------------------------------------------------
// Helpers — build managed hook entries as serde_json Values
// ---------------------------------------------------------------------------

/// Build one processkit-managed hook entry for the Claude settings array.
///
/// Shape:
/// ```json
/// {
///   "_processkit_managed": true,
///   "matcher": "<matcher>",
///   "hooks": [{"type": "command", "command": "<cmd>"}]
/// }
/// ```
fn claude_hook_entry(matcher: &str, command: &str) -> serde_json::Value {
    serde_json::json!({
        MANAGED_MARKER: true,
        "matcher": matcher,
        "hooks": [{"type": "command", "command": command}]
    })
}

fn attention_hook_entry(matcher: &str, command: &str) -> serde_json::Value {
    serde_json::json!({
        "_aibox_attention_managed": true,
        "matcher": matcher,
        "hooks": [{"type": "command", "command": command}]
    })
}

// ---------------------------------------------------------------------------
// Writer 1: Claude Code .claude/settings.json
// ---------------------------------------------------------------------------

/// Merge processkit hook entries into `.claude/settings.json`.
///
/// Non-destructive merge strategy:
/// 1. Read existing file (if any).
/// 2. For each hook event key (`SessionStart`, `UserPromptSubmit`,
///    `PreToolUse`), retain array entries that do **not** have the
///    `_processkit_managed` marker — these are user-added and must be
///    preserved.
/// 3. Append the current aibox attention entries and, when
///    the processkit-managed entries `pk` selects.
/// 4. Drop managed event arrays left empty (harness-only mode has no
///    processkit `PreToolUse` entry).
/// 5. Write back with stable formatting.
pub(super) fn write_claude_settings_hooks(path: &Path, pk: ProcesskitHooks) -> Result<()> {
    // Load or create the top-level settings object.
    let mut top: serde_json::Map<String, serde_json::Value> = if path.is_file() {
        let body = fs::read_to_string(path)
            .with_context(|| format!("failed to read {}", path.display()))?;
        if body.trim().is_empty() {
            serde_json::Map::new()
        } else {
            serde_json::from_str(&body)
                .with_context(|| format!("failed to parse existing JSON at {}", path.display()))?
        }
    } else {
        serde_json::Map::new()
    };

    // Get-or-create the "hooks" object.
    let hooks_val = top
        .entry("hooks".to_string())
        .or_insert_with(|| serde_json::Value::Object(serde_json::Map::new()));
    let hooks = hooks_val
        .as_object_mut()
        .ok_or_else(|| anyhow::anyhow!("`hooks` in {} is not a JSON object", path.display()))?;

    // For each event key, strip managed entries then append the current ones.
    let event_keys = [
        "SessionStart",
        "UserPromptSubmit",
        "PreToolUse",
        "Notification",
        "PermissionRequest",
        "Stop",
        "StopFailure",
    ];
    for key in event_keys {
        let arr_val = hooks
            .entry(key.to_string())
            .or_insert_with(|| serde_json::Value::Array(vec![]));
        let arr = arr_val.as_array_mut().ok_or_else(|| {
            anyhow::anyhow!("`hooks.{key}` in {} is not a JSON array", path.display())
        })?;
        // Remove all previously-managed entries.
        arr.retain(|entry| {
            let processkit = entry
                .get(MANAGED_MARKER)
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let attention = entry
                .get("_aibox_attention_managed")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            !(processkit || attention)
        });
    }

    // Now append the processkit-managed entries for each event.
    let compliance_cmd = claude_cmd(COMPLIANCE_SCRIPT_REL);
    let route_guard_cmd = claude_cmd(ROUTE_GUARD_SCRIPT_REL);

    // SessionStart — emit compliance contract on session start/resume.
    {
        let arr = hooks["SessionStart"].as_array_mut().unwrap();
        if pk.compliance {
            arr.push(claude_hook_entry("", &compliance_cmd));
        }
        arr.push(attention_hook_entry(
            "",
            "aibox-agent-signal idle --harness claude --hook-input",
        ));
    }

    // UserPromptSubmit — inject compliance contract into every turn.
    {
        let arr = hooks["UserPromptSubmit"].as_array_mut().unwrap();
        if pk.compliance {
            arr.push(claude_hook_entry("", &compliance_cmd));
        }
        arr.push(attention_hook_entry(
            "",
            "aibox-agent-signal working --harness claude --hook-input",
        ));
    }

    // PreToolUse — gate writes under context/ until contract acknowledged.
    if pk.route_guard {
        let arr = hooks["PreToolUse"].as_array_mut().unwrap();
        arr.push(claude_hook_entry(
            "Write|Edit|MultiEdit|create_workitem|transition_workitem|record_decision|\
             link_entities|open_discussion|create_artifact|log_event|create_note",
            &route_guard_cmd,
        ));
    }

    // Claude's documented lifecycle hooks provide reliable attention signals:
    // PermissionRequest means the user must answer; Stop/StopFailure mark the
    // terminal outcome. Notification is restricted below to actionable kinds.
    hooks["PermissionRequest"]
        .as_array_mut()
        .unwrap()
        .push(attention_hook_entry(
            "",
            "aibox-agent-signal question --harness claude --hook-input",
        ));
    // Notification is filtered to user-actionable notification types.  The
    // matcher excludes informational/auth notifications while covering final
    // response prompts and elicitation dialogs that do not always surface as
    // PermissionRequest.
    hooks["Notification"]
        .as_array_mut()
        .unwrap()
        .push(attention_hook_entry(
            "permission_prompt|idle_prompt|elicitation_dialog",
            "aibox-agent-signal question --harness claude --hook-input",
        ));
    hooks["Stop"]
        .as_array_mut()
        .unwrap()
        .push(attention_hook_entry(
            "",
            "aibox-agent-signal done --harness claude --hook-input",
        ));
    hooks["StopFailure"]
        .as_array_mut()
        .unwrap()
        .push(attention_hook_entry(
            "",
            "aibox-agent-signal error --harness claude --hook-input",
        ));

    // An event left with no entries carries nothing; harness-only mode has no
    // processkit PreToolUse gate, so do not leave an empty array behind.
    for key in event_keys {
        if hooks
            .get(key)
            .and_then(|value| value.as_array())
            .is_some_and(|arr| arr.is_empty())
        {
            hooks.remove(key);
        }
    }

    // Ensure parent dir exists.
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create directory {}", parent.display()))?;
    }

    let formatted =
        serde_json::to_string_pretty(&top).context("failed to serialize settings JSON")?;
    fs::write(path, formatted).with_context(|| format!("failed to write {}", path.display()))?;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    // -----------------------------------------------------------------------
    // Test 1: Claude Code hooks file is written with correct structure
    // -----------------------------------------------------------------------
    #[test]
    fn test_claude_hooks_written_correctly() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".claude/settings.json");

        write_claude_settings_hooks(&path, ProcesskitHooks::ALL).expect("write should succeed");

        assert!(path.is_file(), "settings.json should exist");
        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();

        let hooks = parsed["hooks"]
            .as_object()
            .expect("hooks must be an object");

        // SessionStart entry present and contains emit_compliance_contract.py
        let ss = hooks["SessionStart"]
            .as_array()
            .expect("SessionStart is array");
        assert!(!ss.is_empty(), "SessionStart must have at least one entry");
        let ss_cmd = ss[0]["hooks"][0]["command"]
            .as_str()
            .expect("command string");
        assert!(
            ss_cmd.contains("emit_compliance_contract.py"),
            "SessionStart command should call emit_compliance_contract.py"
        );
        assert!(
            ss_cmd.contains("$CLAUDE_PROJECT_DIR"),
            "Claude hook command must anchor to $CLAUDE_PROJECT_DIR so it works \
             when Claude Code is launched from a subdirectory (got: {ss_cmd})"
        );
        assert_eq!(
            ss[0][MANAGED_MARKER].as_bool(),
            Some(true),
            "SessionStart entry must carry managed marker"
        );

        // UserPromptSubmit
        let ups = hooks["UserPromptSubmit"]
            .as_array()
            .expect("UserPromptSubmit is array");
        assert!(!ups.is_empty());
        let ups_cmd = ups[0]["hooks"][0]["command"].as_str().unwrap();
        assert!(ups_cmd.contains("emit_compliance_contract.py"));

        // PreToolUse
        let ptu = hooks["PreToolUse"].as_array().expect("PreToolUse is array");
        assert!(!ptu.is_empty());
        let ptu_cmd = ptu[0]["hooks"][0]["command"].as_str().unwrap();
        assert!(
            ptu_cmd.contains("check_route_task_called.py"),
            "PreToolUse command should call check_route_task_called.py"
        );
        let matcher = ptu[0]["matcher"].as_str().unwrap();
        assert!(matcher.contains("Write"), "matcher should include Write");
        assert!(matcher.contains("Edit"), "matcher should include Edit");

        assert!(hooks["PermissionRequest"].to_string().contains("question"));
        assert!(hooks["Notification"].to_string().contains("idle_prompt"));
        assert!(hooks["Stop"].to_string().contains(" done "));
        assert!(hooks["StopFailure"].to_string().contains(" error "));
    }

    // -----------------------------------------------------------------------
    // Test 2: Existing user hook entries are preserved during merge
    // -----------------------------------------------------------------------
    #[test]
    fn test_user_hooks_preserved_during_merge() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".claude/settings.json");

        // Pre-populate with a user-added hook (no managed marker).
        let initial = serde_json::json!({
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": "echo hello"}]
                    }
                ]
            },
            "model": "claude-opus-4-5"
        });
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, serde_json::to_string_pretty(&initial).unwrap()).unwrap();

        // Run the hook writer.
        write_claude_settings_hooks(&path, ProcesskitHooks::ALL).expect("write should succeed");

        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();

        // The user-added "model" key at the top level must be preserved.
        assert_eq!(
            parsed["model"].as_str(),
            Some("claude-opus-4-5"),
            "top-level user key 'model' must survive the merge"
        );

        // The user-added PreToolUse entry (no managed marker) must survive.
        let ptu = parsed["hooks"]["PreToolUse"]
            .as_array()
            .expect("PreToolUse is array");
        let user_entry = ptu
            .iter()
            .find(|e| e["matcher"].as_str() == Some("Bash") && e.get(MANAGED_MARKER).is_none());
        assert!(
            user_entry.is_some(),
            "user-added PreToolUse Bash entry must be preserved"
        );

        // processkit-managed entry must also be present.
        let managed_entry = ptu
            .iter()
            .find(|e| e[MANAGED_MARKER].as_bool() == Some(true));
        assert!(
            managed_entry.is_some(),
            "processkit-managed PreToolUse entry must be present after merge"
        );
    }

    // -----------------------------------------------------------------------
    // Test 5: Re-running the writer is idempotent (managed entries not duplicated)
    // -----------------------------------------------------------------------
    #[test]
    fn test_idempotent_merge() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".claude/settings.json");

        write_claude_settings_hooks(&path, ProcesskitHooks::ALL).unwrap();
        write_claude_settings_hooks(&path, ProcesskitHooks::ALL).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();

        // Each event key should have exactly one managed entry (not duplicated).
        for event in ["SessionStart", "UserPromptSubmit", "PreToolUse"] {
            let arr = parsed["hooks"][event].as_array().unwrap();
            let managed_count = arr
                .iter()
                .filter(|e| e[MANAGED_MARKER].as_bool() == Some(true))
                .count();
            assert_eq!(
                managed_count, 1,
                "{event}: expected exactly 1 managed entry after two runs, got {managed_count}"
            );
        }
    }
}
