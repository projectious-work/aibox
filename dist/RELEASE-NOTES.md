# aibox v0.35.6 — 2026-12-06

**Summary:** This patch keeps processkit out of harness-only projects. Their
harness files no longer hold processkit hooks, MCP servers or permissions, so
Claude Code runs prompts again.

## Fixed

- `aibox apply` and `aibox init` in harness-only mode now remove the
  processkit hooks, MCP servers, permissions and `_processkit*` sidecar keys
  that aibox registered in harness files. Only entries aibox can prove it
  wrote are removed; hand-written servers and permissions stay. Before the
  first change to a file, aibox writes `<file>.bak` (or `<file>.bak.N`). A
  second run changes nothing (#541).
- In harness-only mode, `aibox apply` moves the command adapters and the
  Cursor rule generated from processkit into `.aibox/backup/<UTC timestamp>/`.
  Files you changed are kept and named in a warning.
- Processkit hooks are registered only in processkit mode and only when their
  scripts are installed. Otherwise `aibox apply` prints one warning. Harness-only
  projects get the aibox attention hooks.
- Interactive `aibox init` now asks for the project context: processkit (the
  default) or harness-only.

## Upgrade

Run `aibox apply` in each affected project. A rebuild is not needed.
