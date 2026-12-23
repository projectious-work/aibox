//! The [agents] section.

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [agents] section — canonical AGENTS.md + provider pointer files
// ---------------------------------------------------------------------------

/// How aibox scaffolds provider-specific agent entry files (e.g.
/// `CLAUDE.md`) when both `AGENTS.md` and a provider file exist.
///
/// - `Pointer` (default): provider files are thin pointers that say
///   "see `AGENTS.md`". Canonical instructions live exclusively in
///   `AGENTS.md`. This is the recommended mode and matches the
///   `agents.md` ecosystem convention.
/// - `Full`: provider files contain the rich, provider-flavoured
///   content. Use only when a project genuinely needs different
///   instructions per harness.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum AgentsProviderMode {
    #[default]
    Pointer,
    Full,
}

/// `[agents]` section — controls how aibox scaffolds the canonical
/// agent entry file (`AGENTS.md`) and the provider-specific pointer
/// files (`CLAUDE.md`, future `CODEX.md`, …).
///
/// The principle is provider neutrality: every agent harness reads the
/// same `AGENTS.md` so projects don't have to keep N versions of the
/// same instructions in sync. Provider files exist only to satisfy the
/// auto-load convention of specific harnesses (Claude Code auto-loads
/// `CLAUDE.md` at startup, etc.).
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct AgentsSection {
    /// Filename of the canonical agent entry document. Almost no one
    /// should override this — the default `AGENTS.md` matches the
    /// growing ecosystem convention at <https://agents.md/>.
    #[serde(default = "default_agents_canonical")]
    pub canonical: String,

    /// How provider-specific files are scaffolded. See [`AgentsProviderMode`].
    #[serde(default)]
    pub provider_mode: AgentsProviderMode,
}

fn default_agents_canonical() -> String {
    crate::processkit_vocab::AGENTS_FILENAME.to_string()
}

impl Default for AgentsSection {
    fn default() -> Self {
        Self {
            canonical: default_agents_canonical(),
            provider_mode: AgentsProviderMode::default(),
        }
    }
}
