---
title: "Sidebar sources and limits"
description: "What each harness can tell the sidebar, how to wire the one metric source, what the sidebar does not deliver and which premises are still unverified."
weight: 93
---

# Sidebar sources and limits

`harness-sidebar@v2`, Feature `workspace/sidebar` 1.0.0.

## Per harness

The state of a pane comes from the attention signals of the terminal workspace, so what reaches the sidebar is what the harness integration can send. The level is the one of the terminal workspace, never a uniform claim: `partial` for claude, codex, gemini (and the host-only cursor, which is never listed) and `manual` for the other eight.

| Harness | Level | Events that reach the sidebar | State it cannot show | Metric source |
|---|---|---|---|---|
| claude | `partial` | working, waiting for you, done, error through the hooks that `aibox-harness merge` wires | `error` only through the end of the pane; background work shows `no signal <age>` | `claude-statusline` (context, fiveHour, weekly) |
| codex | `partial` | working and waiting for you | a codex pane stays `working` until its pane ends (Stop is unsupported) | none: `no_source` |
| gemini | `partial` | the events its hooks can send | the states its hooks cannot send | none: `no_source` |
| aider, continue, copilot, opencode, hermes, tau, vibe, pi | `manual` | only what you send yourself with `aibox-agent-signal` | everything else: the pane is `unknown` (`no signal yet`) | none: `no_source` |

A pane is listed if it has the attention option `@aibox_attention_harness` (or the role `harness`; the role is optional input) and is not the sidebar. Plain shell panes and host-only identities are never listed. Rows are ordered as the window and pane order; the second pane of a harness is labelled with an ordinal (`claude 2`); at most 24 rows are listed and the rest are counted (`+N panes not listed`). `showUnknown` false hides the `unknown` rows and counts them (`+N unknown hidden`).

## The one source: the Claude Code status line

Claude Code passes a JSON document on standard input to its configured status-line command. The sidebar takes the few integers it needs from it, through `aibox-sidebar ingest --source claude-statusline`. aibox writes no provider file and no hook: the step is yours. Set the status-line command to:

```sh
sh -c 'command -v aibox-sidebar >/dev/null 2>&1 || exit 0; exec aibox-sidebar ingest --source claude-statusline'
```

The provider shows what the command prints and `ingest` prints nothing, so with this command the status line is empty. If you already have a status line, use the wrapper, which keeps yours:

```sh
sh -c 'p=$(cat); command -v aibox-sidebar >/dev/null 2>&1 && printf %s "$p" | aibox-sidebar ingest --source claude-statusline; printf %s "$p" | <your status-line command>'
```

Both are guarded: where `aibox-sidebar` is absent (for example the host with the same project file) nothing fails and nothing prints. Until you take the step, and in version 1.0.0 also after it, every metric reads `source_not_qualified`: the pins of the Feature ship every metric unverified (see Qualification), so the pane shows no number before a human has run the qualification step. `not_configured` is the reason only for a metric that is qualified and has no record.

What ingest keeps: the context sum (`/context_window/current_usage/input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`) and `/context_window/context_window_size`, the two percentages `/rate_limits/five_hour/used_percentage` and `/rate_limits/seven_day/used_percentage` with their `resets_at`, the version `/version` and a time. It ignores every other member (the session id, the transcript path, the working directory, the model, the cost) and stores and logs none of them. `used_percentage` of the context is not read: the sidebar shows tokens over the full window, which differs from the provider's number relative to its auto-compact window. The cost is never used (session usage has no source, and a price is not a token count).

The record is a small file below `${XDG_STATE_HOME:-$HOME/.local/state}/aibox/sidebar`, mode 0600 in a directory of mode 0700, written by a temporary file and a rename. The time of a record is the last change of its values: a status line that runs again with the same numbers keeps the earlier time. `aibox-sidebar run` deletes a session record whose pane is gone and that is older than 3600 seconds, and an account record older than 604800 seconds, at most once per 60 seconds, and no other file. Ingest finishes within 2 seconds, never waits for a terminal and always exits 0; a refusal is logged as `sidebar.source_failed` with a reason (`invalid_json`, `too_large`, `timeout`, `no_mapped_field`, `write_failed`, `no_pane`), at most once per 60 seconds per reason.

### Qualification

Each metric is qualified on its own, against the provider version that is running. The Feature ships `pins.json` with a status per metric and the verified major.minor. A metric that is `unverified` shows `source_not_qualified` even where a record exists; a record of another major.minor, or without a version, shows `version_not_qualified`. The shipped pins stay `unverified` until a human has run the qualification journey against the pinned Claude Code on a disposable host; a later patch release does not need a new check.

## What is not delivered

- no guide `sidebar` for MCP clients (it is reserved by operator-interface@v4; `aibox up` and the MCP tool `start_environment` start the environment and no tool reads the sidebar);
- no key and no status segment of the terminal workspace: the keys come from the snippet you include (a later terminal-workspace@v4 would carry a marker-driven sidebar part);
- no provider API, billing page or admin endpoint: no network at all, no network connection, no DNS lookup, and no credential read or stored; v0's opt-in quota polling is not carried over;
- no session usage figure (`use` is always `unavailable`, `no_source`);
- no configuration of thresholds (10, 300, 600 and 3600 seconds are fixed) and no theme colours (a later workspace-theme version);
- the inert settings `show-quota` and `admin-usage` of the terminal workspace are not read;
- no wiring of the provider: harness-state@v3 would need a status-line entry kind before `aibox-harness merge` could write it;
- the pane is placed at the left at the moment it opens; a later `select-layout` may move it and nothing re-places it.

## Premises

The design rests on eight premises; each has a check step until it is verified.

| Premise | Status |
|---|---|
| U1 `@aibox_attention_updated` is a base-10 integer of Unix seconds | verified by code |
| U2 tmux 3.5a `split-window -f -h -b -d -l N` gives a full-height pane at the left, and `list-panes -s` accepts the window size, `#{pid}` and user options | verified by observation |
| U3 the pinned Claude Code passes the status-line document with the pointers, types, units and relations above | unverified |
| U4 `set-hook -g client-attached[91]` is free and fires for a client that attaches to an existing session | partly verified |
| U5 while a harness runs, the foreground command of its pane is not a shell | unverified |
| U6 `strace` is present in the gate image | unverified |
| U7 the second field of `TMUX` is the pid of the tmux server | verified by observation |
| U8 `aibox-tmux reload` keeps the keys and the hook of a user snippet | unverified |
