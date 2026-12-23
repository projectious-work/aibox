//! The Gemini files.

use crate::config::McpConfig;
use crate::mcp_registration::harness::mcp_json::write_mcp_servers_json;
use crate::mcp_registration::spec::McpServerSpec;
use anyhow::Result;
use std::collections::BTreeSet;
use std::path::Path;

/// Generate MCP permissions for Gemini CLI's settings.json.
///
/// Gemini's `includeTools`/`excludeTools` fields are per-server tool filters,
/// not a top-level global server allow-list. This function therefore avoids
/// writing those keys from server-level patterns until we have concrete tool
/// inventories to map.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_gemini_permissions(
    _project_root: &Path,
    _config: &McpConfig,
    _all_tool_names: &[String],
) -> Result<()> {
    Ok(())
}

// ---------------------------------------------------------------------------
// Writer 2: Gemini CLI settings.json (mcpServers nested in larger object)
// ---------------------------------------------------------------------------

/// Write `.gemini/settings.json` — same `mcpServers` shape as Claude
/// Code, but the file may contain other Gemini CLI settings at the
/// top level which must be preserved across the merge.
///
/// Implementation note: today this is identical to
/// [`write_mcp_servers_json`] because that writer already preserves
/// top-level keys other than `mcpServers`. Kept as a separate function
/// in case Gemini's settings shape diverges in the future.
pub(in crate::mcp_registration) fn write_gemini_settings_json(
    specs: &[McpServerSpec],
    managed: &BTreeSet<String>,
    path: &Path,
) -> Result<()> {
    write_mcp_servers_json(specs, managed, path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use std::fs;
    use tempfile::TempDir;

    // ---------------------------------------------------------------------------
    // Phase 2c: Gemini and GitHub Copilot generator tests
    // ---------------------------------------------------------------------------

    #[test]
    fn gemini_permissions_does_not_write_global_include_exclude() {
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

        let result = generate_gemini_permissions(tmp.path(), &config, &tools);
        assert!(result.is_ok());

        let settings_path = tmp.path().join(".gemini").join("settings.json");
        assert!(
            !settings_path.exists(),
            "Gemini permission generation must not emit global includeTools/excludeTools from server patterns"
        );
    }

    #[test]
    fn gemini_permissions_preserves_existing_settings_by_not_touching_file() {
        let tmp = TempDir::new().unwrap();
        let settings_path = tmp.path().join(".gemini").join("settings.json");
        fs::create_dir_all(settings_path.parent().unwrap()).unwrap();
        fs::write(
            &settings_path,
            r#"{"mcpServers":{"user-server":{"command":"uv"}}}"#,
        )
        .unwrap();
        let before = fs::read_to_string(&settings_path).unwrap();

        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-workitem".to_string()];

        generate_gemini_permissions(tmp.path(), &config, &tools).unwrap();

        let after = fs::read_to_string(&settings_path).unwrap();
        assert_eq!(after, before);
    }
}
