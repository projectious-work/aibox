//! How processkit servers are collapsed behind a gateway.

use crate::config::AiboxConfig;
use crate::config::McpGatewayMode;
use crate::mcp_registration::spec::McpServerSpec;
use crate::mcp_registration::spec::PerSkillConfig;
use crate::mcp_registration::spec::processkit_mcp_env;
use crate::output;
use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

pub(super) fn gateway_spec(specs: &[McpServerSpec]) -> Option<McpServerSpec> {
    specs
        .iter()
        .find(|s| s.name == "processkit-gateway")
        .cloned()
}

fn gateway_stdio_spec(specs: &[McpServerSpec], lazy_catalog: bool) -> Option<McpServerSpec> {
    let mut spec = gateway_spec(specs)?;
    spec.env = processkit_mcp_env(spec.env);
    spec.env
        .insert("PROCESSKIT_MCP_MODE".to_string(), "gateway".to_string());
    if lazy_catalog {
        spec.env.insert(
            "PROCESSKIT_GATEWAY_IMPORT_MODE".to_string(),
            "lazy-catalog".to_string(),
        );
        spec.env
            .insert("PROCESSKIT_GATEWAY_LAZY".to_string(), "true".to_string());
    }
    Some(spec)
}

fn gateway_daemon_proxy_spec(
    config: &AiboxConfig,
    specs: &[McpServerSpec],
) -> Option<McpServerSpec> {
    let gateway = gateway_spec(specs)?;
    let script_index = gateway
        .args
        .iter()
        .position(|arg| arg.ends_with(".py") && arg.contains("processkit-gateway/mcp/server.py"));
    let mut args = script_index
        .map(|index| gateway.args[..=index].to_vec())
        .unwrap_or_else(|| {
            vec![
                "run".to_string(),
                "--script".to_string(),
                "context/skills/processkit/processkit-gateway/mcp/server.py".to_string(),
            ]
        });
    args.extend([
        "stdio-proxy".to_string(),
        "--url".to_string(),
        config.mcp.gateway.url(),
    ]);
    let mut env = processkit_mcp_env(BTreeMap::new());
    env.insert("PROCESSKIT_MCP_MODE".to_string(), "gateway".to_string());
    if config.mcp.gateway.lazy_catalog {
        env.insert(
            "PROCESSKIT_GATEWAY_IMPORT_MODE".to_string(),
            "lazy-catalog".to_string(),
        );
        env.insert("PROCESSKIT_GATEWAY_LAZY".to_string(), "true".to_string());
    }
    Some(McpServerSpec {
        name: "processkit-gateway".to_string(),
        command: gateway.command,
        args,
        env,
    })
}

/// Read the aggregate-mcp internal fallback config from the live-installed
/// skills tree and return a single [`McpServerSpec`] for the
/// `processkit-aggregate-mcp` server.
///
/// The aggregate server is intentionally NOT named `mcp-config.json` by processkit
/// (see `context/skills/processkit/aggregate-mcp/SKILL.md`), so it is never picked
/// up by the normal separate-server collector. aibox keeps it as an internal
/// single-process fallback when `processkit-gateway` is unavailable.
///
/// Returns `None` when the file does not exist or cannot be parsed.
pub(super) fn aggregate_mcp_spec(project_root: &Path) -> Option<McpServerSpec> {
    let config_path = project_root
        .join("context")
        .join("skills")
        .join("processkit")
        .join("aggregate-mcp")
        .join("mcp")
        .join("mcp-config.aggregate.json");

    let body = fs::read_to_string(&config_path).ok()?;
    let parsed: PerSkillConfig = serde_json::from_str(&body).ok()?;
    let (name, raw) = parsed.mcp_servers.into_iter().next()?;
    Some(McpServerSpec {
        name,
        command: raw.command,
        args: raw.args,
        env: processkit_mcp_env(raw.env),
    })
}

/// Like [`aggregate_mcp_spec`] but overrides `PROCESSKIT_MCP_MODE` to
/// `lazy_catalog`, enabling per-skill lazy module imports (processkit ≥ v0.26.0).
///
/// Returns `None` when the aggregate-mcp config file does not exist or cannot
/// be parsed.
fn lazy_aggregate_mcp_spec(project_root: &Path) -> Option<McpServerSpec> {
    let mut spec = aggregate_mcp_spec(project_root)?;
    spec.env.insert(
        "PROCESSKIT_MCP_MODE".to_string(),
        "lazy_catalog".to_string(),
    );
    Some(spec)
}

pub(super) fn select_processkit_gateway_specs(
    config: &AiboxConfig,
    project_root: &Path,
    granular_specs: Vec<McpServerSpec>,
) -> Vec<McpServerSpec> {
    match config.mcp.gateway.mode {
        McpGatewayMode::Granular => granular_specs,
        McpGatewayMode::Auto => {
            // Preference order:
            // 1. daemon via processkit-gateway (one stdio-proxy per harness,
            //    self-starting daemon, lowest per-call latency once warm)
            // 2. aggregate-mcp (single in-process server, no daemon, best cold-start
            //    latency for eager-start harnesses like Codex when gateway unavailable)
            // 3. separate per-skill servers (fallback when neither is installed)
            if let Some(spec) = gateway_daemon_proxy_spec(config, &granular_specs) {
                vec![spec]
            } else if let Some(spec) = aggregate_mcp_spec(project_root) {
                output::ok(
                    "processkit-gateway not installed; auto mode using single-process \
                     MCP fallback (reduced Codex startup latency)",
                );
                vec![spec]
            } else {
                granular_specs
            }
        }
        McpGatewayMode::Aggregate => match aggregate_mcp_spec(project_root) {
            Some(spec) => vec![spec],
            None => {
                output::warn(
                    "[mcp.gateway].mode = \"aggregate\" requested, but \
                         context/skills/processkit/aggregate-mcp/mcp/mcp-config.aggregate.json \
                         is missing; falling back to separate processkit MCP servers. \
                         Enable the aggregate-mcp skill and run `aibox apply`.",
                );
                granular_specs
            }
        },
        McpGatewayMode::Stdio => {
            match gateway_stdio_spec(&granular_specs, config.mcp.gateway.lazy_catalog) {
                Some(spec) => vec![spec],
                None => {
                    output::warn(
                        "[mcp.gateway].mode = \"stdio\" requested, but processkit-gateway \
                             is not installed; falling back to separate processkit MCP servers.",
                    );
                    granular_specs
                }
            }
        }
        McpGatewayMode::DaemonProxy => match gateway_daemon_proxy_spec(config, &granular_specs) {
            Some(spec) => vec![spec],
            None => {
                output::warn(
                    "[mcp.gateway].mode = \"daemon\" requested, but processkit-gateway \
                         is not installed; falling back to separate processkit MCP servers.",
                );
                granular_specs
            }
        },
        McpGatewayMode::LazyAggregate => match lazy_aggregate_mcp_spec(project_root) {
            Some(spec) => vec![spec],
            None => {
                output::warn(
                    "[mcp.gateway].mode = \"lazy-aggregate\" requested, but \
                         context/skills/processkit/aggregate-mcp/mcp/mcp-config.aggregate.json \
                         is missing; falling back to separate processkit MCP servers. \
                         Enable the aggregate-mcp skill and run `aibox apply`. \
                         Note: lazy-aggregate requires processkit ≥ v0.26.0.",
                );
                granular_specs
            }
        },
    }
}
