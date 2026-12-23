//! The layout of the written file.

use crate::config::AiboxConfig;
use crate::container::render::addons::is_ai_harness_addon_name;
use crate::container::render::addons::is_internal_audio_addon_name;
use crate::container::render::addons::render_active_addon_block;
use crate::container::render::addons::render_commented_addon_block;
use crate::container::render::addons::render_unknown_active_addon_block;
use crate::container::render::sections::render_ai_execution_section;
use crate::container::render::sections::render_ai_harness_detail_catalog;
use crate::container::render::sections::render_ai_mcp_section;
use crate::container::render::sections::render_ai_model_provider_catalog;
use crate::container::render::sections::render_audio_section;
use crate::container::render::sections::render_latex_section;
use crate::container::render::skills::render_skill_array;
use crate::container::render::skills::skill_catalog_entries_for_comments;
use crate::container::render::values::toml_string_array;
use crate::container::render::values::toml_string_list;
use crate::container::render::values::toml_string_value;

/// Serialize config to TOML with comprehensive comments.
pub(crate) fn serialize_config_with_comments(config: &AiboxConfig) -> String {
    let mut out = String::new();
    let sep = "# =============================================================================\n";

    // File header
    out.push_str(sep);
    out.push_str("# aibox.toml — single source of truth for your aibox project.\n");
    out.push_str(
        "# All .devcontainer/ files are generated from this. Edit here, run `aibox apply`.\n",
    );
    out.push_str(
        "# Reference: https://projectious-work.github.io/aibox/docs/reference/configuration\n",
    );
    out.push_str(sep);
    out.push('\n');

    // Object header + [aibox] section
    out.push_str("# Object identity. These root keys mirror Kubernetes-style resource files:\n");
    out.push_str(
        "# apiVersion selects the aibox config API; kind is currently always Workspace.\n",
    );
    out.push_str(&format!("apiVersion = \"{}\"\n", config.api_version));
    out.push_str(&format!("kind       = \"{}\"\n", config.kind));
    out.push('\n');
    out.push_str("[aibox]\n");
    out.push_str(&format!(
        "project_name = {:20} # Human-readable project name; defaults to container.name\n",
        format!("\"{}\"", config.aibox.project_name)
    ));
    out.push_str(&format!(
        "profile      = \"{}\"       # Usage profile. Options: human-dev, headless-runner\n",
        config.aibox.profile
    ));

    // [container] section
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [container] — runtime and build configuration\n");
    out.push_str(sep);
    out.push_str("[container]\n");
    out.push_str(&format!(
        "name     = {:20} # Container name used by docker/podman\n",
        format!("\"{}\"", config.container.name)
    ));
    out.push_str(&format!(
        "hostname = {:20} # Hostname visible inside the container\n",
        format!("\"{}\"", config.container.hostname)
    ));

    // user — active if non-root, commented if root
    if config.container.user != "root" {
        out.push_str(&format!(
            "user     = {:20} # User inside the container (controls mount paths)\n",
            format!("\"{}\"", config.container.user)
        ));
    } else {
        out.push_str("# user     = \"root\"               # User inside the container. Options: root, aibox, or any username\n");
        out.push_str("#                                  # Controls mount paths (e.g. /root vs /home/<user>/.vim)\n");
    }

    out.push('\n');
    out.push_str("[container.image]\n");
    out.push_str(&format!(
        "release_version = \"{}\"       # Target base image version. Use \"latest\" to resolve newest published image on apply.\n",
        config.container.image.version
    ));
    out.push_str(&format!(
        "base            = \"{}\"          # Published base image flavor. Options: debian\n",
        config.container.image.base
    ));

    out.push('\n');
    out.push_str("[container.paths]\n");
    out.push_str(&format!(
        "devcontainer_json     = \"{}\"\n",
        config.container.paths.devcontainer_json
    ));
    out.push_str(&format!(
        "docker_compose        = \"{}\"\n",
        config.container.paths.docker_compose
    ));
    out.push_str(&format!(
        "docker_compose_override = \"{}\"\n",
        config.container.paths.docker_compose_override
    ));
    out.push_str(&format!(
        "dockerfile            = \"{}\"\n",
        config.container.paths.dockerfile
    ));
    out.push_str(&format!(
        "dockerfile_local      = \"{}\"\n",
        config.container.paths.dockerfile_local
    ));
    out.push_str(&format!(
        "local_env             = \"{}\"  # Generated from .aibox-local.toml for docker compose env_file\n",
        config.container.paths.local_env
    ));

    // --- Lifecycle ---
    out.push_str("\n# --- Lifecycle ---\n");
    out.push_str("[container.lifecycle]\n");
    if let Some(cmd) = &config.container.lifecycle.post_create_command {
        out.push_str(&format!(
            "post_create_command = {:20} # Shell command run once after container first starts\n",
            format!("\"{}\"", cmd)
        ));
    } else {
        out.push_str("# post_create_command = \"npm install\"  # Shell command run once after container first starts\n");
    }
    if config.container.lifecycle.keepalive {
        out.push_str("keepalive = true               # Send periodic DNS keepalive for idle network timeouts\n");
    } else {
        out.push_str("# keepalive           = true           # Send periodic DNS keepalive for idle network timeouts\n");
    }
    out.push_str("\n# --- Resource pressure warnings (`aibox doctor`) ---\n");
    out.push_str("# [container.resource_thresholds]\n");
    out.push_str(
        "# memory_mib_warn = 4096       # Optional warning limit for cgroup memory usage in MiB\n",
    );
    out.push_str(
        "# process_count_warn = 400     # Optional warning limit for total live processes; 0 disables\n",
    );
    if config.processkit_enabled() {
        out.push_str(
            "# processkit_mcp_python_warn = 50  # Optional warning limit for live Python MCP server processes; 0 disables\n",
        );
    }
    out.push_str(
        "# oom_kill_warn = 0            # Optional warning threshold for cgroup OOM kill count\n",
    );
    if config
        .container
        .resource_thresholds
        .memory_mib_warn
        .is_some()
        || config.container.resource_thresholds.process_count_warn != Some(400)
        || config
            .container
            .resource_thresholds
            .processkit_mcp_python_warn
            != Some(50)
        || config.container.resource_thresholds.oom_kill_warn != Some(0)
    {
        out.push_str("[container.resource_thresholds]\n");
        if let Some(value) = config.container.resource_thresholds.memory_mib_warn {
            out.push_str(&format!("memory_mib_warn = {}\n", value));
        }
        if let Some(value) = config.container.resource_thresholds.process_count_warn {
            out.push_str(&format!("process_count_warn = {}\n", value));
        }
        if config.processkit_enabled()
            && let Some(value) = config
                .container
                .resource_thresholds
                .processkit_mcp_python_warn
        {
            out.push_str(&format!("processkit_mcp_python_warn = {}\n", value));
        }
        if let Some(value) = config.container.resource_thresholds.oom_kill_warn {
            out.push_str(&format!("oom_kill_warn = {}\n", value));
        }
    }
    render_audio_section(&mut out, config, sep);
    render_latex_section(&mut out, config, sep);
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [integrations.github] — GitHub CLI backed HTTPS git credentials\n");
    out.push_str(sep);
    out.push_str(
        "# credential_helper: auto enables when git-ui.gh is installed; gh forces it; none removes it.\n",
    );
    out.push_str(
        "# Tokens are never written to git config; Git uses `gh auth git-credential` as the authoritative GitHub HTTPS helper.\n",
    );
    out.push_str("[integrations.github]\n");
    out.push_str(&format!(
        "credential_helper = \"{}\"  # options: auto, gh, none\n",
        config.integrations.github.credential_helper
    ));
    if !config.container.environment.is_empty() {
        out.push_str(
            "\n# Team-shared environment variables. Put secrets in .aibox-local.toml instead.\n",
        );
        out.push_str("[container.environment]\n");
        let mut keys: Vec<_> = config.container.environment.keys().collect();
        keys.sort();
        for key in keys {
            out.push_str(&format!(
                "{} = \"{}\"\n",
                key, config.container.environment[key]
            ));
        }
    }
    if !config.container.extra_volumes.is_empty() {
        out.push_str(
            "\n# Additional team-shared bind mounts. Put personal mounts in .aibox-local.toml.\n",
        );
        for volume in &config.container.extra_volumes {
            out.push_str("[[container.extra_volumes]]\n");
            out.push_str(&format!("source = \"{}\"\n", volume.source));
            out.push_str(&format!("target = \"{}\"\n", volume.target));
            if volume.read_only {
                out.push_str("read_only = true\n");
            } else {
                out.push_str("# read_only = true\n");
            }
            out.push('\n');
        }
    }

    out.push('\n');
    out.push_str(sep);
    out.push_str("# [context]\n");
    out.push_str(sep);
    if config.processkit_enabled() {
        out.push_str("# mode: processkit installs the project context layer.\n");
        out.push_str("[context]\n");
        out.push_str("mode = \"processkit\"\n");
        out.push_str(&format!(
            "packages = {}\n",
            toml_string_array(&config.context.packages)
        ));
    } else {
        out.push_str("[context]\n");
        out.push_str("mode = \"harness-only\"\n");
    }

    if config.processkit_enabled() {
        // [skills] section
        out.push('\n');
        out.push_str(sep);
        out.push_str("# [skills] — processkit skill catalog\n");
        out.push_str(sep);
        out.push_str("# Each known skill appears once. Uncomment a line to enable that skill;\n");
        out.push_str("# comment it out (leading `#`) to disable. Core skills are always\n");
        out.push_str("# installed; disabling one only triggers a doctor warning.\n");
        out.push_str("[skills]\n");
        let skill_catalog = skill_catalog_entries_for_comments(config);
        render_skill_array(&mut out, "enabled", &config.skills.include, &skill_catalog);
    }

    // [addons] section
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [addons] — language runtimes and tool bundles\n");
    out.push_str(sep);
    out.push_str("# Each addon installs a tool set into the container at build time.\n");
    out.push_str("# Selected addons land here pre-populated with default-enabled tools at\n");
    out.push_str("# their default versions; edit the version strings to switch.\n");
    out.push_str("#\n");
    out.push_str("# Version strings:\n");
    out.push_str("#   \"1.2.3\"  — pin to a specific version\n");
    out.push_str("#   \"latest\" — always install the newest version (skips pinning)\n");
    out.push_str("#   \"\"       — use the addon's built-in default version\n");
    out.push_str("#\n");
    out.push_str("# Run `aibox get addon` to see all available addons.\n");
    out.push_str(
        "# Run `aibox describe addon <name>` to see every supported tool/version per addon.\n",
    );
    out.push_str("#\n");
    out.push_str("# To add an addon after init, edit this file and re-run `aibox apply`,\n");
    out.push_str(
        "# or use `aibox set addon <name>` (which also pulls in transitive `requires`).\n",
    );
    out.push_str("#\n");
    out.push_str(
        "# Addon catalog — uncomment/comment one block header to enable or remove an addon.\n",
    );
    out.push_str(&format!(
        "# Addon catalog fingerprint: {}\n",
        crate::addon_loader::catalog_fingerprint()
    ));
    out.push_str(
        "# Inside an enabled addon, omitted default-enabled tools stay enabled. Uncomment\n",
    );
    out.push_str(
        "# a tool line to pin a version, enable an off-by-default tool, or disable a default-on tool.\n",
    );
    out.push_str("#\n");
    let mut catalog: Vec<_> = crate::addon_loader::all_addons().iter().collect();
    catalog.sort_by(|a, b| {
        a.category
            .cmp(&b.category)
            .then_with(|| a.name.cmp(&b.name))
    });
    let selected_addons = &config.addons.addons;
    let mut catalog_names = std::collections::BTreeSet::new();
    let mut current_category: Option<&str> = None;
    for def in &catalog {
        catalog_names.insert(def.name.as_str());
        if is_internal_audio_addon_name(&def.name)
            && selected_addons
                .get(&def.name)
                .is_none_or(|addon_tools| addon_tools.tools.is_empty())
        {
            continue;
        }
        if is_ai_harness_addon_name(&def.name)
            || (def.category == "AI Providers" && !selected_addons.contains_key(&def.name))
        {
            continue;
        }
        if current_category != Some(def.category.as_str()) {
            current_category = Some(def.category.as_str());
            out.push_str(&format!(
                "\n# ---- {} ------------------------------------------------------------\n",
                def.category
            ));
        }
        if let Some(addon_tools) = selected_addons.get(&def.name) {
            render_active_addon_block(&mut out, def, addon_tools);
        } else {
            render_commented_addon_block(&mut out, def);
        }
    }
    let mut unknown_selected: Vec<_> = selected_addons
        .keys()
        .filter(|name| {
            !catalog_names.contains(name.as_str())
                && !is_ai_harness_addon_name(name)
                && !is_internal_audio_addon_name(name)
        })
        .collect();
    unknown_selected.sort();
    for addon_name in unknown_selected {
        render_unknown_active_addon_block(&mut out, addon_name, &selected_addons[addon_name]);
    }

    // [ai] section
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [ai] — AI agent harnesses and model providers\n");
    out.push_str(sep);
    out.push_str("# Harnesses: CLI tools installed in the container.\n");
    out.push_str("# Harness (CLI tool)          Config value   Provider (API key)\n");
    out.push_str("# Claude Code                 claude         Anthropic\n");
    out.push_str("# OpenAI Codex                codex          OpenAI\n");
    out.push_str("# Gemini CLI                  gemini         Google\n");
    out.push_str("# Aider                       aider          any (multi-provider)\n");
    out.push_str("# Continue                    continue       any (multi-provider)\n");
    out.push_str("# Cursor                      cursor         any (host-side IDE)\n");
    out.push_str("# GitHub Copilot              copilot        (uses GITHUB_TOKEN)\n");
    out.push_str("# OpenCode                    opencode       any (multi-provider)\n");
    out.push_str("# Hermes                      hermes         any (multi-provider)\n");
    out.push_str("# Tau                         tau            any (multi-provider)\n");
    out.push_str("#\n");
    out.push_str("# Harnesses are configured by the ordered `harnesses` list below.\n");
    out.push_str("# The list order is the tmux/layout order: 1st, 2nd, 3rd harness.\n");
    out.push_str("#\n");
    out.push_str(
        "# Model providers (optional): declare which API key/base URL env vars are available.\n",
    );
    out.push_str("# Provider     Config value   API key env         Base URL env\n");
    out.push_str("# Anthropic    anthropic      ANTHROPIC_API_KEY   ANTHROPIC_BASE_URL\n");
    out.push_str("# OpenAI       openai         OPENAI_API_KEY      OPENAI_BASE_URL\n");
    out.push_str("# Google       google         GEMINI_API_KEY      GEMINI_BASE_URL\n");
    out.push_str("# Mistral      mistral        MISTRAL_API_KEY     MISTRAL_BASE_URL\n");
    out.push_str("#\n");
    out.push_str("# Alias used by some tools: OPENAI_API_BASE (OpenAI).\n");
    out.push_str("[ai]\n");
    render_ai_model_provider_catalog(&mut out, &config.ai.model_providers);
    render_ai_harness_detail_catalog(&mut out, config);
    render_ai_execution_section(&mut out, config);

    out.push('\n');
    out.push_str("[ai.agents]\n");
    out.push_str(&format!(
        "canonical     = \"{}\"\n",
        config.ai.agents.canonical
    ));
    let mode_str = match config.ai.agents.provider_mode {
        crate::config::AgentsProviderMode::Pointer => "pointer",
        crate::config::AgentsProviderMode::Full => "full",
    };
    out.push_str(&format!(
        "provider_mode = \"{}\"  # options: pointer, full\n",
        mode_str
    ));
    render_ai_mcp_section(&mut out, config, sep);

    if config.processkit_enabled() {
        // [processkit] section
        out.push('\n');
        out.push_str(sep);
        out.push_str("# [processkit] — content layer source (skills, primitives, processes)\n");
        out.push_str(sep);
        out.push_str("# processkit ships the skills and primitives that aibox installs into the\n");
        out.push_str(
            "# project. The default upstream is the canonical projectious-work/processkit\n",
        );
        out.push_str(
            "# repo. Companies can fork processkit and have their projects consume the fork\n",
        );
        out.push_str("# by changing `source` to point at their fork.\n");
        out.push_str("#\n");
        out.push_str(
            "# `version` is the git tag of the processkit source to consume. Special values:\n",
        );
        out.push_str(
            "#   \"unset\"  — no version pinned yet; processkit content is not installed.\n",
        );
        out.push_str(
            "#   \"latest\" — resolve to the newest available tag at every `aibox apply`.\n",
        );
        out.push_str("[processkit]\n");
        out.push_str(&format!("source   = \"{}\"\n", config.processkit.source));
        out.push_str(&format!("version  = \"{}\"\n", config.processkit.version));
        out.push_str(&format!("src_path = \"{}\"\n", config.processkit.src_path));
        match &config.processkit.branch {
            Some(branch) => out.push_str(&format!("branch   = \"{}\"\n", branch)),
            None => out.push_str(
                "# branch = \"main\"   # optional — for tracking a moving branch (discouraged)\n",
            ),
        }
        out.push_str("#\n");
        out.push_str(
            "# Optional release-asset URL template for non-GitHub hosts (Gitea, GitLab,\n",
        );
        out.push_str("# self-hosted). When unset, the fetcher uses the GitHub-style default:\n");
        out.push_str("#   {source}/releases/download/{version}/{name}-{version}.tar.gz\n");
        out.push_str("# Placeholders: {source} (.git stripped), {version}, {org}, {name}.\n");
        match &config.processkit.release_asset_url_template {
            Some(t) => out.push_str(&format!("release_asset_url_template = \"{}\"\n", t)),
            None => out.push_str("# release_asset_url_template = \"https://gitea.example.com/{org}/{name}/releases/download/{version}/payload.tar.gz\"\n"),
        }
        out.push('\n');
        out.push_str("[processkit.context]\n");
        out.push_str(&format!(
            "schema_version = {:12} # Context schema version — updated automatically by `aibox apply`\n",
            format!("\"{}\"", config.processkit.context.schema_version)
        ));
    }

    // [customization] section
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [customization] — color theme, shell prompt, and tmux layout\n");
    out.push_str(sep);
    out.push_str("# Theme is applied consistently across tmux, Vim, Yazi, lazygit, and bat.\n");
    out.push_str("# Theme families (37 total):\n");
    out.push_str(
        "#   Multi-variant: ayu, borland, catppuccin, dracula, everforest, github, gruvbox,\n",
    );
    out.push_str("#     kanagawa, material, min, mono, night-owl, one-dark, projectious,\n");
    out.push_str("#     rose-pine, slack, solarized, tokyo-night, vitesse, vscode, contrast,\n");
    out.push_str("#     contrast-mono, norton, phosphor\n");
    out.push_str("#   Single-mode: andromeeda, aurora-x, houston, laserwave,\n");
    out.push_str("#     monokai, moonlight, nord, plastic, poimandres, red,\n");
    out.push_str("#     snazzy, synthwave-84, vesper\n");
    out.push_str("[customization]\n");
    // Always emit the family form. If the user had a legacy concrete name and
    // has not yet run `aibox apply --standardize-config`, the family is already
    // correct (the deserializer derived it). The legacy lock is runtime-only.
    out.push_str(&format!("theme  = \"{}\"\n", config.customization.theme));
    out.push_str("# Light/dark variant. `auto` follows host OS appearance when detectable.\n");
    out.push_str("# Single-mode families reject an incompatible explicit mode.\n");
    out.push_str("# Options: auto | light | dark\n");
    out.push_str(&format!("mode   = \"{}\"\n", config.customization.mode));
    out.push_str("# Optional alternate variant override (per family). Default = unset.\n");
    out.push_str("#   ayu: \"mirage\"           catppuccin: \"macchiato\" | \"frappe\"\n");
    out.push_str(
        "#   dracula: \"soft\"         github: \"dimmed\" | \"high-contrast-dark\" | \"high-contrast-light\"\n",
    );
    out.push_str(
        "#   kanagawa: \"dragon\"      material: \"ocean\" | \"palenight\" | \"darker\"\n",
    );
    out.push_str("#   rose-pine: \"moon\"       slack: \"ochin\"\n");
    out.push_str("#   tokyo-night: \"storm\"    vitesse: \"black\"\n");
    out.push_str("#   projectious: \"deep\" | \"high-contrast-dark\" | \"high-contrast-light\"\n");
    out.push_str("#   contrast, contrast-mono: \"max\"\n");
    out.push_str("#   borland, norton, phosphor: \"classic\" | \"optimized\"\n");
    if let Some(ref v) = config.customization.variant {
        out.push_str(&format!("variant = \"{v}\"\n"));
    } else {
        out.push_str("# variant = \"<name>\"\n");
    }
    out.push_str("# Font-decoration channel: auto | full | standard | minimal | none.\n");
    out.push_str("# Mono/high-contrast themes require standard or stronger; max requires full.\n");
    out.push_str(&format!(
        "emphasis = \"{}\"\n",
        config.customization.emphasis
    ));
    out.push_str("# Starship prompt preset.\n");
    out.push_str("# Options: default | plain | minimal | nerd-font | pastel | powerline-pastel | bracketed | arrow\n");
    out.push_str("# ASCII sketches:\n");
    out.push_str("#   default          ~/repo main +2  py3.13  2s\n");
    out.push_str("#                    >\n");
    out.push_str("#   plain            ~/repo main +2\n");
    out.push_str("#                    >\n");
    out.push_str("#   minimal          ~/repo main\n");
    out.push_str("#                    >\n");
    out.push_str("#   nerd-font        [os] ~/repo main +2 py rs js go 2s\n");
    out.push_str("#                    >\n");
    out.push_str("#   pastel           ( ~/repo )>( main +2 )>( py rs js go ) 2s >\n");
    out.push_str("#   powerline-pastel ( ~/repo )>( main +2 )>( py rs js go ) 2s >\n");
    out.push_str("#   bracketed        ~/repo [main] [+2] [py3.13]\n");
    out.push_str("#                    >\n");
    out.push_str("#   arrow            > ~/repo > main +2 > 2s\n");
    out.push_str("#                    >\n");
    out.push_str(&format!("prompt = \"{}\"\n", config.customization.prompt));
    out.push_str("# Default tmux layout. Options: dev | focus | cowork | ai\n");
    out.push_str("# Layout sketches, one screen each:\n");
    out.push_str("# +---- ai ----+  +--- dev ----+  +-- focus --+  +-- cowork -+\n");
    out.push_str("# |files|ai1  |  |files|shell|  |  files     |  |files|shell|\n");
    out.push_str("# |     |     |  |-----|     |  +-----------+  |     |     |\n");
    out.push_str("# |     |     |  |ai1  |     |  ai1 ai2 ... |  +-----------+\n");
    out.push_str("# +-----------+  +-----------+  +-----------+  ai1 ai2 ...\n");
    out.push_str(
        "# Extra windows: ai holds additional harnesses; lazygit and shell open when enabled.\n",
    );
    out.push_str(&format!("layout = \"{}\"\n", config.customization.layout));
    out.push('\n');
    out.push_str("# Optional semantic role overrides. Attribute values are space-separated.\n");
    out.push_str("# Roles include code_comment, code_invalid, status_error, search_current,\n");
    out.push_str("# active_foreground, git_untracked, and the other documented semantic roles.\n");
    out.push_str("[customization.emphasis_overrides]\n");
    for (role, attributes) in &config.customization.emphasis_overrides {
        out.push_str(&format!("{} = {}\n", role, toml_string_value(attributes)));
    }
    if config.customization.emphasis_overrides.is_empty() {
        out.push_str("# code_comment = \"italic dim\"\n");
        out.push_str("# status_error = \"bold underline\"\n");
    }
    out.push('\n');
    out.push_str(
        "# tmux runtime options. `layout` may override [customization].layout for tmux only.\n",
    );
    out.push_str("[customization.tmux]\n");
    out.push_str(&format!(
        "prefix = \"{}\"\n",
        config.customization.tmux.prefix
    ));
    out.push_str(&format!(
        "session_name = \"{}\"\n",
        config.tmux_session_name()
    ));
    out.push('\n');
    out.push_str("# tmux terminal/tab title. The runtime attention helper updates the\n");
    out.push_str("# @aibox_attention_* tmux options used by this format.\n");
    out.push_str("# Placeholders: {state_symbol}, {state}, {project}, {session}, {window},\n");
    out.push_str("# {window_index}, {pane}, {directory}, {directory_path}, {repository},\n");
    out.push_str("# {branch}, {harness}, {agent}, {agent_suffix}, {task}, {message}, {elapsed}.\n");
    out.push_str("[customization.tmux.title]\n");
    out.push_str(&format!(
        "enabled = {}\n",
        config.customization.tmux.title.enabled
    ));
    out.push_str(&format!(
        "format = {}\n",
        toml_string_value(&config.customization.tmux.title.format)
    ));
    out.push_str(&format!(
        "max-length = {}\n",
        config.customization.tmux.title.max_length
    ));
    out.push_str(&format!(
        "directory-style = {}  # basename | abbreviated | full\n",
        toml_string_value(&config.customization.tmux.title.directory_style)
    ));
    out.push_str(&format!(
        "repository-style = {}  # basename | full (owner/repository)\n",
        toml_string_value(&config.customization.tmux.title.repository_style)
    ));
    out.push_str(&format!(
        "agent-style = {}  # basename (model) | full (model + reasoning effort)\n",
        toml_string_value(&config.customization.tmux.title.agent_style)
    ));
    out.push_str(&format!(
        "done-ttl-seconds = {}\n",
        config.customization.tmux.title.done_ttl_seconds
    ));
    out.push_str(&format!(
        "message-max-length = {}\n",
        config.customization.tmux.title.message_max_length
    ));
    out.push_str("\n[customization.tmux.title.states]\n");
    let title_states = &config.customization.tmux.title.states;
    out.push_str(&format!(
        "working = {}\n",
        toml_string_value(&title_states.working)
    ));
    out.push_str(&format!(
        "question = {}\n",
        toml_string_value(&title_states.question)
    ));
    out.push_str(&format!(
        "done = {}\n",
        toml_string_value(&title_states.done)
    ));
    out.push_str(&format!(
        "error = {}\n",
        toml_string_value(&title_states.error)
    ));
    out.push_str(&format!(
        "idle = {}\n",
        toml_string_value(&title_states.idle)
    ));
    out.push_str("\n[customization.tmux.notifications]\n");
    out.push_str(&format!(
        "enabled = {}  # terminal attention notifications; opt-in\n",
        config.customization.tmux.notifications.enabled
    ));
    out.push_str(&format!(
        "protocol = {}  # osc-9 | bell\n",
        toml_string_value(&config.customization.tmux.notifications.protocol)
    ));
    out.push_str(&format!(
        "states = {}\n",
        toml_string_array(&config.customization.tmux.notifications.states)
    ));
    out.push_str(&format!(
        "include-message = {}\n",
        config.customization.tmux.notifications.include_message
    ));
    out.push('\n');
    out.push_str("# tmux status presentation.\n");
    out.push_str("# - extended: full aibox themed status (legacy alias: powerline)\n");
    out.push_str("# - plain: minimal tmux-native status text\n");
    out.push_str("# - disabled: turn the tmux status line off\n");
    out.push_str("[customization.tmux.status]\n");
    out.push_str(&format!(
        "mode = \"{}\"  # extended | plain | disabled (legacy: powerline -> extended)\n",
        config.customization.tmux.status.mode
    ));
    out.push('\n');
    out.push_str("[customization.tmux.status.layout]\n");
    out.push_str("# Row lists are ordered. Removing a name disables that status element.\n");
    out.push_str("# Allowed line1-left entries:\n");
    out.push_str("# - session: current tmux session name and prefix/copy-mode state\n");
    out.push_str("# - windows: tmux window list\n");
    out.push_str("#\n");
    out.push_str("# Allowed line1-right / line2-left / line2-right entries:\n");
    out.push_str("# - aibox_log: aibox log health counts\n");
    out.push_str("# - aibox_oom: cgroup OOM kill counters\n");
    out.push_str("# - aibox_proc: live process count versus configured process warning limit\n");
    out.push_str("# - aibox_ai: detected AI-agent/runtime process count\n");
    if config.processkit_enabled() {
        out.push_str("# - aibox_mcp: processkit/MCP daemon and server process status\n");
        out.push_str("# - aibox_mig: pending processkit migration count\n");
    }
    out.push_str("# - weather: weather segment from tmux-powerkit\n");
    out.push_str("# - uptime: container uptime\n");
    out.push_str("# - datetime: local date/time\n");
    out.push_str("# - git: current repository branch/status\n");
    out.push_str("# - github: GitHub/repository integration status\n");
    out.push_str("# - kubernetes: Kubernetes context/status\n");
    out.push_str("# - terraform: Terraform/OpenTofu workspace/status\n");
    out.push_str("# - cloud: local cloud CLI/context status\n");
    out.push_str(
        "# - cloudstatus: networked public provider status checks; opt-in, not enabled by default\n",
    );
    out.push_str("# - hostname: container hostname\n");
    out.push_str("# - externalip: detected external IP\n");
    out.push_str("# - ssh: SSH agent/key status\n");
    out.push_str("# - netspeed: network throughput\n");
    out.push_str("# - ping: network latency\n");
    out.push_str("# - cpu: CPU usage\n");
    out.push_str("# - loadavg: system load average\n");
    out.push_str("# - memory: memory usage\n");
    out.push_str("# - swap: swap usage\n");
    out.push_str("# - disk: disk usage\n");
    out.push_str("# - gpu: GPU status when available\n");
    out.push_str("# - modelstatus_<provider>: per-provider AI status segment; explicit layout entries render even when model-provider auto-add is off\n");
    let layout = crate::tmux::resolved_tmux_status_layout(config);
    out.push_str(&format!(
        "line1-left = [{}]\n",
        toml_string_list(&layout.line1_left)
    ));
    out.push_str(&format!(
        "line1-right = [{}]\n",
        toml_string_list(&layout.line1_right)
    ));
    out.push_str(&format!(
        "line2-left = [{}]\n",
        toml_string_list(&layout.line2_left)
    ));
    out.push_str(&format!(
        "line2-right = [{}]\n",
        toml_string_list(&layout.line2_right)
    ));
    out.push('\n');
    out.push_str("[customization.tmux.status.labels]\n");
    out.push_str(
        "# Visible headers/icons for status segments. Layout controls which segments appear;\n",
    );
    out.push_str("# this section controls how those segments are labeled once rendered.\n");
    out.push_str(
        "# Values may be plain ASCII labels or symbols. ASCII is safest across terminals;\n",
    );
    out.push_str(
        "# Nerd Font / Powerline symbols are compact but require the user's terminal font.\n",
    );
    out.push_str("# Practical symbol candidates from Nerd Fonts. Keep icons distinct across\n");
    out.push_str("# configured PowerKit segments so adjacent status cells remain scannable.\n");
    out.push_str("# aibox-log: aibox log info/warn/error counter header.\n");
    out.push_str("# aibox-oom: cgroup OOM event/kill counter header.\n");
    out.push_str("# aibox-proc: process/thread count header.\n");
    out.push_str("# aibox-ai: active AI-agent process count header.\n");
    if config.processkit_enabled() {
        out.push_str("# aibox-mcp: processkit/MCP topology header.\n");
        out.push_str("# aibox-mig: pending processkit migration count header.\n");
    }
    out.push_str("# kubernetes: Kubernetes segment icon/header.\n");
    out.push_str(
        "# cloud/cloud-aws/cloud-gcp/cloud-azure/cloud-multi: local cloud context icons.\n",
    );
    out.push_str("# uptime: container uptime icon/header.\n");
    out.push_str("# netspeed/netspeed-download/netspeed-upload: network throughput icons.\n");
    let labels = &config.customization.tmux.status.labels;
    out.push_str(&format!(
        "aibox-log = {}\n",
        toml_string_value(&labels.aibox_log)
    ));
    out.push_str(&format!(
        "aibox-oom = {}\n",
        toml_string_value(&labels.aibox_oom)
    ));
    out.push_str(&format!(
        "aibox-proc = {}\n",
        toml_string_value(&labels.aibox_proc)
    ));
    out.push_str(&format!(
        "aibox-ai = {}\n",
        toml_string_value(&labels.aibox_ai)
    ));
    if config.processkit_enabled() {
        out.push_str(&format!(
            "aibox-mcp = {}\n",
            toml_string_value(&labels.aibox_mcp)
        ));
        out.push_str(&format!(
            "aibox-mig = {}\n",
            toml_string_value(&labels.aibox_mig)
        ));
    }
    out.push_str(&format!(
        "kubernetes = {}\n",
        toml_string_value(&labels.kubernetes)
    ));
    out.push_str(&format!("cloud = {}\n", toml_string_value(&labels.cloud)));
    out.push_str(&format!(
        "cloud-aws = {}\n",
        toml_string_value(&labels.cloud_aws)
    ));
    out.push_str(&format!(
        "cloud-gcp = {}\n",
        toml_string_value(&labels.cloud_gcp)
    ));
    out.push_str(&format!(
        "cloud-azure = {}\n",
        toml_string_value(&labels.cloud_azure)
    ));
    out.push_str(&format!(
        "cloud-multi = {}\n",
        toml_string_value(&labels.cloud_multi)
    ));
    out.push_str(&format!("uptime = {}\n", toml_string_value(&labels.uptime)));
    out.push_str(&format!(
        "netspeed = {}\n",
        toml_string_value(&labels.netspeed)
    ));
    out.push_str(&format!(
        "netspeed-download = {}\n",
        toml_string_value(&labels.netspeed_download)
    ));
    out.push_str(&format!(
        "netspeed-upload = {}\n",
        toml_string_value(&labels.netspeed_upload)
    ));
    out.push('\n');
    out.push_str("[customization.tmux.status.separators]\n");
    out.push_str("# PowerKit separator style. Options: normal | rounded | slant | slantup | trapezoid | flame | pixel | honeycomb | none\n");
    out.push_str(&format!(
        "style = \"{}\"\n",
        config.customization.tmux.status.separators.style
    ));
    out.push_str("# Edge separators may use a different style at status boundaries.\n");
    out.push_str(&format!(
        "edge-style = \"{}\"\n",
        config.customization.tmux.status.separators.edge_style
    ));
    out.push_str("# Spacing between elements. Options: false | true | both | windows | plugins\n");
    out.push_str(&format!(
        "elements-spacing = \"{}\"\n",
        config.customization.tmux.status.separators.elements_spacing
    ));
    out.push('\n');
    out.push_str("[customization.tmux.status.refresh]\n");
    out.push_str("# Refresh/caching controls for extended tmux status.\n");
    out.push_str(
        "# interval-seconds: tmux redraw cadence. Higher values reduce shell process churn.\n",
    );
    out.push_str("# aibox-metrics-cache-ttl-seconds: LOG/OOM/PROC/AI/MCP/MIG cache TTL.\n");
    out.push_str("#   These metrics are useful but not worth refreshing every redraw; a 30s TTL\n");
    out.push_str(
        "#   still surfaces runtime problems quickly while avoiding repeated aibox-status calls.\n",
    );
    out.push_str(
        "# netspeed-cache-ttl-seconds: network throughput cache TTL. Keep near the redraw\n",
    );
    out.push_str("#   cadence if you want live-ish rates; increase for quieter laptops.\n");
    out.push_str(
        "# kubernetes-cache-ttl-seconds: local kubeconfig context cache TTL; this should\n",
    );
    out.push_str("#   not poll live clusters and does not need second-level freshness.\n");
    out.push_str("# cloud-cache-ttl-seconds: local cloud CLI/context cache TTL; this avoids auth/network probes.\n");
    out.push_str(
        "# github-cache-ttl-seconds: local repo + GitHub issue/PR/discussion count cache TTL.\n",
    );
    let refresh = &config.customization.tmux.status.refresh;
    out.push_str(&format!(
        "interval-seconds = {}\n",
        refresh.interval_seconds
    ));
    out.push_str(&format!(
        "aibox-metrics-cache-ttl-seconds = {}\n",
        refresh.aibox_metrics_cache_ttl_seconds
    ));
    out.push_str(&format!(
        "netspeed-cache-ttl-seconds = {}\n",
        refresh.netspeed_cache_ttl_seconds
    ));
    out.push_str(&format!(
        "kubernetes-cache-ttl-seconds = {}\n",
        refresh.kubernetes_cache_ttl_seconds
    ));
    out.push_str(&format!(
        "cloud-cache-ttl-seconds = {}\n",
        refresh.cloud_cache_ttl_seconds
    ));
    out.push_str(&format!(
        "github-cache-ttl-seconds = {}\n",
        refresh.github_cache_ttl_seconds
    ));
    out.push('\n');
    out.push_str("[customization.tmux.status.forge]\n");
    out.push_str("# Exact GitHub SSH hostnames and aliases recognized by the Forge segment.\n");
    out.push_str("# Add aliases from ~/.ssh/config here (for example, github-work).\n");
    out.push_str(&format!(
        "github-hosts = {}\n",
        toml_string_array(&config.customization.tmux.status.forge.github_hosts)
    ));
    out.push('\n');
    out.push_str("[customization.tmux.status.model-providers]\n");
    out.push_str(
        "# Optional networked model-provider health segments for the extended tmux status line.\n",
    );
    out.push_str("# Each configured provider becomes one PowerKit segment when enabled, for example OAI ✓ or ANT 󰚌.\n");
    out.push_str("# enabled: false avoids auto-adding all configured providers; explicit layout entries still render.\n");
    out.push_str(
        "# cache-ttl-seconds: minimum time between provider status requests per provider.\n",
    );
    out.push_str(
        "# timeout-seconds: per-request HTTP timeout so status rendering cannot hang tmux.\n",
    );
    out.push_str("# show-ok: true shows healthy providers with ✓; false hides healthy providers and only shows degraded/unknown/outage.\n");
    out.push_str(&format!(
        "enabled = {}\n",
        config.customization.tmux.status.model_providers.enabled
    ));
    out.push_str(&format!(
        "cache-ttl-seconds = {}\n",
        config
            .customization
            .tmux
            .status
            .model_providers
            .cache_ttl_seconds
    ));
    out.push_str(&format!(
        "timeout-seconds = {}\n",
        config
            .customization
            .tmux
            .status
            .model_providers
            .timeout_seconds
    ));
    out.push_str(&format!(
        "show-ok = {}\n",
        config.customization.tmux.status.model_providers.show_ok
    ));
    out.push_str("# Provider entries:\n");
    out.push_str("# - provider: stable key from the model roster (openai, anthropic, google, mistral, deepseek, cohere, xai, alibaba, aws, meta, microsoft, minimax, moonshot, nvidia, xiaomi, zai)\n");
    out.push_str("# - label: short category header shown in the status segment; use text or a symbol that your font supports\n");
    out.push_str("# - checks: any of overall, models, harness; worst status wins (outage > degraded > unknown > ok)\n");
    out.push_str("# - status-url: JSON status endpoint; Statuspage summary APIs are supported, Google uses incidents.json\n");
    out.push_str("# - overall-components/model-components/harness-components: optional component-name filters for providers with componentized status APIs\n");
    out.push_str("#   Symbols: ✓ ok, 󰀦 degraded, 󰚌 outage, ? unknown.\n");
    for provider in &config.customization.tmux.status.model_providers.providers {
        out.push_str("\n[[customization.tmux.status.model-providers.providers]]\n");
        out.push_str(&format!(
            "provider = {}\n",
            toml_string_value(&provider.provider)
        ));
        out.push_str(&format!("label = {}\n", toml_string_value(&provider.label)));
        out.push_str(&format!(
            "checks = [{}]\n",
            toml_string_list(&provider.checks)
        ));
        if let Some(status_url) = &provider.status_url {
            out.push_str(&format!("status-url = {}\n", toml_string_value(status_url)));
        } else {
            out.push_str("# status-url intentionally omitted: no stable public JSON status API is configured yet\n");
        }
        if !provider.overall_components.is_empty() {
            out.push_str(&format!(
                "overall-components = [{}]\n",
                toml_string_list(&provider.overall_components)
            ));
        }
        if !provider.model_components.is_empty() {
            out.push_str(&format!(
                "model-components = [{}]\n",
                toml_string_list(&provider.model_components)
            ));
        }
        if !provider.harness_components.is_empty() {
            out.push_str(&format!(
                "harness-components = [{}]\n",
                toml_string_list(&provider.harness_components)
            ));
        }
    }

    // [security] section — only emitted when non-default (avoid noise in normal projects)
    if config.security.acknowledge_seccomp_unconfined {
        out.push('\n');
        out.push_str(sep);
        out.push_str("# [security] — explicit consent for security-sensitive runtime options\n");
        out.push_str(sep);
        out.push_str("[security]\n");
        out.push_str(
            "# Codex bubblewrap sandboxing requires seccomp=unconfined in docker-compose.yml.\n",
        );
        out.push_str(
            "# Set to true to acknowledge the trade-off and allow `aibox apply` to emit it.\n",
        );
        out.push_str(&format!(
            "acknowledge_seccomp_unconfined = {}\n",
            config.security.acknowledge_seccomp_unconfined
        ));
    }

    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn serialized_config_groups_nested_sections_near_parent_sections() {
        let config = crate::config::test_config();
        let body = serialize_config_with_comments(&config);
        let container = body.find("[container]").unwrap();
        let audio = body.find("[audio]").unwrap();
        let integrations = body.find("[integrations.github]").unwrap();
        let skills = body.find("[skills]").unwrap();
        let ai = body.find("[ai]").unwrap();
        let ai_mcp = body.find("[ai.mcp.gateway]").unwrap();
        let processkit = body.find("[processkit]").unwrap();

        assert!(
            container < audio && audio < integrations && integrations < skills,
            "[audio] and [integrations.github] should stay near the container section"
        );
        assert!(
            ai < ai_mcp && ai_mcp < processkit,
            "[ai.mcp] should stay with the ai section"
        );
    }

    #[test]
    fn serialized_harness_only_config_omits_processkit_surfaces() {
        let mut config = crate::config::test_config();
        config.context.mode = crate::config::ContextMode::HarnessOnly;
        config.context.packages.clear();
        config.processkit.context = config.context.clone();
        config.skills.include.clear();

        let body = serialize_config_with_comments(&config);

        assert!(body.contains("[context]\nmode = \"harness-only\""));
        assert!(!body.contains("processkit"), "{body}");
        assert!(!body.contains("[skills]"), "{body}");
        assert!(!body.contains("[ai.mcp.gateway]"), "{body}");
        assert!(!body.contains("aibox_mcp"), "{body}");
        assert!(!body.contains("aibox-mcp"), "{body}");
    }

    #[test]
    fn serialized_config_comments_include_theme_family_catalog() {
        let config = crate::config::test_config();
        let body = serialize_config_with_comments(&config);

        // New family-form catalog.
        for family in [
            "ayu",
            "catppuccin",
            "dracula",
            "github",
            "gruvbox",
            "material",
            "moonlight",
            "night-owl",
            "nord",
            "projectious",
            "rose-pine",
            "solarized",
            "tokyo-night",
        ] {
            assert!(
                body.contains(family),
                "missing theme family comment entry: {family}"
            );
        }
        // Variant hint comments.
        assert!(
            body.contains("\"mirage\""),
            "ayu mirage variant hint missing"
        );
        assert!(
            body.contains("\"storm\""),
            "tokyo-night storm variant hint missing"
        );
        assert!(body.contains("`auto` follows host OS appearance"));
    }

    #[test]
    fn serialized_config_prompt_comments_include_ascii_examples() {
        let config = crate::config::test_config();
        let body = serialize_config_with_comments(&config);

        assert!(body.contains("powerline-pastel"));
        assert!(body.contains("# ASCII sketches:"));
        assert!(body.contains("( ~/repo )>( main +2 )>( py rs js go ) 2s >"));
    }

    #[test]
    fn serialized_config_addon_tool_comments_include_purpose() {
        let _ = crate::addon_loader::init();
        let config = crate::config::test_config();
        let body = serialize_config_with_comments(&config);

        assert!(body.contains("# Addon catalog fingerprint: "));
        assert!(body.contains("# [addons.browser-testing.tools]"));
        assert!(body.contains("# playwright = {}"));
        assert!(body.contains("\"1.66.1\" (default)"));
        assert!(body.contains("Terminal image renderer used by Yazi image and SVG previews"));
        assert!(
            body.contains("Markdown, JSON, RST, and notebook terminal rendering for Yazi previews")
        );
    }

    #[test]
    fn serialized_config_places_ai_harness_install_controls_under_ai() {
        let mut config = crate::config::test_config();
        config.ai.harnesses = vec![
            crate::config::AiHarness::Claude,
            crate::config::AiHarness::Codex,
        ];
        config.addons.addons.insert(
            "ai-codex".to_string(),
            crate::config::AddonToolsSection {
                tools: [(
                    "codex".to_string(),
                    crate::config::ToolEntry {
                        version: Some("1.2.3".to_string()),
                        enabled: None,
                    },
                )]
                .into_iter()
                .collect(),
                ..Default::default()
            },
        );

        let body = serialize_config_with_comments(&config);
        assert!(body.contains("harnesses = ["));
        assert!(body.contains("{ harness = \"claude\", enable = true, install = true }"));
        assert!(body.contains(
            "{ harness = \"codex\", enable = true, install = true, version = \"1.2.3\" }"
        ));
        assert!(body.contains("[ai.execution]"));
        assert!(body.contains("filesystem = \"workspace-write\""));
        assert!(body.contains("approval   = \"on-request\""));
        assert!(body.contains("network    = \"ask\""));
        assert!(body.contains("version = \"1.2.3\""));
        assert!(!body.contains("[[ai.harnesses]]"));
        assert!(!body.contains("[addons.ai-claude.tools]"));
        assert!(!body.contains("[addons.ai-codex.tools]"));
    }

    #[test]
    fn serialized_config_preserves_enabled_harness_order() {
        let mut config = crate::config::test_config();
        config.ai.harnesses = vec![
            crate::config::AiHarness::Codex,
            crate::config::AiHarness::Claude,
            crate::config::AiHarness::Gemini,
        ];

        let body = serialize_config_with_comments(&config);
        let codex = body.find(r#"harness = "codex", enable = true"#).unwrap();
        let claude = body.find(r#"harness = "claude", enable = true"#).unwrap();
        let gemini = body.find(r#"harness = "gemini", enable = true"#).unwrap();

        assert!(
            codex < claude && claude < gemini,
            "enabled harness entries must keep user/layout order:\n{body}"
        );
    }

    #[test]
    fn serialized_config_exposes_per_harness_execution_overrides() {
        let mut config = crate::config::test_config();
        config.ai.harnesses = vec![crate::config::AiHarness::Codex];
        config.ai.harness.insert(
            crate::config::AiHarness::Codex,
            crate::config::AiHarnessConfig {
                enabled: Some(true),
                install: Some(true),
                version: None,
                execution: Some(crate::config::AiHarnessExecutionOverride {
                    filesystem: Some(crate::config::AiExecutionFilesystem::ContainerFull),
                    approval: None,
                    network: None,
                }),
            },
        );

        let body = serialize_config_with_comments(&config);
        assert!(body.contains("[ai.execution.codex]"));
        assert!(body.contains("filesystem = \"container-full\""));
        assert!(body.contains("# [ai.execution.claude]"));
        assert!(!body.contains("trust_level"));
    }

    #[test]
    fn serialized_config_model_provider_catalog_includes_api_key_and_base_url_env_hints() {
        let mut config = crate::config::test_config();
        config.ai.model_providers = vec![crate::config::AiModelProvider::Anthropic];

        let body = serialize_config_with_comments(&config);
        assert!(body.contains("# Provider     Config value   API key env         Base URL env"));
        assert!(body.contains("# env: ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL"));
        assert!(body.contains("# env: OPENAI_API_KEY, OPENAI_BASE_URL"));
        assert!(body.contains("# env: GEMINI_API_KEY, GEMINI_BASE_URL"));
        assert!(body.contains("# env: MISTRAL_API_KEY, MISTRAL_BASE_URL"));
    }

    #[test]
    fn serialized_config_exposes_tmux_status_separators() {
        let mut config = crate::config::test_config();
        config.customization.tmux.status.separators.style =
            crate::config::TmuxStatusSeparatorStyle::Flame;
        config.customization.tmux.status.separators.edge_style =
            crate::config::TmuxStatusSeparatorStyle::Honeycomb;
        config.customization.tmux.status.separators.elements_spacing =
            crate::config::TmuxStatusElementsSpacing::Plugins;

        let body = serialize_config_with_comments(&config);

        assert!(body.contains("[customization.tmux.status.separators]"));
        assert!(body.contains(
            "# PowerKit separator style. Options: normal | rounded | slant | slantup | trapezoid | flame | pixel | honeycomb | none"
        ));
        assert!(body.contains("style = \"flame\""));
        assert!(body.contains("edge-style = \"honeycomb\""));
        assert!(body.contains("elements-spacing = \"plugins\""));
    }

    #[test]
    fn serialized_config_places_default_audio_install_under_audio() {
        let mut config = crate::config::test_config();
        config.audio.enabled = true;
        config.container.audio = config.audio.clone();
        config.addons.addons.insert(
            "audio-voice".to_string(),
            crate::config::AddonToolsSection::default(),
        );

        let body = serialize_config_with_comments(&config);
        assert!(body.contains("[audio]"));
        assert!(body.contains("backend = \"pulseaudio\""));
        assert!(body.contains("install = true"));
        assert!(!body.contains("[container.audio]"));
        assert!(!body.contains("[addons.audio-voice.tools]"));
    }

    #[test]
    fn serialized_config_explains_container_build_and_multi_document_host_preview() {
        let config = crate::config::test_config();
        let body = serialize_config_with_comments(&config);
        assert!(body.contains("Inside the container"));
        assert!(body.contains("aibox-latex-build"));
        assert!(body.contains("aibox-latex-watch <name>"));
        assert!(body.contains("serves every configured PDF from one index page"));
        assert!(body.contains("dedicated Compose sidecar and port mapping"));
        assert!(body.contains("bind/port below control only"));
        assert!(body.contains("0.0.0.0 = network access"));
        assert!(body.contains("fixed internal port 8765"));
        assert!(body.contains("all configured PDFs are served"));
    }

    #[test]
    fn standard_processkit_skills_are_serialized_when_enabled() {
        let mut config = crate::config::test_config();
        config.skills.include = crate::processkit_vocab::STANDARD_PROCESSKIT_SKILLS
            .iter()
            .map(|skill| (*skill).to_string())
            .collect();
        let body = serialize_config_with_comments(&config);
        assert!(body.contains("enabled = ["));
        assert!(body.contains("\"pk-doctor\""));
        assert!(body.contains("\"project-reconciliation\""));
        assert!(body.contains("\"repo-management\""));
        assert!(body.contains("\"status-briefing\""));
        assert!(body.contains("\"workitem-management\""));
    }
}
