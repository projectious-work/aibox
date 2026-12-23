//! The files each harness reads.

mod aider;
mod claude;
mod codex;
mod continue_dev;
mod copilot;
mod cursor;
mod gemini;
mod json_values;
mod mcp_json;
mod opencode;
mod permissions;

pub(super) use claude::update_enabled_mcp_servers;
pub(super) use codex::write_codex_config_toml;
pub(super) use continue_dev::write_continue_mcp_dir;
pub(super) use gemini::write_gemini_settings_json;
pub(super) use mcp_json::write_mcp_servers_json;
pub(super) use permissions::generate_all_harness_permissions;
