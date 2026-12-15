# Workspace review: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas and the fixtures are the contract. This version is **frozen** (2026-12-15) for roadmap phase V1-18, "Add local diff and PR review".

## What this version is

`workspace-review@v1` gives a v1 Dev Container the review half of the v0 workspace back, and one new optional piece:

- **Local diff and review, offline.** `aibox-review diff`, `status` and `pr fetch` look at unstaged and staged changes, two commits, the changes since a common ancestor, binary and large diffs and conflicts. They read only the local repository (and, for `pr fetch`, make one read-only fetch), need no token and open no network connection otherwise. Git is the engine; delta is the pager; lazygit is the interactive tool behind the existing key `g`.
- **A qualified, optional gh-dash workflow.** `aibox-review dash` starts gh-dash, a terminal pull-request browser, after a typed acknowledgement that names what gh-dash can do with the credential present (a program of the container user can type it too). gh-dash is pinned, installed outside `PATH`, and offered but not qualified on arm64.
- **A stated network-write boundary.** The contract says, per tier and in seventeen fixed statements (four enforced, six reported, seven not enforced), what aibox enforces, what it only reports and what it cannot do at all.
- **A native-web fallback.** `aibox-review web` prints the URL of the pull-request page, the compare page, the branch or the commit for the configured GitHub host; nothing opens a browser.
- **Theme-matched colours.** lazygit, delta and gh-dash get colours from the theme selection of workspace-theme@v1, which owner question Q4 of V1-12 assigned to this phase.

## The network-write boundary in plain words

Inside a container a process of the same user can do whatever the credentials in the container let it do. aibox cannot stop `git push` or `gh pr merge` there, and a guard that it adds (a hook, a wrapper) is bypassed by running the binary directly. So the contract does not pretend. It has three tiers:

1. **Delivery of a credential** is the real gate and the explicit authorization of network writes. With the recipes of aibox none is delivered by default (credential-transfer@v2 `no-secret`); a Dev Container client can forward a host credential helper or an SSH agent on its own, which `doctor` reports as categories. A human delivers a credential on the host, ideally a token with read-only scope or none at all. aibox adds no delivery path.
2. **Launch of gh-dash** is the one place where aibox itself can ask. gh-dash can approve, comment and merge with the credential and has its own API calls that nothing outside it can intercept, so aibox refuses to start it without an acknowledgement typed on the terminal for that launch (never stored, no flag to skip it), and refuses when no known credential category is visible, naming the web fallback. The acknowledgement is a speed bump, not an authorization: an agent in the workspace can type it, start gh-dash directly or drive the pane.
3. **A write by a native tool** (`git push`, `gh pr ...`, the push key of lazygit) is the tool's own business and its own confirmation. aibox does not intercept, confirm or block it. It does report, in `aibox-review doctor`, which known kinds of credential are visible (names only, never values) and that the token scope is unknown; a report with no category says `unknown`, never that no write is possible.

What aibox adds is therefore small and checkable: no write operation of its own, no token in any file, log or output (canary scans), no push or credential setting in the generated git configuration, lazygit's background fetch and update check turned off in the generated file (reported, not enforced: a native or repository file can turn them on), a closed list of repository keys that refuse `pr fetch`, and an invocation classifier (`aibox-review classify`) that describes arguments, not hooks or aliases.

## How it is built

- **Data first.** A reference model (`scripts/spec/workspace_review_reference.py`) computes the goldens: classification of 130 invocations, remote and URL parsing, credential categories, the doctor report, the three rendered configuration files for seven theme inputs, diff and status summaries and the repository denylist built with real git from deterministic repositories. A tests track compares an implementation with them without reading code. The checker `scripts/spec/workspace_review_checks.py` runs in `validate-contracts.py`.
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
- The v0 `xdg-open` shim is dropped: V1-13 Q14 (2026-12-13) removed it because no phase owns it. There is no `BROWSER` variable and no `aibox-review open`; `aibox-review web` prints the URL.
- A repository's own configuration can start programs during a fetch (`core.sshCommand`, a `!` credential helper, `remote.<name>.uploadpack`, an include of these). `pr fetch` therefore refuses a closed list of such keys (Q13), starts delta with its own `--config`, and passes git an allowlisted environment.

## Owner decisions

Answered by the owner on 2026-12-15. The full text is in `/home/aibox/worktrees/reviews/v118-owner-questions.md`.

| Question | Topic | Answer | Requirements |
|---|---|---|---|
| Q1 | is gh-dash shipped | A: optional, pinned, behind the typed acknowledgement | RV-003, RV-043, RV-044 |
| Q2 | default diff pager | A: delta where installed, `less -FRX` otherwise | RV-013, RV-020, RV-081 |
| Q3 | pull-request writes | A: credential delivery is the explicit authorization; aibox adds no write capability and does not block native tools | RV-041, RV-042, RV-043 |
| Q4 | native web fallback | A: print the URL; no browser call | RV-060 to RV-065 |
| Q5 | v0 git defaults | A: keep the review subset, drop workflow defaults | RV-047, RV-081 |
| Q6 | GitHub credential helper | A: not configured by aibox | RV-056 |
| Q7 | tmux keys and popups | A: no new binding; documented user snippets | RV-030 to RV-033 |
| Q9 | packaging | A: one Feature installs delta and gh-dash | RV-002, RV-003 |
| Q12 | theme coupling | A: own renderer reading the selection record | RV-070 |
| Q13 | repository configuration during `pr fetch` | A: refuse on the closed key list with `repository_config_unsafe` | RV-023 |
| Q14 | the frozen `workspace.review` keys | B: valid and inert, with gap G5 | RV-009 |

Decided by the specification, without an owner question (`interfaces.json` `ownerQuestions.decidedBySpec`): D1 built-in delta syntax themes (was Q8), D2 lazygit background fetch and update check off, reported (was Q10), D3 amd64 qualified and arm64 offered (was Q11), D4 GitHub hosts from `workspace.tmux.status.forge.github-hosts`, D5 no `BROWSER` and no `aibox-review open`, D6 `GIT_SSH_COMMAND` is not passed to git.

## Known gaps and unverified premises

- `interfaces.json` `gaps` G1 to G6 record what the frozen specifications cannot carry (no delta or gh-dash row in tool-catalog, no extension point for keys in terminal-workspace, closed up and inspect results, closed log sources, no path that carries `workspace.review` into the container, the theme refresh path and the closed consumer list of workspace-theme).
- `premises` U1 to U12 (lazygit keys and `LG_CONFIG_FILE` semantics, pane inheritance of the variable, git `include.path` with `~`, delta features, theme names and `--config`, gh-dash as a plain binary and its configuration precedence, `refs/pull/N/head`, a repository `.lazygit.yml`, a missing listed lazygit file, the tmux option that carries the hosts) are `unverified` with a check step; the pins of delta and gh-dash are `unverified` and null. The v0 behaviour was read from `origin/lts/v0` sources, not run.
- The contract was written without network access, so no producer page was read for delta, lazygit or gh-dash.
- `check-specs` reports errors of other specifications at the base of this branch; none is under this directory, and their number is not part of the contract.

## Approval

- Frozen 2026-12-15 for V1-18 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `23ecbbe4`. Owner answers of 2026-12-15 are recorded in SPEC.toml `decisions`. Owner answers of 2026-12-15 (Q14 B); credential delivery is the explicit authorization for network writes.
