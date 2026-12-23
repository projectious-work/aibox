//! Terminal titles and notifications.

use crate::config::tmux::flags::bool_false;
use crate::config::tmux::flags::bool_true;
use serde::Deserialize;
use serde::Serialize;

fn default_tmux_title_format() -> String {
    "{state_symbol}{repository}{agent_suffix}".to_string()
}

fn default_tmux_title_max_length() -> u32 {
    60
}

fn default_tmux_title_done_ttl_seconds() -> u32 {
    10
}

fn default_tmux_title_message_max_length() -> u32 {
    32
}

fn default_tmux_title_directory_style() -> String {
    "basename".to_string()
}

fn default_tmux_title_repository_style() -> String {
    "basename".to_string()
}

fn default_tmux_title_agent_style() -> String {
    "basename".to_string()
}

fn default_tmux_title_working_symbol() -> String {
    "● ".to_string()
}

fn default_tmux_title_question_symbol() -> String {
    "❓ ".to_string()
}

fn default_tmux_title_done_symbol() -> String {
    "✓ ".to_string()
}

fn default_tmux_title_error_symbol() -> String {
    "! ".to_string()
}

/// Per-attention-state symbols. Fields use serde defaults independently so a
/// TOML override such as `question = "? "` does not discard other defaults.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxTitleStatesSection {
    #[serde(default = "default_tmux_title_working_symbol")]
    pub working: String,
    #[serde(default = "default_tmux_title_question_symbol")]
    pub question: String,
    #[serde(default = "default_tmux_title_done_symbol")]
    pub done: String,
    #[serde(default = "default_tmux_title_error_symbol")]
    pub error: String,
    #[serde(default)]
    pub idle: String,
}

impl Default for TmuxTitleStatesSection {
    fn default() -> Self {
        Self {
            working: default_tmux_title_working_symbol(),
            question: default_tmux_title_question_symbol(),
            done: default_tmux_title_done_symbol(),
            error: default_tmux_title_error_symbol(),
            idle: String::new(),
        }
    }
}

/// Configurable tmux tab-title presentation. Runtime helpers publish the
/// current attention state through tmux user options; the title format only
/// controls how that state and workspace metadata are presented.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxTitleSection {
    #[serde(default = "bool_true")]
    pub enabled: bool,
    #[serde(default = "default_tmux_title_format")]
    pub format: String,
    #[serde(default = "default_tmux_title_max_length")]
    pub max_length: u32,
    #[serde(default = "default_tmux_title_directory_style")]
    pub directory_style: String,
    #[serde(default = "default_tmux_title_repository_style")]
    pub repository_style: String,
    #[serde(default = "default_tmux_title_agent_style")]
    pub agent_style: String,
    #[serde(default = "default_tmux_title_done_ttl_seconds")]
    pub done_ttl_seconds: u32,
    #[serde(default = "default_tmux_title_message_max_length")]
    pub message_max_length: u32,
    #[serde(default)]
    pub states: TmuxTitleStatesSection,
}

impl Default for TmuxTitleSection {
    fn default() -> Self {
        Self {
            enabled: true,
            format: default_tmux_title_format(),
            max_length: default_tmux_title_max_length(),
            directory_style: default_tmux_title_directory_style(),
            repository_style: default_tmux_title_repository_style(),
            agent_style: default_tmux_title_agent_style(),
            done_ttl_seconds: default_tmux_title_done_ttl_seconds(),
            message_max_length: default_tmux_title_message_max_length(),
            states: TmuxTitleStatesSection::default(),
        }
    }
}

fn default_tmux_notification_states() -> Vec<String> {
    vec!["question".to_string(), "error".to_string()]
}

fn default_tmux_notification_protocol() -> String {
    "osc-9".to_string()
}

/// Optional terminal attention notifications emitted by the runtime helper.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub struct TmuxNotificationsSection {
    #[serde(default = "bool_false")]
    pub enabled: bool,
    #[serde(default = "default_tmux_notification_protocol")]
    pub protocol: String,
    #[serde(default = "default_tmux_notification_states")]
    pub states: Vec<String>,
    #[serde(default = "bool_true")]
    pub include_message: bool,
}

impl Default for TmuxNotificationsSection {
    fn default() -> Self {
        Self {
            enabled: false,
            protocol: default_tmux_notification_protocol(),
            states: default_tmux_notification_states(),
            include_message: true,
        }
    }
}
