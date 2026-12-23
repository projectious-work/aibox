//! How aibox up starts and attaches.

use crate::config::AiboxConfig;
use crate::container::build::local_env_changed_since_create;
use crate::container::project_file::persist_missing_required_addons;
use crate::container::requirements::complete_missing_required_addons;
use crate::generate;
use crate::output;
use crate::runtime::ContainerState;
use crate::runtime::Runtime;
use crate::seed;
use anyhow::Result;
use anyhow::bail;

/// Build command: load config, generate files, run compose build.
/// Start command: seed, generate, ensure running, attach.
pub fn cmd_start(
    config_path: &Option<String>,
    layout: &str,
    forget_tmux_state: bool,
) -> Result<()> {
    let mut config = AiboxConfig::from_cli_option(config_path)?;
    let runtime = Runtime::detect()?;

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
                        "Addon '{}' requires '{}'; using '{}' for this start.",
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

    let name = &config.container.name;

    seed::ensure_runtime_dirs(&config)?;
    generate::generate_all(&config)?;

    let state = runtime.container_status(name)?;
    if state != ContainerState::Missing {
        let expected_project = crate::generate::sanitize_compose_project_name(name);
        if let Ok(Some(actual_project)) = runtime.get_container_compose_project(name)
            && actual_project != expected_project
        {
            bail!(
                "Runtime container '{}' belongs to compose project '{}' but current aibox config expects project '{}'.\n\n\
                 This usually means an old container survived a generated compose project-name change. Recreate it:\n\
                 \n    aibox delete runtime && aibox up",
                name,
                actual_project,
                expected_project
            );
        }
    }

    // Version mismatch check: if container exists, ensure its image version matches config.
    // No label = pre-BACK-060 image; allow start without check (backward compat).
    //
    // Two failure modes give the same symptom (the existing container's
    // image label != [container.image].release_version) but have different fixes:
    //
    //   A) the image was already rebuilt at the new version by an earlier
    //      `aibox apply`, but the container still references the old image
    //      → fix: `aibox delete runtime && aibox up` to recreate the container
    //   B) the image itself is still at the old version
    //      → fix: `aibox apply` to rebuild the image, then start
    //
    // We can't cheaply distinguish them from inside cmd_start without
    // poking the local image store, so we name both fixes in the error.
    //
    // Skip when aibox.toml pins "latest" — "latest" means "any version is
    // acceptable". Comparing a concrete label (e.g. "0.17.12") against the
    // literal string "latest" would always fire even though the container is
    // correct.
    if state != ContainerState::Missing
        && config.container.image.version != "latest"
        && let Ok(Some(container_version)) = runtime.get_container_image_version(name)
        && container_version != config.container.image.version
    {
        bail!(
            "Version mismatch: the existing container was built from image v{} \
             but aibox.toml pins v{}.\n\n\
             Likely cause: an old container survived an aibox upgrade. Recreate it:\n\
             \n    aibox delete runtime && aibox up\n\n\
             If you have not yet rebuilt the image at the new version, run \
            `aibox apply` first to rebuild it, then the recreate command above.",
            container_version,
            config.container.image.version
        );
    }
    if state != ContainerState::Missing {
        let mount_problems = runtime_home_read_only_mounts(&runtime, &config)?;
        if !mount_problems.is_empty() {
            bail!(
                "Runtime .aibox-home mounts are stale or not writable in the existing container:\n  - {}\n\n\
                 Yazi, Codex, Bash/Starship, PowerKit, and tmux status all require the managed \
                 .config, .cache, and .local runtime-home mounts to be writable. Recreate the \
                 container from the generated compose files:\n\
                 \n    aibox delete runtime && aibox up",
                mount_problems.join("\n  - ")
            );
        }
    }

    let local_env_changed =
        state != ContainerState::Missing && local_env_changed_since_create(&runtime, &config);
    if local_env_changed {
        output::warn(
            "Environment from .aibox-local.toml changed since the container was created; \
             recreating the container to apply it. Processes and tmux sessions inside the \
             container restart; files under /workspace are kept.",
        );
    }

    let session_name = config.tmux_session_name();
    let should_recreate_tmux_session =
        forget_tmux_state || local_env_changed || state != ContainerState::Running;
    let refreshed_runtime_files = crate::seed::sync_theme_files(&config)?;
    if !refreshed_runtime_files.is_empty() {
        output::ok(&format!(
            "Refreshed {} managed runtime file(s)",
            refreshed_runtime_files.len()
        ));
    }
    if state != ContainerState::Missing {
        let restored_runtime_files = crate::seed::restore_missing_managed_runtime_files(&config)?;
        if !restored_runtime_files.is_empty() {
            output::ok(&format!(
                "Restored {} missing managed runtime file(s)",
                restored_runtime_files.len()
            ));
        }
    }
    if should_recreate_tmux_session && state != ContainerState::Missing {
        let refreshed_tmux_files = crate::tmux::sync_tmux_runtime_files(&config)?;
        if !refreshed_tmux_files.is_empty() {
            output::ok(&format!(
                "Refreshed {} managed tmux runtime file(s)",
                refreshed_tmux_files.len()
            ));
        }
    }

    match state {
        ContainerState::Running if local_env_changed => {
            output::info("Recreating container...");
            runtime.compose_up(crate::config::COMPOSE_FILE, name)?;
            runtime.wait_for_running(name, 7500)?;
            output::ok("Container recreated");
        }
        ContainerState::Running => {
            output::info("Container already running");
        }
        state @ (ContainerState::Stopped | ContainerState::Missing) => {
            let action = if state == ContainerState::Stopped {
                "Starting stopped"
            } else {
                "Creating and starting"
            };
            output::info(&format!("{} container...", action));
            runtime.compose_up(crate::config::COMPOSE_FILE, name)?;
            runtime.wait_for_running(name, 7500)?;
            output::ok("Container started");
        }
    }

    let diagnostics_service = format!("{name}-diagnostics");
    if let Err(error) =
        runtime.compose_up_no_deps(crate::config::COMPOSE_FILE, &diagnostics_service)
    {
        output::warn(&format!(
            "Diagnostics sidecar could not be started: {error}. Continuing with main container attach."
        ));
    }

    if let Err(error) = crate::latex::start_enabled_preview(config_path, &runtime, &config) {
        output::warn(&format!(
            "LaTeX preview sidecar could not be started: {error}. Continuing with container attach."
        ));
    }

    output::info(&format!("Attaching via tmux (layout: {})...", layout));

    // When explicitly requested or after starting a non-running container, discard
    // stale tmux session state so the configured managed layout wins. Plain
    // re-entry into a running container preserves the user's live session.
    if should_recreate_tmux_session {
        let kill_cmd = tmux_kill_session_command(&session_name);
        let kill_args: Vec<&str> = kill_cmd.iter().map(|arg| arg.as_str()).collect();
        let _ = runtime.exec_status(name, &config.container.user, &kill_args);
    }

    let attach_cmd = tmux_attach_command(layout, &session_name, should_recreate_tmux_session);
    let attach_args: Vec<&str> = attach_cmd.iter().map(|arg| arg.as_str()).collect();
    runtime.exec_interactive(name, &config.container.user, &attach_args)?;

    Ok(())
}

fn tmux_attach_command(layout: &str, session_name: &str, _recreate_session: bool) -> Vec<String> {
    vec![
        "aibox-tmux-session".to_string(),
        layout.to_string(),
        session_name.to_string(),
    ]
}

fn tmux_kill_session_command(session_name: &str) -> Vec<String> {
    vec![
        "sh".to_string(),
        "-lc".to_string(),
        r#"socket="${AIBOX_TMUX_SOCKET:-$HOME/.tmux/aibox.sock}"; tmux -S "$socket" kill-session -t "$1" >/dev/null 2>&1 || true"#.to_string(),
        "aibox-tmux-kill".to_string(),
        session_name.to_string(),
    ]
}

fn runtime_home_read_only_mounts(runtime: &Runtime, config: &AiboxConfig) -> Result<Vec<String>> {
    let mounts = runtime.get_container_mounts(&config.container.name)?;
    if mounts.is_empty() {
        return Ok(Vec::new());
    }

    let mut problems = Vec::new();
    for destination in crate::runtime_home::writable_runtime_home_destinations(config) {
        match mounts.iter().find(|mount| mount.destination == destination) {
            Some(mount) if !mount.rw => {
                problems.push(format!(
                    "{} from {} is read-only",
                    mount.destination, mount.source
                ));
            }
            Some(_) => {}
            None => {
                problems.push(format!(
                    "{destination} is not mounted from .aibox-home (legacy or shadowed runtime layout)"
                ));
            }
        }
    }
    for destination in crate::runtime_home::legacy_runtime_home_destinations(config) {
        if let Some(mount) = mounts.iter().find(|mount| mount.destination == destination)
            && !mount.rw
        {
            problems.push(format!(
                "{} from {} is read-only legacy runtime-home mount",
                mount.destination, mount.source
            ));
        }
    }
    Ok(problems)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tmux_attach_command_recreates_with_managed_layout_script() {
        assert_eq!(
            tmux_attach_command("ai", "aibox", true),
            vec!["aibox-tmux-session", "ai", "aibox"]
        );
    }

    #[test]
    fn tmux_attach_command_preserves_existing_session_by_default() {
        assert_eq!(
            tmux_attach_command("ai", "aibox", false),
            vec!["aibox-tmux-session", "ai", "aibox"]
        );
    }

    #[test]
    fn tmux_kill_session_uses_managed_socket_quietly() {
        let cmd = tmux_kill_session_command("aibox");

        assert_eq!(cmd[0], "sh");
        assert!(cmd[2].contains("AIBOX_TMUX_SOCKET"));
        assert!(cmd[2].contains("tmux -S \"$socket\" kill-session"));
        assert!(cmd[2].contains(">/dev/null 2>&1 || true"));
        assert_eq!(cmd[4], "aibox");
        assert!(!cmd[2].contains("/tmp/tmux-1000/default"));
    }
}
