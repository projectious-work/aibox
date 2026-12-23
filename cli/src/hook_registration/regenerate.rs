//! Which hook files one run writes.

use crate::config::AiProvider;
use crate::config::AiboxConfig;
use crate::hook_registration::claude::write_claude_settings_hooks;
use crate::hook_registration::codex::remove_managed_codex_notify_config;
use crate::hook_registration::codex::write_codex_hooks_json;
use crate::hook_registration::cursor::write_cursor_hooks_json;
use crate::hook_registration::gemini::write_gemini_settings_hooks;
use crate::hook_registration::scripts::ProcesskitHooks;
use crate::output;
use anyhow::Result;
use std::path::Path;

/// Regenerate every harness-specific hook config file for enabled AI
/// harnesses.
///
/// aibox attention hooks (`aibox-agent-signal`) are registered in every
/// context mode. A processkit hook (a skill-gate script under
/// `context/skills/processkit/`) is registered only when
/// `[context].mode = "processkit"` and its script is installed. Otherwise
/// the writers strip any processkit-managed entry an earlier run left behind
/// and add none, so a harness never references a processkit script that is
/// not installed — whether the project is harness-only, its
/// `[processkit].version` is unset, or the processkit install failed.
///
/// Called from `cmd_init` and `cmd_sync` right after
/// [`crate::mcp_registration::regenerate_mcp_configs`]. Idempotent:
/// re-running on a stable config produces byte-identical output.
pub fn regenerate_hook_configs(config: &AiboxConfig, project_root: &Path) -> Result<()> {
    use std::collections::HashSet;
    let harnesses: HashSet<&AiProvider> = config.ai.harnesses.iter().collect();
    let pk = ProcesskitHooks::for_project(config, project_root);
    let written = if pk.any() {
        "processkit and attention"
    } else {
        "attention"
    };

    let has_processkit_hook_harness = [AiProvider::Claude, AiProvider::Codex, AiProvider::Cursor]
        .iter()
        .any(|h| harnesses.contains(h));
    if config.processkit_enabled()
        && has_processkit_hook_harness
        && !pk.missing_scripts().is_empty()
    {
        output::warn(&format!(
            "processkit hooks not registered: processkit content is not installed \
             (missing {}). To install it, set [processkit].version in aibox.toml to a \
             release (for example \"latest\"; \"unset\" installs nothing), check \
             [processkit].source, and run `aibox apply`. To use the harnesses without \
             processkit, set [context] mode = \"harness-only\".",
            pk.missing_scripts().join(", ")
        ));
    }

    // 1. Claude Code → .claude/settings.json
    let writes_claude = harnesses.contains(&AiProvider::Claude);
    if writes_claude {
        let path = project_root.join(".claude/settings.json");
        write_claude_settings_hooks(&path, pk)?;
        output::ok(&format!(
            "Wrote {written} hook entries to {}",
            path.display()
        ));
    }

    // 2. Codex CLI → .codex/hooks.json
    if harnesses.contains(&AiProvider::Codex) {
        let path = project_root.join(".codex/hooks.json");
        write_codex_hooks_json(&path, pk)?;
        let config_path = project_root.join(".codex/config.toml");
        remove_managed_codex_notify_config(&config_path)?;
        output::ok(&format!(
            "Wrote {written} hook entries to {}",
            path.display()
        ));
    }

    // 3. Cursor → .cursor/hooks.json
    //    Note: sessionStart is intentionally omitted — Cursor has a known
    //    platform bug (CUR-BUG-001) where sessionStart hook output does not
    //    reach the agent window. See module-level docs for full list of
    //    Cursor hook limitations.
    if harnesses.contains(&AiProvider::Cursor) {
        let path = project_root.join(".cursor/hooks.json");
        write_cursor_hooks_json(&path, pk)?;
        output::ok(&format!(
            "Wrote {written} hook entries to {}",
            path.display()
        ));
    }

    // 4. Gemini CLI -> .gemini/settings.json. This runs after MCP config
    // generation, so the hook merge preserves Gemini's generated MCP config.
    if harnesses.contains(&AiProvider::Gemini) {
        let path = project_root.join(".gemini/settings.json");
        write_gemini_settings_hooks(&path)?;
        output::ok(&format!(
            "Wrote attention hook entries to {}",
            path.display()
        ));
    }

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::hook_registration::scripts::AIBOX_SIGNAL_MANAGED_MARKER;
    use crate::hook_registration::scripts::COMPLIANCE_SCRIPT_REL;
    use crate::hook_registration::scripts::MANAGED_MARKER;
    use crate::hook_registration::scripts::ROUTE_GUARD_SCRIPT_REL;
    use crate::hook_registration::scripts::gitroot_cmd;
    use std::fs;
    use tempfile::TempDir;

    fn make_config(harnesses: &[&str]) -> AiboxConfig {
        let harness_list = harnesses
            .iter()
            .map(|s| format!(r#""{s}""#))
            .collect::<Vec<_>>()
            .join(", ");
        let toml = format!(
            r#"
[aibox]
version = "0.18.0"

[container]
name = "test"

[ai]
harnesses = [{harness_list}]

[processkit]
version = "unset"
"#
        );
        AiboxConfig::from_str(&toml).expect("valid test config")
    }

    #[test]
    fn test_gemini_hooks_only_written_when_enabled() {
        let dir = TempDir::new().unwrap();
        regenerate_hook_configs(&make_config(&["gemini"]), dir.path()).unwrap();
        assert!(dir.path().join(".gemini/settings.json").is_file());
        assert!(!dir.path().join(".codex/hooks.json").exists());

        let other = TempDir::new().unwrap();
        regenerate_hook_configs(&make_config(&["claude"]), other.path()).unwrap();
        assert!(!other.path().join(".gemini/settings.json").exists());
    }

    // -----------------------------------------------------------------------
    // Test 4: regenerate_hook_configs writes Claude file when claude in harnesses
    // -----------------------------------------------------------------------
    #[test]
    fn test_regenerate_writes_for_claude_harness() {
        let dir = TempDir::new().unwrap();
        let config = make_config(&["claude"]);
        regenerate_hook_configs(&config, dir.path()).expect("should succeed");

        let claude_path = dir.path().join(".claude/settings.json");
        assert!(
            claude_path.is_file(),
            ".claude/settings.json must be written"
        );
        // Codex file must NOT be written.
        let codex_path = dir.path().join(".codex/hooks.json");
        assert!(
            !codex_path.is_file(),
            ".codex/hooks.json must not be written when codex is not a harness"
        );
    }

    #[test]
    fn test_cursor_not_written_when_not_in_harnesses() {
        let dir = TempDir::new().unwrap();
        let config = make_config(&["claude"]);
        let path = dir.path().join(".cursor/hooks.json");

        regenerate_hook_configs(&config, dir.path()).expect("should succeed");

        assert!(
            !path.exists(),
            ".cursor/hooks.json must not be written when cursor is not in harnesses"
        );
    }

    #[test]
    fn test_cursor_written_when_in_harnesses() {
        let dir = TempDir::new().unwrap();
        install_skill_gate_scripts(dir.path());
        let config = make_config(&["cursor"]);
        let path = dir.path().join(".cursor/hooks.json");

        regenerate_hook_configs(&config, dir.path()).expect("should succeed");

        assert!(
            path.exists(),
            ".cursor/hooks.json must be written when cursor is in harnesses"
        );
        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        assert!(parsed["hooks"]["preToolUse"].is_array());
        assert!(parsed["hooks"]["beforeMCPExecution"].is_array());
    }

    // -----------------------------------------------------------------------
    // Context mode: harness-only registers no processkit hook
    // -----------------------------------------------------------------------

    fn make_mode_config(mode: &str, harnesses: &[&str]) -> AiboxConfig {
        let harness_list = harnesses
            .iter()
            .map(|s| format!(r#""{s}""#))
            .collect::<Vec<_>>()
            .join(", ");
        AiboxConfig::from_str(&format!(
            r#"
[aibox]
version = "0.35.5"

[container]
name = "test"

[context]
mode = "{mode}"

[ai]
harnesses = [{harness_list}]
"#
        ))
        .expect("valid test config")
    }

    /// Install the processkit skill-gate scripts the hooks call, as a
    /// successful processkit install does.
    fn install_skill_gate_scripts(root: &Path) {
        for rel in [COMPLIANCE_SCRIPT_REL, ROUTE_GUARD_SCRIPT_REL] {
            let path = root.join(rel);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, "# skill-gate script\n").unwrap();
        }
    }

    const ALL_HOOK_HARNESSES: &[&str] = &["claude", "codex", "cursor", "gemini"];

    const HOOK_FILES: &[&str] = &[
        ".claude/settings.json",
        ".codex/hooks.json",
        ".cursor/hooks.json",
        ".gemini/settings.json",
    ];

    fn assert_no_processkit(body: &str, rel: &str) {
        assert!(
            !body.contains(crate::processkit_vocab::PROCESSKIT_LIVE_SKILLS_PREFIX)
                && !body.contains(MANAGED_MARKER)
                && !body.contains("processkit"),
            "{rel} must carry no processkit entry in harness-only mode:\n{body}"
        );
    }

    #[test]
    fn harness_only_fresh_project_writes_only_attention_hooks() {
        let dir = TempDir::new().unwrap();
        let config = make_mode_config("harness-only", ALL_HOOK_HARNESSES);
        regenerate_hook_configs(&config, dir.path()).unwrap();

        for rel in HOOK_FILES {
            let body = fs::read_to_string(dir.path().join(rel)).unwrap();
            assert_no_processkit(&body, rel);
            assert!(body.contains(AIBOX_SIGNAL_MANAGED_MARKER), "{rel}: {body}");
        }
        let claude: serde_json::Value = serde_json::from_str(
            &fs::read_to_string(dir.path().join(".claude/settings.json")).unwrap(),
        )
        .unwrap();
        assert!(
            claude["hooks"].get("PreToolUse").is_none(),
            "no empty processkit PreToolUse event"
        );
        let cursor: serde_json::Value = serde_json::from_str(
            &fs::read_to_string(dir.path().join(".cursor/hooks.json")).unwrap(),
        )
        .unwrap();
        assert!(cursor["hooks"].get("preToolUse").is_none());
        assert!(cursor["hooks"].get("beforeMCPExecution").is_none());
    }

    #[test]
    fn harness_only_replaces_processkit_hooks_from_processkit_mode_and_keeps_user_hooks() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();

        // processkit mode first, as `aibox init` defaults to, plus user hooks.
        install_skill_gate_scripts(root);
        regenerate_hook_configs(&make_mode_config("processkit", ALL_HOOK_HARNESSES), root).unwrap();
        let add_user = |rel: &str, event: &str, entry: serde_json::Value| {
            let path = root.join(rel);
            let mut v: serde_json::Value =
                serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
            v["hooks"][event].as_array_mut().unwrap().push(entry);
            fs::write(&path, serde_json::to_string_pretty(&v).unwrap()).unwrap();
        };
        add_user(
            ".claude/settings.json",
            "PreToolUse",
            serde_json::json!({"matcher": "Bash", "hooks": [{"type": "command", "command": "./user-claude.sh"}]}),
        );
        add_user(
            ".codex/hooks.json",
            "PostToolUse",
            serde_json::json!({"hooks": [{"type": "command", "command": "./user-codex.sh"}]}),
        );
        add_user(
            ".cursor/hooks.json",
            "preToolUse",
            serde_json::json!({"command": "./user-cursor.sh"}),
        );
        for rel in &HOOK_FILES[..3] {
            let body = fs::read_to_string(root.join(rel)).unwrap();
            assert!(
                body.contains(crate::processkit_vocab::PROCESSKIT_LIVE_SKILLS_PREFIX),
                "processkit mode registers processkit hooks in {rel}"
            );
        }

        let harness_only = make_mode_config("harness-only", ALL_HOOK_HARNESSES);
        regenerate_hook_configs(&harness_only, root).unwrap();
        let first: Vec<String> = HOOK_FILES
            .iter()
            .map(|rel| fs::read_to_string(root.join(rel)).unwrap())
            .collect();
        for (rel, body) in HOOK_FILES.iter().zip(&first) {
            assert_no_processkit(body, rel);
        }
        assert!(first[0].contains("./user-claude.sh"));
        assert!(first[1].contains("./user-codex.sh"));
        assert!(first[2].contains("./user-cursor.sh"));

        // Idempotent.
        regenerate_hook_configs(&harness_only, root).unwrap();
        let second: Vec<String> = HOOK_FILES
            .iter()
            .map(|rel| fs::read_to_string(root.join(rel)).unwrap())
            .collect();
        assert_eq!(first, second);
    }

    #[test]
    fn processkit_mode_hook_registration_is_unchanged() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        install_skill_gate_scripts(root);
        regenerate_hook_configs(&make_mode_config("processkit", ALL_HOOK_HARNESSES), root).unwrap();

        let claude: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(root.join(".claude/settings.json")).unwrap())
                .unwrap();
        let managed = |event: &str| {
            claude["hooks"][event]
                .as_array()
                .unwrap()
                .iter()
                .filter(|e| e[MANAGED_MARKER] == true)
                .count()
        };
        assert_eq!(managed("SessionStart"), 1);
        assert_eq!(managed("UserPromptSubmit"), 1);
        assert_eq!(managed("PreToolUse"), 1);
        assert_eq!(claude["hooks"]["SessionStart"].as_array().unwrap().len(), 2);

        let codex: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(root.join(".codex/hooks.json")).unwrap())
                .unwrap();
        assert_eq!(
            codex["hooks"]["SessionStart"][0]["hooks"][0]["command"],
            format!(
                "aibox-agent-signal idle --harness codex --hook-input >/dev/null 2>&1 || true; {}",
                gitroot_cmd(COMPLIANCE_SCRIPT_REL)
            )
        );
        assert_eq!(
            codex["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
            format!(
                "aibox-agent-signal working --harness codex --hook-input >/dev/null 2>&1 || true; {}",
                gitroot_cmd(ROUTE_GUARD_SCRIPT_REL)
            )
        );

        let cursor: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(root.join(".cursor/hooks.json")).unwrap())
                .unwrap();
        for event in ["preToolUse", "beforeMCPExecution"] {
            assert_eq!(
                cursor["hooks"][event][0]["command"],
                gitroot_cmd(ROUTE_GUARD_SCRIPT_REL)
            );
        }
    }

    // -----------------------------------------------------------------------
    // processkit mode without installed content registers no processkit hook
    // -----------------------------------------------------------------------

    fn assert_processkit_mode_without_scripts_registers_no_processkit_hooks(config: &AiboxConfig) {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        assert!(config.processkit_enabled());
        regenerate_hook_configs(config, root).unwrap();
        for rel in HOOK_FILES {
            let body = fs::read_to_string(root.join(rel)).unwrap();
            assert_no_processkit(&body, rel);
            assert!(body.contains(AIBOX_SIGNAL_MANAGED_MARKER), "{rel}: {body}");
        }
    }

    #[test]
    fn processkit_mode_with_unset_version_registers_no_processkit_hooks() {
        // `make_config` pins `[processkit] version = "unset"`: nothing is
        // installed, so no hook may point at a skill-gate script.
        let config = make_config(ALL_HOOK_HARNESSES);
        assert_eq!(config.processkit.version, "unset");
        assert_processkit_mode_without_scripts_registers_no_processkit_hooks(&config);
    }

    #[test]
    fn processkit_mode_after_failed_install_registers_no_processkit_hooks() {
        // A pinned version whose install failed leaves no context/ content.
        let config = AiboxConfig::from_str(
            r#"
[aibox]
version = "0.35.5"

[container]
name = "test"

[ai]
harnesses = ["claude", "codex", "cursor", "gemini"]

[processkit]
version = "v0.28.8"
"#,
        )
        .unwrap();
        assert_processkit_mode_without_scripts_registers_no_processkit_hooks(&config);
    }

    #[test]
    fn processkit_mode_removes_stale_hooks_whose_scripts_are_gone() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let config = make_mode_config("processkit", ALL_HOOK_HARNESSES);
        install_skill_gate_scripts(root);
        regenerate_hook_configs(&config, root).unwrap();
        assert!(
            fs::read_to_string(root.join(".claude/settings.json"))
                .unwrap()
                .contains(COMPLIANCE_SCRIPT_REL)
        );

        // The content goes away (context/ deleted, or a fresh clone without
        // it): the next registration drops the dangling hooks.
        for rel in [COMPLIANCE_SCRIPT_REL, ROUTE_GUARD_SCRIPT_REL] {
            fs::remove_file(root.join(rel)).unwrap();
        }
        regenerate_hook_configs(&config, root).unwrap();
        for rel in HOOK_FILES {
            assert_no_processkit(&fs::read_to_string(root.join(rel)).unwrap(), rel);
        }
    }

    #[test]
    fn processkit_hook_registered_only_for_installed_script() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let path = root.join(COMPLIANCE_SCRIPT_REL);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, "").unwrap();
        regenerate_hook_configs(&make_mode_config("processkit", &["claude", "cursor"]), root)
            .unwrap();

        let claude = fs::read_to_string(root.join(".claude/settings.json")).unwrap();
        assert!(claude.contains(COMPLIANCE_SCRIPT_REL));
        assert!(!claude.contains(ROUTE_GUARD_SCRIPT_REL));
        let cursor = fs::read_to_string(root.join(".cursor/hooks.json")).unwrap();
        assert!(!cursor.contains(ROUTE_GUARD_SCRIPT_REL));
    }
}
