//! What apply may change without asking: [apply] and [security].

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [apply] section — knobs that govern `aibox apply` cleanup behaviour
// ---------------------------------------------------------------------------

/// `[apply]` section. Controls how aggressive `aibox apply` is when it
/// detects state on the host that no longer matches the config (e.g. an AI
/// harness that was previously enabled and is now disabled).
///
/// Defaults are conservative — when a harness is removed, aibox retains its
/// state and reports the available preserve-or-purge disposition. Set
/// `preserve_disabled_harness_state = true` to record the preserve decision,
/// or `purge_disabled_harness_state = true` to remove the state explicitly.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
pub struct ApplySection {
    /// When true, `aibox apply` hard-deletes per-harness state directories
    /// and MCP registration files for any harness that is no longer listed
    /// in `[ai].harnesses`. Defaults to false.
    #[serde(default)]
    pub purge_disabled_harness_state: bool,
    /// Persist the owner's decision to retain state for disabled AI harnesses.
    /// Defaults to false, which keeps the state and emits a one-time
    /// disposition reminder without creating a Migration entity.
    #[serde(default)]
    pub preserve_disabled_harness_state: bool,
}

// ---------------------------------------------------------------------------
// [security] section
// ---------------------------------------------------------------------------

/// `[security]` section of `aibox.toml`.
///
/// Controls explicit consent for security-sensitive runtime options.
///
/// ```toml
/// [security]
/// acknowledge_seccomp_unconfined = true
/// ```
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
pub struct SecuritySection {
    /// Set to `true` to acknowledge that `seccomp=unconfined` is intentionally
    /// in use for Codex bubblewrap sandboxing.  Defaults to `false`.
    ///
    /// When `false` and the generated `docker-compose.yml` would emit
    /// `seccomp=unconfined`, `aibox apply` errors with a remediation pointer.
    #[serde(default)]
    pub acknowledge_seccomp_unconfined: bool,
}
