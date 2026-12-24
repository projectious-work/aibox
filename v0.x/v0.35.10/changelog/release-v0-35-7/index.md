# v0.35.7 — Untrusted directories run no program in Yazi and tmux; background-work dot; tool updates

> Hovering or opening a directory in the workspace no longer starts programs that the directory's git configuration names, Claude's background work keeps the dot in the tab title, Vim ignores modelines, and all curated tools are at their latest stable release.


v0.35.7 closes two ways in which a directory that you only hover or open in
the workspace (for example a freshly cloned or downloaded one) could run a
program, keeps the attention dot while Claude's background work runs, makes
two more previews and editors safe for files that you did not write, fixes
four broken screenshots in the documentation and brings nearly every curated tool
and dependency to its latest stable release (the exceptions are listed below).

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
- **Broken screenshots in the documentation.** The four terminal examples of
  the Themes page used root-relative image links that skipped the base path of
  the published site (including the versioned ones). The image hook of the site
  now resolves them below the base path, for every page; `scripts/check-docs-images.py`
  checks a built site.

Checked and not changed: the PowerKit `forge` and `github` segments,
`aibox-agent-signal` and the Yazi status bar branch read only
(`rev-parse`, `branch`, `config --get`, `describe`) and run no program; tmux
titles and `run-shell` calls insert names as values or `%q`-quoted, which tmux
does not expand.

## Changed

- **The dot stays while Claude works in the background.** Claude Code's `Stop`
  hook used to mark the pane `done` although a background shell, subagent or
  workflow that Claude had started was still running, so the dot in the tab
  title disappeared. `aibox-agent-signal` now stores `working` instead when the
  hook lists such a task as running (monitors do not count), starts no done
  timer, and the one-minute idle reminder of Claude Code does not replace the
  `working` state. Permission prompts still do. A missing or malformed hook
  input behaves as before. A background shell that never ends (a development
  server) keeps the pane `working`; stopping the last task by hand sends no
  signal, so the pane stays `working` until the next prompt or
  `aibox-agent-signal clear`. Details: [Agent attention titles](../../docs/customization/agent-attention-titles/).
  Run `aibox apply` to install the new helper.
- **Vim ignores modelines.** The vimrc that aibox writes now has
  `set nomodeline`, so a comment in the first or last lines of a file that you
  open cannot set options. To turn them on again, put `set modeline` on its own
  line below it in `.aibox-home/.vim/vimrc`. A vimrc that you changed is not
  overwritten (`aibox apply` proposes a migration), and `~/.vimrc` and other
  files that aibox does not manage are never touched.
- **Yazi's SQLite preview treats the database as untrusted.** `sqlite3` runs
  with `-readonly`, `-safe`, `PRAGMA trusted_schema=OFF`, extension loading off,
  defensive mode on and `-init /dev/null`, so neither the file nor your
  `~/.sqliterc` can change or run anything in the listing. The listing looks as
  before. Your own `sqlite3` sessions still read `~/.sqliterc`.

## Tool updates

Everything that v0 names was compared with the latest stable release (no
pre-releases) of its publisher. New defaults; the older versions stay in the
`supported_versions` lists. Downloads were checked against the publisher's
checksum where one exists; the checksums that the catalog stores (Go, D2,
resvg) were computed from the downloaded files of both architectures.

| Tool | Before | Now |
|---|---|---|
| Go | 1.27.3 | 1.27.5 |
| golangci-lint | v2.14.0 | v2.16.0 |
| goimports | v0.50.0 | v0.54.0 |
| staticcheck | v0.8.1 | v0.8.2 |
| govulncheck | v1.8.0 | v1.11.0 |
| gosec | v2.29.0 | v2.30.0 |
| Rust (rustc, and the runtime-tools builder) | 1.99.1 | 1.100.1 |
| uv (addon and base image) | 0.13.5 | 0.14.0 |
| Poetry | 2.5.1 | 2.5.3 |
| PDM | 2.29.3 | 2.29.8 |
| pnpm | 12.15.0 | 12.30.1 |
| Yarn | 4.18.1 | 4.19.0 |
| Bun | 1.4.4 | 1.5.0 |
| Hugo | 0.168.0 | 0.172.4 |
| Material for MkDocs | 9.8.0 | 9.8.3 |
| Zensical | 0.0.72 | 0.1.7 |
| tau | 0.4.8 | 0.4.15 |
| Playwright | 1.63.0 | 1.66.1 |
| axe-core / @axe-core/playwright | 4.13.0 | 4.14.1 |
| vega-cli / vega-lite | 6.4.0 / 6.4.3 | 6.4.3 / 6.5.0 |
| Mermaid CLI / Puppeteer | 12.0.0 / 25.12.0 | 12.2.0 / 25.19.0 |
| D2 | 0.9.0 | 0.12.0 |
| resvg | 0.48.1 | 0.51.0 |
| GoReleaser | 2.18.2 | 2.20.6 |
| OpenTofu / Packer / Ansible | 1.13.2 / 1.16.2 / 14.5.0 | 1.13.12 / 1.16.3 / 15.1.0 |
| kubectl / Helm / k9s | 1.37.1 / 4.3.1 / 0.51.0 | 1.38.0 / 4.3.3 / 0.60.0 |
| ShellCheck / Hadolint | 0.11.0 / 2.15.1 | 0.12.0 / 2.17.0 |
| osv-scanner / Syft / Grype / Cosign | 2.6.0 / 1.52.0 / 0.119.0 / 3.1.3 | 2.8.0 / 1.58.0 / 0.124.0 / 3.1.7 |
| ripgrep / fd / bat / zoxide | 15.2.0 / 10.5.0 / 0.26.1 / 0.10.0 | 16.0.0 / 10.5.2 / 0.27.0 / 0.11.0 |
| fzf / delta / starship | 0.74.5 / 0.20.1 / 1.27.0 | 0.76.0 / 0.25.0 / 1.28.1 |
| tmux PowerKit / vim-tmux-navigator | 6ac71f0 / e41c431 | v7.7.3 (87446e4) / fb21785 |

Already the latest, unchanged: Yazi 26.9.1, eza 0.23.5, Typst 0.15.1, mdBook
0.5.4, MkDocs 1.6.1, Docusaurus 3.10.2, Gitleaks 8.30.1, Kustomize 5.8.3,
Hermes 0.19.0, OpenCode 0.0.55, Node.js 26 (the line floats to its latest
patch).

Worth knowing:

- **D2 0.12** has breaking changes in the diagram language (for example
  recursive globs); pin `0.9.0` where a diagram needs the old behaviour.
- **Ansible 15** moves to ansible-core 2.22.
- **Puppeteer** stays on the 25 line because Mermaid CLI 12.2.0 requires it
  (`peerDependencies: ^25`).
- **Python 3.15** can be selected; the default stays 3.14, so that a rebuild does
  not move a project to another Python line by itself.
- Rust crates: `cargo update` plus dirs 7, serial_test 4, ntest 0.10 and
  vt100 0.18. minijinja stays on 2.x; version 3 changes the template
  semantics and needs its own review.
- The docs site uses brand-theme-hugo-vanilla 0.4.0 and Tabler icons 3.60.0.
- The PowerKit `git` segment build patch of 0.35.7 was adapted to PowerKit's
  new call (`git --no-optional-locks -C`).

## Upgrade

Run `aibox apply` (or `aibox up`) in each project, then restart Yazi and your
tmux session. This replaces the managed Yazi files, `open-in-editor` and
`aibox-agent-signal` in `.aibox-home`, also where you changed them, and
installs `.aibox-home/.local/bin/aibox-git-safe`. The Git, tmux, dot and
SQLite changes need no rebuild; rebuild the image to get the updated tools and
the PowerKit `git` segment.

[Full v0.35.7 release notes](https://github.com/projectious-work/aibox/releases/tag/v0.35.7)


---
Source: https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-7/index.md
