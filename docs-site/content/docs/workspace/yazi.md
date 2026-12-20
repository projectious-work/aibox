---
title: "Yazi preview controls"
description: "The Yazi keys, preview controls and how the Yazi files reach the workspace."
weight: 72
---

# Yazi preview controls


Yazi is the file manager of the terminal workspace. Its preview of every format of the [file previews](preview.md) page goes through `aibox-preview`.

The terminal workspace decides whether the Yazi on the machine is the pinned one by the first `x.y.z` that `yazi --version` prints (the rule of the terminal workspace, TW-290), for the preview Feature too. A build with another name or a suffix that prints the pinned number therefore counts as the pinned Yazi; the check is a guard against a stale install, not a proof of origin.

## Keys {#keys}

| Keys | Action | Command |
|---|---|---|
| `<Enter>` | Edit in-place | `open` |
| `e` | Open in vim popup | `shell 'open-in-editor %h'` |
| `O` | Open interactively | `open --interactive` |
| `p` | Full-pane preview | `shell 'aibox-preview view %h' --block` |
| `z h` | Toggle parent pane | `plugin toggle-pane min-parent` |
| `z l` | Toggle preview pane | `plugin toggle-pane min-preview` |
| `z m` | Maximize preview pane | `plugin toggle-pane max-preview` |
| `z c` | Maximize current pane | `plugin toggle-pane max-current` |
| `z 0` | Reset pane layout | `plugin toggle-pane` |
| `w s` | Tree size details | `shell 'aibox-size-tree %s \| ${PAGER:-less} -R -S' --block` |
| `w h` | Preview with horizontal scroll | `shell 'aibox-preview render --mode text %h \| less -R -S' --block` |
| `w v` | Select preview text in read-only Vim | `shell 'vim -R %h' --block` |
| `w p` | Watch PDF preview | `shell 'pdf-watch %h' --block` |
| `w n` | Toggle preview line numbers | `plugin preview-options toggle-numbers` |
| `w l` | Toggle preview line wrapping | `plugin preview-options toggle-wrap` |
| `J` | Scroll preview down | `seek 5` |
| `K` | Scroll preview up | `seek -5` |
| `c p` | Copy selected paths | `shell 'printf "%s\n" %s \| aibox-copy'` |
| `c d` | Copy selected directories | `shell 'for path in %s; do dirname "$path"; done \| aibox-copy'` |
| `c f` | Copy selected filenames | `shell 'for path in %s; do basename "$path"; done \| aibox-copy'` |
| `c n` | Copy names without extension | `shell 'for path in %s; do name=${path##*/}; printf "%s\n" "${name%.*}"; done \| aibox-copy'` |
| `c c` | Copy file contents to host clipboard | `shell 'aibox-copy < %h'` |
| `g s` | Git summary | `shell 'aibox-preview git-status --short --with-branch --color --ignored --all-untracked . 2>&1 \| ${PAGER:-less} -R' --block` |
| `g c` | Show git changes | `shell 'aibox-preview git-status --short --color --ignored --all-untracked . 2>&1 \| ${PAGER:-less} -R' --block` |
| `g r` | Refresh directory | `cd .` |

## Preview controls {#preview-controls}

The plugin `preview-options` toggles line numbers and wrapping of the code preview; the keys are in the table above. The `aibox-preview` plugin asks for the page of a PDF (the preview scroll keys `J` and `K`) and shows images with Yazi's own image protocol where the terminal supports one. Previews of text use the terminal palette (`bat --theme=ansi`), so the colours follow the theme of the workspace.

## Opening files {#opening-files}

`Enter` opens a file in place; `e` opens it in a Vim popup of the tmux session (`open-in-editor`, the same as `aibox-preview edit`); `O` asks which opener to use; `p` shows the file in a full pane (`aibox-preview view`). There is no persistent editor pane.

## Git signs and `g s`, `g c` {#git-signs}

Yazi shows git signs in the file list and in the directory preview, and the keys `g s` and `g c` print a status. All of them read the repository only through `aibox-preview git-status`, never with `git` itself. The reason is that a repository that came from somewhere else can name a program in its own configuration (`core.fsmonitor`, a `filter` driver, an `include` of another file), and `git status` would run it when the cursor moves onto the directory.

`git-status` finds the repository from the directory upward without starting `git`, and reads the configuration as text first. It shows an ordinary repository: a clone (also a shallow or partial one), a linked worktree, a submodule directory, a sparse checkout, and a configuration with the keys that tools write (`pull.rebase`, `remote.<name>.*`, `branch.<name>.*`, `lfs.*`, signing keys, `core.hooksPath` and `core.fsmonitor`, which the helper overrides for its own run). It refuses the repository, with one line on standard error and exit 5, when the configuration (`config`, and `config.worktree` where there is one) holds a key that names a program or a place to read from (`filter.*`, `include.*`, `diff.<driver>.*`, `credential.*`, `core.sshCommand` and the like), when the repository or any file that is read is owned by someone else, when `.git` or one of the paths that its `gitdir:` link names passes a symbolic link, or when the repository is bare. Nothing is printed on standard output then, the signs of that directory are left out and the one line is shown in the status bar. Outside a repository the exit status is 1 and nothing is printed.

When it does read a repository it starts `git` with `--git-dir` and `--work-tree` set to what it checked, a fixed environment that drops every `GIT_*` variable of the caller, no hooks, no fsmonitor, no optional locks and no object fetching, and a time limit of five seconds. It does **not** switch off the system or global Git configuration: your own `~/.gitconfig` is read as usual. A filter driver, textconv or hook that you defined there and that a repository's `.gitattributes` selects therefore runs as you configured it; that program is yours, not the repository's. `workspace-review` rules its own repositories differently (it runs a repository's filter drivers and prints a notice); `git-status` instead shows no status for a repository whose own configuration defines `filter.*`, because a preview runs unattended.

Two limits of this rule: a filter driver that you configured yourself in your own repository is also refused (a repository that you trust has to be read with `git` in a terminal), and a submodule is never looked into (`--ignore-submodules=all`), so its sign shows no change.

## Configuration part and upgrades {#configuration-part-and-upgrades}

The Yazi files reach the workspace only through `aibox refresh` of terminal-workspace@v2 (the preview part): the Feature installs them under `/usr/local/share/aibox/<version>/preview/yazi` and `refresh` copies them byte for byte into the generation directory. A user's own `~/.config/yazi` wins over them, and the Feature never writes a file under a home directory. The Yazi version the assets were written for is `yaziPin` in the marker `/usr/local/share/aibox/preview/feature.json`.
