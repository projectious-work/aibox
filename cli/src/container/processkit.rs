//! When processkit is installed and how it is deregistered.

use crate::config::AiboxConfig;
use crate::output;
use std::path::Path;

/// Pure decision: should `cmd_sync` (re-)install processkit content?
///
/// Returns true when the configured version is real (not the `unset`
/// sentinel) AND either there is no lock yet, or the lock disagrees
/// with the config on `(source, version)`. Used by the auto-install
/// path that lets users pin a version after `aibox init` and have
/// `aibox apply` materialize the content (closes the v0.16.0 bug
/// reported in BACK-110).
///
/// As of WS-1 (v0.19.x), `cmd_sync` no longer calls this directly — it
/// goes through [`crate::integrity::decide_sync`], which combines this
/// version-comparison logic with the live install-integrity check.
/// The function is retained for the existing version-comparison unit
/// tests; gated behind `#[cfg(test)]` so it doesn't trip dead-code
/// warnings in release builds.
#[cfg(test)]
fn sync_should_install_processkit(
    config_version: &str,
    config_source: &str,
    lock_pair: Option<(&str, &str)>,
) -> bool {
    if config_version == crate::config::PROCESSKIT_VERSION_UNSET
        || config_version == crate::config::PROCESSKIT_VERSION_LATEST
    {
        return false;
    }
    match lock_pair {
        None => true,
        Some((src, ver)) => src != config_source || ver != config_version,
    }
}

/// Run `install_content_source` for `cmd_sync` and report the result.
///
/// Extracted as a private helper so the `Install` and `Reinstall` arms
/// of `decide_sync` dispatch through identical code (DRY: WS-1 spec).
/// Same warn-and-continue policy as before — a fetch failure is
/// announced but does not abort the rest of sync.
pub(super) fn run_install(cwd: &std::path::Path, config: &AiboxConfig) {
    match crate::content_init::install_content_source(cwd, config) {
        Ok(report) if report.skipped_due_to_unset => {
            // Defensive — decide_sync already gates on version != unset.
        }
        Ok(report) => {
            output::ok(&format!(
                "Installed {} files from processkit {}@{} ({} groups, {} skipped)",
                report.files_installed,
                report.fetched_from,
                report.fetched_version,
                report.groups_touched,
                report.files_skipped,
            ));
        }
        Err(e) => {
            output::warn(&format!(
                "Processkit install failed: {}. Sync will continue without \
                 fresh content; fix the [processkit] section and re-run \
                 `aibox apply` to retry.",
                e
            ));
        }
    }
}

/// Harness-only mode: remove the processkit hooks, MCP servers, permissions
/// and sidecar keys an earlier processkit-mode run registered in harness
/// files. Warn-and-continue, like the registration steps it precedes.
pub(super) fn deregister_processkit_from_harnesses(config: &AiboxConfig, project_root: &Path) {
    let report = crate::processkit_deregistration::deregister_processkit(config, project_root);
    if report.is_empty()
        && report.kept_modified.is_empty()
        && report.kept_unverifiable.is_empty()
        && report.skipped.is_empty()
    {
        return;
    }
    let rel = |path: &Path| {
        path.strip_prefix(project_root)
            .unwrap_or(path)
            .display()
            .to_string()
    };
    if !report.changed.is_empty() {
        output::ok(&format!(
            "Removed processkit registrations from {} harness file(s) (context mode is harness-only)",
            report.changed.len()
        ));
        for path in &report.changed {
            output::info(&format!("  cleaned {}", rel(path)));
        }
        for path in &report.backups {
            output::info(&format!("  backup  {}", rel(path)));
        }
    }
    if let Some(dir) = &report.backup_dir {
        output::ok(&format!(
            "Moved {} aibox-generated processkit file(s) to {}",
            report.moved.len(),
            rel(dir)
        ));
        const LISTED: usize = 10;
        for path in report.moved.iter().take(LISTED) {
            output::info(&format!("  moved   {}", rel(path)));
        }
        if report.moved.len() > LISTED {
            output::info(&format!("  … and {} more", report.moved.len() - LISTED));
        }
    }
    for path in &report.kept_modified {
        output::warn(&format!(
            "Kept {}: processkit file changed since aibox generated it; delete it if it is no longer needed",
            rel(path)
        ));
    }
    for path in &report.kept_unverifiable {
        output::warn(&format!(
            "Kept {}: looks like a processkit file, but no processkit source is left to prove aibox generated it; delete it if it is no longer needed",
            rel(path)
        ));
    }
    if !report.skipped.is_empty() {
        let details = report
            .skipped
            .iter()
            .map(|(path, reason)| format!("{} ({reason})", rel(path)))
            .collect::<Vec<_>>()
            .join("; ");
        output::warn(&format!(
            "processkit cleanup is incomplete for {} file(s), which were left unchanged: {details}. \
             Fix or remove the processkit entries in them by hand, then run `aibox apply` again.",
            report.skipped.len()
        ));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // ── sync_should_install_processkit ──────────────────────────────────────

    #[test]
    fn sync_install_skipped_when_version_is_unset() {
        // The "unset" sentinel always disables the auto-install — even if a
        // stale lock from an earlier real version exists, sync should leave
        // it alone. The user has explicitly opted out by typing "unset".
        assert!(!sync_should_install_processkit(
            crate::config::PROCESSKIT_VERSION_UNSET,
            crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
            None,
        ));
        assert!(!sync_should_install_processkit(
            crate::config::PROCESSKIT_VERSION_UNSET,
            crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
            Some((
                crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION
            )),
        ));
    }

    #[test]
    fn sync_install_runs_when_version_pinned_and_no_lock() {
        // User pinned a real version but no lock exists yet — sync must install.
        assert!(sync_should_install_processkit(
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
            None,
        ));
    }

    #[test]
    fn sync_install_skipped_when_lock_matches_config() {
        // Steady state: the install already ran, lock matches config →
        // sync should NOT re-install. The downstream three-way diff path
        // handles drift detection from here on.
        assert!(!sync_should_install_processkit(
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
            Some((
                crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION
            )),
        ));
    }

    #[test]
    fn sync_install_runs_when_lock_version_stale() {
        // User bumped processkit.version in aibox.toml from v0.5.1 → v0.6.0.
        // Sync must re-install so the new version's content lands.
        assert!(sync_should_install_processkit(
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
            Some((crate::processkit_vocab::PROCESSKIT_GIT_SOURCE, "v0.5.1")),
        ));
    }

    #[test]
    fn sync_install_runs_when_lock_source_changed() {
        // User switched from upstream processkit to a fork (or vice versa).
        // Sync must re-install from the new source even if the version tag
        // happens to match.
        assert!(sync_should_install_processkit(
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "https://github.com/acme/processkit-acme.git",
            Some((
                crate::processkit_vocab::PROCESSKIT_GIT_SOURCE,
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION
            )),
        ));
    }
}
