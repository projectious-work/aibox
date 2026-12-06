//! processkit deregistration — remove the processkit hooks, MCP servers,
//! permissions and sidecar keys that aibox registered in harness
//! configuration files, for projects in `[context] mode = "harness-only"`.
//!
//! ## Why this exists
//!
//! A project that once ran in `processkit` mode (the `aibox init` default)
//! has processkit entries in its harness files: skill-gate hooks that run
//! `context/skills/processkit/skill-gate/scripts/*.py`, the
//! `processkit-gateway` MCP server, `mcp__processkit-*` permissions and the
//! `_processkit_managed_keys` sidecar. Switching the project to
//! `harness-only` stopped aibox from *writing* those entries, but nothing
//! removed them, so harnesses kept invoking scripts that are not installed
//! (Claude Code rejects every prompt when a hook command fails).
//!
//! [`deregister_processkit`] runs on every `aibox init` / `aibox apply` in
//! harness-only mode, before MCP and hook registration. It is idempotent: a
//! clean project is not rewritten, so it costs one read per file.
//!
//! ## Ownership
//!
//! Only entries aibox owns are removed, identified the same way the
//! registration writers identify them on their own refresh:
//!
//! | File | Removed |
//! |------|---------|
//! | `.claude/settings.json`, `.claude/settings.local.json` | hook entries marked `_processkit_managed: true`; values listed in the `_processkit_managed_keys` sidecar; top-level `_processkit*` sidecar keys; `mcp__processkit*` permissions and `processkit-*` entries of `enabledMcpjsonServers` |
//! | `.codex/hooks.json` | hook handlers whose command runs a script under `context/skills/processkit/` |
//! | `.cursor/hooks.json` | hook entries whose command runs a script under `context/skills/processkit/` |
//! | `.mcp.json`, `.cursor/mcp.json`, `.gemini/settings.json` | `processkit-*` entries of `mcpServers` |
//! | `.codex/config.toml` | `[mcp_servers.processkit-*]`; `_processkit_managed_allowed_tools` and the tools it lists; `mcp__processkit*` entries of `allowed_tools` and `_aibox_managed_allowed_tools` |
//! | `.cursor/settings.json` | `processkit-*` entries of `allowedMcpServers` |
//! | `.continue/mcpServers/` | `processkit-*.json` server files |
//!
//! MCP server names and permission strings carry no per-entry marker; the
//! `processkit-` / `mcp__processkit` prefix is processkit's naming contract
//! and the same rule the registration writers already use to retire stale
//! granular processkit entries. A server the user declares in
//! `aibox.toml` or `.aibox-local.toml` `[mcp.servers]` is never removed,
//! whatever its name, and neither are its permissions.
//!
//! A hook group or event left empty *by this removal* is removed too; any
//! other entry, key or formatting choice is left as found.
//!
//! ## Generated processkit files
//!
//! Whole files aibox generated from processkit content are moved out too,
//! but only when aibox can prove it wrote them and the user has not changed
//! them since:
//!
//! - command adapters (`.claude/skills/<name>/SKILL.md`,
//!   `.agents/skills/<name>/SKILL.md`, `.aibox-home/.codex/prompts/<name>.md`,
//!   `.cursor/commands/<name>.md`, `.gemini/commands/<name>.toml`,
//!   `.opencode/commands/<name>.md`, legacy `.claude/commands/<name>.md`):
//!   byte-identical to aibox's rendering of a processkit command source that
//!   is still in the project (see
//!   [`crate::harness_commands::remove_processkit_adapters`]);
//! - `.cursor/rules/processkit-compliance.md`: byte-identical to the
//!   processkit compliance contract it is copied from (live or in a
//!   `context/templates/processkit/<version>/` mirror).
//!
//! An edited file is kept and named in a warning; so is a `pk-*` adapter
//! whose processkit source is gone, since nothing proves its origin.
//!
//! ## Backups
//!
//! Before the first change to a JSON or TOML file, its current content is
//! copied to `<file>.bak` (or `<file>.bak.N` when a backup already exists, so
//! an older backup is never overwritten). Whole files are not deleted: they
//! move, with their project-relative path, into one directory per run,
//! `.aibox/backup/<UTC timestamp>/`.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use serde_json::{Map, Value};

use crate::config::AiboxConfig;
use crate::processkit_vocab::{
    PROCESSKIT_HOOK_MANAGED_MARKER, PROCESSKIT_LIVE_SKILLS_PREFIX,
    PROCESSKIT_MCP_PERMISSION_PREFIX, PROCESSKIT_MCP_SERVER_PREFIX, PROCESSKIT_SIDECAR_KEY_PREFIX,
    TEMPLATES_PROCESSKIT_DIR,
};

/// Sidecar written by `preauth.rs` into `.claude/settings.json`.
const CLAUDE_PREAUTH_SIDECAR: &str = "_processkit_managed_keys";
/// Snapshot written by `mcp_registration.rs` into `.claude/settings.local.json`.
const CLAUDE_LOCAL_PERMISSIONS_SNAPSHOT: &str = "_aibox_managed_claude_permissions";
/// Sidecar written by `preauth.rs` into `.codex/config.toml` `[mcp]`.
const CODEX_PREAUTH_SIDECAR: &str = "_processkit_managed_allowed_tools";
/// Snapshot written by `mcp_registration.rs` into `.codex/config.toml` `[mcp]`.
const CODEX_PERMISSIONS_SNAPSHOT: &str = "_aibox_managed_allowed_tools";

/// What one deregistration pass changed.
#[derive(Debug, Default)]
pub struct DeregistrationReport {
    /// Files rewritten or removed, in processing order.
    pub changed: Vec<PathBuf>,
    /// Backups written before the first change to each file.
    pub backups: Vec<PathBuf>,
    /// Generated processkit files moved into [`Self::backup_dir`].
    pub moved: Vec<PathBuf>,
    /// The `.aibox/backup/<UTC>/` directory of this run, when files moved.
    pub backup_dir: Option<PathBuf>,
    /// Processkit-generated files kept because the user changed them.
    pub kept_modified: Vec<PathBuf>,
    /// `pk-*` adapters kept because no processkit source proves their origin.
    pub kept_unverifiable: Vec<PathBuf>,
}

impl DeregistrationReport {
    /// Nothing was changed or moved.
    pub fn is_empty(&self) -> bool {
        self.changed.is_empty() && self.moved.is_empty()
    }
}

/// One `.aibox/backup/<UTC timestamp>/` directory per run, created on the
/// first move. Moved files keep their project-relative path below it.
pub struct BackupDir {
    dir: PathBuf,
    used: bool,
}

impl BackupDir {
    pub fn new(project_root: &Path) -> Self {
        let stamp = chrono::Utc::now().format("%Y%m%dT%H%M%SZ").to_string();
        let base = project_root.join(".aibox").join("backup");
        let mut dir = base.join(&stamp);
        let mut n = 1;
        while dir.exists() {
            dir = base.join(format!("{stamp}-{n}"));
            n += 1;
        }
        Self { dir, used: false }
    }

    /// Move `path` (inside `project_root`) into the backup directory.
    pub fn move_in(&mut self, project_root: &Path, path: &Path) -> Result<PathBuf> {
        let rel = path.strip_prefix(project_root).with_context(|| {
            format!(
                "{} is outside the project {}",
                path.display(),
                project_root.display()
            )
        })?;
        let dest = self.dir.join(rel);
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent)
                .with_context(|| format!("failed to create {}", parent.display()))?;
        }
        if fs::rename(path, &dest).is_err() {
            fs::copy(path, &dest).with_context(|| {
                format!("failed to back up {} to {}", path.display(), dest.display())
            })?;
            fs::remove_file(path)
                .with_context(|| format!("failed to remove {}", path.display()))?;
        }
        self.used = true;
        Ok(dest)
    }

    fn used_dir(&self) -> Option<PathBuf> {
        self.used.then(|| self.dir.clone())
    }
}

/// Remove every processkit entry aibox registered in the project's harness
/// files. Callers run this only when processkit is not selected
/// (`!config.processkit_enabled()`).
///
/// Files of harnesses that are not enabled are cleaned too: the harness
/// still reads them if the user starts it.
pub fn deregister_processkit(
    config: &AiboxConfig,
    project_root: &Path,
) -> Result<DeregistrationReport> {
    let owned = Ownership::from_config(config);
    let mut report = DeregistrationReport::default();

    edit_json(
        &project_root.join(".claude/settings.json"),
        &mut report,
        |top| Ok(owned.clean_claude_settings(top, false)),
    )?;
    edit_json(
        &project_root.join(".claude/settings.local.json"),
        &mut report,
        |top| Ok(owned.clean_claude_settings(top, true)),
    )?;
    edit_json(
        &project_root.join(".codex/hooks.json"),
        &mut report,
        |top| Ok(clean_grouped_hooks(top)),
    )?;
    edit_json(
        &project_root.join(".cursor/hooks.json"),
        &mut report,
        |top| Ok(clean_flat_hooks(top)),
    )?;
    for rel in [".mcp.json", ".cursor/mcp.json", ".gemini/settings.json"] {
        edit_json(&project_root.join(rel), &mut report, |top| {
            Ok(owned.clean_mcp_servers(top))
        })?;
    }
    edit_json(
        &project_root.join(".cursor/settings.json"),
        &mut report,
        |top| Ok(owned.clean_server_array(top, "allowedMcpServers")),
    )?;
    edit_codex_config(
        &project_root.join(".codex/config.toml"),
        &owned,
        &mut report,
    )?;
    clean_continue_dir(
        &project_root.join(".continue/mcpServers"),
        &owned,
        &mut report,
    )?;

    let mut backup = BackupDir::new(project_root);
    let adapters = crate::harness_commands::remove_processkit_adapters(project_root, &mut backup)?;
    report.moved.extend(adapters.moved);
    report.kept_modified.extend(adapters.modified);
    report.kept_unverifiable.extend(adapters.unverifiable);
    move_cursor_compliance_rule(project_root, &mut backup, &mut report)?;
    report.backup_dir = backup.used_dir();

    Ok(report)
}

/// `.cursor/rules/processkit-compliance.md` is a verbatim copy of the
/// processkit compliance contract. Move it when it still equals the live
/// contract or one from a template mirror; keep it (and report it) when it
/// was edited or no contract is left to compare with.
fn move_cursor_compliance_rule(
    project_root: &Path,
    backup: &mut BackupDir,
    report: &mut DeregistrationReport,
) -> Result<()> {
    let rule = project_root
        .join(".cursor")
        .join("rules")
        .join("processkit-compliance.md");
    if !rule.is_file() {
        return Ok(());
    }
    let contract_rel = crate::compliance::COMPLIANCE_CONTRACT_REL;
    let mut candidates = vec![project_root.join(contract_rel)];
    if let Ok(versions) = fs::read_dir(project_root.join(TEMPLATES_PROCESSKIT_DIR)) {
        candidates.extend(
            versions
                .flatten()
                .map(|version| version.path().join(contract_rel)),
        );
    }
    let deployed = fs::read(&rule).with_context(|| format!("failed to read {}", rule.display()))?;
    let sources: Vec<Vec<u8>> = candidates
        .iter()
        .filter_map(|path| fs::read(path).ok())
        .collect();
    if sources.contains(&deployed) {
        backup.move_in(project_root, &rule)?;
        let _ = fs::remove_dir(rule.parent().unwrap_or(project_root)); // only when empty
        report.moved.push(rule);
    } else if sources.is_empty() {
        report.kept_unverifiable.push(rule);
    } else {
        report.kept_modified.push(rule);
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Ownership rules
// ---------------------------------------------------------------------------

/// MCP server names the user declares in `[mcp.servers]`; these are never
/// treated as processkit-owned.
struct Ownership {
    user_servers: BTreeSet<String>,
}

impl Ownership {
    fn from_config(config: &AiboxConfig) -> Self {
        Self {
            user_servers: config
                .mcp
                .servers
                .iter()
                .chain(config.local_mcp_servers.iter())
                .map(|server| server.name.clone())
                .collect(),
        }
    }

    fn is_processkit_server(&self, name: &str) -> bool {
        name.starts_with(PROCESSKIT_MCP_SERVER_PREFIX) && !self.user_servers.contains(name)
    }

    /// `mcp__processkit-<server>__<tool>` targets a processkit MCP server
    /// unless `<server>` is one the user declares.
    fn is_processkit_permission(&self, entry: &str) -> bool {
        if !entry.starts_with(PROCESSKIT_MCP_PERMISSION_PREFIX) {
            return false;
        }
        let server = entry
            .strip_prefix("mcp__")
            .and_then(|rest| rest.split("__").next())
            .unwrap_or_default();
        !self.user_servers.contains(server)
    }

    /// Clean `.claude/settings.json` (`local = false`) or
    /// `.claude/settings.local.json` (`local = true`).
    fn clean_claude_settings(&self, top: &mut Map<String, Value>, local: bool) -> bool {
        let mut changed = clean_marked_claude_hooks(top);

        // preauth.rs sidecar: the values it lists were merged by aibox.
        let (sidecar_allow, sidecar_servers) = read_claude_preauth_sidecar(top);
        changed |= retain_strings(top, &["permissions", "allow"], |entry| {
            !sidecar_allow.contains(entry) && !self.is_processkit_permission(entry)
        });
        for list in ["deny", "ask"] {
            changed |= retain_strings(top, &["permissions", list], |entry| {
                !self.is_processkit_permission(entry)
            });
        }
        changed |= retain_strings(top, &["enabledMcpjsonServers"], |name| {
            !sidecar_servers.contains(name) && !self.is_processkit_server(name)
        });

        if local {
            // mcp_registration.rs snapshot of the permissions it generated.
            for list in ["allow", "deny"] {
                changed |= retain_strings(top, &[CLAUDE_LOCAL_PERMISSIONS_SNAPSHOT, list], |e| {
                    !self.is_processkit_permission(e)
                });
            }
        }

        let sidecar_keys: Vec<String> = top
            .keys()
            .filter(|key| key.starts_with(PROCESSKIT_SIDECAR_KEY_PREFIX))
            .cloned()
            .collect();
        for key in sidecar_keys {
            top.remove(&key);
            changed = true;
        }
        changed
    }

    fn clean_mcp_servers(&self, top: &mut Map<String, Value>) -> bool {
        let Some(Value::Object(servers)) = top.get_mut("mcpServers") else {
            return false;
        };
        let before = servers.len();
        servers.retain(|name, _| !self.is_processkit_server(name));
        servers.len() != before
    }

    fn clean_server_array(&self, top: &mut Map<String, Value>, key: &str) -> bool {
        retain_strings(top, &[key], |name| !self.is_processkit_server(name))
    }
}

// ---------------------------------------------------------------------------
// Hook formats
// ---------------------------------------------------------------------------

/// Claude: remove entries marked `_processkit_managed: true` from every hook
/// event, then events and the `hooks` object that this left empty.
fn clean_marked_claude_hooks(top: &mut Map<String, Value>) -> bool {
    let Some(Value::Object(hooks)) = top.get_mut("hooks") else {
        return false;
    };
    let mut changed = false;
    let events: Vec<String> = hooks.keys().cloned().collect();
    for event in events {
        let Some(Value::Array(entries)) = hooks.get_mut(&event) else {
            continue;
        };
        let before = entries.len();
        entries.retain(|entry| {
            entry
                .get(PROCESSKIT_HOOK_MANAGED_MARKER)
                .and_then(Value::as_bool)
                != Some(true)
        });
        if entries.len() != before {
            changed = true;
            if entries.is_empty() {
                hooks.remove(&event);
            }
        }
    }
    if changed && hooks.is_empty() {
        top.remove("hooks");
    }
    changed
}

fn runs_processkit_script(handler: &Value) -> bool {
    handler
        .get("command")
        .and_then(Value::as_str)
        .is_some_and(|command| command.contains(PROCESSKIT_LIVE_SKILLS_PREFIX))
}

/// Codex (`hooks.<Event>[].hooks[]`): remove handlers that run a processkit
/// script, then groups and events that this left empty.
fn clean_grouped_hooks(top: &mut Map<String, Value>) -> bool {
    let Some(Value::Object(hooks)) = top.get_mut("hooks") else {
        return false;
    };
    let mut changed = false;
    let events: Vec<String> = hooks.keys().cloned().collect();
    for event in events {
        let Some(Value::Array(groups)) = hooks.get_mut(&event) else {
            continue;
        };
        let mut event_changed = false;
        groups.retain_mut(|group| {
            let Some(Value::Array(handlers)) = group.get_mut("hooks") else {
                return true;
            };
            let before = handlers.len();
            handlers.retain(|handler| !runs_processkit_script(handler));
            if handlers.len() == before {
                return true;
            }
            event_changed = true;
            !handlers.is_empty()
        });
        if event_changed {
            changed = true;
            if groups.is_empty() {
                hooks.remove(&event);
            }
        }
    }
    if changed && hooks.is_empty() {
        top.remove("hooks");
    }
    changed
}

/// Cursor (`hooks.<event>[]` of flat command objects): remove entries that
/// run a processkit script, then events that this left empty.
fn clean_flat_hooks(top: &mut Map<String, Value>) -> bool {
    let Some(Value::Object(hooks)) = top.get_mut("hooks") else {
        return false;
    };
    let mut changed = false;
    let events: Vec<String> = hooks.keys().cloned().collect();
    for event in events {
        let Some(Value::Array(entries)) = hooks.get_mut(&event) else {
            continue;
        };
        let before = entries.len();
        entries.retain(|entry| !runs_processkit_script(entry));
        if entries.len() != before {
            changed = true;
            if entries.is_empty() {
                hooks.remove(&event);
            }
        }
    }
    changed
}

// ---------------------------------------------------------------------------
// Codex config.toml and Continue
// ---------------------------------------------------------------------------

fn edit_codex_config(
    path: &Path,
    owned: &Ownership,
    report: &mut DeregistrationReport,
) -> Result<()> {
    if !path.is_file() {
        return Ok(());
    }
    let body =
        fs::read_to_string(path).with_context(|| format!("failed to read {}", path.display()))?;
    let mut doc: toml_edit::DocumentMut = body
        .parse()
        .with_context(|| format!("failed to parse existing TOML at {}", path.display()))?;
    let mut changed = false;

    if let Some(servers) = doc.get_mut("mcp_servers").and_then(|i| i.as_table_mut()) {
        let names: Vec<String> = servers.iter().map(|(k, _)| k.to_string()).collect();
        for name in names {
            if owned.is_processkit_server(&name) {
                servers.remove(&name);
                changed = true;
            }
        }
    }

    if let Some(mcp) = doc.get_mut("mcp").and_then(|i| i.as_table_like_mut()) {
        let sidecar: BTreeSet<String> = mcp
            .get(CODEX_PREAUTH_SIDECAR)
            .and_then(|i| i.as_array())
            .map(|a| {
                a.iter()
                    .filter_map(|v| v.as_str().map(String::from))
                    .collect()
            })
            .unwrap_or_default();
        for key in ["allowed_tools", CODEX_PERMISSIONS_SNAPSHOT] {
            if let Some(array) = mcp.get_mut(key).and_then(|i| i.as_array_mut()) {
                let before = array.len();
                array.retain(|v| {
                    v.as_str().is_none_or(|tool| {
                        !sidecar.contains(tool) && !owned.is_processkit_permission(tool)
                    })
                });
                changed |= array.len() != before;
            }
        }
        let sidecar_keys: Vec<String> = mcp
            .iter()
            .map(|(k, _)| k.to_string())
            .filter(|k| k.starts_with(PROCESSKIT_SIDECAR_KEY_PREFIX))
            .collect();
        for key in sidecar_keys {
            mcp.remove(&key);
            changed = true;
        }
    }

    if changed {
        backup_before_change(path, report)?;
        fs::write(path, doc.to_string())
            .with_context(|| format!("failed to write {}", path.display()))?;
        report.changed.push(path.to_path_buf());
    }
    Ok(())
}

fn clean_continue_dir(
    dir: &Path,
    owned: &Ownership,
    report: &mut DeregistrationReport,
) -> Result<()> {
    let Ok(entries) = fs::read_dir(dir) else {
        return Ok(());
    };
    let mut targets: Vec<PathBuf> = entries
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| {
            path.is_file()
                && path.extension().and_then(|e| e.to_str()) == Some("json")
                && path
                    .file_stem()
                    .and_then(|s| s.to_str())
                    .is_some_and(|stem| owned.is_processkit_server(stem))
        })
        .collect();
    targets.sort();
    for path in targets {
        backup_before_change(&path, report)?;
        fs::remove_file(&path).with_context(|| format!("failed to remove {}", path.display()))?;
        report.changed.push(path);
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Read `path` as a JSON object, apply `clean`, and write the result back
/// (after a backup) only when `clean` reports a change. Absent or empty
/// files are left alone.
fn edit_json(
    path: &Path,
    report: &mut DeregistrationReport,
    clean: impl FnOnce(&mut Map<String, Value>) -> Result<bool>,
) -> Result<()> {
    if !path.is_file() {
        return Ok(());
    }
    let body =
        fs::read_to_string(path).with_context(|| format!("failed to read {}", path.display()))?;
    if body.trim().is_empty() {
        return Ok(());
    }
    let mut top: Map<String, Value> = serde_json::from_str(&body)
        .with_context(|| format!("failed to parse existing JSON at {}", path.display()))?;
    if !clean(&mut top)? {
        return Ok(());
    }
    backup_before_change(path, report)?;
    let mut formatted = serde_json::to_string_pretty(&Value::Object(top))
        .with_context(|| format!("failed to serialize {}", path.display()))?;
    if body.ends_with('\n') {
        formatted.push('\n');
    }
    fs::write(path, formatted).with_context(|| format!("failed to write {}", path.display()))?;
    report.changed.push(path.to_path_buf());
    Ok(())
}

/// Copy `path` to the first free `<file>.bak`, `<file>.bak.1`, … name.
fn backup_before_change(path: &Path, report: &mut DeregistrationReport) -> Result<()> {
    let file_name = path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_default();
    let mut backup = path.with_file_name(format!("{file_name}.bak"));
    let mut n = 1;
    while backup.exists() {
        backup = path.with_file_name(format!("{file_name}.bak.{n}"));
        n += 1;
    }
    fs::copy(path, &backup).with_context(|| {
        format!(
            "failed to back up {} to {}",
            path.display(),
            backup.display()
        )
    })?;
    report.backups.push(backup);
    Ok(())
}

fn read_claude_preauth_sidecar(top: &Map<String, Value>) -> (BTreeSet<String>, BTreeSet<String>) {
    let list = |key: &str| -> BTreeSet<String> {
        top.get(CLAUDE_PREAUTH_SIDECAR)
            .and_then(|sidecar| sidecar.get(key))
            .and_then(Value::as_array)
            .map(|a| {
                a.iter()
                    .filter_map(|v| v.as_str().map(String::from))
                    .collect()
            })
            .unwrap_or_default()
    };
    (list("allow"), list("enabled_servers"))
}

/// Keep only the string entries of the array at `path` (object keys from
/// `top`) for which `keep` holds. Non-string entries are kept. Returns
/// whether anything was removed.
fn retain_strings(
    top: &mut Map<String, Value>,
    path: &[&str],
    keep: impl Fn(&str) -> bool,
) -> bool {
    let Some((last, parents)) = path.split_last() else {
        return false;
    };
    let mut object = top;
    for key in parents {
        match object.get_mut(*key) {
            Some(Value::Object(next)) => object = next,
            _ => return false,
        }
    }
    let Some(Value::Array(items)) = object.get_mut(*last) else {
        return false;
    };
    let before = items.len();
    items.retain(|item| item.as_str().is_none_or(&keep));
    items.len() != before
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use tempfile::TempDir;

    fn config(mode: &str, harnesses: &[&str], user_servers: &[&str]) -> AiboxConfig {
        let harness_list = harnesses
            .iter()
            .map(|h| format!(r#""{h}""#))
            .collect::<Vec<_>>()
            .join(", ");
        let mut toml = format!(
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
        );
        for server in user_servers {
            toml.push_str(&format!(
                "\n[[mcp.servers]]\nname = \"{server}\"\ncommand = \"user-cmd\"\n"
            ));
        }
        AiboxConfig::from_str(&toml).expect("valid test config")
    }

    fn harness_only() -> AiboxConfig {
        config(
            "harness-only",
            &["claude", "codex", "cursor", "gemini"],
            &[],
        )
    }

    fn write(root: &Path, rel: &str, body: &str) {
        let path = root.join(rel);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, body).unwrap();
    }

    fn read_json(root: &Path, rel: &str) -> Value {
        serde_json::from_str(&fs::read_to_string(root.join(rel)).unwrap()).unwrap()
    }

    const PK_CLAUDE_HOOK: &str = r#"python3 "$CLAUDE_PROJECT_DIR"/context/skills/processkit/skill-gate/scripts/emit_compliance_contract.py"#;
    const PK_GITROOT_HOOK: &str = r#"python3 "$(git rev-parse --show-toplevel)"/context/skills/processkit/skill-gate/scripts/check_route_task_called.py"#;

    fn gateway_server() -> Value {
        json!({
            "command": "uv",
            "args": ["run", "--script", "context/skills/processkit/processkit-gateway/mcp/server.py"]
        })
    }

    /// A `.claude/settings.json` as aibox <= v0.35.5 left it after a
    /// processkit-mode install, plus user-authored entries.
    fn leaked_claude_settings() -> Value {
        json!({
            "_processkit_managed_keys": {
                "allow": ["mcp__processkit-gateway__*"],
                "enabled_servers": ["processkit-gateway"]
            },
            "enabledMcpjsonServers": ["processkit-gateway", "my-server"],
            "permissions": {
                "allow": ["mcp__processkit-gateway__*", "Bash(cargo test:*)"]
            },
            "theme": "dark",
            "hooks": {
                "SessionStart": [
                    {"_processkit_managed": true, "matcher": "",
                     "hooks": [{"type": "command", "command": PK_CLAUDE_HOOK}]},
                    {"_aibox_attention_managed": true, "matcher": "",
                     "hooks": [{"type": "command", "command": "aibox-agent-signal idle --harness claude --hook-input"}]}
                ],
                "PreToolUse": [
                    {"_processkit_managed": true, "matcher": "Write|Edit",
                     "hooks": [{"type": "command", "command": PK_CLAUDE_HOOK}]}
                ],
                "PostToolUse": [
                    {"matcher": "Bash", "hooks": [{"type": "command", "command": "./my-user-hook.sh"}]}
                ]
            }
        })
    }

    // -- Claude ------------------------------------------------------------

    #[test]
    fn claude_settings_leaked_entries_removed_user_entries_kept() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".claude/settings.json",
            &serde_json::to_string_pretty(&leaked_claude_settings()).unwrap(),
        );

        let report = deregister_processkit(&harness_only(), root).unwrap();
        assert_eq!(report.changed, vec![root.join(".claude/settings.json")]);

        let v = read_json(root, ".claude/settings.json");
        assert!(v.get("_processkit_managed_keys").is_none());
        assert_eq!(v["enabledMcpjsonServers"], json!(["my-server"]));
        assert_eq!(v["permissions"]["allow"], json!(["Bash(cargo test:*)"]));
        assert_eq!(v["theme"], "dark");
        // Processkit hooks gone; the emptied PreToolUse event is dropped.
        assert!(v["hooks"].get("PreToolUse").is_none());
        let session = v["hooks"]["SessionStart"].as_array().unwrap();
        assert_eq!(session.len(), 1);
        assert_eq!(session[0]["_aibox_attention_managed"], true);
        // User hook untouched.
        assert_eq!(
            v["hooks"]["PostToolUse"][0]["hooks"][0]["command"],
            "./my-user-hook.sh"
        );
        assert!(
            !fs::read_to_string(root.join(".claude/settings.json"))
                .unwrap()
                .contains("context/skills/processkit/")
        );
    }

    #[test]
    fn claude_user_hook_calling_unmarked_command_is_kept() {
        // Claude has an ownership marker, so an unmarked entry is the user's
        // even if it mentions a processkit path.
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let body = json!({"hooks": {"Stop": [
            {"matcher": "", "hooks": [{"type": "command", "command": PK_CLAUDE_HOOK}]}
        ]}});
        write(root, ".claude/settings.json", &body.to_string());
        let report = deregister_processkit(&harness_only(), root).unwrap();
        assert!(report.is_empty());
        assert_eq!(read_json(root, ".claude/settings.json"), body);
    }

    #[test]
    fn claude_settings_local_snapshot_and_servers_cleaned() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let body = json!({
            "_aibox_managed_claude_permissions": {
                "allow": ["mcp__processkit-gateway__*", "mcp__my-server__*"],
                "deny": []
            },
            "enabledMcpjsonServers": ["processkit-gateway", "my-server"],
            "permissions": {"allow": [
                "Bash(ls)", "mcp__my-server__*", "mcp__processkit-gateway__*",
                "mcp__processkit-workitem-management__*"
            ]}
        });
        write(root, ".claude/settings.local.json", &body.to_string());
        deregister_processkit(&harness_only(), root).unwrap();
        let v = read_json(root, ".claude/settings.local.json");
        assert_eq!(
            v["_aibox_managed_claude_permissions"]["allow"],
            json!(["mcp__my-server__*"])
        );
        assert_eq!(v["enabledMcpjsonServers"], json!(["my-server"]));
        assert_eq!(
            v["permissions"]["allow"],
            json!(["Bash(ls)", "mcp__my-server__*"])
        );
    }

    #[test]
    fn user_declared_processkit_named_server_is_kept() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let cfg = config("harness-only", &["claude"], &["processkit-mine"]);
        write(
            root,
            ".mcp.json",
            &json!({"mcpServers": {
                "processkit-gateway": gateway_server(),
                "processkit-mine": {"command": "user-cmd"}
            }})
            .to_string(),
        );
        write(
            root,
            ".claude/settings.local.json",
            &json!({"permissions": {"allow": ["mcp__processkit-mine__*", "mcp__processkit-gateway__*"]}})
                .to_string(),
        );
        deregister_processkit(&cfg, root).unwrap();
        let mcp = read_json(root, ".mcp.json");
        assert!(mcp["mcpServers"].get("processkit-gateway").is_none());
        assert!(mcp["mcpServers"].get("processkit-mine").is_some());
        assert_eq!(
            read_json(root, ".claude/settings.local.json")["permissions"]["allow"],
            json!(["mcp__processkit-mine__*"])
        );
    }

    // -- Codex -------------------------------------------------------------

    fn leaked_codex_hooks() -> Value {
        json!({"hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command":
                format!("aibox-agent-signal idle --harness codex --hook-input >/dev/null 2>&1 || true; {PK_GITROOT_HOOK}")}]}],
            "PreToolUse": [
                {"hooks": [{"type": "command", "command": PK_GITROOT_HOOK}]},
                {"matcher": "Bash", "hooks": [{"type": "command", "command": "./user-pre.sh"}]}
            ],
            "Stop": [{"hooks": [
                {"type": "command", "command": "aibox-agent-signal done --harness codex --hook-input"},
                {"type": "command", "command": PK_GITROOT_HOOK}
            ]}]
        }})
    }

    #[test]
    fn codex_hooks_leaked_handlers_removed_user_handlers_kept() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(root, ".codex/hooks.json", &leaked_codex_hooks().to_string());
        deregister_processkit(&harness_only(), root).unwrap();
        let v = read_json(root, ".codex/hooks.json");
        assert!(v["hooks"].get("SessionStart").is_none(), "{v}");
        assert_eq!(
            v["hooks"]["PreToolUse"],
            json!([{"matcher": "Bash", "hooks": [{"type": "command", "command": "./user-pre.sh"}]}])
        );
        assert_eq!(
            v["hooks"]["Stop"],
            json!([{"hooks": [{"type": "command", "command": "aibox-agent-signal done --harness codex --hook-input"}]}])
        );
    }

    #[test]
    fn codex_config_toml_servers_and_tools_cleaned() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".codex/config.toml",
            r#"sandbox_mode = "workspace-write" # user comment
[mcp_servers.processkit-gateway]
command = "uv"

[mcp_servers.processkit-gateway.env]
PROCESSKIT_MCP_MODE = "gateway"

[mcp_servers.my-server]
command = "mine"

[mcp]
allowed_tools = ["mcp__processkit-gateway__*", "mcp__my-server__*", "user-tool"]
_aibox_managed_allowed_tools = ["mcp__my-server__*", "mcp__processkit-gateway__*"]
_processkit_managed_allowed_tools = ["mcp__processkit-gateway__*"]
"#,
        );
        deregister_processkit(&harness_only(), root).unwrap();
        let body = fs::read_to_string(root.join(".codex/config.toml")).unwrap();
        assert!(!body.contains("processkit"), "{body}");
        assert!(body.contains("# user comment"));
        assert!(body.contains("[mcp_servers.my-server]"));
        let doc: toml_edit::DocumentMut = body.parse().unwrap();
        let tools: Vec<&str> = doc["mcp"]["allowed_tools"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|v| v.as_str())
            .collect();
        assert_eq!(tools, ["mcp__my-server__*", "user-tool"]);
    }

    // -- Cursor ------------------------------------------------------------

    #[test]
    fn cursor_files_leaked_entries_removed_user_entries_kept() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".cursor/hooks.json",
            &json!({"version": 1, "hooks": {
                "preToolUse": [
                    {"command": PK_GITROOT_HOOK, "description": "processkit: block", "alwaysApprove": false},
                    {"command": "./user-cursor.sh"}
                ],
                "beforeMCPExecution": [
                    {"command": PK_GITROOT_HOOK, "description": "processkit: gate", "alwaysApprove": false}
                ],
                "stop": [{"command": "aibox-agent-signal done --harness cursor --hook-input"}]
            }})
            .to_string(),
        );
        write(
            root,
            ".cursor/mcp.json",
            &json!({"mcpServers": {"processkit-gateway": gateway_server(), "mine": {"command": "x"}}})
                .to_string(),
        );
        write(
            root,
            ".cursor/settings.json",
            &json!({"allowedMcpServers": ["processkit-gateway", "mine"], "other": 1}).to_string(),
        );
        deregister_processkit(&harness_only(), root).unwrap();

        let hooks = read_json(root, ".cursor/hooks.json");
        assert_eq!(hooks["version"], 1);
        assert_eq!(
            hooks["hooks"]["preToolUse"],
            json!([{"command": "./user-cursor.sh"}])
        );
        assert!(hooks["hooks"].get("beforeMCPExecution").is_none());
        assert!(hooks["hooks"].get("stop").is_some());
        assert_eq!(
            read_json(root, ".cursor/mcp.json"),
            json!({"mcpServers": {"mine": {"command": "x"}}})
        );
        assert_eq!(
            read_json(root, ".cursor/settings.json"),
            json!({"allowedMcpServers": ["mine"], "other": 1})
        );
    }

    // -- Gemini, .mcp.json, Continue ----------------------------------------

    #[test]
    fn mcp_json_gemini_and_continue_cleaned() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".mcp.json",
            &json!({"mcpServers": {"processkit-gateway": gateway_server()}}).to_string(),
        );
        write(
            root,
            ".gemini/settings.json",
            &json!({"theme": "x", "mcpServers": {"processkit-gateway": gateway_server(), "mine": {"command": "y"}}})
                .to_string(),
        );
        write(root, ".continue/mcpServers/processkit-gateway.json", "{}");
        write(root, ".continue/mcpServers/mine.json", "{}");
        let report = deregister_processkit(&harness_only(), root).unwrap();
        assert_eq!(report.changed.len(), 3);

        assert_eq!(read_json(root, ".mcp.json"), json!({"mcpServers": {}}));
        assert_eq!(
            read_json(root, ".gemini/settings.json"),
            json!({"theme": "x", "mcpServers": {"mine": {"command": "y"}}})
        );
        assert!(
            !root
                .join(".continue/mcpServers/processkit-gateway.json")
                .exists()
        );
        assert!(
            root.join(".continue/mcpServers/processkit-gateway.json.bak")
                .exists()
        );
        assert!(root.join(".continue/mcpServers/mine.json").exists());
    }

    // -- Backups and idempotency ---------------------------------------------

    #[test]
    fn backup_written_before_first_change_and_never_overwritten() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let original = serde_json::to_string_pretty(&leaked_claude_settings()).unwrap();
        write(root, ".claude/settings.json", &original);
        write(root, ".claude/settings.json.bak", "older backup");

        let report = deregister_processkit(&harness_only(), root).unwrap();
        assert_eq!(
            report.backups,
            vec![root.join(".claude/settings.json.bak.1")]
        );
        assert_eq!(
            fs::read_to_string(root.join(".claude/settings.json.bak")).unwrap(),
            "older backup"
        );
        assert_eq!(
            fs::read_to_string(root.join(".claude/settings.json.bak.1")).unwrap(),
            original
        );
    }

    #[test]
    fn deregistration_is_idempotent() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".claude/settings.json",
            &leaked_claude_settings().to_string(),
        );
        write(root, ".codex/hooks.json", &leaked_codex_hooks().to_string());
        write(
            root,
            ".mcp.json",
            &json!({"mcpServers": {"processkit-gateway": gateway_server()}}).to_string(),
        );

        let first = deregister_processkit(&harness_only(), root).unwrap();
        assert_eq!(first.changed.len(), 3);
        let snapshot: Vec<String> = [".claude/settings.json", ".codex/hooks.json", ".mcp.json"]
            .iter()
            .map(|rel| fs::read_to_string(root.join(rel)).unwrap())
            .collect();

        let second = deregister_processkit(&harness_only(), root).unwrap();
        assert!(second.is_empty(), "{second:?}");
        assert!(second.backups.is_empty());
        let after: Vec<String> = [".claude/settings.json", ".codex/hooks.json", ".mcp.json"]
            .iter()
            .map(|rel| fs::read_to_string(root.join(rel)).unwrap())
            .collect();
        assert_eq!(snapshot, after);
        assert!(!root.join(".claude/settings.json.bak.1").exists());
    }

    #[test]
    fn clean_project_is_not_rewritten() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let body =
            r#"{"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"x"}]}]}}"#;
        write(root, ".claude/settings.json", body);
        let report = deregister_processkit(&harness_only(), root).unwrap();
        assert!(report.is_empty());
        assert_eq!(
            fs::read_to_string(root.join(".claude/settings.json")).unwrap(),
            body
        );
        assert!(!root.join(".claude/settings.json.bak").exists());
    }

    // -- Generated processkit files (command adapters, Cursor rule) --------

    const PK_COMMAND_SOURCE: &str =
        "context/skills/processkit/status-briefing/commands/pk-resume.md";

    /// Install a processkit command source and the compliance contract, then
    /// let aibox generate the adapters and the Cursor rule exactly as a
    /// processkit-mode apply does.
    fn generate_processkit_files(root: &Path) {
        write(
            root,
            PK_COMMAND_SOURCE,
            "---\ndescription: Resume the session\nargument-hint: \"\"\n---\n\nRun the resume workflow.\n",
        );
        write(
            root,
            crate::compliance::COMPLIANCE_CONTRACT_REL,
            "# Compliance contract\n",
        );
        let pk = AiboxConfig::from_str(
            r#"
[aibox]
version = "0.35.5"

[container]
name = "test"

[ai]
harnesses = ["claude", "codex", "cursor", "gemini", "opencode"]

[processkit]
version = "v0.28.8"
"#,
        )
        .unwrap();
        crate::harness_commands::sync_harness_commands(root, &pk).unwrap();
        crate::compliance::write_cursor_compliance_rules(&pk, root).unwrap();
    }

    const ADAPTERS: &[&str] = &[
        ".claude/skills/pk-resume/SKILL.md",
        ".agents/skills/pk-resume/SKILL.md",
        ".aibox-home/.codex/prompts/pk-resume.md",
        ".cursor/commands/pk-resume.md",
        ".gemini/commands/pk-resume.toml",
        ".opencode/commands/pk-resume.md",
        ".cursor/rules/processkit-compliance.md",
    ];

    #[test]
    fn generated_adapters_and_cursor_rule_move_to_backup_dir() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        generate_processkit_files(root);
        for rel in ADAPTERS {
            assert!(root.join(rel).is_file(), "fixture generated {rel}");
        }
        write(root, ".claude/skills/my-skill/SKILL.md", "user skill\n");
        write(root, ".cursor/commands/mine.md", "user command\n");

        let report = deregister_processkit(&harness_only(), root).unwrap();
        let backup = report.backup_dir.clone().expect("files moved");
        assert!(backup.starts_with(root.join(".aibox/backup")));
        assert_eq!(report.moved.len(), ADAPTERS.len(), "{report:?}");
        for rel in ADAPTERS {
            assert!(!root.join(rel).exists(), "{rel} moved out");
            assert!(
                backup.join(rel).is_file(),
                "{rel} kept in {}",
                backup.display()
            );
        }
        // Emptied per-command directories go; user files and dirs stay.
        assert!(!root.join(".claude/skills/pk-resume").exists());
        assert!(root.join(".claude/skills/my-skill/SKILL.md").is_file());
        assert!(root.join(".cursor/commands/mine.md").is_file());
        assert!(report.kept_modified.is_empty() && report.kept_unverifiable.is_empty());

        // Idempotent: nothing left to move, no new backup directory.
        let again = deregister_processkit(&harness_only(), root).unwrap();
        assert!(again.is_empty() && again.backup_dir.is_none(), "{again:?}");
        assert_eq!(fs::read_dir(root.join(".aibox/backup")).unwrap().count(), 1);
    }

    #[test]
    fn edited_adapters_and_rule_are_kept_and_reported() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        generate_processkit_files(root);
        let edited = [
            ".claude/skills/pk-resume/SKILL.md",
            ".cursor/rules/processkit-compliance.md",
        ];
        for rel in edited {
            let mut body = fs::read_to_string(root.join(rel)).unwrap();
            body.push_str("\nmy local change\n");
            fs::write(root.join(rel), body).unwrap();
        }

        let report = deregister_processkit(&harness_only(), root).unwrap();
        for rel in edited {
            assert!(root.join(rel).is_file(), "{rel} kept");
            assert!(report.kept_modified.contains(&root.join(rel)), "{report:?}");
        }
        assert_eq!(report.moved.len(), ADAPTERS.len() - edited.len());
    }

    #[test]
    fn adapters_without_a_processkit_source_are_not_removed() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        generate_processkit_files(root);
        // No processkit source left to prove ownership.
        fs::remove_file(root.join(PK_COMMAND_SOURCE)).unwrap();
        fs::remove_file(root.join(crate::compliance::COMPLIANCE_CONTRACT_REL)).unwrap();

        let report = deregister_processkit(&harness_only(), root).unwrap();
        assert!(
            report.moved.is_empty() && report.backup_dir.is_none(),
            "{report:?}"
        );
        for rel in ADAPTERS {
            assert!(root.join(rel).is_file(), "{rel} kept");
            assert!(
                report.kept_unverifiable.contains(&root.join(rel)),
                "{rel}: {report:?}"
            );
        }
    }

    #[test]
    fn adapter_proven_by_template_mirror_source_is_moved() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        generate_processkit_files(root);
        // Live content gone, but the immutable mirror still holds the source.
        let mirror = format!("{TEMPLATES_PROCESSKIT_DIR}/v0.28.8/{PK_COMMAND_SOURCE}");
        write(
            root,
            &mirror,
            &fs::read_to_string(root.join(PK_COMMAND_SOURCE)).unwrap(),
        );
        fs::remove_file(root.join(PK_COMMAND_SOURCE)).unwrap();

        let report = deregister_processkit(&harness_only(), root).unwrap();
        assert!(!root.join(".claude/skills/pk-resume/SKILL.md").exists());
        assert!(
            report
                .moved
                .contains(&root.join(".claude/skills/pk-resume/SKILL.md"))
        );
    }
}
