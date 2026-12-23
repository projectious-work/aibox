//! Which add-on tools and versions a new project gets.

use anyhow::Result;

// ---------------------------------------------------------------------------
// Addon resolution: requires expansion, default tools, version overrides
// ---------------------------------------------------------------------------

/// Parse a single `--addon-tool addon:tool=version` CLI flag value into
/// its three components. Pure function so it's unit-testable.
///
/// Examples:
/// - `python:python=3.14` → `("python", "python", "3.14")`
/// - `node:pnpm=10` → `("node", "pnpm", "10")`
fn parse_addon_tool_override(s: &str) -> Result<(String, String, String)> {
    let (addon_tool, version) = s.split_once('=').ok_or_else(|| {
        anyhow::anyhow!(
            "--addon-tool '{}' is missing '=<version>'. Expected format: addon:tool=version",
            s
        )
    })?;
    let (addon, tool) = addon_tool.split_once(':').ok_or_else(|| {
        anyhow::anyhow!(
            "--addon-tool '{}' is missing the addon prefix. Expected format: addon:tool=version",
            s
        )
    })?;
    if addon.is_empty() || tool.is_empty() || version.is_empty() {
        anyhow::bail!(
            "--addon-tool '{}' has an empty component. Expected format: addon:tool=version",
            s
        );
    }
    Ok((addon.to_string(), tool.to_string(), version.to_string()))
}

/// Map of `addon -> tool -> version` overrides built from the
/// repeated `--addon-tool` flag values. Used by both the interactive
/// resolver (to skip prompts when a version is already pinned) and
/// the populator (to override the default version).
type ToolOverrides = std::collections::HashMap<String, std::collections::HashMap<String, String>>;

pub(super) fn build_tool_overrides(values: &[String]) -> Result<ToolOverrides> {
    let mut out: ToolOverrides = std::collections::HashMap::new();
    for v in values {
        let (addon, tool, version) = parse_addon_tool_override(v)?;
        out.entry(addon).or_default().insert(tool, version);
    }
    Ok(out)
}

/// Build the `[addons.<name>.tools]` section for a single addon at
/// init time. Populates every `default_enabled` tool at the addon's
/// `default_version`, with three layered override sources (later wins):
///
/// 1. Addon's `default_version`
/// 2. Interactive picker — only when `interactive == true` AND the
///    tool has more than one entry in `supported_versions` AND no
///    explicit override is set
/// 3. `--addon-tool addon:tool=version` CLI flag (highest priority,
///    suppresses the interactive picker for that tool)
///
/// Tools that are NOT `default_enabled` are skipped entirely. Users
/// who want them can edit `aibox.toml` directly afterwards (the
/// `aibox describe addon <name>` command lists them).
pub(super) fn populate_addon_tools(
    addon_name: &str,
    overrides_for_addon: Option<&std::collections::HashMap<String, String>>,
    interactive: bool,
) -> Result<crate::config::AddonToolsSection> {
    use crate::config::{AddonToolsSection, ToolEntry};
    use std::collections::HashMap;

    let mut tools: HashMap<String, ToolEntry> = HashMap::new();

    let Some(loaded) = crate::addon_loader::get_addon(addon_name) else {
        // Unknown addon — caller will surface this elsewhere; we just
        // return an empty section so the rest of init can proceed.
        return Ok(AddonToolsSection {
            tools,
            ..Default::default()
        });
    };

    for tool in &loaded.tools {
        if !tool.default_enabled {
            continue;
        }

        // Highest priority: explicit CLI override.
        let override_version = overrides_for_addon.and_then(|m| m.get(&tool.name)).cloned();

        // Second priority: interactive picker (only when there's a
        // real choice and the user hasn't pinned via the CLI).
        let picked_version =
            if override_version.is_none() && interactive && tool.supported_versions.len() > 1 {
                // Build version list: "latest" first, then supported versions
                // with the default marked.
                let default_idx = tool
                    .supported_versions
                    .iter()
                    .position(|v| v == &tool.default_version)
                    .unwrap_or(0);
                let mut items: Vec<String> = vec!["latest (always track newest)".to_string()];
                items.extend(tool.supported_versions.iter().enumerate().map(|(i, v)| {
                    if i == default_idx {
                        format!("{} (default)", v)
                    } else {
                        v.clone()
                    }
                }));
                // Default selection: the pinned default version (offset by 1
                // because "latest" is prepended).
                let idx = dialoguer::Select::new()
                    .with_prompt(format!("{}.{} version", addon_name, tool.name))
                    .items(&items)
                    .default(default_idx + 1)
                    .interact()?;
                if idx == 0 {
                    Some("latest".to_string())
                } else {
                    Some(tool.supported_versions[idx - 1].clone())
                }
            } else {
                None
            };

        // Default version as the floor.
        let version = override_version
            .or(picked_version)
            .unwrap_or_else(|| tool.default_version.clone());

        // Empty string means "no separate version" (e.g. rustfmt is part
        // of the rustup toolchain and has no independent version pin).
        // Represent this as None so the TOML serialises as `tool = {}`.
        let version_opt = if version.is_empty() {
            None
        } else {
            Some(version)
        };
        tools.insert(
            tool.name.clone(),
            ToolEntry {
                version: version_opt,
                enabled: None,
            },
        );
    }

    Ok(AddonToolsSection {
        tools,
        ..Default::default()
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    // ── parse_addon_tool_override / build_tool_overrides ────────────────────

    #[test]
    fn parse_addon_tool_override_happy_path() {
        let (a, t, v) = parse_addon_tool_override("python:python=3.14").unwrap();
        assert_eq!(a, "python");
        assert_eq!(t, "python");
        assert_eq!(v, "3.14");
    }

    #[test]
    fn parse_addon_tool_override_handles_dotted_versions() {
        let (a, t, v) = parse_addon_tool_override("node:pnpm=10.5.0").unwrap();
        assert_eq!(a, "node");
        assert_eq!(t, "pnpm");
        assert_eq!(v, "10.5.0");
    }

    #[test]
    fn parse_addon_tool_override_rejects_missing_equals() {
        let err = parse_addon_tool_override("python:python").unwrap_err();
        assert!(format!("{}", err).contains("=<version>"));
    }

    #[test]
    fn parse_addon_tool_override_rejects_missing_colon() {
        let err = parse_addon_tool_override("python=3.14").unwrap_err();
        assert!(format!("{}", err).contains("addon prefix"));
    }

    #[test]
    fn parse_addon_tool_override_rejects_empty_components() {
        assert!(parse_addon_tool_override(":python=3.14").is_err());
        assert!(parse_addon_tool_override("python:=3.14").is_err());
        assert!(parse_addon_tool_override("python:python=").is_err());
    }

    #[test]
    fn build_tool_overrides_groups_by_addon() {
        let raw = vec![
            "python:python=3.14".to_string(),
            "python:uv=0.8".to_string(),
            "node:node=20".to_string(),
        ];
        let map = build_tool_overrides(&raw).unwrap();
        assert_eq!(map["python"]["python"], "3.14");
        assert_eq!(map["python"]["uv"], "0.8");
        assert_eq!(map["node"]["node"], "20");
        assert_eq!(map.len(), 2);
    }

    #[test]
    fn build_tool_overrides_propagates_parse_error() {
        let raw = vec!["bogus".to_string()];
        assert!(build_tool_overrides(&raw).is_err());
    }
}
