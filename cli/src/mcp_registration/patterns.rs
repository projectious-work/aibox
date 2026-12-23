//! What an allow or deny pattern matches.

use crate::config::McpConfig;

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

pub(super) fn allowed_mcp_servers(config: &McpConfig, available_servers: &[String]) -> Vec<String> {
    let mut servers: Vec<String> = available_servers
        .iter()
        .filter(|server| is_mcp_server_allowed(server, config))
        .cloned()
        .collect();
    servers.sort();
    servers.dedup();
    servers
}

pub(super) fn denied_mcp_servers(config: &McpConfig, available_servers: &[String]) -> Vec<String> {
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

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;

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
}
