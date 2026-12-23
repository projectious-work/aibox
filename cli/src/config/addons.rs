//! Add-on and skill selection, including required add-ons.

use serde::Deserialize;
use serde::Deserializer;
use serde::Serialize;
use std::collections::HashMap;

// ---------------------------------------------------------------------------
// [addons] section — REWRITTEN
// ---------------------------------------------------------------------------

/// Configuration for a single tool within an addon.
///
/// In TOML this appears as e.g. `python = { version = "3.14" }`,
/// `clippy = {}`, or `lazygit = { enabled = false }`.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ToolEntry {
    /// Tool version. `None` when no version is specified (e.g. `clippy = {}`).
    pub version: Option<String>,
    /// Explicitly disable a default-enabled tool while keeping the addon.
    #[serde(default)]
    pub enabled: Option<bool>,
}

/// The `tools` sub-table of an addon, e.g. `[addons.python.tools]`.
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct AddonToolsSection {
    #[serde(default)]
    pub tools: HashMap<String, ToolEntry>,
    /// Language-scoped group selections such as `[addons.go.supply-chain]`.
    #[serde(flatten)]
    pub groups: HashMap<String, AddonToolsSection>,
}

/// [addons] section — each key is an addon name mapping to its tools table.
///
/// In TOML:
/// ```toml
/// [addons.python.tools]
/// python = { version = "3.14" }
/// uv = { version = "0.12.5" }
/// ```
///
/// Deserialized as `HashMap<String, AddonToolsSection>` where the outer key
/// is the addon name (e.g. "python") and the inner map contains tool entries.
#[derive(Debug, Clone, Serialize, Default, PartialEq)]
pub struct AddonsSection {
    pub addons: HashMap<String, AddonToolsSection>,
}

// Custom deserialization: the TOML section `[addons]` is a table where each
// key is an addon name and each value is an `AddonToolsSection`. Serde by
// default would look for a field called `addons` inside the `[addons]` table,
// but in our TOML the addon names ARE the keys of the `[addons]` table. We
// use `deserialize_with` at the AiboxConfig level via a transparent wrapper.
impl<'de> Deserialize<'de> for AddonsSection {
    fn deserialize<D>(deserializer: D) -> std::result::Result<Self, D::Error>
    where
        D: Deserializer<'de>,
    {
        let addons = HashMap::<String, AddonToolsSection>::deserialize(deserializer)?;
        Ok(AddonsSection { addons })
    }
}

#[allow(dead_code)]
impl AddonsSection {
    /// Check whether a specific addon is configured.
    pub fn has_addon(&self, name: &str) -> bool {
        self.addons.contains_key(name)
    }

    /// Get the tools section for a specific addon, if present.
    pub fn get_addon(&self, name: &str) -> Option<&AddonToolsSection> {
        self.addons.get(name)
    }

    /// Iterate over all configured addons.
    pub fn iter(&self) -> impl Iterator<Item = (&String, &AddonToolsSection)> {
        self.addons.iter()
    }

    /// Check whether a specific addon contains a specific tool.
    pub fn has_tool(&self, addon: &str, tool: &str) -> bool {
        self.addons
            .get(addon)
            .and_then(|a| a.tools.get(tool))
            .is_some_and(|t| t.enabled.unwrap_or(true))
    }

    /// Get the version of a specific tool in an addon, if configured.
    pub fn tool_version(&self, addon: &str, tool: &str) -> Option<&str> {
        self.addons
            .get(addon)
            .and_then(|a| a.tools.get(tool))
            .and_then(|t| t.version.as_deref())
    }

    /// Convenience: check if the python addon is configured.
    pub fn has_python(&self) -> bool {
        self.has_addon("python")
    }

    /// Convenience: check if the rust addon is configured.
    pub fn has_rust(&self) -> bool {
        self.has_addon("rust")
    }

    /// Convenience: check if the node addon is configured.
    pub fn has_node(&self) -> bool {
        self.has_addon("node")
    }

    /// Convenience: check if the latex addon is configured.
    pub fn has_latex(&self) -> bool {
        self.has_addon("latex")
    }
}

// ---------------------------------------------------------------------------
// [skills] section — NEW
// ---------------------------------------------------------------------------

/// [skills] section — include/exclude overrides for skill deployment.
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct SkillsSection {
    #[serde(default, alias = "enabled")]
    pub include: Vec<String>,
    #[serde(default, alias = "disabled")]
    pub exclude: Vec<String>,
}

/// Transitively expand the user's selected addon list to include every
/// addon required (directly or indirectly) by the selection.
///
/// Picking `docs-docusaurus` (which `requires: [node]`) without picking
/// `node` used to error out at sync time with "Addon 'docs-docusaurus'
/// requires 'node'". Now both `aibox init` and `aibox set addon` call
/// this helper so the resulting `aibox.toml` already has the
/// dependencies and `aibox apply` never sees a broken graph.
///
/// Pure function — no I/O. The caller is responsible for surfacing
/// `expanded - initial` to the user via `output::info` if desired.
pub(crate) fn expand_addon_requires(initial: &[String]) -> Vec<String> {
    use std::collections::{HashSet, VecDeque};
    let mut result: Vec<String> = initial.to_vec();
    let mut seen: HashSet<String> = result.iter().cloned().collect();
    let mut queue: VecDeque<String> = result.iter().cloned().collect();
    while let Some(name) = queue.pop_front() {
        if let Some(addon) = crate::addon_loader::get_addon(&name) {
            for req in &addon.requires {
                if seen.insert(req.clone()) {
                    result.push(req.clone());
                    queue.push_back(req.clone());
                }
            }
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::test_support::full_toml;
    use crate::config::test_support::minimal_toml;
    use crate::config::test_support::parse_toml;

    // -- Addons helpers -----------------------------------------------------

    #[test]
    fn addons_convenience_methods() {
        let config = parse_toml(full_toml()).unwrap();
        assert!(config.addons.has_python());
        assert!(config.addons.has_rust());
        assert!(config.addons.has_node());
        assert!(config.addons.has_latex());
    }

    #[test]
    fn addons_tool_lookup() {
        let config = parse_toml(full_toml()).unwrap();
        assert!(config.addons.has_tool("python", "python"));
        assert!(config.addons.has_tool("python", "uv"));
        assert!(!config.addons.has_tool("python", "poetry"));
        assert_eq!(config.addons.tool_version("node", "node"), Some("26"));
        assert_eq!(config.addons.tool_version("node", "pnpm"), Some("11.18.0"));
        assert_eq!(config.addons.tool_version("cloud-aws", "aws-cli"), None);
    }

    #[test]
    fn addons_empty_by_default() {
        let config = parse_toml(minimal_toml()).unwrap();
        assert!(config.addons.addons.is_empty());
        assert!(!config.addons.has_python());
        assert!(!config.addons.has_rust());
    }

    #[test]
    fn addon_with_only_versionless_tools() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[addons.rust.tools]
clippy = {}
rustfmt = {}
"#;
        let config = parse_toml(toml).unwrap();
        assert!(config.addons.has_rust());
        assert!(config.addons.has_tool("rust", "clippy"));
        assert_eq!(config.addons.tool_version("rust", "clippy"), None);
    }

    // -- Skills section -----------------------------------------------------

    #[test]
    fn skills_default_empty() {
        let config = parse_toml(minimal_toml()).unwrap();
        assert!(config.skills.include.is_empty());
        assert!(config.skills.exclude.is_empty());
    }

    #[test]
    fn skills_include_only() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[skills]
include = ["flutter-development", "rust-conventions"]
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.skills.include,
            vec!["flutter-development", "rust-conventions"]
        );
        assert!(config.skills.exclude.is_empty());
    }

    #[test]
    fn skills_exclude_only() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[skills]
exclude = ["standup-context"]
"#;
        let config = parse_toml(toml).unwrap();
        assert!(config.skills.include.is_empty());
        assert_eq!(config.skills.exclude, vec!["standup-context"]);
    }

    // ── expand_addon_requires ───────────────────────────────────────────────
    //
    // The full transitive expansion is exercised by the e2e tests
    // (cli/tests/e2e/) which load the real addon registry. The unit
    // tests below cover the dedupe and ordering invariants without
    // depending on the registry.

    #[test]
    fn expand_addon_requires_preserves_initial_order() {
        // No addon registry initialized in unit tests → expansion is a
        // no-op (get_addon returns None for everything). The function
        // must still preserve the input order and not duplicate.
        let input = vec!["python".to_string(), "node".to_string()];
        let out = expand_addon_requires(&input);
        assert_eq!(out, vec!["python", "node"]);
    }

    #[test]
    fn expand_addon_requires_handles_empty() {
        let out = expand_addon_requires(&[]);
        assert!(out.is_empty());
    }
}
