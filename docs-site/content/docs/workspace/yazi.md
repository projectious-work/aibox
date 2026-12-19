---
title: "Yazi preview controls"
description: "The Yazi keys, preview controls and how the Yazi files reach the workspace."
weight: 72
---

# Yazi preview controls


Yazi is the file manager of the terminal workspace. Its preview of every format of the [file previews](preview.md) page goes through `aibox-preview`.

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
| `g s` | Git summary | `shell 'GIT_OPTIONAL_LOCKS=0 git -c color.status=always status --short --branch --ignored=matching --untracked-files=all \| ${PAGER:-less} -R' --block` |
| `g c` | Show git changes | `shell 'GIT_OPTIONAL_LOCKS=0 git -c color.status=always status --short --ignored=matching --untracked-files=all \| ${PAGER:-less} -R' --block` |
| `g r` | Refresh directory | `cd .` |

## Preview controls {#preview-controls}

The plugin `preview-options` toggles line numbers and wrapping of the code preview; the keys are in the table above. The `aibox-preview` plugin asks for the page of a PDF (the preview scroll keys `J` and `K`) and shows images with Yazi's own image protocol where the terminal supports one. Previews of text use the terminal palette (`bat --theme=ansi`), so the colours follow the theme of the workspace.

## Opening files {#opening-files}

`Enter` opens a file in place; `e` opens it in a Vim popup of the tmux session (`open-in-editor`, the same as `aibox-preview edit`); `O` asks which opener to use; `p` shows the file in a full pane (`aibox-preview view`). There is no persistent editor pane.

## Configuration part and upgrades {#configuration-part-and-upgrades}

The Yazi files reach the workspace only through `aibox refresh` of terminal-workspace@v2 (the preview part): the Feature installs them under `/usr/local/share/aibox/<version>/preview/yazi` and `refresh` copies them byte for byte into the generation directory. A user's own `~/.config/yazi` wins over them, and the Feature never writes a file under a home directory. The Yazi version the assets were written for is `yaziPin` in the marker `/usr/local/share/aibox/preview/feature.json`.
