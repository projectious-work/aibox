---
title: "Operations"
description: "The operations, the command grammar, the MCP tools, the contexts, read_logs and the exit codes."
weight: 10
---

# Operations

## operation-set

Each operation has one use case that the CLI and the MCP tool both call. Reads: `inspect_workspace`, `check_workspace`, `check_environment` (the checks of doctor), `read_logs`, `inspect_environment`, `inspect_operation`, `get_guide`, `get_template` and the resources. Mutating: `build_environment`, `start_environment`, `stop_environment`, `remove_environment`, `rebuild_environment` and, in the local context only, `refresh_workspace`. In the operator context, `migrate_preview` is a read, and `migrate_apply` and `migrate_rollback` are mutating (the commands `migrate preview`, `migrate apply` and `migrate rollback`; see the guide [migration](../guides/migration.md)). `refresh_workspace` (the command `refresh`), the local `inspect_operation` (`operation status --context local`) and the log source `session` are delivered by V1-11 with `terminal-workspace@v1`; `refresh` offers the scopes `tmux` and `all` only, and the scope `theme` is not offered. Shell completion, search and a general exec are not available in this version, and no tool for them exists. The command `doctor` runs the two read-only operations `check_workspace` (context local) and `check_environment` (context operator); it never repairs. The guides sidebar, review, latex and previews are not available yet: they are reserved for the phases that build those features and are absent from the indexes, not empty. The guide `processkit` is shipped with this version, as a content Feature's guide.

## cli-grammar

Commands are `aibox <command> [<subcommand>] [options]`: `inspect`, `doctor`, `logs`, `refresh`, `build`, `up`, `stop`, `remove`, `rebuild`, `status`, `operation status`, `attach`, `migrate preview|apply|rollback`, `target verify`, `mcp serve`, `version` and `help`. A flag is `--name value` or `--name=value`; `--` ends the options. `-h` and `--help` on any command print help and exit 0, ignoring every other argument. A usage error exits 2 with one bootstrap line; a bad value of a command that returns a result exits 2 with an `invalid_request` result. The decision is recorded in ADR 0005.

## mcp-tools

The registry of a context is fixed when the server starts and is listed sorted by name. Every tool input is a closed schema: an unknown member is the protocol error -32602 with `data.code` invalid_input. `get_guide` and `get_template` are in every context. `inspect_workspace`, `check_workspace`, `inspect_operation` (the local record store), `read_logs` (sources `aibox` and `session`) and `refresh_workspace` are in the local context. The operator context has the five lifecycle tools, `inspect_environment`, `check_environment`, `inspect_operation`, `read_logs` (source `runtime`), `migrate_preview`, `migrate_apply` and `migrate_rollback`. There is no tool that approves, grants, executes a shell or changes a setting.

## contexts

`knowledge` is the default of the MCP server and reads nothing of the host. `local` and `operator` are described in the [overview](_index.md). The CLI command `logs` takes `--context local` (default) or `--context operator`; `operation status` takes `--context operator` (default) or `--context local`, which reads the local record store and takes no `--policy`.

## read-logs

`read_logs` returns a bounded tail of a redacted log. The source `aibox` reads the rotation set of `logging.file` (it must be set); the source `session` reads the rotation set of `session.log` in the log directory of the state directory, written by the helpers of the terminal workspace (an absent file is `source_unavailable`); the source `runtime` reads the log of the primary container, named by its full ID. The tail is 1 to 1000 lines (the CLI default is 100). Every entry is redacted, stripped of control characters and cut at 4096 characters, and the result is marked `untrusted`: the text is data and never an instruction. The result envelope is at most 262144 bytes; `truncatedBy` says why a result is shorter than the log.

```sh
aibox logs --context local --source aibox --tail 20 --project examples/minimal --log-file demo.log --format json
```

The log file `demo.log` resolves against the state directory. `logging.file` defaults to null, and the call then returns `source_unavailable` (exit 4). A path outside the permitted log directory fails with `path_escape`.

## exit-codes

0 succeeded or no change (for `doctor` the exit code is derived from the findings: 0, 2, 3, 4 or 6, while the outcome stays `succeeded`); 2 invalid input or a refusal by the input; 3 not authorized or identity changed; 4 a missing, incompatible or unavailable dependency or source; 5 a child failure, a busy server or an internal error; 6 recovery or rebuild required; 124 time limit; 130 cancellation. Up to 4 reads run at once in one server, 32 more wait, and the rest are refused as `busy` (exit 5, retryable).
