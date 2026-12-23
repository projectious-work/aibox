//! How the image is built and checked for staleness.

use crate::config::AiboxConfig;
use crate::output;
use crate::runtime::ContainerState;
use crate::runtime::Runtime;
use anyhow::Result;

/// Probe for a container runtime and build the project image.
///
/// Extracted from `cmd_sync` so the runtime-touching step can be
/// short-circuited cleanly by `--no-container` / `AIBOX_NO_CONTAINER`.
/// Preserves the original semantics exactly: a successful probe builds
/// the image and warns if a running container lags the freshly-built
/// image; a failed probe degrades to a warn-and-skip with a "config
/// files only" success message.
pub(super) fn perform_container_build(no_cache: bool, config: &AiboxConfig) -> Result<()> {
    match Runtime::detect() {
        Ok(runtime) => {
            output::info("Building container image...");
            runtime.compose_build(
                crate::config::COMPOSE_FILE,
                &config.container.name,
                no_cache,
            )?;
            output::ok("Sync complete — image built");
            warn_if_container_lags_image(&runtime, config);
            if runtime.container_status(&config.container.name).ok()
                == Some(ContainerState::Running)
                && local_env_changed_since_create(&runtime, config)
            {
                output::info(
                    "Environment from .aibox-local.toml changed; the next `aibox up` recreates \
                     the container to apply it.",
                );
            }
        }
        Err(_) => {
            output::warn("No container runtime found — skipping image build");
            output::ok("Sync complete (config files only)");
        }
    }
    Ok(())
}

/// True when an existing container was created with a different
/// `.aibox-local.env` than the one just generated. Containers created before
/// the label existed count as changed only when local variables are set.
pub(super) fn local_env_changed_since_create(runtime: &Runtime, config: &AiboxConfig) -> bool {
    let expected = crate::generate::local_env_hash(config);
    match runtime.get_container_label(
        &config.container.name,
        crate::generate::LOCAL_ENV_HASH_LABEL,
    ) {
        Ok(Some(actual)) => actual != expected,
        Ok(None) => !config.local_env.is_empty(),
        Err(_) => false,
    }
}

/// Warn the user if a container exists for this project AND its image
/// label disagrees with the just-built image. This catches the
/// "I synced but my old container is still running on the old image"
/// situation BEFORE the user runs `aibox up` and gets a hard error.
///
/// Best-effort: any failure (runtime probe, label read) is silently
/// swallowed. The warning is informational, not load-bearing — its
/// only job is to surface a stale runtime so the next `aibox up`
/// isn't a surprise.
fn warn_if_container_lags_image(runtime: &Runtime, config: &AiboxConfig) {
    let name = &config.container.name;
    let Ok(state) = runtime.container_status(name) else {
        return;
    };
    if state == ContainerState::Missing {
        return;
    }
    let Ok(Some(container_version)) = runtime.get_container_image_version(name) else {
        return;
    };
    if container_version == config.container.image.version {
        return;
    }
    output::warn(&format!(
        "Container '{}' is still running on image v{} but the freshly-built image is v{}.\n    \
         The current container will keep running on the old image until you recreate it. To upgrade:\n    \
         \n        aibox delete runtime && aibox up\n    \
         \n    Existing in-flight work in the container (open editors, running processes) will be lost \
         on recreation; project files under /workspace are mounted from the host and survive.",
        name, container_version, config.container.image.version
    ));
}
