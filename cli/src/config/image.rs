//! Project identity, base image and usage profile.

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// Base image
// ---------------------------------------------------------------------------

/// Base image for the aibox container. Currently only Debian is supported;
/// Alpine is planned for later.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum BaseImage {
    #[default]
    Debian,
    // Alpine, // planned
}

impl std::fmt::Display for BaseImage {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            BaseImage::Debian => write!(f, "debian"),
        }
    }
}

// ---------------------------------------------------------------------------
// aibox profile
// ---------------------------------------------------------------------------

/// Container usage profile. `human-dev` remains the default; `headless-runner`
/// is a warning-mode contract used to classify automation-safe addons before
/// a dedicated runner image exists.
#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum AiboxProfile {
    #[default]
    HumanDev,
    HeadlessRunner,
}

impl AiboxProfile {
    pub fn as_str(self) -> &'static str {
        match self {
            AiboxProfile::HumanDev => "human-dev",
            AiboxProfile::HeadlessRunner => "headless-runner",
        }
    }
}

impl std::fmt::Display for AiboxProfile {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

// ---------------------------------------------------------------------------
// [aibox] section
// ---------------------------------------------------------------------------

pub(super) fn default_config_schema() -> String {
    "1.0.0".to_string()
}

pub(super) fn default_image_version() -> String {
    "latest".to_string()
}

pub(super) fn default_api_version() -> String {
    "aibox.projectious.work/v1".to_string()
}

pub(super) fn default_kind() -> String {
    "Workspace".to_string()
}

/// Root metadata for the workspace object.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct MetadataSection {
    #[serde(default, alias = "project_name")]
    pub name: String,
}

/// Published base image selector.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ImageSection {
    #[serde(default = "default_image_version", alias = "release_version")]
    pub version: String,
    #[serde(default)]
    pub base: BaseImage,
}

impl Default for ImageSection {
    fn default() -> Self {
        Self {
            version: default_image_version(),
            base: BaseImage::Debian,
        }
    }
}

/// Top-level [aibox] section.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AiboxSection {
    #[serde(default = "default_config_schema")]
    pub config_schema: String,
    #[serde(default, alias = "name")]
    pub project_name: String,
    #[serde(default = "default_image_version")]
    pub version: String,
    #[serde(default)]
    pub base: BaseImage,
    #[serde(default)]
    pub profile: AiboxProfile,
}

impl Default for AiboxSection {
    fn default() -> Self {
        Self {
            config_schema: default_config_schema(),
            project_name: String::new(),
            version: default_image_version(),
            base: BaseImage::Debian,
            profile: AiboxProfile::HumanDev,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::test_support::minimal_toml;
    use crate::config::test_support::parse_toml;

    // -- Base image ---------------------------------------------------------

    #[test]
    fn base_image_display() {
        assert_eq!(format!("{}", BaseImage::Debian), "debian");
    }

    #[test]
    fn base_image_default_is_debian() {
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(config.aibox.base, BaseImage::Debian);
    }

    #[test]
    fn aibox_profile_display() {
        assert_eq!(format!("{}", AiboxProfile::HumanDev), "human-dev");
        assert_eq!(
            format!("{}", AiboxProfile::HeadlessRunner),
            "headless-runner"
        );
    }
}
