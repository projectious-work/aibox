//! The Codex hook and notify files.

use crate::hook_registration::scripts::AIBOX_SIGNAL_MANAGED_MARKER;
use crate::hook_registration::scripts::COMPLIANCE_SCRIPT_REL;
use crate::hook_registration::scripts::ProcesskitHooks;
use crate::hook_registration::scripts::ROUTE_GUARD_SCRIPT_REL;
use crate::hook_registration::scripts::gitroot_cmd;
use anyhow::Context;
use anyhow::Result;
use std::fs;
use std::path::Path;

// ---------------------------------------------------------------------------
// Writer 2: Codex CLI .codex/hooks.json
// ---------------------------------------------------------------------------

/// Merge processkit hook entries into `.codex/hooks.json`.
///
/// Codex hooks use case-sensitive event names containing matcher-group
/// arrays, whose `hooks` arrays contain command handlers. We overwrite the
/// aibox/processkit-managed events and preserve unrelated event keys.
///
/// The exclusively managed event keys (`SessionStart`, `UserPromptSubmit`,
/// `PreToolUse`, and lifecycle signals) are overwritten. `PostToolUse` is
/// merged because users commonly attach their own post-tool handlers there;
/// unknown sibling keys inside `hooks` are preserved.
///
/// Without the matching processkit hook in `pk`, an exclusively managed
/// event carries only the aibox attention signal, which replaces any processkit skill-gate
/// command an earlier run wrote there.
pub(super) fn write_codex_hooks_json(path: &Path, pk: ProcesskitHooks) -> Result<()> {
    // Load or create the top-level object.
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

    let hooks_val = top
        .entry("hooks".to_string())
        .or_insert_with(|| serde_json::Value::Object(serde_json::Map::new()));
    let hooks = hooks_val
        .as_object_mut()
        .ok_or_else(|| anyhow::anyhow!("`hooks` in {} is not a JSON object", path.display()))?;

    let command_hook = |command: String| {
        serde_json::json!([{
            "hooks": [{"type": "command", "command": command}]
        }])
    };
    let merge_attention_hook = |hooks: &mut serde_json::Map<String, serde_json::Value>,
                                event: &str,
                                command: &str|
     -> Result<()> {
        let groups = hooks
            .entry(event.to_string())
            .or_insert_with(|| serde_json::Value::Array(Vec::new()))
            .as_array_mut()
            .ok_or_else(|| {
                anyhow::anyhow!("`hooks.{event}` in {} is not an array", path.display())
            })?;
        groups.retain(|group| {
            !group
                .get("hooks")
                .and_then(|value| value.as_array())
                .is_some_and(|handlers| {
                    handlers.iter().any(|handler| {
                        handler
                            .get("command")
                            .and_then(|value| value.as_str())
                            .is_some_and(|value| value.contains(AIBOX_SIGNAL_MANAGED_MARKER))
                    })
                })
        });
        groups.push(serde_json::json!({
            "hooks": [{"type": "command", "command": command}]
        }));
        Ok(())
    };

    // Remove the obsolete pre-0.147 flat keys when migrating a generated file.
    for legacy_key in [
        "session_start",
        "user_prompt_submit",
        "pre_tool_use",
        "permission_request",
        "stopped",
        "session_end",
    ] {
        hooks.remove(legacy_key);
    }

    // Overwrite the managed event keys. Codex has no documented project-root
    // env var, so we anchor to the git repo root at hook invocation time.
    let with_processkit = |signal: &str, script_rel: &str| {
        if pk.registers(script_rel) {
            format!("{signal}; {}", gitroot_cmd(script_rel))
        } else {
            signal.to_string()
        }
    };
    hooks.insert(
        "SessionStart".to_string(),
        command_hook(with_processkit(
            "aibox-agent-signal idle --harness codex --hook-input >/dev/null 2>&1 || true",
            COMPLIANCE_SCRIPT_REL,
        )),
    );
    hooks.insert(
        "UserPromptSubmit".to_string(),
        command_hook(with_processkit(
            "aibox-agent-signal working --harness codex --hook-input >/dev/null 2>&1 || true",
            COMPLIANCE_SCRIPT_REL,
        )),
    );
    // A permission approval resumes the existing turn rather than submitting
    // a new user prompt, so UserPromptSubmit does not reliably clear the
    // question state. Signal working on both sides of tool execution: the
    // pre-tool event clears it as soon as Codex resumes after approval, while
    // PostToolUse is a fallback for hook/approval orderings where the
    // PermissionRequest event is emitted after PreToolUse.
    hooks.insert(
        "PreToolUse".to_string(),
        command_hook(with_processkit(
            "aibox-agent-signal working --harness codex --hook-input >/dev/null 2>&1 || true",
            ROUTE_GUARD_SCRIPT_REL,
        )),
    );
    merge_attention_hook(
        hooks,
        "PostToolUse",
        "aibox-agent-signal working --harness codex --hook-input >/dev/null 2>&1 || true",
    )?;
    hooks.insert(
        "PermissionRequest".to_string(),
        command_hook("aibox-agent-signal question --harness codex --hook-input".to_string()),
    );
    merge_attention_hook(
        hooks,
        "Stop",
        "aibox-agent-signal done --harness codex --hook-input >/dev/null 2>&1 || true",
    )?;
    hooks.insert(
        "SessionEnd".to_string(),
        command_hook("aibox-agent-signal idle --harness codex --hook-input".to_string()),
    );

    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create directory {}", parent.display()))?;
    }

    let formatted = serde_json::to_string_pretty(&top).context("failed to serialize hooks JSON")?;
    fs::write(path, formatted).with_context(|| format!("failed to write {}", path.display()))?;

    Ok(())
}

/// Remove the aibox-managed legacy `notify` callback from project config.
/// Codex ignores notification keys at project scope; completion is now
/// delivered by the project-local `Stop` lifecycle hook instead.
pub(super) fn remove_managed_codex_notify_config(path: &Path) -> Result<()> {
    use toml_edit::DocumentMut;

    if !path.is_file() {
        return Ok(());
    }

    let mut doc: DocumentMut = if path.is_file() {
        let body = fs::read_to_string(path)
            .with_context(|| format!("failed to read {}", path.display()))?;
        body.parse()
            .with_context(|| format!("failed to parse existing TOML at {}", path.display()))?
    } else {
        DocumentMut::new()
    };

    let existing = match doc.get("notify") {
        None => return Ok(()),
        Some(item) => item
            .as_array()
            .ok_or_else(|| anyhow::anyhow!("`notify` in {} is not an array", path.display()))?
            .iter()
            .map(|value| {
                value.as_str().map(str::to_string).ok_or_else(|| {
                    anyhow::anyhow!("`notify` in {} must contain only strings", path.display())
                })
            })
            .collect::<Result<Vec<_>>>()?,
    };

    if existing.first().map(String::as_str) != Some("aibox-codex-notify") {
        return Ok(());
    }

    if existing.get(1).map(String::as_str) == Some("--delegate-json") {
        let delegated = existing.get(2).ok_or_else(|| {
            anyhow::anyhow!(
                "managed `notify` in {} has no delegate payload",
                path.display()
            )
        })?;
        let command: Vec<String> = serde_json::from_str(delegated)
            .context("failed to restore delegated Codex notify command")?;
        let mut array = toml_edit::Array::new();
        for part in command {
            array.push(part);
        }
        doc["notify"] = toml_edit::value(array);
    } else {
        doc.remove("notify");
    }

    fs::write(path, doc.to_string())
        .with_context(|| format!("failed to write {}", path.display()))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    // -----------------------------------------------------------------------
    // Test 3: Codex hooks file has correct structure
    // -----------------------------------------------------------------------
    #[test]
    fn test_codex_hooks_written_correctly() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".codex/hooks.json");

        write_codex_hooks_json(&path, ProcesskitHooks::ALL).expect("write should succeed");

        assert!(path.is_file());
        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();

        let hooks = parsed["hooks"].as_object().expect("hooks is object");
        let command = |event: &str| hooks[event][0]["hooks"][0]["command"].as_str().unwrap();
        let ss = command("SessionStart");
        assert!(ss.contains("emit_compliance_contract.py"));
        assert!(ss.contains("aibox-agent-signal idle --harness codex"));
        assert!(ss.contains("--hook-input"));
        assert!(
            ss.contains("git rev-parse"),
            "Codex hook command must anchor to git repo root so it works when \
             Codex CLI is launched from a subdirectory (got: {ss})"
        );
        let ups = command("UserPromptSubmit");
        assert!(ups.contains("emit_compliance_contract.py"));
        assert!(ups.contains("aibox-agent-signal working"));
        assert!(ups.contains("--hook-input"));
        assert!(command("PermissionRequest").contains("question"));
        assert!(command("PermissionRequest").contains("--hook-input"));
        let pre_tool = command("PreToolUse");
        assert!(pre_tool.contains("aibox-agent-signal working"));
        assert!(pre_tool.contains("--hook-input"));
        let post_tool = command("PostToolUse");
        assert!(post_tool.contains("aibox-agent-signal working"));
        assert!(post_tool.contains("--hook-input"));
        assert!(command("Stop").contains("aibox-agent-signal done"));
        assert!(command("SessionEnd").contains("--hook-input"));

        assert!(pre_tool.contains("check_route_task_called.py"));
        assert!(
            pre_tool.contains("git rev-parse"),
            "Codex pre_tool_use command must anchor to git repo root so it works when \
             Codex CLI is launched from a subdirectory (got: {pre_tool})"
        );
    }

    #[test]
    fn test_codex_hooks_preserve_unmanaged_siblings_and_are_idempotent() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".codex/hooks.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            r#"{
  "custom": true,
  "hooks": {
    "PostToolUse": [{"hooks":[{"type":"command","command":"echo user"}]}],
    "pre_tool_use": {
      "command": "echo stale-managed-value"
    }
  }
}"#,
        )
        .unwrap();

        write_codex_hooks_json(&path, ProcesskitHooks::ALL).expect("first write should succeed");
        let first = fs::read_to_string(&path).unwrap();
        write_codex_hooks_json(&path, ProcesskitHooks::ALL).expect("second write should succeed");
        let second = fs::read_to_string(&path).unwrap();
        assert_eq!(first, second, "write_codex_hooks_json must be idempotent");

        let parsed: serde_json::Value = serde_json::from_str(&second).unwrap();
        assert_eq!(parsed["custom"].as_bool(), Some(true));
        assert_eq!(
            parsed["hooks"]["PostToolUse"][0]["hooks"][0]["command"].as_str(),
            Some("echo user")
        );
        assert_eq!(parsed["hooks"]["PostToolUse"].as_array().unwrap().len(), 2);
        assert!(
            parsed["hooks"]["PostToolUse"][1]["hooks"][0]["command"]
                .as_str()
                .unwrap()
                .contains("aibox-agent-signal working")
        );
        assert!(
            parsed["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
                .as_str()
                .unwrap()
                .contains("check_route_task_called.py")
        );
        assert!(parsed["hooks"].get("pre_tool_use").is_none());
    }

    #[test]
    fn test_codex_managed_notify_is_removed_and_delegated_command_restored() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".codex/config.toml");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            "model = \"gpt-5.6-sol\"\nnotify = [\"aibox-codex-notify\", \"--delegate-json\", '[\"python3\",\"notify-team.py\"]']\n",
        )
        .unwrap();
        remove_managed_codex_notify_config(&path).expect("first write should succeed");
        let first = fs::read_to_string(&path).unwrap();
        remove_managed_codex_notify_config(&path).expect("second write should succeed");
        let second = fs::read_to_string(&path).unwrap();
        assert_eq!(first, second, "Codex notify merge must be idempotent");

        let parsed: toml::Value = toml::from_str(&second).unwrap();
        let notify = parsed["notify"].as_array().unwrap();
        assert_eq!(notify[0].as_str(), Some("python3"));
        assert_eq!(notify[1].as_str(), Some("notify-team.py"));
        assert_eq!(parsed["model"].as_str(), Some("gpt-5.6-sol"));
    }

    #[test]
    fn test_codex_managed_notify_without_delegate_is_removed() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".codex/config.toml");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            "model = \"gpt-5.6-sol\"\nnotify = [\"aibox-codex-notify\"]\n",
        )
        .unwrap();

        remove_managed_codex_notify_config(&path).unwrap();

        let parsed: toml::Value = toml::from_str(&fs::read_to_string(path).unwrap()).unwrap();
        assert!(parsed.get("notify").is_none());
        assert_eq!(parsed["model"].as_str(), Some("gpt-5.6-sol"));
    }
}
