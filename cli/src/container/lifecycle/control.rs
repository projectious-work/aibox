//! Stop, remove and status.

use crate::config::AiboxConfig;
use crate::output;
use crate::runtime::ContainerState;
use crate::runtime::Runtime;
use anyhow::Result;

pub fn cmd_stop(config_path: &Option<String>) -> Result<()> {
    let config = AiboxConfig::from_cli_option(config_path)?;
    let runtime = Runtime::detect()?;
    let name = &config.container.name;

    let state = runtime.container_status(name)?;
    let preview_state = runtime
        .container_status(&crate::latex::preview_service_name(&config))
        .unwrap_or(ContainerState::Missing);
    if state == ContainerState::Running || preview_state == ContainerState::Running {
        output::info("Stopping workspace services...");
        runtime.compose_stop_all(crate::config::COMPOSE_FILE)?;
        if runtime.container_status(name)? == ContainerState::Running {
            output::info("Stopping stale same-name container outside current compose project...");
            runtime.stop_container_by_name(name)?;
        }
        output::ok("Workspace services stopped");
    } else {
        match state {
            ContainerState::Running => unreachable!(),
            ContainerState::Stopped => output::info("Container is already stopped"),
            ContainerState::Missing => output::warn("No container found"),
        }
    }

    Ok(())
}

pub fn cmd_remove(config_path: &Option<String>) -> Result<()> {
    use std::collections::BTreeSet;

    let config = AiboxConfig::from_cli_option(config_path)?;
    let runtime = Runtime::detect()?;
    let name = &config.container.name;

    let expected_project = crate::generate::sanitize_compose_project_name(name);
    let mut compose_projects = BTreeSet::new();
    compose_projects.insert(expected_project);

    let state = runtime.container_status(name)?;
    if state != ContainerState::Missing
        && let Ok(Some(actual_project)) = runtime.get_container_compose_project(name)
    {
        compose_projects.insert(actual_project);
    }

    let mut initial_project_containers = BTreeSet::new();
    for project in &compose_projects {
        for container in runtime.list_containers_by_compose_project(project)? {
            initial_project_containers.insert(container);
        }
    }

    if state == ContainerState::Missing && initial_project_containers.is_empty() {
        output::info("No runtime containers found");
        return Ok(());
    }

    output::info("Stopping and removing runtime containers...");
    runtime.compose_down(crate::config::COMPOSE_FILE)?;

    let mut removed = BTreeSet::new();
    for project in &compose_projects {
        let containers = runtime.list_containers_by_compose_project(project)?;
        if !containers.is_empty() {
            output::info(&format!(
                "Removing remaining containers in compose project '{}'...",
                project
            ));
        }
        for container in containers {
            runtime.remove_container_by_name(&container)?;
            removed.insert(container);
        }
    }

    if runtime.container_status(name)? != ContainerState::Missing && !removed.contains(name) {
        output::info("Removing stale same-name container outside current compose project...");
        runtime.remove_container_by_name(name)?;
    }
    output::ok(&format!("Runtime containers for '{}' removed", name));

    Ok(())
}

pub fn cmd_status(config_path: &Option<String>, format: crate::cli::OutputFormat) -> Result<()> {
    let config = AiboxConfig::from_cli_option(config_path)?;
    let runtime = Runtime::detect()?;
    let name = &config.container.name;

    let state = runtime.container_status(name)?;
    let state_str = match state {
        ContainerState::Running => "running",
        ContainerState::Stopped => "stopped",
        ContainerState::Missing => "missing",
    };

    match format {
        crate::cli::OutputFormat::Json => {
            let obj = serde_json::json!({
                "container": name,
                "state": state_str,
            });
            println!("{}", serde_json::to_string_pretty(&obj)?);
        }
        crate::cli::OutputFormat::Yaml => {
            let obj = serde_json::json!({
                "container": name,
                "state": state_str,
            });
            print!("{}", serde_yaml::to_string(&obj)?);
        }
        crate::cli::OutputFormat::Table => match state {
            ContainerState::Running => {
                output::ok(&format!("Container '{}' is running", name));
            }
            ContainerState::Stopped => {
                output::warn(&format!("Container '{}' is stopped", name));
            }
            ContainerState::Missing => {
                output::warn(&format!("Container '{}' does not exist", name));
            }
        },
    }

    Ok(())
}
