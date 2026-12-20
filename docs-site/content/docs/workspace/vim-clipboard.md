---
title: "Vim and the clipboard"
description: "Vim defaults and copying to the host clipboard with OSC 52."
weight: 73
---

# Vim and the clipboard


## Vim defaults {#vim-defaults}

The Feature installs Vim from the Debian package at the pinned version and one managed block in `/etc/vim/vimrc.local` that sources `aibox.vim` (the rest of the file is never touched). The defaults are the ones of aibox v0: line numbers, a sensible indent, a persistent undo directory and a few file-type settings. Vim's background follows the theme selection (`selection.json`, `effectiveMode`) and is dark where the file is absent; no colour scheme is applied, and bat previews use the terminal palette (`--theme=ansi`). Your own `~/.vimrc` is read after the defaults and wins.

## Copying to the host clipboard {#copying-to-the-host-clipboard}

`aibox-copy` reads standard input (at most 75000 bytes, `--max-bytes N` for less) and copies it to the clipboard of the machine that shows the terminal: inside tmux it loads the tmux buffer (`tmux load-buffer -w -`), otherwise it writes one OSC 52 sequence to the controlling terminal, never to standard output. In Vim the yank commands `y`, `yy`, `Y` and `<leader>y` call it after yanking. Clipboard writes use OSC 52 and need terminal support; nothing reads the clipboard, ever, and no desktop clipboard program is started. Exit 0 means the payload was sent, not that the clipboard changed; an empty payload sends nothing; exit 2 is a usage error, 3 a payload above the limit (nothing is sent) and 4 no destination or a failed one.

## Terminal requirements {#terminal-requirements}

The terminal must accept OSC 52 writes (Ghostty, kitty, WezTerm and iTerm2 do when the option is on) and, inside tmux, `set-clipboard on` or `allow-passthrough on`. A terminal that ignores OSC 52 shows nothing and `aibox-copy` still exits 0: it cannot know.

## Headless targets {#headless-targets}

On targets without a terminal that shows the container (CI, a remote shell without a terminal emulator) and on headless targets there is no desktop clipboard: `aibox-copy` exits 4 (`no_destination`) unless tmux holds the text, and no X or Wayland tool is installed. A headless target is not an error of the workspace.
