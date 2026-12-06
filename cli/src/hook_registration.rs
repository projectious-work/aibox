//! Hook registration — write per-harness hook config files so that
//! processkit's enforcement scripts are wired into each AI harness on
//! `aibox apply` / `aibox init`.
//!
//! ## What this module does
//!
//! processkit ships two Python hook scripts under
//! `context/skills/processkit/skill-gate/scripts/`:
//!
//! - `emit_compliance_contract.py` — injects the compliance contract into
//!   every new context window (`SessionStart`, `UserPromptSubmit`).
//! - `check_route_task_called.py` — blocks `Write|Edit|MultiEdit` and the
//!   processkit write-side tools from touching `context/` until
//!   `acknowledge_contract(version='v1')` has been called (`PreToolUse`).
//!
//! | Harness     | Hook config file             | Hooks wired                          |
//! |-------------|------------------------------|--------------------------------------|
//! | Claude Code | `.claude/settings.json`      | SessionStart, UserPromptSubmit, PreToolUse |
//! | Codex CLI   | `.codex/hooks.json`          | SessionStart, UserPromptSubmit, PreToolUse |
//! | Gemini CLI  | `.gemini/settings.json`      | BeforeAgent, AfterAgent, Notification, SessionEnd |
//! | Cursor      | `.cursor/hooks.json`         | preToolUse, beforeMCPExecution (sessionStart skipped — Cursor bug) |
//!
//! The merge is non-destructive: only the processkit-managed hook entries
//! (identified by a `_processkit_managed` marker key for Claude, fixed event
//! keys for Codex, or a command path marker for Cursor) are added/replaced;
//! any user-added entries in other positions are preserved.
//!
//! ## Cursor known limitations (as of 2026-04-17)
//!
//! - **sessionStart is buggy**: Cursor has a known platform bug where
//!   `sessionStart` hook output does not reach the agent window. For this
//!   reason aibox does NOT wire `emit_compliance_contract.py` as a
//!   `sessionStart` hook for Cursor. When the bug is fixed upstream, add a
//!   `sessionStart` entry that calls the compliance contract script.
//!   Reference: Cursor forum bug (tracked internally as CUR-BUG-001).
//!
//! - **beforeSubmitPrompt cannot inject context**: Cursor's
//!   `beforeSubmitPrompt` hook cannot inject additional context into the
//!   turn. The `preToolUse` gate is the primary enforcement mechanism.
//!
//! - **Subagent tool calls**: Plugin hooks (preToolUse, beforeMCPExecution)
//!   do not cover tool calls made by subagents spawned via Cursor's
//!   background agent feature. The gate script will not fire for subagent
//!   writes to `context/`. This is an upstream limitation of Cursor's hook
//!   architecture.

use std::fs;
use std::path::Path;

use anyhow::{Context, Result};

use crate::config::{AiProvider, AiboxConfig};
use crate::output;

// ---------------------------------------------------------------------------
// Script paths
//
// Each harness invokes hook commands with its own cwd — which is NOT always
// the project root (e.g. Claude Code's cwd is the directory the IDE / CLI
// was launched from). Using a bare relative path like `context/...` breaks
// whenever the harness starts from a subdirectory. We fix that per-harness:
//
// - Claude Code: prefix with `$CLAUDE_PROJECT_DIR` (documented env var).
// - Codex CLI / Cursor: no project-root env var is documented; use
//   `$(git rev-parse --show-toplevel)` which aibox projects always satisfy
//   (init/sync run inside a git repo).
// ---------------------------------------------------------------------------

const COMPLIANCE_SCRIPT_REL: &str =
    "context/skills/processkit/skill-gate/scripts/emit_compliance_contract.py";
const ROUTE_GUARD_SCRIPT_REL: &str =
    "context/skills/processkit/skill-gate/scripts/check_route_task_called.py";

fn claude_cmd(rel: &str) -> String {
    format!(r#"python3 "$CLAUDE_PROJECT_DIR"/{rel}"#)
}

fn gitroot_cmd(rel: &str) -> String {
    format!(r#"python3 "$(git rev-parse --show-toplevel)"/{rel}"#)
}

/// Marker key injected into each processkit-managed Claude hook entry so we
/// can identify and replace/remove it on subsequent runs without touching
/// user-added entries.
const MANAGED_MARKER: &str = crate::processkit_vocab::PROCESSKIT_HOOK_MANAGED_MARKER;

/// Substring present in any processkit-managed Cursor hook entry's `command`
/// field. Cursor entries use a different merge strategy (command-path marker)
/// because Cursor's hook schema is a flat object without room for extra keys.
const CURSOR_MANAGED_MARKER: &str = "processkit/skill-gate/scripts/";
/// Substring used to identify aibox attention hook commands on subsequent
/// syncs.  User hooks are never removed merely because they share an event.
const AIBOX_SIGNAL_MANAGED_MARKER: &str = "aibox-agent-signal";

// ---------------------------------------------------------------------------
// Public entry point
// ---------------------------------------------------------------------------

/// Which processkit hooks a writer registers. A processkit hook is only
/// registered when processkit is selected **and** its script is installed
/// in the project: a hook whose command points at a missing script makes
/// the harness report an unknown hook and refuse to run prompts.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct ProcesskitHooks {
    /// `emit_compliance_contract.py` (session start, every prompt).
    compliance: bool,
    /// `check_route_task_called.py` (pre-tool gate).
    route_guard: bool,
}

impl ProcesskitHooks {
    const NONE: Self = Self {
        compliance: false,
        route_guard: false,
    };
    #[cfg(test)]
    const ALL: Self = Self {
        compliance: true,
        route_guard: true,
    };

    fn for_project(config: &AiboxConfig, project_root: &Path) -> Self {
        if !config.processkit_enabled() {
            return Self::NONE;
        }
        Self {
            compliance: project_root.join(COMPLIANCE_SCRIPT_REL).is_file(),
            route_guard: project_root.join(ROUTE_GUARD_SCRIPT_REL).is_file(),
        }
    }

    fn registers(self, script_rel: &str) -> bool {
        match script_rel {
            COMPLIANCE_SCRIPT_REL => self.compliance,
            ROUTE_GUARD_SCRIPT_REL => self.route_guard,
            _ => false,
        }
    }

    fn any(self) -> bool {
        self.compliance || self.route_guard
    }

    /// Scripts that processkit mode expects but the project lacks.
    fn missing_scripts(self) -> Vec<&'static str> {
        let mut missing = Vec::new();
        if !self.compliance {
            missing.push(COMPLIANCE_SCRIPT_REL);
        }
        if !self.route_guard {
            missing.push(ROUTE_GUARD_SCRIPT_REL);
        }
        missing
    }
}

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
fn write_claude_settings_hooks(path: &Path, pk: ProcesskitHooks) -> Result<()> {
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
fn write_codex_hooks_json(path: &Path, pk: ProcesskitHooks) -> Result<()> {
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
fn remove_managed_codex_notify_config(path: &Path) -> Result<()> {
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

// ---------------------------------------------------------------------------
// Writer 3: Gemini CLI .gemini/settings.json
// ---------------------------------------------------------------------------

/// Merge native attention lifecycle hooks into Gemini CLI settings.
/// Entries are identified by their `aibox-agent-signal` command, leaving all
/// user-defined hook entries and unrelated settings untouched.
fn write_gemini_settings_hooks(path: &Path) -> Result<()> {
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
fn write_cursor_hooks_json(path: &Path, pk: ProcesskitHooks) -> Result<()> {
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

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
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
