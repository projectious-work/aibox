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

This happened in two ways:

- Interactive `aibox init` offered no context-mode choice. Every new project
  started in processkit mode and registered processkit hooks and MCP servers.
  A user who then set `mode = "harness-only"` kept all of them.
- In harness-only mode, `aibox apply` stopped writing processkit entries but
  never removed the existing ones.

**Fixed**

- `aibox apply` (and `aibox init`) in harness-only mode now removes the
  processkit entries that aibox registered from `.claude/settings.json`,
  `.claude/settings.local.json`, `.codex/hooks.json`, `.codex/config.toml`,
  `.cursor/hooks.json`, `.cursor/mcp.json`, `.cursor/settings.json`,
  `.gemini/settings.json`, `.mcp.json` and `.continue/mcpServers/`. Only
  entries that aibox owns are removed, and user-authored hooks, servers and
  permissions are kept. Before it changes a file for the first time, aibox
  writes a backup to `<file>.bak`. If that name is taken, it uses
  `<file>.bak.N`. A second apply changes nothing.
- Hook registration now checks the context mode. Harness-only projects get
  the aibox attention hooks (`aibox-agent-signal`) and no processkit hook.
  Projects in processkit mode are registered as before.
- Interactive `aibox init` asks for the project context: processkit (the
  default) or harness-only.

**Upgrade**

Run `aibox apply` in each affected project. A rebuild is not needed. The
repair script for harness files is no longer necessary.

[Full v0.35.6 release notes](https://github.com/projectious-work/aibox/releases/tag/v0.35.6)
