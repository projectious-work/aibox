# Change log

> aibox release history.


# Change log

Release highlights for the current aibox lines. See the
[GitHub Releases](https://github.com/projectious-work/aibox/releases) for the
complete changelog and upgrade notes.


- [v0.35.10 — apply keeps your comments; stop and remove leave other projects alone](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-10/index.md) — aibox apply keeps the comments and settings in aibox.toml, the model-provider settings take effect, and aibox no longer stops or removes containers of another project.
- [v0.35.7 — Untrusted directories run no program in Yazi and tmux; background-work dot; tool updates](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-7/index.md) — Hovering or opening a directory in the workspace no longer starts programs that the directory's git configuration names, Claude's background work keeps the dot in the tab title, Vim ignores modelines, and all curated tools are at their latest stable release.
- [v0.35.8 — fzf without a known vulnerability; the v0.35.7 changes in the published images](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-8/index.md) — The container images ship fzf 0.75.0, because fzf 0.76.0 contains a library with a known, fixable vulnerability. Everything else is as in v0.35.7.
- [v0.35.9 — removed MCP servers leave every harness; fzf built with fixed libraries](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-9/index.md) — aibox apply removes a deleted MCP server from the files of every harness, rewritten settings keep quotes and backslashes, and the images ship fzf 0.76.0 built with fixed libraries.
- [v0.35.6 — Harness-only projects stay free of processkit hooks](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-6/index.md) — Projects without processkit no longer keep processkit hooks, MCP servers or permissions in their harness files; aibox apply removes those that earlier versions left behind.
- [v0.35.5 — Mermaid images build again](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-5/index.md) — Fixes image builds with the Mermaid add-on: the headless browser install now fetches the apt package lists before installing its system libraries.
- [v0.35.4 — current Claude Code on every apply](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-4/index.md) — Resolves Claude Code latest to a concrete version so apply rebuilds with the newest CLI, refreshes curated tool pins, and patches Rust TLS dependencies.
- [v0.35.3 — restore the stable release chain](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-3/index.md) — Promotes the current v0 code through its development line to main and keeps host validation mandatory.
- [v0.35.1 — Yazi Markdown preview and refreshed tools](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-1/index.md) — Restores rendered Markdown previews and refreshes v0 base-image and addon tool versions.
- [v0.35.2 — release-host Yazi probe fix](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-2/index.md) — Checks Yazi startup in a generated tmux pane so macOS release validation can complete.
- [v0.35.0 — period terminal themes and graphics toolchains](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-0/index.md) — Adds Borland, Norton, and Phosphor themes plus opt-in D2, Graphviz, Vega, Vega-Lite, and Mermaid build-time renderers.
- [v0.34.5 — consistent tmux window separators](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-5/index.md) — Restores PowerKit separator colors across all themes and makes visual regressions release-blocking.
- [v0.34.6 — restored host runtime builds](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-6/index.md) — Accepts PowerKit's expanded pinned renderer while retaining structural separator validation.
- [v0.34.7 — configurable Yazi previews](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-7/index.md) — Adds persistent line numbers and wrapping, explicit preview scrolling, and hierarchical tabular size reports.
- [v0.34.2 — accurate themes and reliable agent state](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-2/index.md) — Adds the theme gallery and chooser, aligns generated themes with their references, and fixes Codex and tmux attention state.
- [v0.34.3 — readable themes and restored terminal titles](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-3/index.md) — Repairs Yazi marks and PowerKit dividers across all themes, preserves active-pane emphasis, and restores terminal titles on exit.
- [v0.34.4 — warning-free Yazi pane toggles](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-4/index.md) — Updates the bundled pane-toggle plugin for Yazi's current ratio API.
- [v0.34.0 — agent-aware tmux and branded documentation](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-0/index.md) — Adds configurable agent lifecycle titles and moves the documentation site to the projectious.work Hugo brand theme.
- [v0.34.1 — coherent terminal themes](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-34-1/index.md) — Unifies configurable colors across the managed terminal toolchain, restores the theme gallery, and fixes Codex lifecycle and LaTeX builds.
- [v0.33.2 — runtime and processkit alignment](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-33-2/index.md) — Refreshes processkit and runtime metadata while reconciling tmux layout and theme switching work.
- [v0.33.0 — agent-aware terminal titles](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-33-0/index.md) — Adds configurable, terminal-neutral tmux titles and lifecycle attention signals for agent panes.
- [v0.33.1 — resilient runtime projections](https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-33-1/index.md) — Repairs generated harness startup, Yazi directory previews, and PowerKit window-tab spacing.
