//! Where a configuration is read from and how the local overlay is merged.

use crate::config::model::AiboxConfig;
use crate::config::model::AiboxLocalConfig;
use anyhow::Context;
use anyhow::Result;
use anyhow::bail;
use std::path::Path;
use std::path::PathBuf;

impl AiboxConfig {
    /// Load configuration from a specific file path.
    pub fn load(path: &Path) -> Result<Self> {
        let content = std::fs::read_to_string(path)
            .with_context(|| format!("Failed to read config file: {}", path.display()))?;
        let mut config: AiboxConfig = toml::from_str(&content)
            .with_context(|| format!("Failed to parse config file: {}", path.display()))?;
        config.migrate_legacy_sections();
        config.resolve_ai_provider_addons();
        config.resolve_addon_groups();
        config.validate()?;
        Ok(config)
    }

    /// Load config from an optional CLI path argument.
    pub fn from_cli_option(config_path: &Option<String>) -> Result<Self> {
        match config_path {
            Some(path) => Self::load(&PathBuf::from(path)),
            None => Self::load_or_default(),
        }
    }

    /// Load from ./aibox.toml, then merge .aibox-local.toml if present.
    ///
    /// `.aibox-local.toml` is a gitignored personal overlay for per-developer
    /// settings (credentials, personal mount paths). Its `[container.environment]`
    /// entries are merged into the base config (local wins on key conflicts) and its
    /// `[[container.extra_volumes]]` entries are appended after the base ones.
    pub fn load_or_default() -> Result<Self> {
        let path = PathBuf::from("aibox.toml");
        if !path.exists() {
            bail!("No aibox.toml found in the current directory. Run 'aibox init' to create one.");
        }
        let mut config = Self::load(&path)?;

        // Merge .aibox-local.toml if present (gitignored personal overlay).
        let local_path = PathBuf::from(".aibox-local.toml");
        if local_path.exists() {
            let local_content =
                std::fs::read_to_string(&local_path).context("Failed to read .aibox-local.toml")?;
            let local: AiboxLocalConfig =
                toml::from_str(&local_content).context("Failed to parse .aibox-local.toml")?;
            // Capture local env vars before merging so generate.rs can write
            // them to .aibox-local.env instead of embedding them in compose.
            config.local_env = local.container.environment.clone();
            // Environment: local wins on key conflicts.
            config
                .container
                .environment
                .extend(local.container.environment);
            // Extra volumes: additive.
            config
                .container
                .extra_volumes
                .extend(local.container.extra_volumes);
            // Validate merged extra_volumes from both sources.
            config.validate_extra_volumes()?;
            // Personal MCP servers — stored separately so they never get
            // embedded in a committed file (same principle as local_env).
            config.local_mcp_servers = local.mcp.servers;
        }

        Ok(config)
    }

    /// Parse config from a TOML string. Useful for testing and programmatic use.
    #[allow(dead_code)]
    pub fn from_str(toml_str: &str) -> Result<Self> {
        let mut config: AiboxConfig =
            toml::from_str(toml_str).context("Failed to parse TOML config")?;
        config.migrate_legacy_sections();
        config.resolve_ai_provider_addons();
        config.resolve_addon_groups();
        config.validate()?;
        Ok(config)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::ai::AiExecutionApproval;
    use crate::config::ai::AiExecutionFilesystem;
    use crate::config::ai::AiExecutionNetwork;
    use crate::config::ai::AiProvider;
    use crate::config::customization::StarshipPreset;
    use crate::config::image::AiboxProfile;
    use crate::config::image::BaseImage;
    use crate::config::mcp::McpGatewayMode;
    use crate::config::test_support::full_toml;
    use crate::config::test_support::minimal_toml;
    use crate::config::test_support::parse_toml;
    use crate::config::theme::Theme;
    use crate::config::theme::ThemeFamily;
    use crate::config::theme::ThemeMode;
    use crate::config::tmux::TmuxStatusMode;
    use std::io::Write;

    fn new_shape_toml() -> &'static str {
        r#"
apiVersion = "aibox.projectious.work/v1"
kind = "Workspace"

[metadata]
name = "my-project"

[aibox]
config_schema = "1.0.0"
profile = "human-dev"

[image]
version = "0.23.8"
base = "debian"

[container]
name = "my-project"
"#
    }

    // -- Full config parsing ------------------------------------------------

    #[test]
    fn parse_full_toml_all_fields() {
        let config = parse_toml(full_toml()).expect("should parse full toml");

        // [aibox]
        assert_eq!(config.aibox.version, "0.9.0");
        assert_eq!(config.aibox.base, BaseImage::Debian);
        assert_eq!(config.aibox.profile, AiboxProfile::HeadlessRunner);

        // [container]
        assert_eq!(config.container.name, "my-project");
        assert_eq!(config.container.hostname, "my-project");
        assert_eq!(config.container.user, "root");
        assert_eq!(
            config.container.post_create_command.as_deref(),
            Some("npm install")
        );
        assert!(!config.container.keepalive);
        assert_eq!(
            config.container.resource_thresholds.memory_mib_warn,
            Some(4096)
        );
        assert_eq!(
            config.container.resource_thresholds.process_count_warn,
            Some(375)
        );
        assert_eq!(
            config
                .container
                .resource_thresholds
                .processkit_mcp_python_warn,
            Some(45)
        );
        assert_eq!(config.container.resource_thresholds.oom_kill_warn, Some(0));

        // [context]
        assert_eq!(config.context.schema_version, "2.0.0");

        // [ai]
        assert_eq!(config.ai.harnesses.len(), 3);
        assert_eq!(config.ai.harnesses[0], AiProvider::Claude);
        assert_eq!(config.ai.harnesses[1], AiProvider::Aider);
        assert_eq!(config.ai.harnesses[2], AiProvider::Mistral);

        // [context].packages (migrated from legacy [process])
        assert_eq!(
            config.context.packages,
            vec!["managed", "code", "documentation"]
        );

        // [addons]
        assert_eq!(config.addons.addons.len(), 8);
        assert!(config.addons.has_addon("python"));
        assert!(config.addons.has_addon("node"));
        assert!(config.addons.has_addon("rust"));
        assert!(config.addons.has_addon("latex"));
        assert!(config.addons.has_addon("infrastructure"));
        assert!(config.addons.has_addon("kubernetes"));
        assert!(config.addons.has_addon("cloud-aws"));

        // Check specific tool versions
        assert_eq!(config.addons.tool_version("python", "python"), Some("3.14"));
        assert_eq!(config.addons.tool_version("python", "uv"), Some("0.7"));
        assert_eq!(config.addons.tool_version("rust", "rustc"), Some("1.97.1"));
        assert_eq!(config.addons.tool_version("rust", "clippy"), None);
        assert_eq!(config.addons.tool_version("rust", "rustfmt"), None);
        assert!(config.addons.has_tool("kubernetes", "kubectl"));
        assert!(config.addons.has_tool("kubernetes", "helm"));
        assert_eq!(
            config.addons.tool_version("docs-docusaurus", "docusaurus"),
            Some("3")
        );

        // [skills]
        assert_eq!(config.skills.exclude, vec!["standup-context"]);
        assert_eq!(config.mcp.gateway.mode, McpGatewayMode::DaemonProxy);
        assert!(config.mcp.gateway.lazy_catalog);
        assert_eq!(config.mcp.gateway.url(), "http://127.0.0.1:8765/mcp");
        assert_eq!(config.skills.include, vec!["flutter-development"]);

        // [customization] (parsed from legacy [appearance] via serde alias)
        // full_toml has `theme = "gruvbox-dark"` (legacy concrete form) → parsed
        // as ThemeFamily::Gruvbox with legacy_theme lock. The deserializer also
        // overrides mode to Dark so that a standardize-config round-trip
        // preserves the user's intent (otherwise re-serialised theme="gruvbox"
        // + mode="auto" would resolve via auto-fallback to GruvboxDark anyway,
        // but the explicit lock keeps light themes and alternate variants
        // round-trippable too).
        assert_eq!(config.customization.theme, ThemeFamily::Gruvbox);
        assert_eq!(config.customization.legacy_theme, Some(Theme::GruvboxDark));
        assert_eq!(config.customization.mode, ThemeMode::Dark);
        assert_eq!(config.customization.prompt, StarshipPreset::Default);
        assert_eq!(
            config.customization.tmux.status.mode,
            TmuxStatusMode::Extended
        );

        // [audio]
        assert!(!config.audio.enabled);
    }

    // -- Minimal config with defaults ---------------------------------------

    #[test]
    fn parse_minimal_toml_defaults() {
        let config = parse_toml(minimal_toml()).expect("should parse minimal toml");
        assert_eq!(config.aibox.base, BaseImage::Debian);
        assert_eq!(config.aibox.profile, AiboxProfile::HumanDev);
        assert_eq!(config.container.name, "my-project");
        assert_eq!(config.container.hostname, "aibox");
        assert_eq!(config.context.schema_version, "1.0.0");
        assert_eq!(config.ai.harnesses, vec![AiProvider::Claude]);
        assert_eq!(
            config.ai.execution.filesystem,
            AiExecutionFilesystem::WorkspaceWrite
        );
        assert_eq!(config.ai.execution.approval, AiExecutionApproval::OnRequest);
        assert_eq!(config.ai.execution.network, AiExecutionNetwork::Ask);
        assert_eq!(config.context.packages, vec!["product"]);
        assert!(config.addons.addons.is_empty());
        assert!(config.skills.include.is_empty());
        assert!(config.skills.exclude.is_empty());
        assert!(!config.audio.enabled);
        assert_eq!(config.audio.pulse_server, "tcp:host.docker.internal:4714");
    }

    #[test]
    fn parse_new_shape_toml_syncs_image_to_generation_fields() {
        let config = parse_toml(new_shape_toml()).expect("should parse new shape toml");
        assert_eq!(config.api_version, "aibox.projectious.work/v1");
        assert_eq!(config.kind, "Workspace");
        assert_eq!(config.metadata.name, "my-project");
        assert_eq!(config.image.version, "0.23.8");
        assert_eq!(config.container.image.version, "0.23.8");
        assert_eq!(config.aibox.version, "latest");
        assert_eq!(config.aibox.base, BaseImage::Debian);
    }

    // -- File loading -------------------------------------------------------

    #[test]
    fn load_from_file() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("aibox.toml");
        let mut f = std::fs::File::create(&path).unwrap();
        f.write_all(minimal_toml().as_bytes()).unwrap();
        let config = AiboxConfig::load(&path).expect("should load from file");
        assert_eq!(config.container.name, "my-project");
    }

    #[test]
    fn load_missing_file() {
        let result = AiboxConfig::load(Path::new("/nonexistent/aibox.toml"));
        assert!(result.is_err());
    }

    #[test]
    fn from_str_parses_and_validates() {
        let config = AiboxConfig::from_str(minimal_toml()).unwrap();
        assert_eq!(config.container.name, "my-project");
    }

    // -- ExtraVolume / .aibox-local.toml tests --------------------------------

    #[test]
    fn extra_volumes_parse_from_toml() {
        let toml = r#"
[aibox]
version = "0.9.0"
[container]
name = "test"

[[container.extra_volumes]]
source = "~/.config/gh"
target = "/home/aibox/.config/gh"

[[container.extra_volumes]]
source = "~/.aws"
target = "/home/aibox/.aws"
read_only = true
"#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert_eq!(config.container.extra_volumes.len(), 2);
        assert_eq!(config.container.extra_volumes[0].source, "~/.config/gh");
        assert_eq!(
            config.container.extra_volumes[0].target,
            "/home/aibox/.config/gh"
        );
        assert!(!config.container.extra_volumes[0].read_only);
        assert!(config.container.extra_volumes[1].read_only);
    }

    #[test]
    fn environment_parses_from_toml() {
        let toml = r#"
[aibox]
version = "0.9.0"
[container]
name = "test"

[container.environment]
GH_TOKEN = "ghp_abc"
MY_VAR = "hello"
"#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert_eq!(
            config
                .container
                .environment
                .get("GH_TOKEN")
                .map(|s| s.as_str()),
            Some("ghp_abc")
        );
        assert_eq!(
            config
                .container
                .environment
                .get("MY_VAR")
                .map(|s| s.as_str()),
            Some("hello")
        );
    }

    #[test]
    fn aibox_local_toml_merges_environment_and_volumes() {
        let tmp = tempfile::tempdir().unwrap();
        let dir = tmp.path();

        // Write aibox.toml
        std::fs::write(
            dir.join("aibox.toml"),
            r#"
[aibox]
version = "0.9.0"
[container]
name = "test"
[container.environment]
SHARED = "from-main"
"#,
        )
        .unwrap();

        // Write .aibox-local.toml
        std::fs::write(
            dir.join(".aibox-local.toml"),
            r#"
[container.environment]
GH_TOKEN = "ghp_secret"
SHARED = "local-wins"

[[container.extra_volumes]]
source = "~/.config/gh"
target = "/home/aibox/.config/gh"
"#,
        )
        .unwrap();

        // Load from the temp dir
        let orig = std::env::current_dir().unwrap();
        std::env::set_current_dir(dir).unwrap();
        let config = AiboxConfig::load_or_default().unwrap();
        std::env::set_current_dir(orig).unwrap();

        // Local env merged: GH_TOKEN added, SHARED overridden by local
        assert_eq!(
            config
                .container
                .environment
                .get("GH_TOKEN")
                .map(|s| s.as_str()),
            Some("ghp_secret")
        );
        assert_eq!(
            config
                .container
                .environment
                .get("SHARED")
                .map(|s| s.as_str()),
            Some("local-wins")
        );
        // Volume appended
        assert_eq!(config.container.extra_volumes.len(), 1);
        assert_eq!(config.container.extra_volumes[0].source, "~/.config/gh");
    }
}
