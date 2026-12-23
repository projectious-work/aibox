//! The rules for the tmux customization.

use crate::config::model::AiboxConfig;
use anyhow::Result;
use anyhow::bail;
use std::collections::BTreeSet;

impl AiboxConfig {
    pub(in crate::config::validate) fn validate_tmux_status_layout(&self) -> Result<()> {
        const LINE1_LEFT: &[&str] = &["session", "windows"];
        const POWERKIT_PLUGINS: &[&str] = &[
            "aibox_log",
            "aibox_oom",
            "aibox_proc",
            "aibox_ai",
            "aibox_mcp",
            "aibox_mig",
            "weather",
            "uptime",
            "datetime",
            "forge",
            "git",
            "github",
            "kubernetes",
            "terraform",
            "cloud",
            "cloudstatus",
            "hostname",
            "externalip",
            "ssh",
            "netspeed",
            "ping",
            "cpu",
            "loadavg",
            "memory",
            "swap",
            "disk",
            "gpu",
        ];
        const MODEL_PROVIDER_PLUGINS: &[&str] = &[
            "modelstatus_openai",
            "modelstatus_anthropic",
            "modelstatus_google",
            "modelstatus_mistral",
            "modelstatus_deepseek",
            "modelstatus_cohere",
            "modelstatus_xai",
            "modelstatus_alibaba",
            "modelstatus_aws",
            "modelstatus_meta",
            "modelstatus_microsoft",
            "modelstatus_minimax",
            "modelstatus_moonshot",
            "modelstatus_nvidia",
            "modelstatus_xiaomi",
            "modelstatus_zai",
        ];

        fn validate_list(
            field: &str,
            configured: &Option<Vec<String>>,
            allowed: &[&str],
        ) -> Result<()> {
            let Some(entries) = configured else {
                return Ok(());
            };
            let allowed: BTreeSet<&str> = allowed.iter().copied().collect();
            let mut seen = BTreeSet::new();
            for entry in entries {
                if !allowed.contains(entry.as_str()) {
                    bail!(
                        "customization.tmux.status.layout.{field} contains unknown entry '{}'; supported entries: {}",
                        entry,
                        allowed.iter().copied().collect::<Vec<_>>().join(", ")
                    );
                }
                if !seen.insert(entry) {
                    bail!(
                        "customization.tmux.status.layout.{field} contains duplicate entry '{}'",
                        entry
                    );
                }
            }
            Ok(())
        }

        let layout = &self.customization.tmux.status.layout;
        let mut powerkit_plugins = POWERKIT_PLUGINS.to_vec();
        powerkit_plugins.extend(MODEL_PROVIDER_PLUGINS);
        validate_list("line1-left", &layout.line1_left, LINE1_LEFT)?;
        validate_list("line1-right", &layout.line1_right, &powerkit_plugins)?;
        validate_list("line2-left", &layout.line2_left, &powerkit_plugins)?;
        validate_list("line2-right", &layout.line2_right, &powerkit_plugins)?;
        Ok(())
    }

    pub(in crate::config::validate) fn validate_tmux_status_labels(&self) -> Result<()> {
        let labels = &self.customization.tmux.status.labels;
        for (field, value) in [
            ("aibox-log", &labels.aibox_log),
            ("aibox-oom", &labels.aibox_oom),
            ("aibox-proc", &labels.aibox_proc),
            ("aibox-ai", &labels.aibox_ai),
            ("aibox-mcp", &labels.aibox_mcp),
            ("aibox-mig", &labels.aibox_mig),
            ("kubernetes", &labels.kubernetes),
            ("cloud", &labels.cloud),
            ("cloud-aws", &labels.cloud_aws),
            ("cloud-gcp", &labels.cloud_gcp),
            ("cloud-azure", &labels.cloud_azure),
            ("cloud-multi", &labels.cloud_multi),
            ("uptime", &labels.uptime),
            ("netspeed", &labels.netspeed),
            ("netspeed-download", &labels.netspeed_download),
            ("netspeed-upload", &labels.netspeed_upload),
        ] {
            if value.trim().is_empty() {
                bail!("customization.tmux.status.labels.{field} cannot be empty");
            }
        }
        Ok(())
    }

    pub(in crate::config::validate) fn validate_tmux_status_refresh(&self) -> Result<()> {
        let refresh = &self.customization.tmux.status.refresh;
        for (field, value, min, max) in [
            ("interval-seconds", refresh.interval_seconds, 1, 3600),
            (
                "aibox-metrics-cache-ttl-seconds",
                refresh.aibox_metrics_cache_ttl_seconds,
                1,
                3600,
            ),
            (
                "netspeed-cache-ttl-seconds",
                refresh.netspeed_cache_ttl_seconds,
                1,
                3600,
            ),
            (
                "kubernetes-cache-ttl-seconds",
                refresh.kubernetes_cache_ttl_seconds,
                1,
                3600,
            ),
            (
                "cloud-cache-ttl-seconds",
                refresh.cloud_cache_ttl_seconds,
                1,
                3600,
            ),
            (
                "github-cache-ttl-seconds",
                refresh.github_cache_ttl_seconds,
                1,
                3600,
            ),
        ] {
            if value < min || value > max {
                bail!(
                    "customization.tmux.status.refresh.{field} must be between {min} and {max} seconds"
                );
            }
        }
        Ok(())
    }

    pub(in crate::config::validate) fn validate_tmux_status_forge(&self) -> Result<()> {
        let mut seen = BTreeSet::new();
        for host in &self.customization.tmux.status.forge.github_hosts {
            if host.is_empty()
                || !host
                    .chars()
                    .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '.' | '_' | '-'))
            {
                bail!(
                    "customization.tmux.status.forge.github-hosts contains invalid SSH host alias '{host}'; use only ASCII letters, digits, dots, underscores, and hyphens"
                );
            }
            if !seen.insert(host) {
                bail!(
                    "customization.tmux.status.forge.github-hosts contains duplicate entry '{host}'"
                );
            }
        }
        Ok(())
    }

    pub(in crate::config::validate) fn validate_tmux_model_provider_status(&self) -> Result<()> {
        const PROVIDERS: &[&str] = &[
            "openai",
            "anthropic",
            "google",
            "mistral",
            "deepseek",
            "cohere",
            "xai",
            "alibaba",
            "aws",
            "meta",
            "microsoft",
            "minimax",
            "moonshot",
            "nvidia",
            "xiaomi",
            "zai",
        ];
        const CHECKS: &[&str] = &["overall", "models", "harness"];

        let providers: BTreeSet<&str> = PROVIDERS.iter().copied().collect();
        let checks: BTreeSet<&str> = CHECKS.iter().copied().collect();
        let mut seen = BTreeSet::new();
        for provider in &self.customization.tmux.status.model_providers.providers {
            if !providers.contains(provider.provider.as_str()) {
                bail!(
                    "customization.tmux.status.model-providers provider '{}' is unknown; supported providers: {}",
                    provider.provider,
                    providers.iter().copied().collect::<Vec<_>>().join(", ")
                );
            }
            if !seen.insert(provider.provider.as_str()) {
                bail!(
                    "customization.tmux.status.model-providers contains duplicate provider '{}'",
                    provider.provider
                );
            }
            if provider.label.trim().is_empty() {
                bail!(
                    "customization.tmux.status.model-providers provider '{}' has an empty label",
                    provider.provider
                );
            }
            for check in &provider.checks {
                if !checks.contains(check.as_str()) {
                    bail!(
                        "customization.tmux.status.model-providers provider '{}' contains unknown check '{}'; supported checks: {}",
                        provider.provider,
                        check,
                        checks.iter().copied().collect::<Vec<_>>().join(", ")
                    );
                }
            }
        }
        Ok(())
    }

    pub(in crate::config::validate) fn validate_tmux_title(&self) -> Result<()> {
        const PLACEHOLDERS: &[&str] = &[
            "state_symbol",
            "state",
            "project",
            "session",
            "window",
            "window_index",
            "pane",
            "directory",
            "directory_path",
            "repository",
            "branch",
            "harness",
            "agent",
            "agent_suffix",
            "task",
            "message",
            "elapsed",
        ];
        let title = &self.customization.tmux.title;
        if title.format.trim().is_empty() {
            bail!("customization.tmux.title.format cannot be empty");
        }
        let mut rest = title.format.as_str();
        while let Some(open) = rest.find('{') {
            if rest[..open].contains('}') {
                bail!(
                    "customization.tmux.title.format contains a closing brace without a placeholder"
                );
            }
            let after_open = &rest[open + 1..];
            let close = after_open.find('}').ok_or_else(|| {
                anyhow::anyhow!(
                    "customization.tmux.title.format contains an unterminated placeholder"
                )
            })?;
            let placeholder = &after_open[..close];
            if placeholder.contains('{') {
                bail!("customization.tmux.title.format contains a nested opening brace");
            }
            if !PLACEHOLDERS.contains(&placeholder) {
                bail!(
                    "customization.tmux.title.format contains unknown placeholder '{{{placeholder}}}'; supported placeholders: {}",
                    PLACEHOLDERS.join(", ")
                );
            }
            if rest[..open]
                .chars()
                .any(|ch| ch.is_control() || matches!(ch as u32, 0x80..=0x9f))
            {
                bail!(
                    "customization.tmux.title.format literals must not contain terminal control characters"
                );
            }
            rest = &after_open[close + 1..];
        }
        if rest.contains('}') {
            bail!("customization.tmux.title.format contains a closing brace without a placeholder");
        }
        if rest
            .chars()
            .any(|ch| ch.is_control() || matches!(ch as u32, 0x80..=0x9f))
        {
            bail!(
                "customization.tmux.title.format literals must not contain terminal control characters"
            );
        }
        if title.max_length == 0 || title.max_length > 240 {
            bail!("customization.tmux.title.max-length must be between 1 and 240 characters");
        }
        if title.message_max_length == 0 || title.message_max_length > 256 {
            bail!(
                "customization.tmux.title.message-max-length must be between 1 and 256 characters"
            );
        }
        if title.done_ttl_seconds > 86_400 {
            bail!("customization.tmux.title.done-ttl-seconds must be between 0 and 86400 seconds");
        }
        if !matches!(
            title.directory_style.as_str(),
            "basename" | "abbreviated" | "full"
        ) {
            bail!(
                "customization.tmux.title.directory-style '{}' is unsupported; expected basename, abbreviated, or full",
                title.directory_style
            );
        }
        if !matches!(title.repository_style.as_str(), "basename" | "full") {
            bail!(
                "customization.tmux.title.repository-style '{}' is unsupported; expected basename or full",
                title.repository_style
            );
        }
        if !matches!(title.agent_style.as_str(), "basename" | "full") {
            bail!(
                "customization.tmux.title.agent-style '{}' is unsupported; expected basename or full",
                title.agent_style
            );
        }
        let symbols = [
            ("working", &title.states.working),
            ("question", &title.states.question),
            ("done", &title.states.done),
            ("error", &title.states.error),
            ("idle", &title.states.idle),
        ];
        for (state, symbol) in symbols {
            if symbol
                .chars()
                .any(|ch| ch.is_control() || matches!(ch as u32, 0x80..=0x9f))
            {
                bail!("customization.tmux.title.states.{state} must be a single-line string");
            }
        }
        Ok(())
    }

    pub(in crate::config::validate) fn validate_tmux_notifications(&self) -> Result<()> {
        const STATES: &[&str] = &["working", "question", "done", "error", "idle"];
        if !matches!(
            self.customization.tmux.notifications.protocol.as_str(),
            "osc-9" | "bell"
        ) {
            bail!(
                "customization.tmux.notifications.protocol '{}' is unsupported; expected osc-9 or bell",
                self.customization.tmux.notifications.protocol
            );
        }
        let configured = &self.customization.tmux.notifications.states;
        let mut seen = BTreeSet::new();
        for state in configured {
            if !STATES.contains(&state.as_str()) {
                bail!(
                    "customization.tmux.notifications.states contains unknown state '{}'; supported states: {}",
                    state,
                    STATES.join(", ")
                );
            }
            if !seen.insert(state.as_str()) {
                bail!(
                    "customization.tmux.notifications.states contains duplicate state '{}'",
                    state
                );
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::model::test_config;
    use crate::config::test_support::parse_toml;

    #[test]
    fn schema_and_validation_accept_tmux_forge_github_hosts() {
        let toml = r#"
apiVersion = "aibox.projectious.work/v1"
kind = "Workspace"

[customization.tmux.status.forge]
        github-hosts = ["github.com", "github-bnaard", "github_work"]
"#;
        assert!(AiboxConfig::schema_mismatches(toml).unwrap().is_empty());
        let mut config = test_config();
        config.customization.tmux.status.forge.github_hosts = vec![
            "github.com".to_string(),
            "github-bnaard".to_string(),
            "github_work".to_string(),
        ];
        config.validate().unwrap();
    }

    #[test]
    fn validation_rejects_unsafe_tmux_forge_github_host_alias() {
        let mut config = test_config();
        config.customization.tmux.status.forge.github_hosts =
            vec!["github.com;run-shell".to_string()];
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("contains invalid SSH host alias"), "{error}");
    }

    #[test]
    fn tmux_status_layout_rejects_unknown_entries() {
        let toml = r#"
[aibox]
version = "0.25.8"

[container]
name = "my-project"

[customization.tmux.status.layout]
line2-left = ["git", "not-a-plugin"]
"#;
        let err = parse_toml(toml).expect_err("unknown status plugin must be rejected");
        assert!(
            err.to_string().contains("not-a-plugin"),
            "error should name the bad plugin: {err:?}"
        );
    }

    #[test]
    fn tmux_status_separators_reject_unknown_styles() {
        let toml = r#"
[aibox]
version = "0.25.14"

[container]
name = "my-project"

[customization.tmux.status.separators]
style = "not-a-style"
"#;
        let err = parse_toml(toml).expect_err("unknown separator style must be rejected");
        assert!(
            format!("{err:?}").contains("not-a-style"),
            "error should name the bad separator style: {err:?}"
        );
    }

    #[test]
    fn tmux_title_defaults_are_enabled_and_validate() {
        let config = test_config();
        config.validate().unwrap();
        assert!(config.customization.tmux.title.enabled);
        assert!(!config.customization.tmux.notifications.enabled);
        assert_eq!(config.customization.tmux.notifications.protocol, "osc-9");
        assert_eq!(config.customization.tmux.title.states.question, "❓ ");
        assert_eq!(config.customization.tmux.title.repository_style, "basename");
        assert_eq!(config.customization.tmux.title.agent_style, "basename");
    }

    #[test]
    fn tmux_title_rejects_unknown_placeholders_and_states() {
        let mut config = test_config();
        config.customization.tmux.title.format = "{not_a_token}".to_string();
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("unknown placeholder"));

        let mut config = test_config();
        config.customization.tmux.notifications.states = vec!["waiting".to_string()];
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("unknown state"));

        let mut config = test_config();
        config.customization.tmux.notifications.protocol = "ghostty".to_string();
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("expected osc-9 or bell"));

        let mut config = test_config();
        config.customization.tmux.title.repository_style = "host".to_string();
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("expected basename or full"));

        let mut config = test_config();
        config.customization.tmux.title.agent_style = "identity".to_string();
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("expected basename or full"));
    }

    #[test]
    fn tmux_title_rejects_terminal_controls() {
        let mut config = test_config();
        config.customization.tmux.title.format = "prefix\u{1b}[31m{state}".to_string();
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("control characters"));
    }

    #[test]
    fn tmux_title_state_overrides_are_partial() {
        let config = parse_toml(
            r#"
[aibox]
config-schema = "1.0.0"
project-name = "demo"
[container]
name = "demo"
[customization.tmux.title.states]
question = "? "
"#,
        )
        .unwrap();
        assert_eq!(config.customization.tmux.title.states.question, "? ");
        assert_eq!(config.customization.tmux.title.states.working, "● ");
        assert_eq!(config.customization.tmux.title.states.error, "! ");
    }
}
