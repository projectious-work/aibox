---
title: "v0.35.7 (unreleased) — Untrusted directories run no program in Yazi and tmux"
description: "Hovering or opening a directory in the workspace no longer starts programs that the directory's git configuration names, and a directory name can no longer run a tmux command."
date: 2026-12-20
author: "projectious.work"
tags: [release]
draft: true
---

<!-- Unreleased: the v0.35.7 release commit sets the date, removes
`draft: true` and drops "(unreleased)" from the title. -->

v0.35.7 closes two ways in which a directory that you only hover or open in
the workspace (for example a freshly cloned or downloaded one) could run a
program.

## Fixed

- **Git in Yazi.** The directory preview, the git signs, the status bar and
  the keys `g s` / `g c` ran `git status` in the directory under the cursor.
  Git follows that directory's own configuration, in which `filter.<name>.clean`
  (also `.smudge`, `.process`), `core.fsmonitor`, hooks and the configuration
  of submodules can name a program. Yazi now calls a new helper,
  `aibox-git-safe`. It reads the repository configuration (local and worktree
  scope, includes resolved) without running anything and shows no status, with
  a short visible reason, where a filter or diff program is named. In every
  case it runs git with fsmonitor and hooks off, no optional locks and
  submodules not entered. Your global git configuration, with or without Git
  LFS, is unchanged and still trusted.
- **tmux in `e` (open in editor).** The directory of the file was passed to
  `tmux display-popup -d`, where tmux expands `#(...)` and `#{...}`. A file
  below a directory named like that ran the command. `open-in-editor` now
  doubles every `#` in the directory.
- The optional PowerKit `git` segment (`elements.git`, off by default; the
  default `forge` segment was not affected) runs `git status` through the
  helper in new images.

Checked and not changed: the PowerKit `forge` and `github` segments,
`aibox-agent-signal` and the Yazi status bar branch read only
(`rev-parse`, `branch`, `config --get`, `describe`) and run no program; tmux
titles and `run-shell` calls insert names as values or `%q`-quoted, which tmux
does not expand.

## Upgrade

Run `aibox apply` (or `aibox up`) in each project, then restart Yazi. This
replaces the managed Yazi files and `open-in-editor` in `.aibox-home`, also
where you changed them, and installs `.aibox-home/.local/bin/aibox-git-safe`.
No rebuild is needed for the fix; rebuild the image only if you use the
PowerKit `git` segment.
