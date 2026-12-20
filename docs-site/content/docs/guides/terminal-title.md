---
title: "Set the terminal title"
description: "Configure the terminal title and notifications of the tmux session and refresh the managed files."
weight: 110
---

# Set the terminal title

## applies-to

This guide applies to aibox 1.x and to a project that selects the Feature `workspace/terminal`. aibox sets the outer terminal title only through tmux, from the settings below `workspace.tmux.title` in `.devcontainer/devcontainer.json`. A terminal that ignores titles keeps its own, without an error. Actor: the user edits the files named in this guide.

## prerequisites

- The Feature `workspace/terminal` is selected in `.devcontainer/devcontainer.json` and the image is built.
- A shell inside the workspace container.
- Your agreement to what a title shows: a title can be read by anyone who sees your terminal window or a screen share.

## procedure

1. Open `.devcontainer/devcontainer.json` and set `workspace.tmux.title.enabled` to `true` or `false`.
2. Set `workspace.tmux.title.format`. The default is `{state_symbol}{repository}{agent_suffix}`, which holds no path, task or message. The placeholders include `{project}`, `{branch}`, `{harness}`, `{state}` and `{elapsed}`; add `{directory_path}`, `{task}` or `{message}` only if you accept that a title shows them.
3. Optionally set `workspace.tmux.title.max-length` (default 60) and the state symbols below `workspace.tmux.title.states`.
4. Render and reload the managed files inside the container:

   ```sh
   aibox refresh --project . --format json
   ```

5. Preview the title that tmux shows for a window with `aibox-tmux title --preview`.
6. A blank format, an unknown or unterminated placeholder or a control character is refused with `invalid_input` and the path of the setting, before anything changes; correct the setting and run step 4 again.
7. If doctor reports `workspace.refresh-pending`, run step 4 inside the container.

## validation

- The refresh returns the outcome `succeeded`; the title settings are live at once and need no restart or rebuild.
- `aibox-tmux title --preview` prints the title that you configured.
- Doctor shows no failed `workspace.refresh-pending`.
- Expected result: the refresh succeeds and `aibox-tmux title --preview` prints the configured title.

## undo

Restore the previous values in `.devcontainer/devcontainer.json` with your version control and run `aibox refresh --project . --format json` again. With `workspace.tmux.title.enabled` set to `false` aibox sets an empty title string.

## related

- [Choose a theme and mode](themes.md)
- [Change the tmux header and layout](tmux-header.md)
