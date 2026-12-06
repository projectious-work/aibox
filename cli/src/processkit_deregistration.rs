//! processkit deregistration — remove the processkit hooks, MCP servers,
//! permissions and sidecar keys that aibox registered in harness
//! configuration files, and move the files it generated from processkit,
//! for projects in `[context] mode = "harness-only"`.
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
//! An entry is removed only when aibox can prove it wrote it. Names alone
//! are never proof: a user may call a server `processkit-mine`.
//!
//! | File | Removed | Proof |
//! |------|---------|-------|
//! | `.mcp.json`, `.cursor/mcp.json`, `.gemini/settings.json` | `mcpServers` entries | `command` or `args` run a script under `context/skills/processkit/` (every processkit server aibox registers, the gateway included) |
//! | `.codex/config.toml` | `[mcp_servers.<name>]` tables | as above |
//! | `.continue/mcpServers/<name>.json` | the file (moved to the backup dir) | as above |
//! | `.codex/config.toml` `[mcp]` | `allowed_tools` entries | listed in `_processkit_managed_allowed_tools`, or listed in `_aibox_managed_allowed_tools` and targeting an `mcp__processkit*` server |
//! | `.claude/settings.json` | `permissions.allow`, `enabledMcpjsonServers` entries | listed in the `_processkit_managed_keys` sidecar; servers also when removed from an MCP file in this run |
//! | `.claude/settings.local.json` | `permissions.allow` / `permissions.deny` entries | listed in `_aibox_managed_claude_permissions` and targeting an `mcp__processkit*` server |
//! | `.claude/settings.local.json` `enabledMcpjsonServers`, `.cursor/settings.json` `allowedMcpServers` | entries | the server was removed from an MCP file in this run |
//! | `.claude/settings*.json` | hook entries | marked `_processkit_managed: true` |
//! | `.codex/hooks.json`, `.cursor/hooks.json` | hook handlers | the command runs a script under `context/skills/processkit/` |
//! | any of the above | top-level / `[mcp]` keys starting `_processkit` | aibox's own sidecar keys |
//!
//! `permissions.deny` and `permissions.ask` entries are never touched unless
//! aibox's snapshot lists them: removing a user's deny would loosen
//! permissions. A server declared in `aibox.toml` or `.aibox-local.toml`
//! `[mcp.servers]` is never removed, and neither are its permissions.
//!
//! A hook group or event left empty *by this removal* is removed too.
//!
//! ## Formatting
//!
//! JSON files are rewritten with two-space indentation and keys in sorted
//! order, the format every aibox JSON writer uses. (`serde_json`'s
//! `preserve_order` would keep the user's key order, but it also changes
//! the key order of every file aibox generates in processkit mode, so it is
//! not enabled.) `.codex/config.toml` is edited in place with `toml_edit`:
//! formatting and comments are kept, and a comment directly above a removed
//! table moves to the next table (or the end of the file).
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
//! ## Backups and failures
//!
//! Before the first change to a JSON or TOML file, its current content is
//! copied to `<file>.bak` (or `<file>.bak.N` when a backup already exists, so
//! an older backup is never overwritten); the new content is then written to
//! a temporary file in the same directory and renamed over the original.
//! Whole files are not deleted: they move, with their project-relative path,
//! into one directory per run, `.aibox/backup/<UTC timestamp>/`.
//!
//! A file that cannot be read or parsed (for example JSON with comments) is
//! skipped and reported in [`DeregistrationReport::skipped`]; the other
//! files are still cleaned.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use serde_json::{Map, Value};

use crate::config::AiboxConfig;
use crate::processkit_vocab::{
    PROCESSKIT_HOOK_MANAGED_MARKER, PROCESSKIT_LIVE_SKILLS_PREFIX,
    PROCESSKIT_MCP_PERMISSION_PREFIX, PROCESSKIT_SIDECAR_KEY_PREFIX, TEMPLATES_PROCESSKIT_DIR,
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
    /// Files rewritten, in processing order.
    pub changed: Vec<PathBuf>,
    /// Backups written before the first change to each file.
    pub backups: Vec<PathBuf>,
    /// Files moved into [`Self::backup_dir`].
    pub moved: Vec<PathBuf>,
    /// The `.aibox/backup/<UTC>/` directory of this run, when files moved.
    pub backup_dir: Option<PathBuf>,
    /// Processkit-generated files kept because the user changed them.
    pub kept_modified: Vec<PathBuf>,
    /// Files kept because no processkit source proves their origin.
    pub kept_unverifiable: Vec<PathBuf>,
    /// Files the cleanup could not process, with the reason. Their cleanup
    /// is incomplete; every other file was still processed.
    pub skipped: Vec<(PathBuf, String)>,
}

impl DeregistrationReport {
    /// Nothing was changed or moved.
    pub fn is_empty(&self) -> bool {
        self.changed.is_empty() && self.moved.is_empty()
    }

    /// Record a per-file failure and carry on with the next file.
    fn record(&mut self, path: &Path, result: Result<()>) {
        if let Err(e) = result {
            self.skipped.push((path.to_path_buf(), format!("{e:#}")));
        }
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
/// files and move the files it generated from processkit. Callers run this
/// only when processkit is not selected (`!config.processkit_enabled()`).
///
/// Files of harnesses that are not enabled are cleaned too: the harness
/// still reads them if the user starts it. A file that fails is reported in
/// [`DeregistrationReport::skipped`] and the remaining files are processed.
pub fn deregister_processkit(config: &AiboxConfig, project_root: &Path) -> DeregistrationReport {
    let owned = Ownership::from_config(config);
    let mut report = DeregistrationReport::default();
    let mut backup = BackupDir::new(project_root);
    // MCP servers removed in this run, by name; settings lists that name
    // servers are cleaned only of these (or of sidecar-listed names).
    let mut removed_servers = BTreeSet::new();

    // 1. MCP server registrations.
    for rel in [".mcp.json", ".cursor/mcp.json", ".gemini/settings.json"] {
        let path = project_root.join(rel);
        let result = edit_json(&path, &mut report, |top| {
            Ok(owned.clean_mcp_servers(top, &mut removed_servers))
        });
        report.record(&path, result);
    }
    let path = project_root.join(".codex/config.toml");
    let result = edit_codex_config(&path, &owned, &mut removed_servers, &mut report);
    report.record(&path, result);
    let path = project_root.join(".continue/mcpServers");
    let result = move_continue_servers(
        project_root,
        &path,
        &owned,
        &mut removed_servers,
        &mut backup,
        &mut report,
    );
    report.record(&path, result);

    // 2. Permissions, enabled-server lists and hooks.
    for (rel, local) in [
        (".claude/settings.json", false),
        (".claude/settings.local.json", true),
    ] {
        let path = project_root.join(rel);
        let result = edit_json(&path, &mut report, |top| {
            Ok(owned.clean_claude_settings(top, local, &removed_servers))
        });
        report.record(&path, result);
    }
    let path = project_root.join(".cursor/settings.json");
    let result = edit_json(&path, &mut report, |top| {
        Ok(retain_strings(top, &["allowedMcpServers"], |name| {
            !removed_servers.contains(name)
        }))
    });
    report.record(&path, result);
    let path = project_root.join(".codex/hooks.json");
    let result = edit_json(&path, &mut report, |top| Ok(clean_grouped_hooks(top)));
    report.record(&path, result);
    let path = project_root.join(".cursor/hooks.json");
    let result = edit_json(&path, &mut report, |top| Ok(clean_flat_hooks(top)));
    report.record(&path, result);

    // 3. Whole files generated from processkit content.
    match crate::harness_commands::remove_processkit_adapters(project_root, &mut backup) {
        Ok(adapters) => {
            report.moved.extend(adapters.moved);
            report.kept_modified.extend(adapters.modified);
            report.kept_unverifiable.extend(adapters.unverifiable);
            report.skipped.extend(adapters.skipped);
        }
        Err(e) => report.skipped.push((
            project_root.to_path_buf(),
            format!("command adapters: {e:#}"),
        )),
    }
    let rule = project_root
        .join(".cursor")
        .join("rules")
        .join("processkit-compliance.md");
    let result = move_cursor_compliance_rule(project_root, &mut backup, &mut report);
    report.record(&rule, result);
    report.backup_dir = backup.used_dir();

    report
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

    /// An MCP server registration aibox wrote for processkit: its command
    /// or an argument runs a script under `context/skills/processkit/`.
    fn is_processkit_server<'a>(
        &self,
        name: &str,
        command: Option<&'a str>,
        args: impl IntoIterator<Item = &'a str>,
    ) -> bool {
        !self.user_servers.contains(name)
            && command
                .into_iter()
                .chain(args)
                .any(|part| part.contains(PROCESSKIT_LIVE_SKILLS_PREFIX))
    }

    fn is_processkit_server_json(&self, name: &str, entry: &Value) -> bool {
        let args = entry
            .get("args")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str);
        self.is_processkit_server(name, entry.get("command").and_then(Value::as_str), args)
    }

    /// `mcp__processkit-<server>__<tool>` targets a processkit MCP server
    /// unless `<server>` is one the user declares. Only consulted for
    /// entries an aibox snapshot lists.
    fn targets_processkit_server(&self, entry: &str) -> bool {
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
    fn clean_claude_settings(
        &self,
        top: &mut Map<String, Value>,
        local: bool,
        removed_servers: &BTreeSet<String>,
    ) -> bool {
        let mut changed = clean_marked_claude_hooks(top);

        // preauth.rs sidecar: the values it lists were merged by aibox.
        let (sidecar_allow, sidecar_servers) = read_claude_preauth_sidecar(top);
        changed |= retain_strings(top, &["permissions", "allow"], |entry| {
            !sidecar_allow.contains(entry)
        });
        changed |= retain_strings(top, &["enabledMcpjsonServers"], |name| {
            !sidecar_servers.contains(name) && !(local && removed_servers.contains(name))
        });

        if local {
            // mcp_registration.rs snapshot of the permissions it generated:
            // drop the processkit ones from the snapshot and, only those, from
            // the visible lists.
            for list in ["allow", "deny"] {
                let listed: BTreeSet<String> =
                    read_strings(top, &[CLAUDE_LOCAL_PERMISSIONS_SNAPSHOT, list])
                        .into_iter()
                        .filter(|entry| self.targets_processkit_server(entry))
                        .collect();
                if listed.is_empty() {
                    continue;
                }
                retain_strings(top, &[CLAUDE_LOCAL_PERMISSIONS_SNAPSHOT, list], |entry| {
                    !listed.contains(entry)
                });
                retain_strings(top, &["permissions", list], |entry| !listed.contains(entry));
                changed = true;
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

    fn clean_mcp_servers(
        &self,
        top: &mut Map<String, Value>,
        removed_servers: &mut BTreeSet<String>,
    ) -> bool {
        let Some(Value::Object(servers)) = top.get_mut("mcpServers") else {
            return false;
        };
        let doomed: Vec<String> = servers
            .iter()
            .filter(|(name, entry)| self.is_processkit_server_json(name, entry))
            .map(|(name, _)| name.clone())
            .collect();
        for name in &doomed {
            servers.remove(name);
        }
        removed_servers.extend(doomed.iter().cloned());
        !doomed.is_empty()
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
    removed_servers: &mut BTreeSet<String>,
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

    let doomed: Vec<String> = doc
        .get("mcp_servers")
        .and_then(|i| i.as_table_like())
        .map(|servers| {
            servers
                .iter()
                .filter(|(name, item)| {
                    let command = item.get("command").and_then(|v| v.as_str());
                    let args = item
                        .get("args")
                        .and_then(|v| v.as_array())
                        .into_iter()
                        .flatten()
                        .filter_map(|v| v.as_str());
                    owned.is_processkit_server(name, command, args)
                })
                .map(|(name, _)| name.to_string())
                .collect()
        })
        .unwrap_or_default();
    if !doomed.is_empty() {
        remove_tables_keeping_comments(
            &mut doc,
            &doomed
                .iter()
                .map(|name| vec!["mcp_servers".to_string(), name.clone()])
                .collect::<Vec<_>>(),
        );
        removed_servers.extend(doomed);
        changed = true;
    }

    if let Some(mcp) = doc.get_mut("mcp").and_then(|i| i.as_table_like_mut()) {
        let strings = |key: &str| -> BTreeSet<String> {
            mcp.get(key)
                .and_then(|i| i.as_array())
                .map(|a| {
                    a.iter()
                        .filter_map(|v| v.as_str().map(String::from))
                        .collect()
                })
                .unwrap_or_default()
        };
        // Written by preauth.rs: every listed tool is aibox's.
        let mut aibox_tools = strings(CODEX_PREAUTH_SIDECAR);
        // Written by mcp_registration.rs: listed processkit tools are aibox's.
        aibox_tools.extend(
            strings(CODEX_PERMISSIONS_SNAPSHOT)
                .into_iter()
                .filter(|tool| owned.targets_processkit_server(tool)),
        );
        for key in ["allowed_tools", CODEX_PERMISSIONS_SNAPSHOT] {
            if let Some(array) = mcp.get_mut(key).and_then(|i| i.as_array_mut()) {
                let before = array.len();
                array.retain(|v| v.as_str().is_none_or(|tool| !aibox_tools.contains(tool)));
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
        write_atomic(path, doc.to_string().as_bytes())?;
        report.changed.push(path.to_path_buf());
    }
    Ok(())
}

/// Remove the tables at `paths`. Comment lines in a removed table's header
/// prefix (and its sub-tables' prefixes) are not aibox's, so they move to
/// the next remaining table in document order, or to the end of the file.
fn remove_tables_keeping_comments(doc: &mut toml_edit::DocumentMut, paths: &[Vec<String>]) {
    fn collect(
        table: &toml_edit::Table,
        path: &mut Vec<String>,
        out: &mut Vec<(isize, Vec<String>, String)>,
    ) {
        for (key, item) in table.iter() {
            let Some(sub) = item.as_table() else { continue };
            path.push(key.to_string());
            if let Some(position) = sub.position()
                && !sub.is_implicit()
            {
                let prefix = sub
                    .decor()
                    .prefix()
                    .and_then(|raw| raw.as_str())
                    .unwrap_or_default();
                let comments = if prefix.contains('#') {
                    prefix.to_string()
                } else {
                    String::new()
                };
                out.push((position, path.clone(), comments));
            }
            collect(sub, path, out);
            path.pop();
        }
    }
    let mut tables = Vec::new();
    collect(doc.as_table(), &mut Vec::new(), &mut tables);
    tables.sort_by_key(|(position, _, _)| *position);

    let is_removed = |path: &[String]| paths.iter().any(|removed| path.starts_with(removed));
    let mut carried = String::new();
    let mut moved_to: BTreeMap<Vec<String>, String> = BTreeMap::new();
    for (_, path, comments) in &tables {
        if is_removed(path) {
            carried.push_str(comments);
        } else if !carried.is_empty() {
            moved_to.insert(path.clone(), std::mem::take(&mut carried));
        }
    }

    for removed in paths {
        let (last, parents) = removed.split_last().expect("non-empty table path");
        if let Some(table) = table_at_mut(doc.as_table_mut(), parents) {
            table.remove(last);
        }
    }

    for (path, comments) in moved_to {
        if let Some(table) = table_at_mut(doc.as_table_mut(), &path) {
            let existing = table
                .decor()
                .prefix()
                .and_then(|raw| raw.as_str())
                .unwrap_or_default()
                .to_string();
            table
                .decor_mut()
                .set_prefix(format!("{comments}{existing}"));
        }
    }
    if !carried.is_empty() {
        let trailing = doc.trailing().as_str().unwrap_or_default().to_string();
        doc.set_trailing(format!("{trailing}{carried}"));
    }
}

fn table_at_mut<'a>(
    table: &'a mut toml_edit::Table,
    path: &[String],
) -> Option<&'a mut toml_edit::Table> {
    match path.split_first() {
        None => Some(table),
        Some((key, rest)) => table_at_mut(table.get_mut(key)?.as_table_mut()?, rest),
    }
}

/// Continue registers one server per file; aibox-registered processkit
/// server files move to the backup directory.
fn move_continue_servers(
    project_root: &Path,
    dir: &Path,
    owned: &Ownership,
    removed_servers: &mut BTreeSet<String>,
    backup: &mut BackupDir,
    report: &mut DeregistrationReport,
) -> Result<()> {
    let Ok(entries) = fs::read_dir(dir) else {
        return Ok(());
    };
    let mut files: Vec<PathBuf> = entries
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| path.is_file() && path.extension().and_then(|e| e.to_str()) == Some("json"))
        .collect();
    files.sort();
    for path in files {
        let Some(stem) = path.file_stem().and_then(|s| s.to_str()).map(String::from) else {
            continue;
        };
        let parsed = fs::read_to_string(&path)
            .map_err(anyhow::Error::from)
            .and_then(|body| serde_json::from_str::<Value>(&body).map_err(anyhow::Error::from));
        let entry = match parsed {
            Ok(entry) => entry,
            Err(e) => {
                report.skipped.push((path.clone(), format!("{e:#}")));
                continue;
            }
        };
        let name = entry
            .get("name")
            .and_then(Value::as_str)
            .unwrap_or(&stem)
            .to_string();
        if owned.is_processkit_server_json(&name, &entry) {
            backup.move_in(project_root, &path)?;
            removed_servers.insert(name);
            report.moved.push(path);
        }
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
    let mut formatted = serde_json::to_string_pretty(&Value::Object(top))
        .with_context(|| format!("failed to serialize {}", path.display()))?;
    if body.ends_with('\n') {
        formatted.push('\n');
    }
    backup_before_change(path, report)?;
    write_atomic(path, formatted.as_bytes())?;
    report.changed.push(path.to_path_buf());
    Ok(())
}

/// Write `content` to a temporary file next to `path`, then rename it over
/// `path`, so a crash never leaves a half-written harness file.
fn write_atomic(path: &Path, content: &[u8]) -> Result<()> {
    let file_name = path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_default();
    let tmp = path.with_file_name(format!(".{file_name}.aibox-tmp"));
    fs::write(&tmp, content).with_context(|| format!("failed to write {}", tmp.display()))?;
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(e).with_context(|| format!("failed to replace {}", path.display()));
    }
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
    (
        read_strings(top, &[CLAUDE_PREAUTH_SIDECAR, "allow"])
            .into_iter()
            .collect(),
        read_strings(top, &[CLAUDE_PREAUTH_SIDECAR, "enabled_servers"])
            .into_iter()
            .collect(),
    )
}

/// The string entries of the array at `path` (object keys from `top`).
fn read_strings(top: &Map<String, Value>, path: &[&str]) -> Vec<String> {
    let mut value = None;
    let mut object = Some(top);
    for key in path {
        value = object.and_then(|o| o.get(*key));
        object = value.and_then(Value::as_object);
    }
    value
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter_map(|v| v.as_str().map(String::from))
                .collect()
        })
        .unwrap_or_default()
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

        let report = deregister_processkit(&harness_only(), root);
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
        let report = deregister_processkit(&harness_only(), root);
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
        // The gateway registration aibox wrote, removed in the same run.
        write(
            root,
            ".mcp.json",
            &json!({"mcpServers": {"processkit-gateway": gateway_server()}}).to_string(),
        );
        deregister_processkit(&harness_only(), root);
        let v = read_json(root, ".claude/settings.local.json");
        assert_eq!(
            v["_aibox_managed_claude_permissions"]["allow"],
            json!(["mcp__my-server__*"])
        );
        assert_eq!(v["enabledMcpjsonServers"], json!(["my-server"]));
        // Only the snapshot-listed processkit permission goes; an unlisted
        // one is not provably aibox's and stays.
        assert_eq!(
            v["permissions"]["allow"],
            json!([
                "Bash(ls)",
                "mcp__my-server__*",
                "mcp__processkit-workitem-management__*"
            ])
        );
    }

    #[test]
    fn user_declared_processkit_named_server_is_kept() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        // Declared in [mcp.servers] even though it runs a processkit path.
        let cfg = config("harness-only", &["claude"], &["processkit-mine"]);
        write(
            root,
            ".mcp.json",
            &json!({"mcpServers": {
                "processkit-gateway": gateway_server(),
                "processkit-mine": {"command": "python3", "args": ["context/skills/processkit/mine/server.py"]}
            }})
            .to_string(),
        );
        write(
            root,
            ".claude/settings.local.json",
            &json!({
                "_aibox_managed_claude_permissions": {"allow": ["mcp__processkit-mine__*", "mcp__processkit-gateway__*"]},
                "permissions": {"allow": ["mcp__processkit-mine__*", "mcp__processkit-gateway__*"]}
            })
            .to_string(),
        );
        deregister_processkit(&cfg, root);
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
        deregister_processkit(&harness_only(), root);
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
args = ["run", "--script", "/workspace/context/skills/processkit/processkit-gateway/mcp/server.py"]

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
        deregister_processkit(&harness_only(), root);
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
        deregister_processkit(&harness_only(), root);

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
        let mut continue_entry = gateway_server();
        continue_entry["name"] = json!("processkit-gateway");
        write(
            root,
            ".continue/mcpServers/processkit-gateway.json",
            &continue_entry.to_string(),
        );
        write(
            root,
            ".continue/mcpServers/mine.json",
            r#"{"name": "mine", "command": "x"}"#,
        );
        // Named like processkit, but nothing aibox wrote: kept.
        write(
            root,
            ".continue/mcpServers/processkit-notes.json",
            r#"{"name": "processkit-notes", "command": "my-notes"}"#,
        );
        let report = deregister_processkit(&harness_only(), root);
        assert_eq!(report.changed.len(), 2);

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
        let backup = report.backup_dir.expect("continue file moved");
        assert!(
            backup
                .join(".continue/mcpServers/processkit-gateway.json")
                .is_file()
        );
        assert!(root.join(".continue/mcpServers/mine.json").exists());
        assert!(
            root.join(".continue/mcpServers/processkit-notes.json")
                .exists()
        );
    }

    // -- Backups and idempotency ---------------------------------------------

    #[test]
    fn backup_written_before_first_change_and_never_overwritten() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let original = serde_json::to_string_pretty(&leaked_claude_settings()).unwrap();
        write(root, ".claude/settings.json", &original);
        write(root, ".claude/settings.json.bak", "older backup");

        let report = deregister_processkit(&harness_only(), root);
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

        let first = deregister_processkit(&harness_only(), root);
        assert_eq!(first.changed.len(), 3);
        let snapshot: Vec<String> = [".claude/settings.json", ".codex/hooks.json", ".mcp.json"]
            .iter()
            .map(|rel| fs::read_to_string(root.join(rel)).unwrap())
            .collect();

        let second = deregister_processkit(&harness_only(), root);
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
        let report = deregister_processkit(&harness_only(), root);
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

        let report = deregister_processkit(&harness_only(), root);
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
        let again = deregister_processkit(&harness_only(), root);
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

        let report = deregister_processkit(&harness_only(), root);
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

        let report = deregister_processkit(&harness_only(), root);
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

        let report = deregister_processkit(&harness_only(), root);
        assert!(!root.join(".claude/skills/pk-resume/SKILL.md").exists());
        assert!(
            report
                .moved
                .contains(&root.join(".claude/skills/pk-resume/SKILL.md"))
        );
    }

    // -- Review findings: unmarked user content survives ---------------------

    /// The reviewer's reproduction: a hand-written `processkit-mine` server
    /// (with a TOML comment), a user `allow` for it and a user `deny` for a
    /// gateway tool must all survive while aibox's gateway entries go.
    #[test]
    fn hand_written_processkit_named_entries_and_user_deny_survive() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".mcp.json",
            &json!({"mcpServers": {
                "processkit-gateway": gateway_server(),
                "processkit-mine": {"command": "my-mcp", "args": ["--port", "9"]}
            }})
            .to_string(),
        );
        write(
            root,
            ".codex/config.toml",
            r#"# top comment
[mcp_servers.processkit-gateway]
command = "uv"
args = ["run", "--script", "/workspace/context/skills/processkit/processkit-gateway/mcp/server.py"]

# my own processkit-flavoured server
[mcp_servers.processkit-mine]
command = "my-mcp" # inline note
"#,
        );
        write(
            root,
            ".claude/settings.local.json",
            &json!({
                "_aibox_managed_claude_permissions": {
                    "allow": ["mcp__processkit-gateway__*"],
                    "deny": []
                },
                "permissions": {
                    "allow": ["mcp__processkit-gateway__*", "mcp__processkit-mine__x"],
                    "deny": ["mcp__processkit-gateway__danger"],
                    "ask": ["mcp__processkit-gateway__ask"]
                }
            })
            .to_string(),
        );
        let shared_body = json!({"permissions": {
            "allow": ["mcp__processkit-mine__x"],
            "deny": ["mcp__processkit-gateway__danger"]
        }})
        .to_string();
        write(root, ".claude/settings.json", &shared_body);

        deregister_processkit(&harness_only(), root);

        let mcp = read_json(root, ".mcp.json");
        assert!(mcp["mcpServers"].get("processkit-gateway").is_none());
        assert_eq!(
            mcp["mcpServers"]["processkit-mine"],
            json!({"command": "my-mcp", "args": ["--port", "9"]})
        );
        let toml = fs::read_to_string(root.join(".codex/config.toml")).unwrap();
        assert!(!toml.contains("processkit-gateway"), "{toml}");
        assert!(toml.contains("# top comment"), "{toml}");
        assert!(
            toml.contains("# my own processkit-flavoured server\n[mcp_servers.processkit-mine]"),
            "{toml}"
        );
        assert!(
            toml.contains("command = \"my-mcp\" # inline note"),
            "{toml}"
        );
        let local = read_json(root, ".claude/settings.local.json");
        assert_eq!(
            local["permissions"]["allow"],
            json!(["mcp__processkit-mine__x"])
        );
        assert_eq!(
            local["permissions"]["deny"],
            json!(["mcp__processkit-gateway__danger"])
        );
        assert_eq!(
            local["permissions"]["ask"],
            json!(["mcp__processkit-gateway__ask"])
        );
        // Nothing provably aibox's in settings.json: left byte for byte.
        assert_eq!(
            fs::read_to_string(root.join(".claude/settings.json")).unwrap(),
            shared_body
        );
        assert!(!root.join(".claude/settings.json.bak").exists());
    }

    #[test]
    fn comment_above_removed_toml_table_moves_to_next_table() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".codex/config.toml",
            r#"model = "x"

# note about the next section
[mcp_servers.processkit-gateway]
command = "uv"
args = ["/workspace/context/skills/processkit/processkit-gateway/mcp/server.py"]

[mcp_servers.processkit-gateway.env]
PROCESSKIT_MCP_MODE = "gateway"

[project]
trust_level = "trusted"
"#,
        );
        deregister_processkit(&harness_only(), root);
        let toml = fs::read_to_string(root.join(".codex/config.toml")).unwrap();
        assert!(!toml.contains("processkit"), "{toml}");
        assert!(
            toml.contains("# note about the next section\n") && toml.contains("[project]"),
            "{toml}"
        );
        let doc: toml_edit::DocumentMut = toml.parse().unwrap();
        assert_eq!(doc["project"]["trust_level"].as_str(), Some("trusted"));
    }

    /// One unparseable file (JSON with comments) is skipped and reported;
    /// the other files are still cleaned.
    #[test]
    fn unparseable_file_is_skipped_and_others_are_cleaned() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        let jsonc = "{\n  // my servers\n  \"mcpServers\": {}\n}\n";
        write(root, ".mcp.json", jsonc);
        write(
            root,
            ".gemini/settings.json",
            &json!({"mcpServers": {"processkit-gateway": gateway_server()}}).to_string(),
        );
        let report = deregister_processkit(&harness_only(), root);
        assert_eq!(report.skipped.len(), 1, "{report:?}");
        assert_eq!(report.skipped[0].0, root.join(".mcp.json"));
        assert_eq!(fs::read_to_string(root.join(".mcp.json")).unwrap(), jsonc);
        assert_eq!(report.changed, vec![root.join(".gemini/settings.json")]);
        assert_eq!(
            read_json(root, ".gemini/settings.json"),
            json!({"mcpServers": {}})
        );
    }

    #[test]
    fn rewrite_leaves_no_temp_file_behind() {
        let dir = TempDir::new().unwrap();
        let root = dir.path();
        write(
            root,
            ".mcp.json",
            &json!({"mcpServers": {"processkit-gateway": gateway_server()}}).to_string(),
        );
        deregister_processkit(&harness_only(), root);
        let names: Vec<String> = fs::read_dir(root)
            .unwrap()
            .flatten()
            .map(|e| e.file_name().to_string_lossy().into_owned())
            .collect();
        assert!(names.iter().all(|n| !n.contains("aibox-tmp")), "{names:?}");
        assert!(names.contains(&".mcp.json.bak".to_string()));
    }
}
