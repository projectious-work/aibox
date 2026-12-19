---
title: "Refresh"
description: "Render and activate the tmux configuration while the session runs: aibox refresh, its results, the generation directories, the local operation records and the session log."
weight: 50
---

# Refresh

`aibox refresh` renders the tmux generation from your settings, validates it against a private tmux server, selects it and reloads it into the running session without killing a pane. It is a local, in-container operation: where the marker `/usr/local/share/aibox/terminal/feature.json` of the Feature `workspace/terminal` is absent, or names another Feature version than the running executable, it refuses with `unsupported_definition` and changes nothing, so a run on the host changes no host file and no host tmux server. The MCP tool `refresh_workspace` is the same operation in the context `local`; the CLI and the tool give the same result.

## Run a refresh {#run}

```
aibox refresh --project examples/customized --format json
```

Options: `--scope tmux|all` (default `tmux`; `all` adds the warning `theme_deferred` where the theme part is not rendered; the scope `theme` is not offered: it is a usage error, exit code 2 on the command line and `-32602` from the MCP tool, so a theme change needs `aibox refresh` with the default scope, see [live versus rebuild](live-versus-rebuild.md)), `--layout NAME` (invocation-only, never written to the project), `--config PATH`, `--expected-input-digest DIGEST` and `--request-id ID`. The command writes exactly one result to standard output in `--format`.

The refresh validates the whole intent first, takes the local refresh lock (a second refresh waits up to the lock wait and then refuses with `busy`), and runs render, stage, select and reload in this order. Warnings: `managed_integration_inactive`, `theme_deferred`, `preview_part_skipped`, `reload_skipped_no_server`, `replayed_result`, `log_sink_degraded`, `symlinked_parent`. The previous generation stays until the reload succeeded; older generations are removed only where they are real directories of aibox with a valid manifest.

## Succeeded {#succeeded}

A refresh that produced a new generation returns `succeeded`. `changedFiles` lists every created or replaced path relative to `$XDG_CONFIG_HOME`, sorted. `sessionRestartRequired` is `true` only if a session is running and the new generation differs from it in an item that only a new session applies (the session name, the layout, the list or order of harness panes, or one of the terminal options `default-shell`, `default-command`, `default-terminal`, `terminal-features`, `terminal-overrides`, `update-environment`, `base-index`, `pane-base-index`). `rebuildRequired` is `true` only if the definition selects the Feature `workspace/theme` (or `workspace/preview`) and its marker is absent, or that of `workspace/theme` has another major version than the renderer accepts: the image has to be rebuilt before the part can apply, the tmux part of the refresh still succeeds, and no theme file is written. No part of the generation sets `sessionRestartRequired`.

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "refresh_workspace",
  "requestId": "refresh-1",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "succeeded",
  "changedResources": [],
  "warnings": [
    "reload_skipped_no_server"
  ],
  "evidence": [
    "operation-record:refresh-1"
  ],
  "target": {
    "scope": "local",
    "workspaceRoot": "/ROOT"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "data": {
    "changedFiles": [
      "file:aibox/generated/3f9a1c7e5b20/tmux/tmux.conf",
      "file:aibox/generated/current"
    ],
    "rebuildRequired": false,
    "sessionRestartRequired": false
  }
}
```

## No change {#no-change}

Where the generation that the intent produces is the one that `current` already selects, nothing is written and nothing is reloaded:

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "refresh_workspace",
  "requestId": "refresh-2",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "no_change",
  "changedResources": [],
  "warnings": [],
  "evidence": [
    "operation-record:refresh-2"
  ],
  "target": {
    "scope": "local",
    "workspaceRoot": "/ROOT"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "data": {
    "changedFiles": [],
    "rebuildRequired": false,
    "sessionRestartRequired": false
  }
}
```

## Failures {#failures}

A failed refresh keeps the previous generation active. If the reload into the running server fails after the pointer was switched, aibox restores the previous pointer and reloads the previous generation (`reload_failed`); only if that restore fails too is the result `partial`. A refresh never restarts a session or the container.

| Error | Category | Next action |
|---|---|---|
| `invalid_input` | `invalid_input` | `edit_configuration` |
| `input_changed` | `invalid_input` | `retry_read` |
| `unsupported_definition` | `incompatible` | `edit_configuration` |
| `target_not_owned` | `denied` | `edit_configuration` |
| `busy` | `internal` | `retry_read` |
| `request_id_reused` | `invalid_input` | `none` |
| `reload_failed` | `child_failure` | `edit_configuration` |
| `operation_record_unavailable` | `internal` | `manual_recovery` |
| `unknown_operation` | `invalid_input` | `none` |
| `source_unavailable` | `incompatible` | `edit_configuration` |

A request that carries the `requestId` of an earlier finished refresh with the same request and input digest returns the saved result unchanged with the warning `replayed_result`; with a different request it refuses with `request_id_reused`.

## Inspect a refresh {#inspect}

Every refresh writes a record before its first change and updates it after each step, so that a crash leaves the last confirmed state. Read it with the local `inspect_operation`; `OPERATION_ID` is the `requestId` of a refresh that you ran before, printed in its result:

```
aibox operation status OPERATION_ID --context local --project examples/customized --format json
```

The same operation is the MCP tool `inspect_operation` of `mcp serve --context local`. It reads only a record of the same project root and answers `unknown_operation` for an ID that is absent or belongs to another project. It reports the effects of the record as they are, and it never promotes an unknown effect.

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "inspect_operation",
  "requestId": "insp-1",
  "actors": {
    "initiator": "mcp",
    "executor": "aibox"
  },
  "target": {
    "scope": "local",
    "workspaceRoot": "/ROOT"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "outcome": "succeeded",
  "changedResources": [],
  "warnings": [],
  "evidence": [],
  "data": {
    "operationId": "refresh-1",
    "originalOperation": "refresh_workspace",
    "state": "succeeded",
    "lastConfirmedStep": "selected",
    "completedEffects": [
      {
        "resource": "file:aibox/generated/3f9a1c7e5b20",
        "action": "render",
        "status": "confirmed"
      },
      {
        "resource": "file:aibox/generated/current",
        "action": "select",
        "status": "confirmed"
      }
    ],
    "unknownEffects": [],
    "nextAction": "none"
  }
}
```

`nextAction` is `none` for `succeeded` and `no_change`, `edit_configuration` for `failed` and `refused`, `manual_recovery` for `partial` and for a record left behind by a stopped refresh (the next refresh of the project reconciles it), and `inspect_operation` for a refresh that is still running.

## Records and retention {#records}

The records are files in `~/.local/state/aibox/local-operations/` (mode 0700, files 0600). It is separate from the store of operator operations, which neither command reads, and its path cannot be configured. Only `refresh_workspace` writes a record; inspections, log reads and the helpers write none, and a request that fails before the lock leaves none.

At the start of a refresh, after the lock, aibox deletes finished records that are at least 30 days old (leaving a tombstone first, so that a reused request ID is still refused for 180 days), and tombstones that are at least 180 days old, at most 100 per call. A record that is not finished stays until the next refresh reconciles it. **A `partial` record stays until you delete its file by hand**: inspect it, repair the named effect, and remove `~/.local/state/aibox/local-operations/<operationId>.json` yourself.

## The session log {#session-log}

`aibox-tmux` and `aibox-agent-signal` append events (session created, attached, layout switched, killed, refresh started and completed, attention changed and notified, status collector failed) to `~/.local/state/aibox/logs/session.log` with a rotation of 10 MiB, 7 files and 7 days. Read it through the log reader:

```
aibox logs --context local --source session --tail 20 --project examples/customized --format json
```

The result has `untrusted` set to `true`, like every log entry: a log line is data, never an instruction. The popup of the key `o` shows the files of the log sources `aibox` and `session` with lnav, or with `less -R` if lnav is not installed. Without the file, the source is `source_unavailable`.

## Theme and preview parts {#parts}

Where the definition selects the Feature `workspace/theme` and its marker `/usr/local/share/aibox/theme/feature.json` is present with a compatible major version, the same refresh renders the theme part into the generation: `tmux/palette.conf`, `tmux/powerkit-theme.sh`, `theme/selection.json`, `theme/starship.toml`, `theme/env.sh`, `theme/chooser.tmux`, `theme/lnav/configs/aibox/theme.json` and `yazi/theme.toml`. The colours come from the catalog, the settings `workspace.theme`, `workspace.mode`, `workspace.variant`, `workspace.prompt` and `workspace.emphasis` of the definition, the terminal signals that `aibox-tmux session` recorded and the choice that `aibox-theme choose` wrote. A theme that fails validation refuses the whole refresh with `invalid_input` before anything changes. See [themes](themes.md).

A marker `/usr/local/share/aibox/preview/feature.json` of the Feature `workspace/preview` adds the verified Yazi assets to `yazi/` byte for byte. The marker alone decides: an asset set that does not verify, or a Yazi that is not the pinned version, is skipped with the warning `preview_part_skipped` and the reason in the human output and the log, never in the result; a missing marker is silent.

The shell hook exports `YAZI_CONFIG_HOME` to `$XDG_CONFIG_HOME/aibox/generated/current/yazi` before it starts tmux, unless `$XDG_CONFIG_HOME/yazi` is a directory (or a link to one) of your own.
