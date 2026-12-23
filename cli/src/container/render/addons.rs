//! The commented text of the add-on blocks.

pub(super) fn is_ai_harness_addon_name(name: &str) -> bool {
    crate::config::AiHarness::all()
        .iter()
        .map(crate::config::AiHarness::addon_name)
        .any(|addon_name| addon_name == name)
}

pub(super) fn is_internal_audio_addon_name(name: &str) -> bool {
    name == "audio-voice"
}

pub(super) fn render_active_addon_block(
    out: &mut String,
    def: &crate::addon_loader::LoadedAddon,
    addon_tools: &crate::config::AddonToolsSection,
) {
    out.push('\n');
    out.push_str(&format!("# {}\n", addon_header_comment(def)));
    out.push_str(&format!("[addons.{}.tools]\n", def.name));

    for tool in &def.tools {
        if let Some(entry) = addon_tools.tools.get(&tool.name) {
            out.push_str(&format!(
                "{} # {}\n",
                render_tool_entry(&tool.name, entry),
                addon_tool_comment(tool)
            ));
        } else {
            out.push_str(&format!(
                "# {} # {}\n",
                active_default_tool_example(tool),
                addon_tool_comment(tool)
            ));
        }
    }

    let mut unknown_tools: Vec<_> = addon_tools
        .tools
        .keys()
        .filter(|tool_name| !def.tools.iter().any(|tool| tool.name == tool_name.as_str()))
        .collect();
    unknown_tools.sort();
    for tool_name in unknown_tools {
        out.push_str(&format!(
            "{} # custom/unknown tool entry\n",
            render_tool_entry(tool_name, &addon_tools.tools[tool_name])
        ));
    }
}

pub(super) fn render_commented_addon_block(
    out: &mut String,
    def: &crate::addon_loader::LoadedAddon,
) {
    out.push('\n');
    out.push_str(&format!("# {}\n", addon_header_comment(def)));
    out.push_str(&format!("# [addons.{}.tools]\n", def.name));
    if def.tools.is_empty() {
        out.push_str("# # no tool switches; uncomment the header to select this addon\n");
    } else {
        for tool in &def.tools {
            out.push_str(&format!(
                "# {} # {}\n",
                default_tool_example(tool),
                addon_tool_comment(tool)
            ));
        }
    }
}

pub(super) fn render_unknown_active_addon_block(
    out: &mut String,
    addon_name: &str,
    addon_tools: &crate::config::AddonToolsSection,
) {
    out.push('\n');
    out.push_str("# Selected addon not found in the loaded addon catalog.\n");
    out.push_str(&format!("[addons.{}.tools]\n", addon_name));
    let mut tool_names: Vec<_> = addon_tools.tools.keys().collect();
    tool_names.sort();
    for tool_name in tool_names {
        out.push_str(&format!(
            "{} # options: {{}}, {{ enabled = true|false }}, {{ version = \"x.y.z\" or \"latest\" }}\n",
            render_tool_entry(tool_name, &addon_tools.tools[tool_name])
        ));
    }
}

fn addon_header_comment(def: &crate::addon_loader::LoadedAddon) -> String {
    let mut text = format!("{}/{} — {}", def.category, def.name, def.description);
    if !def.requires.is_empty() {
        text.push_str(&format!("; requires {}", def.requires.join(", ")));
    }
    text
}

fn default_tool_example(tool: &crate::addon_loader::LoadedTool) -> String {
    if tool.default_enabled {
        format!("{} = {{}}", tool.name)
    } else {
        format!("{} = {{ enabled = true }}", tool.name)
    }
}

fn active_default_tool_example(tool: &crate::addon_loader::LoadedTool) -> String {
    if tool.default_enabled {
        format!("{} = {{ enabled = false }}", tool.name)
    } else {
        format!("{} = {{ enabled = true }}", tool.name)
    }
}

fn render_tool_entry(name: &str, entry: &crate::config::ToolEntry) -> String {
    match (&entry.version, entry.enabled) {
        (Some(version), Some(false)) => {
            format!("{name} = {{ version = \"{version}\", enabled = false }}")
        }
        (Some(version), _) => format!("{name} = {{ version = \"{version}\" }}"),
        (None, Some(false)) => format!("{name} = {{ enabled = false }}"),
        (None, Some(true)) => format!("{name} = {{ enabled = true }}"),
        (None, None) => format!("{name} = {{}}"),
    }
}

fn addon_tool_comment(tool: &crate::addon_loader::LoadedTool) -> String {
    let purpose = short_comment(&tool.description);
    let default = if tool.default_enabled {
        "default on"
    } else {
        "default off"
    };
    let version_options = if tool.supported_versions.is_empty() {
        "version = \"x.y.z\" or \"latest\"".to_string()
    } else {
        format!(
            "version = {} or \"latest\"",
            tool.supported_versions
                .iter()
                .map(|version| {
                    if *version == tool.default_version {
                        format!("\"{}\" (default)", version)
                    } else {
                        format!("\"{}\"", version)
                    }
                })
                .collect::<Vec<_>>()
                .join(" | ")
        )
    };
    let details =
        format!("{default}; options: {{}}, {{ enabled = true|false }}, {{ {version_options} }}");
    if purpose.is_empty() {
        details
    } else {
        format!("{purpose}; {details}")
    }
}

pub(super) fn short_comment(value: &str) -> String {
    let mut normalized = value.split_whitespace().collect::<Vec<_>>().join(" ");
    const LIMIT: usize = 110;
    if normalized.chars().count() > LIMIT {
        normalized = normalized.chars().take(LIMIT - 1).collect::<String>();
        normalized.push('…');
    }
    normalized
}
