//! Which image and tool versions apply generates for.

use crate::config::AiboxConfig;
use crate::output;
use semver::Version;
use std::path::Path;

/// Resolve addon `version = "latest"` sentinels before rendering so the
/// generated Dockerfile changes when upstream latest changes instead of
/// silently reusing a stale Docker build layer.
pub(super) fn resolve_latest_addon_tool_versions(config: &mut AiboxConfig, project_root: &Path) {
    let mut resolved_tools = std::collections::BTreeMap::new();
    for (addon_name, addon_tools) in &mut config.addons.addons {
        for (tool_name, tool_entry) in &mut addon_tools.tools {
            if tool_entry.version.as_deref() == Some("latest") {
                if let Some(resolved) = crate::version_resolve::resolve_latest(tool_name) {
                    tool_entry.version = Some(resolved.clone());
                    resolved_tools.insert(tool_name.clone(), resolved);
                } else if let Some(addon) = crate::addon_loader::get_addon(addon_name)
                    && let Some(tool_def) = addon.tools.iter().find(|t| &t.name == tool_name)
                    && !tool_def.default_version.is_empty()
                {
                    let version = tool_def.default_version.clone();
                    tool_entry.version = Some(version.clone());
                    resolved_tools.insert(tool_name.clone(), version);
                }
            }
        }
    }
    if resolved_tools.is_empty() {
        return;
    }

    output::info(&format!(
        "Resolved {} 'latest' tool version(s) to concrete values",
        resolved_tools.len()
    ));
    if let Ok(Some(mut lock)) = crate::lock::read_lock(project_root) {
        let preserved_previous_selection = lock
            .addons
            .as_ref()
            .map(|addons| addons.previous_selection.clone())
            .unwrap_or_default();
        lock.addons = Some(crate::lock::AddonsLockSection {
            resolved_at: chrono::Utc::now().format("%Y-%m-%dT%H:%M:%SZ").to_string(),
            tools: resolved_tools,
            previous_selection: preserved_previous_selection,
        });
        if let Err(error) = crate::lock::write_lock(project_root, &lock) {
            output::warn(&format!(
                "Failed to update aibox.lock with resolved tool versions: {}",
                error
            ));
        }
    }
}

pub(super) fn resolve_aibox_image_version_for_generation(
    config: &mut AiboxConfig,
    project_root: &Path,
) {
    if config.container.image.version != "latest" {
        return;
    }

    let flavor = config.container.image.base.to_string();
    match crate::update::fetch_latest_image_version(&flavor) {
        Ok(v) => {
            let resolved = crate::generate::image_version_for_generation(v);
            output::info(&format!(
                "Resolved aibox image 'latest' \u{2192} v{}",
                resolved
            ));
            config.container.image.version = resolved;
            config.image.version = config.container.image.version.clone();
        }
        Err(e) => {
            if let Some(previous) = previous_concrete_image_version(project_root) {
                output::warn(&format!(
                    "[container.image].release_version = \"latest\" but image version resolution failed: {}. \
                     Reusing previously generated image version {}.",
                    e, previous
                ));
                config.container.image.version = previous;
                config.image.version = config.container.image.version.clone();
            } else {
                let current = env!("CARGO_PKG_VERSION").to_string();
                output::warn(&format!(
                    "[container.image].release_version = \"latest\" but image version resolution failed: {}. \
                     Falling back to the running CLI version {}.",
                    e, current
                ));
                config.container.image.version = current;
                config.image.version = config.container.image.version.clone();
            }
        }
    }
}

fn previous_concrete_image_version(project_root: &Path) -> Option<String> {
    let dockerfile = project_root.join(crate::config::DOCKERFILE);
    let content = std::fs::read_to_string(dockerfile).ok()?;
    let base = crate::config::BaseImage::Debian.to_string();
    content
        .lines()
        .find_map(|line| parse_dockerfile_image_version(line, &base))
}

fn parse_dockerfile_image_version(line: &str, base: &str) -> Option<String> {
    let image_ref = line.split_whitespace().find(|part| part.contains(':'))?;
    let (_, tag) = image_ref.rsplit_once(':')?;
    let prefixes = [
        format!("base-{}-runtime-v", base),
        format!("base-{}-v", base),
    ];

    for prefix in &prefixes {
        let Some(version_str) = tag.strip_prefix(prefix) else {
            continue;
        };
        let version = version_str
            .split(|ch: char| !(ch.is_ascii_digit() || ch == '.'))
            .next()
            .unwrap_or_default();
        if version.is_empty() || version == "latest" || version == "unset" {
            return None;
        }
        if Version::parse(version).is_err() {
            return None;
        }
        return Some(version.to_string());
    }

    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_dockerfile_image_version_supports_legacy_and_runtime_tag_families() {
        assert_eq!(
            parse_dockerfile_image_version(
                "FROM ghcr.io/projectious-work/aibox:base-debian-runtime-v0.27.3 AS aibox",
                "debian"
            ),
            Some("0.27.3".to_string())
        );
        assert_eq!(
            parse_dockerfile_image_version(
                "FROM ghcr.io/projectious-work/aibox:base-debian-v0.26.3 AS aibox",
                "debian"
            ),
            Some("0.26.3".to_string())
        );
    }

    #[test]
    fn parse_dockerfile_image_version_ignores_non_versioned_aliases() {
        assert_eq!(
            parse_dockerfile_image_version(
                "FROM ghcr.io/projectious-work/aibox:base-debian-runtime-latest AS aibox",
                "debian"
            ),
            None
        );
        assert_eq!(
            parse_dockerfile_image_version(
                "FROM ghcr.io/projectious-work/aibox:base-debian-latest AS aibox",
                "debian"
            ),
            None
        );
    }

    #[test]
    fn previous_concrete_image_version_recovers_from_legacy_and_runtime_dockerfile_tags() {
        let tmp = tempfile::tempdir().unwrap();
        let dockerfile = tmp.path().join(".devcontainer/Dockerfile");
        std::fs::create_dir_all(dockerfile.parent().unwrap()).unwrap();
        std::fs::write(
            &dockerfile,
            "FROM ghcr.io/projectious-work/aibox:base-debian-runtime-v0.27.1 AS aibox\n",
        )
        .unwrap();

        assert_eq!(
            previous_concrete_image_version(tmp.path()),
            Some("0.27.1".to_string())
        );
    }
}
