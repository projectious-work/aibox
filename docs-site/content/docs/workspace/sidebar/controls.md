---
title: "Sidebar controls"
description: "The aibox-sidebar commands, the keys of the pane and of the tmux snippet, the width and what happens in a narrow window."
weight: 91
---

# Sidebar controls

`harness-sidebar@v2`, Feature `workspace/sidebar` 1.0.0. See the [overview](_index.md) first.

## Commands

| Command | What it does |
|---|---|
| `aibox-sidebar open [--auto] [--window ID]` | Open the sidebar in the window (the window of the client without `--window`). A second `open` changes nothing. `--auto` targets the window of the first harness pane of the session, does nothing where the sidebar is disabled, hidden or already open and always exits 0. |
| `aibox-sidebar close [--window ID]` | Kill the sidebar pane of the window and set the desired state to `hidden`. Every other pane keeps its identity, its process and its scrollback. |
| `aibox-sidebar toggle [--window ID]` | Close an open sidebar, open it otherwise. |
| `aibox-sidebar collapse`, `expand`, `fold [--window ID]` | Set the desired state to `collapsed` or `expanded`; `fold` switches between the two. |
| `aibox-sidebar once [--format text\|json] [--width N] [--config PATH]` | Print one snapshot; read-only, offline and within 2 seconds. |
| `aibox-sidebar ingest --source ID` | Keep the few numbers of a provider status-line document (see [Sources](sources.md)); prints nothing and always exits 0. |

`run` is the process of the pane and not for people. Exit codes: 0 success; 2 usage error; 3 refused (`invalid_input`, `sidebar_disabled`, `definition_invalid`, `terminal_too_narrow`, `terminal_too_small`, `not_in_tmux`); 4 environment (`terminal_feature_missing`, `tmux_unavailable`). With `--format json` an error is a JSON object on standard error, otherwise one line `aibox-sidebar: <code>: <message>`.

The sidebar has three desired states, `hidden`, `expanded` and `collapsed`, kept in the tmux session option `@aibox_sidebar_state`. Every call passes the tmux client flag `-u`, so a locale that is not UTF-8 changes nothing.

## Keys in tmux: the snippet

The terminal workspace has no place for a key or a pane of another Feature, so aibox binds no key itself and writes no tmux file of yours. The Feature installs a read-only snippet at a path without a version, so that it survives an upgrade of the Feature. Include it from your own `user.conf` (`~/.config/tmux/user.conf`):

```tmux
source-file -q /usr/local/share/aibox/sidebar/sidebar.tmux.conf
```

The snippet binds exactly two keys in the table `prefix` and one hook:

- `prefix S` shows or hides the sidebar: `if-shell -b "! aibox-sidebar toggle --window '#{window_id}'" "display-message '...'"`.
- `prefix e` expands or collapses it: `aibox-sidebar fold --window '#{window_id}'`, in the same `if-shell` form.
- `set-hook -g client-attached[91]` runs `aibox-sidebar open --auto --window '#{window_id}'` in the same form, so the sidebar opens when you attach (the hook `pane-died[90]` belongs to the terminal workspace).

The form is `if-shell` and not `run-shell`: `run-shell` would show the output of a refused or missing command in the active pane as a view mode that swallows your next keys. With `if-shell` the output is discarded; when the command is refused (or `aibox-sidebar` is not installed) tmux shows one fixed line, `aibox-sidebar: not done (refused, or not installed). See: aibox-sidebar once --format json`, and the pane stays as it was. The cause is in `aibox-sidebar once --format json` and in the log.

Neither key collides with a key of the terminal workspace. A user who set `layout_switch.prefix-key`, `theme_switch.prefix-key` or the prefix to `S` or `e` must check the collision; the snippet is sourced after the generation and wins. The keys appear in `tmux list-keys` only after the snippet is included (`aibox-tmux keys` does not list them); `once --format json` reports `snippetIncluded` and `keysBound` truthfully.

The include line `source-file -q /usr/local/share/aibox/` plus the file name is the whole opt-in on the tmux side; a sidebar the user closed (`hidden`) stays closed at the next attach.

## Keys in the pane

| Key | Does |
|---|---|
| `j`, `Down` | select the next harness row |
| `k`, `Up` | select the previous harness row |
| `Enter` | move focus to the window and pane of the selected row; sends nothing to it |
| `c` | collapse or expand (fold) |
| `q` | close the sidebar |
| `r` | collect now, at most once per second |
| `?` | show this key list for one period |

Every other key is ignored. No key is ever sent to another pane.

## Width and narrow windows

The pane is 30 columns wide by default; `width` takes 20 to 60 (more is clamped to 60 and reported as `widthClamped`) and the pane is never wider than 40 percent of the window. In a window narrower than 80 columns an `expanded` sidebar collapses by itself to a strip of 4 columns and expands again when the window is wide enough; a `collapsed` sidebar is always the strip. `open` is refused below 40 columns (`terminal_too_narrow`) and below 8 rows (`terminal_too_small`), and creates nothing. The strip shows `HS` (`HS!` where the collection is stale) and one row `<glyph><abbreviation><mark>` per harness, the mark `!` for a stale row.

The pane is placed at the left of every other pane over the full height when it opens. The sidebar never keeps a window or a session alive: when the last other pane of its window ends (a pane that ended and is kept by `remain-on-exit` still counts as a pane), the sidebar ends its own pane too. A later `select-layout` of yours may move it and nothing re-places it; close and open it again. `aibox-tmux switch-layout` replaces the windows and so removes the pane; the desired state stays in the session option and the next attach or `open` brings it back.

## Colour and accessibility

Every state shows a glyph and a label (`*` working, `?` waiting for you, `+` done, `.` idle, `!` error, `x` stopped, `~` unknown); no meaning rests on colour, bold, dim or animation alone. Colour is only the sixteen-colour sequences SGR 31, 32, 33 and 36 for state and 1 and 2 for emphasis, so that the terminal and tmux colours govern. Nothing is written where `NO_COLOR` is set and not empty or `TERM` is `dumb` or unset. The pane process inherits the environment of the tmux server, not of the shell that ran `open`, so `open` passes its own `NO_COLOR` on to the pane.

## Cost

One tmux call per second while the pane runs (`list-panes -s`, which lists the panes of the one session), at most 64 record reads of at most 4096 bytes, no other process; none at all while the sidebar is closed. A stopped, slow or hung sidebar and a missing tmux never block another pane; on a failed collection the last frame is drawn again with the word `stale` and the age of the last success in the header, once that success is more than 10 seconds old.
