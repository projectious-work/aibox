//! The [mcp] section.

use serde::Deserialize;
use serde::Serialize;
use std::collections::BTreeMap;

/// One extra MCP server entry defined in `aibox.toml` (team-shared) or
/// `.aibox-local.toml` (personal). Supplements the processkit-managed
/// servers that aibox discovers from the installed skills.
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct ExtraMcpServer {
    /// Server name — used as the key in the `mcpServers` JSON object.
    pub name: String,
    /// Executable to spawn (e.g. `uv`, `npx`, `python3`).
    pub command: String,
    /// Arguments passed to `command`.
    #[serde(default)]
    pub args: Vec<String>,
    /// Optional environment variables injected into the server process.
    #[serde(default)]
    pub env: std::collections::BTreeMap<String, String>,
}

/// `[mcp]` section shared by `aibox.toml` (team-shared servers) and
/// `.aibox-local.toml` (personal servers). Same shape, different semantics.
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct McpSection {
    /// Extra MCP servers to register alongside processkit-managed ones.
    #[serde(default)]
    pub servers: Vec<ExtraMcpServer>,

    /// processkit MCP serving selection. `auto` uses the gateway daemon when
    /// the installed processkit release ships it and falls back to separate
    /// per-skill MCP servers otherwise.
    #[serde(default)]
    pub gateway: McpGatewaySection,

    /// MCP permissions configuration: global allow/deny patterns and per-harness overrides.
    /// Controls which MCP tools are available to each harness via allow/deny lists.
    #[serde(default)]
    pub permissions: McpConfig,
}

/// Serving mode for processkit-managed MCP servers.
#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum McpGatewayMode {
    /// Prefer the processkit-gateway daemon when available, otherwise use the
    /// internal single-process fallback when installed, otherwise use separate
    /// servers.
    #[default]
    Auto,
    /// Always write one server per processkit skill.
    #[serde(rename = "separate", alias = "granular")]
    Granular,
    /// Spawn processkit-gateway directly as a stdio MCP server per harness.
    Stdio,
    /// Use a managed local HTTP daemon plus one stdio proxy per harness.
    #[serde(rename = "daemon", alias = "daemon-proxy")]
    DaemonProxy,
    /// Use the processkit-aggregate-mcp server — a single stdio process that imports
    /// all per-skill MCP servers in-process.  Eliminates the N-process startup cost
    /// that Codex CLI incurs when it eagerly spawns every configured stdio MCP server.
    /// Requires the `aggregate-mcp` processkit skill to be enabled.
    Aggregate,
    /// Like `Aggregate`, but defers per-skill module imports until the first tool call
    /// for each skill, reducing cold-start latency by ~1.58× on typical installations.
    /// Sets `PROCESSKIT_MCP_MODE=lazy_catalog` on the aggregate-mcp server.
    ///
    /// Requires processkit ≥ v0.26.0 and the `aggregate-mcp` processkit skill.
    /// `Auto` does **not** promote to this variant; opt in explicitly via
    /// `[mcp.gateway] mode = "lazy-aggregate"` in `aibox.toml`.
    LazyAggregate,
}

/// `[mcp.gateway]` controls how aibox exposes processkit MCP tools to
/// harnesses. It applies only to processkit-managed servers; team and local
/// MCP servers remain independent entries.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct McpGatewaySection {
    #[serde(default)]
    pub mode: McpGatewayMode,
    #[serde(default)]
    pub lazy_catalog: bool,
    #[serde(default = "default_mcp_gateway_host")]
    pub host: String,
    #[serde(default = "default_mcp_gateway_port")]
    pub port: u16,
    #[serde(default = "default_mcp_gateway_path")]
    pub path: String,
}

impl Default for McpGatewaySection {
    fn default() -> Self {
        Self {
            mode: McpGatewayMode::Auto,
            lazy_catalog: true,
            host: default_mcp_gateway_host(),
            port: default_mcp_gateway_port(),
            path: default_mcp_gateway_path(),
        }
    }
}

impl McpGatewaySection {
    pub fn url(&self) -> String {
        format!("http://{}:{}{}", self.host, self.port, self.path)
    }
}

fn default_mcp_gateway_host() -> String {
    "127.0.0.1".to_string()
}

fn default_mcp_gateway_port() -> u16 {
    8765
}

fn default_mcp_gateway_path() -> String {
    "/mcp".to_string()
}

pub(super) fn mcp_section_is_explicit(mcp: &McpSection) -> bool {
    !mcp.servers.is_empty()
        || mcp.gateway != McpGatewaySection::default()
        || mcp.permissions.default_mode != "ask"
        || !mcp.permissions.allow_patterns.is_empty()
        || !mcp.permissions.deny_patterns.is_empty()
        || !mcp.permissions.harness.is_empty()
}

// ---------------------------------------------------------------------------
// MCP permission configuration from aibox.toml [mcp] section
// ---------------------------------------------------------------------------

/// Configuration for global MCP permission management across all harnesses.
/// Parsed from the `[mcp]` section of aibox.toml.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[allow(dead_code)]
pub struct McpConfig {
    /// Default permission mode: "allow", "ask", or "deny".
    /// Used when no pattern matches a tool name.
    #[serde(default = "default_mode")]
    pub default_mode: String,

    /// Allow-list patterns (glob-style, e.g., "mcp__processkit-*", "bash").
    /// Matched against tool names; first match wins.
    #[serde(default)]
    pub allow_patterns: Vec<String>,

    /// Deny-list patterns (glob-style, e.g., "mcp__private-*").
    /// Matched against tool names; first match wins.
    /// Deny patterns override allow patterns if both match.
    #[serde(default)]
    pub deny_patterns: Vec<String>,

    /// Per-harness overrides. Key is harness name (e.g., "claude-code").
    #[serde(default)]
    pub harness: BTreeMap<String, HarnessOverride>,
}

impl Default for McpConfig {
    fn default() -> Self {
        Self {
            default_mode: default_mode(),
            allow_patterns: Vec::new(),
            deny_patterns: Vec::new(),
            harness: BTreeMap::new(),
        }
    }
}

#[allow(dead_code)]
fn default_mode() -> String {
    "ask".to_string()
}

/// Per-harness override configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[allow(dead_code)]
pub struct HarnessOverride {
    /// Whether this harness is enabled. Default: true.
    #[serde(default = "default_true")]
    pub enabled: bool,

    /// Override global default mode for this harness.
    #[serde(default, alias = "mode")]
    pub default_mode: Option<String>,

    /// Additional allow patterns for this harness only.
    #[serde(default, alias = "extra_patterns")]
    pub allow_patterns: Vec<String>,

    /// Patterns to deny for this harness (override global allow).
    #[serde(default)]
    pub deny_patterns: Vec<String>,
}

impl Default for HarnessOverride {
    fn default() -> Self {
        Self {
            enabled: true,
            default_mode: None,
            allow_patterns: Vec::new(),
            deny_patterns: Vec::new(),
        }
    }
}

#[allow(dead_code)]
fn default_true() -> bool {
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::test_support::parse_toml;

    #[test]
    fn mcp_gateway_mode_accepts_public_names_and_legacy_aliases() {
        for (mode, expected) in [
            ("auto", McpGatewayMode::Auto),
            ("daemon", McpGatewayMode::DaemonProxy),
            ("daemon-proxy", McpGatewayMode::DaemonProxy),
            ("stdio", McpGatewayMode::Stdio),
            ("separate", McpGatewayMode::Granular),
            ("granular", McpGatewayMode::Granular),
        ] {
            let toml = format!(
                r#"
[container]
name = "my-project"

[mcp.gateway]
mode = "{mode}"
"#
            );
            let config = parse_toml(&toml).unwrap();
            assert_eq!(config.mcp.gateway.mode, expected, "mode {mode}");
        }
    }
}
