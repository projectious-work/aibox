---
title: "MCP files and hooks"
description: "Merge managed MCP server and hook entries into the project-scope native files of the harnesses, without touching your own entries."
weight: 30
---

# MCP files and hooks

`aibox-harness merge` writes managed MCP server entries and hooks into the project-scope native files of the harnesses. It writes nothing unless you give it a source document, and it never writes files in the home.

## Ownership {#ownership}

Every managed entry carries a marker with an owner, a name and a SHA-256 over the whole entry. A run touches only entries it owns and whose hash still matches. An entry you edited (the hash differs), an entry of another owner and an entry without a marker are never changed; the merge reports them as skipped with `user_edited`, `foreign_owner` or `name_collision`. Within one file your own entry always wins.

An entry in the project MCP file of pi or Claude Code overrides an entry of the same name at user scope. Do not expect your personal entry in the home to win across scopes.

The merge never writes permission, approval, sandbox, trust or network members and never registers an `aibox` executable as an MCP server (an entry whose command is `aibox` is skipped as `operator_endpoint`).

## Merge rules {#merge-rules}

- The source is a document of `aibox.managed-entries/v1`: one owner, MCP servers with a name, a command, arguments and the names of environment variables to pass through, and hooks. No value of a variable, token or header can be written in it.
- A native file that does not parse, or has a shape the merge does not accept, is refused and left byte-identical. Duplicate keys are refused.
- A write is atomic (a temporary file and a rename) and keeps the mode of the file. A second run with the same input changes nothing.
- An entry that disappeared from the source is removed only when its hash still matches.
- A path that leaves the project, a target that is a link, and a project that is the home or contains it are refused (`path_escape`, `not_regular_file`).
- `--dry-run` prints the result and writes nothing.

## Supported harnesses {#supported-harnesses}

| Harness | MCP file | Hook file |
|---|---|---|
| `claude` | `.mcp.json` | `.claude/settings.json` |
| `codex` | `.codex/config.toml` | `.codex/hooks.json` |
| `gemini` | `.gemini/settings.json` | `.gemini/settings.json` |
| `continue` | `.continue/mcpServers/<name>.json` | none |
| `pi` | `.pi/mcp.json` | none |
| `cursor` | `.cursor/mcp.json` | `.cursor/hooks.json` |

Cursor is host-only. The files .cursor/mcp.json and .cursor/hooks.json are executed on the host by Cursor, not in the container; a merged Cursor entry runs on the host. The merge writes Cursor files only when `cursor` is named in the definition.

pi reads .pi/mcp.json only after the user grants project trust, granting it also loads .pi/extensions (executable code), and pi ignores mcp.json when pi-mcp-adapter or -builtin:mcp is installed; aibox never grants trust. A project entry replaces a user-level entry of the same name, and names of pi that are equal after replacing `-` by `_` are treated as one name (`name_collision`).

## Unsupported harnesses {#unsupported-harnesses}

A selected harness without a native target gets one result element with the action `unsupported` and the reason `no_native_target`, so it is never reported as success and never silently ignored. This applies to `aider`, `copilot`, `opencode`, `hermes`, `tau` and `vibe`, and to hooks for `continue` and `pi`. The hooks of pi are TypeScript extensions, which are executable code and not a file that can be merged. Naming such a harness with `--harness` exits 2.

## Permissions {#permissions}

The merge is a project-file edit made by the container user. It writes no permission or approval member, so a merged entry does not grant a harness anything it did not have. Review the merged files like any other change before you commit them.

## Example {#example}

```sh
aibox-harness merge --project . --source .devcontainer/managed-entries.example.json --dry-run
aibox-harness merge --project . --source .devcontainer/managed-entries.example.json
```

The sample `examples/harnesses/.devcontainer/managed-entries.example.json` holds one local server and one hook for the owner `aibox`; no lifecycle step applies it.
