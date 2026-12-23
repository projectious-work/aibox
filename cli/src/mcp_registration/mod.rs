//! MCP server registration — write per-harness MCP config files at the
//! project root from the per-skill `mcp/mcp-config.json` files that
//! processkit ships.
//!
//! ## Why this module exists
//!
//! Every MCP-capable agent harness reads exactly **one** config file at
//! session start to discover the MCP servers it should spawn. Different
//! harnesses use different paths and (sometimes) different formats:
//!
//! | Harness     | Config file                            | Format      |
//! |-------------|----------------------------------------|-------------|
//! | Claude Code | `.mcp.json` (project root)             | JSON        |
//! | Cursor      | `.cursor/mcp.json`                     | JSON        |
//! | Gemini CLI  | `.gemini/settings.json`                | JSON        |
//! | Codex CLI   | `.codex/config.toml`                   | TOML        |
//! | Continue    | `.continue/mcpServers/<name>.json`     | per-file    |
//!
//! processkit ships per-skill `mcp/mcp-config.json` files in the
//! Claude-shape `{"mcpServers": {"<name>": {"command", "args"}}}`
//! format. aibox walks the templates mirror at sync/init time to find
//! every shipped MCP server, then dispatches to per-harness writers
//! that translate (where needed) and merge the result into each
//! harness's config file **non-destructively**: only entries whose
//! `name` is in the "managed set" (i.e., comes from a processkit
//! skill) are added/updated/removed; user-added entries with names
//! outside the managed set are preserved.
//!
//! Strawman D applies: aibox owns the managed-set entries, the user
//! owns everything else, the cache mirror is the source of truth for
//! "what processkit shipped this version".
//!
//! ## Special cases
//!
//! - **Mistral**: has MCP client capability via Python SDK and Le
//!   Chat, but no local file-based project config. When `Mistral` is
//!   enabled as an AI harness, aibox writes `.mcp.json` (the same
//!   Claude shape) so a custom Mistral SDK-based CLI tool can read MCP
//!   server registrations from there.
//! - **Aider**: has no native MCP client. When `Aider` is enabled as
//!   an AI harness, aibox emits a warning and writes nothing.
//!
//! See DEC-033 for the design rationale.

mod discovery;
mod drift;
mod fingerprint;
mod gateway;
mod harness;
mod patterns;
mod regenerate;
mod spec;
#[cfg(test)]
mod test_support;

pub use drift::detect_per_skill_mcp_config_drift;
pub use fingerprint::compute_processkit_install_fingerprint;
pub use fingerprint::is_legacy_install_hash;
pub use fingerprint::read_processkit_mcp_manifest_hash;
pub use regenerate::regenerate_mcp_configs;
