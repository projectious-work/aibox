//! The mcpServers JSON format shared by several harnesses.

use crate::mcp_registration::spec::McpServerSpec;
use anyhow::Context;
use anyhow::Result;
use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

// ---------------------------------------------------------------------------
// Writer 1: Claude-shape `mcpServers` JSON
// ---------------------------------------------------------------------------

/// Write a `.mcp.json`-style file with the standard Claude Code
/// `{"mcpServers": {"<name>": {...}}}` shape. Used for Claude Code,
/// Cursor, and (via the Mistral routing) for Mistral SDK consumers.
///
/// Non-destructive merge:
/// 1. Read existing file (if any) — must already be valid JSON with
///    a top-level `mcpServers` object (or top-level object).
/// 2. Remove every `mcpServers` key whose name is in `managed`.
/// 3. Add the current `specs` entries.
/// 4. Preserve any user-added keys (names not in `managed`).
/// 5. Write back with stable, sorted-key formatting.
pub(in crate::mcp_registration) fn write_mcp_servers_json(
    specs: &[McpServerSpec],
    managed: &BTreeSet<String>,
    path: &Path,
) -> Result<()> {
    let mut top: serde_json::Map<String, serde_json::Value> = if path.is_file() {
        let body = fs::read_to_string(path)
            .with_context(|| format!("failed to read {}", path.display()))?;
        if body.trim().is_empty() {
            serde_json::Map::new()
        } else {
            serde_json::from_str(&body)
                .with_context(|| format!("failed to parse existing JSON at {}", path.display()))?
        }
    } else {
        serde_json::Map::new()
    };

    // Get-or-create the mcpServers object.
    let mcp_servers = top
        .entry("mcpServers".to_string())
        .or_insert_with(|| serde_json::Value::Object(serde_json::Map::new()));

    let obj = mcp_servers.as_object_mut().ok_or_else(|| {
        anyhow::anyhow!("`mcpServers` in {} is not a JSON object", path.display())
    })?;

    // Step 1: remove all keys in the managed set. Preserves user keys.
    obj.retain(|k, _| !managed.contains(k));

    // Step 2: add current managed entries.
    for spec in specs {
        obj.insert(spec.name.clone(), spec_to_json(spec));
    }

    // Ensure parent dir exists (e.g. .cursor/, .gemini/).
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create parent directory {}", parent.display()))?;
    }

    let formatted = serde_json::to_string_pretty(&top).context("failed to serialize MCP config")?;
    fs::write(path, formatted).with_context(|| format!("failed to write {}", path.display()))?;

    Ok(())
}

fn spec_to_json(spec: &McpServerSpec) -> serde_json::Value {
    let mut entry = serde_json::Map::new();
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
    serde_json::Value::Object(entry)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mcp_registration::spec::managed_set;
    use crate::mcp_registration::test_support::spec;
    use tempfile::TempDir;

    // ── write_mcp_servers_json ──────────────────────────────────────────

    #[test]
    fn write_mcp_creates_file_with_specs() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".mcp.json");
        let specs = vec![
            spec("workitem-management", "uv", &["run", "x.py"]),
            spec("decision-record", "uv", &["run", "y.py"]),
        ];
        let managed = managed_set(&specs);
        write_mcp_servers_json(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let obj = parsed["mcpServers"].as_object().unwrap();
        assert_eq!(obj.len(), 2);
        assert_eq!(obj["workitem-management"]["command"], "uv");
        assert_eq!(obj["workitem-management"]["args"][1], "x.py");
    }

    #[test]
    fn write_mcp_preserves_user_added_servers() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".mcp.json");
        // User has a pre-existing .mcp.json with their own server.
        fs::write(
            &path,
            r#"{
                "mcpServers": {
                    "my-custom-server": {
                        "command": "node",
                        "args": ["/path/to/my-server.js"]
                    }
                }
            }"#,
        )
        .unwrap();

        let specs = vec![spec("workitem-management", "uv", &["run", "x.py"])];
        let managed = managed_set(&specs);
        write_mcp_servers_json(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let obj = parsed["mcpServers"].as_object().unwrap();
        assert_eq!(obj.len(), 2);
        assert!(
            obj.contains_key("workitem-management"),
            "managed entry added"
        );
        assert!(obj.contains_key("my-custom-server"), "user entry preserved");
        assert_eq!(obj["my-custom-server"]["command"], "node");
    }

    #[test]
    fn write_mcp_removes_stale_managed_entries() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".mcp.json");
        // Old state: managed set had {a, b}.
        fs::write(
            &path,
            r#"{
                "mcpServers": {
                    "a": {"command": "uv", "args": []},
                    "b": {"command": "uv", "args": []},
                    "user-server": {"command": "node", "args": []}
                }
            }"#,
        )
        .unwrap();

        // New state: managed set is now {a, c}. b is dropped.
        let specs = vec![spec("a", "uv", &["new", "args"]), spec("c", "uv", &[])];
        // The managed set MUST include all old managed names too, so
        // the writer can remove `b`. We simulate the real flow where
        // the cache has the new content but the managed set is the
        // union — actually, in real life the managed set is computed
        // from the CURRENT cache, so old names not in the cache won't
        // appear in the managed set passed in. The writer's contract
        // is "remove keys in managed; add specs". Stale removal
        // requires the caller to track previous-version names.
        //
        // For this test we simulate by passing the union set.
        let mut union_managed: BTreeSet<String> = managed_set(&specs);
        union_managed.insert("b".to_string());

        write_mcp_servers_json(&specs, &union_managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let obj = parsed["mcpServers"].as_object().unwrap();
        assert!(obj.contains_key("a"));
        assert!(obj.contains_key("c"));
        assert!(!obj.contains_key("b"), "stale managed entry removed");
        assert!(obj.contains_key("user-server"), "user entry preserved");
        assert_eq!(obj["a"]["args"][0], "new");
    }

    #[test]
    fn write_mcp_creates_parent_directory() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".cursor/mcp.json");
        let specs = vec![spec("foo", "uv", &[])];
        let managed = managed_set(&specs);
        write_mcp_servers_json(&specs, &managed, &path).unwrap();
        assert!(path.exists());
    }
}
