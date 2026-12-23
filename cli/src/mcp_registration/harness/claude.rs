//! The Claude Code files.

use crate::config::McpConfig;
use crate::mcp_registration::harness::json_values::read_json_string_array;
use crate::mcp_registration::patterns::allowed_mcp_servers;
use crate::mcp_registration::patterns::denied_mcp_servers;
use crate::mcp_registration::spec::McpServerSpec;
use anyhow::Context;
use anyhow::Result;
use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

fn claude_mcp_server_permission(server: &str) -> String {
    format!("mcp__{server}__*")
}

// ---------------------------------------------------------------------------
// Harness-specific permission generators (Phase 2)
// ---------------------------------------------------------------------------

/// Generate MCP permissions for Claude Code's settings.local.json.
/// Updates `permissions.allow[]` list with tools allowed by the McpConfig patterns.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures, doesn't abort
#[allow(dead_code)]
pub fn generate_claude_code_permissions(
    project_root: &Path,
    config: &McpConfig,
    all_tool_names: &[String],
) -> Result<()> {
    let settings_path = project_root.join(".claude").join("settings.local.json");

    // Determine allowed servers and render them into Claude Code's native
    // MCP permission shape: `mcp__<server-name>__*`.
    let allowed = allowed_mcp_servers(config, all_tool_names);
    let denied = denied_mcp_servers(config, all_tool_names);
    let mut permissions: Vec<String> = allowed
        .iter()
        .map(|t| claude_mcp_server_permission(t))
        .collect();
    permissions.sort();
    let mut deny_permissions: Vec<String> = denied
        .iter()
        .map(|t| claude_mcp_server_permission(t))
        .collect();
    deny_permissions.sort();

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

    // Merge: preserve existing non-permissions keys, and merge generated
    // entries into the nested object `settings.permissions.allow[]`.
    //
    // Claude Code reads `settings.permissions.allow` as a NESTED object
    // access. Writing a flat dotted key like `"permissions.allow"` at the
    // top level (the historical pre-v0.19.3 bug) is silently ignored by
    // the harness — see `docs-site/content/docs/reference/configuration.md`. The
    // merge must use a real nested structure and additively union with
    // any user-added entries already present at `permissions.allow[]`.
    let (previous_allow, previous_deny) = read_claude_local_managed_permissions(&settings)?;
    let previous_allow: BTreeSet<String> = previous_allow.into_iter().collect();
    let previous_deny: BTreeSet<String> = previous_deny.into_iter().collect();
    let gateway_collapsed = all_tool_names
        .iter()
        .any(|name| name == "processkit-gateway")
        && !all_tool_names
            .iter()
            .any(|name| name.starts_with("processkit-") && name != "processkit-gateway");

    let permissions_obj = settings
        .entry("permissions".to_string())
        .or_insert_with(|| serde_json::Value::Object(serde_json::Map::new()))
        .as_object_mut()
        .ok_or_else(|| {
            anyhow::anyhow!(
                "`permissions` in {} is not a JSON object",
                settings_path.display()
            )
        })?;

    let mut merged: BTreeSet<String> = permissions_obj
        .get("allow")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|v| v.as_str().map(String::from))
                .collect()
        })
        .unwrap_or_default();
    merged.retain(|entry| {
        !(previous_allow.contains(entry)
            || gateway_collapsed && stale_granular_processkit_claude_permission(entry))
    });
    merged.extend(permissions.iter().cloned());
    permissions_obj.insert(
        "allow".to_string(),
        serde_json::Value::Array(merged.into_iter().map(serde_json::Value::String).collect()),
    );
    if !deny_permissions.is_empty() {
        let mut merged_deny: BTreeSet<String> = permissions_obj
            .get("deny")
            .and_then(|v| v.as_array())
            .map(|arr| {
                arr.iter()
                    .filter_map(|v| v.as_str().map(String::from))
                    .collect()
            })
            .unwrap_or_default();
        merged_deny.retain(|entry| {
            !(previous_deny.contains(entry)
                || gateway_collapsed && stale_granular_processkit_claude_permission(entry))
        });
        merged_deny.extend(deny_permissions.iter().cloned());
        permissions_obj.insert(
            "deny".to_string(),
            serde_json::Value::Array(
                merged_deny
                    .into_iter()
                    .map(serde_json::Value::String)
                    .collect(),
            ),
        );
    }
    settings.insert(
        "_aibox_managed_claude_permissions".to_string(),
        serde_json::json!({
            "allow": permissions,
            "deny": deny_permissions,
        }),
    );
    // Ensure parent dir exists
    if let Some(parent) = settings_path.parent() {
        fs::create_dir_all(parent).ok();
    }

    let formatted = serde_json::to_string_pretty(&settings)?;
    fs::write(&settings_path, formatted).with_context(|| {
        format!(
            "failed to write Claude Code permissions to {}",
            settings_path.display()
        )
    })?;

    Ok(())
}

fn stale_granular_processkit_claude_permission(entry: &str) -> bool {
    entry.starts_with("mcp__processkit-") && entry != "mcp__processkit-gateway__*"
}

fn read_claude_local_managed_permissions(
    settings: &serde_json::Map<String, serde_json::Value>,
) -> Result<(Vec<String>, Vec<String>)> {
    let Some(object) = settings
        .get("_aibox_managed_claude_permissions")
        .and_then(|value| value.as_object())
    else {
        return Ok((Vec::new(), Vec::new()));
    };
    Ok((
        read_json_string_array(object, "allow")?,
        read_json_string_array(object, "deny")?,
    ))
}

/// Update .claude/settings.local.json to enable all MCP servers defined
/// in the provided specs. This ensures Claude Code loads all MCP tools
/// that are configured in .mcp.json.
pub(in crate::mcp_registration) fn update_enabled_mcp_servers(
    specs: &[McpServerSpec],
    settings_path: &Path,
) -> Result<()> {
    // Read existing settings
    let mut settings: serde_json::Map<String, serde_json::Value> = if settings_path.is_file() {
        let body = fs::read_to_string(settings_path)
            .with_context(|| format!("failed to read {}", settings_path.display()))?;
        if body.trim().is_empty() {
            serde_json::Map::new()
        } else {
            serde_json::from_str(&body)
                .with_context(|| format!("failed to parse {}", settings_path.display()))?
        }
    } else {
        serde_json::Map::new()
    };

    // Build the enabled servers list from the specs
    let enabled_servers: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();

    // Update or create the enabledMcpjsonServers field
    settings.insert(
        "enabledMcpjsonServers".to_string(),
        serde_json::Value::Array(
            enabled_servers
                .iter()
                .map(|name| serde_json::Value::String(name.clone()))
                .collect(),
        ),
    );

    // Write back the updated settings with pretty formatting
    let formatted = serde_json::to_string_pretty(&serde_json::Value::Object(settings))
        .context("failed to serialize settings")?;
    fs::write(settings_path, formatted)
        .with_context(|| format!("failed to write {}", settings_path.display()))?;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use tempfile::TempDir;

    // ---------------------------------------------------------------------------
    // Phase 2a: Claude Code and OpenCode generator tests
    // ---------------------------------------------------------------------------

    #[test]
    fn claude_code_permissions_creates_file_with_allow_list() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string(), "bash".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec![
            "processkit-workitem".to_string(),
            "processkit-actor".to_string(),
            "bash".to_string(),
            "other".to_string(),
        ];

        let result = generate_claude_code_permissions(tmp.path(), &config, &tools);
        assert!(result.is_ok());

        let settings_path = tmp.path().join(".claude").join("settings.local.json");
        assert!(settings_path.is_file());

        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();

        // Check that mcp__processkit-* tools and bash are in
        // permissions.allow (nested object access — see WS-2 / CLI-3).
        let perms = parsed
            .get("permissions")
            .and_then(|p| p.get("allow"))
            .and_then(|p| p.as_array())
            .expect("permissions.allow must exist as a nested array");
        let perm_strs: Vec<_> = perms.iter().filter_map(|p| p.as_str()).collect();
        assert!(perm_strs.contains(&"mcp__processkit-workitem__*"));
        assert!(perm_strs.contains(&"mcp__processkit-actor__*"));
        assert!(perm_strs.contains(&"mcp__bash__*"));
        assert!(!perm_strs.iter().any(|p| p.contains("mcp__other")));
    }

    #[test]
    fn claude_code_permissions_preserves_existing_settings() {
        let tmp = TempDir::new().unwrap();
        let settings_path = tmp.path().join(".claude").join("settings.local.json");

        // Create existing settings with other top-level keys plus a
        // pre-existing nested `permissions.allow[]` entry the user added
        // by hand. The merge must preserve both the unrelated top-level
        // key AND the user-added permission.
        fs::create_dir_all(settings_path.parent().unwrap()).unwrap();
        let existing = serde_json::json!({
            "other_key": "other_value",
            "permissions": {
                "allow": ["custom-tool"]
            }
        });
        fs::write(&settings_path, existing.to_string()).unwrap();

        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__new-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["new-tool".to_string()];

        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();

        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();

        // Other top-level keys should be preserved
        assert_eq!(
            parsed.get("other_key").and_then(|v| v.as_str()),
            Some("other_value")
        );

        // permissions.allow is a NESTED array; pre-existing user entry
        // and newly-generated entry must both be present.
        let perms = parsed
            .get("permissions")
            .and_then(|p| p.get("allow"))
            .and_then(|p| p.as_array())
            .expect("permissions.allow must exist as a nested array");
        let perm_strs: Vec<_> = perms.iter().filter_map(|p| p.as_str()).collect();
        assert!(
            perm_strs.contains(&"custom-tool"),
            "pre-existing user entry must survive merge"
        );
        assert!(
            perm_strs.contains(&"mcp__new-tool__*"),
            "newly-generated permission must be added"
        );
    }

    #[test]
    fn claude_code_permissions_writes_deny_entries() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec!["mcp__processkit-private-*".to_string()],
            harness: BTreeMap::new(),
        };
        let tools = vec![
            "processkit-workitem".to_string(),
            "processkit-private-admin".to_string(),
        ];

        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();

        let settings_path = tmp.path().join(".claude").join("settings.local.json");
        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();
        let allow: Vec<&str> = parsed["permissions"]["allow"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|v| v.as_str())
            .collect();
        let deny: Vec<&str> = parsed["permissions"]["deny"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|v| v.as_str())
            .collect();

        assert!(allow.contains(&"mcp__processkit-workitem__*"));
        assert!(!allow.contains(&"mcp__processkit-private-admin__*"));
        assert!(deny.contains(&"mcp__processkit-private-admin__*"));
    }

    // ---------------------------------------------------------------------------
    // WS-2 (CLI-3) regression tests: nested-object JSON shape for
    // .claude/settings.local.json — the historical pre-v0.19.3 bug
    // wrote `"permissions.allow"` as a flat dotted top-level key, which
    // Claude Code silently ignored. These tests guard against that
    // shape ever returning.
    // ---------------------------------------------------------------------------

    /// Output JSON must place `allow` at `settings["permissions"]["allow"]`
    /// as an array (nested-object access), NOT at a flat top-level
    /// `"permissions.allow"` key.
    #[test]
    fn claude_code_permissions_writes_nested_object_shape() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-workitem".to_string()];

        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();

        let settings_path = tmp.path().join(".claude").join("settings.local.json");
        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();
        let top = parsed.as_object().expect("top-level must be a JSON object");

        // Positive: nested object access reaches an array.
        let perms_obj = top
            .get("permissions")
            .and_then(|v| v.as_object())
            .expect("settings.permissions must be a nested object");
        assert!(
            perms_obj.get("allow").and_then(|v| v.as_array()).is_some(),
            "settings.permissions.allow must be an array"
        );

        // Negative tripwire: NO flat dotted top-level key.
        assert!(
            !top.contains_key("permissions.allow"),
            "must not contain flat dotted top-level key `permissions.allow` \
             (Claude Code reads `permissions.allow` as nested access; the \
             dotted-top-level shape is the historical CLI-3 bug)"
        );
    }

    /// Pre-existing user entries in `permissions.allow[]` must survive a
    /// re-merge (additive semantics — union with newly-generated entries).
    #[test]
    fn claude_code_permissions_preserves_user_allow_entries() {
        let tmp = TempDir::new().unwrap();
        let settings_path = tmp.path().join(".claude").join("settings.local.json");
        fs::create_dir_all(settings_path.parent().unwrap()).unwrap();

        // Seed with two pre-existing user entries plus an unrelated
        // top-level key.
        let seed = serde_json::json!({
            "unrelated": "preserved",
            "permissions": {
                "allow": ["user-tool-alpha", "user-tool-beta"]
            }
        });
        fs::write(&settings_path, serde_json::to_string_pretty(&seed).unwrap()).unwrap();

        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-workitem".to_string()];

        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();

        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();

        // Unrelated top-level key still there.
        assert_eq!(
            parsed.get("unrelated").and_then(|v| v.as_str()),
            Some("preserved")
        );

        // Both user entries AND the generated entry are present.
        let perms = parsed
            .get("permissions")
            .and_then(|p| p.get("allow"))
            .and_then(|p| p.as_array())
            .expect("permissions.allow must be a nested array");
        let perm_strs: Vec<&str> = perms.iter().filter_map(|p| p.as_str()).collect();
        assert!(
            perm_strs.contains(&"user-tool-alpha"),
            "user entry `user-tool-alpha` must survive re-merge"
        );
        assert!(
            perm_strs.contains(&"user-tool-beta"),
            "user entry `user-tool-beta` must survive re-merge"
        );
        assert!(
            perm_strs.contains(&"mcp__processkit-workitem__*"),
            "newly-generated entry must be merged in"
        );
    }

    /// Running the generator twice on the same input must produce
    /// byte-identical output (idempotency — required so re-syncs don't
    /// thrash the file).
    #[test]
    fn claude_code_permissions_is_idempotent() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string(), "bash".to_string()],
            deny_patterns: vec!["mcp__processkit-private-*".to_string()],
            harness: BTreeMap::new(),
        };
        let tools = vec![
            "processkit-workitem".to_string(),
            "processkit-actor".to_string(),
            "processkit-private-secret".to_string(),
            "bash".to_string(),
            "unrelated".to_string(),
        ];

        // First run.
        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();
        let settings_path = tmp.path().join(".claude").join("settings.local.json");
        let after_first = fs::read_to_string(&settings_path).unwrap();

        // Second run with identical inputs.
        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();
        let after_second = fs::read_to_string(&settings_path).unwrap();

        assert_eq!(
            after_first, after_second,
            "two consecutive runs with identical inputs must produce \
             byte-identical output"
        );
    }

    /// The merged `permissions.allow[]` is deduplicated and sorted (the
    /// `BTreeSet` invariant). This is what makes idempotency hold even
    /// when the on-disk order differs from input order.
    #[test]
    fn claude_code_permissions_dedupes_and_sorts_allow_entries() {
        let tmp = TempDir::new().unwrap();
        let settings_path = tmp.path().join(".claude").join("settings.local.json");
        fs::create_dir_all(settings_path.parent().unwrap()).unwrap();

        // Seed with an entry that will collide with one of the
        // generated entries — after merge it must appear exactly once.
        let seed = serde_json::json!({
            "permissions": {
                "allow": ["mcp__processkit-workitem__*", "z-user-entry", "a-user-entry"]
            }
        });
        fs::write(&settings_path, serde_json::to_string_pretty(&seed).unwrap()).unwrap();

        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-workitem".to_string()];

        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();

        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();
        let perms: Vec<String> = parsed
            .get("permissions")
            .and_then(|p| p.get("allow"))
            .and_then(|p| p.as_array())
            .unwrap()
            .iter()
            .filter_map(|v| v.as_str().map(String::from))
            .collect();

        // Dedup: the duplicate appears exactly once.
        let dup_count = perms
            .iter()
            .filter(|s| s.as_str() == "mcp__processkit-workitem__*")
            .count();
        assert_eq!(dup_count, 1, "duplicate entries must be deduplicated");

        // Sorted: BTreeSet guarantees lexicographic ordering.
        let mut sorted = perms.clone();
        sorted.sort();
        assert_eq!(perms, sorted, "merged allow list must be sorted");
    }

    #[test]
    fn claude_code_permissions_prunes_granular_processkit_when_gateway_collapsed() {
        let tmp = TempDir::new().unwrap();
        let settings_path = tmp.path().join(".claude").join("settings.local.json");
        fs::create_dir_all(settings_path.parent().unwrap()).unwrap();
        let seed = serde_json::json!({
            "permissions": {
                "allow": [
                    "mcp__processkit-workitem-management__*",
                    "mcp__processkit-gateway__*",
                    "mcp__personal-server__*"
                ]
            }
        });
        fs::write(&settings_path, serde_json::to_string_pretty(&seed).unwrap()).unwrap();

        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec![
            "processkit-gateway".to_string(),
            "personal-server".to_string(),
        ];

        generate_claude_code_permissions(tmp.path(), &config, &tools).unwrap();

        let content = fs::read_to_string(&settings_path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();
        let perms: Vec<String> = parsed["permissions"]["allow"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|v| v.as_str().map(String::from))
            .collect();
        assert!(perms.contains(&"mcp__processkit-gateway__*".to_string()));
        assert!(perms.contains(&"mcp__personal-server__*".to_string()));
        assert!(
            !perms.contains(&"mcp__processkit-workitem-management__*".to_string()),
            "stale granular processkit permissions must be removed when .mcp.json is gateway-collapsed"
        );
        assert!(
            parsed
                .get("_aibox_managed_claude_permissions")
                .and_then(|v| v.as_object())
                .is_some(),
            "settings.local should track aibox-managed permission entries"
        );
    }
}
