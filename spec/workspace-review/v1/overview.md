# Workspace review: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas and the fixtures are the contract. This version is a **draft** for roadmap phase V1-18, "Add local diff and PR review".

## What this version is

`workspace-review@v1` gives a v1 Dev Container the review half of the v0 workspace back, and one new optional piece:

- **Local diff and review, offline.** `aibox-review diff`, `status` and `pr fetch` look at unstaged and staged changes, two commits, the changes since a common ancestor, binary and large diffs and conflicts. They read only the local repository (and, for `pr fetch`, make one read-only fetch), need no token and open no network connection otherwise. Git is the engine; delta is the pager; lazygit is the interactive tool behind the existing key `g`.
- **A qualified, optional gh-dash workflow.** `aibox-review dash` starts gh-dash, a terminal pull-request browser, after an interactive confirmation that names what gh-dash can do with the credential present. gh-dash is pinned, installed outside `PATH`, and offered but not qualified on arm64.
- **A stated network-write boundary.** The contract says, per tier and in fourteen fixed statements, what aibox enforces, what it only reports and what it cannot do at all.
- **A native-web fallback.** `aibox-review web` prints the URL of the pull-request page, the compare page, the branch or the commit for the configured GitHub host; nothing opens a browser.
- **Theme-matched colours.** lazygit, delta and gh-dash get colours from the theme selection of workspace-theme@v1, which owner question Q4 of V1-12 assigned to this phase.

## The network-write boundary in plain words

Inside a container a process of the same user can do whatever the credentials in the container let it do. aibox cannot stop `git push` or `gh pr merge` there, and a guard that it adds (a hook, a wrapper) is bypassed by running the binary directly. So the contract does not pretend. It has three tiers:

1. **Delivery of a credential** is the real gate. By default none is delivered (credential-transfer@v2 `no-secret`). A human delivers one on the host with a recipe, ideally a token with read-only scope or none at all. aibox adds no delivery path.
2. **Launch of gh-dash** is the one place where aibox itself can ask. gh-dash can approve, comment and merge with the credential and has its own API calls that nothing outside it can intercept, so aibox refuses to start it without a confirmation typed on the terminal for that launch (never stored, no flag to skip it), and refuses when there is no credential at all, naming the web fallback.
3. **A write by a native tool** (`git push`, `gh pr ...`, the push key of lazygit) is the tool's own business and its own confirmation. aibox does not intercept, confirm or block it. It does report, in `aibox-review doctor`, which kinds of credential are visible (names only, never values) and that the token scope is unknown.

What aibox adds is therefore small and checkable: no write operation of its own, no token in any file, log or output (canary scans), no push or credential setting in the generated git configuration, lazygit's background fetch turned off, and an invocation classifier (`aibox-review classify`) that every report uses.

## How it is built

- **Data first.** A reference model (`scripts/spec/workspace_review_reference.py`) computes the goldens: classification of 74 invocations, remote and URL parsing, credential categories, the doctor report, the three rendered configuration files for seven theme inputs, and diff and status summaries built with real git from deterministic repositories. A tests track compares an implementation with them without reading code. The checker `scripts/spec/workspace_review_checks.py` runs in `validate-contracts.py`.
- **One opt-in Feature, no change to others.** `workspace/review` installs `aibox-review` (a build of the aibox executable), a pinned delta and a pinned gh-dash, a one-line include in `/etc/gitconfig` and a login-shell hook. lazygit and gh come from `git-ui/lazygit` and `git-ui/gh` of tool-catalog@v1; `workspace/terminal` and `workspace/theme` are untouched (Q9, Q12).
- **No user file is written.** The generated git configuration is *included* from the system file, so every user or repository setting wins. lazygit gets a list `LG_CONFIG_FILE` (generated first, the user's file last). gh-dash has no layering, so a user's own file replaces the generated one.
- **No tmux key.** terminal-workspace has no extension point for another Feature's keys, and its keymap is exact and frozen. V1-18 adds none; the existing key `g` opens lazygit, and the documentation gives tmux snippets (keys `V`, `W`, `B`) that were checked against the keymaps for collisions (Q7).
- **Theme through a record, not through the refresh.** `aibox-review render` reads only `theme/selection.json` of the current generation and embeds the catalog. A theme change reaches the review files at the next login shell or at the next `render`, `lazygit` or `dash` (gap G6), not at `aibox refresh`.

## Findings from v0 that shaped the contract

- v0 installed delta in the base image and set it as git pager only in the **seeded** configuration; the image's own `gitconfig` used `less -FRX`. The two files also disagreed on `pull.rebase`. The inventory keeps the review subset and drops the workflow defaults.
- v0's `integrations.github.credential_helper = auto` turned the token of `gh` into the HTTPS push credential for every repository. That is a network-write enabler by default; V1 drops it and documents the native step.
- lazygit's default `autoFetch` is on, a background network read. The generated configuration turns it off.
- v0 wrote the user-owned `~/.config/git/config`; V1 must not.
- v0 has no gh-dash and no PR workflow of its own; its PowerKit `github` and `forge` segments are read-only network calls through `gh` and stay with terminal-workspace. The processkit PR roles are third-party content and are not carried over.
- The v0 `xdg-open` shim (print the URL, exit 0) is kept in spirit as the value of `BROWSER`.

## Owner decisions (open)

The recommendation is first in each question; the requirements follow it. The full text is in `/home/aibox/worktrees/reviews/v118-owner-questions.md`.

| Question | Topic | Recommendation | Requirements |
|---|---|---|---|
| Q1 | is gh-dash shipped | yes, optional, with the launch confirmation | RV-003, RV-043, RV-044 |
| Q2 | default diff pager | delta where installed, `less -FRX` otherwise | RV-013, RV-020, RV-081 |
| Q3 | pull-request writes | aibox adds no write capability and does not block native tools; it classifies, reports and confirms the gh-dash launch | RV-041, RV-042, RV-043 |
| Q4 | native web fallback | print the URL; no host browser call | RV-060 to RV-065 |
| Q5 | v0 git defaults | keep the review subset, drop workflow defaults | RV-047, RV-081 |
| Q6 | GitHub credential helper | not configured by aibox | RV-056 |
| Q7 | tmux keys and popups | no new binding; documented user snippets | RV-030 to RV-033 |
| Q8 | delta syntax colours | a table of built-in delta themes | RV-076 |
| Q9 | packaging | one Feature installs delta and gh-dash | RV-002, RV-003 |
| Q10 | lazygit background fetch | off | RV-049 |
| Q11 | qualification targets | amd64 qualified, arm64 offered | RV-004 |
| Q12 | theme coupling | own renderer reading the selection record | RV-070 |

## Known gaps and unverified premises

- `interfaces.json` `gaps` G1 to G8 record what the frozen specifications cannot carry (no delta or gh-dash row in tool-catalog, no extension point for keys in terminal-workspace, closed up and inspect results, closed log sources, no settings key, the theme refresh path, no GitHub recipe page, the closed consumer list of workspace-theme).
- `premises` U1 to U7 (lazygit keys and `LG_CONFIG_FILE` semantics, pane inheritance of the variables, git `include.path` with `~`, delta features and theme names, gh-dash as a plain binary, `refs/pull/N/head`) are `unverified` with a check step; the pins of delta and gh-dash are `unverified` and null. The v0 behaviour was read from `origin/lts/v0` sources, not run.
- The contract was written without network access, so no producer page was read for delta, lazygit or gh-dash.
- The 91 errors that `check-specs` reports for environment-lifecycle@v2 and harness-state@v2 are not under this directory.
