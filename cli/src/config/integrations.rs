//! The [integrations] section.

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [integrations] section
// ---------------------------------------------------------------------------

/// GitHub HTTPS credential helper mode.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "kebab-case")]
pub enum GithubCredentialHelper {
    /// Configure the helper when the GitHub CLI is part of the generated toolset.
    #[default]
    Auto,
    /// Always configure Git to ask `gh auth git-credential` for GitHub HTTPS remotes.
    Gh,
    /// Do not configure the managed GitHub credential helper.
    None,
}

impl std::fmt::Display for GithubCredentialHelper {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Auto => write!(f, "auto"),
            Self::Gh => write!(f, "gh"),
            Self::None => write!(f, "none"),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
pub struct GithubIntegrationSection {
    #[serde(default)]
    pub credential_helper: GithubCredentialHelper,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
pub struct IntegrationsSection {
    #[serde(default)]
    pub github: GithubIntegrationSection,
}
