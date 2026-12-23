//! The commented skill catalog.

use crate::config::AiboxConfig;
use crate::container::render::addons::short_comment;
use std::path::Path;
use std::path::PathBuf;

#[derive(Debug, Clone)]
pub(super) struct SkillCatalogEntry {
    name: String,
    category: String,
    description: String,
    core: bool,
}

pub(super) fn render_skill_array(
    out: &mut String,
    key: &str,
    active: &[String],
    catalog: &[SkillCatalogEntry],
) {
    out.push_str(&format!("{key} = [\n"));
    let active_set: std::collections::BTreeSet<&str> = active.iter().map(String::as_str).collect();
    for name in active {
        let entry = catalog.iter().find(|entry| entry.name == *name);
        let comment = entry
            .map(skill_line_comment)
            .unwrap_or_else(|| "custom skill override".to_string());
        out.push_str(&format!("    \"{}\", # {}\n", name, comment));
    }
    for entry in catalog {
        if !active_set.contains(entry.name.as_str()) {
            out.push_str(&format!(
                "    # \"{}\", # {}\n",
                entry.name,
                skill_line_comment(entry)
            ));
        }
    }
    out.push_str("]\n");
}

fn skill_line_comment(entry: &SkillCatalogEntry) -> String {
    let mut parts = vec![entry.category.clone()];
    if entry.core {
        parts.push("core".to_string());
    }
    if !entry.description.is_empty() {
        parts.push(entry.description.clone());
    }
    parts.join("; ")
}

pub(super) fn skill_catalog_entries_for_comments(config: &AiboxConfig) -> Vec<SkillCatalogEntry> {
    let mut entries = std::collections::BTreeMap::<String, SkillCatalogEntry>::new();
    let project_root = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));

    if let Some(version) = processkit_template_version_for_skill_catalog(config, &project_root) {
        let templates_root = project_root
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(version)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS);
        collect_skill_catalog_entries(&templates_root, &mut entries);
    }
    collect_skill_catalog_entries(
        &project_root
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS),
        &mut entries,
    );

    entries.into_values().collect()
}

fn processkit_template_version_for_skill_catalog(
    config: &AiboxConfig,
    project_root: &Path,
) -> Option<String> {
    match config.processkit.version.as_str() {
        crate::config::PROCESSKIT_VERSION_UNSET => None,
        crate::config::PROCESSKIT_VERSION_LATEST => crate::lock::read_lock(project_root)
            .ok()
            .flatten()
            .and_then(|lock| lock.processkit)
            .map(|processkit| processkit.version),
        version => Some(version.to_string()),
    }
}

fn collect_skill_catalog_entries(
    root: &Path,
    entries: &mut std::collections::BTreeMap<String, SkillCatalogEntry>,
) {
    let Ok(children) = std::fs::read_dir(root) else {
        return;
    };
    for child in children.flatten() {
        let path = child.path();
        if !path.is_dir() {
            continue;
        }
        if path
            .file_name()
            .and_then(|name| name.to_str())
            .is_some_and(|name| name.starts_with('_') || name == "lib")
        {
            continue;
        }
        let skill_file = path.join(crate::processkit_vocab::SKILL_FILENAME);
        if skill_file.is_file() {
            let fallback_name = path
                .file_name()
                .and_then(|name| name.to_str())
                .unwrap_or("unknown")
                .to_string();
            let fallback_category = path
                .parent()
                .and_then(|parent| parent.file_name())
                .and_then(|name| name.to_str())
                .unwrap_or("uncategorized")
                .to_string();
            if let Some(entry) =
                parse_skill_catalog_entry(&skill_file, &fallback_name, &fallback_category)
            {
                entries.insert(entry.name.clone(), entry);
            }
        } else {
            collect_skill_catalog_entries(&path, entries);
        }
    }
}

fn parse_skill_catalog_entry(
    path: &Path,
    fallback_name: &str,
    fallback_category: &str,
) -> Option<SkillCatalogEntry> {
    let body = std::fs::read_to_string(path).ok()?;
    let frontmatter = body
        .strip_prefix("---\n")
        .and_then(|rest| rest.find("\n---").map(|end| &rest[..end]));
    let parsed: Option<serde_yaml::Value> =
        frontmatter.and_then(|yaml| serde_yaml::from_str(yaml).ok());

    let name = parsed
        .as_ref()
        .and_then(|value| value.get("name"))
        .and_then(|value| value.as_str())
        .unwrap_or(fallback_name)
        .to_string();
    let description = parsed
        .as_ref()
        .and_then(|value| value.get("description"))
        .and_then(|value| value.as_str())
        .map(short_comment)
        .unwrap_or_default();
    let processkit = parsed
        .as_ref()
        .and_then(|value| value.get("metadata"))
        .and_then(|value| value.get("processkit"));
    let category = processkit
        .and_then(|value| value.get("category"))
        .and_then(|value| value.as_str())
        .unwrap_or(fallback_category)
        .to_string();
    let core = processkit
        .and_then(|value| value.get("core"))
        .and_then(|value| value.as_bool())
        .unwrap_or(false);

    Some(SkillCatalogEntry {
        name,
        category,
        description,
        core,
    })
}
