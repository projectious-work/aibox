//! The order of one regeneration of all registrations.

use crate::config::AiProvider;
use crate::config::AiboxConfig;
use crate::config::McpGatewayMode;
use crate::mcp_registration::discovery::collect_live_skills_mcp_specs;
use crate::mcp_registration::discovery::collect_processkit_mcp_specs;
use crate::mcp_registration::discovery::find_skill_in_mirror;
use crate::mcp_registration::gateway::aggregate_mcp_spec;
use crate::mcp_registration::gateway::gateway_spec;
use crate::mcp_registration::gateway::select_processkit_gateway_specs;
use crate::mcp_registration::harness::generate_all_harness_permissions;
use crate::mcp_registration::harness::update_enabled_mcp_servers;
use crate::mcp_registration::harness::write_codex_config_toml;
use crate::mcp_registration::harness::write_continue_mcp_dir;
use crate::mcp_registration::harness::write_gemini_settings_json;
use crate::mcp_registration::harness::write_mcp_servers_json;
use crate::mcp_registration::spec::McpServerSpec;
use crate::mcp_registration::spec::managed_set;
use crate::output;
use anyhow::Result;
use std::collections::HashSet;
use std::path::Path;

// ---------------------------------------------------------------------------
// Public entry point
// ---------------------------------------------------------------------------

/// Regenerate every harness-specific MCP config file based on the
/// currently-installed processkit version and the user's
/// enabled AI harness list.
///
/// Called from `cmd_init` and `cmd_sync` after `install_content_source`
/// returns successfully. Idempotent: re-running on a stable
/// `(processkit_version, harnesses, skills)` set produces byte-identical
/// output.
pub fn regenerate_mcp_configs(config: &AiboxConfig, project_root: &Path) -> Result<()> {
    // The effective skill set (DEC-035 / BACK-118) constrains which
    // skills' MCP servers we register — same set the install path
    // uses to filter live-installed files. If the templates mirror
    // is missing (first install or processkit version unset), the
    // set is None and we register every skill that has an mcp/
    // directory in the mirror.
    let effective = if config.processkit_enabled() {
        crate::content_init::build_effective_skill_set(project_root, config)
            .ok()
            .flatten()
    } else {
        None
    };
    let mut processkit_specs = if config.processkit_enabled() {
        collect_processkit_mcp_specs(
            project_root,
            &config.processkit.version,
            effective.as_ref(),
            crate::processkit_vocab::MANDATORY_MCP_SKILLS,
        )?
    } else {
        Vec::new()
    };

    let live_skills_specs = if config.processkit_enabled() {
        collect_live_skills_mcp_specs(
            project_root,
            effective.as_ref(),
            crate::processkit_vocab::MANDATORY_MCP_SKILLS,
        )?
    } else {
        Vec::new()
    };

    // Build the full spec list: processkit + live skills first, then team-shared
    // (aibox.toml [mcp.servers]), then personal (.aibox-local.toml
    // [mcp.servers]).  All three sources are "aibox-managed" — they
    // are in the managed set and get refreshed on every sync so that
    // removals from any source are reflected immediately.
    // Live skills specs override processkit specs of the same name.
    for spec in live_skills_specs {
        // Replace any existing spec with the same name
        processkit_specs.retain(|s| s.name != spec.name);
        processkit_specs.push(spec);
    }
    processkit_specs.sort_by(|a, b| a.name.cmp(&b.name));
    let granular_processkit_managed = managed_set(&processkit_specs);

    let gateway_selected = config.processkit_enabled()
        && config.mcp.gateway.mode != McpGatewayMode::Granular
        && (gateway_spec(&processkit_specs).is_some()
            || aggregate_mcp_spec(project_root).is_some());
    let mut specs = if config.processkit_enabled() {
        select_processkit_gateway_specs(config, project_root, processkit_specs)
    } else {
        Vec::new()
    };
    for s in &config.mcp.servers {
        specs.push(McpServerSpec {
            name: s.name.clone(),
            command: s.command.clone(),
            args: s.args.clone(),
            env: s.env.clone(),
        });
    }
    for s in &config.local_mcp_servers {
        specs.push(McpServerSpec {
            name: s.name.clone(),
            command: s.command.clone(),
            args: s.args.clone(),
            env: s.env.clone(),
        });
    }
    // Stable order across all sources.
    specs.sort_by(|a, b| a.name.cmp(&b.name));

    if specs.is_empty() {
        // No MCP servers from any source. Nothing to write.
        return Ok(());
    }

    // Validate that all mandatory MCP servers were collected. A mandatory skill
    // that has no `mcp/mcp-config.json` in the templates mirror means the
    // processkit version installed is too old or is broken — warn the user so
    // they know entity-layer coverage is incomplete.
    if config.processkit_enabled()
        && !gateway_selected
        && let Some(skills_dir) =
            crate::processkit_vocab::mirror_skills_dir(project_root, &config.processkit.version)
    {
        let registered_names: std::collections::HashSet<&str> =
            specs.iter().map(|s| s.name.as_str()).collect();
        for &skill in crate::processkit_vocab::MANDATORY_MCP_SKILLS {
            // Convention: the server name shipped in mcp-config.json is
            // `processkit-{skill}`. Check whether any registered spec
            // matches; fall back to checking the mcp-config.json file
            // exists so we catch cases where the naming convention changes.
            let expected_server = format!("processkit-{skill}");
            let config_exists = find_skill_in_mirror(&skills_dir, skill)
                .map(|d| d.join("mcp").join("mcp-config.json").is_file())
                .unwrap_or(false);
            if !registered_names.contains(expected_server.as_str()) && !config_exists {
                output::warn(&format!(
                    "mandatory processkit MCP skill '{skill}' has no mcp/mcp-config.json \
                     in the {} templates mirror — its server will not be registered. \
                     Entity-layer coverage is incomplete. Run `aibox apply` after \
                     upgrading processkit to a version that includes this skill.",
                    config.processkit.version,
                ));
            }
        }
    }

    // Hard-fail safety rail (v0.18.7): every script path referenced by a
    // merged MCP server must exist on disk. Caught aibox#NN where 12/16
    // processkit per-skill mcp-config.json files shipped paths missing the
    // `processkit/` category prefix introduced in v0.17.0 — sync wrote a
    // `.mcp.json` that named files that didn't exist, so harnesses logged
    // an opaque "MCP startup failed: connection closed" for two releases
    // before anyone noticed. Failing here is loud and actionable; silently
    // emitting a broken config is the failure mode we never want again.
    validate_script_paths(&specs, project_root)?;

    let mut managed = managed_set(&specs);
    if config.processkit_enabled() {
        managed.extend(granular_processkit_managed);
        managed.insert("processkit-aggregate-mcp".to_string());
    }
    let providers: HashSet<&AiProvider> = config.ai.harnesses.iter().collect();

    // 1. Claude / Copilot / OpenCode / Hermes / Mistral use the Claude-shape
    //    `mcpServers` JSON object at `.mcp.json`.
    let writes_dot_mcp_json = providers.contains(&AiProvider::Claude)
        || providers.contains(&AiProvider::Copilot)
        || providers.contains(&AiProvider::OpenCode)
        || providers.contains(&AiProvider::Hermes)
        || providers.contains(&AiProvider::Mistral);
    if writes_dot_mcp_json {
        let path = project_root.join(".mcp.json");
        write_mcp_servers_json(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }
    if providers.contains(&AiProvider::Cursor) {
        let path = project_root.join(".cursor/mcp.json");
        write_mcp_servers_json(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }
    if providers.contains(&AiProvider::Gemini) {
        let path = project_root.join(".gemini/settings.json");
        write_gemini_settings_json(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }

    // 2. OpenAI Codex CLI — TOML translator.
    if providers.contains(&AiProvider::Codex) {
        let path = project_root.join(".codex/config.toml");
        write_codex_config_toml(&specs, &managed, &path)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            path.display()
        ));
    }

    // 3. Continue — per-server file directory.
    if providers.contains(&AiProvider::Continue) {
        let dir = project_root.join(".continue/mcpServers");
        write_continue_mcp_dir(&specs, &managed, &dir)?;
        output::ok(&format!(
            "Wrote {} MCP servers to {}",
            specs.len(),
            dir.display()
        ));
    }

    // 4. Aider — no MCP client. Warn if listed AND processkit ships
    //    MCP servers (the user is missing functionality).
    if config.processkit_enabled() && providers.contains(&AiProvider::Aider) {
        output::warn(
            "`aider` is enabled as an AI harness but does not have a built-in MCP client. \
             processkit's MCP-based skills (workitem-management, decision-record, …) \
             will not be available when using Aider. Consider also listing one of: \
             claude, cursor, gemini, codex, continue, copilot, opencode, hermes.",
        );
    }

    // 5. Mistral — informational note when alone (not paired with Claude).
    if providers.contains(&AiProvider::Mistral) && !providers.contains(&AiProvider::Claude) {
        output::info(
            "`mistral` does not ship a CLI tool that reads project-level MCP config. \
             aibox is writing `.mcp.json` (the standard Claude Code shape) at the \
             project root so a Mistral SDK-based CLI tool you build can read MCP \
             server registrations from there.",
        );
    }

    // 6. Update Claude settings only when Claude Code is enabled. Codex-only
    // projects should not create or warn about provider-specific Claude files.
    if providers.contains(&AiProvider::Claude) {
        let settings_path = project_root.join(".claude/settings.local.json");
        if let Err(e) = update_enabled_mcp_servers(&specs, &settings_path) {
            output::warn(&format!(
                "Failed to update .claude/settings.local.json with enabled MCP servers: {}",
                e
            ));
        }
    }

    // Phase 3: Generate MCP permissions for all supported harnesses.
    // This controls which MCP tools are allow-listed per harness based on [mcp]
    // configuration in aibox.toml. Errors are logged but don't fail the sync.
    if let Err(e) = generate_all_harness_permissions(project_root, config, &specs) {
        output::warn(&format!(
            "Failed to generate MCP permissions configuration: {}",
            e
        ));
    }

    Ok(())
}

// ---------------------------------------------------------------------------
// Safety rail: validate emitted script paths
// ---------------------------------------------------------------------------

/// Verify every script path referenced in `specs` exists on disk.
///
/// Scans each spec's `args` for entries that look like a project-root-relative
/// path to a Python MCP server script under `context/`. If any are missing,
/// aggregates them into a single error so the operator sees the full picture
/// at once instead of fixing them one-at-a-time. Failing here means the
/// merge has produced a `.mcp.json` (or equivalent) that would point at
/// non-existent scripts — strictly better to fail at sync time than to ship
/// a broken config and have the harness emit opaque connection-closed errors.
fn validate_script_paths(specs: &[McpServerSpec], project_root: &Path) -> Result<()> {
    let mut missing: Vec<(String, String)> = Vec::new();
    for spec in specs {
        for arg in &spec.args {
            // Only validate entries that look like project-root-relative
            // paths to a shipped Python MCP server script.
            if !arg.ends_with(".py") || !arg.starts_with("context/") {
                continue;
            }
            if !project_root.join(arg).is_file() {
                missing.push((spec.name.clone(), arg.clone()));
            }
        }
    }
    if missing.is_empty() {
        return Ok(());
    }
    for (name, path) in &missing {
        output::error(&format!(
            "MCP server '{name}' references script '{path}' which does not exist \
             under the project root. The per-skill mcp-config.json likely has a \
             stale path (e.g. missing the `processkit/` category prefix introduced \
             in processkit v0.17.0). Fix upstream and re-run `aibox apply`."
        ));
    }
    Err(anyhow::anyhow!(
        "MCP script-path validation failed: {} server(s) reference missing scripts: {}",
        missing.len(),
        missing
            .iter()
            .map(|(n, p)| format!("{n} -> {p}"))
            .collect::<Vec<_>>()
            .join(", ")
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mcp_registration::test_support::write_synth_skill_mcp;
    use std::collections::BTreeMap;
    use std::fs;
    use tempfile::TempDir;

    /// Test 7: end-to-end — regenerate_mcp_configs writes .mcp.json with
    /// processkit-skill-gate when the mirror contains processkit/skill-gate.
    #[test]
    fn write_mcp_end_to_end_creates_dot_mcp_json_with_skill_gate() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );
        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let dot_mcp = tmp.path().join(".mcp.json");
        assert!(
            dot_mcp.exists(),
            ".mcp.json must be written when Claude harness is configured"
        );
        let body = fs::read_to_string(&dot_mcp).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        assert!(
            parsed["mcpServers"].get("processkit-skill-gate").is_some(),
            ".mcp.json must contain 'processkit-skill-gate'; got: {}",
            body
        );
    }

    #[test]
    fn codex_only_regeneration_does_not_create_claude_settings_local() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );
        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Codex],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();

        assert!(
            tmp.path().join(".codex/config.toml").exists(),
            "Codex MCP config should be written"
        );
        assert!(
            !tmp.path().join(".claude/settings.local.json").exists(),
            "Codex-only MCP regeneration must not touch Claude settings"
        );
    }

    #[test]
    fn auto_gateway_collapses_processkit_servers_and_removes_stale_granular_entries() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "processkit-gateway",
            r#"{"mcpServers":{"processkit-gateway":{"command":"uv","args":["run","--script","context/skills/processkit/processkit-gateway/mcp/server.py"]}}}"#,
        );
        fs::write(
            tmp.path().join(".mcp.json"),
            r#"{
                "mcpServers": {
                    "processkit-skill-gate": {"command": "uv", "args": []},
                    "my-custom-server": {"command": "node", "args": ["server.js"]}
                }
            }"#,
        )
        .unwrap();

        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();
        let gateway = servers.get("processkit-gateway").unwrap();
        let args = gateway["args"].as_array().unwrap();
        assert_eq!(
            gateway["env"]["UV_CACHE_DIR"], "/tmp/aibox/uv-cache",
            "processkit MCP entries should use the writable aibox uv cache: {}",
            body
        );
        assert_eq!(
            gateway["env"]["PROCESSKIT_GATEWAY_IMPORT_MODE"], "lazy-catalog",
            "auto daemon gateway should inherit lazy_catalog=true default: {}",
            body
        );
        assert_eq!(
            gateway["env"]["PROCESSKIT_GATEWAY_LAZY"], "true",
            "auto daemon gateway should inherit lazy_catalog=true default: {}",
            body
        );
        assert!(
            args.iter().any(|arg| arg == "stdio-proxy"),
            "auto mode should use the daemon stdio proxy when processkit-gateway is installed: {}",
            body
        );
        assert!(
            args.iter().any(|arg| arg == "--script"),
            "auto mode must preserve uv's --script flag so inline gateway dependencies are installed: {}",
            body
        );
        assert!(
            args.iter().any(|arg| arg == "--url"),
            "auto mode should pass the daemon URL to the stdio proxy: {}",
            body
        );
        assert!(servers.get("my-custom-server").is_some());
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "stale granular processkit entries must be removed when gateway mode is active: {}",
            body
        );
    }

    /// Test: aggregate mode writes a single processkit-aggregate-mcp server entry
    /// and removes stale granular entries from existing harness configs.
    #[test]
    fn aggregate_mode_collapses_processkit_servers_to_single_aggregate_entry() {
        use crate::config::{
            AiSection, AiboxConfig, McpGatewaySection, McpSection, ProcessKitSection,
        };
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Write a granular skill in the mirror so the managed set is populated.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write the aggregate-mcp opt-in config in the live skills tree.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        // The server.py must exist for validate_script_paths.
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        // Pre-populate .mcp.json with a stale granular entry so we can verify it gets removed.
        fs::write(
            tmp.path().join(".mcp.json"),
            r#"{
                "mcpServers": {
                    "processkit-skill-gate": {"command": "uv", "args": []},
                    "my-custom-server": {"command": "node", "args": ["server.js"]}
                }
            }"#,
        )
        .unwrap();

        let mut config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        config.mcp = McpSection {
            gateway: McpGatewaySection {
                mode: McpGatewayMode::Aggregate,
                ..McpGatewaySection::default()
            },
            ..McpSection::default()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "aggregate mode must write the processkit-aggregate-mcp entry: {}",
            body
        );
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "stale granular processkit entries must be removed in aggregate mode: {}",
            body
        );
        // User-added server must be preserved.
        assert!(
            servers.get("my-custom-server").is_some(),
            "user-added server must be preserved in aggregate mode: {}",
            body
        );
        // The aggregate server must have the correct env var.
        assert_eq!(
            servers["processkit-aggregate-mcp"]["env"]["PROCESSKIT_MCP_MODE"], "aggregate",
            "aggregate server must set PROCESSKIT_MCP_MODE=aggregate: {}",
            body
        );
    }

    /// Test: in auto mode, when processkit-gateway is absent but aggregate-mcp is
    /// installed, the aggregate server is selected instead of granular servers.
    #[test]
    fn auto_mode_falls_back_to_aggregate_when_gateway_absent() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Write a granular skill in the mirror (NO processkit-gateway skill).
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write the aggregate-mcp opt-in config in the live skills tree only.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        // mode defaults to Auto

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "auto mode must select aggregate-mcp when processkit-gateway is absent: {}",
            body
        );
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "granular entries must be collapsed in auto mode with aggregate fallback: {}",
            body
        );
    }

    /// Test: lazy-aggregate mode writes PROCESSKIT_MCP_MODE=lazy_catalog on the
    /// aggregate-mcp server entry (processkit ≥ v0.26.0 feature).
    #[test]
    fn lazy_aggregate_mode_sets_lazy_catalog_env_var() {
        use crate::config::{
            AiSection, AiboxConfig, McpGatewaySection, McpSection, ProcessKitSection,
        };
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Write a granular skill so the managed set is populated.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write the aggregate-mcp opt-in config with PROCESSKIT_MCP_MODE=aggregate;
        // lazy-aggregate mode must override it to lazy_catalog.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        let mut config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        config.mcp = McpSection {
            gateway: McpGatewaySection {
                mode: McpGatewayMode::LazyAggregate,
                ..McpGatewaySection::default()
            },
            ..McpSection::default()
        };

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "lazy-aggregate mode must write the processkit-aggregate-mcp entry: {}",
            body
        );
        assert!(
            servers.get("processkit-skill-gate").is_none(),
            "stale granular entries must be removed in lazy-aggregate mode: {}",
            body
        );
        assert_eq!(
            servers["processkit-aggregate-mcp"]["env"]["PROCESSKIT_MCP_MODE"], "lazy_catalog",
            "lazy-aggregate mode must override PROCESSKIT_MCP_MODE to lazy_catalog: {}",
            body
        );
    }

    /// Test: auto mode does NOT auto-promote to lazy-aggregate; it stays on plain
    /// aggregate even when aggregate-mcp is installed and gateway is absent.
    #[test]
    fn auto_mode_does_not_promote_to_lazy_aggregate() {
        use crate::config::{AiSection, AiboxConfig, ProcessKitSection};
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Granular skill without any processkit-gateway so auto falls back to aggregate.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":["run","context/skills/processkit/skill-gate/mcp/server.py"]}}}"#,
        );

        // Write aggregate-mcp config.
        let agg_dir = tmp
            .path()
            .join("context/skills/processkit/aggregate-mcp/mcp");
        fs::create_dir_all(&agg_dir).unwrap();
        fs::write(agg_dir.join("server.py"), "# test stub\n").unwrap();
        fs::write(
            agg_dir.join("mcp-config.aggregate.json"),
            r#"{"mcpServers":{"processkit-aggregate-mcp":{"command":"uv","args":["run","context/skills/processkit/aggregate-mcp/mcp/server.py"],"env":{"PROCESSKIT_MCP_MODE":"aggregate"}}}}"#,
        )
        .unwrap();

        let config = AiboxConfig {
            ai: AiSection {
                harnesses: vec![crate::config::AiHarness::Claude],
                ..AiSection::default()
            },
            processkit: ProcessKitSection {
                version: version.to_string(),
                ..ProcessKitSection::default()
            },
            ..crate::config::test_config()
        };
        // mode defaults to Auto — must NOT select lazy_catalog

        regenerate_mcp_configs(&config, tmp.path()).unwrap();
        let body = fs::read_to_string(tmp.path().join(".mcp.json")).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&body).unwrap();
        let servers = parsed["mcpServers"].as_object().unwrap();

        assert!(
            servers.get("processkit-aggregate-mcp").is_some(),
            "auto mode must select aggregate-mcp as fallback: {}",
            body
        );
        assert_ne!(
            servers["processkit-aggregate-mcp"]["env"]["PROCESSKIT_MCP_MODE"], "lazy_catalog",
            "auto mode must NOT promote to lazy_catalog; got: {}",
            body
        );
    }

    // ── safety rail tests (v0.18.7) ──────────────────────────────────────

    fn spec_with_args(name: &str, args: Vec<&str>) -> McpServerSpec {
        McpServerSpec {
            name: name.to_string(),
            command: "uv".to_string(),
            args: args.into_iter().map(String::from).collect(),
            env: BTreeMap::new(),
        }
    }

    #[test]
    fn validate_script_paths_passes_when_all_exist() {
        let tmp = TempDir::new().unwrap();
        let root = tmp.path();
        let script_rel = "context/skills/processkit/foo/mcp/server.py";
        let script_abs = root.join(script_rel);
        fs::create_dir_all(script_abs.parent().unwrap()).unwrap();
        fs::write(&script_abs, "# fake server\n").unwrap();

        let specs = vec![spec_with_args("processkit-foo", vec!["run", script_rel])];
        validate_script_paths(&specs, root).expect("all paths exist; should pass");
    }

    #[test]
    fn validate_script_paths_fails_with_offending_server_in_error() {
        let tmp = TempDir::new().unwrap();
        let specs = vec![spec_with_args(
            "processkit-broken",
            vec!["run", "context/skills/broken/mcp/server.py"],
        )];
        let err = validate_script_paths(&specs, tmp.path()).expect_err("missing path; should fail");
        let msg = format!("{err}");
        assert!(
            msg.contains("processkit-broken"),
            "error must name the offending server: {msg}"
        );
        assert!(
            msg.contains("context/skills/broken/mcp/server.py"),
            "error must include the missing path: {msg}"
        );
    }

    #[test]
    fn validate_script_paths_skips_specs_without_script_path_args() {
        // Servers whose args don't reference a context/*.py path (e.g. a
        // user-added npx-based MCP server) should be ignored — the safety
        // rail targets shipped Python scripts only.
        let tmp = TempDir::new().unwrap();
        let specs = vec![
            McpServerSpec {
                name: "user-thing".to_string(),
                command: "npx".to_string(),
                args: vec!["-y".to_string(), "@example/mcp-server".to_string()],
                env: BTreeMap::new(),
            },
            spec_with_args("no-args", vec![]),
        ];
        validate_script_paths(&specs, tmp.path()).expect("non-script specs should be ignored");
    }
}
