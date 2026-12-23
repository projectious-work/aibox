//! The order of aibox init.

use crate::config::AiHarness;
use crate::config::ContextMode;
use crate::config::ThemeMode;
use crate::config::TmuxStatusMode;
use crate::config::expand_addon_requires;
use crate::container::init::addon_tools::build_tool_overrides;
use crate::container::init::addon_tools::populate_addon_tools;
use crate::container::init::answers::InitParams;
use crate::container::init::answers::resolve_init_values;
use crate::container::init::processkit_wizard::resolve_processkit_section;
use crate::container::processkit::deregister_processkit_from_harnesses;
use crate::container::render::serialize_config_with_comments;
use crate::context;
use crate::generate;
use crate::output;
use crate::seed;
use anyhow::Result;
use anyhow::bail;
use std::path::PathBuf;

fn default_image_version_for_new_config() -> String {
    "latest".to_string()
}

/// Init command: create a aibox.toml and generate files.
pub fn cmd_init(config_path: &Option<String>, params: InitParams) -> Result<()> {
    use crate::config::{
        AddonsSection, AiSection, AiboxConfig, AiboxSection, AudioSection, ContainerSection,
        ContextSection, CustomizationSection, ImageSection, MetadataSection, SkillsSection,
    };

    let toml_path = config_path
        .as_ref()
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("aibox.toml"));

    if toml_path.exists() {
        bail!(
            "Config file already exists: {}. Delete it first or edit it directly.",
            toml_path.display()
        );
    }

    let interactive = std::io::IsTerminal::is_terminal(&std::io::stdin());

    let resolved = resolve_init_values(
        params.name,
        params.base,
        params.profile,
        params.process,
        params.addons,
        interactive,
    )?;
    // Interactive init offers the context mode; without this prompt a new
    // project could only skip processkit through `--context-mode`, and
    // processkit content, hooks and MCP servers were installed regardless.
    let context_mode = select_init_context_mode(params.context_mode, interactive, || {
        let labels = [
            "processkit — install processkit skills, MCP servers and hooks (default)",
            "harness-only — AI harnesses without processkit content",
        ];
        let modes = [ContextMode::Processkit, ContextMode::HarnessOnly];
        let idx = dialoguer::Select::new()
            .with_prompt("Project context")
            .items(labels)
            .default(0)
            .interact()?;
        Ok(modes[idx])
    })?;

    let container_user = params.user.unwrap_or_else(|| "aibox".to_string());
    let tmux_status_mode = match params.tmux_status {
        Some(mode) => mode,
        None if interactive => {
            let labels = [
                "extended — themed tmux bar with aibox runtime status (recommended)",
                "plain — minimal tmux-native status text",
                "disabled — tmux status line off",
            ];
            let modes = [
                TmuxStatusMode::Extended,
                TmuxStatusMode::Plain,
                TmuxStatusMode::Disabled,
            ];
            let idx = dialoguer::Select::new()
                .with_prompt("tmux status")
                .items(labels)
                .default(0)
                .interact()?;
            modes[idx].clone()
        }
        None => TmuxStatusMode::default(),
    };
    let ai_providers = match params.ai {
        Some(providers) => providers,
        None if interactive => {
            let all_harnesses = AiHarness::all();
            let items: Vec<String> = all_harnesses
                .iter()
                .map(|h| h.display_name().to_string())
                .collect();
            // Claude Code is the first item and pre-selected by default.
            let defaults: Vec<bool> = all_harnesses
                .iter()
                .enumerate()
                .map(|(i, _)| i == 0)
                .collect();
            let selections = dialoguer::MultiSelect::new()
                .with_prompt("AI harnesses (space to select, enter to confirm)")
                .items(&items)
                .defaults(&defaults)
                .interact()?;
            if selections.is_empty() {
                vec![AiHarness::Claude]
            } else {
                selections
                    .into_iter()
                    .map(|i| all_harnesses[i].clone())
                    .collect()
            }
        }
        None => vec![AiHarness::Claude],
    };

    // Collect AI harness addon names before they're moved into the config
    // struct so we can include them in the dependency expansion and tool
    // population below.
    let ai_addon_names: Vec<String> = ai_providers
        .iter()
        .filter(|h| h.is_active())
        .map(|h| h.addon_name())
        .filter(|n| !n.is_empty())
        .collect();

    let mut config = AiboxConfig {
        api_version: "aibox.projectious.work/v1".to_string(),
        kind: "Workspace".to_string(),
        metadata: MetadataSection {
            name: resolved.project_name.clone(),
        },
        aibox: AiboxSection {
            config_schema: "1.0.0".to_string(),
            project_name: resolved.project_name.clone(),
            version: default_image_version_for_new_config(),
            base: resolved.base_image.clone(),
            profile: resolved.profile,
        },
        image: ImageSection {
            version: default_image_version_for_new_config(),
            base: resolved.base_image.clone(),
        },
        container: ContainerSection {
            name: resolved.project_name.clone(),
            hostname: resolved.project_name,
            user: container_user,
            post_create_command: None,
            keepalive: false,
            lifecycle: crate::config::ContainerLifecycleSection::default(),
            environment: std::collections::HashMap::new(),
            extra_volumes: vec![],
            resource_thresholds: crate::config::ResourceThresholdsSection::default(),
            image: ImageSection {
                version: default_image_version_for_new_config(),
                base: resolved.base_image.clone(),
            },
            paths: crate::config::ContainerPathsSection::default(),
            audio: AudioSection::default(),
        },
        context: ContextSection {
            mode: context_mode,
            packages: if context_mode == ContextMode::HarnessOnly {
                Vec::new()
            } else {
                resolved.process_packages
            },
            ..ContextSection::default()
        },
        ai: AiSection {
            harnesses: ai_providers,
            harness_order: Vec::new(),
            model_providers: Vec::new(),
            execution: crate::config::AiExecutionPolicy::default(),
            harness: std::collections::HashMap::new(),
            providers: Vec::new(),
            agents: crate::config::AgentsSection::default(),
            mcp: crate::config::McpSection::default(),
        },
        process: None,
        addons: {
            // Build the addon section in four steps:
            //   1. Combine user-selected addons with AI provider addons so
            //      their `requires` deps (e.g. ai-codex → node) are pulled
            //      in transitively alongside the rest.
            //   2. Transitively expand `requires` on the combined list.
            //   3. Parse the repeated --addon-tool flag values into a
            //      nested map (addon → tool → version).
            //   4. For each (now-complete) addon, populate its tools
            //      sub-table with default-enabled tools at the right
            //      version (CLI override > interactive pick > default).
            let all_initial: Vec<String> = resolved
                .addon_names
                .iter()
                .chain(ai_addon_names.iter())
                .cloned()
                .collect();
            let expanded_addons = expand_addon_requires(&all_initial);
            for added in &expanded_addons {
                if !all_initial.contains(added) {
                    output::info(&format!(
                        "Adding addon '{}' (transitively required by your selection)",
                        added
                    ));
                }
            }
            let tool_overrides = build_tool_overrides(&params.addon_tool)?;
            let mut section = AddonsSection::default();
            for name in &expanded_addons {
                let tools = populate_addon_tools(name, tool_overrides.get(name), interactive)?;
                section.addons.insert(name.clone(), tools);
            }
            section
        },
        skills: SkillsSection {
            include: if context_mode == ContextMode::HarnessOnly {
                Vec::new()
            } else {
                crate::processkit_vocab::STANDARD_PROCESSKIT_SKILLS
                    .iter()
                    .map(|skill| (*skill).to_string())
                    .collect()
            },
            exclude: Vec::new(),
        },
        processkit: if context_mode == ContextMode::HarnessOnly {
            crate::config::ProcessKitSection::default()
        } else {
            resolve_processkit_section(
                params.processkit_source.as_deref(),
                params.processkit_version.as_deref(),
                params.processkit_branch.as_deref(),
                params.include_prerelease,
                interactive,
            )?
        },
        customization: CustomizationSection {
            theme: params.theme.unwrap_or_default(),
            mode: ThemeMode::Auto,
            variant: None,
            emphasis: crate::config::ThemeEmphasis::Auto,
            emphasis_overrides: std::collections::BTreeMap::new(),
            prompt: params.prompt.unwrap_or_default(),
            layout: crate::config::ConfigLayout::default(),
            tmux: crate::config::TmuxSection {
                status: crate::config::TmuxStatusSection {
                    mode: tmux_status_mode,
                    ..crate::config::TmuxStatusSection::default()
                },
                ..crate::config::TmuxSection::default()
            },
            legacy_theme: None,
        },
        agents: crate::config::AgentsSection::default(),
        audio: AudioSection::default(),
        latex: crate::config::LatexSection::default(),
        integrations: crate::config::IntegrationsSection::default(),
        apply: crate::config::ApplySection::default(),
        mcp: crate::config::McpSection::default(),
        // S5 — BR-SEC-HARDEN: Codex consent is plumbed in after struct init
        // (ai_providers has been moved into config.ai.harnesses by this point).
        security: crate::config::SecuritySection::default(),
        local_env: std::collections::HashMap::new(),
        local_mcp_servers: vec![],
    };
    config.resolve_ai_provider_addons();
    // Resolve tmux session name from project name (and sync other grouped sections).
    config.migrate_legacy_sections();

    // S5 — BR-SEC-HARDEN: when Codex is selected during `init`, automatically
    // set acknowledge_seccomp_unconfined = true.  The user has consciously
    // chosen Codex as a harness, so they're implicitly accepting the bubblewrap
    // user-namespace seccomp fallback that ships with it.  This avoids an
    // immediate error on first `aibox apply` and keeps the consent documented
    // in aibox.toml for git history.
    if config
        .ai
        .harnesses
        .contains(&crate::config::AiHarness::Codex)
    {
        config.security.acknowledge_seccomp_unconfined = true;
    }

    config.validate()?;

    // --- summary page ---
    if interactive {
        println!();
        output::info("Configuration summary:");
        println!("  Project:     {}", config.container.name);
        println!("  Base:        {}", config.container.image.base);
        println!("  Profile:     {}", config.aibox.profile);
        println!("  Context:     {}", config.context.mode);
        if config.processkit_enabled() {
            println!("  Packages:    {}", config.context.packages.join(", "));
        }
        let addon_list: Vec<String> = config
            .addons
            .addons
            .keys()
            .filter(|k| !k.starts_with("ai-"))
            .cloned()
            .collect();
        if addon_list.is_empty() {
            println!("  Addons:      (none)");
        } else {
            println!("  Addons:      {}", addon_list.join(", "));
        }
        let harness_list: Vec<&str> = config
            .ai
            .harnesses
            .iter()
            .map(|h| h.display_name())
            .collect();
        println!("  Harnesses:   {}", harness_list.join(", "));
        println!(
            "  Theme:       {} (mode: {})",
            config.customization.theme, config.customization.mode
        );
        if config.processkit_enabled() {
            println!("  processkit:  {}", config.processkit.version);
        }
        println!();
        let proceed = dialoguer::Confirm::new()
            .with_prompt("Generate project with these settings?")
            .default(true)
            .interact()?;
        if !proceed {
            bail!("Init cancelled by user.");
        }
    }

    let toml_str = serialize_config_with_comments(&config);

    std::fs::write(&toml_path, toml_str)
        .map_err(|e| anyhow::anyhow!("Failed to write {}: {}", toml_path.display(), e))?;

    output::ok(&format!("Created {}", toml_path.display()));

    generate::generate_all(&config)?;
    context::scaffold_context(&config)?;
    seed::seed_root_dir(&config)?;

    // Install processkit content (A5). Runs last, after the rest of the
    // init pipeline has succeeded. Warn-and-continue on failure so a
    // network hiccup or bad processkit URL doesn't wedge the user's
    // whole init — they get a working aibox project either way and can
    // fix the [processkit] section then re-run `aibox apply`.
    let project_root = std::env::current_dir()
        .map_err(|e| anyhow::anyhow!("failed to resolve current directory: {}", e))?;
    if config.processkit_enabled() {
        output::info("Installing processkit content...");
        match crate::content_init::install_content_source(&project_root, &config) {
            Ok(report) if report.skipped_due_to_unset => {
                output::warn(&format!(
                    "Skipped processkit install — [processkit] version is \"{}\". \
                     Edit aibox.toml and run `aibox apply` to install processkit content.",
                    crate::config::PROCESSKIT_VERSION_UNSET
                ));
            }
            Ok(report) => {
                output::ok(&format!(
                    "Installed {} files from processkit {}@{} ({} groups, {} skipped)",
                    report.files_installed,
                    report.fetched_from,
                    report.fetched_version,
                    report.groups_touched,
                    report.files_skipped,
                ));
                if let Err(e) =
                    crate::mcp_registration::regenerate_mcp_configs(&config, &project_root)
                {
                    output::warn(&format!("MCP registration failed: {}", e));
                }
                if let Err(e) =
                    crate::hook_registration::regenerate_hook_configs(&config, &project_root)
                {
                    output::warn(&format!("Hook registration failed: {}", e));
                }
                if let Err(e) =
                    crate::preauth::merge_processkit_preauth_for_config(&project_root, &config)
                {
                    output::warn(&format!("Preauth merge failed: {}", e));
                }
                if let Err(e) =
                    crate::compliance::regenerate_compliance_configs(&config, &project_root, false)
                {
                    output::warn(&format!("Compliance config generation failed: {}", e));
                }
                if let Err(e) =
                    crate::harness_commands::sync_harness_commands(&project_root, &config)
                {
                    output::warn(&format!("Harness command sync failed: {}", e));
                }
            }
            Err(e) => {
                output::warn(&format!(
                    "Processkit install failed: {}. The project is set up but processkit \
                     content was not installed. Run `aibox apply` to retry.",
                    e
                ));
            }
        }
    } else {
        deregister_processkit_from_harnesses(&config, &project_root);
        if let Err(e) = crate::mcp_registration::regenerate_mcp_configs(&config, &project_root) {
            output::warn(&format!("MCP registration failed: {}", e));
        }
        if let Err(e) = crate::hook_registration::regenerate_hook_configs(&config, &project_root) {
            output::warn(&format!("Hook registration failed: {}", e));
        }
    }

    crate::latex::sync_agent_guidance(&config, &project_root)?;

    // Ensure aibox.lock exists even if processkit install was skipped or failed.
    // If install_content_source succeeded, it already created the lock. If it was
    // skipped or failed, create a minimal lock with just the [aibox] section.
    let lock_path = project_root.join("aibox.lock");
    if !lock_path.exists() {
        let cli_version = env!("CARGO_PKG_VERSION").to_string();
        let synced_at = chrono::Utc::now().to_rfc3339();
        let minimal_lock = crate::lock::AiboxLock {
            aibox: crate::lock::AiboxLockSection {
                cli_version,
                synced_at,
            },
            processkit: None,
            addons: None,
            runtime_home: None,
            harnesses: None,
        };
        if let Err(e) = crate::lock::write_lock(&project_root, &minimal_lock) {
            output::warn(&format!("Failed to write fallback aibox.lock: {}", e));
        }
    }

    output::ok("Project initialized. Edit aibox.toml to customize, then run: aibox up");

    Ok(())
}

/// Context mode for `aibox init`: `--context-mode` wins; otherwise an
/// interactive init asks (`prompt`), and a non-interactive one takes the
/// default (processkit).
fn select_init_context_mode(
    explicit: Option<ContextMode>,
    interactive: bool,
    prompt: impl FnOnce() -> Result<ContextMode>,
) -> Result<ContextMode> {
    match explicit {
        Some(mode) => Ok(mode),
        None if interactive => prompt(),
        None => Ok(ContextMode::default()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn init_context_mode_explicit_flag_wins_and_skips_prompt() {
        let mode = select_init_context_mode(Some(ContextMode::HarnessOnly), true, || {
            panic!("an explicit --context-mode must not prompt")
        })
        .unwrap();
        assert_eq!(mode, ContextMode::HarnessOnly);
    }

    #[test]
    fn init_context_mode_interactive_uses_the_prompt_answer() {
        let mode = select_init_context_mode(None, true, || Ok(ContextMode::HarnessOnly)).unwrap();
        assert_eq!(mode, ContextMode::HarnessOnly);
    }

    #[test]
    fn init_context_mode_non_interactive_defaults_to_processkit() {
        let mode = select_init_context_mode(None, false, || {
            panic!("a non-interactive init must not prompt")
        })
        .unwrap();
        assert_eq!(mode, ContextMode::Processkit);
    }
}
