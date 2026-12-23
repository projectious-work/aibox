//! Which harness gets which permission file.

use crate::config::AiProvider;
use crate::config::AiboxConfig;
use crate::mcp_registration::harness::aider::generate_aider_permissions;
use crate::mcp_registration::harness::claude::generate_claude_code_permissions;
use crate::mcp_registration::harness::codex::generate_codex_permissions;
use crate::mcp_registration::harness::continue_dev::generate_continue_permissions;
use crate::mcp_registration::harness::copilot::generate_github_copilot_permissions;
use crate::mcp_registration::harness::cursor::generate_cursor_permissions;
use crate::mcp_registration::harness::gemini::generate_gemini_permissions;
use crate::mcp_registration::harness::opencode::generate_opencode_permissions;
use crate::mcp_registration::spec::McpServerSpec;
use crate::output;
use anyhow::Result;
use std::path::Path;

/// Generate MCP permission configurations for all supported harnesses.
/// Reads [mcp] section from aibox.toml and generates harness-specific allow/deny
/// lists. Each generator respects the harness's native permission format.
///
/// # Arguments
/// * `project_root` - Project root directory
/// * `config` - Parsed AiboxConfig with [mcp] section
/// * `specs` - List of available MCP servers (for pattern matching)
///
/// # Returns
/// Result; errors are logged but don't fail the sync
#[allow(dead_code)]
pub(in crate::mcp_registration) fn generate_all_harness_permissions(
    project_root: &Path,
    config: &AiboxConfig,
    specs: &[McpServerSpec],
) -> Result<()> {
    // Extract [mcp] configuration from aibox.toml. With no explicit
    // allow patterns and default ask mode, no additional server-level
    // preauthorization is emitted.
    let mcp_config = &config.mcp.permissions;

    // Build list of tool names available for pattern matching
    let tool_names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();

    // Generate permissions for all supported harnesses.
    // Best-effort: log individual errors but continue.

    if config.ai.harnesses.contains(&AiProvider::Claude)
        && let Err(e) = generate_claude_code_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate Claude Code MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::OpenCode)
        && let Err(e) = generate_opencode_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate OpenCode MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::Continue)
        && let Err(e) = generate_continue_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate Continue MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::Cursor)
        && let Err(e) = generate_cursor_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!("Failed to generate Cursor MCP permissions: {}", e));
    }

    if config.ai.harnesses.contains(&AiProvider::Aider)
        && let Err(e) = generate_aider_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!("Failed to generate Aider MCP permissions: {}", e));
    }

    if config.ai.harnesses.contains(&AiProvider::Gemini)
        && let Err(e) = generate_gemini_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!("Failed to generate Gemini MCP permissions: {}", e));
    }

    if config.ai.harnesses.contains(&AiProvider::Copilot)
        && let Err(e) = generate_github_copilot_permissions(project_root, mcp_config, &tool_names)
    {
        output::warn(&format!(
            "Failed to generate GitHub Copilot MCP permissions: {}",
            e
        ));
    }

    if config.ai.harnesses.contains(&AiProvider::Codex)
        && let Err(e) = generate_codex_permissions(
            project_root,
            mcp_config,
            &tool_names,
            config.ai.execution_for_harness(&AiProvider::Codex),
        )
    {
        output::warn(&format!("Failed to generate Codex MCP permissions: {}", e));
    }

    Ok(())
}
