//! The tmux session, layout and switcher keys.

use crate::config::tmux::flags::bool_true;
use crate::config::tmux::status::TmuxStatusSection;
use crate::config::tmux::title::TmuxNotificationsSection;
use crate::config::tmux::title::TmuxTitleSection;
use serde::Deserialize;
use serde::Serialize;

/// Default tmux workspace layout for `aibox up`.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum ConfigLayout {
    /// Work window with yazi, first harness, shell; optional AI/lazygit/shell windows
    #[default]
    Dev,
    /// One fullscreen window for files and each harness
    Focus,
    /// Work window with yazi and shell; AI harnesses in a separate window
    Cowork,
    /// Work window with yazi and first harness; secondary harnesses in AI window
    Ai,
}

impl std::fmt::Display for ConfigLayout {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ConfigLayout::Dev => write!(f, "dev"),
            ConfigLayout::Focus => write!(f, "focus"),
            ConfigLayout::Cowork => write!(f, "cowork"),
            ConfigLayout::Ai => write!(f, "ai"),
        }
    }
}

pub(in crate::config) fn default_layout() -> ConfigLayout {
    ConfigLayout::default()
}

fn default_tmux_prefix() -> String {
    "C-g".to_string()
}

/// Resolve the tmux session name from a project name and optional working directory.
///
/// Resolution order:
/// 1. `project_name` if non-empty after sanitization.
/// 2. Basename of `cwd` if provided and non-empty after sanitization.
/// 3. Literal `"aibox"` fallback.
///
/// Sanitization: strips or replaces characters illegal in tmux session names
/// (`:` and `.` are replaced with `-`; leading/trailing `-` are trimmed;
/// any run of consecutive `-` is collapsed to one).
pub fn resolve_tmux_session_name(project_name: &str, cwd: Option<&std::path::Path>) -> String {
    sanitize_tmux_session_name(project_name)
        .or_else(|| {
            cwd.and_then(|p| p.file_name())
                .and_then(|n| n.to_str())
                .and_then(sanitize_tmux_session_name)
        })
        .unwrap_or_else(|| "aibox".to_string())
}

/// Sanitize a candidate tmux session name.
///
/// Returns `Some(name)` if the result is non-empty, `None` otherwise.
/// Rules (matching tmux restrictions):
/// - Replace `:` and `.` with `-`.
/// - Strip any character that is not ASCII alphanumeric, `-`, or `_`.
/// - Collapse consecutive `-` into one.
/// - Trim leading and trailing `-`.
fn sanitize_tmux_session_name(s: &str) -> Option<String> {
    let replaced: String = s
        .chars()
        .map(|c| match c {
            ':' | '.' => '-',
            _ => c,
        })
        .collect();
    let filtered: String = replaced
        .chars()
        .filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_')
        .collect();
    // Collapse consecutive dashes.
    let mut collapsed = String::with_capacity(filtered.len());
    let mut prev_dash = false;
    for c in filtered.chars() {
        if c == '-' {
            if !prev_dash {
                collapsed.push(c);
            }
            prev_dash = true;
        } else {
            collapsed.push(c);
            prev_dash = false;
        }
    }
    let trimmed = collapsed.trim_matches('-').to_string();
    if trimmed.is_empty() {
        None
    } else {
        Some(trimmed)
    }
}

/// Serde sentinel: empty string signals "not explicitly set; resolve at load time".
fn default_tmux_session_name() -> String {
    String::new()
}

/// [customization.tmux] section — tmux runtime presentation and startup.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct TmuxSection {
    /// Optional tmux-specific layout override. When absent, `[customization].layout`
    /// remains the source of truth for the default workspace layout.
    #[serde(default)]
    pub layout: Option<ConfigLayout>,
    #[serde(default = "default_tmux_prefix")]
    pub prefix: String,
    /// Tmux session name. Empty string means "derive from project name at load time".
    /// After `AiboxConfig::migrate_legacy_sections()` this is always non-empty.
    #[serde(default = "default_tmux_session_name")]
    pub session_name: String,
    #[serde(default)]
    pub status: TmuxStatusSection,
    #[serde(default)]
    pub title: TmuxTitleSection,
    #[serde(default)]
    pub notifications: TmuxNotificationsSection,
    #[serde(default)]
    pub layout_switch: TmuxLayoutSwitchSection,
    #[serde(default)]
    pub theme_switch: TmuxThemeSwitchSection,
}

impl Default for TmuxSection {
    fn default() -> Self {
        Self {
            layout: None,
            prefix: default_tmux_prefix(),
            session_name: default_tmux_session_name(),
            status: TmuxStatusSection::default(),
            title: TmuxTitleSection::default(),
            notifications: TmuxNotificationsSection::default(),
            layout_switch: TmuxLayoutSwitchSection::default(),
            theme_switch: TmuxThemeSwitchSection::default(),
        }
    }
}

fn default_layout_switch_prefix_key() -> String {
    "L".to_string()
}

fn default_layout_switch_style() -> String {
    "menu".to_string()
}

fn default_theme_switch_prefix_key() -> String {
    "T".to_string()
}

fn default_theme_switch_themes() -> Vec<String> {
    vec![
        "gruvbox-dark".to_string(),
        "catppuccin-mocha".to_string(),
        "tokyo-night".to_string(),
        "dracula".to_string(),
        "projectious".to_string(),
    ]
}

/// `customization.tmux.layout_switch` — live layout chooser keybinding.
///
/// Always destructive (kills panes when rebuilding windows). The `confirm`
/// dialog is the default safety net. Set `enabled = false` to omit the
/// binding entirely.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxLayoutSwitchSection {
    #[serde(default = "bool_true")]
    pub enabled: bool,
    #[serde(default = "default_layout_switch_prefix_key")]
    pub prefix_key: String,
    /// `menu` (display-menu, more discoverable) or `table`
    /// (switch-client -T layouts; two-key chord, less screen real estate).
    #[serde(default = "default_layout_switch_style")]
    pub style: String,
    /// Show a "this will kill <apps>" confirmation menu before rebuilding.
    /// Default on; layout swap is always destructive.
    #[serde(default = "bool_true")]
    pub confirm: bool,
}

impl Default for TmuxLayoutSwitchSection {
    fn default() -> Self {
        Self {
            enabled: true,
            prefix_key: default_layout_switch_prefix_key(),
            style: default_layout_switch_style(),
            confirm: true,
        }
    }
}

/// `customization.tmux.theme_switch` — live theme chooser keybinding.
///
/// Tier 1 (light) is non-destructive; tier 2 (`Heavy: restart TUIs`) is
/// gated by `confirm_restart_tuis`.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxThemeSwitchSection {
    #[serde(default = "bool_true")]
    pub enabled: bool,
    #[serde(default = "default_theme_switch_prefix_key")]
    pub prefix_key: String,
    /// Themes presented in the chooser menu. Defaults to a curated short
    /// list; users can override with the full 29-theme roster if desired.
    #[serde(default = "default_theme_switch_themes")]
    pub themes: Vec<String>,
    /// Include a "Toggle light/dark" entry that flips `customization.mode`
    /// without changing the theme family.
    #[serde(default = "bool_true")]
    pub include_mode_toggle: bool,
    /// Show a "restart these TUIs" confirmation menu before tier 2 swap.
    #[serde(default = "bool_true")]
    pub confirm_restart_tuis: bool,
}

impl Default for TmuxThemeSwitchSection {
    fn default() -> Self {
        Self {
            enabled: true,
            prefix_key: default_theme_switch_prefix_key(),
            themes: default_theme_switch_themes(),
            include_mode_toggle: true,
            confirm_restart_tuis: true,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::test_support::parse_toml;

    // -- resolve_tmux_session_name --------------------------------------------

    #[test]
    fn session_name_uses_explicit_project_name() {
        assert_eq!(resolve_tmux_session_name("foo-bar", None), "foo-bar");
    }

    #[test]
    fn session_name_falls_back_to_cwd_basename() {
        let cwd = std::path::Path::new("/workspace/cool-project");
        assert_eq!(resolve_tmux_session_name("", Some(cwd)), "cool-project");
    }

    #[test]
    fn session_name_falls_back_to_aibox_when_both_empty() {
        assert_eq!(resolve_tmux_session_name("", None), "aibox");
    }

    #[test]
    fn session_name_sanitizes_dots_and_colons() {
        // dots and colons → dashes; consecutive dashes collapsed
        assert_eq!(resolve_tmux_session_name("my.project", None), "my-project");
        assert_eq!(resolve_tmux_session_name("host:port", None), "host-port");
        assert_eq!(resolve_tmux_session_name("a..b", None), "a-b");
    }

    #[test]
    fn session_name_strips_illegal_chars() {
        // spaces and other non-ASCII are stripped; fallback applies if empty
        assert_eq!(resolve_tmux_session_name("hello world", None), "helloworld");
        assert_eq!(resolve_tmux_session_name("日本語", None), "aibox");
    }

    #[test]
    fn session_name_trims_leading_trailing_dashes() {
        assert_eq!(resolve_tmux_session_name(".leading", None), "leading");
        assert_eq!(resolve_tmux_session_name("trailing.", None), "trailing");
    }

    #[test]
    fn session_name_derived_from_config_project_name() {
        let toml = r#"
[aibox]
version = "0.25.0"
project_name = "my-app"

[container]
name = "my-app"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.customization.tmux.session_name, "my-app");
    }

    #[test]
    fn session_name_explicit_override_wins_over_project_name() {
        let toml = r#"
[aibox]
version = "0.25.0"
project_name = "my-app"

[container]
name = "my-app"

[customization.tmux]
session_name = "custom"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.customization.tmux.session_name, "custom");
        assert_eq!(config.tmux_session_name(), "custom");
    }

    #[test]
    fn session_name_falls_back_to_container_name_when_project_name_absent() {
        let toml = r#"
[aibox]
version = "0.25.0"

[container]
name = "derived-proj"
"#;
        let config = parse_toml(toml).unwrap();
        // project_name syncs from container.name → session derives from that
        assert_eq!(config.customization.tmux.session_name, "derived-proj");
    }
}
