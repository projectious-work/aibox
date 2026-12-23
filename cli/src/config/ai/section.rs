//! The [ai] section and its accepted spellings.

use crate::config::ai::agents::AgentsSection;
use crate::config::ai::execution::AiExecutionPolicy;
use crate::config::ai::execution::AiHarnessExecutionOverride;
use crate::config::ai::execution::RawAiExecutionSection;
use crate::config::ai::harness::AiHarness;
use crate::config::ai::harness::default_ai_harnesses;
use crate::config::ai::model_provider::AiModelProvider;
use crate::config::mcp::McpSection;
use serde::Deserialize;
use serde::Deserializer;
use serde::Serialize;
use std::collections::HashMap;

/// Per-harness install controls under `[ai.harness.<name>]`.
///
/// `enabled` controls whether the harness participates in generated config.
/// `install` controls whether the corresponding in-container CLI addon is
/// selected. Host-only harnesses such as Cursor can be enabled without install.
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct AiHarnessConfig {
    #[serde(default)]
    pub enabled: Option<bool>,
    #[serde(default)]
    pub install: Option<bool>,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub execution: Option<AiHarnessExecutionOverride>,
}

/// [ai] section — AI harness and model provider configuration.
///
/// New configs select AI harnesses via `[ai.harness.<name>]` tables. The
/// `harnesses` list remains accepted as a legacy/internal effective selector.
/// `model_providers` is optional — declares which model-provider credentials
/// are available (API keys and optional base URLs).
/// Legacy `providers` field is accepted for backward compatibility.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(untagged)]
enum AiHarnessListEntry {
    Legacy(AiHarness),
    Detailed {
        harness: AiHarness,
        #[serde(default, alias = "enable")]
        enabled: Option<bool>,
        #[serde(default)]
        install: Option<bool>,
        #[serde(default)]
        version: Option<String>,
    },
}

/// Raw serde shape for `[ai]`. `harnesses` accepts both the legacy
/// `["codex"]` list and the canonical ordered list of dictionaries.
#[derive(Debug, Clone, Deserialize, Default)]
struct RawAiSection {
    #[serde(default)]
    harnesses: Vec<AiHarnessListEntry>,
    #[serde(default)]
    harness_order: Vec<AiHarness>,
    #[serde(default)]
    model_providers: Vec<AiModelProvider>,
    #[serde(default)]
    execution: RawAiExecutionSection,
    #[serde(default)]
    harness: HashMap<AiHarness, AiHarnessConfig>,
    #[serde(default)]
    providers: Vec<AiHarness>,
    #[serde(default)]
    agents: AgentsSection,
    #[serde(default)]
    mcp: McpSection,
}

#[derive(Debug, Clone, Serialize)]
pub struct AiSection {
    /// Which AI coding tools to install (determines addons, volumes, MCP config).
    /// Serde default is empty; `migrate_legacy()` applies the real default
    /// ([Claude]) when neither harnesses nor providers was explicitly set.
    #[serde(default)]
    pub harnesses: Vec<AiHarness>,

    /// Explicit tmux/layout order for enabled harnesses. The 1st, 2nd, 3rd
    /// harness in layout semantics are resolved from this list; enabled
    /// harnesses omitted here are appended in canonical order.
    #[serde(default)]
    pub harness_order: Vec<AiHarness>,

    /// Which model provider API key/base URL env vars are available (optional hint).
    #[serde(default)]
    pub model_providers: Vec<AiModelProvider>,

    /// Global AI execution policy. Per-harness tables may override individual
    /// axes through `[ai.execution.<name>]`; the legacy
    /// `[ai.harness.<name>.execution]` form remains accepted.
    #[serde(default)]
    pub execution: AiExecutionPolicy,

    /// Per-harness enable/install/version controls. New configs should prefer
    /// this as the user-facing selector.
    #[serde(default)]
    pub harness: HashMap<AiHarness, AiHarnessConfig>,

    /// Legacy field — accepted for backward compatibility during migration.
    /// When present and `harnesses` is empty, auto-migrated to `harnesses`.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub providers: Vec<AiHarness>,

    /// Canonical AGENTS.md and provider-specific pointer behavior. New configs
    /// write this as `[ai.agents]`; legacy top-level `[agents]` is migrated in.
    #[serde(default)]
    pub agents: AgentsSection,

    /// MCP gateway, permissions, and team-shared servers. New configs write
    /// this as `[ai.mcp]`; legacy top-level `[mcp]` is migrated in.
    #[serde(default)]
    pub mcp: McpSection,
}

impl<'de> Deserialize<'de> for AiSection {
    fn deserialize<D>(deserializer: D) -> std::result::Result<Self, D::Error>
    where
        D: Deserializer<'de>,
    {
        let raw = RawAiSection::deserialize(deserializer)?;
        let mut harnesses = Vec::new();
        let mut harness_config = raw.harness;

        for entry in raw.harnesses {
            match entry {
                AiHarnessListEntry::Legacy(harness) => {
                    if !harnesses.contains(&harness) {
                        harnesses.push(harness);
                    }
                }
                AiHarnessListEntry::Detailed {
                    harness,
                    enabled,
                    install,
                    version,
                } => {
                    let enabled = enabled.unwrap_or(false);
                    let install = install.unwrap_or(false);
                    let version = version.filter(|value| !value.is_empty());
                    harness_config.insert(
                        harness.clone(),
                        AiHarnessConfig {
                            enabled: Some(enabled),
                            install: Some(install),
                            version,
                            execution: None,
                        },
                    );
                    if enabled && !harnesses.contains(&harness) {
                        harnesses.push(harness);
                    }
                }
            }
        }

        let execution_policy = raw.execution.global_policy();
        for (harness, execution) in raw.execution.harness {
            harness_config.entry(harness).or_default().execution = Some(execution);
        }

        Ok(Self {
            harnesses,
            harness_order: raw.harness_order,
            model_providers: raw.model_providers,
            execution: execution_policy,
            harness: harness_config,
            providers: raw.providers,
            agents: raw.agents,
            mcp: raw.mcp,
        })
    }
}

impl AiSection {
    /// Migrate legacy `providers` → `harnesses` if needed.
    /// Call after deserialization and before any code reads `harnesses`.
    pub fn migrate_legacy(&mut self) {
        if self.harnesses.is_empty() && !self.providers.is_empty() {
            // Legacy format: move providers → harnesses
            self.harnesses = std::mem::take(&mut self.providers);
        }
        for harness in AiHarness::all() {
            let Some(config) = self.harness.get(harness) else {
                continue;
            };
            match config.enabled {
                Some(true) => {
                    if !self.harnesses.contains(harness) {
                        self.harnesses.push(harness.clone());
                    }
                }
                Some(false) => {
                    self.harnesses.retain(|candidate| candidate != harness);
                }
                None => {
                    if !self.harnesses.contains(harness) && config.has_controls() {
                        self.harnesses.push(harness.clone());
                    }
                }
            }
        }
        self.apply_harness_order();
    }

    pub fn apply_harness_order(&mut self) {
        if self.harnesses.len() <= 1 || self.harness_order.is_empty() {
            return;
        }

        let mut ordered = Vec::with_capacity(self.harnesses.len());
        for harness in &self.harness_order {
            if self.harnesses.contains(harness) && !ordered.contains(harness) {
                ordered.push(harness.clone());
            }
        }
        for harness in AiHarness::all() {
            if self.harnesses.contains(harness) && !ordered.contains(harness) {
                ordered.push(harness.clone());
            }
        }
        self.harnesses = ordered;
    }

    /// The effective harness list (after migration).
    #[allow(dead_code)]
    pub fn effective_harnesses(&self) -> &[AiHarness] {
        if self.harnesses.is_empty() && !self.providers.is_empty() {
            &self.providers
        } else {
            &self.harnesses
        }
    }

    pub fn harness_install_enabled(&self, harness: &AiHarness) -> bool {
        self.harness
            .get(harness)
            .and_then(|config| config.install)
            .unwrap_or(true)
    }

    pub fn harness_version(&self, harness: &AiHarness) -> Option<&str> {
        self.harness
            .get(harness)
            .and_then(|config| config.version.as_deref())
            .filter(|version| !version.is_empty())
    }

    pub fn execution_for_harness(&self, harness: &AiHarness) -> AiExecutionPolicy {
        self.harness
            .get(harness)
            .and_then(|config| config.execution)
            .map(|override_policy| self.execution.with_harness_override(override_policy))
            .unwrap_or(self.execution)
    }
}

impl AiHarnessConfig {
    fn has_controls(&self) -> bool {
        self.install.is_some()
            || self
                .version
                .as_deref()
                .is_some_and(|version| !version.is_empty())
    }
}

impl Default for AiSection {
    fn default() -> Self {
        Self {
            harnesses: default_ai_harnesses(),
            harness_order: Vec::new(),
            model_providers: Vec::new(),
            execution: AiExecutionPolicy::default(),
            harness: HashMap::new(),
            providers: Vec::new(),
            agents: AgentsSection::default(),
            mcp: McpSection::default(),
        }
    }
}

#[cfg(test)]
mod tests {
    use crate::config::ai::harness::AiProvider;
    use crate::config::test_support::minimal_toml;
    use crate::config::test_support::parse_toml;

    #[test]
    fn default_ai_providers_is_claude() {
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(config.ai.harnesses, vec![AiProvider::Claude]);
    }
}
