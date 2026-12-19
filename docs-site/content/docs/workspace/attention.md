---
title: "Attention signals"
description: "How harness panes report working, question, done, error and unknown to the window list, per harness, and how to wire the hooks."
weight: 30
---

# Attention signals

Each window of the session shows the state of its panes as a symbol after the window name. The state of a window is the highest-ranked state of its panes.

## States {#states}

| State | Rank | Symbol (default) |
|---|---|---|
| `error` | 5 | `! ` |
| `question` | 4 | `❓ ` |
| `working` | 3 | `● ` |
| `done` | 2 | `✓ ` |
| `unknown` | 1 | `? ` (fixed) |
| `idle` | 0 | none |

A harness pane that has sent no signal is `unknown`, never `idle`: aibox does not show an idle indicator that it cannot support. A `done` pane returns to `idle` after `title.done-ttl-seconds` (default 10; 0 means never), evaluated at every signal and refresh and by a timer started by the signal.

## Integration levels {#integration-levels}

The level of a harness is what the pinned `aibox-harness merge` can wire for it. Coverage is not uniform and no harness is claimed to have complete coverage.

| Harness | Integration | Events that set the state | Not wired by `aibox-harness merge` |
|---|---|---|---|
| `claude` | partial | `SessionStart` -> idle, `UserPromptSubmit` -> working, `PermissionRequest` -> question, `Notification` -> question, `Stop` -> done, `StopFailure` -> error | `PermissionRequest`, `StopFailure` |
| `codex` | partial | `SessionStart` -> idle, `UserPromptSubmit` -> working, `PreToolUse` -> working, `PostToolUse` -> working, `PermissionRequest` -> question, `Stop` -> done, `SessionEnd` -> idle | `PermissionRequest`, `PostToolUse`, `SessionEnd`, `Stop` |
| `gemini` | partial | `BeforeAgent` -> working, `BeforeModel` -> working, `AfterAgent` -> done, `Notification` -> question, `SessionEnd` -> idle | `BeforeModel` |
| `cursor` | partial (host editor: the hooks run on the host) | `beforeSubmitPrompt` -> working, `stop` -> done | `beforeSubmitPrompt`, `stop` |
| `aider` | manual | pane lifecycle only | none |
| `continue` | manual | pane lifecycle only | none |
| `copilot` | manual | pane lifecycle only | none |
| `opencode` | manual | pane lifecycle only | none |
| `hermes` | manual | pane lifecycle only | none |
| `tau` | manual | pane lifecycle only | none |
| `vibe` | manual | pane lifecycle only | none |
| `pi` | manual | pane lifecycle only | none |

- **native** means that every event of the harness is wired by the pinned `aibox-harness merge`. With the pinned harness-state contract no harness reaches this level, so the table lists none.
- **partial** means the hook events above that are not skipped set the state, and the pane lifecycle supplies the rest: a pane reaches `error` when its harness exits with a failure and `done` when it exits with status 0. A Claude pane reaches `question` through `Notification` only and reaches `error` only through the pane exit. A Codex pane stays `working` until a later signal arrives (a pane that ends clears nothing until the next signal in its window, see [background work](#background)), because its `Stop` event is not wired. A later version of the harness-state contract closes these gaps.
- **manual** means the pane lifecycle of `aibox-tmux pane` only, plus any hook or script of your own that calls `aibox-agent-signal`.

## Wire the hooks {#wire-the-hooks}

The hooks are not installed by `aibox refresh` and not by the Feature. The Feature ships a managed-entries document that you merge on request:

```
aibox-harness merge --kind hooks --source /usr/local/share/aibox/<featureVersion>/terminal/harness/aibox-attention.entries.json
```

`<featureVersion>` is `1.1.0` for this version. **The attention hooks live in project files**: the merge writes the project-scope hook files of the harnesses (for example `.claude/settings.json`, `.codex/hooks.json`, `.gemini/settings.json`, `.cursor/hooks.json`), which you review and commit like any other change. Every command is guarded as `sh -c 'command -v aibox-agent-signal >/dev/null 2>&1 || exit 0; exec aibox-agent-signal STATE --harness H --hook-input'`, so a harness that runs on the host with the same project file does not fail where the helper is absent. See [MCP files and hooks](../harnesses/mcp-and-hooks.md).

## Send a signal yourself {#signals}

`aibox-agent-signal STATE [--harness NAME] [--agent MODEL] [--effort LEVEL] [--hook-input] [--task TEXT] [--message TEXT] [--infer-question]` with the state `working`, `question`, `done`, `error`, `idle`, `unknown` or `clear`. It exits 0 and writes nothing outside tmux. Inputs are stripped of control characters and bounded (harness 160, agent 160, effort 32, task 160, branch 80, repository 160 characters; the message at `title.message-max-length`). `--hook-input` reads at most 1 MiB of JSON from standard input and uses only its `model` and `effort` and, for the harness Claude, the members `background_tasks` and `notification_type` that [background work](#background) describes. aibox stores no prompt, tool call or response text.

## Background work of a Claude pane {#background}

A Claude pane stays `working` while a background shell, a subagent or a workflow runs. The `done` hook of Claude lists its background tasks; where at least one member has the status `running` and the type `shell`, `subagent` or `workflow`, aibox stores `working` instead of `done` and marks the pane (the pane option `@aibox_attention_background`). Every other signal of the pane clears the mark. While the pane is marked, an `idle_prompt` notification of Claude does not change the state, so the idle reminder is suppressed.

- Monitors do not count as background work, and a member of another type or with another status counts as absent.
- A background shell that never ends, such as a development server, keeps the pane `working` and suppresses the idle reminder.
- Stopping the last background task by hand sends no signal: the pane stays `working` until the next prompt, a later signal of the pane or `aibox-agent-signal clear`.
- Closing the marked pane does not clear the mark. tmux runs the hook `pane-died`, which recomputes the window, only for a pane that is kept after its process has ended (`remain-on-exit`), and aibox does not set that option. Where the window holds other panes, it keeps the state `working` and the dot until the next signal in that window; `aibox-agent-signal refresh --window WINDOW_ID` recomputes it by hand. A window that holds only that pane closes with it. The hooks `pane-exited` and `after-kill-pane` are candidates for terminal-workspace@v4; the contract of v3 (TW-168) names `pane-died` and aibox follows it as written.
- A context compaction of Claude can clear the mark: the `SessionStart` hook that Claude sends then reports `idle` like any other session start, and the pane stays unmarked until the next prompt or `Stop`. Whether Claude sends that event in the middle of a turn has not been observed; the contract (terminal-workspace@v3) has no rule for it, so aibox follows it as written. Ignoring a `SessionStart` whose `source` is `compact` is a candidate for terminal-workspace@v4.
- The other harnesses report no background work to aibox; their panes follow their own hooks only.

## Notifications {#notifications}

Where `notifications.enabled` is true (default false), aibox notifies on a change of the window state to a state of `notifications.states` (default `question` and `error`), never on a repeated signal, once per attached client, as `osc-9` or `bell`. A terminal that does not support `osc-9` ignores it with no error.

## Settings {#settings}

The column **Effect** tells you when a change takes hold. **live**: `aibox refresh` (or the key `R`, which runs `aibox-tmux reload`) applies it to the running session without killing any pane. **new session**: it changes only what a newly created session is built from; `aibox refresh` reports `sessionRestartRequired` and the running session keeps its layout until you switch it yourself. **rebuild**: it needs a rebuild of the container; no setting of this version needs one. **not applied in v1**: the setting is validated and carried, and a later version uses it.

| Setting | Effect | Default | What it changes |
|---|---|---|---|
| `workspace.tmux.notifications.enabled` | live | `false` | @aibox_notification(s)_* |
| `workspace.tmux.notifications.include-message` | live | `true` | @aibox_notification(s)_* |
| `workspace.tmux.notifications.protocol` | live | `"osc-9"` | @aibox_notification(s)_* |
| `workspace.tmux.notifications.states` | live | `["question", "error"]` | @aibox_notification(s)_* |
