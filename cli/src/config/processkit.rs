//! Which project context and processkit release a project selects.

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [context] section — merged with former [process]
// ---------------------------------------------------------------------------

/// Context content mode.
#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum ContextMode {
    #[default]
    Processkit,
    HarnessOnly,
}

impl std::fmt::Display for ContextMode {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ContextMode::Processkit => write!(f, "processkit"),
            ContextMode::HarnessOnly => write!(f, "harness-only"),
        }
    }
}

/// [context] section — context system versioning and package selection.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ContextSection {
    #[serde(default)]
    pub mode: ContextMode,
    #[serde(default = "default_schema_version")]
    pub schema_version: String,
    #[serde(default = "default_context_packages")]
    pub packages: Vec<String>,
}

fn default_schema_version() -> String {
    "1.0.0".to_string()
}

pub(super) fn default_context_packages() -> Vec<String> {
    vec!["product".to_string()]
}

impl Default for ContextSection {
    fn default() -> Self {
        Self {
            mode: ContextMode::default(),
            schema_version: default_schema_version(),
            packages: default_context_packages(),
        }
    }
}

/// Legacy [process] section for backward compatibility.
/// If present, packages are merged into [context].packages during load.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LegacyProcessSection {
    #[serde(default)]
    pub packages: Vec<String>,
}

// ---------------------------------------------------------------------------
// [processkit] section — content layer source (skills, primitives, processes)
// ---------------------------------------------------------------------------

/// [processkit] section — configures the processkit-compatible source
/// the project consumes content from.
///
/// processkit ships skills and primitives that aibox installs into the
/// project. The default upstream is the canonical projectious-work/processkit
/// repo. Companies can fork processkit and have projects consume the fork by
/// changing `source` to point at their fork.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ProcessKitSection {
    /// Git URL of the processkit-compatible source.
    #[serde(default = "default_processkit_source")]
    pub source: String,
    /// Semver tag of the processkit source to consume. The sentinel value
    /// `"unset"` means "no version pinned yet" — downstream code can detect
    /// this and skip processkit fetching until a real version is set.
    #[serde(default = "default_processkit_version")]
    pub version: String,
    /// Subdirectory within the source repo containing the processkit content.
    #[serde(default = "default_processkit_src_path")]
    pub src_path: String,
    /// Optional branch name. If set, tracks a moving branch instead of a
    /// pinned tag (discouraged but supported).
    #[serde(default)]
    pub branch: Option<String>,
    /// URL template for the release-asset tarball, with `{source}`,
    /// `{version}`, `{org}`, and `{name}` placeholders. When unset, the
    /// fetcher uses the GitHub-style default
    /// `{source}/releases/download/{version}/{name}-{version}.tar.gz`.
    /// Set this to point at non-GitHub hosts (Gitea, GitLab, self-hosted)
    /// that serve release assets at a different URL shape.
    #[serde(default)]
    pub release_asset_url_template: Option<String>,
    /// Context schema metadata. New configs write `[processkit.context]`;
    /// legacy top-level `[context]` is migrated in.
    #[serde(default)]
    pub context: ContextSection,
}

fn default_processkit_source() -> String {
    crate::processkit_vocab::PROCESSKIT_GIT_SOURCE.to_string()
}

fn default_processkit_version() -> String {
    "unset".to_string()
}

fn default_processkit_src_path() -> String {
    "src".to_string()
}

/// Sentinel version value meaning "no processkit version pinned yet".
pub const PROCESSKIT_VERSION_UNSET: &str = "unset";

/// Sentinel value meaning "resolve to the latest available tag at sync time".
pub const PROCESSKIT_VERSION_LATEST: &str = "latest";

impl Default for ProcessKitSection {
    fn default() -> Self {
        Self {
            source: default_processkit_source(),
            version: default_processkit_version(),
            src_path: default_processkit_src_path(),
            branch: None,
            release_asset_url_template: None,
            context: ContextSection::default(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::model::AiboxConfig;
    use crate::config::test_support::minimal_toml;
    use crate::config::test_support::parse_toml;

    // -- Context packages ---------------------------------------------------

    #[test]
    fn context_packages_default_is_product() {
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(config.context.mode, ContextMode::Processkit);
        assert_eq!(config.context.packages, vec!["product"]);
    }

    #[test]
    fn context_mode_harness_only_allows_empty_packages() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[context]
mode = "harness-only"
packages = []
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.context.mode, ContextMode::HarnessOnly);
        assert!(config.context.packages.is_empty());
        assert!(!config.processkit_enabled());
    }

    #[test]
    fn context_mode_rejects_unknown_value() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[context]
mode = "unknown"
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject unknown context mode");
    }

    // -- ProcessKit section -------------------------------------------------

    #[test]
    fn processkit_section_default_values() {
        let pk = ProcessKitSection::default();
        assert_eq!(pk.source, crate::processkit_vocab::PROCESSKIT_GIT_SOURCE);
        assert_eq!(pk.version, "unset");
        assert_eq!(pk.src_path, "src");
        assert_eq!(pk.branch, None);
    }

    #[test]
    fn processkit_section_parses_from_toml() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "https://example.com/forks/processkit.git"
version = "v0.4.0"
src_path = "content"
branch = "develop"
"#;
        let config = parse_toml(toml).expect("should parse processkit section");
        assert_eq!(
            config.processkit.source,
            "https://example.com/forks/processkit.git"
        );
        assert_eq!(config.processkit.version, "v0.4.0");
        assert_eq!(config.processkit.src_path, "content");
        assert_eq!(config.processkit.branch.as_deref(), Some("develop"));
    }

    #[test]
    fn processkit_section_parses_with_only_source() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "https://example.com/forks/processkit.git"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.processkit.source,
            "https://example.com/forks/processkit.git"
        );
        assert_eq!(config.processkit.version, "unset");
        assert_eq!(config.processkit.src_path, "src");
        assert_eq!(config.processkit.branch, None);
    }

    #[test]
    fn processkit_section_parses_when_section_missing() {
        // An old-style aibox.toml with no [processkit] block should parse
        // cleanly with all defaults filled in.
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(
            config.processkit.source,
            "https://github.com/projectious-work/processkit.git"
        );
        assert_eq!(config.processkit.version, "unset");
        assert_eq!(config.processkit.src_path, "src");
        assert_eq!(config.processkit.branch, None);
    }

    #[test]
    fn processkit_validate_rejects_empty_source() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = ""
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject empty source");
    }

    #[test]
    fn processkit_validate_rejects_non_url_source() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "not-a-url"
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject non-URL source");
    }

    #[test]
    fn processkit_validate_rejects_path_traversal_in_src_path() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "https://github.com/projectious-work/processkit.git"
src_path = "../etc"
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject path traversal in src_path");
    }

    #[test]
    fn processkit_validate_rejects_absolute_src_path() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "https://github.com/projectious-work/processkit.git"
src_path = "/etc"
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject absolute src_path");
    }

    #[test]
    fn processkit_validate_accepts_unset_version() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "https://github.com/projectious-work/processkit.git"
version = "unset"
"#;
        let config = parse_toml(toml).expect("unset sentinel should validate");
        assert_eq!(config.processkit.version, "unset");
    }

    #[test]
    fn processkit_validate_accepts_semver_version() {
        for ver in ["v0.4.0", "0.4.0", "v1.0.0-rc1", "v0.4"] {
            let toml = format!(
                r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "https://github.com/projectious-work/processkit.git"
version = "{ver}"
"#
            );
            parse_toml(&toml)
                .unwrap_or_else(|e| panic!("version {ver} should validate, but got error: {e}"));
        }
    }

    #[test]
    fn processkit_validate_rejects_empty_branch() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[processkit]
source = "https://github.com/projectious-work/processkit.git"
branch = ""
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject empty branch");
    }

    #[test]
    fn resolve_ai_providers_does_not_overwrite_explicit_addon() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            harnesses = ["aider"]
            [addons.ai-aider.tools]
            aider = { version = "custom" }
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        // Should keep the user's explicit config, not overwrite with empty tools
        let aider_tools = &config.addons.get_addon("ai-aider").unwrap().tools;
        assert!(
            aider_tools.contains_key("aider"),
            "should preserve user-configured tool entry"
        );
    }
}
