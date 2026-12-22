---
title: "Choose a theme and mode"
description: "Make the prompt and terminal darker or lighter: pick a project default theme and mode, set a personal override that wins, and see which setting won, which layer set it and when the change is live."
weight: 90
---

# Choose a theme and mode

## applies-to

This guide applies to aibox 1.x and to a project that selects the Features `workspace/terminal` and `workspace/theme`. There are two places to choose, and they differ. The project default is written in `.devcontainer/devcontainer.json`, is checked in and is shared by everyone who opens the project. A personal override is your own choice for this machine, written by the theme helper into your state directory; it is never checked in. The personal override wins over the project default because it is the more personal and later source: the project states a default for all, and you may differ. The settings layers `env_file` and `environment` still win over your override. Actor: the user edits the files named in this guide.

## prerequisites

- The Features `workspace/terminal` and `workspace/theme` are selected in `.devcontainer/devcontainer.json` and the image is built.
- For the personal override, a shell inside the workspace container, where `aibox` and `aibox-theme` are installed.
- The family identifiers: `aibox-theme list` prints them, and the [theme reference](../workspace/themes.md) describes the 37 families and their modes.

## procedure

1. Set the project default in `.devcontainer/devcontainer.json`, in `customizations.aibox.workspace`: `theme` (a family id such as `gruvbox`), `mode` (`auto`, `light` or `dark`; `auto` follows the terminal), optionally `variant` and `prompt`.
2. Apply it inside the workspace container; no pane, window or container is restarted:

   ```sh
   aibox refresh --project . --format json
   ```

3. To make your own choice without touching the project, run `aibox-theme choose --theme ID` with a variant id from `aibox-theme list`, or `aibox-theme choose --toggle-mode` to flip light and dark. It writes your choice file and runs the refresh.
4. To go back to the project default, run `aibox-theme choose --clear`; it is the only command that deletes your choice file.
5. To see which setting won and which layer set it, read the effective configuration:

   ```sh
   aibox inspect --context local --project . --effective-config --format json
   ```

6. Read `aibox-theme status` inside the container for the state of each surface (tmux, starship, shell, yazi, lnav).
7. If doctor reports `workspace.markers`, the Feature marker is missing: rebuild the container so that the Feature `workspace/theme` is installed. `settings.shadowed` lists a value that a higher layer overrides, with the winning layer; it needs no action.

## validation

- `aibox inspect --context local --project . --effective-config --format json` shows, for each aibox setting, the winning value, the layer that set it and the lower layers it overrides: the settings layers are the project definition, the environment file and the process environment. Your personal choice file is not a settings layer and is not listed there; `aibox-theme status` says whether it governs. Between the layers the order, lowest first, is the project definition, your choice file, the environment file and the process environment.
- The refresh result lists the changed generated files; the tmux surface is live, the prompt and shell apply at the next prompt, and Yazi and lnav apply the next time they start. Only a missing Feature marker needs a rebuild.
- A theme that fails validation is refused with `invalid_input` before anything changes.

## undo

Run `aibox-theme choose --clear` to drop your override, and restore the project values in `.devcontainer/devcontainer.json` with your version control. Then run `aibox refresh --project . --format json` again.

## related

- [Diagnose a workspace with doctor](doctor.md)
- [Set the terminal title](terminal-title.md)
- [Change the tmux header and layout](tmux-header.md)
