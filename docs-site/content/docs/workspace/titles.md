---
title: "Titles and notifications"
description: "How aibox sets the terminal window title through tmux, what the placeholders show, and the terminals that ignore or disable title changes."
weight: 40
---

# Titles and notifications

aibox sets the outer terminal title only through tmux `set-titles on` and `set-titles-string`, which tmux sends with the standard xterm title sequence, and writes no title sequence of its own except the push and pop below. The prompt sets no title. Where `title.enabled` is false aibox sets `set-titles off` and an empty `set-titles-string`.

## Format {#format}

`title.format` defaults to `{state_symbol}{repository}{agent_suffix}` and is cut at `title.max-length` characters (default 60). The placeholders: `{state_symbol}`, `{state}`, `{project}`, `{session}`, `{window}`, `{window_index}`, `{pane}`, `{directory}`, `{directory_path}`, `{repository}`, `{branch}`, `{harness}`, `{agent}`, `{agent_suffix}`, `{task}`, `{message}`, `{elapsed}`. A blank format, an unknown or unterminated placeholder, a closing brace without a placeholder, a nested opening brace and a control character are refused with `invalid_input` and the offending path before anything changes. `aibox-tmux title [--preview] [--window ID]` prints the title that tmux shows for a window.

## What the placeholders show {#what-the-placeholders-show}

The default title holds a stable prefix (the repository, or the project name where there is no git repository), the attention symbol and the harness identity (`{state_symbol}`, `{repository}` and `{agent_suffix}`). It contains no file path, no task, no message, no prompt, no token and no user name.

The other placeholders show more, and only where you write them into `title.format`:

- `{directory_path}` and `{directory}` show a **path** of the working directory of the pane (`title.directory-style` selects the base name or the full path). A title shows what is in the path, for example a user name in a home directory.
- `{task}` shows the task text that a harness or script passed to `aibox-agent-signal`, and `{message}` shows its message. Both can hold anything the caller wrote.
- `{branch}`, `{window}`, `{session}`, `{project}`, `{harness}`, `{agent}`, `{state}` and `{elapsed}` show the stored value as text.

A title can be read by anyone who sees your terminal window, a screen share or a window list. Add these placeholders only if you accept that.

A stored value appears in a title only as text: `#(`, `#{`, `#[`, `$(`, a back tick, a double quote, a backslash, a line break or an escape character never runs a command, expands a format or sets a style.

## Terminals that disable title changes {#terminals-that-disable-title-changes}

A title is a request that the terminal may ignore. Some terminals let the user turn off title changes (a fixed title in the profile or configuration), and some programs that host a terminal, such as editors and multiplexers outside tmux, show their own title instead. Where the terminal ignores titles, the title degrades to the internal tmux header with no error. Ghostty and other xterm-compatible terminals accept the standard sequence; check the setting that fixes the title in your terminal if the title does not change.

`aibox-tmux session` saves the title of the terminal with the xterm title stack (`CSI 22;0 t`) before it attaches and, after the client returns, writes an empty title and restores it (`CSI 23;0 t`) once. A terminal that does not implement the stack, or a client that is killed with SIGKILL, keeps the last title.

## Settings {#settings}

The column **Effect** tells you when a change takes hold. **live**: `aibox refresh` (or the key `R`, which runs `aibox-tmux reload`) applies it to the running session without killing any pane. **new session**: it changes only what a newly created session is built from; `aibox refresh` reports `sessionRestartRequired` and the running session keeps its layout until you switch it yourself. **rebuild**: it needs a rebuild of the container; no setting of this version needs one. **not applied in v1**: the setting is validated and carried, and a later version uses it.

| Setting | Effect | Default | What it changes |
|---|---|---|---|
| `workspace.tmux.title.agent-style` | live | `"basename"` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.directory-style` | live | `"basename"` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.done-ttl-seconds` | live | `10` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.enabled` | live | `true` | set-titles, set-titles-string |
| `workspace.tmux.title.format` | live | `"{state_symbol}{repository}{agent_suffix}"` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.max-length` | live | `60` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.message-max-length` | live | `32` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.repository-style` | live | `"basename"` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.states.done` | live | `"✓ "` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.states.error` | live | `"! "` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.states.idle` | live | `""` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.states.question` | live | `"❓ "` | @aibox_title_* and set-titles-string (TW-161) |
| `workspace.tmux.title.states.working` | live | `"● "` | @aibox_title_* and set-titles-string (TW-161) |
