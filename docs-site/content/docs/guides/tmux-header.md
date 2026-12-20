---
title: "Change the tmux header and layout"
description: "Choose a tmux layout, change the header and status segments, and render the managed files with refresh."
weight: 100
---

# Change the tmux header and layout

## applies-to

This guide applies to aibox 1.x and to a project that selects the Feature `workspace/terminal`. The layout, the header and the status segments are settings in `.devcontainer/devcontainer.json` below `customizations.aibox.workspace.tmux`. They are rendered by `aibox refresh` inside the workspace container; outside the container refresh is refused and changes nothing. Actor: the user edits the files named in this guide.

## prerequisites

- The Feature `workspace/terminal` is selected in `.devcontainer/devcontainer.json` and the image is built.
- A shell inside the workspace container.
- The layout names: `dev`, `ai`, `focus` and `cowork` (see [Layouts and keys](../workspace/layouts.md)).

## procedure

1. Choose the layout in `.devcontainer/devcontainer.json` with `workspace.tmux.layout`; without it the layout is `dev`.
2. Choose the header mode with `workspace.tmux.status.mode`: `extended` (two rows, the default), `plain` (one row) or `disabled`.
3. Turn a segment on or off below `workspace.tmux.status.elements`, for example `git`, `cpu` or `datetime` as `true` or `false`. The segments `weather`, `external-ip` and `ping` are the only ones that open a network connection, and each is off by default.
4. Render the managed files and reload them into the running session without killing a pane:

   ```sh
   aibox refresh --project . --format json
   ```

5. Try another layout once without changing the project: `aibox refresh --layout focus` is invocation-only and is never written to the project.
6. Read the result: `changedFiles` lists the generated files and `sessionRestartRequired` is true when a running session keeps its layout until you start a new one.
7. If doctor reports `workspace.markers`, rebuild the container so that the Feature marker appears; if it reports `workspace.refresh-pending`, run step 4 inside the container.

## validation

- `aibox refresh --project . --format json` returns the outcome `succeeded` and lists the changed files; a refresh without a change returns `no_change`.
- A header, status or segment change is live after the refresh; a layout change applies to a new session, and `sessionRestartRequired` says so.
- Outside the container the refresh is refused with `unsupported_definition`.
- Doctor shows no failed `workspace.markers` and no failed `workspace.refresh-pending`.

## undo

Restore the previous values in `.devcontainer/devcontainer.json` with your version control and run `aibox refresh --project . --format json` again.

## related

- [Set the terminal title](terminal-title.md)
- [Choose a theme and mode](themes.md)
