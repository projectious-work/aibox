//! The GitHub Copilot permission file.

use crate::config::McpConfig;
use crate::mcp_registration::patterns::allowed_mcp_servers;
use crate::mcp_registration::patterns::denied_mcp_servers;
use anyhow::Context;
use anyhow::Result;
use std::fs;
use std::path::Path;

/// Generate MCP permissions for GitHub Copilot (CLI flags and environment).
/// Writes permissions as a shell-sourceable format (KEY=value) that CLI tools can read.
/// Supports allow and deny patterns via environment variables.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_github_copilot_permissions(
    project_root: &Path,
    config: &McpConfig,
    all_tool_names: &[String],
) -> Result<()> {
    let env_path = project_root.join(".copilot-env");

    // Determine allowed/denied tools
    let allowed = allowed_mcp_servers(config, all_tool_names);
    let denied = denied_mcp_servers(config, all_tool_names);

    // Build environment variable format (shell-sourceable)
    let mut env_content = String::new();
    env_content.push_str("# GitHub Copilot MCP permissions (auto-generated)\n");
    env_content.push_str("# Source this file: source .copilot-env\n\n");

    env_content.push_str(&format!(
        "export COPILOT_MCP_ALLOW_TOOLS=\"{}\"\n",
        allowed.join(",")
    ));

    if !denied.is_empty() {
        env_content.push_str(&format!(
            "export COPILOT_MCP_DENY_TOOLS=\"{}\"\n",
            denied.join(",")
        ));
    }

    env_content.push_str(&format!(
        "export COPILOT_MCP_MODE=\"{}\"\n",
        config.default_mode
    ));

    fs::write(&env_path, env_content).with_context(|| {
        format!(
            "failed to write GitHub Copilot permissions to {}",
            env_path.display()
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
    fn github_copilot_permissions_creates_env_file() {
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

        let result = generate_github_copilot_permissions(tmp.path(), &config, &tools);
        assert!(result.is_ok());

        let env_path = tmp.path().join(".copilot-env");
        assert!(env_path.is_file());

        let content = fs::read_to_string(&env_path).unwrap();
        assert!(content.contains("COPILOT_MCP_ALLOW_TOOLS="));
        assert!(content.contains("COPILOT_MCP_DENY_TOOLS="));
        assert!(content.contains("COPILOT_MCP_MODE="));
        assert!(content.contains("processkit-workitem"));
        assert!(content.contains("private-secret"));
        assert!(content.contains("allow"));
    }

    #[test]
    fn github_copilot_permissions_tool_list_format() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "ask".to_string(),
            allow_patterns: vec!["mcp__tool1".to_string(), "mcp__tool2".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["tool1".to_string(), "tool2".to_string()];

        generate_github_copilot_permissions(tmp.path(), &config, &tools).unwrap();

        let env_path = tmp.path().join(".copilot-env");
        let content = fs::read_to_string(&env_path).unwrap();

        // Should be comma-separated
        assert!(content.contains("tool1,tool2") || content.contains("tool2,tool1"));
    }
}
