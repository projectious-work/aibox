//! Which project a container belongs to.
//!
//! Container names and Compose project names come from `container.name`, so
//! two project directories can use the same ones, and containers made by old
//! versions share the project `devcontainer`. A container is aibox's own here
//! when it was made from the Compose files in `.devcontainer` of this
//! directory, or from the one that `[container.paths] docker_compose` names. Every command that stops, recreates or removes containers asks
//! [`ensure_own_containers`] first and acts on nothing else.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, bail};

use crate::config::{AiboxConfig, COMPOSE_FILE};
use crate::runtime::{ContainerMount, ContainerState, Runtime};

const PROJECT_LABEL: &str = "com.docker.compose.project";
const WORKING_DIR_LABEL: &str = "com.docker.compose.project.working_dir";
const CONFIG_FILES_LABEL: &str = "com.docker.compose.project.config_files";
const SERVICE_LABEL: &str = "com.docker.compose.service";
const PROJECT_VARIABLE: &str = "COMPOSE_PROJECT_NAME";

/// One container of this project, as it was checked.
#[derive(Debug)]
pub struct Container {
    /// What to act on: a container that takes over the name has another one.
    pub id: String,
    pub name: String,
}

/// The containers the configured name can reach.
#[derive(Debug, Default)]
pub struct Survey {
    /// Those of this project.
    pub own: Vec<Container>,
    /// Compose would act on a container that is not ours: leave `compose stop`
    /// and `compose down` alone and act on `own` one by one.
    pub shared: bool,
    /// Service names of this project that other containers hold.
    pub taken: BTreeSet<String>,
    /// Compose projects the containers of this directory use.
    projects: BTreeSet<String>,
    /// Containers of others that hold a Compose service.
    foreign: Vec<Foreign>,
}

#[derive(Debug)]
struct Foreign {
    name: String,
    project: String,
    service: String,
    owner: Owner,
}

#[derive(Debug, PartialEq, Eq)]
enum Owner {
    This,
    Other(String),
    Unknown,
}

/// Survey the containers, and fail if the one with the configured name is not
/// of the project in the current directory. Nothing is changed.
pub fn ensure_own_containers(runtime: &Runtime, config: &AiboxConfig) -> Result<Survey> {
    let (survey, refused) = survey(runtime, config, BTreeSet::new())?;
    let Some(owner) = refused else {
        return Ok(survey);
    };
    let name = &config.container.name;
    let engine = runtime.engine();
    let root = current_directory()?;
    let (found, advice) = describe(&owner, &root, engine, name);
    bail!(
        "Container '{name}' is not the container of this project, so nothing was done to any \
         container.\n\n\
         {found}\n\
         This project is {root}\n\n\
         Choose another container.name in aibox.toml, then run `aibox apply`.{advice}",
        root = root.display(),
    )
}

/// Where a container that is not ours comes from, and what else to do.
fn describe(owner: &Owner, root: &Path, engine: &str, name: &str) -> (String, String) {
    match owner {
        Owner::Other(directory) => {
            let gone = !directory.split(',').any(|d| Path::new(d).exists());
            let advice = if gone {
                format!(
                    "\nThat directory no longer exists on this machine. If the container is a \
                     leftover of this project (moved or renamed), remove it yourself: \
                     {engine} rm -f {name}"
                )
            } else {
                String::new()
            };
            // A stack in the project folder itself would read as this project.
            let not_ours = if same_directory(Path::new(directory), root) {
                format!(
                    ", not from those in {}",
                    root.join(".devcontainer").display()
                )
            } else {
                String::new()
            };
            (
                format!("It was made from the files in {directory}{not_ours}"),
                advice,
            )
        }
        _ => (
            "Its owner cannot be determined: it has no Compose directory labels and no mount \
             from this project"
                .to_string(),
            format!("\n`{engine} inspect {name}` shows what it is."),
        ),
    }
}

/// [`ensure_own_containers`], and fail if starting would make Compose act on
/// another project's container: it finds containers by project and service, not
/// by name. Nothing is changed.
pub fn ensure_startable(runtime: &Runtime, config: &AiboxConfig) -> Result<Survey> {
    let survey = ensure_own_containers(runtime, config)?;
    let root = current_directory()?;
    let name = &config.container.name;
    let mut services = override_services(&root);
    services.extend([
        name.clone(),
        crate::latex::preview_service_name(config),
        format!("{name}-diagnostics"),
    ]);
    let variable = std::env::var(PROJECT_VARIABLE)
        .ok()
        .filter(|p| !p.is_empty());
    let used = match variable {
        Some(project) => BTreeSet::from([project]),
        None => {
            let mut used = BTreeSet::from([crate::generate::sanitize_compose_project_name(name)]);
            used.extend(projects_from_variable(&root));
            used
        }
    };
    let Some(held) = survey
        .foreign
        .iter()
        .find(|c| used.contains(&c.project) && services.contains(&c.service))
    else {
        return Ok(survey);
    };
    let (found, advice) = describe(&held.owner, &root, runtime.engine(), &held.name);
    bail!(
        "Container '{container}' of another project holds the service '{service}' in the Compose \
         project '{project}', so nothing was started: Compose would act on that container.\n\n\
         {found}\n\
         This project is {root}\n\n\
         Choose another container.name in aibox.toml (and unset {PROJECT_VARIABLE} if you set \
         it), then run `aibox apply`.{advice}",
        container = held.name,
        service = held.service,
        project = held.project,
        root = root.display(),
    )
}

/// The survey once more, for containers that appeared in the meantime.
pub fn survey_again(runtime: &Runtime, config: &AiboxConfig, before: &Survey) -> Result<Survey> {
    Ok(survey(runtime, config, before.projects.clone())?.0)
}

/// Stop the running containers of this project.
pub fn stop_own_containers(runtime: &Runtime, survey: &Survey) -> Result<()> {
    if !survey.shared {
        runtime.compose_stop_all(COMPOSE_FILE)?;
    }
    for container in &survey.own {
        if runtime.container_status(&container.id)? == ContainerState::Running {
            crate::output::info(&format!("Stopping container '{}'...", container.name));
            runtime.stop_container_by_name(&container.id)?;
        }
    }
    Ok(())
}

fn current_directory() -> Result<PathBuf> {
    // Compose files and mounts are resolved from the current directory.
    std::env::current_dir().context("Failed to get current directory")
}

/// Also returns the owner of the configured name, if it is not this project.
fn survey(
    runtime: &Runtime,
    config: &AiboxConfig,
    mut projects: BTreeSet<String>,
) -> Result<(Survey, Option<Owner>)> {
    let root = current_directory()?;
    let name = &config.container.name;
    projects.insert(crate::generate::sanitize_compose_project_name(name));

    let mut names = BTreeSet::from([
        name.clone(),
        crate::latex::preview_service_name(config),
        format!("{name}-diagnostics"),
    ]);
    names.extend(override_container_names(&root));

    let compose_file = Path::new(&config.container.paths.docker_compose);
    let mut survey = Survey::default();
    let mut refused = None;
    let mut seen = BTreeSet::new();
    for container in &names {
        if runtime.container_status(container)? == ContainerState::Missing {
            continue;
        }
        let Inspected {
            id, project, owner, ..
        } = inspect(runtime, &root, compose_file, container)?;
        match (id, owner) {
            (Some(id), Owner::This) => {
                // An old project name of this directory.
                projects.extend(project);
                seen.insert(id.clone());
                survey.own.push(Container {
                    id,
                    name: container.clone(),
                });
            }
            (_, owner) => {
                survey.shared = true;
                survey.taken.insert(container.clone());
                if container == name {
                    refused = Some(owner);
                }
            }
        }
    }

    // Compose replaces the project name of the file with this variable. Its
    // containers only decide whether compose may act; none is added for that.
    let mut listed = projects.clone();
    listed.extend(projects_from_variable(&root));
    for project in &listed {
        for container in runtime.list_containers_by_compose_project(project)? {
            let Inspected {
                id, owner, service, ..
            } = inspect(runtime, &root, compose_file, &container)?;
            let Some(id) = id else {
                survey.shared = true;
                continue;
            };
            if owner != Owner::This {
                survey.shared = true;
                if let Some(service) = service {
                    survey.foreign.push(Foreign {
                        name: container,
                        project: project.clone(),
                        service,
                        owner,
                    });
                }
            } else if projects.contains(project) && seen.insert(id.clone()) {
                survey.own.push(Container {
                    id,
                    name: container,
                });
            }
        }
    }

    // An unexpanded variable names a project that cannot be listed.
    survey.shared |= listed.iter().any(|project| project.contains('$'));
    survey.projects = projects;
    Ok((survey, refused))
}

struct Inspected {
    /// `None` when the container is gone.
    id: Option<String>,
    project: Option<String>,
    service: Option<String>,
    owner: Owner,
}

fn inspect(
    runtime: &Runtime,
    root: &Path,
    compose_file: &Path,
    container: &str,
) -> Result<Inspected> {
    let Some((id, mut labels)) = runtime.get_container_identity(container)? else {
        return Ok(Inspected {
            id: None,
            project: None,
            service: None,
            owner: Owner::Unknown,
        });
    };
    let owner = match owner_by_labels(root, compose_file, &labels) {
        Some(owner) => owner,
        None => owner_by_mounts(root, &runtime.get_container_mounts(&id)?),
    };
    let mut label = |key| labels.remove(key).filter(|v| !v.is_empty());
    Ok(Inspected {
        id: Some(id),
        project: label(PROJECT_LABEL),
        service: label(SERVICE_LABEL),
        owner,
    })
}

/// `None` when the container carries neither directory label.
fn owner_by_labels(
    root: &Path,
    compose_file: &Path,
    labels: &BTreeMap<String, String>,
) -> Option<Owner> {
    let devcontainer = root.join(".devcontainer");
    let configured = root.join(compose_file);
    // A directory of its own inside the project counts like `.devcontainer`.
    // Elsewhere other stacks can live beside the file: then only the file counts.
    let beside = configured
        .parent()
        .filter(|dir| !same_directory(dir, root) && lies_in_project(root, dir));
    let is_ours = |directory: &Path| {
        same_directory(directory, &devcontainer)
            || beside.is_some_and(|own| same_directory(directory, own))
    };

    let working_dir = labels.get(WORKING_DIR_LABEL).filter(|v| !v.is_empty());
    let config_files = labels.get(CONFIG_FILES_LABEL).filter(|v| !v.is_empty());
    if working_dir.is_some_and(|dir| is_ours(Path::new(dir))) {
        return Some(Owner::This);
    }
    let files: Vec<PathBuf> = config_files
        .iter()
        .flat_map(|list| list.split(','))
        .map(|file| {
            let file = Path::new(file.trim());
            match working_dir {
                Some(dir) if file.is_relative() => Path::new(dir).join(file),
                _ => file.to_path_buf(),
            }
        })
        .collect();
    if files.iter().any(|file| {
        file.is_absolute()
            && (same_directory(file, &configured) || file.parent().is_some_and(is_ours))
    }) {
        return Some(Owner::This);
    }
    working_dir
        .or(config_files)
        .map(|value| Owner::Other(value.clone()))
}

fn owner_by_mounts(root: &Path, mounts: &[ContainerMount]) -> Owner {
    if mounts
        .iter()
        .any(|mount| lies_in_project(root, Path::new(&mount.source)))
    {
        return Owner::This;
    }
    match mounts
        .iter()
        .find(|mount| mount.destination == "/workspace")
    {
        Some(mount) => Owner::Other(mount.source.clone()),
        None => Owner::Unknown,
    }
}

/// Whether `source` is this directory or below it, and not inside a nested
/// aibox project of its own.
fn lies_in_project(root: &Path, source: &Path) -> bool {
    // Docker Desktop reports some host paths below /host_mnt.
    let source = match source.strip_prefix("/host_mnt") {
        Ok(host) if !source.exists() => Path::new("/").join(host),
        _ => source.to_path_buf(),
    };
    if !source.is_absolute() {
        return false;
    }
    let source = source.canonicalize().unwrap_or(source);
    for ancestor in source.ancestors() {
        if same_directory(ancestor, root) {
            return true;
        }
        if ancestor.join("aibox.toml").is_file() {
            return false;
        }
    }
    false
}

/// Compare two paths as directories: symbolic links, and on file systems that
/// ignore case also the spelling, do not make them differ.
fn same_directory(a: &Path, b: &Path) -> bool {
    if a == b {
        return true;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        if let (Ok(a), Ok(b)) = (std::fs::metadata(a), std::fs::metadata(b)) {
            return a.dev() == b.dev() && a.ino() == b.ino();
        }
        false
    }
    #[cfg(not(unix))]
    {
        matches!((a.canonicalize(), b.canonicalize()), (Ok(a), Ok(b)) if a == b)
    }
}

/// Project names Compose can take from the environment or an `.env` file.
fn projects_from_variable(root: &Path) -> Vec<String> {
    let from_files = [root.join(".env"), root.join(".devcontainer/.env")]
        .into_iter()
        .filter_map(|file| std::fs::read_to_string(file).ok())
        .flat_map(|text| {
            text.lines()
                .filter_map(|line| {
                    let line = line.trim().trim_start_matches("export ");
                    let value = line.strip_prefix(PROJECT_VARIABLE)?.trim_start();
                    Some(env_value(value.strip_prefix('=')?).to_string())
                })
                .collect::<Vec<_>>()
        });
    std::env::var(PROJECT_VARIABLE)
        .ok()
        .into_iter()
        .chain(from_files)
        .map(|project| project.trim().to_string())
        .filter(|project| !project.is_empty())
        .collect()
}

/// A value of an `.env` line, without quotes or a comment behind it.
fn env_value(text: &str) -> &str {
    let text = text.trim();
    match text.chars().next() {
        Some(quote @ ('"' | '\'')) => text[1..].split(quote).next().unwrap_or_default(),
        _ => text.split(" #").next().unwrap_or_default().trim_end(),
    }
}

/// Services of the user's override file.
fn override_services(root: &Path) -> BTreeSet<String> {
    let path = root
        .join(COMPOSE_FILE)
        .with_file_name("docker-compose.override.yml");
    let text = std::fs::read_to_string(path).unwrap_or_default();
    serde_yaml::from_str::<serde_yaml::Value>(&text)
        .ok()
        .as_ref()
        .and_then(|file| file.get("services")?.as_mapping())
        .into_iter()
        .flat_map(|services| services.keys())
        .filter_map(|service| service.as_str().map(str::to_string))
        .collect()
}

/// `container_name` values of the user's override file. Some Compose
/// implementations act on those by name.
fn override_container_names(root: &Path) -> Vec<String> {
    let path = root
        .join(COMPOSE_FILE)
        .with_file_name("docker-compose.override.yml");
    std::fs::read_to_string(path)
        .unwrap_or_default()
        .lines()
        .filter_map(|line| line.trim().strip_prefix("container_name:"))
        .map(|value| {
            let value = value.split(" #").next().unwrap_or(value).trim();
            value.trim_matches(['"', '\'']).to_string()
        })
        .filter(|value| !value.is_empty() && !value.contains('$'))
        .collect()
}
