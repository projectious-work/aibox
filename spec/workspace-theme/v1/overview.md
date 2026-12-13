# Workspace theme: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas, the catalog and the fixtures are the contract. This version is **frozen** (2026-12-13) for roadmap phase V1-12, "Restore themes and prompts".

## What this version is

`workspace-theme@v1` is the contract that gives a v1 Dev Container the v0 colour system back: 37 theme families with 82 variants, light, dark and automatic modes, the accessibility families and emphasis levels, eight Starship prompt presets, and a durable way for a user to override any of it. It also states, per surface, what a refresh changes in the running workspace at once, what needs a new prompt or a restart of one tool, and what needs a rebuild.

## How it is built

- **Data first.** The catalog (`catalog/`) is generated from the final v0 sources and checked against them (`scripts/spec/build-theme-catalog.py`). A reference model (`scripts/spec/workspace_theme_reference.py`) computes every golden: the resolution of every family, mode and variant, the emphasis levels, the contrast audit, the rendered files of ten inputs and the digests of all 82 variants, the chooser menus, the liveness cases and the overrides. A test track compares a Go implementation to the goldens without reading any code.
- **Same refresh, same generation, co-frozen with terminal-workspace@v2.** `terminal-workspace@v1` reserved `palette.conf` for this phase but could not load a palette, bind a chooser, reset palette state, report a rebuild or tell a refresh with themes from one without. Rather than override frozen text from here, `terminal-workspace@v2` (draft, co-frozen) carries those changes (TW-280 to TW-283 and the changes listed in its CHANGES.md). The theme part rides in the generation of the existing `aibox refresh`, so atomicity, retention and recovery are inherited and the roadmap demo (`aibox refresh` and the MCP twin) works unchanged.
- **One opt-in Feature, and the truth about the terminal Feature.** `workspace/theme` installs `aibox-theme`, Starship and a login-shell init. The renderer itself is part of the `aibox` executable that `workspace/terminal` ships, so that Feature changes too (version 1.1.0); owner question Q1 states this cost. Not selecting `workspace/theme` leaves a workspace as `terminal-workspace@v2` without the theme part.
- **Native overrides.** aibox writes no file the user owns. A user override is the tool's own native file in the persistent home (`starship.toml`, `tmux/user.conf`, a `yazi` directory, `lnav/config.json`; a symlink to one counts); the generated file is layered below it or not delivered, and the choice of the in-session chooser is a small state file that only the chooser writes.
- **Truthful reporting.** The closed refresh result has two flags, so the per-surface truth is `aibox-theme status`: `live`, `next_prompt`, `next_start`, `next_session`, `native_override`, `rebuild` or `unavailable` per surface, and a host journey proves each claim. Where the Feature is selected but not installed there is no helper, and the `rebuildRequired` flag is the whole report.
- **One recorded source for terminal signals.** `aibox-tmux session` records `COLORFGBG`, `NO_COLOR` and italic support in a small file (TW-283); refresh reads only that file, so the CLI, MCP and a call from a tmux key give equal results.

## Findings that shaped the contract

- v0 has **82 variants**, not 76: 76 is the number of screenshots of the v0 gallery. The six retro variants (borland, norton, phosphor, classic and optimized) have none.
- The v0 concrete theme `projectious` was reachable only by its old name; the contract gives it the variant name `legacy`.
- `pastel` and `powerline-pastel` render the same file in v0; eight names, seven distinct templates.
- v0 documented a minimum emphasis per accessibility variant but did not enforce it; the contract does.
- The v0 audit reported four failing contrast pairs; with the checks defined here (nine text slots, six surface checks and four pairs of text on its own background; pass means the exact ratio reaches the floor) the audit finds eight (four Projectious surface steps, four selection steps), listed as exceptions.
- v0's `aurora-x`, `dracula-soft`, `min-dark`, `min-light` and `red` palettes are flagged suspect in v0's own data; they are kept and flagged.
- v0's tier 1 theme refresh typed commands into other panes with `send-keys`; this version replaces it by a prompt hook that sources the new environment itself.
- The v0 docs spell `synthwave-84` and `vscode`; the frozen schema's `synthwave84` and `vs-code` govern.

## What remains of the gaps

Round 1 of the review moved the changes to the terminal workspace into `terminal-workspace@v2`. `interfaces.json` `gaps` lists six that remain: the refresh scope `theme` and per-surface liveness stay outside operator-interface and operation-core (no new version needed unless the scope is offered), settings-and-logging has no keys for variant, prompt and emphasis, workspace-customization leaves several strings unconstrained, Yazi's configuration home is V1-13's, and the product text said 76 variants (corrected to 82 in this change).

## Owner decisions

The owner answered all eighteen questions on 2026-12-12 and chose the first option (A) of each, with Q5 as gruvbox, mode `auto`, Starship preset `default`. The answers are recorded in `SPEC.toml`; the `(Qn)` markers of the requirements stay for traceability.

| Question | Topic | Decision (A, owner answer 2026-12-12) | Requirements |
|---|---|---|---|
| Q1 | how refresh applies themes | co-freeze terminal-workspace@v2 with workspace-theme@v1; refresh renders the theme part under the existing scopes; the terminal executable embeds the renderer | TH-002, TH-060, TH-062, TH-065 |
| Q2 | variants and gallery | keep all 82 variants, correct 76 to 82, keep the variant name legacy, a gallery without screenshots | TH-011, TH-013, TH-111 |
| Q3 | the auto mode signal | COLORFGBG recorded by aibox-tmux session in terminal-signals.json; refresh reads only that file | TH-023 |
| Q4 | v0 theme consumers delivered | tmux, Starship, shell, Yazi and lnav | TH-038 |
| Q5 | default family | gruvbox with mode auto, and the Starship preset default | TH-021 |
| Q6 | default prompt | default; pastel and powerline-pastel stay as two names for one prompt | TH-021, TH-050, TH-051 |
| Q7 | accessibility modes | kept and enforced; the stricter pass rule; the eight exceptions | TH-043, TH-045 |
| Q8 | user overrides | native files under the user's own configuration paths | TH-080 |
| Q9 | the theme chooser | a keymap row on the prefix key, its list, and the restart of open tools by consent | TH-090, TH-092 |
| Q10 | delivery | the opt-in Feature workspace/theme | TH-002 |
| Q11 | flagged v0 palettes | keep the flagged variants with their flag text; the gallery shows it | TH-016 |
| Q12 | Yazi and lnav delivery premises | Yazi through YAZI_CONFIG_HOME (exported by terminal-workspace@v2), lnav through -I | consumers |
| Q13 | host-appearance detection of v0 | dropped | TH-023 |
| Q14 | NO_COLOR | keeps decoration and removes colour; auto gives standard | TH-044 |
| Q15 | symlinked native overrides | a link that resolves to the expected kind is native | TH-080 |
| Q16 | rank of the chooser's choice | above project, user and system settings, below env_file and environment | TH-025 |
| Q17 | shell init and recovery shell | login shells and tmux panes; never the recovery shell | TH-103 |
| Q18 | gallery format | 82 HTML specimens generated from data, no screenshots | TH-111 |

## Known gaps and unverified premises

- U1 to U5 (Yazi's config home, lnav's `-I` and config location, tmux's `#{d:current_file}` in `source-file -F`, Starship reading `STARSHIP_CONFIG` each prompt, PowerKit reading the custom theme at initialization) and P1 (a persistent home) are `unverified` with an explicit check step in `interfaces.json`.
- The Starship pin is `unverified` in `fixtures/delivery/pins.draft.json`.
- The PUA glyphs of the presets are read from v0's template strings; the Yazi separators are empty strings in v0 and stay empty.
- The v0 behaviour was read from `origin/lts/v0` sources, not run.
- The upstream `check-specs` errors of environment-lifecycle@v2 and harness-state@v2 (91) are not under this directory.
- `roadmap.yaml` gains the `specs` entry `[terminal-workspace@v2, workspace-theme@v1]` for V1-12 in the freeze commit; the figure 76 is already corrected to 82 in the roadmap and the product text.
- Review round 1 (sage) found 2 Critical, 6 High, 12 Medium and 8 Low issues (S1 to S28); this version applies them.

## Approval

- Frozen 2026-12-13 for V1-12 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `ae09c2f8`. Owner answers of 2026-12-13 are recorded in SPEC.toml `decisions`. Co-frozen with operator-interface@v3, terminal-workspace@v2 and workspace-theme@v1 in one commit (V1-12). Q17 realized as login shells and tmux panes, never the recovery shell.
