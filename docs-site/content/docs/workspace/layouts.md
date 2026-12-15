---
title: "Layouts and keys"
description: "The four tmux layouts, the navigation keymap, the layout chooser and how to switch a layout with consent."
weight: 10
---

# Layouts and keys

`aibox-tmux session [LAYOUT] [SESSION]` creates the tmux session of one of four layouts on the socket `~/.tmux/aibox.sock` and attaches to it; where the session exists it only attaches and changes no window or pane. Windows and panes are numbered from 1, and every window starts in the project root.

## Layouts {#layouts}

| Layout | Windows |
|---|---|
| `dev` | work (files \| shell-side \| first harness), lazygit (optional), ai (remaining harnesses, even-horizontal; absent with one harness), shell |
| `ai` | work (files \| first harness), ai (remaining harnesses, even-horizontal; absent with one harness), lazygit (optional), shell |
| `focus` | files, one window per harness named by its binary (cn for continue), lazygit (optional), shell |
| `cowork` | work (files \| shell-side), ai (all harnesses, even-horizontal), lazygit (optional); no shell window |

The harness panes are the `panes` of the harness plan (see [harnesses](../harnesses/selection-and-launch.md)), in that order. A pane of a harness runs `aibox-tmux pane <id>`: it signals `unknown`, launches the harness through `aibox-harness launch <id>`, signals `done` or `error` when the harness exits and then leaves an interactive `bash`. The Yazi pane starts Yazi when a client attaches (or after 5 seconds) and runs a shell if Yazi is not installed. The `lazygit` window exists only where the Feature `git-ui/lazygit` is selected.

`aibox-tmux plan [--project DIR] [--layout NAME] [--format json]` prints the plan that the session entry would build, read-only. The layout of a refresh comes from `workspace.tmux.layout`, then `workspace.layout`, then `dev`.

The session name is `workspace.tmux.session_name`, else the `name` of the definition, else the base name of the project root, else `aibox`, with `:` and `.` replaced by `-` and other unsafe characters removed.

A file `~/.config/tmux/layouts/<name>.sh` (an executable regular file that you own and that is not writable by others) is accepted by `aibox-tmux session` as a layout of your own; it receives `AIBOX_TMUX_SESSION`, `AIBOX_TMUX_SOCKET`, `AIBOX_WORKSPACE` and `AIBOX_LAYOUT_MODE` as outputs and reads nothing from them.

## Keymap {#keymap}

The prefix is `C-g` (setting `workspace.tmux.prefix`); `C-b` is unbound and the prefix key pressed twice sends it to the pane. The aibox bindings of the default configuration:

| Key (after the prefix `C-g`) | Command | What it does |
|---|---|---|
| `C-g` | `send-prefix` | Send the prefix key to the pane |
| `?` | `display-popup -w 110 -h 90% -E "aibox-tmux keys --format text \| les...` | Show aibox/tmux key bindings |
| `h` | `select-pane -L` | Select pane left |
| `j` | `select-pane -D` | Select pane down / next harness pane |
| `k` | `select-pane -U` | Select pane up / prev harness pane |
| `l` | `select-pane -R` | Select pane right |
| `r` | `split-window -h -c "#{pane_current_path}"` | Split pane right |
| `d` | `split-window -v -c "#{pane_current_path}"` | Split pane down |
| `x` | `kill-pane` | Kill pane |
| `f` | `resize-pane -Z` | Toggle pane zoom |
| `z` | `resize-pane -Z` | Toggle pane zoom (alias) |
| `q` | `confirm-before -p "kill tmux session aibox? (y/n)" "run-shell 'aibo...` | Kill tmux session |
| `R` | `run-shell "aibox-tmux reload"` | Reload tmux config |
| `o` | `display-popup -E -w 90% -h 80% "aibox-tmux logs"` | Open log pane |
| `g` | `find-window -Z 'lazygit'` | Switch to lazygit window |
| `s` | `find-window -Z 'shell'` | Switch to shell window |
| `L` | `display-menu -T "#[align=centre]Layout" -x C -y C "Dev (work=files\|...` | Choose layout |

Vim-style pane navigation from `vim-tmux-navigator` (with `C-Down` for down), the defaults of `tmux-sensible` and the copy bindings of `tmux-yank` come from the vendored plugins; the aibox binding wins where both bind a key. Copy mode uses `mode-keys vi`, the scrollback is 50000 lines and the mouse is on. No binding addresses a window by index. `aibox-tmux keys [--format text|json]` prints the bindings of the generation that is in force; the `?` popup shows the same list. There is no theme chooser in this version; it is delivered with the themes.

## Switch the layout {#switch-the-layout}

The key `L` opens the layout chooser (a `menu` or a `table`; `workspace.tmux.layout_switch`). Choosing a layout runs `aibox-tmux switch-layout NAME --confirm`: it shows `Yes - kill: <apps> and rebuild` and `No - cancel`, where `<apps>` lists the programs running in the session. On consent it replaces all windows of the session by those of the layout, keeping one window alive until the new ones exist, and leaves the session and the server running.

`aibox refresh` never switches the layout of a running session. A refresh that changes the layout reports `sessionRestartRequired` as `true` and keeps every pane alive; you switch the layout yourself with consent.

## Settings {#settings}

The column **Effect** tells you when a change takes hold. **live**: `aibox refresh` (or the key `R`, which runs `aibox-tmux reload`) applies it to the running session without killing any pane. **new session**: it changes only what a newly created session is built from; `aibox refresh` reports `sessionRestartRequired` and the running session keeps its layout until you switch it yourself. **rebuild**: it needs a rebuild of the container; no setting of this version needs one. **not applied in v1**: the setting is validated and carried, and a later version uses it.

| Setting | Effect | Default | What it changes |
|---|---|---|---|
| `workspace.tmux.layout` | new session | `"dev"` | session plan (plan.<layout>.json) |
| `workspace.tmux.layout_switch.confirm` | live | `true` | keymap row of the layout chooser: confirm |
| `workspace.tmux.layout_switch.enabled` | live | `true` | keymap row of the layout chooser: enabled |
| `workspace.tmux.layout_switch.prefix-key` | live | `"L"` | keymap row of the layout chooser: prefix-key |
| `workspace.tmux.layout_switch.style` | live | `"menu"` | keymap row of the layout chooser: style |
| `workspace.tmux.prefix` | live | `"C-g"` | prefix, bind-key |
| `workspace.tmux.session_name` | new session | derived | session name of the plan |
| `workspace.tmux.theme_switch.confirm-restart-tuis` | not applied in v1 | v0 defaults (enabled true, T) | validated and carried unchanged for V1-12; no binding in v1 |
| `workspace.tmux.theme_switch.enabled` | not applied in v1 | v0 defaults (enabled true, T) | validated and carried unchanged for V1-12; no binding in v1 |
| `workspace.tmux.theme_switch.include-mode-toggle` | not applied in v1 | v0 defaults (enabled true, T) | validated and carried unchanged for V1-12; no binding in v1 |
| `workspace.tmux.theme_switch.prefix-key` | not applied in v1 | v0 defaults (enabled true, T) | validated and carried unchanged for V1-12; no binding in v1 |
| `workspace.tmux.theme_switch.themes` | not applied in v1 | v0 defaults (enabled true, T) | validated and carried unchanged for V1-12; no binding in v1 |

`workspace.tmux.theme_switch` is validated and carried for the themes of a later phase; this version binds no theme chooser and writes no colour literal, so the header uses the terminal defaults and the theme of PowerKit.
