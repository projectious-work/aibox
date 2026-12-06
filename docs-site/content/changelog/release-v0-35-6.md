---
title: "v0.35.6 (unreleased) — Harness-only projects stay free of processkit hooks"
description: "Projects without processkit no longer keep processkit hooks, MCP servers or permissions in their harness files; aibox apply removes those that earlier versions left behind."
date: 2026-12-06
author: "projectious.work"
tags: [release]
draft: true
---

<!-- Unreleased: the v0.35.6 release commit sets the date, removes
`draft: true` and drops "(unreleased)" from the title. -->

v0.35.6 fixes projects with `[context] mode = "harness-only"`, which use AI
harnesses without processkit. Their harness files could still hold
processkit hooks, MCP servers and permissions: hooks that run
`context/skills/processkit/skill-gate/scripts/*.py`, the `processkit-gateway`
MCP server, `mcp__processkit-*` permissions and `_processkit*` sidecar keys.
The scripts are not installed in such a project, so Claude Code reported an
unknown hook and refused to run prompts.

This happened in three ways:

- Interactive `aibox init` offered no context-mode choice. Every new project
  started in processkit mode and registered processkit hooks and MCP servers.
  A user who then set `mode = "harness-only"` kept all of them.
- In harness-only mode, `aibox apply` stopped writing processkit entries but
  never removed the existing ones.
- In processkit mode, `aibox apply` registered the processkit hooks even when
  no processkit content was installed: `[processkit].version = "unset"`, or an
  install that failed.

**Fixed**

- `aibox apply` (and `aibox init`) in harness-only mode now removes the
  processkit entries that aibox registered from `.claude/settings.json`,
  `.claude/settings.local.json`, `.codex/hooks.json`, `.codex/config.toml`,
  `.cursor/hooks.json`, `.cursor/mcp.json`, `.cursor/settings.json`,
  `.gemini/settings.json`, `.mcp.json` and `.continue/mcpServers/`. It
  removes only entries it can prove it wrote: hooks with aibox's processkit
  marker or a `context/skills/processkit/` script; MCP servers that run such
  a script; permissions listed in aibox's sidecars or snapshots. A name such
  as `processkit-mine` is not proof, so hand-written servers stay, and so do
  their permissions and any `permissions.deny` or `permissions.ask` entry
  that aibox did not write. Before it changes a file for the first time,
  aibox writes a backup to `<file>.bak` (or `<file>.bak.N` if that name is
  taken), then replaces the file atomically. JSON files are rewritten with
  two-space indentation and sorted keys. `.codex/config.toml` keeps its
  comments. If a file cannot be parsed, aibox skips it, cleans the rest and
  names the skipped file in a warning. A second apply changes nothing.
- In harness-only mode, `aibox apply` also moves the command adapters and
  the Cursor rule that aibox generated from processkit into
  `.aibox/backup/<UTC timestamp>/`. That covers `.claude/skills/pk-*`,
  `.agents/skills/`, `.aibox-home/.codex/prompts/`, `.cursor/commands/`,
  `.gemini/commands/`, `.opencode/commands/`, legacy `.claude/commands/` and
  `.cursor/rules/processkit-compliance.md`. aibox moves a file only when its
  content still matches what aibox generates from a processkit source in the
  project. aibox keeps a file you changed, or one whose processkit source is
  gone, and names it in a warning.
- Hook registration now checks the context mode and the installed content.
  A processkit hook is registered only in processkit mode, and only when its
  script is installed. Otherwise `aibox apply` registers no processkit hook
  and prints one warning that names the missing content and explains how to
  install processkit or switch to harness-only. Harness-only projects get the
  aibox attention hooks (`aibox-agent-signal`). Projects with installed
  processkit content are registered as before.
- Interactive `aibox init` asks for the project context: processkit (the
  default) or harness-only.

**Upgrade**

Run `aibox apply` in each affected project. A rebuild is not needed. The
repair script for harness files is no longer necessary.

[Full v0.35.6 release notes](https://github.com/projectious-work/aibox/releases/tag/v0.35.6)
