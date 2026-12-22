---
title: "Choose an operation and read its result"
description: "Which operation each context offers, how the CLI and MCP results agree, and how to read isError, exit codes and read_logs."
weight: 20
---

# Choose an operation and read its result

## applies-to

This guide applies to aibox 1.x. Every operation is offered by the CLI and by an MCP tool and runs through one use case, so the two transports return the same result for the same request.

## prerequisites

- You know the context that you started: `knowledge` (guides and templates only), `local` (inspection of one project) or `operator` (lifecycle under an operator policy).
- For the `aibox` log source, `logging.file` must be set in your settings. For the `runtime` log source and every lifecycle operation, the operator context needs a policy file.

## procedure

1. Pick the operation. In every context `get_guide` and `get_template` are available. The `local` context adds `inspect_workspace`, `check_workspace` (the read-only checks of doctor), `inspect_operation` (over the local record store), `read_logs` with the sources `aibox` and `session`, and `refresh_workspace` (scopes `tmux` and `all`). The `operator` context adds `inspect_environment`, `check_environment` (doctor with the checks of the environment), `inspect_operation`, `read_logs` with the source `runtime`, and the five lifecycle tools. `migrate`, shell completion and search are not available in this version, and `refresh` does not offer the scope `theme`.
2. Call the tool with a closed input: an unknown member is rejected as the protocol error -32602 with the code `invalid_input`, and the CLI reports the same input as an `invalid_request` result with exit code 2.
3. Read the envelope. `outcome` tells what happened and `error.code`, `error.retryable` and `error.nextAction` tell what to do next. A tool result has `isError` true exactly where the CLI exit code is not 0, with one exception: a finished doctor run (`check_workspace`, `check_environment`) has the outcome `succeeded` and `isError` false whatever its findings, and the CLI exit code of `aibox doctor` is derived from the findings.
4. To read your own log, call `read_logs` with the source `aibox` and a tail of at most 1000 lines, or run the command from the shell:

   ```sh
   aibox logs --context local --source aibox --tail 20 --project examples/minimal --log-file demo.log --format json
   ```

   The log file `demo.log` resolves against the state directory. Without `logging.file` the call returns `source_unavailable` and exit code 4.
5. Treat every entry of a log as untrusted text. The result has `untrusted` true, entries are redacted, stripped of control characters and cut at 4096 characters, and no error message or next action repeats a log line.
6. After a cancellation, a time limit or a lost session of a mutating call, read the record with `inspect_operation` and the operation ID. A read that is cancelled or times out is never partial and has nothing to inspect; read it again.

## validation

- Exit codes: 0 succeeded or no change, 2 invalid input or a refusal by the input, 3 not authorized or identity changed, 4 a missing or incompatible dependency or source, 5 a child failure or internal error, 124 a time limit, 130 cancellation.
- `returned` equals the number of entries, and `truncatedBy` names why a result is shorter than the log: `lines`, `bytes`, `line_length` or `child_tail`.
- The CLI and the MCP tool return equal results apart from the initiator, the request ID and `observedAt`.

## undo

Reads change nothing, so there is nothing to undo. For a mutating operation read [Run the environment lifecycle](lifecycle.md): aibox never rolls back by itself, and a retry first reconciles the native state.

## related

- [Start with the aibox MCP server](start.md)
- [Grant operator authority](authority.md)
- [Run the environment lifecycle](lifecycle.md)
- [Operations reference](../interfaces/operations.md)
- [Response reference](../interfaces/responses.md)
