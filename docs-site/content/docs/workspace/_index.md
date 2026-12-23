---
title: "Terminal workspace"
description: "The tmux workspace of an aibox v1 Dev Container: layouts, keymap, header, attention signals, titles and the refresh that changes them safely."
weight: 40
---

# Terminal workspace

A v1 Dev Container can give a person who attaches a terminal workspace: four tmux layouts, a navigation keymap, a two-row header with status segments, attention signals from agent harnesses, terminal titles that work in Ghostty and other xterm-compatible terminals, and a refresh that changes all of this while the session runs. It is optional: it exists only where the Feature `workspace/terminal` is selected, and an aibox workspace without it has no tmux configuration from aibox.

Supported hosts: Linux on amd64 and macOS on Apple silicon, with Docker. Qualification is on `linux/amd64` only: no run on macOS is recorded yet. `linux/arm64` hosts, Podman, a remote daemon and Windows are untested.

The pages of this section: [layouts and keys](layouts.md), [header and status](status.md), [attention signals](attention.md), [titles and notifications](titles.md) and [refresh](refresh.md); with the Feature `workspace/theme`: [themes](themes.md), the [theme gallery](theme-gallery.md), [prompts](prompts.md), [native overrides](native-overrides.md) and [live versus rebuild](live-versus-rebuild.md); with the Feature `workspace/sidebar`: the optional [harness sidebar](sidebar/_index.md) with its [controls](sidebar/controls.md), [metrics](sidebar/metrics.md) and [sources](sidebar/sources.md). The example project is [`examples/customized`](https://github.com/projectious-work/aibox/tree/main/examples/customized).

## Select the workspace {#select}

Add the Feature to the `features` of `.devcontainer/devcontainer.json` and rebuild the container:

```jsonc
{
  "features": {
    "ghcr.io/projectious-work/aibox-features/workspace/terminal:1": {}
  }
}
```

The Feature installs, at image build and never at run time: `tmux` (the version of the Debian package that `pins.json` names), Yazi, lnav, PowerKit and the plugins `vim-tmux-navigator`, `tmux-sensible` and `tmux-yank` (pinned archives that are verified against a SHA-256 before anything is installed), the four executables `aibox`, `aibox-tmux`, `aibox-agent-signal` and `aibox-status`, the login-shell entry, the managed attention entries and a marker file. It installs no TPM, no `tmux-resurrect` and no `tmux-continuum`. The container fetches nothing when it runs.

The option `configPath` names the absolute path of the Dev Container definition for the first render; empty means the `.devcontainer/devcontainer.json` or `.devcontainer.json` of the workspace folder.

**The harness panes need the Feature `workspace/runtime`.** The Feature `workspace/terminal` is ordered after `workspace/runtime` but does not require it. Without `aibox-harness` a harness pane becomes a plain shell, `aibox-tmux session` says so once on the terminal, and the pane shows the attention state `unknown`. Select `workspace/runtime` (see [harnesses](../harnesses/_index.md)) to launch harnesses in their panes.

## Enter the workspace {#enter}

The Feature installs `/etc/profile.d/aibox-tmux.sh`. A **login shell** on a terminal, outside tmux, runs `aibox-tmux session`, which creates the session of the layout (or attaches to it) and, on the first run, renders the configuration. These commands do the same by hand:

```
aibox-tmux session
devcontainer exec --workspace-folder . aibox-tmux session
```

Set `AIBOX_TMUX_AUTOSTART=0` in the environment of the shell to turn the automatic entry off. Because `profile.d` is read by login shells only, the `bash` that `aibox attach` runs is not a login shell and is never affected: `aibox attach` is the recovery entry, starts no tmux, and works when the managed configuration is broken. Where `aibox-tmux session` cannot start tmux it runs your shell with `AIBOX_TMUX_AUTOSTART=0`, so the entry cannot lock you out or loop. In v0 `aibox attach` started the session; in v1 it does not (see the changes below).

Where no first render has happened yet, `aibox-tmux session` runs `aibox refresh --scope tmux` once. If that fails it starts tmux with the tmux defaults and a message that names `aibox refresh`.

## Settings and files {#settings}

Settings live under `customizations.aibox.workspace.tmux` of the Dev Container definition (see [settings](../settings.md) for the layers). The pages of this section list every setting with its default and its effect. aibox adds no Feature option and reads no environment variable for them; the helpers read no settings at all and use the generation that the last refresh wrote.

aibox writes its managed output only to `$XDG_CONFIG_HOME/aibox/generated/<generationId>/tmux/` (default `~/.config/aibox/generated/`) and selects it through the symbolic link `generated/current`. It creates `~/.config/tmux/tmux.conf` (a starter that includes the generated file and then your `~/.config/tmux/user.conf`) only where that file is absent, and never edits your `user.conf`. Records of refreshes are in `~/.local/state/aibox/local-operations/`, and the helpers write `~/.local/state/aibox/logs/session.log`.

## Changed from v0 {#changed-from-v0}

The terminal workspace of v0 is carried over with these changes. Every v0 behaviour that this table does not list is preserved (12 of 42 rows of the inventory).

| ID | v0 behaviour | v1 | Why |
|---|---|---|---|
| F18-a | layout script layouts.rs: dev window work files\|shell-side\|harness, lazygit, ai, shell | changed | The script becomes a data plan run by aibox-tmux; windows, order, splits preserved (golden plan). |
| F18-b | multi-harness ai window focuses the last pane | changed | The plan focuses the first pane (golden plan/cases.json); the v0 behaviour was an accident of split order. |
| F18-c | cursor had layout panes in v0 | changed | cursor is host-only in harness-state@v2 and gets no pane. |
| F18-d | image session script layouts browse and cowork-swap, help window, AIBOX_TMUX_NO_MANAGED_SESSION, detach-on-destroy off | dropped | Not part of the four layouts of the product description; user layout drop-ins replace them (Q19). |
| F19-b | R binding source-file | changed | R runs aibox-tmux reload (safe reload with reset block). |
| F19-c | update-environment with GHOSTTY_RESOURCES_DIR | changed | Now in the generated configuration (Ghostty titles and clipboard). |
| F19-d | image-baked tmux.conf and its C-j root binding | dropped | v1 images carry no aibox tmux.conf; C-j conflicts with newline; C-Down replaces it (Q7). |
| F19-e | cheatsheet sections for Yazi, Vim and themes | dropped | The key help lists the generated keymap only (TW-072). |
| F20-b | switch needed a container restart for new panes | changed | aibox-tmux switch-layout rebuilds windows inside the running session with consent. |
| F21-b | gruvbox default theme colours | dropped | No colour literal before palette.conf of V1-12 (Q8). |
| F21-c | status rows built by ~/.local/bin/aibox-powerkit-render-list | changed | aibox-status list builds the rows (TW-095). |
| F21-d | weather, external IP and ping on by default | changed | Off by default (Q17). |
| F22-b | PowerKit plugin overrides and patches | dropped | Plugins are vendored unpatched at a pin (delivery). |
| F22-c | plugin JSON shape | changed | aibox-status --plugin-json NAME with the members of status.pluginJson. |
| F22-d | aibox-status --watch, snapshot ring, aibox-status-toggle | dropped | Not required by chapter 11; collectors read directly. |
| F22-e | log viewer less or vim, lnav on request | changed | lnav first, less -R fallback (Q19). |
| F23-a | attention states and ranks error 4 question 3 working 2 done 1 idle 0 | changed | unknown added (rank 1), new ranks 5..0; only the order carries over. |
| F23-b | harness panes start idle | changed | Panes start unknown (no fake idle). |
| F23-d | repository empty outside git | changed | Project name is used (TW-136). |
| F23-e | agent model inferred from payloads, transcripts, config files and the codex sqlite state; AIBOX_AGENT_*, CODEX_THREAD_ID, CODEX_SESSION_ID, CODEX_HOME | dropped | Only --agent and the hook input model member are read (D23; Q19). The agent placeholder is empty where the harness supplies none. |
| F23-g | options --pane, --transcript, --offset, --updated, --state, --name, --reasoning-effort | dropped | Replaced by the synopsis of executables.synopsis; watch-codex-question keeps --pane, --transcript and --updated. |
| F23-h | legacy codex notify entry cleanup | dropped | v1 never writes the legacy entry. |
| F24-b | hook wiring written by sync | changed | Managed-entries document merged by explicit aibox-harness merge. |
| F24-c | hook command may fail on the host | changed | Guarded command form (Q22). |
| F48-b | quota and admin keys fall back to standard variables | changed | Only the variable named by quota-api-key-env or admin-api-key-env (TW-117). |
| T02 | aibox refresh rewrote tmux.conf in place | changed | Generation directory with atomic pointer, record and rollback. |
| T03 | TPM, tmux-resurrect, tmux-continuum | dropped | No run-time plugin fetch; no session persistence in v1 (Q19). |
| D01 | aibox sync regenerated config into the image | dropped | A refresh needs no rebuild. |
| D02 | AIBOX_TMUX_* variables as inputs | dropped | D23: outputs only. |
| D03 | theme switch binding | changed | Moved to V1-12; setting carried (Q9). |

The most visible change is the entry: v0 started the session from `aibox attach`; v1 starts it from the login shell (`/etc/profile.d/aibox-tmux.sh`) or by `aibox-tmux session`, and `aibox attach` stays the recovery entry.

## Unverified targets {#unverified-targets}

Everything on these pages is verified offline against the specification fixtures and, for tmux behaviour, with tmux 3.5a. Ghostty, a generic xterm-compatible terminal and real harnesses are verified only by the host journeys of the phase, which a human runs on a disposable host with Docker.
