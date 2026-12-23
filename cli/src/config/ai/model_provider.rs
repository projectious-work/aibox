//! The model providers aibox knows.

use serde::Deserialize;
use serde::Serialize;

/// An AI model provider — the organization whose API credentials may be needed.
/// Declaring a provider is optional; it hints which API key/base URL env vars are available.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Hash, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum AiModelProvider {
    Anthropic,
    #[serde(rename = "openai")]
    #[clap(name = "openai")]
    OpenAI,
    Google,
    Mistral,
}

impl std::fmt::Display for AiModelProvider {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            AiModelProvider::Anthropic => write!(f, "anthropic"),
            AiModelProvider::OpenAI => write!(f, "openai"),
            AiModelProvider::Google => write!(f, "google"),
            AiModelProvider::Mistral => write!(f, "mistral"),
        }
    }
}

#[allow(dead_code)]
impl AiModelProvider {
    /// The environment variable name for this provider's API key.
    pub fn api_key_env(&self) -> &'static str {
        match self {
            AiModelProvider::Anthropic => "ANTHROPIC_API_KEY",
            AiModelProvider::OpenAI => "OPENAI_API_KEY",
            AiModelProvider::Google => "GEMINI_API_KEY",
            AiModelProvider::Mistral => "MISTRAL_API_KEY",
        }
    }

    /// The environment variable name for this provider's endpoint/base URL.
    pub fn endpoint_env(&self) -> &'static str {
        match self {
            AiModelProvider::Anthropic => "ANTHROPIC_BASE_URL",
            AiModelProvider::OpenAI => "OPENAI_BASE_URL",
            AiModelProvider::Google => "GEMINI_BASE_URL",
            AiModelProvider::Mistral => "MISTRAL_BASE_URL",
        }
    }

    /// Human-friendly display name.
    pub fn display_name(&self) -> &'static str {
        match self {
            AiModelProvider::Anthropic => "Anthropic (anthropic)",
            AiModelProvider::OpenAI => "OpenAI (openai)",
            AiModelProvider::Google => "Google (google)",
            AiModelProvider::Mistral => "Mistral (mistral)",
        }
    }

    /// Returns all model provider variants.
    pub fn all() -> &'static [AiModelProvider] {
        &[
            AiModelProvider::Anthropic,
            AiModelProvider::OpenAI,
            AiModelProvider::Google,
            AiModelProvider::Mistral,
        ]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ai_model_provider_env_metadata() {
        assert_eq!(
            AiModelProvider::Anthropic.api_key_env(),
            "ANTHROPIC_API_KEY"
        );
        assert_eq!(
            AiModelProvider::Anthropic.endpoint_env(),
            "ANTHROPIC_BASE_URL"
        );

        assert_eq!(AiModelProvider::OpenAI.api_key_env(), "OPENAI_API_KEY");
        assert_eq!(AiModelProvider::OpenAI.endpoint_env(), "OPENAI_BASE_URL");

        assert_eq!(AiModelProvider::Google.api_key_env(), "GEMINI_API_KEY");
        assert_eq!(AiModelProvider::Google.endpoint_env(), "GEMINI_BASE_URL");

        assert_eq!(AiModelProvider::Mistral.api_key_env(), "MISTRAL_API_KEY");
        assert_eq!(AiModelProvider::Mistral.endpoint_env(), "MISTRAL_BASE_URL");
    }
}
