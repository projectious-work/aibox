//! Which hook scripts and ownership markers aibox registers.

use crate::config::AiboxConfig;
use std::path::Path;

// ---------------------------------------------------------------------------
// Script paths
//
// Each harness invokes hook commands with its own cwd — which is NOT always
// the project root (e.g. Claude Code's cwd is the directory the IDE / CLI
// was launched from). Using a bare relative path like `context/...` breaks
// whenever the harness starts from a subdirectory. We fix that per-harness:
//
// - Claude Code: prefix with `$CLAUDE_PROJECT_DIR` (documented env var).
// - Codex CLI / Cursor: no project-root env var is documented; use
//   `$(git rev-parse --show-toplevel)` which aibox projects always satisfy
//   (init/sync run inside a git repo).
// ---------------------------------------------------------------------------

pub(super) const COMPLIANCE_SCRIPT_REL: &str =
    "context/skills/processkit/skill-gate/scripts/emit_compliance_contract.py";

pub(super) const ROUTE_GUARD_SCRIPT_REL: &str =
    "context/skills/processkit/skill-gate/scripts/check_route_task_called.py";

pub(super) fn claude_cmd(rel: &str) -> String {
    format!(r#"python3 "$CLAUDE_PROJECT_DIR"/{rel}"#)
}

pub(super) fn gitroot_cmd(rel: &str) -> String {
    format!(r#"python3 "$(git rev-parse --show-toplevel)"/{rel}"#)
}

/// Marker key injected into each processkit-managed Claude hook entry so we
/// can identify and replace/remove it on subsequent runs without touching
/// user-added entries.
pub(super) const MANAGED_MARKER: &str = crate::processkit_vocab::PROCESSKIT_HOOK_MANAGED_MARKER;

/// Substring present in any processkit-managed Cursor hook entry's `command`
/// field. Cursor entries use a different merge strategy (command-path marker)
/// because Cursor's hook schema is a flat object without room for extra keys.
pub(super) const CURSOR_MANAGED_MARKER: &str = "processkit/skill-gate/scripts/";

/// Substring used to identify aibox attention hook commands on subsequent
/// syncs.  User hooks are never removed merely because they share an event.
pub(super) const AIBOX_SIGNAL_MANAGED_MARKER: &str = "aibox-agent-signal";

// ---------------------------------------------------------------------------
// Public entry point
// ---------------------------------------------------------------------------

/// Which processkit hooks a writer registers. A processkit hook is only
/// registered when processkit is selected **and** its script is installed
/// in the project: a hook whose command points at a missing script makes
/// the harness report an unknown hook and refuse to run prompts.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) struct ProcesskitHooks {
    /// `emit_compliance_contract.py` (session start, every prompt).
    pub(super) compliance: bool,
    /// `check_route_task_called.py` (pre-tool gate).
    pub(super) route_guard: bool,
}

impl ProcesskitHooks {
    const NONE: Self = Self {
        compliance: false,
        route_guard: false,
    };
    #[cfg(test)]
    pub(super) const ALL: Self = Self {
        compliance: true,
        route_guard: true,
    };

    pub(super) fn for_project(config: &AiboxConfig, project_root: &Path) -> Self {
        if !config.processkit_enabled() {
            return Self::NONE;
        }
        Self {
            compliance: project_root.join(COMPLIANCE_SCRIPT_REL).is_file(),
            route_guard: project_root.join(ROUTE_GUARD_SCRIPT_REL).is_file(),
        }
    }

    pub(super) fn registers(self, script_rel: &str) -> bool {
        match script_rel {
            COMPLIANCE_SCRIPT_REL => self.compliance,
            ROUTE_GUARD_SCRIPT_REL => self.route_guard,
            _ => false,
        }
    }

    pub(super) fn any(self) -> bool {
        self.compliance || self.route_guard
    }

    /// Scripts that processkit mode expects but the project lacks.
    pub(super) fn missing_scripts(self) -> Vec<&'static str> {
        let mut missing = Vec::new();
        if !self.compliance {
            missing.push(COMPLIANCE_SCRIPT_REL);
        }
        if !self.route_guard {
            missing.push(ROUTE_GUARD_SCRIPT_REL);
        }
        missing
    }
}
