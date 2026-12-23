//! The Continue files.

use crate::config::McpConfig;
use crate::mcp_registration::patterns::allowed_mcp_servers;
use crate::mcp_registration::spec::McpServerSpec;
use anyhow::Context;
use anyhow::Result;
use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

/// Generate MCP permissions for Continue IDE's config.json.
/// Sets tool mode to "Ask" (default) or "Automatic" based on patterns.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_continue_permissions(
    project_root: &Path,
    config: &McpConfig,
    all_tool_names: &[String],
) -> Result<()> {
    let config_path = project_root.join(".continue").join("config.json");

    // Determine allowed tools
    let allowed = allowed_mcp_servers(config, all_tool_names);

    // Determine mode: "Ask" (default safety) or "Automatic" based on allow_patterns
    let tool_mode = match config.default_mode.as_str() {
        "automatic" => "Automatic",
        _ => "Ask", // Default to Ask for safety
    };

    // Read existing config or create new
    let mut settings: serde_json::Map<String, serde_json::Value> = if config_path.is_file() {
        let body = fs::read_to_string(&config_path).unwrap_or_default();
        if body.trim().is_empty() {
            serde_json::Map::new()
        } else {
            serde_json::from_str(&body).unwrap_or_default()
        }
    } else {
        serde_json::Map::new()
    };

    // Ensure tools array exists and is an object
    let tools_entry = settings
        .entry("tools".to_string())
        .or_insert_with(|| serde_json::Value::Object(serde_json::Map::new()));

    let tools_obj = tools_entry.as_object_mut().ok_or_else(|| {
        anyhow::anyhow!("tools in {} is not a JSON object", config_path.display())
    })?;

    // Set mode for each allowed tool
    for tool in &allowed {
        tools_obj.insert(
            tool.clone(),
            serde_json::Value::Object({
                let mut tool_config = serde_json::Map::new();
                tool_config.insert(
                    "mode".to_string(),
                    serde_json::Value::String(tool_mode.to_string()),
                );
                tool_config
            }),
        );
    }

    // Ensure parent dir exists
    if let Some(parent) = config_path.parent() {
        fs::create_dir_all(parent).ok();
    }

    let formatted = serde_json::to_string_pretty(&settings)?;
    fs::write(&config_path, formatted).with_context(|| {
        format!(
            "failed to write Continue permissions to {}",
            config_path.display()
        )
    })?;

    Ok(())
}

// ---------------------------------------------------------------------------
// Writer 4: Continue per-server file directory
// ---------------------------------------------------------------------------

/// Write `.continue/mcpServers/<name>.json` per server. Continue uses
/// a directory of registration files where each file declares one
/// server in a flat shape (no `mcpServers` wrapper).
///
/// Non-destructive merge: aibox owns files matching its server names
/// (one file per managed server), preserves any other files in the
/// directory (user-added servers), and removes managed-set files that
/// no longer correspond to a current spec.
pub(in crate::mcp_registration) fn write_continue_mcp_dir(
    specs: &[McpServerSpec],
    managed: &BTreeSet<String>,
    dir: &Path,
) -> Result<()> {
    fs::create_dir_all(dir).with_context(|| format!("failed to create {}", dir.display()))?;

    // Step 1: list existing files matching managed names; mark for removal.
    let current_names: BTreeSet<String> = specs.iter().map(|s| s.name.clone()).collect();
    if let Ok(entries) = fs::read_dir(dir) {
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_file() {
                continue;
            }
            let stem = match path.file_stem().and_then(|s| s.to_str()) {
                Some(s) => s.to_string(),
                None => continue,
            };
            // Only touch files whose stem is in the managed set —
            // user-added files are preserved.
            if managed.contains(&stem) && !current_names.contains(&stem) {
                let _ = fs::remove_file(&path);
            }
        }
    }

    // Step 2: write current spec files.
    for spec in specs {
        let mut entry = serde_json::Map::new();
        entry.insert(
            "name".to_string(),
            serde_json::Value::String(spec.name.clone()),
        );
        entry.insert(
            "type".to_string(),
            serde_json::Value::String("stdio".to_string()),
        );
        entry.insert(
            "command".to_string(),
            serde_json::Value::String(spec.command.clone()),
        );
        if !spec.args.is_empty() {
            entry.insert(
                "args".to_string(),
                serde_json::Value::Array(
                    spec.args
                        .iter()
                        .map(|a| serde_json::Value::String(a.clone()))
                        .collect(),
                ),
            );
        }
        if !spec.env.is_empty() {
            let mut env = serde_json::Map::new();
            for (k, v) in &spec.env {
                env.insert(k.clone(), serde_json::Value::String(v.clone()));
            }
            entry.insert("env".to_string(), serde_json::Value::Object(env));
        }
        let formatted = serde_json::to_string_pretty(&serde_json::Value::Object(entry))
            .context("failed to serialize Continue MCP entry")?;
        let file_path = dir.join(format!("{}.json", spec.name));
        fs::write(&file_path, formatted)
            .with_context(|| format!("failed to write {}", file_path.display()))?;
    }

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mcp_registration::spec::managed_set;
    use crate::mcp_registration::test_support::spec;
    use std::collections::BTreeMap;
    use tempfile::TempDir;

    // ── write_continue_mcp_dir ──────────────────────────────────────────

    #[test]
    fn write_continue_writes_one_file_per_spec() {
        let tmp = TempDir::new().unwrap();
        let dir = tmp.path().join(".continue/mcpServers");
        let specs = vec![
            spec("workitem-management", "uv", &["run", "x.py"]),
            spec("decision-record", "uv", &["run", "y.py"]),
        ];
        let managed = managed_set(&specs);
        write_continue_mcp_dir(&specs, &managed, &dir).unwrap();

        assert!(dir.join("workitem-management.json").is_file());
        assert!(dir.join("decision-record.json").is_file());

        let body = fs::read_to_string(dir.join("workitem-management.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        assert_eq!(parsed["name"], "workitem-management");
        assert_eq!(parsed["type"], "stdio");
        assert_eq!(parsed["command"], "uv");
    }

    #[test]
    fn write_continue_preserves_user_files() {
        let tmp = TempDir::new().unwrap();
        let dir = tmp.path().join(".continue/mcpServers");
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join("my-custom.json"),
            r#"{"name":"my-custom","type":"stdio","command":"node"}"#,
        )
        .unwrap();

        let specs = vec![spec("workitem-management", "uv", &[])];
        let managed = managed_set(&specs);
        write_continue_mcp_dir(&specs, &managed, &dir).unwrap();

        assert!(
            dir.join("workitem-management.json").is_file(),
            "managed file written"
        );
        assert!(dir.join("my-custom.json").is_file(), "user file preserved");
    }

    #[test]
    fn write_continue_removes_stale_managed_files() {
        let tmp = TempDir::new().unwrap();
        let dir = tmp.path().join(".continue/mcpServers");
        fs::create_dir_all(&dir).unwrap();
        // Old managed file no longer in current spec set.
        fs::write(dir.join("old-server.json"), r#"{"name":"old-server"}"#).unwrap();

        let specs = vec![spec("workitem-management", "uv", &[])];
        let mut union_managed: BTreeSet<String> = managed_set(&specs);
        union_managed.insert("old-server".to_string());

        write_continue_mcp_dir(&specs, &union_managed, &dir).unwrap();

        assert!(dir.join("workitem-management.json").is_file());
        assert!(
            !dir.join("old-server.json").exists(),
            "stale managed file removed"
        );
    }

    // ---------------------------------------------------------------------------
    // Phase 2b: Continue, Cursor, and Aider generator tests
    // ---------------------------------------------------------------------------

    #[test]
    fn continue_permissions_creates_config_with_tool_modes() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "ask".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-workitem".to_string(), "other".to_string()];

        let result = generate_continue_permissions(tmp.path(), &config, &tools);
        assert!(result.is_ok());

        let config_path = tmp.path().join(".continue").join("config.json");
        assert!(config_path.is_file());

        let content = fs::read_to_string(&config_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();

        // Check tools object structure
        if let Some(tools_obj) = parsed.get("tools").and_then(|t| t.as_object()) {
            assert!(tools_obj.contains_key("processkit-workitem"));
            assert!(!tools_obj.contains_key("other"));
            if let Some(tool_config) = tools_obj.get("processkit-workitem") {
                assert_eq!(
                    tool_config.get("mode").and_then(|m| m.as_str()),
                    Some("Ask")
                );
            }
        } else {
            panic!("tools not found or not an object");
        }
    }

    #[test]
    fn continue_permissions_automatic_mode() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "automatic".to_string(),
            allow_patterns: vec!["mcp__*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["tool".to_string()];

        generate_continue_permissions(tmp.path(), &config, &tools).unwrap();

        let config_path = tmp.path().join(".continue").join("config.json");
        let content = fs::read_to_string(&config_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();

        if let Some(tools_obj) = parsed.get("tools").and_then(|t| t.as_object())
            && let Some(tool_config) = tools_obj.get("tool")
        {
            assert_eq!(
                tool_config.get("mode").and_then(|m| m.as_str()),
                Some("Automatic")
            );
        }
    }
}
