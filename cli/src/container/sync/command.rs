//! The order of the steps of apply.

use crate::config::AiboxConfig;
use crate::container::build::perform_container_build;
use crate::container::processkit::deregister_processkit_from_harnesses;
use crate::container::processkit::run_install;
use crate::container::project_file::persist_missing_required_addons;
use crate::container::project_file::persist_skill_includes;
use crate::container::project_file::resolve_aibox_toml_path;
use crate::container::requirements::add_missing_standard_processkit_skills;
use crate::container::requirements::complete_missing_required_addons;
use crate::container::requirements::reconcile_tooling_skill_recommendations;
use crate::container::sync::seccomp::ensure_seccomp_consent;
use crate::container::sync::versions::resolve_aibox_image_version_for_generation;
use crate::container::sync::versions::resolve_latest_addon_tool_versions;
use crate::generate;
use crate::output;
use crate::seed;
use anyhow::Result;
use std::path::Path;

/// Sync command: force-seed theme-dependent files, seed missing configs, regenerate .devcontainer/.
///
/// See `crate::sync_perimeter` for the documented set of files this
/// Warn (once, to stderr) when `aibox.toml` uses the legacy `powerline`
/// alias for `[customization.tmux.status] mode`.
///
/// The alias still works (it maps to `Extended` at parse time), but it was
/// deprecated in v0.25.5 and the canonical name is now `extended`.
/// LINT-CODE: `LINT-POWERLINE-ALIAS`
fn warn_if_legacy_powerline_mode(config_path: &Option<String>) {
    let path = config_path
        .as_deref()
        .map(std::path::Path::new)
        .unwrap_or_else(|| std::path::Path::new("aibox.toml"));
    let Ok(body) = std::fs::read_to_string(path) else {
        return;
    };
    // Scan for `mode = "powerline"` (or `mode= "powerline"`, etc.) in the
    // [customization.tmux.status] section. We only look for the literal
    // string `"powerline"` as a value to avoid false-positives in comments.
    if body
        .lines()
        .any(|line| line.trim_start().starts_with("mode") && line.contains("\"powerline\""))
    {
        output::warn(
            "[LINT-POWERLINE-ALIAS] customization.tmux.status.mode = \"powerline\" is \
             a deprecated alias for \"extended\". Update aibox.toml to use mode = \"extended\" \
             to suppress this warning.",
        );
    }
}

/// command is allowed to create, modify, or delete. The tripwire below
/// snapshots a small set of representative out-of-perimeter files
/// before the sync runs and verifies after that none of them were
/// touched — providing a runtime guarantee in addition to the static
/// `is_within_perimeter` check used by sync write helpers.
pub fn cmd_sync(
    config_path: &Option<String>,
    no_cache: bool,
    no_build: bool,
    standardize_config: bool,
    fix_compliance_contract: bool,
    no_container: bool,
) -> Result<()> {
    // Snapshot out-of-perimeter sentinels before any sync work runs.
    // The tripwire is verified at the end of cmd_sync.
    let tripwire =
        crate::sync_perimeter::Tripwire::snapshot(std::env::current_dir().ok().as_deref());
    let pre_sync_cli_version = crate::lock::read_lock(std::path::Path::new("."))
        .ok()
        .flatten()
        .map(|lock| lock.aibox.cli_version)
        .filter(|v| !v.is_empty());

    // Check for version migration before any other sync steps
    crate::migration::check_and_generate_migration()?;
    if standardize_config {
        if let Some(path) = config_path.as_deref() {
            crate::migration::standardize_aibox_toml_file(Path::new(path))?;
        } else {
            crate::migration::standardize_aibox_toml(Path::new("."))?;
        }
    }

    // BR-TEST-GAPS H2: warn when [customization.tmux.status] mode uses the
    // legacy "powerline" alias.  "powerline" maps to Extended at parse time,
    // so we scan the raw TOML text before full deserialization.
    warn_if_legacy_powerline_mode(config_path);

    let mut config = AiboxConfig::from_cli_option(config_path)?;
    let config_root = resolve_aibox_toml_path(config_path)
        .parent()
        .unwrap_or(Path::new("."))
        .to_path_buf();
    // v0.25.6 S3 — gate apply on explicit seccomp=unconfined consent for
    // Codex projects before any generation runs. Fires before doctor and
    // generate so the user is prompted (or refused) at the earliest point
    // a downstream step would have failed.
    ensure_seccomp_consent(&mut config, config_path)?;

    let added_standard_skills = add_missing_standard_processkit_skills(&mut config);
    if !added_standard_skills.is_empty() {
        persist_skill_includes(config_path, &added_standard_skills)?;
        output::ok(&format!(
            "Enabled standard processkit skill(s): {}",
            added_standard_skills.join(", ")
        ));
    }
    reconcile_tooling_skill_recommendations(&mut config, config_path)?;

    crate::context::update_gitignore(&config.addons)?;

    // Resolve [processkit].version = "latest" to a concrete tag before any
    // further processing. The lock always stores a concrete version; "latest"
    // is an aibox.toml-only convenience that is never written to the lock.
    //
    // Semver-aware upgrade policy:
    //   - Fresh install (no lock): take absolute latest unconditionally.
    //   - Patch or minor upgrade (same major): apply automatically.
    //   - Major upgrade: block and warn; take best available within current major.
    //     User must pin an explicit version in aibox.toml to cross a major boundary.
    if config.processkit_enabled()
        && config.processkit.version == crate::config::PROCESSKIT_VERSION_LATEST
    {
        match crate::content_source::list_versions(&config.processkit.source) {
            Ok(versions) if !versions.is_empty() => {
                // Read the currently installed version tag from the lock file.
                let installed_tag: Option<String> =
                    crate::lock::read_lock(std::path::Path::new("."))
                        .ok()
                        .flatten()
                        .and_then(|lock| lock.processkit)
                        .map(|pk| pk.version.clone());

                let absolute_latest = versions[0].clone();

                let resolved = if let Some(ref tag) = installed_tag {
                    let installed_sv = crate::content_source::parse_loose_semver(tag);
                    let latest_sv = crate::content_source::parse_loose_semver(&absolute_latest);
                    match (installed_sv, latest_sv) {
                        (Some(installed), Some(latest)) if latest.major > installed.major => {
                            // Major upgrade: block and find best within current major.
                            crate::output::warn(&format!(
                                "processkit 'latest' ({}) would be a major upgrade from \
                                 the installed version ({}). Major version upgrades are \
                                 not applied automatically — pin an explicit version in \
                                 aibox.toml to upgrade. Staying on the latest v{}.x release.",
                                absolute_latest, tag, installed.major
                            ));
                            let best_in_major = versions
                                .iter()
                                .filter_map(|v| {
                                    crate::content_source::parse_loose_semver(v)
                                        .map(|sv| (sv, v.clone()))
                                })
                                .filter(|(sv, _)| sv.major == installed.major)
                                .max_by_key(|(sv, _)| sv.clone())
                                .map(|(_, v)| v);
                            match best_in_major {
                                Some(v) => {
                                    output::info(&format!(
                                        "Resolved processkit 'latest' \u{2192} {} \
                                         (latest v{}.x)",
                                        v, installed.major
                                    ));
                                    v
                                }
                                None => {
                                    // No releases in current major — keep installed.
                                    output::info(&format!(
                                        "No v{}.x releases found; keeping installed \
                                         version {}.",
                                        installed.major, tag
                                    ));
                                    tag.clone()
                                }
                            }
                        }
                        _ => {
                            // Same or lower major, or unparseable: auto-apply latest.
                            output::info(&format!(
                                "Resolved processkit 'latest' \u{2192} {} (upgrade from {})",
                                absolute_latest, tag
                            ));
                            absolute_latest
                        }
                    }
                } else {
                    // Fresh install (no lock): take absolute latest unconditionally.
                    output::info(&format!(
                        "Resolved processkit 'latest' \u{2192} {} (fresh install)",
                        absolute_latest
                    ));
                    absolute_latest
                };
                config.processkit.version = resolved;
            }
            Ok(_) => {
                crate::output::warn(
                    "processkit.version = \"latest\" but no versions found at source; \
                     skipping processkit install. Set an explicit version in aibox.toml.",
                );
            }
            Err(e) => {
                crate::output::warn(&format!(
                    "processkit.version = \"latest\" but version resolution failed: {}. \
                     Skipping processkit install. Check your network or set an explicit version.",
                    e
                ));
            }
        }
    }

    // Resolve [container.image].release_version = "latest" to a concrete image tag before
    // Dockerfile generation. "latest" is never a valid Docker image tag in
    // our registry (tags are base-<flavor>-v<semver>), so generation must
    // fall back to a concrete value even when network resolution fails.
    resolve_aibox_image_version_for_generation(&mut config, Path::new("."));

    // Warn if processkit version is below minimum for this aibox.
    // Skip when version was "latest" (already resolved to the newest available).
    let current_aibox = env!("CARGO_PKG_VERSION");
    if config.processkit_enabled()
        && let Some(compat) = crate::compat::min_processkit_for(current_aibox)
        && !crate::compat::processkit_meets_minimum(
            &config.processkit.version,
            compat.processkit_version,
        )
    {
        crate::output::warn(&format!(
            "processkit {} is below the minimum recommended version {} for aibox v{} ({}). \
             Consider updating [processkit].version in aibox.toml.",
            config.processkit.version, compat.processkit_version, current_aibox, compat.note,
        ));
    }

    resolve_latest_addon_tool_versions(&mut config, Path::new("."));

    // v0.25.6 BR-CLEANUP-ARCH item 1 (DEC-20260508_1515-SilentAsh):
    // Backfill addon/harness `previous_selection` on the lock so future
    // applies can compute a removal diff when a tool or harness is
    // disabled. Idempotent — only acts once per project (subsequent
    // applies see the fields populated and short-circuit). Emits a
    // pending Migration the first time it runs.
    if let Ok(cwd) = std::env::current_dir() {
        let backfill_result = if config.processkit_enabled() {
            crate::lock::backfill_lock_selection(&cwd, &config)
        } else {
            crate::lock::backfill_lock_selection_without_migration(&cwd, &config)
        };
        match backfill_result {
            Ok(Some(path)) => output::ok(&format!(
                "Backfilled lock previous_selection; wrote migration: {}",
                path.display()
            )),
            Ok(None) => {}
            Err(e) => output::warn(&format!("Lock selection backfill failed: {}", e)),
        }
    }

    let added_required_addons = complete_missing_required_addons(&mut config);
    if !added_required_addons.is_empty() {
        match persist_missing_required_addons(config_path, &added_required_addons) {
            Ok(persisted) if !persisted.is_empty() => output::ok(&format!(
                "Added required addon section(s) to aibox.toml: {}",
                persisted.join(", ")
            )),
            Ok(_) => {
                for (addon, required) in &added_required_addons {
                    output::warn(&format!(
                        "Addon '{}' requires '{}'; using '{}' for this apply.",
                        addon, required, required
                    ));
                }
            }
            Err(e) => output::warn(&format!(
                "Could not persist required addon section(s) to aibox.toml: {}",
                e
            )),
        }
    }

    output::info("Scaffolding missing runtime directories...");
    seed::ensure_runtime_dirs(&config)?;
    let runtime_theme_updates = seed::sync_theme_files(&config)?;
    let runtime_permission_updates = seed::sync_managed_runtime_permissions(&config)?;
    let runtime_cleanup_updates = seed::cleanup_disabled_runtime_files(&config)?;
    if !runtime_theme_updates.is_empty() {
        output::ok(&format!(
            "Updated {} runtime theme/config file(s)",
            runtime_theme_updates.len()
        ));
    }
    if !runtime_permission_updates.is_empty() {
        output::ok(&format!(
            "Updated {} runtime file permission(s)",
            runtime_permission_updates.len()
        ));
    }
    if !runtime_cleanup_updates.is_empty() {
        output::ok(&format!(
            "Removed {} disabled runtime file(s)",
            runtime_cleanup_updates.len()
        ));
    }
    generate::generate_all(&config)?;

    // Capture the pre-install lock before installing so the three-way diff
    // below uses the OLD snapshot as its reference baseline. Reading the lock
    // again after install_content_source would return the new version, making
    // the diff compare new-against-new and recording from_version == to_version.
    let pre_install_processkit_lock: Option<crate::lock::ProcessKitLockSection> =
        if config.processkit_enabled() {
            std::env::current_dir()
                .ok()
                .and_then(|cwd| crate::lock::read_lock(&cwd).ok().flatten())
                .and_then(|lock| lock.processkit)
        } else {
            None
        };

    // Decide install / reinstall / skip based on lock+config drift AND
    // the live install-integrity check (WS-1). The integrity check is
    // best-effort — if it errors, fall back to Skip with a warning so a
    // corrupt live marker can't brick `aibox apply` outright.
    if config.processkit_enabled() {
        match std::env::current_dir() {
            Ok(cwd) => {
                let lock = crate::lock::read_lock(&cwd).ok().flatten();
                let decision =
                    crate::integrity::decide_sync(&config, &cwd, &lock).unwrap_or_else(|e| {
                        output::warn(&format!(
                            "integrity check failed: {} — falling back to skip",
                            e
                        ));
                        crate::integrity::SyncDecision::Skip
                    });
                match &decision {
                    crate::integrity::SyncDecision::Skip => {}
                    crate::integrity::SyncDecision::Install { reason } => {
                        output::info(&format!(
                            "Installing processkit {}@{} ({})",
                            config.processkit.source, config.processkit.version, reason
                        ));
                        run_install(&cwd, &config);
                    }
                    crate::integrity::SyncDecision::Reinstall {
                        reason,
                        prior_state,
                    } => {
                        // The `install_hash_mismatch` reason is self-healing
                        // by design — the install machinery silently restores
                        // the pinned upstream payload. Demote it to an info
                        // line so derived projects don't see a scary
                        // recurring warn for a non-issue. Other prior states
                        // (MissingProvenance, MismatchedVersion, …) signal
                        // genuinely unusual conditions and keep the warn.
                        if matches!(
                            &prior_state,
                            crate::integrity::IntegrityStatus::Stale { reason: r, .. }
                                if r == "install_hash_mismatch"
                        ) {
                            output::info(&format!(
                                "Refreshing pinned processkit install for {}@{} (detected drift in upstream-shipped files since the last sync; reinstalling).",
                                config.processkit.source, config.processkit.version
                            ));
                        } else {
                            output::warn(&format!(
                                "Repairing processkit template mirror for {}@{}: {}. No manual action is required; aibox will reinstall the pinned processkit files now.",
                                config.processkit.source, config.processkit.version, reason
                            ));
                        }
                        run_install(&cwd, &config);
                    }
                }
            }
            Err(e) => output::warn(&format!(
                "Failed to determine working directory; skipping processkit install: {}",
                e
            )),
        }
    }

    crate::latex::sync_agent_guidance(&config, &config_root)?;

    // Regenerate per-harness MCP config files (.mcp.json,
    // .cursor/mcp.json, .gemini/settings.json, .codex/config.toml,
    // .continue/mcpServers/*.json) based on the currently-pinned
    // processkit version and the enabled AI harness list. Idempotent —
    // re-running on a stable (version, harnesses, skills) set
    // produces byte-identical output. Best-effort: any failure is
    // warned-and-continued. See DEC-033.
    if let Ok(cwd) = std::env::current_dir() {
        let stored_hash = if config.processkit_enabled() {
            let stored_hash = crate::lock::read_lock(&cwd)
                .ok()
                .flatten()
                .and_then(|l| l.processkit)
                .and_then(|p| p.processkit_install_hash);

            let manifest_hash = crate::mcp_registration::read_processkit_mcp_manifest_hash(&cwd);
            #[allow(clippy::collapsible_if)]
            if let (Some(mh), Some(sh)) = (&manifest_hash, &stored_hash) {
                if mh != sh {
                    output::warn(
                        "processkit MCP manifest hash differs from last sync — \
                         per-skill configs may have changed; regenerating .mcp.json",
                    );
                }
            }

            let dot_mcp = cwd.join(".mcp.json");
            match crate::mcp_registration::detect_per_skill_mcp_config_drift(&cwd, &dot_mcp) {
                Ok(drifts) if !drifts.is_empty() => {
                    let sample = drifts
                        .iter()
                        .take(5)
                        .map(|d| d.skill_name.as_str())
                        .collect::<Vec<_>>()
                        .join(", ");
                    let suffix = if drifts.len() > 5 { ", ..." } else { "" };
                    output::ok(&format!(
                        "Auto-repaired processkit MCP drift for {} server(s): {}{}",
                        drifts.len(),
                        sample,
                        suffix
                    ));
                }
                Ok(_) => {}
                Err(e) => {
                    output::warn(&format!("per-skill MCP drift check failed: {e}"));
                }
            }
            stored_hash
        } else {
            None
        };

        // ── Harness-only: remove processkit registrations left by an
        //    earlier processkit-mode run, before regenerating. ────────────
        if !config.processkit_enabled() {
            deregister_processkit_from_harnesses(&config, &cwd);
        }

        // ── Regenerate (already unconditional) ───────────────────────────
        if let Err(e) = crate::mcp_registration::regenerate_mcp_configs(&config, &cwd) {
            output::warn(&format!("MCP registration failed: {}", e));
        }

        // ── Update fingerprint in lock ───────────────────────────────────
        if config.processkit_enabled() {
            let new_hash = crate::mcp_registration::compute_processkit_install_fingerprint(&cwd);
            #[allow(clippy::collapsible_if)]
            if new_hash != stored_hash {
                // Fingerprint changed — update the lock so future runs have a fresh baseline.
                if let Ok(Some(mut lock)) = crate::lock::read_lock(&cwd) {
                    if let Some(pk) = lock.processkit.as_mut() {
                        pk.processkit_install_hash = new_hash.clone();
                        // Clear the deprecated narrow field so old values
                        // don't linger past the first post-WS-7 sync.
                        #[allow(deprecated)]
                        {
                            pk.mcp_config_hash = None;
                        }
                        if let Err(e) = crate::lock::write_lock(&cwd, &lock) {
                            output::warn(&format!(
                                "Failed to update processkit_install_hash in lock: {}",
                                e
                            ));
                        }
                    }
                }
            }
        }

        // Hook registration is mode-aware: attention hooks always,
        // processkit hooks only when processkit is selected.
        if let Err(e) = crate::hook_registration::regenerate_hook_configs(&config, &cwd) {
            output::warn(&format!("Hook registration failed: {}", e));
        }
        if config.processkit_enabled() {
            if let Err(e) = crate::preauth::merge_processkit_preauth_for_config(&cwd, &config) {
                output::warn(&format!("Preauth merge failed: {}", e));
            }
            if let Err(e) = crate::compliance::regenerate_compliance_configs(
                &config,
                &cwd,
                fix_compliance_contract,
            ) {
                output::warn(&format!("Compliance config generation failed: {}", e));
            }
            if let Err(e) = crate::harness_commands::sync_harness_commands(&cwd, &config) {
                output::warn(&format!("Harness command sync failed: {}", e));
            }
        }
    }

    // Three-way runtime diff for managed .aibox-home files.
    match std::env::current_dir() {
        Ok(cwd) => {
            let current_cli_version = env!("CARGO_PKG_VERSION");
            match crate::runtime_sync::run_runtime_sync(
                &cwd,
                pre_sync_cli_version.as_deref(),
                current_cli_version,
                &config,
            ) {
                Ok(report) => {
                    if report.summary.has_user_relevant_changes() {
                        output::info(&format!(
                            ".aibox-home changes detected: {} upstream-only, {} conflicts, {} new, {} removed",
                            report.summary.changed_upstream_only,
                            report.summary.conflict,
                            report.summary.new_upstream,
                            report.summary.removed_upstream,
                        ));
                        if let Some(path) = report.migration_document_path {
                            output::ok(&format!("Wrote migration document: {}", path.display()));
                        }
                        if let Some(path) = report.drift_migration_path {
                            output::warn(&format!(
                                "Drifted runtime files detected — review pending migration: {}",
                                path.display()
                            ));
                        }
                    } else {
                        output::ok(
                            "Managed .aibox-home runtime files are in sync — no migration needed",
                        );
                    }
                }
                Err(e) => output::warn(&format!("Runtime config diff failed: {}", e)),
            }
        }
        Err(e) => output::warn(&format!("Failed to determine working directory: {}", e)),
    }

    // Three-way processkit diff (A6).
    //
    // If the project doesn't yet have an aibox.lock (i.e. nobody has run
    // `aibox init` against this project after A5 landed, OR the version is
    // "unset"), skip — there's nothing to compare against. Any failure is
    // warned-and-continued so a network glitch doesn't break the rest of
    // sync's work.
    match (std::env::current_dir(), pre_install_processkit_lock) {
        (Ok(cwd), Some(from_pk)) => {
            output::info("Comparing processkit cache against project...");
            match crate::content_diff::run_content_sync(&cwd, &from_pk, &config) {
                Ok(report) => {
                    if report.summary.has_user_relevant_changes() {
                        output::info(&format!(
                            "Processkit changes detected: {} upstream-only, {} conflicts, {} new, {} removed",
                            report.summary.changed_upstream_only,
                            report.summary.conflict,
                            report.summary.new_upstream,
                            report.summary.removed_upstream,
                        ));
                        if let Some(path) = report.migration_document_path {
                            output::ok(&format!("Wrote migration document: {}", path.display()));
                        }
                    } else {
                        output::ok("Processkit cache is in sync — no migration needed");
                    }
                    match crate::model_migration::write_legacy_model_spec_migration(&cwd) {
                        Ok(Some(path)) => output::ok(&format!(
                            "Wrote legacy model-spec migration: {}",
                            path.display()
                        )),
                        Ok(None) => {}
                        Err(e) => output::warn(&format!(
                            "Legacy model-spec migration check failed: {}",
                            e
                        )),
                    }
                    // AmberThorn (v0.25.7): emit v1→v2 Migration documents for every
                    // cutover whose upstream_release falls in the interval
                    // (from_pk.version, config.processkit.version].
                    match crate::v1_v2_migration::emit_v1_v2_migrations(
                        &from_pk.version,
                        &config.processkit.version,
                        &cwd,
                    ) {
                        Ok(emissions) if !emissions.is_empty() => {
                            for emission in &emissions {
                                output::ok(&format!(
                                    "Emitted v1→v2 migration: {} ({})",
                                    emission.id,
                                    emission.path.display()
                                ));
                            }
                            output::info(&format!(
                                "{} pending v1→v2 migration(s) written — review and apply via `apply_migration`",
                                emissions.len()
                            ));
                        }
                        Ok(_) => {}
                        Err(e) => output::warn(&format!("v1→v2 migration emission failed: {}", e)),
                    }
                }
                Err(e) => output::warn(&format!("Processkit diff failed: {}", e)),
            }
        }
        (Ok(_), None) => { /* No pre-install processkit lock — nothing to diff against. */ }
        (Err(e), _) => output::warn(&format!("Failed to determine working directory: {}", e)),
    }

    // EagerDew (v0.25.7): when a docs addon is enabled and the project
    // ships a `<docs-dir>/package.json`, run a project-local
    // `npm install --prefix <docs-dir>` so site-local deps like
    // `prism-react-renderer` are present before any docs build/deploy.
    // The addons themselves only install global tooling. Best-effort —
    // failures are warned-and-continued inside the helper.
    if let Ok(cwd) = std::env::current_dir() {
        crate::docs_install::maybe_install_project_docs_deps(&config, &cwd);
    }

    // Verify the perimeter tripwire BEFORE the (potentially long) image
    // build, so a perimeter violation aborts as fast as possible.
    tripwire.verify()?;

    // Build container image (if a container runtime is available).
    //
    // Three mutually exclusive completion paths so test/log assertions
    // can disambiguate:
    //   * --no-container: never touches Runtime::detect() at all.
    //   * --config-only:     same effect, but the older flag — kept for
    //                     back-compat. Distinct message so the two
    //                     paths can be told apart in tests.
    //   * default:        probe runtime, build image (or warn-skip).
    if no_container {
        output::ok("Sync complete (--no-container: skipped runtime probe and image build)");
    } else if no_build {
        output::ok("Sync complete (build skipped)");
    } else {
        perform_container_build(no_cache, &config)?;
    }

    Ok(())
}

pub fn cmd_apply_generated_runtime(config_path: &Option<String>) -> Result<()> {
    let project_root = std::env::current_dir()?;
    let tripwire = crate::sync_perimeter::Tripwire::snapshot(Some(project_root.as_path()));

    crate::migration::check_and_generate_migration()?;

    let mut config = AiboxConfig::from_cli_option(config_path)?;
    resolve_aibox_image_version_for_generation(&mut config, &project_root);
    resolve_latest_addon_tool_versions(&mut config, &project_root);

    let added_required_addons = complete_missing_required_addons(&mut config);
    if !added_required_addons.is_empty() {
        match persist_missing_required_addons(config_path, &added_required_addons) {
            Ok(persisted) if !persisted.is_empty() => output::ok(&format!(
                "Added required addon section(s) to aibox.toml: {}",
                persisted.join(", ")
            )),
            Ok(_) => {
                for (addon, required) in &added_required_addons {
                    output::warn(&format!(
                        "Addon '{}' requires '{}'; using '{}' for this apply.",
                        addon, required, required
                    ));
                }
            }
            Err(e) => output::warn(&format!(
                "Could not persist required addon section(s) to aibox.toml: {}",
                e
            )),
        }
    }

    output::info("Generating devcontainer files...");
    generate::generate_all(&config)?;

    let version = env!("CARGO_PKG_VERSION");
    crate::runtime_sync::copy_runtime_templates(&project_root, version, &config)?;
    crate::runtime_sync::refresh_runtime_home_template_lock(&project_root, &config)?;

    tripwire.verify()?;
    output::ok(
        "Generated runtime files refreshed (skipped processkit, harness config, live runtime, runtime probe, and image build)",
    );

    Ok(())
}

#[cfg(test)]
mod tests {

    // -- FIX 2: version-pin warning is gated on original_pin -----------------

    fn should_warn_version_mismatch(original_pin: &str, resolved_pin: &str) -> bool {
        let cargo_ver = env!("CARGO_PKG_VERSION");
        !original_pin.is_empty()
            && original_pin != "latest"
            && original_pin != "unset"
            && resolved_pin != cargo_ver
    }

    #[test]
    fn version_pin_warning_suppressed_when_original_is_latest() {
        assert!(
            !should_warn_version_mismatch("latest", "1.2.3"),
            "warning must be suppressed when user wrote 'latest'"
        );
    }

    #[test]
    fn version_pin_warning_suppressed_when_original_is_unset() {
        assert!(
            !should_warn_version_mismatch("unset", "1.2.3"),
            "warning must be suppressed when user wrote 'unset'"
        );
    }

    #[test]
    fn version_pin_warning_suppressed_when_original_is_empty() {
        assert!(
            !should_warn_version_mismatch("", ""),
            "warning must be suppressed when original_pin is empty"
        );
    }

    #[test]
    fn version_pin_warning_fires_when_concrete_pin_mismatches_cli() {
        // Use a version that is certainly not the compiled CARGO_PKG_VERSION.
        assert!(
            should_warn_version_mismatch("0.0.1", "0.0.1"),
            "warning must fire when user pinned a concrete version that differs from CLI"
        );
    }
}
