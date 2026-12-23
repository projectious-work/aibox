//! The root document: which sections aibox.toml has.

use crate::config::addons::AddonsSection;
use crate::config::addons::SkillsSection;
use crate::config::ai::AgentsSection;
use crate::config::ai::AiSection;
use crate::config::audio::AudioSection;
use crate::config::consent::ApplySection;
use crate::config::consent::SecuritySection;
#[cfg(test)]
use crate::config::container::ContainerLifecycleSection;
#[cfg(test)]
use crate::config::container::ContainerPathsSection;
use crate::config::container::ContainerSection;
use crate::config::container::LocalContainerSection;
#[cfg(test)]
use crate::config::container::ResourceThresholdsSection;
use crate::config::customization::CustomizationSection;
#[cfg(test)]
use crate::config::image::AiboxProfile;
use crate::config::image::AiboxSection;
#[cfg(test)]
use crate::config::image::BaseImage;
use crate::config::image::ImageSection;
use crate::config::image::MetadataSection;
use crate::config::image::default_api_version;
#[cfg(test)]
use crate::config::image::default_config_schema;
use crate::config::image::default_kind;
use crate::config::integrations::IntegrationsSection;
use crate::config::latex::LatexSection;
use crate::config::mcp::ExtraMcpServer;
use crate::config::mcp::McpSection;
use crate::config::processkit::ContextSection;
use crate::config::processkit::LegacyProcessSection;
use crate::config::processkit::ProcessKitSection;
use serde::Deserialize;
use serde::Serialize;
use std::collections::HashMap;

// ---------------------------------------------------------------------------
// .aibox-local.toml — gitignored personal overlay
// ---------------------------------------------------------------------------

/// Personal, gitignored overlay that merges on top of `aibox.toml`.
///
/// Only a subset of the config is overridable locally — specifically the fields
/// that vary per developer (credentials, personal mount paths). Shared settings
/// like container name, aibox version, and addon list stay in `aibox.toml`.
///
/// Location: `.aibox-local.toml` in the project root (same dir as `aibox.toml`).
/// This file is added to `.gitignore` by `aibox init` / `aibox apply`.
///
/// Example `.aibox-local.toml`:
/// ```toml
/// [container.environment]
/// GH_TOKEN            = "ghp_..."
/// ANTHROPIC_API_KEY   = "sk-ant-..."
///
/// [[container.extra_volumes]]
/// source = "~/.config/gh"
/// target = "/home/aibox/.config/gh"
///
/// [[container.extra_volumes]]
/// source = "~/.aws"
/// target = "/home/aibox/.aws"
/// ```
#[derive(Debug, Clone, Deserialize, Default)]
pub struct AiboxLocalConfig {
    #[serde(default)]
    pub container: LocalContainerSection,
    /// Personal MCP servers — never committed to git.
    #[serde(default)]
    pub mcp: McpSection,
}

// ---------------------------------------------------------------------------
// Root config — AiboxConfig
// ---------------------------------------------------------------------------

/// Root config structure mapping aibox.toml.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AiboxConfig {
    #[serde(rename = "apiVersion", default = "default_api_version")]
    pub api_version: String,
    #[serde(default = "default_kind")]
    pub kind: String,
    #[serde(default)]
    pub metadata: MetadataSection,
    #[serde(default, rename = "aibox")]
    pub aibox: AiboxSection,
    #[serde(default)]
    pub image: ImageSection,
    pub container: ContainerSection,
    #[serde(default)]
    pub context: ContextSection,
    #[serde(default)]
    pub ai: AiSection,
    #[serde(default)]
    pub addons: AddonsSection,
    #[serde(default)]
    pub skills: SkillsSection,
    #[serde(default)]
    pub processkit: ProcessKitSection,
    #[serde(default)]
    pub agents: AgentsSection,
    #[serde(default, alias = "appearance")]
    pub customization: CustomizationSection,
    #[serde(default)]
    pub audio: AudioSection,
    #[serde(default)]
    pub latex: LatexSection,
    #[serde(default)]
    pub integrations: IntegrationsSection,
    #[serde(default)]
    pub apply: ApplySection,

    #[serde(default)]
    pub security: SecuritySection,

    /// Legacy [process] section — if present, packages are merged into [context].
    #[serde(default, skip_serializing)]
    pub(crate) process: Option<LegacyProcessSection>,

    /// Team-shared custom MCP servers from `aibox.toml [mcp.servers]`.
    #[serde(default)]
    pub mcp: McpSection,

    /// Environment variables from `.aibox-local.toml` only — tracked separately
    /// so `generate.rs` can write them to `.aibox-local.env` rather than
    /// embedding literal credential values in `docker-compose.yml`.
    /// Not part of the TOML schema; populated programmatically at load time.
    #[serde(skip)]
    pub local_env: HashMap<String, String>,

    /// Personal MCP servers from `.aibox-local.toml [mcp.servers]` — tracked
    /// separately so they are never committed to git (same principle as
    /// `local_env` / `.aibox-local.env`). Not part of the TOML schema;
    /// populated programmatically at load time.
    #[serde(skip)]
    pub local_mcp_servers: Vec<ExtraMcpServer>,
}

// ---------------------------------------------------------------------------
// Test helper
// ---------------------------------------------------------------------------

/// Create a `AiboxConfig` for testing with sensible defaults.
/// Only available in test builds to reduce boilerplate across test modules.
#[cfg(test)]
pub fn test_config() -> AiboxConfig {
    let mut config = AiboxConfig {
        api_version: default_api_version(),
        kind: default_kind(),
        metadata: MetadataSection {
            name: "test-proj".to_string(),
        },
        aibox: AiboxSection {
            config_schema: default_config_schema(),
            project_name: "test-proj".to_string(),
            version: "0.9.0".to_string(),
            base: BaseImage::Debian,
            profile: AiboxProfile::HumanDev,
        },
        image: ImageSection {
            version: "0.9.0".to_string(),
            base: BaseImage::Debian,
        },
        container: ContainerSection {
            name: "test-proj".to_string(),
            hostname: "test-proj".to_string(),
            user: "root".to_string(),
            post_create_command: None,
            keepalive: false,
            lifecycle: ContainerLifecycleSection::default(),
            environment: HashMap::new(),
            extra_volumes: vec![],
            resource_thresholds: ResourceThresholdsSection::default(),
            image: ImageSection {
                version: "0.9.0".to_string(),
                base: BaseImage::Debian,
            },
            paths: ContainerPathsSection::default(),
            audio: AudioSection::default(),
        },
        context: ContextSection::default(),
        ai: AiSection::default(),
        addons: AddonsSection::default(),
        skills: SkillsSection::default(),
        processkit: ProcessKitSection::default(),
        agents: AgentsSection::default(),
        customization: CustomizationSection::default(),
        audio: AudioSection::default(),
        latex: LatexSection::default(),
        integrations: IntegrationsSection::default(),
        apply: ApplySection::default(),
        process: None,
        mcp: McpSection::default(),
        security: SecuritySection::default(),
        local_env: HashMap::new(),
        local_mcp_servers: vec![],
    };
    config.resolve_ai_provider_addons();
    // Resolve session name from project_name (mirrors what migrate_legacy_sections does).
    config.sync_grouped_sections();
    config
}

#[cfg(test)]
mod tests {
    use super::*;

    // -- test_config helper -------------------------------------------------

    #[test]
    fn test_config_validates() {
        let config = test_config();
        config.validate().expect("test_config should be valid");
    }
}
