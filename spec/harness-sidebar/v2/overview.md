# Harness sidebar: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas and the fixtures are the contract. This version is **frozen** (2026-12-20) for roadmap phase V1-17, "Add the optional harness-status sidebar". Eleven owner questions were decided as recommended by the integration owner on 2026-12-19 under the owner's delegated approval; the owner did not answer them and may veto. The requirements that depend on one are marked `(Qn)`.

## What this version is

`harness-sidebar@v2` (a complete copy of the frozen `harness-sidebar@v1` with the corrections of `CHANGES.md`) adds one optional pane to the tmux workspace of `terminal-workspace@v3`: a narrow column at the left of a window that lists the harness panes of the current tmux session, each with its state, how old that state is and where it came from, and, where a qualified local source provides them, the context-window use and the account allowances (five-hour and weekly); a session usage figure is offered but has no source in this version. Everything else says `unavailable` and why.

- **State from what already exists.** The state of a pane is the attention state that `aibox-agent-signal` already records in the pane options (`terminal-workspace@v3` TW-134). The sidebar adds no hook and no signal. It never infers a question from a quiet process; a pane with no signal is `unknown`, never `idle`.
- **Metrics only from a source that says so.** A metric is shown only if a documented local source supplied it, the source is qualified, the record is valid, fresh and of this pane or this account. The one source of this version is the JSON that Claude Code passes to its status-line command; a user-configured command hands it to `aibox-sidebar ingest`, which keeps a few integers, two percentages, two reset times, the provider version and a timestamp and nothing else. Each metric is qualified on its own against the provider version that is running, and the timestamp is the time of the last change of the values, so that a status line that is run again with the same numbers never makes them look fresh. The other eleven harnesses show `unavailable (no_source)`.
- **Freshness is visible.** Every state and metric shows its age. A working state with no signal for 600 seconds reads `no signal <age>`, a pushed metric after 300 and it expires after 3600; the collection itself is marked stale after 10 seconds of no success, in the header of the expanded pane and of the four-column strip alike (Q4).
- **Account-wide means once.** The allowances belong to the account of a harness, not to a pane: they appear once per harness in a section called `Accounts (all panes)`, however many panes run that harness.
- **No network, no secrets.** The helper opens no socket, runs no program but tmux and reads no credential, transcript, prompt or provider file. v0's opt-in quota polling (a billable request with an API key) is not carried over.
- **Small and bounded.** One tmux call per second while the pane is visible, none while it is hidden; at most 64 small record reads; the helper never blocks another pane.

## How the pane is controlled

`aibox-sidebar open | close | toggle | collapse | expand | fold`. The pane has three desired states (hidden, expanded, collapsed), a width from 20 to 60 columns (default 30, at most 40 percent of the window), becomes a four-column strip below 80 columns and is refused below 40 columns or 8 rows. `terminal-workspace@v3` has no place for a key or a pane of another Feature (gap G1), so the keys `prefix S` (show or hide) and `prefix e` (expand or collapse) and the opening on attach come from a read-only snippet that the user includes from their own `user.conf` (Q5). Inside the pane `j`, `k`, `Enter`, `c`, `q`, `r` and `?` work; `Enter` only moves focus.

## What version 2 changes

Six corrections after the first independent verification of the implementation (`CHANGES.md` has the table): a key of the snippet that is refused or whose helper is missing shows one fixed message and never puts a pane into view mode (proved with tmux 3.5a); a record dated in the future blocks no later update (tolerance 5 seconds); the sidebar closes with the last other pane of its window; nothing is written relative to the current directory where HOME is missing; every metric of 1.0.0 reads `source_not_qualified` and the documentation says so; and the four readings SD-11 to SD-14 are settled. The wire formats are unchanged.

## What it does not do

- It does not change `terminal-workspace@v3`, `harness-state@v2` or any other frozen specification. Seven gaps are recorded; two next versions are proposed (terminal-workspace@v4 with a marker-driven sidebar part, harness-state@v3 with a status-line entry kind) and, only if the owner wants the guide before the review guide of V1-18, operator-interface@v5 with guidance@v2 (Q12).
- It does not wire the provider: the status-line command is a documented user step (Q8).
- It takes no theme colour (Q6), offers no setting for thresholds (G4) and has no guide, doctor finding or log source in the operator interface: operator-interface@v4 keeps the guide reserved, so V1-17 ships public pages only (G5, Q12).
- It does not adopt `tmux-agent-status` (Q2): that tool keeps its own hooks and state files and shows sessions rather than the harness panes aibox already tracks.

## Roadmap demo

The roadmap entry named `aibox status --context local ...`, which is the operator operation `inspect_environment` and refuses the local context. This version replaces it, in the freeze commit, by `aibox up` of `examples/customized` followed by `aibox-sidebar once --format json` in the started workspace (Q7, gap G5); the MCP half of the demo only shows that the environment starts.

## Evidence model

Data first: `scripts/spec/harness_sidebar_reference.py` (standard library only) computes the goldens for the listing, the state, the metrics, the ingest mapping, the settings, the layout, the snapshot and the rendering at four widths, so a test track can compare an implementation without reading any code. `scripts/spec/check-sidebar-fixtures.py` checks the contract; `scripts/verify-v1-17.sh` runs it with the other contract checks. Of the premises U1 to U8 (tmux behaviour, the provider payload, the timestamp unit), U1, U2 and U7 are verified and U4 partly (the if-shell form of the key and the hook is observed against tmux 3.5a); the others are unverified and each has a check step (`interfaces.json` `premises`).

## v0

v0 had no harness sidebar; its word "sidebar" meant the Yazi pane at the left. It had a live status bar, an agent count, per-pane attention state and opt-in billable quota polling. `interfaces.json` `v0Mapping` has one row per behaviour with the blob of each source on `origin/lts/v0`.

## Approval

- Frozen 2026-12-19 for V1-17 under the owner's delegated approval (2026-12-04, confirmed 2026-12-19), after an independent review (round 1) and a second review by the integration owner, who did not write the draft. Round 2 moved the contract to terminal-workspace@v3, checked the tmux premises against tmux 3.5a and added the locale rule of SB-020. The owner questions were decided as recommended without an owner answer; the owner may veto.
- Version 2 (2026-12-20): frozen under the same delegated approval, with decisions by the integration owner after the verification round 1 of V1-17; the owner may veto, and a veto is carried by the next version. `harness-sidebar@v1` stays frozen and tagged.
