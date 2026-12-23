//! The Cursor permission file.

use crate::config::McpConfig;
use crate::mcp_registration::patterns::allowed_mcp_servers;
use anyhow::Context;
use anyhow::Result;
use std::fs;
use std::path::Path;

/// Generate MCP permissions for Cursor IDE's settings.json.
/// Updates `allowedMcpServers[]` array with allowed tools.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_cursor_permissions(
    project_root: &Path,
    config: &McpConfig,
    all_tool_names: &[String],
) -> Result<()> {
    let settings_path = project_root.join(".cursor").join("settings.json");

    // Determine allowed tools
    let allowed = allowed_mcp_servers(config, all_tool_names);

    // Read existing settings or create new
    let mut settings: serde_json::Map<String, serde_json::Value> = if settings_path.is_file() {
        let body = fs::read_to_string(&settings_path).unwrap_or_default();
        if body.trim().is_empty() {
            serde_json::Map::new()
        } else {
            serde_json::from_str(&body).unwrap_or_default()
        }
    } else {
        serde_json::Map::new()
    };

    // Set allowedMcpServers array
    settings.insert(
        "allowedMcpServers".to_string(),
        serde_json::Value::Array(
            allowed
                .iter()
                .map(|t| serde_json::Value::String(t.clone()))
                .collect(),
        ),
    );

    // Ensure parent dir exists
    if let Some(parent) = settings_path.parent() {
        fs::create_dir_all(parent).ok();
    }

    let formatted = serde_json::to_string_pretty(&settings)?;
    fs::write(&settings_path, formatted).with_context(|| {
        format!(
            "failed to write Cursor permissions to {}",
            settings_path.display()
        )
    })?;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use tempfile::TempDir;

    #[test]
    fn cursor_permissions_creates_settings_with_allowedmcpservers() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string(), "bash".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec![
            "processkit-workitem".to_string(),
            "bash".to_string(),
            "other".to_string(),
        ];

        let result = generate_cursor_permissions(tmp.path(), &config, &tools);
        assert!(result.is_ok());

        let settings_path = tmp.path().join(".cursor").join("settings.json");
        assert!(settings_path.is_file());

        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();

        if let Some(allowed) = parsed.get("allowedMcpServers").and_then(|a| a.as_array()) {
            let allowed_strs: Vec<_> = allowed.iter().filter_map(|a| a.as_str()).collect();
            assert!(allowed_strs.contains(&"processkit-workitem"));
            assert!(allowed_strs.contains(&"bash"));
            assert!(!allowed_strs.contains(&"other"));
        } else {
            panic!("allowedMcpServers not found or not an array");
        }
    }
}
