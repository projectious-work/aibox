//! The model provider status checks of the status bar.

use crate::config::tmux::flags::bool_false;
use crate::config::tmux::flags::bool_true;
use serde::Deserialize;
use serde::Serialize;

fn default_model_provider_status_cache_ttl_seconds() -> u32 {
    300
}

fn default_model_provider_status_timeout_seconds() -> u32 {
    3
}

fn default_model_provider_status_checks() -> Vec<String> {
    vec![
        "overall".to_string(),
        "models".to_string(),
        "harness".to_string(),
    ]
}

fn default_quota_window() -> String {
    "tokens".to_string()
}

/// CLI binary names whose running processes count as agents for a given
/// provider. Used by Phase 1 of the model-provider status segment to render
/// per-provider agent counts (`ANT ×2` etc.).
pub fn default_agent_binaries_for(provider: &str) -> Vec<String> {
    let s = |v: &[&str]| v.iter().map(|x| (*x).to_string()).collect();
    match provider {
        "anthropic" => s(&["claude"]),
        "openai" => s(&["codex"]),
        "google" => s(&["gemini"]),
        "mistral" => s(&["mistral"]),
        "deepseek" => s(&["deepseek"]),
        "cohere" => s(&["cohere"]),
        "xai" => s(&["grok", "xai"]),
        "microsoft" => s(&["copilot"]),
        _ => Vec::new(),
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusModelProviderStatusProvider {
    pub provider: String,
    pub label: String,
    #[serde(default = "default_model_provider_status_checks")]
    pub checks: Vec<String>,
    #[serde(default)]
    pub status_url: Option<String>,
    #[serde(default)]
    pub overall_components: Vec<String>,
    #[serde(default)]
    pub model_components: Vec<String>,
    #[serde(default)]
    pub harness_components: Vec<String>,

    // ── Phase 1: local agent count ────────────────────────────────────────
    /// Show local agent count (`× N`) read from
    /// `aibox-status --plugin-json`'s `ai_agents_breakdown`. Free + always-on
    /// by default; set false to suppress.
    #[serde(default = "bool_true")]
    pub show_agent_count: bool,

    /// CLI binary names whose running processes count as an agent for this
    /// provider. If left empty, defaults are populated by
    /// `default_agent_binaries_for(provider)`.
    #[serde(default)]
    pub agent_binaries: Vec<String>,

    // ── Phase 2: rate-limit quota polling (opt-in) ────────────────────────
    /// Poll the provider's API to show rate-limit % remaining. Opt-in
    /// because it sends a billable 1-token request every cache_ttl seconds
    /// (≈ $0.03/day per provider at default 300 s polling).
    #[serde(default = "bool_false")]
    pub show_quota: bool,

    /// Which rate-limit dimension to show: "tokens" or "requests". Tokens
    /// is the more useful signal for most providers.
    #[serde(default = "default_quota_window")]
    pub quota_window: String,

    /// Env var holding the API key for quota polling. When unset, falls
    /// back to the provider's standard key env (`ANTHROPIC_API_KEY` etc.).
    #[serde(default)]
    pub quota_api_key_env: Option<String>,

    // ── Phase 3: admin usage rollup (deep opt-in) ─────────────────────────
    /// Show this month's usage / soft cap drawn from the provider's admin
    /// API (Anthropic `/v1/organizations/usage_report/messages`, OpenAI
    /// `/v1/organization/usage/completions`). Requires an admin key with
    /// usage-read scope and the section-level
    /// `admin_usage_enabled = true` ack.
    #[serde(default = "bool_false")]
    pub show_admin_usage: bool,

    /// Env var holding the admin API key. Required when `show_admin_usage`
    /// is true. Defaults to `<PROVIDER>_ADMIN_KEY` if unset.
    #[serde(default)]
    pub admin_api_key_env: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusModelProviderStatusSection {
    #[serde(default = "bool_false")]
    pub enabled: bool,
    #[serde(default = "default_model_provider_status_cache_ttl_seconds")]
    pub cache_ttl_seconds: u32,
    #[serde(default = "default_model_provider_status_timeout_seconds")]
    pub timeout_seconds: u32,
    /// Legacy: emit a ✓ glyph next to healthy providers. Defaults to false
    /// now that the custom PowerKit theme encodes ok/warning/error via the
    /// chevron color. Flip on if you prefer the redundant glyph.
    #[serde(default = "bool_false")]
    pub show_glyph_when_ok: bool,
    /// Preserved for backward compatibility — older configs read `show_ok`.
    /// Treated as equivalent to `show_glyph_when_ok` when present.
    #[serde(default = "bool_false", alias = "show-ok")]
    pub show_ok: bool,
    /// Section-level ack required before any provider's
    /// `show_admin_usage = true` takes effect. Acts as a guard against
    /// accidentally enabling admin-key polling for a billing surface.
    #[serde(default = "bool_false")]
    pub admin_usage_enabled: bool,
    #[serde(default = "default_model_provider_status_providers")]
    pub providers: Vec<TmuxStatusModelProviderStatusProvider>,
}

pub fn default_model_provider_status_providers() -> Vec<TmuxStatusModelProviderStatusProvider> {
    fn provider(
        provider: &str,
        label: &str,
        status_url: Option<&str>,
        checks: &[&str],
        model_components: &[&str],
        harness_components: &[&str],
    ) -> TmuxStatusModelProviderStatusProvider {
        TmuxStatusModelProviderStatusProvider {
            provider: provider.to_string(),
            label: label.to_string(),
            checks: checks.iter().map(|s| (*s).to_string()).collect(),
            status_url: status_url.map(str::to_string),
            overall_components: Vec::new(),
            model_components: model_components.iter().map(|s| (*s).to_string()).collect(),
            harness_components: harness_components
                .iter()
                .map(|s| (*s).to_string())
                .collect(),
            show_agent_count: true,
            agent_binaries: default_agent_binaries_for(provider),
            show_quota: false,
            quota_window: default_quota_window(),
            quota_api_key_env: None,
            show_admin_usage: false,
            admin_api_key_env: None,
        }
    }

    vec![
        provider(
            "openai",
            "OAI",
            Some("https://status.openai.com/api/v2/summary.json"),
            &["overall", "models", "harness"],
            &[
                "Responses",
                "Chat Completions",
                "Embeddings",
                "Realtime",
                "Images",
            ],
            &["CLI", "Codex API", "Codex Web"],
        ),
        provider(
            "anthropic",
            "ANT",
            Some("https://status.claude.com/api/v2/summary.json"),
            &["overall", "models", "harness"],
            &["Claude API"],
            &["Claude Code"],
        ),
        provider(
            "google",
            "GOOG",
            Some("https://status.cloud.google.com/incidents.json"),
            &["overall", "models"],
            &[],
            &[],
        ),
        provider(
            "mistral",
            "MST",
            Some("https://status.mistral.ai/api/v2/summary.json"),
            &["overall", "models"],
            &[],
            &[],
        ),
        provider(
            "deepseek",
            "DS",
            Some("https://status.deepseek.com/api/v2/summary.json"),
            &["overall", "models"],
            &[],
            &[],
        ),
        provider(
            "cohere",
            "COH",
            Some("https://status.cohere.com/api/v2/summary.json"),
            &["overall", "models"],
            &[],
            &[],
        ),
        provider("xai", "XAI", None, &["overall", "models"], &[], &[]),
        provider("alibaba", "QWN", None, &["overall", "models"], &[], &[]),
        provider("aws", "AWS", None, &["overall", "models"], &[], &[]),
        provider("meta", "META", None, &["overall", "models"], &[], &[]),
        provider("microsoft", "MS", None, &["overall", "models"], &[], &[]),
        provider("minimax", "MM", None, &["overall", "models"], &[], &[]),
        provider("moonshot", "KIMI", None, &["overall", "models"], &[], &[]),
        provider("nvidia", "NV", None, &["overall", "models"], &[], &[]),
        provider("xiaomi", "MI", None, &["overall", "models"], &[], &[]),
        provider("zai", "ZAI", None, &["overall", "models"], &[], &[]),
    ]
}

impl Default for TmuxStatusModelProviderStatusSection {
    fn default() -> Self {
        Self {
            enabled: false,
            cache_ttl_seconds: default_model_provider_status_cache_ttl_seconds(),
            timeout_seconds: default_model_provider_status_timeout_seconds(),
            show_glyph_when_ok: false,
            show_ok: false,
            admin_usage_enabled: false,
            providers: default_model_provider_status_providers(),
        }
    }
}
