//! The Aider permission file.

use crate::config::McpConfig;
use crate::mcp_registration::patterns::allowed_mcp_servers;
use crate::mcp_registration::patterns::denied_mcp_servers;
use crate::mcp_registration::patterns::expand_mcp_patterns;
use anyhow::Context;
use anyhow::Result;
use std::fs;
use std::path::Path;

/// Generate MCP permissions for Aider (fallback configuration).
/// Since Aider has no native MCP support, writes permissions to a dotfile
/// that custom Aider integrations can read.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_aider_permissions(
    project_root: &Path,
    config: &McpConfig,
    all_tool_names: &[String],
) -> Result<()> {
    let config_path = project_root.join(".aider").join("mcp-permissions.json");

    // Determine allowed/denied tools
    let allowed = allowed_mcp_servers(config, all_tool_names);
    let denied = denied_mcp_servers(config, all_tool_names);

    // Build permissions object for Aider
    let mut permissions = serde_json::json!({
        "mode": config.default_mode,
        "allowed_tools": allowed,
        "denied_tools": denied,
    });

    // Add per-harness overrides if present
    if let Some(aider_override) = config.harness.get("aider") {
        if let Some(mode) = &aider_override.default_mode {
            permissions["mode"] = serde_json::Value::String(mode.clone());
        }
        if !aider_override.allow_patterns.is_empty() {
            let extra = expand_mcp_patterns(&aider_override.allow_patterns, all_tool_names);
            let mut current_allowed: Vec<String> =
                serde_json::from_value(permissions["allowed_tools"].clone()).unwrap_or_default();
            for tool in extra {
                if !current_allowed.contains(&tool) {
                    current_allowed.push(tool);
                }
            }
            current_allowed.sort();
            permissions["allowed_tools"] = serde_json::Value::Array(
                current_allowed
                    .iter()
                    .map(|t| serde_json::Value::String(t.clone()))
                    .collect(),
            );
        }
    }

    // Ensure parent dir exists
    if let Some(parent) = config_path.parent() {
        fs::create_dir_all(parent).ok();
    }

    let formatted = serde_json::to_string_pretty(&permissions)?;
    fs::write(&config_path, formatted).with_context(|| {
        format!(
            "failed to write Aider permissions to {}",
            config_path.display()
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
    fn aider_permissions_creates_mcp_permissions_json() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec!["mcp__private-*".to_string()],
            harness: BTreeMap::new(),
        };
        let tools = vec![
            "processkit-workitem".to_string(),
            "private-secret".to_string(),
        ];

        let result = generate_aider_permissions(tmp.path(), &config, &tools);
        assert!(result.is_ok());

        let config_path = tmp.path().join(".aider").join("mcp-permissions.json");
        assert!(config_path.is_file());

        let content = fs::read_to_string(&config_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();

        assert_eq!(parsed.get("mode").and_then(|m| m.as_str()), Some("allow"));

        if let Some(allowed) = parsed.get("allowed_tools").and_then(|a| a.as_array()) {
            let allowed_strs: Vec<_> = allowed.iter().filter_map(|a| a.as_str()).collect();
            assert!(allowed_strs.contains(&"processkit-workitem"));
        } else {
            panic!("allowed_tools not found");
        }

        if let Some(denied) = parsed.get("denied_tools").and_then(|d| d.as_array()) {
            let denied_strs: Vec<_> = denied.iter().filter_map(|d| d.as_str()).collect();
            assert!(denied_strs.contains(&"private-secret"));
        } else {
            panic!("denied_tools not found");
        }
    }
}
