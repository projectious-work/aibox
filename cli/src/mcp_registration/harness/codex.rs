//! The Codex files.

use crate::config::AiExecutionApproval;
use crate::config::AiExecutionFilesystem;
use crate::config::AiExecutionPolicy;
use crate::config::CONTAINER_WORKSPACE_DIR;
use crate::config::McpConfig;
use crate::mcp_registration::patterns::allowed_mcp_servers;
use crate::mcp_registration::spec::McpServerSpec;
use anyhow::Context;
use anyhow::Result;
use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

/// Generate MCP permissions for Codex CLI's config.toml.
/// Codex uses simple trust_level setting (not per-tool granular).
/// Also writes a fallback permissions.allow list for tools that may be added manually.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_codex_permissions(
    project_root: &Path,
    config: &McpConfig,
    all_tool_names: &[String],
    execution: AiExecutionPolicy,
) -> Result<()> {
    let config_path = project_root.join(".codex").join("config.toml");

    // Determine allowed tools
    let allowed = allowed_mcp_servers(config, all_tool_names);

    // Read existing config or create new
    let mut document: toml_edit::DocumentMut = if config_path.is_file() {
        let body = fs::read_to_string(&config_path).unwrap_or_default();
        body.parse::<toml_edit::DocumentMut>().unwrap_or_default()
    } else {
        toml_edit::DocumentMut::new()
    };

    // Set project-level trust_level (Codex's primary MCP control)
    if !document.contains_key("project") {
        document["project"] = toml_edit::table();
    }
    document["project"]["trust_level"] = toml_edit::value("trusted");
    document["sandbox_mode"] = toml_edit::value(codex_sandbox_mode(execution.filesystem));
    document["approval_policy"] = toml_edit::value(codex_approval_policy(execution.approval));

    // Also set mcp section with allowed tools for reference/fallback
    if !document.contains_key("mcp") {
        document["mcp"] = toml_edit::table();
    }
    let mcp_table = &mut document["mcp"];
    let previous_managed = read_toml_string_array(mcp_table, "_aibox_managed_allowed_tools")?;
    let previous_managed: BTreeSet<String> = previous_managed.into_iter().collect();
    let current_managed: BTreeSet<String> = allowed.into_iter().collect();
    let existing = read_toml_string_array(mcp_table, "allowed_tools")?;
    let final_allowed: BTreeSet<String> = existing
        .into_iter()
        .filter(|tool| !previous_managed.contains(tool))
        .chain(current_managed.iter().cloned())
        .collect();

    write_toml_string_array(mcp_table, "allowed_tools", &final_allowed);
    write_toml_string_array(mcp_table, "_aibox_managed_allowed_tools", &current_managed);

    // Ensure parent dir exists
    if let Some(parent) = config_path.parent() {
        fs::create_dir_all(parent).ok();
    }

    fs::write(&config_path, document.to_string()).with_context(|| {
        format!(
            "failed to write Codex permissions to {}",
            config_path.display()
        )
    })?;

    Ok(())
}

fn codex_sandbox_mode(filesystem: AiExecutionFilesystem) -> &'static str {
    match filesystem {
        AiExecutionFilesystem::ReadOnly => "read-only",
        AiExecutionFilesystem::WorkspaceWrite => "workspace-write",
        AiExecutionFilesystem::ContainerFull => "danger-full-access",
    }
}

fn codex_approval_policy(approval: AiExecutionApproval) -> &'static str {
    match approval {
        AiExecutionApproval::Ask => "untrusted",
        AiExecutionApproval::OnRequest => "on-request",
        AiExecutionApproval::Never => "never",
    }
}

fn read_toml_string_array(item: &toml_edit::Item, key: &str) -> Result<Vec<String>> {
    let Some(array) = item.get(key).and_then(|v| v.as_array()) else {
        return Ok(Vec::new());
    };
    array
        .iter()
        .map(|v| {
            v.as_str()
                .map(String::from)
                .ok_or_else(|| anyhow::anyhow!("non-string entry in [mcp].{key}"))
        })
        .collect()
}

fn write_toml_string_array(item: &mut toml_edit::Item, key: &str, values: &BTreeSet<String>) {
    let array = toml_edit::Array::from_iter(values.iter().map(|s| s.as_str()));
    item[key] = toml_edit::value(array);
}

// ---------------------------------------------------------------------------
// Writer 3: Codex CLI config.toml ([mcp_servers.<name>] sections)
// ---------------------------------------------------------------------------

/// Write `.codex/config.toml` with `[mcp_servers.<name>]` sections.
/// Translates from the Claude-shape JSON spec to TOML.
///
/// Non-destructive merge: uses `toml_edit` (which preserves comments,
/// formatting, and ordering of unrelated sections). Removes every
/// `[mcp_servers.<name>]` section whose name is in `managed`, then
/// adds the current entries.
pub(in crate::mcp_registration) fn write_codex_config_toml(
    specs: &[McpServerSpec],
    managed: &BTreeSet<String>,
    path: &Path,
) -> Result<()> {
    use toml_edit::{Array, DocumentMut, Item, Table, value};

    let mut doc: DocumentMut = if path.is_file() {
        let body = fs::read_to_string(path)
            .with_context(|| format!("failed to read {}", path.display()))?;
        body.parse()
            .with_context(|| format!("failed to parse existing TOML at {}", path.display()))?
    } else {
        DocumentMut::new()
    };

    // Get-or-create [mcp_servers] table.
    if doc.get("mcp_servers").is_none() {
        doc.insert("mcp_servers", Item::Table(Table::new()));
        if let Some(t) = doc["mcp_servers"].as_table_mut() {
            t.set_implicit(true);
        }
    }

    // Step 1: remove managed entries. Iterate over a snapshot of keys
    // to avoid mutating-while-iterating.
    let mcp_table = doc["mcp_servers"].as_table_mut().ok_or_else(|| {
        anyhow::anyhow!("`mcp_servers` in {} is not a TOML table", path.display())
    })?;
    let existing_keys: Vec<String> = mcp_table.iter().map(|(k, _)| k.to_string()).collect();
    for key in existing_keys {
        if managed.contains(&key) {
            mcp_table.remove(&key);
        }
    }

    // Step 2: add current managed entries.
    for spec in specs {
        let mut server_table = Table::new();
        server_table.insert("command", value(spec.command.clone()));
        if spec.name == "processkit-gateway" {
            server_table.insert("startup_timeout_sec", value(90));
        }
        let args = codex_mcp_args(&spec.args);
        if !args.is_empty() {
            let mut args_array = Array::new();
            for arg in args {
                args_array.push(arg);
            }
            server_table.insert("args", value(args_array));
        }
        if !spec.env.is_empty() {
            let mut env_table = Table::new();
            for (k, v) in &spec.env {
                env_table.insert(k, value(v.clone()));
            }
            server_table.insert("env", Item::Table(env_table));
        }
        mcp_table.insert(&spec.name, Item::Table(server_table));
    }

    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create parent directory {}", parent.display()))?;
    }
    fs::write(path, doc.to_string())
        .with_context(|| format!("failed to write {}", path.display()))?;

    Ok(())
}

fn codex_mcp_args(args: &[String]) -> Vec<String> {
    args.iter()
        .map(|arg| {
            if is_project_relative_mcp_script(arg) {
                Path::new(CONTAINER_WORKSPACE_DIR)
                    .join(arg)
                    .to_string_lossy()
                    .into_owned()
            } else {
                arg.clone()
            }
        })
        .collect()
}

fn is_project_relative_mcp_script(arg: &str) -> bool {
    arg.ends_with(".py")
        && (arg.starts_with("context/skills/") || arg.starts_with("src/context/skills/"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mcp_registration::spec::managed_set;
    use crate::mcp_registration::test_support::spec;
    use std::collections::BTreeMap;
    use tempfile::TempDir;

    // ── write_codex_config_toml ─────────────────────────────────────────

    #[test]
    fn write_codex_creates_toml_with_sections() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".codex/config.toml");
        let specs = vec![
            spec("workitem-management", "uv", &["run", "x.py"]),
            spec("decision-record", "uv", &["run", "y.py"]),
        ];
        let managed = managed_set(&specs);
        write_codex_config_toml(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        assert!(body.contains("[mcp_servers.workitem-management]"));
        assert!(body.contains("[mcp_servers.decision-record]"));
        assert!(body.contains(r#"command = "uv""#));
        assert!(body.contains(r#"args = ["run", "x.py"]"#));
    }

    #[test]
    fn write_codex_uses_container_workspace_for_project_relative_mcp_script_paths() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".codex/config.toml");
        let specs = vec![spec(
            "processkit-gateway",
            "uv",
            &[
                "run",
                "context/skills/processkit/processkit-gateway/mcp/server.py",
                "stdio-proxy",
            ],
        )];
        let managed = managed_set(&specs);
        write_codex_config_toml(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let expected = format!(
            "{}/context/skills/processkit/processkit-gateway/mcp/server.py",
            CONTAINER_WORKSPACE_DIR
        );
        assert!(
            body.contains(&expected),
            "Codex MCP script paths must use the container workspace path so subagents that start from a non-project cwd can spawn the server inside the aibox runtime:\n{body}"
        );
        assert!(
            body.contains("startup_timeout_sec = 90"),
            "Codex should wait long enough for uv plus the processkit gateway daemon to start:\n{body}"
        );
    }

    #[test]
    fn write_codex_preserves_user_sections_and_top_level_keys() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".codex/config.toml");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        // User has a pre-existing config.toml with custom MCP server
        // and top-level keys.
        fs::write(
            &path,
            r#"# User-authored Codex config
model = "gpt-5"

[mcp_servers.my-custom]
command = "node"
args = ["server.js"]
"#,
        )
        .unwrap();

        let specs = vec![spec("workitem-management", "uv", &["run", "x.py"])];
        let managed = managed_set(&specs);
        write_codex_config_toml(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        assert!(
            body.contains(r#"model = "gpt-5""#),
            "top-level key preserved"
        );
        assert!(
            body.contains("[mcp_servers.my-custom]"),
            "user MCP entry preserved"
        );
        assert!(
            body.contains("[mcp_servers.workitem-management]"),
            "managed entry added"
        );
    }

    // ---------------------------------------------------------------------------
    // Phase 2d: Codex generator tests
    // ---------------------------------------------------------------------------

    #[test]
    fn codex_permissions_creates_config_toml() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-workitem".to_string(), "other".to_string()];

        let result =
            generate_codex_permissions(tmp.path(), &config, &tools, AiExecutionPolicy::default());
        assert!(result.is_ok());

        let config_path = tmp.path().join(".codex").join("config.toml");
        assert!(config_path.is_file());

        let content = fs::read_to_string(&config_path).unwrap();
        assert!(content.contains("[project]"));
        assert!(content.contains("trust_level = \"trusted\""));
        assert!(content.contains("sandbox_mode = \"workspace-write\""));
        assert!(content.contains("approval_policy = \"on-request\""));
        assert!(content.contains("[mcp]"));
        assert!(content.contains("allowed_tools"));
        assert!(content.contains("processkit-workitem"));
    }

    #[test]
    fn codex_permissions_preserves_existing_config() {
        let tmp = TempDir::new().unwrap();
        let config_path = tmp.path().join(".codex").join("config.toml");

        // Create existing config
        fs::create_dir_all(config_path.parent().unwrap()).unwrap();
        let existing = "[other]\nkey = \"value\"\n";
        fs::write(&config_path, existing).unwrap();

        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__new-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["new-tool".to_string()];

        generate_codex_permissions(
            tmp.path(),
            &config,
            &tools,
            AiExecutionPolicy {
                filesystem: AiExecutionFilesystem::ContainerFull,
                ..AiExecutionPolicy::default()
            },
        )
        .unwrap();

        let content = fs::read_to_string(&config_path).unwrap();

        // Existing section should be preserved
        assert!(content.contains("[other]"));
        assert!(content.contains("key = \"value\""));

        // New sections should be added
        assert!(content.contains("[project]"));
        assert!(content.contains("trust_level = \"trusted\""));
        assert!(content.contains("sandbox_mode = \"danger-full-access\""));
        assert!(content.contains("[mcp]"));
    }

    #[test]
    fn codex_permissions_preserves_user_allowed_tools_and_drops_old_managed() {
        let tmp = TempDir::new().unwrap();
        let config_path = tmp.path().join(".codex").join("config.toml");
        fs::create_dir_all(config_path.parent().unwrap()).unwrap();
        fs::write(
            &config_path,
            "[mcp]\nallowed_tools = [\"user-tool\", \"old-managed\"]\n_aibox_managed_allowed_tools = [\"old-managed\"]\n",
        )
        .unwrap();

        let config = McpConfig {
            default_mode: "ask".to_string(),
            allow_patterns: vec!["processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-new".to_string()];

        generate_codex_permissions(
            tmp.path(),
            &config,
            &tools,
            AiExecutionPolicy {
                approval: AiExecutionApproval::Ask,
                ..AiExecutionPolicy::default()
            },
        )
        .unwrap();

        let content = fs::read_to_string(&config_path).unwrap();
        assert!(content.contains("approval_policy = \"untrusted\""));
        assert!(content.contains("\"user-tool\""));
        assert!(content.contains("\"processkit-new\""));
        assert!(!content.contains("\"old-managed\""));
    }
}
