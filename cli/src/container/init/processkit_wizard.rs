//! How the processkit release is chosen.

use crate::output;
use anyhow::Result;

/// Build the `[processkit]` section from CLI overrides + interactive
/// version picker.
///
/// Strategy:
/// 1. Source: `--processkit-source` if given, else the upstream default
///    from `ProcessKitSection::default()`.
/// 2. Branch: `--processkit-branch` if given, else `None`. A branch
///    override wins over the version at fetch time, but the version
///    field is still recorded so the project can drop the branch later
///    and have a sensible pin to fall back to.
/// 3. Version:
///    - `--processkit-version` if given → use as-is
///    - else: list available versions at the source.
///      - Interactive: show a `dialoguer::Select` with a literal stable-only
///        "latest" tracking entry as the default, followed by the 10 newest
///        concrete tags (including prereleases only with explicit opt-in).
///        Includes an "unset (skip processkit install)" entry as the
///        escape hatch when the user explicitly wants no install.
///      - Non-interactive: pick the first (latest) entry. If listing
///        fails or returns nothing, fall back to the `unset` sentinel
///        and warn — the user can edit aibox.toml + re-run sync.
pub(super) fn resolve_processkit_section(
    source_override: Option<&str>,
    version_override: Option<&str>,
    branch_override: Option<&str>,
    include_prerelease: bool,
    interactive: bool,
) -> Result<crate::config::ProcessKitSection> {
    use crate::config::{PROCESSKIT_VERSION_UNSET, ProcessKitSection};

    let mut section = ProcessKitSection::default();
    if let Some(s) = source_override {
        section.source = s.to_string();
    }
    if let Some(b) = branch_override {
        section.branch = Some(b.to_string());
    }

    if let Some(v) = version_override {
        section.version = v.to_string();
        return Ok(section);
    }

    // No version override — list available versions from the configured source.
    output::info(&format!(
        "Querying available processkit versions at {}...",
        section.source
    ));
    let versions = match if include_prerelease {
        crate::content_source::list_versions_including_prereleases(&section.source)
    } else {
        crate::content_source::list_versions(&section.source)
    } {
        Ok(v) if !v.is_empty() => v,
        Ok(_) => {
            if interactive {
                output::warn(&format!(
                    "No semver-tagged versions found at {}. Leaving processkit.version = \"{}\"; \
                     edit aibox.toml later and re-run `aibox apply` to install content.",
                    section.source, PROCESSKIT_VERSION_UNSET
                ));
                return Ok(section);
            }
            section.version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION.to_string();
            output::warn(&format!(
                "No semver-tagged versions found at {}. Falling back to compiled-in \
                 processkit.version = \"{}\".",
                section.source, section.version
            ));
            return Ok(section);
        }
        Err(e) => {
            if interactive {
                output::warn(&format!(
                    "Could not list processkit versions at {}: {}. Leaving processkit.version = \"{}\"; \
                     edit aibox.toml later and re-run `aibox apply` to install content.",
                    section.source, e, PROCESSKIT_VERSION_UNSET
                ));
                return Ok(section);
            }
            section.version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION.to_string();
            output::warn(&format!(
                "Could not list processkit versions at {}: {}. Falling back to compiled-in \
                 processkit.version = \"{}\".",
                section.source, e, section.version
            ));
            return Ok(section);
        }
    };

    if interactive {
        let visible_versions = processkit_wizard_visible_versions(&versions);
        // Build the menu with a literal "latest" tracking entry at the top,
        // followed by a bounded set of concrete pin choices and an explicit
        // "skip" escape hatch at the bottom.
        let mut items: Vec<String> =
            vec!["latest (always track newest stable release)".to_string()];
        items.extend(
            visible_versions
                .iter()
                .map(|version| processkit_wizard_version_label(version)),
        );
        items.push(format!(
            "{} — skip processkit install (configure later)",
            PROCESSKIT_VERSION_UNSET
        ));
        let idx = dialoguer::Select::new()
            .with_prompt("processkit version")
            .items(&items)
            .default(0)
            .interact()?;
        section.version = selected_processkit_wizard_version(idx, &visible_versions);
    } else {
        // Non-interactive: pick the latest.
        section.version = versions[0].clone();
        output::ok(&format!(
            "Pinned processkit.version = \"{}\" (latest at {})",
            section.version, section.source
        ));
    }

    Ok(section)
}

fn processkit_wizard_visible_versions(versions: &[String]) -> Vec<String> {
    const MAX_CONCRETE_VERSIONS: usize = 10;

    versions
        .iter()
        .filter(|version| crate::content_source::parse_loose_semver(version).is_some())
        .take(MAX_CONCRETE_VERSIONS)
        .cloned()
        .collect()
}

fn processkit_wizard_version_label(version: &str) -> String {
    match crate::content_source::parse_loose_semver(version) {
        Some(parsed) if !parsed.pre.is_empty() => format!("{} (prerelease)", version),
        _ => version.to_string(),
    }
}

fn selected_processkit_wizard_version(idx: usize, visible_versions: &[String]) -> String {
    if idx == 0 {
        crate::config::PROCESSKIT_VERSION_LATEST.to_string()
    } else if idx == visible_versions.len() + 1 {
        crate::config::PROCESSKIT_VERSION_UNSET.to_string()
    } else {
        visible_versions[idx - 1].clone()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn processkit_wizard_versions_keep_ten_newest_concrete_tags() {
        let versions = vec![
            "v0.27.0".to_string(),
            "v0.26.18".to_string(),
            "v0.26.17".to_string(),
            "v0.26.16".to_string(),
            "v0.26.15".to_string(),
            "v0.26.14".to_string(),
            "v0.26.13".to_string(),
            "v0.26.12".to_string(),
            "v0.26.11".to_string(),
            "v0.26.10".to_string(),
            "v0.26.9".to_string(),
            "v0.25.8".to_string(),
        ];

        let visible = processkit_wizard_visible_versions(&versions);

        assert_eq!(
            visible,
            vec![
                "v0.27.0", "v0.26.18", "v0.26.17", "v0.26.16", "v0.26.15", "v0.26.14", "v0.26.13",
                "v0.26.12", "v0.26.11", "v0.26.10"
            ]
        );
    }

    #[test]
    fn processkit_wizard_versions_filter_non_semver_entries() {
        let versions = vec![
            "v1.0.1".to_string(),
            "latest".to_string(),
            "v1.0.0".to_string(),
            "main".to_string(),
            "not-a-version".to_string(),
            "v0.99.4".to_string(),
        ];

        let visible = processkit_wizard_visible_versions(&versions);

        assert_eq!(visible, vec!["v1.0.1", "v1.0.0", "v0.99.4"]);
    }

    #[test]
    fn processkit_wizard_labels_prereleases() {
        assert_eq!(
            processkit_wizard_version_label("v1.0.0-alpha.1"),
            "v1.0.0-alpha.1 (prerelease)"
        );
        assert_eq!(processkit_wizard_version_label("v0.28.3"), "v0.28.3");
    }

    #[test]
    fn explicit_prerelease_processkit_pin_is_preserved() {
        let section = resolve_processkit_section(None, Some("v1.0.0-alpha.1"), None, false, false)
            .expect("explicit prerelease pins should not need version listing");

        assert_eq!(section.version, "v1.0.0-alpha.1");
    }

    #[test]
    fn processkit_wizard_selection_writes_literal_latest_or_selected_pin() {
        let visible = vec!["v0.27.0".to_string(), "v0.26.18".to_string()];

        assert_eq!(selected_processkit_wizard_version(0, &visible), "latest");
        assert_eq!(selected_processkit_wizard_version(1, &visible), "v0.27.0");
        assert_eq!(selected_processkit_wizard_version(2, &visible), "v0.26.18");
        assert_eq!(selected_processkit_wizard_version(3, &visible), "unset");
    }
}
