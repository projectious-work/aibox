//! The harness-neutral description of one MCP server.

use serde::Deserialize;
use serde::Serialize;
use std::collections::BTreeMap;
use std::collections::BTreeSet;

// ---------------------------------------------------------------------------
// Spec types
// ---------------------------------------------------------------------------

/// One MCP server entry as it appears in a per-skill `mcp-config.json`
/// shipped by processkit. Mirrors the Claude Code `mcpServers` shape.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct McpServerSpec {
    /// Server name. Used as the key in the merged `mcpServers` object
    /// for JSON harnesses, the section name `[mcp_servers.<name>]` for
    /// Codex TOML, and the per-file basename for Continue.
    pub name: String,
    /// Executable to spawn (e.g. `uv`, `npx`, `python3`).
    pub command: String,
    /// Arguments passed to `command`. Relative paths to MCP server
    /// scripts are project-root-relative; the harness invokes the
    /// server with cwd = project root.
    #[serde(default)]
    pub args: Vec<String>,
    /// Optional environment variables. Empty by default.
    #[serde(default)]
    pub env: BTreeMap<String, String>,
}

/// Per-skill `mcp-config.json` shape: a wrapper object with a single
/// `mcpServers` key whose value is keyed-by-name (Claude shape).
#[derive(Debug, Clone, Deserialize)]
pub(super) struct PerSkillConfig {
    #[serde(default)]
    #[serde(rename = "mcpServers")]
    pub(super) mcp_servers: BTreeMap<String, RawServerEntry>,
}

#[derive(Debug, Clone, Deserialize)]
pub(super) struct RawServerEntry {
    pub(super) command: String,
    #[serde(default)]
    pub(super) args: Vec<String>,
    #[serde(default)]
    pub(super) env: BTreeMap<String, String>,
}

/// Compute the managed set: server names that came from processkit.
/// The merge writers use this set to decide which entries to remove
/// from the existing harness config before adding the current ones.
pub(super) fn managed_set(specs: &[McpServerSpec]) -> BTreeSet<String> {
    specs.iter().map(|s| s.name.clone()).collect()
}

pub(super) fn processkit_mcp_env(mut env: BTreeMap<String, String>) -> BTreeMap<String, String> {
    env.entry("UV_CACHE_DIR".to_string())
        .or_insert_with(|| "/tmp/aibox/uv-cache".to_string());
    env
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mcp_registration::test_support::spec;

    // ── managed_set ─────────────────────────────────────────────────────

    #[test]
    fn managed_set_dedupes_via_btreeset() {
        let specs = vec![
            spec("a", "uv", &["run"]),
            spec("b", "uv", &["run"]),
            spec("a", "uv", &["run"]), // duplicate
        ];
        let set = managed_set(&specs);
        assert_eq!(set.len(), 2);
        assert!(set.contains("a"));
        assert!(set.contains("b"));
    }
}
