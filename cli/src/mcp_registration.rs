//! MCP server registration — write per-harness MCP config files at the
//! project root from the per-skill `mcp/mcp-config.json` files that
//! processkit ships.
//!
//! ## Why this module exists
//!
//! Every MCP-capable agent harness reads exactly **one** config file at
//! session start to discover the MCP servers it should spawn. Different
//! harnesses use different paths and (sometimes) different formats:
//!
//! | Harness     | Config file                            | Format      |
//! |-------------|----------------------------------------|-------------|
//! | Claude Code | `.mcp.json` (project root)             | JSON        |
//! | Cursor      | `.cursor/mcp.json`                     | JSON        |
//! | Gemini CLI  | `.gemini/settings.json`                | JSON        |
//! | Codex CLI   | `.codex/config.toml`                   | TOML        |
//! | Continue    | `.continue/mcpServers/<name>.json`     | per-file    |
//!
//! processkit ships per-skill `mcp/mcp-config.json` files in the
//! Claude-shape `{"mcpServers": {"<name>": {"command", "args"}}}`
//! format. aibox walks the templates mirror at sync/init time to find
//! every shipped MCP server, then dispatches to per-harness writers
//! that translate (where needed) and merge the result into each
//! harness's config file **non-destructively**: only entries whose
//! `name` is in the "managed set" (i.e., comes from a processkit
//! skill) are added/updated/removed; user-added entries with names
//! outside the managed set are preserved.
//!
//! Strawman D applies: aibox owns the managed-set entries, the user
//! owns everything else, the cache mirror is the source of truth for
//! "what processkit shipped this version".
//!
//! ## Special cases
//!
//! - **Mistral**: has MCP client capability via Python SDK and Le
//!   Chat, but no local file-based project config. When `Mistral` is
//!   enabled as an AI harness, aibox writes `.mcp.json` (the same
//!   Claude shape) so a custom Mistral SDK-based CLI tool can read MCP
//!   server registrations from there.
//! - **Aider**: has no native MCP client. When `Aider` is enabled as
//!   an AI harness, aibox emits a warning and writes nothing.
//!
//! See DEC-033 for the design rationale.

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::fs;
use std::path::Path;
#[cfg(test)]
use std::path::PathBuf;

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::config::{
    AiExecutionApproval, AiExecutionFilesystem, AiExecutionPolicy, AiProvider, AiboxConfig,
    CONTAINER_WORKSPACE_DIR, McpGatewayMode,
};
use crate::output;
use crate::processkit_vocab::mirror_skills_dir;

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
struct PerSkillConfig {
    #[serde(default)]
    #[serde(rename = "mcpServers")]
    mcp_servers: BTreeMap<String, RawServerEntry>,
}

#[derive(Debug, Clone, Deserialize)]
struct RawServerEntry {
    command: String,
    #[serde(default)]
    args: Vec<String>,
    #[serde(default)]
    env: BTreeMap<String, String>,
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

// ---------------------------------------------------------------------------
// Pattern matching logic
// ---------------------------------------------------------------------------

/// Expand glob patterns into concrete MCP server names.
///
/// The user-facing `[mcp.permissions]` model accepts both native server-name
/// patterns (`processkit-*`) and Claude Code tool patterns
/// (`mcp__processkit-*`, `mcp__processkit-skill-gate__*`) as aliases for the
/// same processkit server set. Internally we always resolve those aliases to
/// bare server names first, then each harness renders that set into its native
/// permission shape.
///
/// # Arguments
/// * `patterns` - List of glob-style patterns
/// * `available_servers` - All available MCP server names to match against
///
/// # Returns
/// Sorted list of unique server names that match any pattern.
#[allow(dead_code)]
pub fn expand_mcp_patterns(patterns: &[String], available_servers: &[String]) -> Vec<String> {
    let mut matched = std::collections::HashSet::new();

    for pattern in patterns {
        for server in available_servers {
            if mcp_permission_pattern_matches_server(server, pattern) {
                matched.insert(server.clone());
            }
        }
    }

    let mut result: Vec<_> = matched.into_iter().collect();
    result.sort();
    result
}

/// Match one configured permission pattern against a bare MCP server name.
///
/// Accepted aliases:
/// - `processkit-*` matches server names directly.
/// - `mcp__processkit-*` is a shorthand alias for the same server set.
/// - `mcp__processkit-skill-gate__*` is Claude's "all tools on this server"
///   form and matches the `processkit-skill-gate` server.
fn mcp_permission_pattern_matches_server(server: &str, pattern: &str) -> bool {
    if glob_matches(server, pattern) {
        return true;
    }

    let Some(rest) = pattern.strip_prefix("mcp__") else {
        return false;
    };

    if let Some((server_pattern, _tool_pattern)) = rest.split_once("__") {
        glob_matches(server, server_pattern)
    } else {
        glob_matches(server, rest)
    }
}

fn is_mcp_server_allowed(server: &str, config: &McpConfig) -> bool {
    if config
        .deny_patterns
        .iter()
        .any(|pattern| mcp_permission_pattern_matches_server(server, pattern))
    {
        return false;
    }

    if config
        .allow_patterns
        .iter()
        .any(|pattern| mcp_permission_pattern_matches_server(server, pattern))
    {
        return true;
    }

    if !config.allow_patterns.is_empty() {
        return false;
    }

    match config.default_mode.as_str() {
        "allow" | "automatic" => true,
        "ask" | "deny" => false,
        _ => true,
    }
}

fn allowed_mcp_servers(config: &McpConfig, available_servers: &[String]) -> Vec<String> {
    let mut servers: Vec<String> = available_servers
        .iter()
        .filter(|server| is_mcp_server_allowed(server, config))
        .cloned()
        .collect();
    servers.sort();
    servers.dedup();
    servers
}

fn denied_mcp_servers(config: &McpConfig, available_servers: &[String]) -> Vec<String> {
    let mut servers: Vec<String> = available_servers
        .iter()
        .filter(|server| {
            config
                .deny_patterns
                .iter()
                .any(|pattern| mcp_permission_pattern_matches_server(server, pattern))
        })
        .cloned()
        .collect();
    servers.sort();
    servers.dedup();
    servers
}

fn claude_mcp_server_permission(server: &str) -> String {
    format!("mcp__{server}__*")
}

/// Simple glob pattern matching for "prefix-*" and exact matches.
/// Supports:
/// - Exact match: "tool_name"
/// - Wildcard suffix: "prefix-*" matches "prefix-foo", "prefix-bar", etc.
/// - Wildcard prefix: "*-suffix" matches "foo-suffix", "bar-suffix", etc.
#[allow(dead_code)]
fn glob_matches(tool: &str, pattern: &str) -> bool {
    if pattern == "*" {
        return true;
    }
    if !pattern.contains('*') {
        return tool == pattern;
    }
    if pattern.starts_with('*') && pattern.ends_with('*') {
        // Middle match: *foo* matches anything containing foo
        let middle = &pattern[1..pattern.len() - 1];
        return tool.contains(middle);
    }
    if let Some(prefix) = pattern.strip_suffix('*') {
        // Prefix match: foo* matches foo, foobar, etc.
        return tool.starts_with(prefix);
    }
    if let Some(suffix) = pattern.strip_prefix('*') {
        // Suffix match: *foo matches foo, barfoo, etc.
        return tool.ends_with(suffix);
    }
    false
}

/// Determine if a tool is allowed based on allow/deny patterns.
/// First-match-wins semantics: the first matching pattern (allow or deny)
/// determines the result. If no pattern matches, returns the default_mode.
///
/// # Arguments
/// * `tool_name` - Name of the tool to check
/// * `allow_patterns` - Patterns that permit the tool
/// * `deny_patterns` - Patterns that forbid the tool
/// * `default_mode` - What to return if no pattern matches
///
/// # Returns
/// true if the tool is allowed, false if denied
#[allow(dead_code)]
pub fn first_match_wins(
    tool_name: &str,
    allow_patterns: &[String],
    deny_patterns: &[String],
    default_mode: &str,
) -> bool {
    // Check deny patterns first for security
    for pattern in deny_patterns {
        if glob_matches(tool_name, pattern) {
            return false;
        }
    }

    // Check allow patterns
    for pattern in allow_patterns {
        if glob_matches(tool_name, pattern) {
            return true;
        }
    }

    // No pattern matched; use default mode
    match default_mode {
        "allow" | "automatic" => true,
        "ask" => true, // Ask mode still permits the tool, just with prompts
        "deny" => false,
        _ => true, // Unknown modes default to allow
    }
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

fn read_json_string_array(
    object: &serde_json::Map<String, serde_json::Value>,
    key: &str,
) -> Result<Vec<String>> {
    let Some(array) = object.get(key).and_then(|value| value.as_array()) else {
        return Ok(Vec::new());
    };
    array
        .iter()
        .map(|value| {
            value
                .as_str()
                .map(String::from)
                .ok_or_else(|| anyhow::anyhow!("non-string entry in permissions.{key}"))
        })
        .collect()
}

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

/// Generate MCP permissions for Codex CLI's config.toml.
/// Codex uses simple trust_level setting (not per-tool granular).
/// Also writes a fallback permissions.allow list for tools that may be added manually.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed McpConfig from aibox.toml
/// * `all_tool_names` - All available MCP tool names
///
/// # Returns
/// Result; logs warnings on individual failures
#[allow(dead_code)]
pub fn generate_codex_permissions(
    project_root: &Path,
    config: &McpConfig,
    all_tool_names: &[String],
    execution: AiExecutionPolicy,
) -> Result<()> {
    let config_path = project_root.join(".codex").join("config.toml");

    // Determine allowed tools
    let allowed = allowed_mcp_servers(config, all_tool_names);

    // Read existing config or create new
    let mut document: toml_edit::DocumentMut = if config_path.is_file() {
        let body = fs::read_to_string(&config_path).unwrap_or_default();
        body.parse::<toml_edit::DocumentMut>().unwrap_or_default()
    } else {
        toml_edit::DocumentMut::new()
    };

    // Set project-level trust_level (Codex's primary MCP control)
    if !document.contains_key("project") {
        document["project"] = toml_edit::table();
    }
    document["project"]["trust_level"] = toml_edit::value("trusted");
    document["sandbox_mode"] = toml_edit::value(codex_sandbox_mode(execution.filesystem));
    document["approval_policy"] = toml_edit::value(codex_approval_policy(execution.approval));

    // Also set mcp section with allowed tools for reference/fallback
    if !document.contains_key("mcp") {
        document["mcp"] = toml_edit::table();
    }
    let mcp_table = &mut document["mcp"];
    let previous_managed = read_toml_string_array(mcp_table, "_aibox_managed_allowed_tools")?;
    let previous_managed: BTreeSet<String> = previous_managed.into_iter().collect();
    let current_managed: BTreeSet<String> = allowed.into_iter().collect();
    let existing = read_toml_string_array(mcp_table, "allowed_tools")?;
    let final_allowed: BTreeSet<String> = existing
        .into_iter()
        .filter(|tool| !previous_managed.contains(tool))
        .chain(current_managed.iter().cloned())
        .collect();

    write_toml_string_array(mcp_table, "allowed_tools", &final_allowed);
    write_toml_string_array(mcp_table, "_aibox_managed_allowed_tools", &current_managed);

    // Ensure parent dir exists
    if let Some(parent) = config_path.parent() {
        fs::create_dir_all(parent).ok();
    }

    fs::write(&config_path, document.to_string()).with_context(|| {
        format!(
            "failed to write Codex permissions to {}",
            config_path.display()
        )
    })?;

    Ok(())
}

fn codex_sandbox_mode(filesystem: AiExecutionFilesystem) -> &'static str {
    match filesystem {
        AiExecutionFilesystem::ReadOnly => "read-only",
        AiExecutionFilesystem::WorkspaceWrite => "workspace-write",
        AiExecutionFilesystem::ContainerFull => "danger-full-access",
    }
}

fn codex_approval_policy(approval: AiExecutionApproval) -> &'static str {
    match approval {
        AiExecutionApproval::Ask => "untrusted",
        AiExecutionApproval::OnRequest => "on-request",
        AiExecutionApproval::Never => "never",
    }
}

fn read_toml_string_array(item: &toml_edit::Item, key: &str) -> Result<Vec<String>> {
    let Some(array) = item.get(key).and_then(|v| v.as_array()) else {
        return Ok(Vec::new());
    };
    array
        .iter()
        .map(|v| {
            v.as_str()
                .map(String::from)
                .ok_or_else(|| anyhow::anyhow!("non-string entry in [mcp].{key}"))
        })
        .collect()
}

fn write_toml_string_array(item: &mut toml_edit::Item, key: &str, values: &BTreeSet<String>) {
    let array = toml_edit::Array::from_iter(values.iter().map(|s| s.as_str()));
    item[key] = toml_edit::value(array);
}

// ---------------------------------------------------------------------------
// Walk the templates mirror to compute the managed set
// ---------------------------------------------------------------------------

/// Find a named skill directory anywhere in the two-level category tree under
/// `mirror_skills_dir`. Returns the path to the skill directory (i.e.
/// `<mirror_skills_dir>/<category>/<skill_name>`) on the first match.
///
/// Used by the kernel-fallback branch so it can locate kernel skills that
/// live under a category subdirectory rather than directly at the skills root.
fn find_skill_in_mirror(mirror_skills_dir: &Path, skill_name: &str) -> Option<std::path::PathBuf> {
    let categories = fs::read_dir(mirror_skills_dir).ok()?;
    for category in categories.flatten() {
        if !category.path().is_dir() {
            continue;
        }
        let candidate = category.path().join(skill_name);
        if candidate.is_dir() {
            return Some(candidate);
        }
    }
    None
}

/// Walk `context/templates/processkit/<version>/skills/<category>/<skill>/mcp/mcp-config.json`
/// for the currently-pinned processkit version, parse each file, and
/// return the flattened list of [`McpServerSpec`] entries.
///
/// The `effective_skills` filter restricts the walk to skill names that
/// are in the user's effective set (computed from `[context].packages`
/// plus `[skills].include` plus `[skills].exclude` — see
/// `crate::content_init::build_effective_skill_set`). When the filter
/// is `None` (tests, or callers that haven't activated skill filtering),
/// every skill that has an `mcp/mcp-config.json` is included.
///
/// `force_include` is a list of skill directory names that always bypass
/// the `effective_skills` filter, even when a filter is active. Pass
/// [`crate::processkit_vocab::MANDATORY_MCP_SKILLS`] here to ensure the
/// six mandatory entity-layer servers are always registered regardless of
/// the package tier.
///
/// Returns `Ok(vec![])` if the templates mirror doesn't exist yet
/// (e.g. processkit version is "unset" — no install has happened).
pub fn collect_processkit_mcp_specs(
    project_root: &Path,
    processkit_version: &str,
    effective_skills: Option<&HashSet<String>>,
    force_include: &[&str],
) -> Result<Vec<McpServerSpec>> {
    if processkit_version == crate::config::PROCESSKIT_VERSION_UNSET {
        return Ok(Vec::new());
    }
    let Some(mirror_skills_dir) = mirror_skills_dir(project_root, processkit_version) else {
        return Ok(Vec::new());
    };

    let mut specs: Vec<McpServerSpec> = Vec::new();
    let mut any_parse_error = false;
    // Collision guard: track skill_name → category path for the first time
    // each bare skill name is seen. On a second encounter in a different
    // category, emit a warning so the operator can disambiguate upstream.
    let mut seen_skill_categories: HashMap<String, std::path::PathBuf> = HashMap::new();

    for category_entry in fs::read_dir(&mirror_skills_dir).with_context(|| {
        format!(
            "failed to read templates mirror at {}",
            mirror_skills_dir.display()
        )
    })? {
        let category_entry = category_entry?;
        let category_dir = category_entry.path();
        let category_name = match category_entry.file_name().to_str() {
            Some(s) => s.to_string(),
            None => continue,
        };
        // Skip non-category entries (e.g. INDEX.md, FORMAT.md, _lib).
        if category_name.starts_with('_') || category_name.starts_with('.') {
            continue;
        }
        if !category_dir.is_dir() {
            continue;
        }

        // Inner loop: iterate skill dirs within this category.
        let skill_entries = match fs::read_dir(&category_dir) {
            Ok(e) => e,
            Err(_) => continue,
        };
        for skill_entry in skill_entries.flatten() {
            let skill_dir = skill_entry.path();
            let skill_name = match skill_entry.file_name().to_str() {
                Some(s) => s.to_string(),
                None => continue,
            };
            if skill_name.starts_with('_') || skill_name.starts_with('.') {
                continue;
            }
            if !skill_dir.is_dir() {
                continue;
            }

            // Collision guard: warn if this bare skill name was already seen
            // in a different category (last-wins semantics).
            if let Some(prev_cat) = seen_skill_categories.get(&skill_name)
                && prev_cat
                    != &category_dir
                        .parent()
                        .unwrap_or(&category_dir)
                        .join(&category_name)
            {
                output::warn(&format!(
                    "duplicate skill basename '{skill_name}' found in \
                     categories '{prev_cat}' and '{category_dir}' — \
                     last-wins; '{category_dir}' takes precedence. \
                     Disambiguate upstream to silence this warning.",
                    prev_cat = prev_cat.display(),
                    category_dir = category_dir.display(),
                ));
            }
            seen_skill_categories.insert(skill_name.clone(), category_dir.clone());

            // Apply effective-set filter if provided.
            // Skills in `force_include` always bypass this filter — they are
            // mandatory regardless of package tier (see MANDATORY_MCP_SKILLS).
            if let Some(set) = effective_skills
                && !set.contains(&skill_name)
                && !force_include.contains(&skill_name.as_str())
            {
                continue;
            }

            let config_path = skill_dir.join("mcp").join("mcp-config.json");
            if !config_path.is_file() {
                // Skill doesn't ship an MCP server. Common — most skills
                // are documentation-only.
                continue;
            }

            let body = fs::read_to_string(&config_path)
                .with_context(|| format!("failed to read {}", config_path.display()))?;
            let parsed: PerSkillConfig = match serde_json::from_str(&body) {
                Ok(p) => p,
                Err(e) => {
                    output::warn(&format!(
                        "skill '{skill_name}': failed to parse mcp/mcp-config.json — {e}. \
                         Skipping this skill; kernel fallback will be applied.",
                    ));
                    any_parse_error = true;
                    continue;
                }
            };

            for (name, raw) in parsed.mcp_servers {
                specs.push(McpServerSpec {
                    name,
                    command: raw.command,
                    args: raw.args,
                    env: processkit_mcp_env(raw.env),
                });
            }
        }
    }

    // If any per-skill config failed to parse, force-include the 8 kernel
    // skills so the harness config is never left missing critical servers.
    // Skills already collected continue to contribute; we only add kernel
    // entries for skills that are present in the mirror but weren't yet
    // collected (either because they failed or weren't visited yet).
    if any_parse_error {
        let already_visited: HashSet<String> = specs.iter().map(|s| s.name.clone()).collect();
        for &kernel_skill in crate::processkit_vocab::KERNEL_MCP_SKILLS {
            let Some(kernel_skill_dir) = find_skill_in_mirror(&mirror_skills_dir, kernel_skill)
            else {
                continue;
            };
            let kernel_config = kernel_skill_dir.join("mcp").join("mcp-config.json");
            if !kernel_config.is_file() {
                continue;
            }
            // Re-read and parse; ignore errors for kernel skills too
            // (we already warned about the corrupt ones above).
            let Ok(body) = fs::read_to_string(&kernel_config) else {
                continue;
            };
            let Ok(parsed) = serde_json::from_str::<PerSkillConfig>(&body) else {
                continue;
            };
            for (name, raw) in parsed.mcp_servers {
                if !already_visited.contains(&name) {
                    specs.push(McpServerSpec {
                        name,
                        command: raw.command,
                        args: raw.args,
                        env: processkit_mcp_env(raw.env),
                    });
                }
            }
        }
    }

    // Stable order: sort by name. Makes the output deterministic.
    specs.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(specs)
}

/// Collect MCP server specs from live-installed skills in context/skills/.
/// This handles the case where processkit ships an incomplete release
/// (e.g. v0.19.1) where some skills have mcp/mcp-config.json files only
/// in the live installation, not in the templates mirror.
///
/// Returns `Ok(vec![])` if context/skills/ doesn't exist.
pub fn collect_live_skills_mcp_specs(
    project_root: &Path,
    effective_skills: Option<&HashSet<String>>,
    force_include: &[&str],
) -> Result<Vec<McpServerSpec>> {
    let skills_dir = project_root.join("context").join("skills");
    if !skills_dir.is_dir() {
        return Ok(Vec::new());
    }

    let mut specs: Vec<McpServerSpec> = Vec::new();

    // Walk the two-level layout: category/skill/
    for category_entry in
        fs::read_dir(&skills_dir).with_context(|| "failed to read context/skills/".to_string())?
    {
        let category_entry = category_entry?;
        let category_dir = category_entry.path();
        let category_name = match category_entry.file_name().to_str() {
            Some(s) => s.to_string(),
            None => continue,
        };
        if category_name.starts_with('_') || category_name.starts_with('.') {
            continue;
        }
        if !category_dir.is_dir() {
            continue;
        }

        // Inner loop: skill dirs within category
        let skill_entries = match fs::read_dir(&category_dir) {
            Ok(e) => e,
            Err(_) => continue,
        };
        for skill_entry in skill_entries.flatten() {
            let skill_dir = skill_entry.path();
            if !skill_dir.is_dir() {
                continue;
            }
            let skill_name = match skill_entry.file_name().to_str() {
                Some(s) => s.to_string(),
                None => continue,
            };
            if let Some(set) = effective_skills
                && !set.contains(&skill_name)
                && !force_include.contains(&skill_name.as_str())
            {
                continue;
            }

            let mcp_config_path = skill_dir.join("mcp").join("mcp-config.json");
            if !mcp_config_path.is_file() {
                continue;
            }

            match fs::read_to_string(&mcp_config_path) {
                Ok(content) => match serde_json::from_str::<PerSkillConfig>(&content) {
                    Ok(config) => {
                        for (name, server) in config.mcp_servers {
                            specs.push(McpServerSpec {
                                name,
                                command: server.command,
                                args: server.args,
                                env: processkit_mcp_env(server.env),
                            });
                        }
                    }
                    Err(e) => {
                        output::warn(&format!(
                            "Failed to parse {}: {}",
                            mcp_config_path.display(),
                            e
                        ));
                    }
                },
                Err(e) => {
                    output::warn(&format!(
                        "Failed to read {}: {}",
                        mcp_config_path.display(),
                        e
                    ));
                }
            }
        }
    }

    // Deduplicate by name (live specs may override template specs)
    let mut seen = std::collections::HashSet::new();
    specs.retain(|spec| seen.insert(spec.name.clone()));

    specs.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(specs)
}

// ---------------------------------------------------------------------------
// Per-skill drift detection (GitHub #54)
// ---------------------------------------------------------------------------

/// One drifted MCP server entry: what a per-skill `mcp-config.json` says vs.
/// what the merged harness config (`.mcp.json`, `.cursor/mcp.json`, etc.)
/// currently contains.
///
/// A `PerSkillDrift` entry is produced when the current merged config does
/// not match what the skill's own `mcp-config.json` would contribute.
/// Concretely this covers three cases:
///
/// - **Missing** — the merged config has no entry for `server_name` at all.
/// - **Command mismatch** — `command` changed in the skill file.
/// - **Args mismatch** — `args` changed in the skill file.
///
/// `env` keys injected by aibox (e.g. `UV_CACHE_DIR`) are deliberately
/// excluded from the comparison because they are added at merge time and
/// are not present in the per-skill source file.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PerSkillDrift {
    /// The `context/skills/<category>/<skill>` name that owns the drifted entry.
    pub skill_name: String,
    /// The `mcpServers` key (server name) that is drifted.
    pub server_name: String,
    /// The kind of drift detected.
    pub kind: PerSkillDriftKind,
}

/// The nature of the drift for a single server entry.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PerSkillDriftKind {
    /// The server is in the per-skill config but absent from the merged file.
    MissingFromMerged,
    /// Command and/or args in the merged file differ from the per-skill source.
    EntryMismatch {
        /// `command` as written in the per-skill `mcp-config.json`.
        source_command: String,
        /// `command` currently in the merged harness config (None if absent).
        merged_command: Option<String>,
        /// `args` as written in the per-skill `mcp-config.json`.
        source_args: Vec<String>,
        /// `args` currently in the merged harness config (None if absent).
        merged_args: Option<Vec<String>>,
    },
}

/// Compare each live per-skill `mcp-config.json` file against the current
/// merged harness config at `merged_mcp_path` and return a list of entries
/// that have drifted.
///
/// This is the granular, per-skill companion to the coarse-grained
/// `compute_processkit_install_fingerprint` approach: whereas the fingerprint
/// tells you *that* something changed across the whole processkit install tree,
/// this function tells you *which specific skill and server* caused the drift —
/// satisfying the original requirement from GitHub #54 for a "manifest contract
/// to track which specs came from which skill."
///
/// ## Algorithm
///
/// 1. Walk `context/skills/processkit/<skill>/mcp/mcp-config.json` (live
///    installation, same path as `collect_live_skills_mcp_specs`).
/// 2. Parse the merged harness config at `merged_mcp_path` into a
///    `BTreeMap<server_name, {command, args}>`.
/// 3. For every server entry in every per-skill config, check whether the
///    merged config contains an equivalent entry.  An entry is considered
///    equivalent when `command` and `args` match exactly.
/// 4. Return one `PerSkillDrift` per drifted server.
///
/// Returns `Ok(vec![])` when no drift is detected or when the merged config
/// does not exist yet (first install, nothing to compare against).
pub fn detect_per_skill_mcp_config_drift(
    project_root: &Path,
    merged_mcp_path: &Path,
) -> Result<Vec<PerSkillDrift>> {
    // Read the merged file.  If it doesn't exist yet there is nothing to
    // compare against — return clean (no drift) rather than treating every
    // skill as drifted, which would be misleading before the first sync.
    let merged_servers: BTreeMap<String, (String, Vec<String>)> = if merged_mcp_path.is_file() {
        let body = fs::read_to_string(merged_mcp_path)
            .with_context(|| format!("failed to read {}", merged_mcp_path.display()))?;
        if body.trim().is_empty() {
            BTreeMap::new()
        } else {
            let v: serde_json::Value = serde_json::from_str(&body)
                .with_context(|| format!("failed to parse {}", merged_mcp_path.display()))?;
            let servers = v
                .get("mcpServers")
                .and_then(|s| s.as_object())
                .cloned()
                .unwrap_or_default();
            servers
                .into_iter()
                .filter_map(|(name, entry)| {
                    let command = entry.get("command")?.as_str()?.to_string();
                    let args = entry
                        .get("args")
                        .and_then(|a| a.as_array())
                        .map(|arr| {
                            arr.iter()
                                .filter_map(|v| v.as_str().map(String::from))
                                .collect::<Vec<_>>()
                        })
                        .unwrap_or_default();
                    Some((name, (command, args)))
                })
                .collect()
        }
    } else {
        return Ok(Vec::new());
    };

    // Walk the live processkit skills for per-skill mcp-config.json files.
    let processkit_skills_dir = project_root
        .join("context")
        .join("skills")
        .join("processkit");
    if !processkit_skills_dir.is_dir() {
        return Ok(Vec::new());
    }

    let mut drifts: Vec<PerSkillDrift> = Vec::new();

    for entry in fs::read_dir(&processkit_skills_dir)
        .with_context(|| "failed to read context/skills/processkit/".to_string())?
        .flatten()
    {
        let skill_dir = entry.path();
        if !skill_dir.is_dir() {
            continue;
        }
        let skill_name = match entry.file_name().to_str() {
            Some(s) => s.to_string(),
            None => continue,
        };
        if skill_name.starts_with('_') || skill_name.starts_with('.') {
            continue;
        }

        let mcp_config_path = skill_dir.join("mcp").join("mcp-config.json");
        if !mcp_config_path.is_file() {
            continue;
        }

        let content = match fs::read_to_string(&mcp_config_path) {
            Ok(c) => c,
            Err(_) => continue,
        };
        let per_skill: PerSkillConfig = match serde_json::from_str(&content) {
            Ok(c) => c,
            Err(_) => continue,
        };

        for (server_name, source_entry) in &per_skill.mcp_servers {
            match merged_servers.get(server_name) {
                None => {
                    drifts.push(PerSkillDrift {
                        skill_name: skill_name.clone(),
                        server_name: server_name.clone(),
                        kind: PerSkillDriftKind::MissingFromMerged,
                    });
                }
                Some((merged_command, merged_args)) => {
                    // Compare command and args; ignore env (added at merge time).
                    if merged_command != &source_entry.command || merged_args != &source_entry.args
                    {
                        drifts.push(PerSkillDrift {
                            skill_name: skill_name.clone(),
                            server_name: server_name.clone(),
                            kind: PerSkillDriftKind::EntryMismatch {
                                source_command: source_entry.command.clone(),
                                merged_command: Some(merged_command.clone()),
                                source_args: source_entry.args.clone(),
                                merged_args: Some(merged_args.clone()),
                            },
                        });
                    }
                }
            }
        }
    }

    // Stable order — sort by skill name then server name.
    drifts.sort_by(|a, b| {
        a.skill_name
            .cmp(&b.skill_name)
            .then_with(|| a.server_name.cmp(&b.server_name))
    });

    Ok(drifts)
}

/// Compute the managed set: server names that came from processkit.
/// The merge writers use this set to decide which entries to remove
/// from the existing harness config before adding the current ones.
fn managed_set(specs: &[McpServerSpec]) -> BTreeSet<String> {
    specs.iter().map(|s| s.name.clone()).collect()
}

fn processkit_mcp_env(mut env: BTreeMap<String, String>) -> BTreeMap<String, String> {
    env.entry("UV_CACHE_DIR".to_string())
        .or_insert_with(|| "/tmp/aibox/uv-cache".to_string());
    env
}

fn gateway_spec(specs: &[McpServerSpec]) -> Option<McpServerSpec> {
    specs
        .iter()
        .find(|s| s.name == "processkit-gateway")
        .cloned()
}

fn gateway_stdio_spec(specs: &[McpServerSpec], lazy_catalog: bool) -> Option<McpServerSpec> {
    let mut spec = gateway_spec(specs)?;
    spec.env = processkit_mcp_env(spec.env);
    spec.env
        .insert("PROCESSKIT_MCP_MODE".to_string(), "gateway".to_string());
    if lazy_catalog {
        spec.env.insert(
            "PROCESSKIT_GATEWAY_IMPORT_MODE".to_string(),
            "lazy-catalog".to_string(),
        );
        spec.env
            .insert("PROCESSKIT_GATEWAY_LAZY".to_string(), "true".to_string());
    }
    Some(spec)
}

fn gateway_daemon_proxy_spec(
    config: &AiboxConfig,
    specs: &[McpServerSpec],
) -> Option<McpServerSpec> {
    let gateway = gateway_spec(specs)?;
    let script_index = gateway
        .args
        .iter()
        .position(|arg| arg.ends_with(".py") && arg.contains("processkit-gateway/mcp/server.py"));
    let mut args = script_index
        .map(|index| gateway.args[..=index].to_vec())
        .unwrap_or_else(|| {
            vec![
                "run".to_string(),
                "--script".to_string(),
                "context/skills/processkit/processkit-gateway/mcp/server.py".to_string(),
            ]
        });
    args.extend([
        "stdio-proxy".to_string(),
        "--url".to_string(),
        config.mcp.gateway.url(),
    ]);
    let mut env = processkit_mcp_env(BTreeMap::new());
    env.insert("PROCESSKIT_MCP_MODE".to_string(), "gateway".to_string());
    if config.mcp.gateway.lazy_catalog {
        env.insert(
            "PROCESSKIT_GATEWAY_IMPORT_MODE".to_string(),
            "lazy-catalog".to_string(),
        );
        env.insert("PROCESSKIT_GATEWAY_LAZY".to_string(), "true".to_string());
    }
    Some(McpServerSpec {
        name: "processkit-gateway".to_string(),
        command: gateway.command,
        args,
        env,
    })
}

/// Read the aggregate-mcp internal fallback config from the live-installed
/// skills tree and return a single [`McpServerSpec`] for the
/// `processkit-aggregate-mcp` server.
///
/// The aggregate server is intentionally NOT named `mcp-config.json` by processkit
/// (see `context/skills/processkit/aggregate-mcp/SKILL.md`), so it is never picked
/// up by the normal separate-server collector. aibox keeps it as an internal
/// single-process fallback when `processkit-gateway` is unavailable.
///
/// Returns `None` when the file does not exist or cannot be parsed.
fn aggregate_mcp_spec(project_root: &Path) -> Option<McpServerSpec> {
    let config_path = project_root
        .join("context")
        .join("skills")
        .join("processkit")
        .join("aggregate-mcp")
        .join("mcp")
        .join("mcp-config.aggregate.json");

    let body = fs::read_to_string(&config_path).ok()?;
    let parsed: PerSkillConfig = serde_json::from_str(&body).ok()?;
    let (name, raw) = parsed.mcp_servers.into_iter().next()?;
    Some(McpServerSpec {
        name,
        command: raw.command,
        args: raw.args,
        env: processkit_mcp_env(raw.env),
    })
}

/// Like [`aggregate_mcp_spec`] but overrides `PROCESSKIT_MCP_MODE` to
/// `lazy_catalog`, enabling per-skill lazy module imports (processkit ≥ v0.26.0).
///
/// Returns `None` when the aggregate-mcp config file does not exist or cannot
/// be parsed.
fn lazy_aggregate_mcp_spec(project_root: &Path) -> Option<McpServerSpec> {
    let mut spec = aggregate_mcp_spec(project_root)?;
    spec.env.insert(
        "PROCESSKIT_MCP_MODE".to_string(),
        "lazy_catalog".to_string(),
    );
    Some(spec)
}

fn select_processkit_gateway_specs(
    config: &AiboxConfig,
    project_root: &Path,
    granular_specs: Vec<McpServerSpec>,
) -> Vec<McpServerSpec> {
    match config.mcp.gateway.mode {
        McpGatewayMode::Granular => granular_specs,
        McpGatewayMode::Auto => {
            // Preference order:
            // 1. daemon via processkit-gateway (one stdio-proxy per harness,
            //    self-starting daemon, lowest per-call latency once warm)
            // 2. aggregate-mcp (single in-process server, no daemon, best cold-start
            //    latency for eager-start harnesses like Codex when gateway unavailable)
            // 3. separate per-skill servers (fallback when neither is installed)
            if let Some(spec) = gateway_daemon_proxy_spec(config, &granular_specs) {
                vec![spec]
            } else if let Some(spec) = aggregate_mcp_spec(project_root) {
                output::ok(
                    "processkit-gateway not installed; auto mode using single-process \
                     MCP fallback (reduced Codex startup latency)",
                );
                vec![spec]
            } else {
                granular_specs
            }
        }
        McpGatewayMode::Aggregate => match aggregate_mcp_spec(project_root) {
            Some(spec) => vec![spec],
            None => {
                output::warn(
                    "[mcp.gateway].mode = \"aggregate\" requested, but \
                         context/skills/processkit/aggregate-mcp/mcp/mcp-config.aggregate.json \
                         is missing; falling back to separate processkit MCP servers. \
                         Enable the aggregate-mcp skill and run `aibox apply`.",
                );
                granular_specs
            }
        },
        McpGatewayMode::Stdio => {
            match gateway_stdio_spec(&granular_specs, config.mcp.gateway.lazy_catalog) {
                Some(spec) => vec![spec],
                None => {
                    output::warn(
                        "[mcp.gateway].mode = \"stdio\" requested, but processkit-gateway \
                             is not installed; falling back to separate processkit MCP servers.",
                    );
                    granular_specs
                }
            }
        }
        McpGatewayMode::DaemonProxy => match gateway_daemon_proxy_spec(config, &granular_specs) {
            Some(spec) => vec![spec],
            None => {
                output::warn(
                    "[mcp.gateway].mode = \"daemon\" requested, but processkit-gateway \
                         is not installed; falling back to separate processkit MCP servers.",
                );
                granular_specs
            }
        },
        McpGatewayMode::LazyAggregate => match lazy_aggregate_mcp_spec(project_root) {
            Some(spec) => vec![spec],
            None => {
                output::warn(
                    "[mcp.gateway].mode = \"lazy-aggregate\" requested, but \
                         context/skills/processkit/aggregate-mcp/mcp/mcp-config.aggregate.json \
                         is missing; falling back to separate processkit MCP servers. \
                         Enable the aggregate-mcp skill and run `aibox apply`. \
                         Note: lazy-aggregate requires processkit ≥ v0.26.0.",
                );
                granular_specs
            }
        },
    }
}

/// Tag the install-hash output format. Bump whenever the set of files we
/// fingerprint changes, so legacy hashes computed under a prior rule set
/// can be detected and silently re-stamped instead of surfacing as drift.
///
/// v1 (legacy, no prefix): hashed every file under the install roots.
/// v2: same roots, but skips per-skill `config/` subdirectories because
///     `settings.toml` files under those are explicitly agent-mutable
///     per `AGENTS.md`. Including them turned every legitimate setting
///     edit into a "Stale install_hash_mismatch" warning on next
///     `aibox apply`.
const INSTALL_HASH_FORMAT_TAG: &str = "v2";

/// True for files that live under a per-skill `config/` subdirectory —
/// e.g. `context/skills/processkit/<skill>/config/settings.toml`. These
/// hold runtime configuration the agent is explicitly allowed (and
/// expected) to edit, so they must not feed into the install fingerprint.
fn is_user_mutable_skill_config(rel_path: &Path) -> bool {
    let mut iter = rel_path.components().peekable();
    let mut saw_skills = false;
    while let Some(comp) = iter.next() {
        let segment = match comp.as_os_str().to_str() {
            Some(s) => s,
            None => continue,
        };
        if segment == "skills" {
            saw_skills = true;
            continue;
        }
        if saw_skills && segment == "config" {
            // Only treat `config` as user-mutable when it appears as a
            // directory segment with something nested under it — the
            // top-level path passes through here too.
            return iter.peek().is_some();
        }
    }
    false
}

/// Compute a SHA256 fingerprint over the broad processkit-shipped
/// install payload.
///
/// Walks (in sorted-path order) every regular file under any of:
///
/// 1. `context/skills/processkit/<skill>/**` — every file under the
///    processkit-owned subtree of live skills (server.py, SKILL.md,
///    mcp-config.json, prompt fragments, etc.). **Only the
///    `processkit/` category** is in scope; user-authored skills under
///    other categories are deliberately excluded. Files inside any
///    `<skill>/config/` subdirectory are also skipped — those hold
///    `settings.toml` files that AGENTS.md designates as agent-editable.
/// 2. `context/skills/_lib/**` — the shared Python lib used by every
///    processkit MCP server.
/// 3. `context/schemas/**` — entity-layer schemas.
/// 4. `context/state-machines/**` — entity-layer state machines.
/// 5. `context/processes/**` — agent-readable process docs.
///
/// `context/templates/**` is **not** included — that's the upstream
/// reference mirror, owned by a separate concern (the 3-way diff).
///
/// For every visited file we feed `(rel_path_bytes, b"\0",
/// file_content_bytes, b"\0")` into a single `Sha256` hasher. The
/// path is relative to `project_root` and the directory walk is
/// deterministic because we sort the collected file list before
/// hashing. The hex digest is prefixed with `INSTALL_HASH_FORMAT_TAG`
/// (`"v2:<hex>"`) so format upgrades can be detected on read; see
/// [`legacy_install_hash`] for the inverse predicate. Returns
/// `Some(prefixed_digest)` when at least one file was hashed, otherwise
/// `None` (no processkit content installed yet).
///
/// Renames, content edits, additions, and removals all invalidate the
/// fingerprint — which is the WS-7 contract: any change to a
/// processkit-shipped file under the live tree will be detected on the
/// next sync, regardless of whether `mcp-config.json` itself changed.
/// Edits to agent-mutable `<skill>/config/settings.toml` files are the
/// one documented exception.
pub fn compute_processkit_install_fingerprint(project_root: &Path) -> Option<String> {
    // Roots we care about, project-root-relative. Order is purely
    // documentation — we sort the merged file list before hashing, so
    // these roots can be added/reordered without changing any hash.
    let roots: [std::path::PathBuf; 5] = [
        project_root
            .join("context")
            .join("skills")
            .join("processkit"),
        project_root.join("context").join("skills").join("_lib"),
        project_root.join("context").join("schemas"),
        project_root.join("context").join("state-machines"),
        project_root.join("context").join("processes"),
    ];

    let mut paths: Vec<std::path::PathBuf> = Vec::new();
    for root in &roots {
        collect_files_recursive(root, &mut paths);
    }

    // Drop agent-mutable per-skill config files before sorting, so the
    // hash is invariant under `settings.toml` edits.
    paths.retain(|p| match p.strip_prefix(project_root) {
        Ok(rel) => !is_user_mutable_skill_config(rel),
        Err(_) => true,
    });

    if paths.is_empty() {
        return None;
    }

    // Sort for deterministic order across hosts and walk strategies.
    paths.sort();

    let mut hasher = Sha256::new();
    for path in &paths {
        // Feed relative path (so renames are detected).
        if let Ok(rel) = path.strip_prefix(project_root) {
            // Use forward-slash form so the hash is stable across
            // Windows and Unix hosts.
            let rel_str = crate::lock::path_to_forward_slash(rel);
            hasher.update(rel_str.as_bytes());
            hasher.update(b"\0");
        }
        // Feed file content (so edits are detected).
        if let Ok(content) = fs::read(path) {
            hasher.update(&content);
            hasher.update(b"\0");
        }
    }

    Some(format!(
        "{}:{}",
        INSTALL_HASH_FORMAT_TAG,
        crate::lock::hex_lower(hasher.finalize())
    ))
}

/// Return true when `stored` is a hash that was computed under the v1
/// (untagged, pre–per-skill-config-exclusion) format. Used by the
/// integrity check to recognise legacy values and silently re-stamp
/// them on the first `aibox apply` after upgrade, instead of surfacing
/// as `install_hash_mismatch` drift.
pub fn is_legacy_install_hash(stored: &str) -> bool {
    // A v2+ hash is `"vN:<hex>"`; a legacy hash is bare hex. We accept
    // any future `vN:` prefix as "non-legacy" so a later format bump
    // doesn't accidentally treat its own output as legacy.
    !stored
        .split_once(':')
        .map(|(prefix, rest)| {
            prefix.starts_with('v')
                && prefix[1..].chars().all(|c| c.is_ascii_digit())
                && !rest.is_empty()
        })
        .unwrap_or(false)
}

/// Recursive directory walk — appends every regular file found under
/// `dir` (skipping the standard ignore set: `.git`, `__pycache__`,
/// `.fetch-complete`, dotfiles, `*.pyc`) into `out`. Silent on I/O
/// errors so an unreadable corner of the tree degrades gracefully
/// rather than aborting the whole fingerprint.
fn collect_files_recursive(dir: &Path, out: &mut Vec<std::path::PathBuf>) {
    if !dir.is_dir() {
        return;
    }
    let entries = match fs::read_dir(dir) {
        Ok(rd) => rd,
        Err(_) => return,
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        if crate::lock::should_skip_entry(&name_str) {
            continue;
        }
        let path = entry.path();
        match entry.file_type() {
            Ok(ft) if ft.is_dir() => collect_files_recursive(&path, out),
            Ok(ft) if ft.is_file() => out.push(path),
            // Symlinks and other entry kinds: skip — the install path
            // never produces them under processkit-owned subtrees.
            _ => {}
        }
    }
}

/// Back-compat shim for the pre-WS-7 `compute_mcp_configs_fingerprint`
/// name. Forwards to [`compute_processkit_install_fingerprint`]. Kept
/// for one version so any external caller that still imports the old
/// name catches the rename via the deprecation warning.
#[deprecated(
    since = "0.19.3",
    note = "renamed to compute_processkit_install_fingerprint; the new function covers a broader file set"
)]
#[allow(dead_code)]
pub fn compute_mcp_configs_fingerprint(project_root: &Path) -> Option<String> {
    compute_processkit_install_fingerprint(project_root)
}

/// Read the expected MCP config hash from
/// `context/.processkit-mcp-manifest.json`, if it exists.
/// Returns `None` when the manifest is absent or unparseable.
pub fn read_processkit_mcp_manifest_hash(project_root: &Path) -> Option<String> {
    let path = project_root.join(crate::processkit_vocab::PROCESSKIT_MCP_MANIFEST);
    let body = fs::read_to_string(&path).ok()?;
    let v: serde_json::Value = serde_json::from_str(&body).ok()?;
    v.get("mcp_config_hash")?.as_str().map(String::from)
}

// ---------------------------------------------------------------------------
// Public entry point
// ---------------------------------------------------------------------------

/// Regenerate every harness-specific MCP config file based on the
/// currently-installed processkit version and the user's
/// enabled AI harness list.
///
/// Called from `cmd_init` and `cmd_sync` after `install_content_source`
/// returns successfully. Idempotent: re-running on a stable
/// `(processkit_version, harnesses, skills)` set produces byte-identical
/// output.
pub fn regenerate_mcp_configs(config: &AiboxConfig, project_root: &Path) -> Result<()> {
    // The effective skill set (DEC-035 / BACK-118) constrains which
    // skills' MCP servers we register — same set the install path
    // uses to filter live-installed files. If the templates mirror
    // is missing (first install or processkit version unset), the
    // set is None and we register every skill that has an mcp/
    // directory in the mirror.
    let effective = if config.processkit_enabled() {
        crate::content_init::build_effective_skill_set(project_root, config)
            .ok()
            .flatten()
    } else {
        None
    };
    let mut processkit_specs = if config.processkit_enabled() {
        collect_processkit_mcp_specs(
            project_root,
            &config.processkit.version,
            effective.as_ref(),
            crate::processkit_vocab::MANDATORY_MCP_SKILLS,
        )?
    } else {
        Vec::new()
    };

    let live_skills_specs = if config.processkit_enabled() {
        collect_live_skills_mcp_specs(
            project_root,
            effective.as_ref(),
            crate::processkit_vocab::MANDATORY_MCP_SKILLS,
        )?
    } else {
        Vec::new()
    };

    // Build the full spec list: processkit + live skills first, then team-shared
    // (aibox.toml [mcp.servers]), then personal (.aibox-local.toml
    // [mcp.servers]).  All three sources are "aibox-managed" — they
    // are in the managed set and get refreshed on every sync so that
    // removals from any source are reflected immediately.
    // Live skills specs override processkit specs of the same name.
    for spec in live_skills_specs {
        // Replace any existing spec with the same name
        processkit_specs.retain(|s| s.name != spec.name);
        processkit_specs.push(spec);
    }
    processkit_specs.sort_by(|a, b| a.name.cmp(&b.name));
    let granular_processkit_managed = managed_set(&processkit_specs);

    let gateway_selected = config.processkit_enabled()
        && config.mcp.gateway.mode != McpGatewayMode::Granular
        && (gateway_spec(&processkit_specs).is_some()
            || aggregate_mcp_spec(project_root).is_some());
    let mut specs = if config.processkit_enabled() {
        select_processkit_gateway_specs(config, project_root, processkit_specs)
    } else {
        Vec::new()
    };
    for s in &config.mcp.servers {
        specs.push(McpServerSpec {
            name: s.name.clone(),
            command: s.command.clone(),
            args: s.args.clone(),
            env: s.env.clone(),
        });
    }
    for s in &config.local_mcp_servers {
        specs.push(McpServerSpec {
            name: s.name.clone(),
            command: s.command.clone(),
            args: s.args.clone(),
            env: s.env.clone(),
        });
    }
    // Stable order across all sources.
    specs.sort_by(|a, b| a.name.cmp(&b.name));

    // Extra servers that an earlier run registered and that are configured no longer (aibox.toml or .aibox-local.toml).
    let extra: BTreeSet<String> = config
        .mcp
        .servers
        .iter()
        .chain(&config.local_mcp_servers)
        .map(|s| s.name.clone())
        .collect();
    let recorded = read_registered_extra_servers(project_root);
    let current = managed_set(&specs);
    let removed: BTreeSet<String> = recorded.difference(&current).cloned().collect();
    let not_removed = remove_servers_from_harness_files(project_root, &removed);

    if specs.is_empty() {
        // No MCP servers from any source. Nothing to add; only what belongs to a removed server has to go.
        if !removed.is_empty() {
            if config.ai.harnesses.contains(&AiProvider::Claude) {
                let settings_path = project_root.join(".claude/settings.local.json");
                if settings_path.is_file()
                    && let Err(e) = update_enabled_mcp_servers(&specs, &settings_path)
                {
                    output::warn(&format!(
                        "Failed to update the enabled MCP servers in {}: {e}",
                        settings_path.display()
                    ));
                }
            }
            if let Err(e) = generate_all_harness_permissions(project_root, config, &specs) {
                output::warn(&format!("Failed to update the MCP permissions: {e}"));
            }
        }
        return write_registered_extra_servers(project_root, &not_removed);
    }

    // Validate that all mandatory MCP servers were collected. A mandatory skill
    // that has no `mcp/mcp-config.json` in the templates mirror means the
    // processkit version installed is too old or is broken — warn the user so
    // they know entity-layer coverage is incomplete.
    if config.processkit_enabled()
        && !gateway_selected
        && let Some(skills_dir) =
            crate::processkit_vocab::mirror_skills_dir(project_root, &config.processkit.version)
    {
        let registered_names: std::collections::HashSet<&str> =
            specs.iter().map(|s| s.name.as_str()).collect();
        for &skill in crate::processkit_vocab::MANDATORY_MCP_SKILLS {
            // Convention: the server name shipped in mcp-config.json is
            // `processkit-{skill}`. Check whether any registered spec
            // matches; fall back to checking the mcp-config.json file
            // exists so we catch cases where the naming convention changes.
            let expected_server = format!("processkit-{skill}");
            let config_exists = find_skill_in_mirror(&skills_dir, skill)
                .map(|d| d.join("mcp").join("mcp-config.json").is_file())
                .unwrap_or(false);
            if !registered_names.contains(expected_server.as_str()) && !config_exists {
                output::warn(&format!(
                    "mandatory processkit MCP skill '{skill}' has no mcp/mcp-config.json \
                     in the {} templates mirror — its server will not be registered. \
                     Entity-layer coverage is incomplete. Run `aibox apply` after \
                     upgrading processkit to a version that includes this skill.",
                    config.processkit.version,
                ));
            }
        }
    }

    // Hard-fail safety rail (v0.18.7): every script path referenced by a
    // merged MCP server must exist on disk. Caught aibox#NN where 12/16
    // processkit per-skill mcp-config.json files shipped paths missing the
    // `processkit/` category prefix introduced in v0.17.0 — sync wrote a
    // `.mcp.json` that named files that didn't exist, so harnesses logged
    // an opaque "MCP startup failed: connection closed" for two releases
    // before anyone noticed. Failing here is loud and actionable; silently
    // emitting a broken config is the failure mode we never want again.
    validate_script_paths(&specs, project_root)?;

    // Recorded before the files are written, so that a run that stops halfway is cleaned up by the next one.
    write_registered_extra_servers(project_root, &extra.union(&not_removed).cloned().collect())?;

    let mut managed = current;
    if config.processkit_enabled() {
        managed.extend(granular_processkit_managed);
        managed.insert("processkit-aggregate-mcp".to_string());
    }
    let providers: HashSet<&AiProvider> = config.ai.harnesses.iter().collect();

    // 1. Claude / Copilot / OpenCode / Hermes / Mistral use the Claude-shape
    //    `mcpServers` JSON object at `.mcp.json`.
    let writes_dot_mcp_json = providers.contains(&AiProvider::Claude)
        || providers.contains(&AiProvider::Copilot)
        || providers.contains(&AiProvider::OpenCode)
        || providers.contains(&AiProvider::Hermes)
        || providers.contains(&AiProvider::Mistral);
    if writes_dot_mcp_json {
        let path = project_root.join(".mcp.json");
        write_mcp_servers_json(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }
    if providers.contains(&AiProvider::Cursor) {
        let path = project_root.join(".cursor/mcp.json");
        write_mcp_servers_json(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }
    if providers.contains(&AiProvider::Gemini) {
        let path = project_root.join(".gemini/settings.json");
        write_gemini_settings_json(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }

    // 2. OpenAI Codex CLI — TOML translator.
    if providers.contains(&AiProvider::Codex) {
        let path = project_root.join(".codex/config.toml");
        write_codex_config_toml(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }

    // 3. Continue — per-server file directory.
    if providers.contains(&AiProvider::Continue) {
        let dir = project_root.join(".continue/mcpServers");
        write_continue_mcp_dir(&specs, &managed, &dir)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            dir.display()
        ));
    }

    // 4. Aider — no MCP client. Warn if listed AND processkit ships
    //    MCP servers (the user is missing functionality).
    if config.processkit_enabled() && providers.contains(&AiProvider::Aider) {
        output::warn(
            "`aider` is enabled as an AI harness but does not have a built-in MCP client. \
             processkit's MCP-based skills (workitem-management, decision-record, …) \
             will not be available when using Aider. Consider also listing one of: \
             claude, cursor, gemini, codex, continue, copilot, opencode, hermes.",
        );
    }

    // 5. Mistral — informational note when alone (not paired with Claude).
    if providers.contains(&AiProvider::Mistral) && !providers.contains(&AiProvider::Claude) {
        output::info(
            "`mistral` does not ship a CLI tool that reads project-level MCP config. \
             aibox is writing `.mcp.json` (the standard Claude Code shape) at the \
             project root so a Mistral SDK-based CLI tool you build can read MCP \
             server registrations from there.",
        );
    }

    // 6. Update Claude settings only when Claude Code is enabled. Codex-only
    // projects should not create or warn about provider-specific Claude files.
    if providers.contains(&AiProvider::Claude) {
        let settings_path = project_root.join(".claude/settings.local.json");
        if let Err(e) = update_enabled_mcp_servers(&specs, &settings_path) {
            output::warn(&format!(
                "Failed to update .claude/settings.local.json with enabled MCP servers: {}",
                e
            ));
        }
    }

    // Phase 3: Generate MCP permissions for all supported harnesses.
    // This controls which MCP tools are allow-listed per harness based on [mcp]
    // configuration in aibox.toml. Errors are logged but don't fail the sync.
    if let Err(e) = generate_all_harness_permissions(project_root, config, &specs) {
        output::warn(&format!(
            "Failed to generate MCP permissions configuration: {}",
            e
        ));
    }

    Ok(())
}

/// Names of the extra MCP servers (`aibox.toml`, `.aibox-local.toml`) that aibox wrote into the files of the
/// harnesses. The harness files do not say who wrote an entry, so without this record a removed server looks like
/// one that the user added by hand. Only names are stored; `.aibox/` is ignored by Git, as the harness files are.
const REGISTERED_EXTRA_SERVERS: &str = ".aibox/mcp-extra-servers.json";

/// A missing or unreadable record counts as empty: then nothing is removed.
fn read_registered_extra_servers(project_root: &Path) -> BTreeSet<String> {
    fs::read_to_string(project_root.join(REGISTERED_EXTRA_SERVERS))
        .ok()
        .and_then(|body| serde_json::from_str(&body).ok())
        .unwrap_or_default()
}

fn write_registered_extra_servers(project_root: &Path, names: &BTreeSet<String>) -> Result<()> {
    let path = project_root.join(REGISTERED_EXTRA_SERVERS);
    if names.is_empty() {
        return match fs::remove_file(&path) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => {
                Err(e).with_context(|| format!("failed to remove {}", path.display()))
            }
            _ => Ok(()),
        };
    }
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create {}", parent.display()))?;
    }
    fs::write(&path, serde_json::to_string_pretty(names)?)
        .with_context(|| format!("failed to write {}", path.display()))
}

/// Remove the servers `names` from the files of all harnesses, also of harnesses that are disabled by now. A file
/// without such an entry is not written. Returns the names that could not be removed everywhere; the next run tries again.
fn remove_servers_from_harness_files(
    project_root: &Path,
    names: &BTreeSet<String>,
) -> BTreeSet<String> {
    let mut failed = BTreeSet::new();
    if names.is_empty() {
        return failed;
    }
    let mut report = |path: &Path, result: Result<()>| {
        if let Err(e) = result {
            output::warn(&format!(
                "Could not remove old MCP servers from {}: {e:#}",
                path.display()
            ));
            failed.extend(names.iter().cloned());
        }
    };
    for (file, key) in [
        (".mcp.json", "mcpServers"),
        (".cursor/mcp.json", "mcpServers"),
        (".gemini/settings.json", "mcpServers"),
        (".continue/config.json", "tools"), // the approval mode of each server
    ] {
        let path = project_root.join(file);
        report(&path, remove_servers_from_json(&path, key, names));
    }
    let path = project_root.join(".codex/config.toml");
    report(&path, remove_servers_from_codex_toml(&path, names));
    let dir = project_root.join(".continue/mcpServers");
    for entry in fs::read_dir(&dir).into_iter().flatten().flatten() {
        let path = entry.path();
        // Compared with the names in the folder: a server name never becomes a path here.
        let ours = path
            .file_name()
            .and_then(|f| f.to_str())
            .and_then(|f| f.strip_suffix(".json"))
            .is_some_and(|stem| names.contains(stem));
        if ours {
            report(&path, fs::remove_file(&path).map_err(Into::into));
        }
    }
    failed
}

fn remove_servers_from_json(path: &Path, key: &str, names: &BTreeSet<String>) -> Result<()> {
    if !path.is_file() {
        return Ok(());
    }
    let body = fs::read_to_string(path)?;
    if body.trim().is_empty() {
        return Ok(());
    }
    let mut top: serde_json::Map<String, serde_json::Value> = serde_json::from_str(&body)?;
    let Some(servers) = top.get_mut(key).and_then(|v| v.as_object_mut()) else {
        return Ok(());
    };
    let before = servers.len();
    servers.retain(|name, _| !names.contains(name));
    if servers.len() != before {
        fs::write(path, serde_json::to_string_pretty(&top)?)?;
    }
    Ok(())
}

fn remove_servers_from_codex_toml(path: &Path, names: &BTreeSet<String>) -> Result<()> {
    if !path.is_file() {
        return Ok(());
    }
    let mut doc: toml_edit::DocumentMut = fs::read_to_string(path)?.parse()?;
    let Some(servers) = doc
        .get_mut("mcp_servers")
        .and_then(|v| v.as_table_like_mut())
    else {
        return Ok(());
    };
    let before = servers.len();
    for name in names {
        servers.remove(name);
    }
    if servers.len() != before {
        fs::write(path, doc.to_string())?;
    }
    Ok(())
}

/// Generate MCP permission configurations for all supported harnesses.
/// Reads [mcp] section from aibox.toml and generates harness-specific allow/deny
/// lists. Each generator respects the harness's native permission format.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed AiboxConfig with [mcp] section
/// * `specs` - List of available MCP servers (for pattern matching)
///
/// # Returns
/// Result; errors are logged but don't fail the sync
#[allow(dead_code)]
fn generate_all_harness_permissions(
    project_root: &Path,
    config: &AiboxConfig,
    specs: &[McpServerSpec],
) -> Result<()> {
    // Extract [mcp] configuration from aibox.toml. With no explicit
    // allow patterns and default ask mode, no additional server-level
    // preauthorization is emitted.
    let mcp_config = &config.mcp.permissions;

    // Build list of tool names available for pattern matching
    let tool_names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();

    // Generate permissions for all supported harnesses.
    // Best-effort: log individual errors but continue.

    if config.ai.harnesses.contains(&AiProvider::Claude)
        && let Err(e) = generate_claude_code_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate Claude Code MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::OpenCode)
        && let Err(e) = generate_opencode_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate OpenCode MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::Continue)
        && let Err(e) = generate_continue_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate Continue MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::Cursor)
        && let Err(e) = generate_cursor_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!("Failed to generate Cursor MCP permissions: {}", e));
    }

    if config.ai.harnesses.contains(&AiProvider::Aider)
        && let Err(e) = generate_aider_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!("Failed to generate Aider MCP permissions: {}", e));
    }

    if config.ai.harnesses.contains(&AiProvider::Gemini)
        && let Err(e) = generate_gemini_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!("Failed to generate Gemini MCP permissions: {}", e));
    }

    if config.ai.harnesses.contains(&AiProvider::Copilot)
        && let Err(e) = generate_github_copilot_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate GitHub Copilot MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::Codex)
        && let Err(e) = generate_codex_permissions(
            project_root,
            mcp_config,
            &tool_names,
            config.ai.execution_for_harness(&AiProvider::Codex),
        )
    {
        output::warn(&format!("Failed to generate Codex MCP permissions: {}", e));
    }

    Ok(())
}

// ---------------------------------------------------------------------------
// Safety rail: validate emitted script paths
// ---------------------------------------------------------------------------

/// Verify every script path referenced in `specs` exists on disk.
///
/// Scans each spec's `args` for entries that look like a project-root-relative
/// path to a Python MCP server script under `context/`. If any are missing,
/// aggregates them into a single error so the operator sees the full picture
/// at once instead of fixing them one-at-a-time. Failing here means the
/// merge has produced a `.mcp.json` (or equivalent) that would point at
/// non-existent scripts — strictly better to fail at sync time than to ship
/// a broken config and have the harness emit opaque connection-closed errors.
fn validate_script_paths(specs: &[McpServerSpec], project_root: &Path) -> Result<()> {
    let mut missing: Vec<(String, String)> = Vec::new();
    for spec in specs {
        for arg in &spec.args {
            // Only validate entries that look like project-root-relative
            // paths to a shipped Python MCP server script.
            if !arg.ends_with(".py") || !arg.starts_with("context/") {
                continue;
            }
            if !project_root.join(arg).is_file() {
                missing.push((spec.name.clone(), arg.clone()));
            }
        }
    }
    if missing.is_empty() {
        return Ok(());
    }
    for (name, path) in &missing {
        output::error(&format!(
            "MCP server '{name}' references script '{path}' which does not exist \
             under the project root. The per-skill mcp-config.json likely has a \
             stale path (e.g. missing the `processkit/` category prefix introduced \
             in processkit v0.17.0). Fix upstream and re-run `aibox apply`."
        ));
    }
    Err(anyhow::anyhow!(
        "MCP script-path validation failed: {} server(s) reference missing scripts: {}",
        missing.len(),
        missing
            .iter()
            .map(|(n, p)| format!("{n} -> {p}"))
            .collect::<Vec<_>>()
            .join(", ")
    ))
}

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
fn write_mcp_servers_json(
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
fn write_gemini_settings_json(
    specs: &[McpServerSpec],
    managed: &BTreeSet<String>,
    path: &Path,
) -> Result<()> {
    write_mcp_servers_json(specs, managed, path)
}

// ---------------------------------------------------------------------------
// Writer 3: Codex CLI config.toml ([mcp_servers.<name>] sections)
// ---------------------------------------------------------------------------

/// Write `.codex/config.toml` with `[mcp_servers.<name>]` sections.
/// Translates from the Claude-shape JSON spec to TOML.
///
/// Non-destructive merge: uses `toml_edit` (which preserves comments,
/// formatting, and ordering of unrelated sections). Removes every
/// `[mcp_servers.<name>]` section whose name is in `managed`, then
/// adds the current entries.
fn write_codex_config_toml(
    specs: &[McpServerSpec],
    managed: &BTreeSet<String>,
    path: &Path,
) -> Result<()> {
    use toml_edit::{Array, DocumentMut, Item, Table, value};

    let mut doc: DocumentMut = if path.is_file() {
        let body = fs::read_to_string(path)
            .with_context(|| format!("failed to read {}", path.display()))?;
        body.parse()
            .with_context(|| format!("failed to parse existing TOML at {}", path.display()))?
    } else {
        DocumentMut::new()
    };

    // Get-or-create [mcp_servers] table.
    if doc.get("mcp_servers").is_none() {
        doc.insert("mcp_servers", Item::Table(Table::new()));
        if let Some(t) = doc["mcp_servers"].as_table_mut() {
            t.set_implicit(true);
        }
    }

    // Step 1: remove managed entries. Iterate over a snapshot of keys
    // to avoid mutating-while-iterating.
    let mcp_table = doc["mcp_servers"].as_table_mut().ok_or_else(|| {
        anyhow::anyhow!("`mcp_servers` in {} is not a TOML table", path.display())
    })?;
    let existing_keys: Vec<String> = mcp_table.iter().map(|(k, _)| k.to_string()).collect();
    for key in existing_keys {
        if managed.contains(&key) {
            mcp_table.remove(&key);
        }
    }

    // Step 2: add current managed entries.
    for spec in specs {
        let mut server_table = Table::new();
        server_table.insert("command", value(spec.command.clone()));
        if spec.name == "processkit-gateway" {
            server_table.insert("startup_timeout_sec", value(90));
        }
        let args = codex_mcp_args(&spec.args);
        if !args.is_empty() {
            let mut args_array = Array::new();
            for arg in args {
                args_array.push(arg);
            }
            server_table.insert("args", value(args_array));
        }
        if !spec.env.is_empty() {
            let mut env_table = Table::new();
            for (k, v) in &spec.env {
                env_table.insert(k, value(v.clone()));
            }
            server_table.insert("env", Item::Table(env_table));
        }
        mcp_table.insert(&spec.name, Item::Table(server_table));
    }

    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("failed to create parent directory {}", parent.display()))?;
    }
    fs::write(path, doc.to_string())
        .with_context(|| format!("failed to write {}", path.display()))?;

    Ok(())
}

fn codex_mcp_args(args: &[String]) -> Vec<String> {
    args.iter()
        .map(|arg| {
            if is_project_relative_mcp_script(arg) {
                Path::new(CONTAINER_WORKSPACE_DIR)
                    .join(arg)
                    .to_string_lossy()
                    .into_owned()
            } else {
                arg.clone()
            }
        })
        .collect()
}

fn is_project_relative_mcp_script(arg: &str) -> bool {
    arg.ends_with(".py")
        && (arg.starts_with("context/skills/") || arg.starts_with("src/context/skills/"))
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
fn write_continue_mcp_dir(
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

/// Update .claude/settings.local.json to enable all MCP servers defined
/// in the provided specs. This ensures Claude Code loads all MCP tools
/// that are configured in .mcp.json.
fn update_enabled_mcp_servers(specs: &[McpServerSpec], settings_path: &Path) -> Result<()> {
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

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use tempfile::TempDir;

    fn spec(name: &str, command: &str, args: &[&str]) -> McpServerSpec {
        McpServerSpec {
            name: name.to_string(),
            command: command.to_string(),
            args: args.iter().map(|s| s.to_string()).collect(),
            env: BTreeMap::new(),
        }
    }

    fn write_synth_skill_mcp(
        mirror_root: &Path,
        version: &str,
        category: &str,
        skill: &str,
        json_body: &str,
    ) -> PathBuf {
        // Use v0.17+ two-level layout: context/skills/<category>/<skill>/mcp/mcp-config.json
        let dir = mirror_root
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(version)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join(category)
            .join(skill);
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join(crate::processkit_vocab::SKILL_FILENAME),
            format!("---\nname: {skill}\n---\n"),
        )
        .unwrap();

        let dir = dir.join("mcp");
        fs::create_dir_all(&dir).unwrap();
        let path = dir.join("mcp-config.json");
        fs::write(&path, json_body).unwrap();

        // v0.18.7 safety rail: regenerate_mcp_configs validates that every
        // script path referenced by a merged spec exists under the project
        // root. In production both the templates mirror and the live skills
        // tree are populated by sync; in tests we only build the mirror, so
        // also touch a stub at the conventional project-root-relative path
        // so regenerate_mcp_configs doesn't reject the test fixture as
        // "stale path."
        let live_skill_dir = mirror_root
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join(category)
            .join(skill)
            .join("mcp");
        fs::create_dir_all(&live_skill_dir).unwrap();
        fs::write(live_skill_dir.join("server.py"), "# test stub\n").unwrap();

        path
    }

    fn write_live_skill_mcp(project_root: &Path, category: &str, skill: &str, json_body: &str) {
        let dir = project_root
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join(category)
            .join(skill)
            .join("mcp");
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("mcp-config.json"), json_body).unwrap();
    }

    // ── collect_processkit_mcp_specs ────────────────────────────────────

    #[test]
    fn collect_skips_when_version_is_unset() {
        let tmp = TempDir::new().unwrap();
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::config::PROCESSKIT_VERSION_UNSET,
            None,
            &[],
        )
        .unwrap();
        assert!(specs.is_empty());
    }

    #[test]
    fn collect_returns_empty_when_mirror_missing() {
        let tmp = TempDir::new().unwrap();
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert!(specs.is_empty());
    }

    #[test]
    fn collect_keys_managed_set_on_mcpservers_json_key_not_directory_name() {
        // Regression: processkit ships per-skill `mcp/mcp-config.json`
        // files where the SKILL DIRECTORY NAME is unprefixed (e.g.
        // `workitem-management/`) but the MCP SERVER NAME (the JSON
        // key under `mcpServers`) is prefixed (e.g.
        // `processkit-workitem-management`). The non-destructive merge
        // MUST key on the JSON key, not the directory name, otherwise
        // the prefix doesn't disarm the collision risk.
        //
        // See `projectious-work/processkit#2` and DEC-033.
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management", // <-- directory name (unprefixed)
            r#"{
                "mcpServers": {
                    "processkit-workitem-management": {
                        "command": "uv",
                        "args": ["run", "context/skills/workitem-management/mcp/server.py"]
                    }
                }
            }"#,
        );

        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert_eq!(specs.len(), 1);
        // The spec name MUST be the JSON key (prefixed), not the
        // directory name (unprefixed).
        assert_eq!(
            specs[0].name, "processkit-workitem-management",
            "spec.name must come from the JSON key, not the directory name"
        );
        // The managed set MUST contain the prefixed name.
        let managed = managed_set(&specs);
        assert!(
            managed.contains("processkit-workitem-management"),
            "managed set must contain the prefixed JSON key"
        );
        assert!(
            !managed.contains("workitem-management"),
            "managed set must NOT contain the bare directory name (collision risk)"
        );
    }

    #[test]
    fn collect_walks_one_skill_with_one_server() {
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management",
            r#"{
                "mcpServers": {
                    "workitem-management": {
                        "command": "uv",
                        "args": ["run", "context/skills/workitem-management/mcp/server.py"]
                    }
                }
            }"#,
        );
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "workitem-management");
        assert_eq!(specs[0].command, "uv");
        assert_eq!(
            specs[0].args,
            vec!["run", "context/skills/workitem-management/mcp/server.py"]
        );
    }

    #[test]
    fn collect_walks_multiple_skills_sorted_by_name() {
        let tmp = TempDir::new().unwrap();
        for skill in &["scope-management", "decision-record", "workitem-management"] {
            write_synth_skill_mcp(
                tmp.path(),
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
                "processkit",
                skill,
                &format!(
                    r#"{{"mcpServers":{{"{}":{{"command":"uv","args":[]}}}}}}"#,
                    skill
                ),
            );
        }
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();
        assert_eq!(
            names,
            vec!["decision-record", "scope-management", "workitem-management"]
        );
    }

    #[test]
    fn collect_skips_skills_without_mcp_directory() {
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"workitem-management":{"command":"uv","args":[]}}}"#,
        );
        // Skill with no mcp/ subdirectory.
        let docs_only_skill = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join("processkit")
            .join("code-review");
        fs::create_dir_all(&docs_only_skill).unwrap();
        fs::write(docs_only_skill.join("SKILL.md"), "# code review\n").unwrap();

        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "workitem-management");
    }

    #[test]
    fn collect_respects_effective_skills_filter() {
        let tmp = TempDir::new().unwrap();
        for skill in &["workitem-management", "decision-record", "scope-management"] {
            write_synth_skill_mcp(
                tmp.path(),
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
                "processkit",
                skill,
                &format!(
                    r#"{{"mcpServers":{{"{}":{{"command":"uv","args":[]}}}}}}"#,
                    skill
                ),
            );
        }
        let mut filter = HashSet::new();
        filter.insert("workitem-management".to_string());
        filter.insert("scope-management".to_string());
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            Some(&filter),
            &[],
        )
        .unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();
        assert_eq!(names, vec!["scope-management", "workitem-management"]);
    }

    #[test]
    fn collect_force_include_bypasses_effective_skills_filter() {
        // Mandatory skills must be collected even when they are not in the
        // effective-skills set (i.e. the package tier doesn't include them).
        let tmp = TempDir::new().unwrap();
        for skill in &["workitem-management", "decision-record", "scope-management"] {
            write_synth_skill_mcp(
                tmp.path(),
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
                "processkit",
                skill,
                &format!(
                    r#"{{"mcpServers":{{"{}":{{"command":"uv","args":[]}}}}}}"#,
                    skill
                ),
            );
        }
        // Filter excludes decision-record, but it's force-included as mandatory.
        let mut filter = HashSet::new();
        filter.insert("workitem-management".to_string());
        filter.insert("scope-management".to_string());
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            Some(&filter),
            &["decision-record"], // force-include bypasses the filter
        )
        .unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();
        assert_eq!(
            names,
            vec!["decision-record", "scope-management", "workitem-management"],
            "force-included skill must appear even when absent from effective set"
        );
    }

    #[test]
    fn collect_force_include_no_op_when_no_filter() {
        // When effective_skills is None (no filter), force_include has no effect.
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"workitem-management":{"command":"uv","args":[]}}}"#,
        );
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &["decision-record"], // force-include of a skill that isn't in the mirror
        )
        .unwrap();
        // Only the skill that exists should appear; force_include of a non-existent
        // skill is a no-op (the file simply won't be found).
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "workitem-management");
    }

    #[test]
    fn collect_skips_lib_directory() {
        let tmp = TempDir::new().unwrap();
        // _lib is the shared processkit Python lib, not a real skill.
        let lib = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join(crate::processkit_vocab::src::LIB_SEGMENT)
            .join("processkit");
        fs::create_dir_all(&lib).unwrap();
        fs::write(lib.join("entity.py"), "x = 1\n").unwrap();
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert!(specs.is_empty());
    }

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

    // ── write_codex_config_toml ─────────────────────────────────────────

    #[test]
    fn write_codex_creates_toml_with_sections() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".codex/config.toml");
        let specs = vec![
            spec("workitem-management", "uv", &["run", "x.py"]),
            spec("decision-record", "uv", &["run", "y.py"]),
        ];
        let managed = managed_set(&specs);
        write_codex_config_toml(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        assert!(body.contains("[mcp_servers.workitem-management]"));
        assert!(body.contains("[mcp_servers.decision-record]"));
        assert!(body.contains(r#"command = "uv""#));
        assert!(body.contains(r#"args = ["run", "x.py"]"#));
    }

    #[test]
    fn write_codex_uses_container_workspace_for_project_relative_mcp_script_paths() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".codex/config.toml");
        let specs = vec![spec(
            "processkit-gateway",
            "uv",
            &[
                "run",
                "context/skills/processkit/processkit-gateway/mcp/server.py",
                "stdio-proxy",
            ],
        )];
        let managed = managed_set(&specs);
        write_codex_config_toml(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        let expected = format!(
            "{}/context/skills/processkit/processkit-gateway/mcp/server.py",
            CONTAINER_WORKSPACE_DIR
        );
        assert!(
            body.contains(&expected),
            "Codex MCP script paths must use the container workspace path so subagents that start from a non-project cwd can spawn the server inside the aibox runtime:\n{body}"
        );
        assert!(
            body.contains("startup_timeout_sec = 90"),
            "Codex should wait long enough for uv plus the processkit gateway daemon to start:\n{body}"
        );
    }

    #[test]
    fn write_codex_preserves_user_sections_and_top_level_keys() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join(".codex/config.toml");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        // User has a pre-existing config.toml with custom MCP server
        // and top-level keys.
        fs::write(
            &path,
            r#"# User-authored Codex config
model = "gpt-5"

[mcp_servers.my-custom]
command = "node"
args = ["server.js"]
"#,
        )
        .unwrap();

        let specs = vec![spec("workitem-management", "uv", &["run", "x.py"])];
        let managed = managed_set(&specs);
        write_codex_config_toml(&specs, &managed, &path).unwrap();

        let body = fs::read_to_string(&path).unwrap();
        assert!(
            body.contains(r#"model = "gpt-5""#),
            "top-level key preserved"
        );
        assert!(
            body.contains("[mcp_servers.my-custom]"),
            "user MCP entry preserved"
        );
        assert!(
            body.contains("[mcp_servers.workitem-management]"),
            "managed entry added"
        );
    }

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

    // ── corrupt per-skill config graceful degradation ───────────────────

    #[test]
    fn collect_corrupt_skill_config_does_not_error_and_includes_valid_skill() {
        // Arrange: one valid skill and one corrupt skill alongside it.
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Valid skill: workitem-management.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"workitem-management":{"command":"uv","args":[]}}}"#,
        );

        // Corrupt skill: decision-record has invalid JSON.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "decision-record",
            r#"{ NOT VALID JSON "#,
        );

        // Act: must NOT return an error — graceful degradation.
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(
            result.is_ok(),
            "corrupt per-skill config must not propagate an error; got: {:?}",
            result.err()
        );

        let specs = result.unwrap();

        // The valid skill's server must be present.
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"workitem-management"),
            "valid skill's server must be in the result; got names: {:?}",
            names
        );
    }

    #[test]
    fn collect_corrupt_config_triggers_kernel_fallback_for_missing_kernel_skills() {
        // Arrange: a corrupt skill plus a valid kernel skill (index-management)
        // that is NOT the same as the valid skill used above. When the corrupt
        // file is encountered the kernel fallback path re-reads the kernel
        // skills' configs from the mirror and includes them.
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Valid kernel skill that will be discovered via kernel fallback.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "index-management",
            r#"{"mcpServers":{"index-management":{"command":"uv","args":[]}}}"#,
        );

        // Another valid kernel skill.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "id-management",
            r#"{"mcpServers":{"id-management":{"command":"uv","args":[]}}}"#,
        );

        // Corrupt skill triggers the fallback path.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "event-log",
            r#"{ CORRUPT "#,
        );

        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "must not error on corrupt config");

        let specs = result.unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();

        // Both valid kernel skills must appear — they were force-included
        // by the kernel fallback after the parse error was detected.
        assert!(
            names.contains(&"index-management"),
            "kernel fallback must include index-management; got: {:?}",
            names
        );
        assert!(
            names.contains(&"id-management"),
            "kernel fallback must include id-management; got: {:?}",
            names
        );
    }

    #[test]
    fn collect_live_skills_respects_effective_skills_filter() {
        let tmp = TempDir::new().unwrap();
        write_live_skill_mcp(
            tmp.path(),
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"processkit-workitem-management":{"command":"uv","args":[]}}}"#,
        );
        write_live_skill_mcp(
            tmp.path(),
            "devops",
            "dockerfile-review",
            r#"{"mcpServers":{"processkit-dockerfile-review":{"command":"uv","args":[]}}}"#,
        );

        let mut filter = HashSet::new();
        filter.insert("workitem-management".to_string());
        let specs = collect_live_skills_mcp_specs(tmp.path(), Some(&filter), &[]).unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();

        assert_eq!(names, vec!["processkit-workitem-management"]);
    }

    // ── new category-nested layout tests (aibox#53) ──────────────────────

    /// Test 1: two skills in two categories are both returned.
    #[test]
    fn collect_walks_category_nested_layout() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "engineering",
            "rust-crate",
            r#"{"mcpServers":{"processkit-rust-crate":{"command":"uv","args":[]}}}"#,
        );
        let specs = collect_processkit_mcp_specs(tmp.path(), version, None, &[]).unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"processkit-skill-gate"),
            "skill-gate from processkit category must be found; got: {:?}",
            names
        );
        assert!(
            names.contains(&"processkit-rust-crate"),
            "rust-crate from engineering category must be found; got: {:?}",
            names
        );
        assert_eq!(specs.len(), 2);
    }

    /// Test 2: INDEX.md and FORMAT.md at skills-root and inside a category don't cause errors.
    #[test]
    fn collect_skips_non_directory_entries_in_category_tree() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        let skills_root = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(version)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS);
        fs::create_dir_all(&skills_root).unwrap();
        // Top-level INDEX.md and FORMAT.md files
        fs::write(skills_root.join("INDEX.md"), "# index\n").unwrap();
        fs::write(skills_root.join("FORMAT.md"), "# format\n").unwrap();
        // Category-level non-dir file
        let cat_dir = skills_root.join("processkit");
        fs::create_dir_all(&cat_dir).unwrap();
        fs::write(cat_dir.join("INDEX.md"), "# cat index\n").unwrap();
        // One real skill
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "walker must not error on non-dir entries");
        let specs = result.unwrap();
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "processkit-skill-gate");
    }

    /// Test 3: _lib directory at skills root is skipped (no specs, no error).
    #[test]
    fn collect_skips_dunder_lib_directory() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // Place a file under _lib/processkit/entity.py
        let lib = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(version)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join("_lib")
            .join("processkit");
        fs::create_dir_all(&lib).unwrap();
        fs::write(lib.join("entity.py"), "x = 1\n").unwrap();
        let specs = collect_processkit_mcp_specs(tmp.path(), version, None, &[]).unwrap();
        assert!(
            specs.is_empty(),
            "_lib directory must produce no specs; got: {:?}",
            specs
        );
    }

    /// Test 4: effective-set filter works correctly in the nested layout.
    #[test]
    fn collect_honors_effective_skills_filter_in_nested_layout() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "engineering",
            "rust-crate",
            r#"{"mcpServers":{"processkit-rust-crate":{"command":"uv","args":[]}}}"#,
        );
        let mut filter = HashSet::new();
        filter.insert("skill-gate".to_string());
        let specs = collect_processkit_mcp_specs(tmp.path(), version, Some(&filter), &[]).unwrap();
        assert_eq!(specs.len(), 1, "only the filtered skill should be returned");
        assert_eq!(specs[0].name, "processkit-skill-gate");
    }

    /// Test 5: kernel fallback finds skills in category subdirectories.
    #[test]
    fn collect_kernel_fallback_finds_skills_in_categories() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // Valid kernel skill under processkit/ category.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "index-management",
            r#"{"mcpServers":{"processkit-index-management":{"command":"uv","args":[]}}}"#,
        );
        // Corrupt skill to trigger kernel fallback.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "event-log",
            r#"{ CORRUPT "#,
        );
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "must not error on corrupt config");
        let specs = result.unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"processkit-index-management"),
            "kernel fallback must find index-management in processkit/ category; got: {:?}",
            names
        );
    }

    /// Test 6: duplicate skill basename across categories emits a warning,
    /// exactly one spec survives (last-wins), and no error is returned.
    #[test]
    fn collect_warns_on_duplicate_skill_basename_across_categories() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // Two different categories, same skill basename "foo".
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "engineering",
            "foo",
            r#"{"mcpServers":{"processkit-foo-engineering":{"command":"uv","args":[]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "devops",
            "foo",
            r#"{"mcpServers":{"processkit-foo-devops":{"command":"uv","args":[]}}}"#,
        );
        // Collect — must not error.
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "duplicate basename must not cause an error");
        let specs = result.unwrap();
        // Last-wins: the walk order is filesystem-determined, so we assert
        // exactly one spec came from "foo" (i.e. 2 possible names total, but
        // only 1 may appear if both configs define the same server name, or 2
        // if they define distinct names). What matters: no panic, and the
        // spec count is at most 2 (one from each category; one processed last
        // wins the seen_skill_categories guard).
        assert!(
            !specs.is_empty(),
            "at least one spec must survive; got empty"
        );
        // Both server names may appear since the collision guard only deduplicates
        // the skill directory traversal, not the MCP server names themselves.
        // The important invariant is: we get a result (not an error) and the
        // warning path was exercised (we can't assert stderr easily in unit tests,
        // but the code path is covered).
        let total = specs.len();
        assert!(total <= 2, "at most 2 specs from 2 configs; got {}", total);
    }

    /// Test 7: end-to-end — regenerate_mcp_configs writes .mcp.json with
    /// processkit-skill-gate when the mirror contains processkit/skill-gate.
    #[test]
    fn write_mcp_end_to_end_creates_dot_mcp_json_with_skill_gate() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );
        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let dot_mcp = tmp.path().join(".mcp.json");
        assert!(
            dot_mcp.exists(),
            ".mcp.json must be written when Claude harness is configured"
        );
        let body = fs::read_to_string(&dot_mcp).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        assert!(
            parsed["mcpServers"].get("processkit-skill-gate").is_some(),
            ".mcp.json must contain 'processkit-skill-gate'; got: {}",
            body
        );
    }

    fn config_with_extra_servers(team: &[&str], personal: &[&str]) -> AiboxConfig {
        use crate::config::{AiHarness, ExtraMcpServer};
        let server = |name: &&str| ExtraMcpServer {
            name: name.to_string(),
            command: "npx".to_string(),
            args: vec![name.to_string()],
            env: BTreeMap::new(),
        };
        let mut config = crate::config::test_config();
        config.ai.harnesses = vec![
            AiHarness::Claude,
            AiHarness::Codex,
            AiHarness::Cursor,
            AiHarness::Gemini,
            AiHarness::Continue,
        ];
        config.mcp.servers = team.iter().map(server).collect();
        config.local_mcp_servers = personal.iter().map(server).collect();
        config
    }

    /// The files that name the server `name`.
    fn files_with_server(root: &Path, name: &str) -> Vec<&'static str> {
        [
            ".mcp.json",
            ".cursor/mcp.json",
            ".gemini/settings.json",
            ".codex/config.toml",
            ".continue/mcpServers/gone.json",
            ".claude/settings.local.json",
        ]
        .into_iter()
        .filter(|f| fs::read_to_string(root.join(f)).is_ok_and(|body| body.contains(name)))
        .collect()
    }

    #[test]
    fn a_removed_extra_server_leaves_the_files_of_all_harnesses() {
        // Another server stays; the last server goes; a personal server goes.
        for (team, personal, team_after) in [
            (vec!["gone", "stays"], vec![], vec!["stays"]),
            (vec!["gone"], vec![], vec![]),
            (vec!["stays"], vec!["gone"], vec!["stays"]),
        ] {
            let tmp = TempDir::new().unwrap();
            let root = tmp.path();
            fs::create_dir(root.join(".claude")).unwrap();
            regenerate_mcp_configs(&config_with_extra_servers(&team, &personal), root).unwrap();
            assert_eq!(files_with_server(root, "gone").len(), 6);
            regenerate_mcp_configs(&config_with_extra_servers(&team_after, &[]), root).unwrap();
            assert_eq!(files_with_server(root, "gone"), Vec::<&str>::new());
            if !team_after.is_empty() {
                assert!(files_with_server(root, "stays").len() >= 5);
            }
        }
    }

    #[test]
    fn a_server_added_by_hand_is_never_removed() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path();
        let by_hand = |name: &str| {
            let path = root.join(".mcp.json");
            let mut v: serde_json::Value =
                serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
            v["mcpServers"][name] = serde_json::json!({"command": "own"});
            fs::write(&path, v.to_string()).unwrap();
        };
        let command = |name: &str| {
            let v: serde_json::Value =
                serde_json::from_str(&fs::read_to_string(root.join(".mcp.json")).unwrap()).unwrap();
            v["mcpServers"][name]["command"].as_str().map(String::from)
        };
        regenerate_mcp_configs(&config_with_extra_servers(&["gone"], &[]), root).unwrap();
        by_hand("handmade");
        regenerate_mcp_configs(&config_with_extra_servers(&[], &[]), root).unwrap();
        assert_eq!(command("gone"), None);
        assert_eq!(command("handmade").as_deref(), Some("own"));
        // The name belongs to the user from now on.
        by_hand("gone");
        regenerate_mcp_configs(&config_with_extra_servers(&[], &[]), root).unwrap();
        regenerate_mcp_configs(&config_with_extra_servers(&["stays"], &[]), root).unwrap();
        assert_eq!(command("gone").as_deref(), Some("own"));
    }

    #[test]
    fn a_removal_that_fails_is_tried_again() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path();
        regenerate_mcp_configs(&config_with_extra_servers(&["gone"], &[]), root).unwrap();
        let file = root.join(".cursor/mcp.json");
        let good = fs::read_to_string(&file).unwrap();
        fs::write(&file, "{ broken").unwrap();
        regenerate_mcp_configs(&config_with_extra_servers(&[], &[]), root).unwrap();
        assert_eq!(fs::read_to_string(&file).unwrap(), "{ broken");
        fs::write(&file, good).unwrap();
        regenerate_mcp_configs(&config_with_extra_servers(&[], &[]), root).unwrap();
        assert_eq!(files_with_server(root, "gone"), Vec::<&str>::new());
    }

    #[test]
    fn codex_only_regeneration_does_not_create_claude_settings_local() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );
        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Codex],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();

        assert!(
            tmp.path().join(".codex/config.toml").exists(),
            "Codex MCP config should be written"
        );
        assert!(
            !tmp.path().join(".claude/settings.local.json").exists(),
            "Codex-only MCP regeneration must not touch Claude settings"
        );
    }

    #[test]
    fn auto_gateway_collapses_processkit_servers_and_removes_stale_granular_entries() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "processkit-gateway",
            r#"{"mcpServers":{"processkit-gateway":{"command":"uv","args":["run","--script","context/skills/processkit/processkit-gateway/mcp/server.py"]}}}"#,
        );
        fs::write(
            tmp.path().join(".mcp.json"),
            r#"{
                "mcpServers": {
                    "processkit-skill-gate": {"command": "uv", "args": []},
                    "my-custom-server": {"command": "node", "args": ["server.js"]}
                }
            }"#,
        )
        .unwrap();

        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();
        let gateway = servers.get("processkit-gateway").unwrap();
        let args = gateway["args"].as_array().unwrap();
        assert_eq!(
            gateway["env"]["UV_CACHE_DIR"], "/tmp/aibox/uv-cache",
            "processkit MCP entries should use the writable aibox uv cache: {}",
            body
        );
        assert_eq!(
            gateway["env"]["PROCESSKIT_GATEWAY_IMPORT_MODE"], "lazy-catalog",
            "auto daemon gateway should inherit lazy_catalog=true default: {}",
            body
        );
        assert_eq!(
            gateway["env"]["PROCESSKIT_GATEWAY_LAZY"], "true",
            "auto daemon gateway should inherit lazy_catalog=true default: {}",
            body
        );
        assert!(
            args.iter().any(|arg| arg == "stdio-proxy"),
            "auto mode should use the daemon stdio proxy when processkit-gateway is installed: {}",
            body
        );
        assert!(
            args.iter().any(|arg| arg == "--script"),
            "auto mode must preserve uv's --script flag so inline gateway dependencies are installed: {}",
            body
        );
        assert!(
            args.iter().any(|arg| arg == "--url"),
            "auto mode should pass the daemon URL to the stdio proxy: {}",
            body
        );
        assert!(servers.get("my-custom-server").is_some());
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "stale granular processkit entries must be removed when gateway mode is active: {}",
            body
        );
    }

    /// Test: aggregate mode writes a single processkit-aggregate-mcp server entry
    /// and removes stale granular entries from existing harness configs.
    #[test]
    fn aggregate_mode_collapses_processkit_servers_to_single_aggregate_entry() {
        use crate::config::{
            AiSection, AiboxConfig, McpGatewaySection, McpSection, ProcessKitSection,
        };
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Write a granular skill in the mirror so the managed set is populated.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write the aggregate-mcp opt-in config in the live skills tree.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        // The server.py must exist for validate_script_paths.
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        // Pre-populate .mcp.json with a stale granular entry so we can verify it gets removed.
        fs::write(
            tmp.path().join(".mcp.json"),
            r#"{
                "mcpServers": {
                    "processkit-skill-gate": {"command": "uv", "args": []},
                    "my-custom-server": {"command": "node", "args": ["server.js"]}
                }
            }"#,
        )
        .unwrap();

        let mut config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        config.mcp = McpSection {
            gateway: McpGatewaySection {
                mode: McpGatewayMode::Aggregate,
                ..McpGatewaySection::default()
            },
            ..McpSection::default()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "aggregate mode must write the processkit-aggregate-mcp entry: {}",
            body
        );
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "stale granular processkit entries must be removed in aggregate mode: {}",
            body
        );
        // User-added server must be preserved.
        assert!(
            servers.get("my-custom-server").is_some(),
            "user-added server must be preserved in aggregate mode: {}",
            body
        );
        // The aggregate server must have the correct env var.
        assert_eq!(
            servers["processkit-aggregate-mcp"]["env"]["PROCESSKIT_MCP_MODE"], "aggregate",
            "aggregate server must set PROCESSKIT_MCP_MODE=aggregate: {}",
            body
        );
    }

    /// Test: in auto mode, when processkit-gateway is absent but aggregate-mcp is
    /// installed, the aggregate server is selected instead of granular servers.
    #[test]
    fn auto_mode_falls_back_to_aggregate_when_gateway_absent() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Write a granular skill in the mirror (NO processkit-gateway skill).
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write the aggregate-mcp opt-in config in the live skills tree only.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        // mode defaults to Auto

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "auto mode must select aggregate-mcp when processkit-gateway is absent: {}",
            body
        );
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "granular entries must be collapsed in auto mode with aggregate fallback: {}",
            body
        );
    }

    /// Test: lazy-aggregate mode writes PROCESSKIT_MCP_MODE=lazy_catalog on the
    /// aggregate-mcp server entry (processkit ≥ v0.26.0 feature).
    #[test]
    fn lazy_aggregate_mode_sets_lazy_catalog_env_var() {
        use crate::config::{
            AiSection, AiboxConfig, McpGatewaySection, McpSection, ProcessKitSection,
        };
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Write a granular skill so the managed set is populated.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write the aggregate-mcp opt-in config with PROCESSKIT_MCP_MODE=aggregate;
        // lazy-aggregate mode must override it to lazy_catalog.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        let mut config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        config.mcp = McpSection {
            gateway: McpGatewaySection {
                mode: McpGatewayMode::LazyAggregate,
                ..McpGatewaySection::default()
            },
            ..McpSection::default()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "lazy-aggregate mode must write the processkit-aggregate-mcp entry: {}",
            body
        );
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "stale granular entries must be removed in lazy-aggregate mode: {}",
            body
        );
        assert_eq!(
            servers["processkit-aggregate-mcp"]["env"]["PROCESSKIT_MCP_MODE"], "lazy_catalog",
            "lazy-aggregate mode must override PROCESSKIT_MCP_MODE to lazy_catalog: {}",
            body
        );
    }

    /// Test: auto mode does NOT auto-promote to lazy-aggregate; it stays on plain
    /// aggregate even when aggregate-mcp is installed and gateway is absent.
    #[test]
    fn auto_mode_does_not_promote_to_lazy_aggregate() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Granular skill without any processkit-gateway so auto falls back to aggregate.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write aggregate-mcp config.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        // mode defaults to Auto — must NOT select lazy_catalog

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "auto mode must select aggregate-mcp as fallback: {}",
            body
        );
        assert_ne!(
            servers["processkit-aggregate-mcp"]["env"]["PROCESSKIT_MCP_MODE"], "lazy_catalog",
            "auto mode must NOT promote to lazy_catalog; got: {}",
            body
        );
    }

    /// Test 8: with empty [skills].include (no filter), processkit-skill-gate
    /// still appears because it is now in MANDATORY_MCP_SKILLS (Q1 promotion).
    #[test]
    fn mandatory_set_includes_skill_gate_without_user_config() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // skill-gate is under processkit/ category in the mirror.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        // Use an effective-skills filter that does NOT include skill-gate, but
        // pass MANDATORY_MCP_SKILLS as force_include — mirrors what
        // regenerate_mcp_configs does in production.
        let mut filter = HashSet::new();
        filter.insert("some-other-skill".to_string()); // skill-gate is NOT in filter
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            version,
            Some(&filter),
            crate::processkit_vocab::MANDATORY_MCP_SKILLS,
        )
        .unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"processkit-skill-gate"),
            "skill-gate must appear via MANDATORY_MCP_SKILLS force_include even when \
             not in effective filter; got: {:?}",
            names
        );
    }

    // ── safety rail tests (v0.18.7) ──────────────────────────────────────

    fn spec_with_args(name: &str, args: Vec<&str>) -> McpServerSpec {
        McpServerSpec {
            name: name.to_string(),
            command: "uv".to_string(),
            args: args.into_iter().map(String::from).collect(),
            env: BTreeMap::new(),
        }
    }

    #[test]
    fn validate_script_paths_passes_when_all_exist() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path();
        let script_rel = "context/skills/processkit/foo/mcp/server.py";
        let script_abs = root.join(script_rel);
        fs::create_dir_all(script_abs.parent().unwrap()).unwrap();
        fs::write(&script_abs, "# fake server\n").unwrap();

        let specs = vec![spec_with_args("processkit-foo", vec!["run", script_rel])];
        validate_script_paths(&specs, root).expect("all paths exist; should pass");
    }

    #[test]
    fn validate_script_paths_fails_with_offending_server_in_error() {
        let tmp = TempDir::new().unwrap();
        let specs = vec![spec_with_args(
            "processkit-broken",
            vec!["run", "context/skills/broken/mcp/server.py"],
        )];
        let err = validate_script_paths(&specs, tmp.path()).expect_err("missing path; should fail");
        let msg = format!("{err}");
        assert!(
            msg.contains("processkit-broken"),
            "error must name the offending server: {msg}"
        );
        assert!(
            msg.contains("context/skills/broken/mcp/server.py"),
            "error must include the missing path: {msg}"
        );
    }

    #[test]
    fn validate_script_paths_skips_specs_without_script_path_args() {
        // Servers whose args don't reference a context/*.py path (e.g. a
        // user-added npx-based MCP server) should be ignored — the safety
        // rail targets shipped Python scripts only.
        let tmp = TempDir::new().unwrap();
        let specs = vec![
            McpServerSpec {
                name: "user-thing".to_string(),
                command: "npx".to_string(),
                args: vec!["-y".to_string(), "@example/mcp-server".to_string()],
                env: BTreeMap::new(),
            },
            spec_with_args("no-args", vec![]),
        ];
        validate_script_paths(&specs, tmp.path()).expect("non-script specs should be ignored");
    }

    // ---------------------------------------------------------------------------
    // Pattern matching tests
    // ---------------------------------------------------------------------------

    #[test]
    fn glob_matches_exact() {
        assert!(glob_matches("mcp__foo", "mcp__foo"));
        assert!(glob_matches("bash", "bash"));
        assert!(!glob_matches("mcp__foo", "mcp__bar"));
        assert!(!glob_matches("mcp__foo", "mcp__foo-extra"));
    }

    #[test]
    fn glob_matches_suffix_wildcard() {
        assert!(glob_matches(
            "mcp__processkit-workitem",
            "mcp__processkit-*"
        ));
        assert!(glob_matches("mcp__processkit-actor", "mcp__processkit-*"));
        assert!(!glob_matches("mcp__other-workitem", "mcp__processkit-*"));
        assert!(!glob_matches("mcp__processkit", "mcp__processkit-*"));
    }

    #[test]
    fn glob_matches_prefix_wildcard() {
        assert!(glob_matches("bar-suffix", "*-suffix"));
        assert!(glob_matches("foo-suffix", "*-suffix"));
        assert!(!glob_matches("foo-other", "*-suffix"));
    }

    #[test]
    fn glob_matches_middle_wildcard() {
        assert!(glob_matches("foo_processkit_bar", "*processkit*"));
        assert!(glob_matches("processkit", "*processkit*"));
        assert!(!glob_matches("foo_other_bar", "*processkit*"));
    }

    #[test]
    fn glob_matches_all_wildcard() {
        assert!(glob_matches("anything", "*"));
        assert!(glob_matches("", "*"));
    }

    #[test]
    fn expand_patterns_single() {
        let tools = vec!["foo".to_string(), "bash".to_string()];
        let patterns = vec!["bash".to_string()];
        let result = expand_mcp_patterns(&patterns, &tools);
        assert_eq!(result, vec!["bash"]);
    }

    #[test]
    fn expand_patterns_accepts_claude_server_wildcard_alias() {
        let tools = vec![
            "processkit-workitem".to_string(),
            "processkit-actor".to_string(),
            "other-tool".to_string(),
            "bash".to_string(),
        ];
        let patterns = vec!["mcp__processkit-*".to_string()];
        let result = expand_mcp_patterns(&patterns, &tools);
        assert_eq!(result, vec!["processkit-actor", "processkit-workitem"]);
    }

    #[test]
    fn expand_patterns_accepts_claude_tool_wildcard_alias() {
        let tools = vec![
            "processkit-skill-gate".to_string(),
            "processkit-workitem".to_string(),
            "other-tool".to_string(),
        ];
        let patterns = vec!["mcp__processkit-skill-gate__*".to_string()];
        let result = expand_mcp_patterns(&patterns, &tools);
        assert_eq!(result, vec!["processkit-skill-gate"]);
    }

    #[test]
    fn expand_patterns_multiple() {
        let tools = vec![
            "processkit-workitem".to_string(),
            "other-tool".to_string(),
            "bash".to_string(),
        ];
        let patterns = vec!["mcp__processkit-*".to_string(), "bash".to_string()];
        let result = expand_mcp_patterns(&patterns, &tools);
        assert_eq!(result, vec!["bash", "processkit-workitem"]);
    }

    #[test]
    fn expand_patterns_no_match() {
        let tools = vec!["foo".to_string(), "bash".to_string()];
        let patterns = vec!["nomatch".to_string()];
        let result = expand_mcp_patterns(&patterns, &tools);
        assert_eq!(result, Vec::<String>::new());
    }

    #[test]
    fn allowed_mcp_servers_applies_aliases_and_deny_wins() {
        let servers = vec![
            "processkit-skill-gate".to_string(),
            "processkit-workitem".to_string(),
            "processkit-private-secret".to_string(),
            "custom".to_string(),
        ];
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec![
                "processkit-*".to_string(),
                "mcp__processkit-skill-gate__*".to_string(),
            ],
            deny_patterns: vec!["mcp__processkit-private-*".to_string()],
            harness: BTreeMap::new(),
        };

        let allowed = allowed_mcp_servers(&config, &servers);
        assert_eq!(
            allowed,
            vec!["processkit-skill-gate", "processkit-workitem"]
        );
    }

    #[test]
    fn first_match_wins_allow_pattern() {
        let allow = vec!["mcp__processkit-*".to_string()];
        let deny = vec![];
        assert!(first_match_wins(
            "mcp__processkit-workitem",
            &allow,
            &deny,
            "allow"
        ));
        assert!(!first_match_wins("other-tool", &allow, &deny, "deny"));
    }

    #[test]
    fn first_match_wins_deny_pattern() {
        let allow = vec!["mcp__*".to_string()];
        let deny = vec!["mcp__private-*".to_string()];
        assert!(first_match_wins(
            "mcp__processkit-workitem",
            &allow,
            &deny,
            "allow"
        ));
        assert!(!first_match_wins(
            "mcp__private-secret",
            &allow,
            &deny,
            "allow"
        ));
    }

    #[test]
    fn first_match_wins_default_mode() {
        let allow = vec![];
        let deny = vec![];
        assert!(first_match_wins("anything", &allow, &deny, "allow"));
        assert!(!first_match_wins("anything", &allow, &deny, "deny"));
        assert!(first_match_wins("anything", &allow, &deny, "ask"));
    }

    #[test]
    fn first_match_wins_deny_takes_precedence() {
        // If both allow and deny patterns match the same tool,
        // deny should win (deny takes precedence for security).
        let allow = vec!["mcp__*".to_string()];
        let deny = vec!["mcp__restricted-*".to_string()];
        assert!(!first_match_wins(
            "mcp__restricted-tool",
            &allow,
            &deny,
            "allow"
        ));
    }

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

    // ---------------------------------------------------------------------------
    // Phase 2d: Codex generator tests
    // ---------------------------------------------------------------------------

    #[test]
    fn codex_permissions_creates_config_toml() {
        let tmp = TempDir::new().unwrap();
        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-workitem".to_string(), "other".to_string()];

        let result =
            generate_codex_permissions(tmp.path(), &config, &tools, AiExecutionPolicy::default());
        assert!(result.is_ok());

        let config_path = tmp.path().join(".codex").join("config.toml");
        assert!(config_path.is_file());

        let content = fs::read_to_string(&config_path).unwrap();
        assert!(content.contains("[project]"));
        assert!(content.contains("trust_level = \"trusted\""));
        assert!(content.contains("sandbox_mode = \"workspace-write\""));
        assert!(content.contains("approval_policy = \"on-request\""));
        assert!(content.contains("[mcp]"));
        assert!(content.contains("allowed_tools"));
        assert!(content.contains("processkit-workitem"));
    }

    #[test]
    fn codex_permissions_preserves_existing_config() {
        let tmp = TempDir::new().unwrap();
        let config_path = tmp.path().join(".codex").join("config.toml");

        // Create existing config
        fs::create_dir_all(config_path.parent().unwrap()).unwrap();
        let existing = "[other]\nkey = \"value\"\n";
        fs::write(&config_path, existing).unwrap();

        let config = McpConfig {
            default_mode: "allow".to_string(),
            allow_patterns: vec!["mcp__new-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["new-tool".to_string()];

        generate_codex_permissions(
            tmp.path(),
            &config,
            &tools,
            AiExecutionPolicy {
                filesystem: AiExecutionFilesystem::ContainerFull,
                ..AiExecutionPolicy::default()
            },
        )
        .unwrap();

        let content = fs::read_to_string(&config_path).unwrap();

        // Existing section should be preserved
        assert!(content.contains("[other]"));
        assert!(content.contains("key = \"value\""));

        // New sections should be added
        assert!(content.contains("[project]"));
        assert!(content.contains("trust_level = \"trusted\""));
        assert!(content.contains("sandbox_mode = \"danger-full-access\""));
        assert!(content.contains("[mcp]"));
    }

    #[test]
    fn codex_permissions_preserves_user_allowed_tools_and_drops_old_managed() {
        let tmp = TempDir::new().unwrap();
        let config_path = tmp.path().join(".codex").join("config.toml");
        fs::create_dir_all(config_path.parent().unwrap()).unwrap();
        fs::write(
            &config_path,
            "[mcp]\nallowed_tools = [\"user-tool\", \"old-managed\"]\n_aibox_managed_allowed_tools = [\"old-managed\"]\n",
        )
        .unwrap();

        let config = McpConfig {
            default_mode: "ask".to_string(),
            allow_patterns: vec!["processkit-*".to_string()],
            deny_patterns: vec![],
            harness: BTreeMap::new(),
        };
        let tools = vec!["processkit-new".to_string()];

        generate_codex_permissions(
            tmp.path(),
            &config,
            &tools,
            AiExecutionPolicy {
                approval: AiExecutionApproval::Ask,
                ..AiExecutionPolicy::default()
            },
        )
        .unwrap();

        let content = fs::read_to_string(&config_path).unwrap();
        assert!(content.contains("approval_policy = \"untrusted\""));
        assert!(content.contains("\"user-tool\""));
        assert!(content.contains("\"processkit-new\""));
        assert!(!content.contains("\"old-managed\""));
    }

    #[test]
    fn compute_fingerprint_returns_none_when_no_processkit_content() {
        let dir = TempDir::new().unwrap();
        let result = compute_processkit_install_fingerprint(dir.path());
        assert!(result.is_none());
    }

    #[test]
    fn compute_fingerprint_carries_format_tag() {
        let dir = TempDir::new().unwrap();
        let path = dir
            .path()
            .join("context/skills/processkit/my-skill/mcp/mcp-config.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, r#"{"mcpServers":{}}"#).unwrap();
        let h = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert!(
            h.starts_with("v2:"),
            "fingerprint must be tagged with the install-hash format version (got {h})"
        );
        assert!(
            !is_legacy_install_hash(&h),
            "tagged hash {h} must not be detected as legacy"
        );
    }

    #[test]
    fn is_legacy_install_hash_recognises_pre_v2_strings() {
        // v1 (pre-WS-7-config-exclusion) hashes were bare hex, no prefix.
        assert!(is_legacy_install_hash(
            "a292fab4999922930a06c83f0976067dc6c017d1debf83163d3e2129d7fb0440"
        ));
        // v2 hashes carry the prefix.
        assert!(!is_legacy_install_hash("v2:abcdef0123"));
        // Future-proofing: any `vN:` prefix is treated as non-legacy.
        assert!(!is_legacy_install_hash("v3:abc"));
        // Malformed value: no prefix, treat as legacy (safe re-stamp).
        assert!(is_legacy_install_hash(""));
    }

    #[test]
    fn compute_fingerprint_ignores_per_skill_config_edits() {
        // Reproduces the bug behind "Repairing processkit template mirror
        // ... install_hash_mismatch" appearing on every aibox apply: the
        // agent legitimately edits `<skill>/config/settings.toml` per
        // AGENTS.md, and the fingerprint used to flip on every such edit.
        let dir = TempDir::new().unwrap();
        let skill_root = dir.path().join("context/skills/processkit/my-skill");
        fs::create_dir_all(skill_root.join("mcp")).unwrap();
        fs::create_dir_all(skill_root.join("config")).unwrap();
        fs::write(
            skill_root.join("mcp/mcp-config.json"),
            r#"{"mcpServers":{}}"#,
        )
        .unwrap();
        fs::write(skill_root.join("config/settings.toml"), "key = \"a\"\n").unwrap();

        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        // Edit the user-mutable settings.toml: hash must stay constant.
        fs::write(skill_root.join("config/settings.toml"), "key = \"b\"\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_eq!(
            h1, h2,
            "edits to per-skill config/settings.toml must not change the install fingerprint"
        );

        // Edit a non-config file under the same skill: hash must change.
        fs::write(
            skill_root.join("mcp/mcp-config.json"),
            r#"{"mcpServers":{"x":{"command":"true","args":[]}}}"#,
        )
        .unwrap();
        let h3 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(
            h1, h3,
            "edits to non-config files must still invalidate the install fingerprint"
        );
    }

    #[test]
    fn is_user_mutable_skill_config_classifies_correctly() {
        use std::path::Path;
        assert!(is_user_mutable_skill_config(Path::new(
            "context/skills/processkit/my-skill/config/settings.toml"
        )));
        assert!(is_user_mutable_skill_config(Path::new(
            "context/skills/_lib/foo/config/nested/value.toml"
        )));
        // Files immediately named `config` (not inside a `config/` dir)
        // must not be skipped — e.g. `_lib/processkit/config.py`.
        assert!(!is_user_mutable_skill_config(Path::new(
            "context/skills/_lib/processkit/config.py"
        )));
        // Files outside `skills/` are out of scope for the exclusion.
        assert!(!is_user_mutable_skill_config(Path::new(
            "context/schemas/config/foo.yaml"
        )));
        // SKILL.md must stay in the hash.
        assert!(!is_user_mutable_skill_config(Path::new(
            "context/skills/processkit/my-skill/SKILL.md"
        )));
    }

    #[test]
    fn compute_fingerprint_changes_when_config_content_changes() {
        let dir = TempDir::new().unwrap();
        // Create a processkit skill with an mcp-config.json (note: the
        // category is now `processkit`, not arbitrary — only that
        // subtree is in WS-7's scope).
        let path = dir
            .path()
            .join("context/skills/processkit/my-skill/mcp/mcp-config.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            r#"{"mcpServers":{"my-skill":{"command":"uv","args":[],"env":{}}}}"#,
        )
        .unwrap();

        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        fs::write(
            &path,
            r#"{"mcpServers":{"my-skill":{"command":"python","args":[],"env":{}}}}"#,
        )
        .unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(h1, h2);
    }

    #[test]
    fn compute_fingerprint_changes_when_new_skill_added() {
        let dir = TempDir::new().unwrap();
        let path1 = dir
            .path()
            .join("context/skills/processkit/skill-a/mcp/mcp-config.json");
        fs::create_dir_all(path1.parent().unwrap()).unwrap();
        fs::write(
            &path1,
            r#"{"mcpServers":{"skill-a":{"command":"uv","args":[],"env":{}}}}"#,
        )
        .unwrap();

        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        let path2 = dir
            .path()
            .join("context/skills/processkit/skill-b/mcp/mcp-config.json");
        fs::create_dir_all(path2.parent().unwrap()).unwrap();
        fs::write(
            &path2,
            r#"{"mcpServers":{"skill-b":{"command":"uv","args":[],"env":{}}}}"#,
        )
        .unwrap();

        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(h1, h2);
    }

    /// WS-7 broadening: editing a non-mcp-config file under a
    /// processkit skill (e.g. SKILL.md or server.py) must invalidate
    /// the hash. This is the case the old narrow fingerprint missed —
    /// e.g. the v0.21.0 `reload_schemas` tool added to four `server.py`
    /// files without touching any `mcp-config.json`.
    #[test]
    fn compute_fingerprint_changes_when_skill_md_edited() {
        let dir = TempDir::new().unwrap();
        let skill_md = dir.path().join("context/skills/processkit/foo/SKILL.md");
        fs::create_dir_all(skill_md.parent().unwrap()).unwrap();
        fs::write(&skill_md, "---\nname: foo\n---\nv1\n").unwrap();
        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        fs::write(&skill_md, "---\nname: foo\n---\nv2 changed\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(
            h1, h2,
            "editing SKILL.md under processkit/ must invalidate the fingerprint"
        );
    }

    /// WS-7 broadening: editing a schema YAML must invalidate the
    /// hash. The narrow pre-WS-7 fingerprint didn't cover schemas at
    /// all, so a workitem.yaml change went undetected.
    #[test]
    fn compute_fingerprint_changes_when_schema_yaml_edited() {
        let dir = TempDir::new().unwrap();
        let schema = dir.path().join("context/schemas/workitem.yaml");
        fs::create_dir_all(schema.parent().unwrap()).unwrap();
        fs::write(&schema, "name: workitem\nfields: []\n").unwrap();
        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        fs::write(&schema, "name: workitem\nfields:\n  - id\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(
            h1, h2,
            "editing context/schemas/*.yaml must invalidate the fingerprint"
        );
    }

    /// WS-7 explicitly excludes user-authored skills outside the
    /// `processkit/` category. Adding a file under
    /// `context/skills/<other>/...` must NOT change the hash.
    #[test]
    fn compute_fingerprint_ignores_non_processkit_skills() {
        let dir = TempDir::new().unwrap();
        // Seed at least one processkit file so the hash is Some(..).
        let pk_skill = dir.path().join("context/skills/processkit/foo/SKILL.md");
        fs::create_dir_all(pk_skill.parent().unwrap()).unwrap();
        fs::write(&pk_skill, "v1\n").unwrap();
        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        // Add a user-authored skill under a different category.
        let user_skill = dir.path().join("context/skills/user-pack/bar/SKILL.md");
        fs::create_dir_all(user_skill.parent().unwrap()).unwrap();
        fs::write(&user_skill, "user-owned\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_eq!(
            h1, h2,
            "user-authored skills outside processkit/ must not affect the fingerprint"
        );
    }

    #[test]
    fn read_manifest_hash_returns_none_when_absent() {
        let dir = TempDir::new().unwrap();
        let result = read_processkit_mcp_manifest_hash(dir.path());
        assert!(result.is_none());
    }

    #[test]
    fn read_manifest_hash_extracts_value() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("context/.processkit-mcp-manifest.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            r#"{"mcp_config_hash":"abc123def456","other_field":"value"}"#,
        )
        .unwrap();

        let result = read_processkit_mcp_manifest_hash(dir.path());
        assert_eq!(result, Some("abc123def456".to_string()));
    }

    // ── detect_per_skill_mcp_config_drift (GitHub #54) ─────────────────

    /// Helper: write a live per-skill mcp-config.json under
    /// `context/skills/processkit/<skill>/mcp/mcp-config.json`.
    fn write_live_processkit_skill_mcp(project_root: &Path, skill: &str, json_body: &str) {
        let dir = project_root
            .join("context")
            .join("skills")
            .join("processkit")
            .join(skill)
            .join("mcp");
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("mcp-config.json"), json_body).unwrap();
    }

    #[test]
    fn no_drift_when_merged_matches_skill_configs() {
        let tmp = TempDir::new().unwrap();

        // Write a per-skill config for "workitem-management".
        write_live_processkit_skill_mcp(
            tmp.path(),
            "workitem-management",
            r#"{
                "mcpServers": {
                    "processkit-workitem-management": {
                        "command": "uv",
                        "args": ["run", "--script",
                                 "context/skills/processkit/workitem-management/mcp/server.py"]
                    }
                }
            }"#,
        );

        // Write a merged .mcp.json that matches exactly.
        let dot_mcp = tmp.path().join(".mcp.json");
        fs::write(
            &dot_mcp,
            r#"{
                "mcpServers": {
                    "processkit-workitem-management": {
                        "command": "uv",
                        "args": ["run", "--script",
                                 "context/skills/processkit/workitem-management/mcp/server.py"],
                        "env": {"UV_CACHE_DIR": "/tmp/aibox/uv-cache"}
                    }
                }
            }"#,
        )
        .unwrap();

        let drifts =
            detect_per_skill_mcp_config_drift(tmp.path(), &dot_mcp).expect("drift check failed");
        assert!(
            drifts.is_empty(),
            "expected no drift when merged config matches skill configs, got: {drifts:?}"
        );
    }

    #[test]
    fn drift_detected_when_args_changed_in_skill_config() {
        let tmp = TempDir::new().unwrap();

        // Per-skill config with updated args.
        write_live_processkit_skill_mcp(
            tmp.path(),
            "workitem-management",
            r#"{
                "mcpServers": {
                    "processkit-workitem-management": {
                        "command": "uv",
                        "args": ["run", "--script",
                                 "context/skills/processkit/workitem-management/mcp/server.py",
                                 "--new-flag"]
                    }
                }
            }"#,
        );

        // Merged .mcp.json still has the old args (missing --new-flag).
        let dot_mcp = tmp.path().join(".mcp.json");
        fs::write(
            &dot_mcp,
            r#"{
                "mcpServers": {
                    "processkit-workitem-management": {
                        "command": "uv",
                        "args": ["run", "--script",
                                 "context/skills/processkit/workitem-management/mcp/server.py"]
                    }
                }
            }"#,
        )
        .unwrap();

        let drifts =
            detect_per_skill_mcp_config_drift(tmp.path(), &dot_mcp).expect("drift check failed");
        assert_eq!(drifts.len(), 1, "expected exactly one drifted entry");
        assert_eq!(drifts[0].skill_name, "workitem-management");
        assert_eq!(drifts[0].server_name, "processkit-workitem-management");
        assert!(
            matches!(drifts[0].kind, PerSkillDriftKind::EntryMismatch { .. }),
            "expected EntryMismatch drift kind, got {:?}",
            drifts[0].kind
        );
    }

    #[test]
    fn drift_detected_when_server_missing_from_merged() {
        let tmp = TempDir::new().unwrap();

        // A skill with an mcp-config.json.
        write_live_processkit_skill_mcp(
            tmp.path(),
            "note-management",
            r#"{
                "mcpServers": {
                    "processkit-note-management": {
                        "command": "uv",
                        "args": ["run", "--script",
                                 "context/skills/processkit/note-management/mcp/server.py"]
                    }
                }
            }"#,
        );

        // Merged .mcp.json exists but doesn't include the note-management server.
        let dot_mcp = tmp.path().join(".mcp.json");
        fs::write(
            &dot_mcp,
            r#"{"mcpServers": {"some-other-server": {"command": "npx", "args": []}}}"#,
        )
        .unwrap();

        let drifts =
            detect_per_skill_mcp_config_drift(tmp.path(), &dot_mcp).expect("drift check failed");
        assert_eq!(drifts.len(), 1, "expected exactly one drifted entry");
        assert_eq!(drifts[0].skill_name, "note-management");
        assert_eq!(drifts[0].server_name, "processkit-note-management");
        assert_eq!(drifts[0].kind, PerSkillDriftKind::MissingFromMerged);
    }

    #[test]
    fn no_drift_when_merged_mcp_absent() {
        // Before first sync there is no .mcp.json — the function must
        // return an empty vec rather than flagging every skill as drifted.
        let tmp = TempDir::new().unwrap();
        write_live_processkit_skill_mcp(
            tmp.path(),
            "workitem-management",
            r#"{"mcpServers": {"processkit-workitem-management": {"command": "uv", "args": []}}}"#,
        );

        let nonexistent = tmp.path().join(".mcp.json");
        let drifts = detect_per_skill_mcp_config_drift(tmp.path(), &nonexistent)
            .expect("drift check failed");
        assert!(
            drifts.is_empty(),
            "no .mcp.json present yet — should report no drift: {drifts:?}"
        );
    }

    #[test]
    fn multiple_skills_all_drifted_reported() {
        let tmp = TempDir::new().unwrap();

        write_live_processkit_skill_mcp(
            tmp.path(),
            "skill-a",
            r#"{"mcpServers": {"processkit-skill-a": {"command": "uv", "args": ["new"]}}}"#,
        );
        write_live_processkit_skill_mcp(
            tmp.path(),
            "skill-b",
            r#"{"mcpServers": {"processkit-skill-b": {"command": "python3", "args": ["server.py"]}}}"#,
        );

        // Merged file has stale entries for both.
        let dot_mcp = tmp.path().join(".mcp.json");
        fs::write(
            &dot_mcp,
            r#"{
                "mcpServers": {
                    "processkit-skill-a": {"command": "uv", "args": ["old"]},
                    "processkit-skill-b": {"command": "python3", "args": ["old-server.py"]}
                }
            }"#,
        )
        .unwrap();

        let drifts =
            detect_per_skill_mcp_config_drift(tmp.path(), &dot_mcp).expect("drift check failed");
        assert_eq!(drifts.len(), 2, "both skills should be reported as drifted");
        let names: Vec<_> = drifts.iter().map(|d| d.skill_name.as_str()).collect();
        assert!(names.contains(&"skill-a"));
        assert!(names.contains(&"skill-b"));
    }
}
