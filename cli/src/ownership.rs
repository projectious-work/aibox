//! Which project a container belongs to.
//!
//! Container names and Compose project names come from `container.name`, so
//! two project directories can use the same ones. Every command that stops,
//! recreates or removes containers asks [`ensure_own_containers`] first.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, bail};

use crate::config::{AiboxConfig, COMPOSE_FILE};
use crate::runtime::{ContainerMount, ContainerState, Runtime};

const PROJECT_LABEL: &str = "com.docker.compose.project";
const WORKING_DIR_LABEL: &str = "com.docker.compose.project.working_dir";
const CONFIG_FILES_LABEL: &str = "com.docker.compose.project.config_files";

/// The containers a command is about to act on, all of this project.
#[derive(Debug, Default)]
pub struct OwnContainers {
    /// Compose project names these containers use, plus the expected one.
    pub projects: BTreeSet<String>,
}

#[derive(Debug, PartialEq, Eq)]
enum Owner {
    This,
    Other(String),
    Unknown,
}

/// Look at every container the configured name can reach, by name or by
/// Compose project, and fail if one of them is not of the project in the
/// current directory. Nothing is changed.
pub fn ensure_own_containers(runtime: &Runtime, config: &AiboxConfig) -> Result<OwnContainers> {
    // Compose files and mounts are resolved from the current directory.
    let root = std::env::current_dir().context("Failed to get current directory")?;
    let name = &config.container.name;

    let mut own = OwnContainers::default();
    own.projects
        .insert(crate::generate::sanitize_compose_project_name(name));
    // Compose lets this variable replace the project name of the file.
    if let Ok(project) = std::env::var("COMPOSE_PROJECT_NAME")
        && !project.trim().is_empty()
    {
        own.projects.insert(project.trim().to_string());
    }

    let mut names = BTreeSet::from([
        name.clone(),
        crate::latex::preview_service_name(config),
        format!("{name}-diagnostics"),
    ]);
    names.extend(override_container_names(&root));

    let mut checked = BTreeSet::new();
    for container in names {
        if runtime.container_status(&container)? == ContainerState::Missing {
            continue;
        }
        let labels = check(runtime, &root, &container)?;
        // An old project name of this directory: its containers are concerned too.
        if let Some(project) = labels.get(PROJECT_LABEL).filter(|p| !p.is_empty()) {
            own.projects.insert(project.clone());
        }
        checked.insert(container);
    }

    for project in &own.projects {
        for container in runtime.list_containers_by_compose_project(project)? {
            if checked.insert(container.clone()) {
                check(runtime, &root, &container)?;
            }
        }
    }

    Ok(own)
}

/// Fail unless `container` is of the project at `root`; return its labels.
fn check(runtime: &Runtime, root: &Path, container: &str) -> Result<BTreeMap<String, String>> {
    let labels = runtime.get_container_labels(container)?;
    let owner = match &labels {
        None => Owner::Unknown,
        Some(labels) => match owner_by_labels(root, labels) {
            Some(owner) => owner,
            None => owner_by_mounts(root, &runtime.get_container_mounts(container)?),
        },
    };
    let found = match owner {
        Owner::This => return Ok(labels.unwrap_or_default()),
        Owner::Other(directory) => format!("It belongs to the directory {directory}"),
        Owner::Unknown => "Its directory cannot be determined: it has no Compose directory \
                           labels and no mount from this project"
            .to_string(),
    };
    bail!(
        "Container '{container}' is not a container of this project, so nothing was done \
         to any container.\n\n\
         {found}\n\
         This project is {root}\n\n\
         Choose another container.name in aibox.toml, then run `aibox apply`.\n\
         If it is a leftover of this project (for example from before the directory was \
         moved or renamed), remove it yourself: {engine} rm -f {container}",
        root = root.display(),
        engine = runtime.engine(),
    )
}

/// `None` when the container carries neither directory label.
fn owner_by_labels(root: &Path, labels: &BTreeMap<String, String>) -> Option<Owner> {
    let devcontainer = root.join(".devcontainer");
    let is_ours = |directory: &Path| {
        same_directory(directory, &devcontainer) || same_directory(directory, root)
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
    if files
        .iter()
        .any(|file| file.is_absolute() && file.parent().is_some_and(is_ours))
    {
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
