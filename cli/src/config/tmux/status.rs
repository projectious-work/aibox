//! The tmux status bar.

use crate::config::tmux::flags::bool_false;
use crate::config::tmux::flags::bool_true;
use crate::config::tmux::model_provider_status::TmuxStatusModelProviderStatusSection;
use serde::Deserialize;
use serde::Serialize;

/// tmux status-line presentation.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum TmuxStatusMode {
    /// aibox themed status line with tmux plugin hooks.
    #[default]
    #[serde(
        alias = "powerline",
        alias = "enabled",
        alias = "shell",
        alias = "sidecar",
        alias = "native"
    )]
    #[value(
        alias = "powerline",
        alias = "enabled",
        alias = "shell",
        alias = "sidecar",
        alias = "native"
    )]
    Extended,
    /// Minimal tmux-native status text.
    Plain,
    /// Disable the tmux status line.
    #[serde(alias = "hidden")]
    #[value(alias = "hidden")]
    Disabled,
}

impl std::fmt::Display for TmuxStatusMode {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            TmuxStatusMode::Extended => write!(f, "extended"),
            TmuxStatusMode::Plain => write!(f, "plain"),
            TmuxStatusMode::Disabled => write!(f, "disabled"),
        }
    }
}

fn default_tmux_status_mode() -> TmuxStatusMode {
    TmuxStatusMode::default()
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusAiboxMetricsSection {
    #[serde(default = "bool_true")]
    pub log: bool,
    #[serde(default = "bool_true")]
    pub oom: bool,
    #[serde(default = "bool_true")]
    pub proc: bool,
    #[serde(default = "bool_true")]
    pub ai: bool,
    #[serde(default = "bool_true")]
    pub mcp: bool,
    #[serde(default = "bool_true")]
    pub mig: bool,
}

impl Default for TmuxStatusAiboxMetricsSection {
    fn default() -> Self {
        Self {
            log: true,
            oom: true,
            proc: true,
            ai: true,
            mcp: true,
            mig: true,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusElementsSection {
    #[serde(default = "bool_true")]
    pub hostname: bool,
    #[serde(default = "bool_true")]
    pub external_ip: bool,
    #[serde(default = "bool_true")]
    pub ssh: bool,
    #[serde(default = "bool_true")]
    pub uptime: bool,
    #[serde(default = "bool_true")]
    pub weather: bool,
    #[serde(default = "bool_true")]
    pub datetime: bool,
    // forge is the default git-aware segment; it auto-detects provider and
    // supersedes the upstream `git` + `github` plugins for default aibox
    // installs.  Users who want to pin to the upstream behaviour can disable
    // forge and enable git/github explicitly in their aibox.toml.
    #[serde(default = "bool_true")]
    pub forge: bool,
    // git and github are kept in the schema for opt-in / legacy configs.
    // They default to false because forge covers their combined functionality.
    // Migration note: if your aibox.toml has git=true or github=true alongside
    // forge=true you will see doubled branch info; set forge=false to opt out.
    #[serde(default = "bool_false")]
    pub git: bool,
    #[serde(default = "bool_false")]
    pub github: bool,
    #[serde(default = "bool_true")]
    pub kubernetes: bool,
    #[serde(default = "bool_true")]
    pub terraform: bool,
    #[serde(default = "bool_true")]
    pub cloud: bool,
    #[serde(default = "bool_false")]
    pub cloudstatus: bool,
    #[serde(default = "bool_true")]
    pub cpu: bool,
    #[serde(default = "bool_true")]
    pub loadavg: bool,
    #[serde(default = "bool_true")]
    pub mem: bool,
    #[serde(default = "bool_true")]
    pub swap: bool,
    #[serde(default = "bool_true")]
    pub disk: bool,
    #[serde(default = "bool_true")]
    pub gpu: bool,
    #[serde(default = "bool_true")]
    pub netspeed: bool,
    #[serde(default = "bool_true")]
    pub ping: bool,
    #[serde(default = "bool_true")]
    pub aibox: bool,
    #[serde(default)]
    pub aibox_metrics: TmuxStatusAiboxMetricsSection,
}

impl Default for TmuxStatusElementsSection {
    fn default() -> Self {
        Self {
            hostname: true,
            external_ip: true,
            ssh: true,
            uptime: true,
            weather: true,
            datetime: true,
            forge: true,
            git: false,
            github: false,
            kubernetes: true,
            terraform: true,
            cloud: true,
            cloudstatus: false,
            cpu: true,
            loadavg: true,
            mem: true,
            swap: true,
            disk: true,
            gpu: true,
            netspeed: true,
            ping: true,
            aibox: true,
            aibox_metrics: TmuxStatusAiboxMetricsSection::default(),
        }
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusLayoutSection {
    #[serde(default)]
    pub line1_left: Option<Vec<String>>,
    #[serde(default)]
    pub line1_right: Option<Vec<String>>,
    #[serde(default)]
    pub line2_left: Option<Vec<String>>,
    #[serde(default)]
    pub line2_right: Option<Vec<String>>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusLabelsSection {
    #[serde(default = "default_status_label_aibox_log")]
    pub aibox_log: String,
    #[serde(default = "default_status_label_aibox_oom")]
    pub aibox_oom: String,
    #[serde(default = "default_status_label_aibox_proc")]
    pub aibox_proc: String,
    #[serde(default = "default_status_label_aibox_ai")]
    pub aibox_ai: String,
    #[serde(default = "default_status_label_aibox_mcp")]
    pub aibox_mcp: String,
    #[serde(default = "default_status_label_aibox_mig")]
    pub aibox_mig: String,
    #[serde(default = "default_status_label_kubernetes")]
    pub kubernetes: String,
    #[serde(default = "default_status_label_cloud")]
    pub cloud: String,
    #[serde(default = "default_status_label_cloud_aws")]
    pub cloud_aws: String,
    #[serde(default = "default_status_label_cloud_gcp")]
    pub cloud_gcp: String,
    #[serde(default = "default_status_label_cloud_azure")]
    pub cloud_azure: String,
    #[serde(default = "default_status_label_cloud_multi")]
    pub cloud_multi: String,
    #[serde(default = "default_status_label_uptime")]
    pub uptime: String,
    #[serde(default = "default_status_label_netspeed")]
    pub netspeed: String,
    #[serde(default = "default_status_label_netspeed_download")]
    pub netspeed_download: String,
    #[serde(default = "default_status_label_netspeed_upload")]
    pub netspeed_upload: String,
}

fn default_status_label_aibox_log() -> String {
    "\u{f15ab}".to_string()
}

fn default_status_label_aibox_oom() -> String {
    "\u{f035b}\u{f068c}".to_string()
}

fn default_status_label_aibox_proc() -> String {
    "\u{f029a}".to_string()
}

fn default_status_label_aibox_ai() -> String {
    "\u{f167a}".to_string()
}

fn default_status_label_aibox_mcp() -> String {
    "\u{f0339}".to_string()
}

fn default_status_label_aibox_mig() -> String {
    "\u{f06b0}".to_string()
}

fn default_status_label_kubernetes() -> String {
    "\u{f10fe}".to_string()
}

fn default_status_label_cloud() -> String {
    "\u{f0163}".to_string()
}

fn default_status_label_cloud_aws() -> String {
    "\u{f0e0f}".to_string()
}

fn default_status_label_cloud_gcp() -> String {
    "\u{f0b20}".to_string()
}

fn default_status_label_cloud_azure() -> String {
    "\u{f0805}".to_string()
}

fn default_status_label_cloud_multi() -> String {
    "\u{f0164}".to_string()
}

fn default_status_label_uptime() -> String {
    "\u{f254}".to_string()
}

fn default_status_label_netspeed() -> String {
    "\u{f0b5}".to_string()
}

fn default_status_label_netspeed_download() -> String {
    "\u{f01da}".to_string()
}

fn default_status_label_netspeed_upload() -> String {
    "\u{f0552}".to_string()
}

impl Default for TmuxStatusLabelsSection {
    fn default() -> Self {
        Self {
            aibox_log: default_status_label_aibox_log(),
            aibox_oom: default_status_label_aibox_oom(),
            aibox_proc: default_status_label_aibox_proc(),
            aibox_ai: default_status_label_aibox_ai(),
            aibox_mcp: default_status_label_aibox_mcp(),
            aibox_mig: default_status_label_aibox_mig(),
            kubernetes: default_status_label_kubernetes(),
            cloud: default_status_label_cloud(),
            cloud_aws: default_status_label_cloud_aws(),
            cloud_gcp: default_status_label_cloud_gcp(),
            cloud_azure: default_status_label_cloud_azure(),
            cloud_multi: default_status_label_cloud_multi(),
            uptime: default_status_label_uptime(),
            netspeed: default_status_label_netspeed(),
            netspeed_download: default_status_label_netspeed_download(),
            netspeed_upload: default_status_label_netspeed_upload(),
        }
    }
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum TmuxStatusSeparatorStyle {
    Normal,
    Rounded,
    Slant,
    Slantup,
    Trapezoid,
    Flame,
    Pixel,
    Honeycomb,
    None,
}

impl std::fmt::Display for TmuxStatusSeparatorStyle {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            TmuxStatusSeparatorStyle::Normal => write!(f, "normal"),
            TmuxStatusSeparatorStyle::Rounded => write!(f, "rounded"),
            TmuxStatusSeparatorStyle::Slant => write!(f, "slant"),
            TmuxStatusSeparatorStyle::Slantup => write!(f, "slantup"),
            TmuxStatusSeparatorStyle::Trapezoid => write!(f, "trapezoid"),
            TmuxStatusSeparatorStyle::Flame => write!(f, "flame"),
            TmuxStatusSeparatorStyle::Pixel => write!(f, "pixel"),
            TmuxStatusSeparatorStyle::Honeycomb => write!(f, "honeycomb"),
            TmuxStatusSeparatorStyle::None => write!(f, "none"),
        }
    }
}

fn default_tmux_status_separator_style() -> TmuxStatusSeparatorStyle {
    TmuxStatusSeparatorStyle::Rounded
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum TmuxStatusElementsSpacing {
    False,
    True,
    Both,
    Windows,
    Plugins,
}

impl std::fmt::Display for TmuxStatusElementsSpacing {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            TmuxStatusElementsSpacing::False => write!(f, "false"),
            TmuxStatusElementsSpacing::True => write!(f, "true"),
            TmuxStatusElementsSpacing::Both => write!(f, "both"),
            TmuxStatusElementsSpacing::Windows => write!(f, "windows"),
            TmuxStatusElementsSpacing::Plugins => write!(f, "plugins"),
        }
    }
}

fn default_tmux_status_elements_spacing() -> TmuxStatusElementsSpacing {
    TmuxStatusElementsSpacing::Both
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusSeparatorsSection {
    #[serde(default = "default_tmux_status_separator_style")]
    pub style: TmuxStatusSeparatorStyle,
    #[serde(default = "default_tmux_status_separator_style")]
    pub edge_style: TmuxStatusSeparatorStyle,
    #[serde(default = "default_tmux_status_elements_spacing")]
    pub elements_spacing: TmuxStatusElementsSpacing,
}

impl Default for TmuxStatusSeparatorsSection {
    fn default() -> Self {
        Self {
            style: default_tmux_status_separator_style(),
            edge_style: default_tmux_status_separator_style(),
            elements_spacing: default_tmux_status_elements_spacing(),
        }
    }
}

fn default_tmux_status_refresh_interval_seconds() -> u32 {
    15
}

fn default_tmux_status_aibox_metrics_cache_ttl_seconds() -> u32 {
    30
}

fn default_tmux_status_netspeed_cache_ttl_seconds() -> u32 {
    10
}

fn default_tmux_status_kubernetes_cache_ttl_seconds() -> u32 {
    120
}

fn default_tmux_status_cloud_cache_ttl_seconds() -> u32 {
    120
}

fn default_tmux_status_github_cache_ttl_seconds() -> u32 {
    120
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusRefreshSection {
    #[serde(default = "default_tmux_status_refresh_interval_seconds")]
    pub interval_seconds: u32,
    #[serde(default = "default_tmux_status_aibox_metrics_cache_ttl_seconds")]
    pub aibox_metrics_cache_ttl_seconds: u32,
    #[serde(default = "default_tmux_status_netspeed_cache_ttl_seconds")]
    pub netspeed_cache_ttl_seconds: u32,
    #[serde(default = "default_tmux_status_kubernetes_cache_ttl_seconds")]
    pub kubernetes_cache_ttl_seconds: u32,
    #[serde(default = "default_tmux_status_cloud_cache_ttl_seconds")]
    pub cloud_cache_ttl_seconds: u32,
    #[serde(default = "default_tmux_status_github_cache_ttl_seconds")]
    pub github_cache_ttl_seconds: u32,
}

impl Default for TmuxStatusRefreshSection {
    fn default() -> Self {
        Self {
            interval_seconds: default_tmux_status_refresh_interval_seconds(),
            aibox_metrics_cache_ttl_seconds: default_tmux_status_aibox_metrics_cache_ttl_seconds(),
            netspeed_cache_ttl_seconds: default_tmux_status_netspeed_cache_ttl_seconds(),
            kubernetes_cache_ttl_seconds: default_tmux_status_kubernetes_cache_ttl_seconds(),
            cloud_cache_ttl_seconds: default_tmux_status_cloud_cache_ttl_seconds(),
            github_cache_ttl_seconds: default_tmux_status_github_cache_ttl_seconds(),
        }
    }
}

fn default_tmux_status_forge_github_hosts() -> Vec<String> {
    vec!["github.com".to_string()]
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxStatusForgeSection {
    #[serde(default = "default_tmux_status_forge_github_hosts")]
    pub github_hosts: Vec<String>,
}

impl Default for TmuxStatusForgeSection {
    fn default() -> Self {
        Self {
            github_hosts: default_tmux_status_forge_github_hosts(),
        }
    }
}

/// [customization.tmux.status] section.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct TmuxStatusSection {
    #[serde(default = "default_tmux_status_mode")]
    pub mode: TmuxStatusMode,
    #[serde(default)]
    pub elements: TmuxStatusElementsSection,
    #[serde(default)]
    pub layout: TmuxStatusLayoutSection,
    #[serde(default)]
    pub labels: TmuxStatusLabelsSection,
    #[serde(default)]
    pub separators: TmuxStatusSeparatorsSection,
    #[serde(default)]
    pub refresh: TmuxStatusRefreshSection,
    #[serde(default)]
    pub forge: TmuxStatusForgeSection,
    #[serde(default)]
    pub model_providers: TmuxStatusModelProviderStatusSection,
}

impl Default for TmuxStatusSection {
    fn default() -> Self {
        Self {
            mode: default_tmux_status_mode(),
            elements: TmuxStatusElementsSection::default(),
            layout: TmuxStatusLayoutSection::default(),
            labels: TmuxStatusLabelsSection::default(),
            separators: TmuxStatusSeparatorsSection::default(),
            refresh: TmuxStatusRefreshSection::default(),
            forge: TmuxStatusForgeSection::default(),
            model_providers: TmuxStatusModelProviderStatusSection::default(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::test_support::parse_toml;

    #[test]
    fn tmux_status_powerline_alias_maps_to_extended() {
        let toml = r#"
[aibox]
version = "0.25.1"

[container]
name = "my-project"

[customization.tmux.status]
mode = "powerline"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.customization.tmux.status.mode,
            TmuxStatusMode::Extended
        );
    }

    #[test]
    fn parse_tmux_status_layout_lists() {
        let toml = r#"
[aibox]
version = "0.25.8"

[container]
name = "my-project"

[customization.tmux.status.layout]
line1-left = ["session"]
line1-right = ["datetime", "weather"]
line2-left = ["git", "cloudstatus"]
line2-right = ["cpu", "memory"]
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.customization.tmux.status.layout.line1_left,
            Some(vec!["session".to_string()])
        );
        assert_eq!(
            config.customization.tmux.status.layout.line1_right,
            Some(vec!["datetime".to_string(), "weather".to_string()])
        );
        assert_eq!(
            config.customization.tmux.status.layout.line2_left,
            Some(vec!["git".to_string(), "cloudstatus".to_string()])
        );
        assert_eq!(
            config.customization.tmux.status.layout.line2_right,
            Some(vec!["cpu".to_string(), "memory".to_string()])
        );
    }

    #[test]
    fn parse_tmux_status_separators() {
        let toml = r#"
[aibox]
version = "0.25.14"

[container]
name = "my-project"

[customization.tmux.status.separators]
style = "flame"
edge-style = "honeycomb"
elements-spacing = "plugins"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.customization.tmux.status.separators.style,
            TmuxStatusSeparatorStyle::Flame
        );
        assert_eq!(
            config.customization.tmux.status.separators.edge_style,
            TmuxStatusSeparatorStyle::Honeycomb
        );
        assert_eq!(
            config.customization.tmux.status.separators.elements_spacing,
            TmuxStatusElementsSpacing::Plugins
        );
    }
}
