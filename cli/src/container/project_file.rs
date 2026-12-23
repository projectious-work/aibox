//! How aibox.toml on disk is amended.

use anyhow::Context;
use anyhow::Result;
use std::path::PathBuf;

pub(super) fn persist_skill_includes(
    config_path: &Option<String>,
    skills: &[String],
) -> Result<()> {
    if skills.is_empty() {
        return Ok(());
    }
    let toml_path = resolve_aibox_toml_path(config_path);
    let content = std::fs::read_to_string(&toml_path)
        .with_context(|| format!("Failed to read {}", toml_path.display()))?;
    let mut doc: toml_edit::DocumentMut = content
        .parse()
        .with_context(|| format!("Failed to parse {}", toml_path.display()))?;
    let mut enabled: Vec<String> = doc
        .get("skills")
        .and_then(|skills| skills.get("enabled"))
        .and_then(toml_edit::Item::as_array)
        .map(|array| {
            array
                .iter()
                .filter_map(|value| value.as_str().map(str::to_string))
                .collect()
        })
        .unwrap_or_default();
    for skill in skills {
        if !enabled.contains(skill) {
            enabled.push(skill.clone());
        }
    }
    enabled.sort();
    let mut array = toml_edit::Array::default();
    for skill in enabled {
        array.push(skill);
    }
    if doc
        .get("skills")
        .and_then(toml_edit::Item::as_table)
        .is_none()
    {
        doc["skills"] = toml_edit::table();
    }
    doc["skills"]["enabled"] = toml_edit::Item::Value(toml_edit::Value::Array(array));
    std::fs::write(&toml_path, doc.to_string())
        .with_context(|| format!("Failed to write {}", toml_path.display()))?;
    Ok(())
}

pub(super) fn persist_missing_required_addons(
    config_path: &Option<String>,
    added_required_addons: &[(String, String)],
) -> Result<Vec<String>> {
    if added_required_addons.is_empty() {
        return Ok(Vec::new());
    }

    let toml_path = resolve_aibox_toml_path(config_path);
    if !toml_path.is_file() {
        return Ok(Vec::new());
    }

    let content = std::fs::read_to_string(&toml_path)
        .with_context(|| format!("Failed to read {}", toml_path.display()))?;
    let mut doc: toml_edit::DocumentMut = content
        .parse()
        .with_context(|| format!("Failed to parse {}", toml_path.display()))?;

    let mut persisted = Vec::new();
    let mut required_addons: Vec<_> = added_required_addons
        .iter()
        .map(|(_, required)| required.clone())
        .collect();
    required_addons.sort();
    required_addons.dedup();

    for required in required_addons {
        let has_required_tools = doc
            .get("addons")
            .and_then(|item| item.get(&required))
            .and_then(|item| item.get("tools"))
            .and_then(|item| item.as_table())
            .is_some();
        if has_required_tools {
            continue;
        }

        if !doc
            .get("addons")
            .and_then(|item| item.as_table())
            .is_some_and(|table| table.contains_key(&required))
        {
            doc["addons"][&required] = toml_edit::table();
        }
        doc["addons"][&required]["tools"] = toml_edit::table();
        persisted.push(required);
    }

    if persisted.is_empty() {
        return Ok(Vec::new());
    }

    std::fs::write(&toml_path, doc.to_string())
        .with_context(|| format!("Failed to write {}", toml_path.display()))?;
    Ok(persisted)
}

/// Resolve which TOML file backs the loaded config, defaulting to
/// `aibox.toml` in the project root.
pub(super) fn resolve_aibox_toml_path(config_path: &Option<String>) -> PathBuf {
    config_path
        .as_ref()
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("aibox.toml"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn persist_missing_required_addons_writes_absent_tools_table() {
        let tmp = tempfile::tempdir().unwrap();
        let toml_path = tmp.path().join("aibox.toml");
        std::fs::write(
            &toml_path,
            r#"apiVersion = "aibox.projectious.work/v1"
kind = "Workspace"

[metadata]
name = "demo"

[aibox]
profile = "human-dev"

[image]
version = "0.25.8"
base = "debian"

[container]
name = "demo"

[addons.preview-enhanced.tools]
rich = {}
"#,
        )
        .unwrap();

        let persisted = persist_missing_required_addons(
            &Some(toml_path.to_string_lossy().to_string()),
            &[(
                "preview-enhanced".to_string(),
                "preview-archive".to_string(),
            )],
        )
        .unwrap();

        assert_eq!(persisted, vec!["preview-archive"]);
        let written = std::fs::read_to_string(&toml_path).unwrap();
        assert!(written.contains("[addons.preview-enhanced.tools]"));
        assert!(written.contains("[addons.preview-archive.tools]"));
    }
}
