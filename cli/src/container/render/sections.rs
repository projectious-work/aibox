//! The commented text of the audio, LaTeX and AI sections.

use crate::config::AiboxConfig;
use crate::config::McpGatewayMode;
use crate::container::render::values::toml_string_array;
use crate::container::render::values::toml_string_list;
use crate::container::render::values::toml_string_value;

pub(super) fn render_audio_section(out: &mut String, config: &AiboxConfig, sep: &str) {
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [audio] — audio and voice feature support\n");
    out.push_str(sep);
    out.push_str("# Requires host-side setup: run `aibox apply audio` on the host first.\n");
    out.push_str("[audio]\n");
    out.push_str(&format!("enabled = {}\n", config.audio.enabled));
    out.push_str(&format!(
        "backend = \"{}\"  # options: pulseaudio\n",
        config.audio.backend
    ));
    out.push_str(&format!(
        "install = {}  # selects the internal audio-voice recipe\n",
        config.audio.install
    ));
    if config.audio.enabled {
        out.push_str(&format!(
            "pulse_server = \"{}\"  # PulseAudio TCP endpoint (default port: 4714)\n",
            config.audio.pulse_server
        ));
    } else {
        out.push_str("# pulse_server = \"tcp:host.docker.internal:4714\"  # PulseAudio TCP endpoint (default port: 4714)\n");
    }
}

pub(super) fn render_latex_section(out: &mut String, config: &AiboxConfig, sep: &str) {
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [latex] — reproducible document builds and live PDF preview\n");
    out.push_str(sep);
    out.push_str("# Configure one or more named documents. Inside the container,\n");
    out.push_str("# `aibox-latex-build` builds all and `aibox-latex-watch <name>` watches one.\n");
    out.push_str("# A Compose sidecar serves every configured PDF from one index page.\n");
    out.push_str("[latex]\n");
    out.push_str(&format!(
        "engine = \"{}\"  # Shared engine: lualatex, pdflatex, xelatex, or tectonic (build-only; no watch).\n",
        config.latex.engine
    ));
    out.push_str(&format!(
        "cache_dir = {}  # Project-local TEXMFVAR/TEXMFCONFIG root; keep this gitignored.\n",
        toml_string_value(&config.latex.cache_dir)
    ));
    out.push_str(&format!(
        "options = [{}]  # Extra engine/latexmk arguments applied to every document.\n",
        toml_string_list(&config.latex.options)
    ));
    if config.latex.documents.is_empty() {
        out.push_str(
            "# Repeat this block for every independently built PDF. Names must be unique.\n",
        );
        out.push_str("# [[latex.documents]]\n");
        out.push_str(
            "# name = \"overview\"                    # CLI name and URL slug: [a-zA-Z0-9_-].\n",
        );
        out.push_str("# source = \"docs/overview.tex\"         # Main TeX file, relative to the project root.\n");
        out.push_str(
            "# output_dir = \".latex-cache/overview\"  # Separate output directory per document.\n",
        );
    } else {
        for document in &config.latex.documents {
            out.push_str("\n[[latex.documents]]\n");
            out.push_str(&format!(
                "name = {}  # CLI name and preview URL slug.\n",
                toml_string_value(&document.name)
            ));
            out.push_str(&format!(
                "source = {}  # Main TeX file, relative to the project root.\n",
                toml_string_value(&document.source)
            ));
            out.push_str(&format!(
                "output_dir = {}  # PDF, log, and auxiliary output directory.\n",
                toml_string_value(&document.output_dir)
            ));
        }
    }
    out.push_str("\n[latex.preview]\n");
    out.push_str("# `aibox apply` generates a dedicated Compose sidecar and port mapping. The\n");
    out.push_str(
        "# server listens on port 8765 inside that sidecar; bind/port below control only\n",
    );
    out.push_str("# how Compose publishes it on the host. `aibox up` starts the sidecar.\n");
    out.push_str(&format!(
        "enabled = {}  # Generate and run the shared preview sidecar.\n",
        config.latex.preview.enabled
    ));
    out.push_str(&format!(
        "engine = {}  # PDF viewer implementation; currently only embedpdf.\n",
        toml_string_value(&config.latex.preview.engine)
    ));
    out.push_str(&format!(
        "bind = {}  # Host publish address: 127.0.0.1 = local only; 0.0.0.0 = network access.\n",
        toml_string_value(&config.latex.preview.bind)
    ));
    out.push_str(&format!(
        "port = {}  # Host port; maps to the sidecar's fixed internal port 8765.\n",
        config.latex.preview.port
    ));
    if let Some(document) = &config.latex.preview.document {
        out.push_str(&format!(
            "document = {}  # Preferred document for legacy root PDF/events routes; all are served.\n",
            toml_string_value(document)
        ));
    } else {
        out.push_str("# document = \"overview\"  # Optional legacy-route default; all configured PDFs are served.\n");
    }
    out.push_str(&format!(
        "allow_public = {}  # Required for a non-loopback host bind; endpoint has no authentication.\n",
        config.latex.preview.allow_public
    ));
}

pub(super) fn render_ai_mcp_section(out: &mut String, config: &AiboxConfig, sep: &str) {
    out.push('\n');
    out.push_str(sep);
    out.push_str("# [ai.mcp] — MCP gateway, permissions, and extra servers\n");
    out.push_str(sep);
    out.push_str("# Auto-allow / deny MCP tools by glob pattern. See:\n");
    out.push_str("# https://projectious-work.github.io/aibox/docs/reference/configuration#permission-configuration-mcppermissions\n");
    out.push_str("# [ai.mcp.permissions]\n");
    out.push_str("# default_mode   = \"ask\"\n");
    out.push_str("# allow_patterns = []\n");
    out.push_str("# deny_patterns  = []\n");
    if mcp_permissions_are_explicit(config) {
        let permissions = &config.ai.mcp.permissions;
        out.push_str("[ai.mcp.permissions]\n");
        out.push_str(&format!(
            "default_mode   = \"{}\"\n",
            permissions.default_mode
        ));
        out.push_str(&format!(
            "allow_patterns = {}\n",
            toml_string_array(&permissions.allow_patterns)
        ));
        out.push_str(&format!(
            "deny_patterns  = {}\n",
            toml_string_array(&permissions.deny_patterns)
        ));
        for (harness, override_cfg) in &permissions.harness {
            out.push('\n');
            out.push_str(&format!("[ai.mcp.permissions.harness.{}]\n", harness));
            out.push_str(&format!("enabled = {}\n", override_cfg.enabled));
            if let Some(mode) = &override_cfg.default_mode {
                out.push_str(&format!("default_mode = \"{}\"\n", mode));
            } else {
                out.push_str(
                    "# default_mode = \"ask\"  # optional harness-specific default override\n",
                );
            }
            out.push_str(&format!(
                "allow_patterns = {}\n",
                toml_string_array(&override_cfg.allow_patterns)
            ));
            out.push_str(&format!(
                "deny_patterns  = {}\n",
                toml_string_array(&override_cfg.deny_patterns)
            ));
        }
    }
    if config.processkit_enabled() {
        out.push('\n');
        out.push_str("# [ai.mcp.gateway] — processkit MCP topology. Options for mode: auto | daemon | stdio | separate\n");
        out.push_str("[ai.mcp.gateway]\n");
        out.push_str(&format!(
            "mode = \"{}\"          # auto uses daemon when processkit-gateway is installed\n",
            mcp_gateway_mode_str(config.ai.mcp.gateway.mode)
        ));
        out.push_str(&format!(
            "lazy_catalog = {}    # Use processkit's lazy catalog where supported\n",
            config.ai.mcp.gateway.lazy_catalog
        ));
        out.push_str(&format!(
            "host = \"{}\"     # daemon is always localhost-only\n",
            config.ai.mcp.gateway.host
        ));
        out.push_str(&format!("port = {}\n", config.ai.mcp.gateway.port));
        out.push_str(&format!("path = \"{}\"\n", config.ai.mcp.gateway.path));
    }
    if !config.ai.mcp.servers.is_empty() {
        out.push('\n');
        out.push_str(
            "# Extra team-shared MCP servers. Put personal MCP servers in .aibox-local.toml.\n",
        );
        for server in &config.ai.mcp.servers {
            out.push_str("[[ai.mcp.servers]]\n");
            out.push_str(&format!("name = \"{}\"\n", server.name));
            out.push_str(&format!("command = \"{}\"\n", server.command));
            out.push_str(&format!("args = {}\n", toml_string_array(&server.args)));
            if !server.env.is_empty() {
                let env_pairs = server
                    .env
                    .iter()
                    .map(|(key, value)| format!("{} = \"{}\"", key, value))
                    .collect::<Vec<_>>()
                    .join(", ");
                out.push_str(&format!("env = {{ {} }}\n", env_pairs));
            }
            out.push('\n');
        }
    }
}

fn mcp_permissions_are_explicit(config: &AiboxConfig) -> bool {
    let permissions = &config.ai.mcp.permissions;
    permissions.default_mode != "ask"
        || !permissions.allow_patterns.is_empty()
        || !permissions.deny_patterns.is_empty()
        || !permissions.harness.is_empty()
}

fn mcp_gateway_mode_str(mode: McpGatewayMode) -> &'static str {
    match mode {
        McpGatewayMode::Auto => "auto",
        McpGatewayMode::Granular => "separate",
        McpGatewayMode::Stdio => "stdio",
        McpGatewayMode::DaemonProxy => "daemon",
        McpGatewayMode::Aggregate => "aggregate",
        McpGatewayMode::LazyAggregate => "lazy-aggregate",
    }
}

pub(super) fn render_ai_model_provider_catalog(
    out: &mut String,
    selected: &[crate::config::AiModelProvider],
) {
    out.push_str("\nmodel_providers = [\n");
    for provider in crate::config::AiModelProvider::all() {
        let line = format!("    \"{}\",", provider);
        if selected.contains(provider) {
            out.push_str(&line);
        } else {
            out.push_str("# ");
            out.push_str(&line);
        }
        out.push_str(&format!(
            " # env: {}, {}\n",
            provider.api_key_env(),
            provider.endpoint_env()
        ));
    }
    out.push_str("]\n");
}

pub(super) fn render_ai_harness_detail_catalog(out: &mut String, config: &AiboxConfig) {
    out.push_str("\n# Ordered harness list. Supported harness values:\n");
    out.push_str(
        "# claude, codex, gemini, aider, continue, cursor, copilot, opencode, hermes, tau.\n",
    );
    out.push_str(
        "# Each one-line entry is directly uncommentable; list order is tmux/layout order.\n",
    );
    out.push_str("# `enable = true` includes the harness in generated agent/MCP/runtime config.\n");
    out.push_str(
        "# `install = true` installs the matching in-container CLI recipe when one exists.\n",
    );
    out.push_str("# Defaults for both are false when omitted. Cursor has no container CLI, so\n");
    out.push_str("# keep `install = false` for cursor even when `enable = true`.\n");
    out.push_str("# `version` optionally pins the CLI recipe; omit it to use the addon default.\n");
    out.push_str("harnesses = [\n");
    let mut rendered = Vec::new();
    for harness in &config.ai.harnesses {
        if !rendered.contains(harness) {
            render_ai_harness_detail_catalog_entry(out, config, harness);
            rendered.push(harness.clone());
        }
    }
    for harness in crate::config::AiHarness::all() {
        if rendered.contains(harness) {
            continue;
        }
        render_ai_harness_detail_catalog_entry(out, config, harness);
    }
    out.push_str("]\n");
}

pub(super) fn render_ai_execution_section(out: &mut String, config: &AiboxConfig) {
    out.push_str("\n# AI harness execution policy. These are aibox-level intent settings;\n");
    out.push_str("# aibox maps them to each harness where supported.\n");
    out.push_str("# Optional per-harness overrides use `[ai.execution.<harness>]`.\n");
    out.push_str("# filesystem: read-only | workspace-write | container-full\n");
    out.push_str("# approval:   ask | on-request | never\n");
    out.push_str("# network:    deny | ask | allow\n");
    out.push_str("[ai.execution]\n");
    out.push_str(&format!(
        "filesystem = \"{}\"\n",
        config.ai.execution.filesystem
    ));
    out.push_str(&format!(
        "approval   = \"{}\"\n",
        config.ai.execution.approval
    ));
    out.push_str(&format!(
        "network    = \"{}\"\n",
        config.ai.execution.network
    ));

    out.push_str("\n# Per-harness execution overrides. Uncomment a section and only the axes\n");
    out.push_str("# you want to override; omitted axes inherit `[ai.execution]`.\n");
    let mut rendered = Vec::new();
    for harness in &config.ai.harnesses {
        render_ai_harness_execution_override(out, config, harness, &mut rendered);
    }
    for harness in crate::config::AiHarness::all() {
        render_ai_harness_execution_override(out, config, harness, &mut rendered);
    }
}

fn render_ai_harness_execution_override(
    out: &mut String,
    config: &AiboxConfig,
    harness: &crate::config::AiHarness,
    rendered: &mut Vec<crate::config::AiHarness>,
) {
    if rendered.contains(harness) {
        return;
    }
    rendered.push(harness.clone());

    if let Some(execution) = config
        .ai
        .harness
        .get(harness)
        .and_then(|harness_config| harness_config.execution.as_ref())
    {
        out.push('\n');
        out.push_str(&format!("[ai.execution.{}]\n", harness));
        if let Some(filesystem) = execution.filesystem {
            out.push_str(&format!("filesystem = \"{}\"\n", filesystem));
        }
        if let Some(approval) = execution.approval {
            out.push_str(&format!("approval   = \"{}\"\n", approval));
        }
        if let Some(network) = execution.network {
            out.push_str(&format!("network    = \"{}\"\n", network));
        }
    } else {
        out.push('\n');
        out.push_str(&format!("# [ai.execution.{}]\n", harness));
        out.push_str("# filesystem = \"workspace-write\"\n");
        out.push_str("# approval   = \"on-request\"\n");
        out.push_str("# network    = \"ask\"\n");
    }
}

fn render_ai_harness_detail_catalog_entry(
    out: &mut String,
    config: &AiboxConfig,
    harness: &crate::config::AiHarness,
) {
    let selected = config.ai.harnesses.contains(harness);
    let install = config.ai.harness_install_enabled(harness) && !harness.addon_name().is_empty();
    let version = ai_harness_version_for_render(config, harness);
    if selected {
        out.push_str("    { ");
        out.push_str(&format!(
            "harness = \"{}\", enable = true, install = {}",
            harness, install
        ));
        if let Some(version) = version {
            out.push_str(&format!(", version = \"{}\"", version));
        }
        out.push_str(" },\n");
    } else {
        out.push_str(&format!(
            "#   {{ harness = \"{}\", enable = true, install = {} }},\n",
            harness, install
        ));
    }
}

fn ai_harness_version_for_render(
    config: &AiboxConfig,
    harness: &crate::config::AiHarness,
) -> Option<String> {
    if let Some(version) = config.ai.harness_version(harness) {
        return Some(version.to_string());
    }
    let addon_name = harness.addon_name();
    if addon_name.is_empty() {
        return None;
    }
    config
        .addons
        .get_addon(&addon_name)
        .and_then(|addon| addon.tools.get(harness.binary_name()))
        .and_then(|tool| tool.version.clone())
        .filter(|version| !version.is_empty())
}
