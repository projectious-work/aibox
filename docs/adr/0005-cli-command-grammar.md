# 0005. CLI command grammar

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** the owner, through the frozen specification operator-interface@v1

## Context

The company standard for application engineering asks a CLI to record which
grammar style it follows. aibox v1 has one binary with an operation set that
the MCP server shares: inspect, logs, refresh (V1-11), the five lifecycle commands, status,
operation status, attach, mcp serve, version and help. The CLI and the MCP
tools must return the same result for the same request.

## Decision

- Style A, a Unix utility with Git-style subcommands:
  `aibox <command> [<subcommand>] [options]`. Two commands have a
  subcommand: `mcp serve` and `operation status`.
- A flag is `--name value` or `--name=value`. There are no short flags except
  `-h`. `--` ends the options; the one operand of `operation status` may
  follow it. A repeated flag is a usage error unless the flag is repeatable
  (`--env-file`).
- `-h` and `--help` print help to standard output and exit 0, ignoring every
  other argument. Help opens with examples.
- Two kinds of rejection. A malformed command line (unknown command or flag,
  positional, wrong context for a flag) is a usage error: exit 2 and one
  bootstrap line on standard error. A command line that is well formed but
  carries a value the operation refuses (for example a bad `--tail`) is an
  `invalid_request` result with exit 2.
- Commands that are not available (doctor, migrate, completion, exec,
  config set) are usage errors, not stubs.
- A flag that holds a secret does not exist; secrets arrive only through
  settings files and the environment.
- The CLI and the MCP adapter call the same use case for each operation and do
  not import each other. An architecture test checks this.

## Command table

| Command | Operation | Class | Context (default) |
|---|---|---|---|
| `version`, `help` | none | none | none |
| `inspect` | `inspect_workspace` | read | local |
| `logs` | `read_logs` | read | local or operator (local) |
| `refresh` | `refresh_workspace` | mutating | local (local; scopes `tmux` and `all`, V1-11) |
| `build` | `build_environment` | mutating | operator |
| `up` | `start_environment` | mutating | operator |
| `stop` | `stop_environment` | mutating | operator |
| `remove` | `remove_environment` | mutating | operator |
| `rebuild` | `rebuild_environment` | mutating | operator |
| `status` | `inspect_environment` | read | operator |
| `operation status` | `inspect_operation` | read | operator or local (operator; the local variant reads the local record store and refuses `--policy`, V1-11) |
| `attach` | none (human only) | none | operator |
| `mcp serve` | none | none | knowledge, local or operator (knowledge) |

A `--context` value outside the command's contexts is a usage error.

## Deviations from the company CLI standard

- Destructive commands offer no `--dry-run`: `status` shows the exact target
  and the input digest, and the confirmation shows the summary of the
  environment-lifecycle approval.
- No `--quiet` and no `--verbose`: `--log-level` is the one control.
- No one-letter options except `-h`.
- No shell completion.

## Departure from the MCP recommendation (OI-014)

Where the closed schema of a tool rejects a request, the MCP server answers
with the protocol error -32602 and `error.data.code` `invalid_input`, and the
CLI answers the same input with an `invalid_request` result and exit 2. The
MCP 2025-11-25 recommendation is to report an input-validation error as a tool
execution error, so that the model can correct itself. aibox departs from it
knowingly: a request that fails its schema is not an operation, no use case
runs, and one stable code identifies the error in both interfaces.

## Consequences

The grammar is small and stable; a new command needs a new operation in the
specification first. Users of kubectl-style `noun verb` will find
`operation status` the only such form. Changing the grammar needs a new ADR
that supersedes this one.
