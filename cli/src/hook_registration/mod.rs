//! Hook registration — write per-harness hook config files so that
//! processkit's enforcement scripts are wired into each AI harness on
//! `aibox apply` / `aibox init`.
//!
//! ## What this module does
//!
//! processkit ships two Python hook scripts under
//! `context/skills/processkit/skill-gate/scripts/`:
//!
//! - `emit_compliance_contract.py` — injects the compliance contract into
//!   every new context window (`SessionStart`, `UserPromptSubmit`).
//! - `check_route_task_called.py` — blocks `Write|Edit|MultiEdit` and the
//!   processkit write-side tools from touching `context/` until
//!   `acknowledge_contract(version='v1')` has been called (`PreToolUse`).
//!
//! | Harness     | Hook config file             | Hooks wired                          |
//! |-------------|------------------------------|--------------------------------------|
//! | Claude Code | `.claude/settings.json`      | SessionStart, UserPromptSubmit, PreToolUse |
//! | Codex CLI   | `.codex/hooks.json`          | SessionStart, UserPromptSubmit, PreToolUse |
//! | Gemini CLI  | `.gemini/settings.json`      | BeforeAgent, AfterAgent, Notification, SessionEnd |
//! | Cursor      | `.cursor/hooks.json`         | preToolUse, beforeMCPExecution (sessionStart skipped — Cursor bug) |
//!
//! The merge is non-destructive: only the processkit-managed hook entries
//! (identified by a `_processkit_managed` marker key for Claude, fixed event
//! keys for Codex, or a command path marker for Cursor) are added/replaced;
//! any user-added entries in other positions are preserved.
//!
//! ## Cursor known limitations (as of 2026-04-17)
//!
//! - **sessionStart is buggy**: Cursor has a known platform bug where
//!   `sessionStart` hook output does not reach the agent window. For this
//!   reason aibox does NOT wire `emit_compliance_contract.py` as a
//!   `sessionStart` hook for Cursor. When the bug is fixed upstream, add a
//!   `sessionStart` entry that calls the compliance contract script.
//!   Reference: Cursor forum bug (tracked internally as CUR-BUG-001).
//!
//! - **beforeSubmitPrompt cannot inject context**: Cursor's
//!   `beforeSubmitPrompt` hook cannot inject additional context into the
//!   turn. The `preToolUse` gate is the primary enforcement mechanism.
//!
//! - **Subagent tool calls**: Plugin hooks (preToolUse, beforeMCPExecution)
//!   do not cover tool calls made by subagents spawned via Cursor's
//!   background agent feature. The gate script will not fire for subagent
//!   writes to `context/`. This is an upstream limitation of Cursor's hook
//!   architecture.

mod claude;
mod codex;
mod cursor;
mod gemini;
mod regenerate;
mod scripts;

pub use regenerate::regenerate_hook_configs;
