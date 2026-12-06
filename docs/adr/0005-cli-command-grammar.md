# 0005. CLI command grammar

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** the owner, through the frozen specification operator-interface@v1

## Context

The company standard for application engineering asks a CLI to record which
grammar style it follows. aibox v1 has one binary with an operation set that
the MCP server shares: inspect, logs, the five lifecycle commands, status,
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
- Commands that are not available (doctor, refresh, migrate, completion, exec,
  config set) are usage errors, not stubs.
- A flag that holds a secret does not exist; secrets arrive only through
  settings files and the environment.
- The CLI and the MCP adapter call the same use case for each operation and do
  not import each other. An architecture test checks this.

## Consequences

The grammar is small and stable; a new command needs a new operation in the
specification first. Users of kubectl-style `noun verb` will find
`operation status` the only such form. Changing the grammar needs a new ADR
that supersedes this one.
