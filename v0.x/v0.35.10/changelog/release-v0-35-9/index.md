# v0.35.9 — removed MCP servers leave every harness; fzf built with fixed libraries

> aibox apply removes a deleted MCP server from the files of every harness, rewritten settings keep quotes and backslashes, and the images ship fzf 0.76.0 built with fixed libraries.


v0.35.9 fixes two defects of aibox and brings the changes of v0.35.7 to the
published container images, with fzf built so that the security scan of the
release passes.

## Fixed

- **A removed MCP server is removed everywhere.** After a server was deleted
  from `[[ai.mcp.servers]]` in `aibox.toml` or from `[[mcp.servers]]` in
  `.aibox-local.toml`, `aibox apply` left it in `.mcp.json`, in the list of
  enabled servers of Claude Code, and in the files of Codex, Cursor, Gemini and
  Continue, so the harness still started it. This was also true when the last
  server was removed. `aibox apply` now removes it from all of them. Servers
  and settings that you wrote into these files yourself stay. aibox keeps the
  names of the servers it wrote in `.aibox/mcp-extra-servers.json`.
- **Rewritten settings keep quotes and backslashes.** Where aibox rewrites
  `aibox.toml`, a value with a quote, a backslash or a line break (in a
  command, an environment value, a path or a name) is now escaped, so the file
  stays valid and keeps the value.
- **fzf without known vulnerabilities.** The published fzf 0.76.0 uses
  `golang.org/x/text` 0.28.0 (`GO-2026-5970`, fixed in 0.39.0), and fzf 0.75.0
  was built with a Go before 1.27.5 (`GO-2026-7038`). The security scan stopped
  the images of v0.35.7 and v0.35.8 for these. The images now build fzf 0.76.0
  from its release source, checked against its SHA-256, with Go 1.27.5 and
  `golang.org/x/text` 0.39.0, after fzf's own tests pass. The images go back to
  the published fzf once a release contains the fixed library.
- The base image page now says where each tool comes from: ripgrep, fd, bat,
  eza, zoxide and delta are the projects' own release files, not Debian
  packages.

## Changed

- v0.35.7 and v0.35.8 were published with the Linux command-line files only.
  With v0.35.9 their changes reach the images and macOS: untrusted directories
  start no program in Yazi and tmux, the tab title keeps its dot while Claude's
  background work runs, safer previews and the tool updates.

## Upgrade

Run `aibox apply` (or `aibox up`) in each project and rebuild the image. If you
come from v0.35.6 or earlier, restart Yazi and your tmux session as well.

A server that you removed before v0.35.9 is not known to aibox, so remove it
once by hand from `.mcp.json`, `.claude/settings.local.json`,
`.codex/config.toml`, `.cursor/mcp.json`, `.gemini/settings.json` and
`.continue/mcpServers/`. Later removals need nothing.

For the changes of v0.35.7 see [the v0.35.7 changelog](../release-v0-35-7/).

[Full v0.35.9 release notes](https://github.com/projectious-work/aibox/releases/tag/v0.35.9)


---
Source: https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-9/index.md
