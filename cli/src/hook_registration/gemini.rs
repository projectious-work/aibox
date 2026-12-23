//! The Gemini hook file.

use crate::hook_registration::scripts::AIBOX_SIGNAL_MANAGED_MARKER;
use anyhow::Context;
use anyhow::Result;
use std::fs;
use std::path::Path;

// ---------------------------------------------------------------------------
// Writer 3: Gemini CLI .gemini/settings.json
// ---------------------------------------------------------------------------

/// Merge native attention lifecycle hooks into Gemini CLI settings.
/// Entries are identified by their `aibox-agent-signal` command, leaving all
/// user-defined hook entries and unrelated settings untouched.
pub(super) fn write_gemini_settings_hooks(path: &Path) -> Result<()> {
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

    let hooks = top
        .entry("hooks".to_string())
        .or_insert_with(|| serde_json::Value::Object(serde_json::Map::new()))
        .as_object_mut()
        .ok_or_else(|| anyhow::anyhow!("`hooks` in {} is not a JSON object", path.display()))?;

    let merge = |hooks: &mut serde_json::Map<String, serde_json::Value>,
                 event: &str,
                 matcher: &str,
                 command: &str|
     -> Result<()> {
        let arr = hooks
            .entry(event.to_string())
            .or_insert_with(|| serde_json::Value::Array(Vec::new()))
            .as_array_mut()
            .ok_or_else(|| {
                anyhow::anyhow!("`hooks.{event}` in {} is not a JSON array", path.display())
            })?;
        arr.retain(|entry| {
            !entry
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
        arr.push(serde_json::json!({
            "matcher": matcher,
            "hooks": [{
                "type": "command",
                "name": "aibox attention state",
                "command": command
            }]
        }));
        Ok(())
    };

    merge(
        hooks,
        "BeforeAgent",
        "",
        "aibox-agent-signal working --harness gemini --hook-input >/dev/null 2>&1 || true",
    )?;
    merge(
        hooks,
        "BeforeModel",
        "",
        "aibox-agent-signal working --harness gemini --hook-input >/dev/null 2>&1 || true",
    )?;
    merge(
        hooks,
        "AfterAgent",
        "",
        r#"python3 -c 'import json, subprocess, sys; p=json.load(sys.stdin); m=(p.get("prompt_response") or "").rstrip(); s="question" if m.endswith(("?", "？")) else "done"; subprocess.run(["aibox-agent-signal", s, "--harness", "gemini", "--hook-input"], input=json.dumps(p), text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)'"#,
    )?;
    merge(
        hooks,
        "Notification",
        "ToolPermission",
        "aibox-agent-signal question --harness gemini --hook-input >/dev/null 2>&1 || true",
    )?;
    merge(
        hooks,
        "SessionEnd",
        "",
        "aibox-agent-signal idle --harness gemini --hook-input >/dev/null 2>&1 || true",
    )?;

    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create directory {}", parent.display()))?;
    }
    let formatted =
        serde_json::to_string_pretty(&top).context("failed to serialize Gemini settings JSON")?;
    fs::write(path, formatted).with_context(|| format!("failed to write {}", path.display()))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    #[test]
    fn test_gemini_attention_hooks_merge_and_are_idempotent() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".gemini/settings.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            r#"{
  "theme": "user-theme",
  "hooks": {
    "BeforeAgent": [{"matcher":"custom","hooks":[{"type":"command","command":"echo user"}]}]
  }
}"#,
        )
        .unwrap();

        write_gemini_settings_hooks(&path).unwrap();
        let first = fs::read_to_string(&path).unwrap();
        write_gemini_settings_hooks(&path).unwrap();
        let second = fs::read_to_string(&path).unwrap();
        assert_eq!(first, second, "Gemini hook merge must be idempotent");

        let parsed: serde_json::Value = serde_json::from_str(&second).unwrap();
        assert_eq!(parsed["theme"].as_str(), Some("user-theme"));
        let before = parsed["hooks"]["BeforeAgent"].as_array().unwrap();
        assert_eq!(before.len(), 2, "user and managed hooks must coexist");
        assert!(before[0].to_string().contains("echo user"));
        assert!(before[1].to_string().contains("working"));
        assert!(
            parsed["hooks"]["AfterAgent"]
                .to_string()
                .contains("prompt_response")
        );
        assert!(
            parsed["hooks"]["AfterAgent"]
                .to_string()
                .contains("question")
        );
        assert!(
            parsed["hooks"]["Notification"]
                .to_string()
                .contains("ToolPermission")
        );
        assert!(parsed["hooks"]["SessionEnd"].to_string().contains(" idle "));
    }
}
