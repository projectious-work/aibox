//! The Cursor hook file.

use crate::hook_registration::scripts::AIBOX_SIGNAL_MANAGED_MARKER;
use crate::hook_registration::scripts::CURSOR_MANAGED_MARKER;
use crate::hook_registration::scripts::ProcesskitHooks;
use crate::hook_registration::scripts::ROUTE_GUARD_SCRIPT_REL;
use crate::hook_registration::scripts::gitroot_cmd;
use anyhow::Context;
use anyhow::Result;
use std::fs;
use std::path::Path;

// ---------------------------------------------------------------------------
// Writer 4: Cursor .cursor/hooks.json
// ---------------------------------------------------------------------------

/// Merge processkit enforcement hooks into `.cursor/hooks.json`.
///
/// Cursor uses camelCase event names and a flat list of hook objects per event.
/// Each entry has `command`, `description`, and `alwaysApprove` fields.
/// Setting `alwaysApprove: false` means Cursor blocks the action when the
/// hook exits with code 2.
///
/// Hooks written:
///
/// 1. **preToolUse** — runs `check_route_task_called.py` for Write/Edit/MultiEdit
///    tool calls against files under `context/`. Exit code 2 blocks the tool.
///
/// 2. **beforeMCPExecution** — runs `check_route_task_called.py` before any
///    processkit MCP server call. Exit code 2 blocks the MCP execution.
///
/// **sessionStart is intentionally omitted** — Cursor has a known platform bug
/// (CUR-BUG-001) where sessionStart hook output does not reach the agent
/// window. The compliance contract cannot be injected via sessionStart on
/// Cursor until this bug is fixed upstream.
///
/// Non-destructive merge:
/// - Entries whose `command` contains `processkit/skill-gate/scripts/` are
///   managed; they are removed and replaced on every sync.
/// - All other entries (user-added) are preserved in their original positions.
/// - Without `pk.route_guard` no processkit entry is added; an event that
///   held only managed entries is removed rather than left empty.
pub(super) fn write_cursor_hooks_json(path: &Path, pk: ProcesskitHooks) -> Result<()> {
    // The managed entries to write. Cursor has no documented project-root
    // env var, so we anchor to the git repo root at hook invocation time.
    let route_guard_cmd = gitroot_cmd(ROUTE_GUARD_SCRIPT_REL);
    let pre_tool_use_entry = serde_json::json!({
        "command": route_guard_cmd,
        "description": "processkit: block context/ writes without route_task",
        "alwaysApprove": false
    });
    let before_mcp_entry = serde_json::json!({
        "command": route_guard_cmd,
        "description": "processkit: gate MCP execution",
        "alwaysApprove": false
    });

    // Read existing file (if any). Work at the raw serde_json::Value level
    // so unknown top-level keys and unknown event names are preserved.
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

    // Merge one event's array: strip managed entries, append new managed entry.
    let merge = |hooks: &mut serde_json::Map<String, serde_json::Value>,
                 event: &str,
                 entry: Option<&serde_json::Value>|
     -> Result<()> {
        let Some(existing) = hooks.get(event).and_then(|v| v.as_array()).cloned() else {
            if let Some(entry) = entry {
                hooks.insert(
                    event.to_string(),
                    serde_json::Value::Array(vec![entry.clone()]),
                );
            }
            return Ok(());
        };
        // Keep non-managed (user-added) entries.
        let mut kept: Vec<serde_json::Value> = existing
            .into_iter()
            .filter(|v| {
                let cmd = v.get("command").and_then(|c| c.as_str()).unwrap_or("");
                !cmd.contains(CURSOR_MANAGED_MARKER) && !cmd.contains(AIBOX_SIGNAL_MANAGED_MARKER)
            })
            .collect();
        if let Some(entry) = entry {
            kept.push(entry.clone());
        }
        if kept.is_empty() {
            hooks.remove(event);
        } else {
            hooks.insert(event.to_string(), serde_json::Value::Array(kept));
        }
        Ok(())
    };

    merge(
        hooks,
        "preToolUse",
        pk.route_guard.then_some(&pre_tool_use_entry),
    )?;
    merge(
        hooks,
        "beforeMCPExecution",
        pk.route_guard.then_some(&before_mcp_entry),
    )?;
    merge(
        hooks,
        "beforeSubmitPrompt",
        Some(&serde_json::json!({
            "command": "aibox-agent-signal working --harness cursor --hook-input",
            "description": "aibox: mark Cursor agent working",
            "alwaysApprove": true
        })),
    )?;
    merge(
        hooks,
        "stop",
        Some(&serde_json::json!({
            "command": "aibox-agent-signal done --harness cursor --hook-input",
            "description": "aibox: mark Cursor agent done",
            "alwaysApprove": true
        })),
    )?;

    // Ensure parent directory exists.
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create directory {}", parent.display()))?;
    }

    let formatted =
        serde_json::to_string_pretty(&top).context("failed to serialize Cursor hooks JSON")?;
    fs::write(path, formatted).with_context(|| format!("failed to write {}", path.display()))?;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    // -----------------------------------------------------------------------
    // Cursor tests
    // -----------------------------------------------------------------------

    #[test]
    fn test_cursor_hooks_written_correctly_fresh() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".cursor/hooks.json");

        write_cursor_hooks_json(&path, ProcesskitHooks::ALL).expect("write should succeed");

        assert!(path.is_file(), ".cursor/hooks.json should exist");
        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();

        let hooks = parsed["hooks"].as_object().expect("hooks must be object");

        // preToolUse entry — camelCase, gate script, alwaysApprove: false.
        let pre_tool = hooks["preToolUse"].as_array().expect("preToolUse is array");
        assert_eq!(pre_tool.len(), 1, "one preToolUse entry on fresh write");
        assert_eq!(
            pre_tool[0]["command"].as_str().unwrap(),
            gitroot_cmd(ROUTE_GUARD_SCRIPT_REL),
            "preToolUse command must be the gate script"
        );
        assert_eq!(
            pre_tool[0]["description"].as_str().unwrap(),
            "processkit: block context/ writes without route_task"
        );
        assert!(
            !pre_tool[0]["alwaysApprove"].as_bool().unwrap(),
            "alwaysApprove must be false so exit code 2 blocks the tool"
        );

        // beforeMCPExecution entry.
        let before_mcp = hooks["beforeMCPExecution"]
            .as_array()
            .expect("beforeMCPExecution is array");
        assert_eq!(
            before_mcp.len(),
            1,
            "one beforeMCPExecution entry on fresh write"
        );
        assert_eq!(
            before_mcp[0]["command"].as_str().unwrap(),
            gitroot_cmd(ROUTE_GUARD_SCRIPT_REL)
        );
        assert_eq!(
            before_mcp[0]["description"].as_str().unwrap(),
            "processkit: gate MCP execution"
        );
        assert!(!before_mcp[0]["alwaysApprove"].as_bool().unwrap());

        // sessionStart must NOT be written (Cursor bug CUR-BUG-001).
        assert!(
            hooks.get("sessionStart").is_none(),
            "sessionStart must not be wired for Cursor (known bug)"
        );
        assert!(hooks["beforeSubmitPrompt"].to_string().contains("working"));
        assert!(hooks["stop"].to_string().contains("done"));
    }

    #[test]
    fn test_cursor_hooks_idempotent() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".cursor/hooks.json");

        write_cursor_hooks_json(&path, ProcesskitHooks::ALL).unwrap();
        let first = fs::read_to_string(&path).unwrap();

        write_cursor_hooks_json(&path, ProcesskitHooks::ALL).unwrap();
        let second = fs::read_to_string(&path).unwrap();

        assert_eq!(first, second, "write_cursor_hooks_json must be idempotent");
    }

    #[test]
    fn test_cursor_hooks_preserves_user_entries() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".cursor/hooks.json");

        // Pre-populate with a user-added preToolUse entry and a custom event.
        let existing = serde_json::json!({
            "hooks": {
                "preToolUse": [
                    {
                        "command": "python3 my-team-scripts/custom-check.py",
                        "description": "our custom check",
                        "alwaysApprove": false
                    }
                ],
                "onError": [
                    {
                        "command": "python3 notify-team.py",
                        "description": "team notification",
                        "alwaysApprove": true
                    }
                ]
            }
        });
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, serde_json::to_string_pretty(&existing).unwrap()).unwrap();

        write_cursor_hooks_json(&path, ProcesskitHooks::ALL).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let hooks = parsed["hooks"].as_object().unwrap();

        // preToolUse: user entry preserved first, managed entry appended.
        let pre_tool = hooks["preToolUse"].as_array().unwrap();
        assert_eq!(pre_tool.len(), 2, "user entry + managed entry");
        assert_eq!(
            pre_tool[0]["command"].as_str().unwrap(),
            "python3 my-team-scripts/custom-check.py",
            "user entry must be preserved first"
        );
        assert_eq!(
            pre_tool[1]["command"].as_str().unwrap(),
            gitroot_cmd(ROUTE_GUARD_SCRIPT_REL),
            "managed entry appended after user entry"
        );

        // onError (user-added custom event) must be preserved untouched.
        assert!(
            hooks.contains_key("onError"),
            "user-added onError event must be preserved"
        );
        let on_error = hooks["onError"].as_array().unwrap();
        assert_eq!(on_error.len(), 1);
        assert_eq!(
            on_error[0]["command"].as_str().unwrap(),
            "python3 notify-team.py"
        );
    }

    #[test]
    fn test_cursor_hooks_replaces_stale_managed_entries() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".cursor/hooks.json");

        // Simulate a stale managed entry (same marker path, old description).
        let existing = serde_json::json!({
            "hooks": {
                "preToolUse": [
                    {
                        "command": "python3 context/skills/processkit/skill-gate/scripts/check_route_task_called.py",
                        "description": "old description that should be replaced",
                        "alwaysApprove": true
                    }
                ]
            }
        });
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, serde_json::to_string_pretty(&existing).unwrap()).unwrap();

        write_cursor_hooks_json(&path, ProcesskitHooks::ALL).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let pre_tool = parsed["hooks"]["preToolUse"].as_array().unwrap();

        // Stale entry removed; fresh entry written. No duplication.
        assert_eq!(
            pre_tool.len(),
            1,
            "stale managed entry replaced, not accumulated"
        );
        assert_eq!(
            pre_tool[0]["description"].as_str().unwrap(),
            "processkit: block context/ writes without route_task",
            "fresh description present"
        );
        assert!(
            !pre_tool[0]["alwaysApprove"].as_bool().unwrap(),
            "alwaysApprove reset to false"
        );
    }

    #[test]
    fn test_cursor_creates_directory_if_missing() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".cursor/hooks.json");

        assert!(!dir.path().join(".cursor").exists());
        write_cursor_hooks_json(&path, ProcesskitHooks::ALL).unwrap();
        assert!(
            path.exists(),
            ".cursor/hooks.json created even if .cursor/ was absent"
        );
    }
}
