//! The AI harnesses aibox knows.

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [ai] section
// ---------------------------------------------------------------------------

/// AI tool providers supported in aibox containers.
///
/// MCP-capable providers (have a built-in MCP client and a project-level
/// config file aibox can write to):
/// - `Claude` — `.mcp.json` at project root
/// - `Cursor` — `.cursor/mcp.json` at project root (host-side IDE only)
/// - `Gemini` — `.gemini/settings.json` (Gemini CLI)
/// - `OpenAI` — `.codex/config.toml` (OpenAI Codex CLI, binary: `codex`)
/// - `Continue` — `.continue/mcpServers/<name>.json` (Continue CLI, binary: `cn`)
/// - `Copilot` — `.mcp.json` at project root (GitHub Copilot CLI, binary: `copilot`)
///
/// Special MCP routing:
/// - `Mistral` — has MCP client capability via Python SDK and Le Chat,
///   but no local file-based config. aibox writes `.mcp.json` (the
///   Claude shape) when Mistral is selected so a custom Mistral
///   SDK-based CLI tool can read MCP server registrations from there.
///
/// Non-MCP providers (no built-in MCP client; aibox cannot register
/// processkit MCP servers; sync emits a warning):
/// - `Aider` — no native MCP client. Third-party experimental bridges
///   exist but are not yet stable.
///
/// Note: `Cursor` is a host-side IDE extension only — it has no container
/// An AI agent harness — the CLI tool installed in the container.
///
/// Cursor is a host-side IDE extension with MCP registration but no container
/// CLI binary and no in-container persistence directory. All other harnesses
/// have a corresponding `ai-<name>` addon that installs their CLI in the image.
///
/// The deserializer still accepts a few older config spellings so existing
/// aibox.toml files can be read and normalized by `aibox apply`.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Hash, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum AiHarness {
    Claude,
    Aider,
    Gemini,
    Cursor,
    Continue,
    Copilot,
    /// OpenAI Codex CLI.
    #[serde(rename = "codex", alias = "openai")]
    #[clap(name = "codex", alias = "openai")]
    Codex,
    /// Open-source multi-provider harness (Go-based).
    #[serde(rename = "opencode")]
    #[clap(name = "opencode")]
    OpenCode,
    /// Nous Research autonomous agent.
    Hermes,
    /// Tau educational multi-provider coding agent.
    Tau,
    /// Mistral has no CLI harness; retained only so old config can be parsed.
    #[serde(rename = "mistral")]
    #[clap(skip)]
    Mistral,
}

impl std::fmt::Display for AiHarness {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            AiHarness::Claude => write!(f, "claude"),
            AiHarness::Codex => write!(f, "codex"),
            AiHarness::Gemini => write!(f, "gemini"),
            AiHarness::Aider => write!(f, "aider"),
            AiHarness::Continue => write!(f, "continue"),
            AiHarness::Cursor => write!(f, "cursor"),
            AiHarness::Copilot => write!(f, "copilot"),
            AiHarness::OpenCode => write!(f, "opencode"),
            AiHarness::Hermes => write!(f, "hermes"),
            AiHarness::Tau => write!(f, "tau"),
            AiHarness::Mistral => write!(f, "mistral"),
        }
    }
}

impl AiHarness {
    /// Returns the actual CLI binary name for this harness.
    pub fn binary_name(&self) -> &'static str {
        match self {
            AiHarness::Claude => "claude",
            AiHarness::Codex => "codex",
            AiHarness::Gemini => "gemini",
            AiHarness::Aider => "aider",
            AiHarness::Continue => "cn",
            AiHarness::Cursor => "cursor",
            AiHarness::Copilot => "copilot",
            AiHarness::OpenCode => "opencode",
            AiHarness::Hermes => "hermes",
            AiHarness::Tau => "tau",
            AiHarness::Mistral => "mistral",
        }
    }

    /// Human-friendly display name, e.g. "Claude Code (claude)".
    pub fn display_name(&self) -> &'static str {
        match self {
            AiHarness::Claude => "Claude Code (claude)",
            AiHarness::Codex => "OpenAI Codex (codex)",
            AiHarness::Gemini => "Gemini CLI (gemini)",
            AiHarness::Aider => "Aider (aider)",
            AiHarness::Continue => "Continue (continue)",
            AiHarness::Cursor => "Cursor (cursor)",
            AiHarness::Copilot => "GitHub Copilot (copilot)",
            AiHarness::OpenCode => "OpenCode (opencode)",
            AiHarness::Hermes => "Hermes (hermes)",
            AiHarness::Tau => "Tau (tau)",
            AiHarness::Mistral => "Mistral (mistral, legacy)",
        }
    }

    /// Addon name for this harness (e.g. "ai-claude").
    ///
    /// Host-only or legacy SDK entries return an empty string because they
    /// have no in-container CLI addon.
    pub fn addon_name(&self) -> String {
        match self {
            AiHarness::Cursor | AiHarness::Mistral => String::new(),
            _ => format!("ai-{}", self),
        }
    }

    pub fn from_addon_name(name: &str) -> Option<Self> {
        Self::all()
            .iter()
            .find(|harness| harness.addon_name() == name)
            .cloned()
    }

    /// Config directory mounted into the container (e.g. ".claude").
    pub fn config_dir(&self) -> Option<&'static str> {
        match self {
            AiHarness::Claude => Some(".claude"),
            AiHarness::Codex => Some(".codex"),
            AiHarness::Gemini => Some(".gemini"),
            AiHarness::Aider => Some(".aider"),
            AiHarness::Continue => Some(".continue"),
            AiHarness::Cursor => Some(".cursor"),
            AiHarness::Copilot => Some(".copilot"),
            AiHarness::OpenCode => Some(".opencode"),
            AiHarness::Hermes => Some(".hermes"),
            AiHarness::Tau => Some(".tau"),
            AiHarness::Mistral => None,
        }
    }

    /// Whether this is a real harness (vs legacy placeholder).
    pub fn is_active(&self) -> bool {
        !matches!(self, AiHarness::Mistral)
    }

    /// Returns all active harness variants (excluding legacy).
    pub fn all() -> &'static [AiHarness] {
        &[
            AiHarness::Claude,
            AiHarness::Codex,
            AiHarness::Gemini,
            AiHarness::Aider,
            AiHarness::Continue,
            AiHarness::Cursor,
            AiHarness::Copilot,
            AiHarness::OpenCode,
            AiHarness::Hermes,
            AiHarness::Tau,
        ]
    }
}

/// Backward-compatible alias — all existing code that references `AiProvider`
/// continues to compile. The `OpenAI` variant maps to `AiHarness::Codex` via
/// serde alias. New code should use `AiHarness` directly.
pub type AiProvider = AiHarness;

pub(super) fn default_ai_harnesses() -> Vec<AiHarness> {
    vec![AiHarness::Claude]
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::model::AiboxConfig;
    use crate::config::test_support::parse_toml;

    // -- AI providers -------------------------------------------------------

    #[test]
    fn ai_provider_display() {
        assert_eq!(format!("{}", AiProvider::Claude), "claude");
        assert_eq!(format!("{}", AiProvider::Aider), "aider");
        assert_eq!(format!("{}", AiProvider::Gemini), "gemini");
        assert_eq!(format!("{}", AiProvider::Mistral), "mistral");
        assert_eq!(format!("{}", AiProvider::Codex), "codex");
        assert_eq!(format!("{}", AiProvider::Continue), "continue");
        assert_eq!(format!("{}", AiProvider::Copilot), "copilot");
    }

    #[test]
    fn ai_provider_binary_name() {
        // Most providers: binary name matches display name.
        assert_eq!(AiProvider::Claude.binary_name(), "claude");
        assert_eq!(AiProvider::Aider.binary_name(), "aider");
        assert_eq!(AiProvider::Copilot.binary_name(), "copilot");
        // Continue is the exception: display = "continue", binary = "cn".
        assert_eq!(AiProvider::Continue.binary_name(), "cn");
        // Codex: both display and binary are "codex".
        assert_eq!(AiProvider::Codex.binary_name(), "codex");
    }

    #[test]
    fn parse_all_ai_providers() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[ai]
harnesses = ["claude", "aider", "gemini", "mistral"]
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.ai.harnesses.len(), 4);
        assert_eq!(config.ai.harnesses[3], AiProvider::Mistral);
    }

    #[test]
    fn parse_new_ai_providers() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[ai]
providers = ["openai", "copilot", "continue"]
"#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert_eq!(config.ai.harnesses.len(), 3);
        assert_eq!(config.ai.harnesses[0], AiProvider::Codex);
        assert_eq!(config.ai.harnesses[1], AiProvider::Copilot);
        assert_eq!(config.ai.harnesses[2], AiProvider::Continue);
        assert!(config.addons.has_addon("ai-codex"));
        assert!(config.addons.has_addon("ai-copilot"));
        assert!(config.addons.has_addon("ai-continue"));
    }

    #[test]
    fn parse_empty_ai_providers() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[ai]
harnesses = []
"#;
        let config = parse_toml(toml).unwrap();
        assert!(config.ai.harnesses.is_empty());
    }
}
