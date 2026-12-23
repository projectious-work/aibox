//! The OpenCode permission file.

use crate::config::McpConfig;
use anyhow::Result;
use std::path::Path;

/// Generate MCP permissions for OpenCode's config.toml.
///
/// OpenCode permissions are not a server-level `[mcp] allow = [...]` list.
/// Until a reliable native mapping is implemented, this intentionally avoids
/// writing a bogus config section.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_opencode_permissions(
    _project_root: &Path,
    _config: &McpConfig,
    _all_tool_names: &[String],
) -> Result<()> {
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use tempfile::TempDir;

    #[test]
    fn opencode_permissions_does_not_write_bogus_mcp_allow_section() {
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

        let result = generate_opencode_permissions(tmp.path(), &config, &tools);
        assert!(result.is_ok());

        let config_path = tmp.path().join(".opencode").join("config.toml");
        assert!(
            !config_path.exists(),
            "OpenCode permission generation must not emit the old bogus [mcp] allow/deny shape"
        );
    }
}
