# Workspace theme: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas, the catalog and the fixtures are the contract. This version is a **draft** for roadmap phase V1-12, "Restore themes and prompts".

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

## Owner questions

Eighteen questions are open (file named in `SPEC.toml`); the requirements are written on the recommendations and marked `(Qn)`.

| Question | Topic | Requirements |
|---|---|---|
| Q1 | how refresh applies themes: co-freeze terminal-workspace@v2, and the change of the terminal executable | TH-002, TH-060, TH-062, TH-065 |
| Q2 | keep all 82 variants; correct 76 to 82; the variant name `legacy`; the gallery without screenshots | TH-011, TH-013, TH-111 |
| Q3 | the `auto` mode signal and its recorded source | TH-023 |
| Q4 | which v0 theme consumers V1-12 delivers | TH-038 |
| Q5 | default family | TH-021 |
| Q6 | default prompt; `pastel` and `powerline-pastel` as two names | TH-021, TH-050, TH-051 |
| Q7 | accessibility modes kept and enforced; the stricter pass rule; the eight exceptions | TH-043, TH-045 |
| Q8 | where user overrides live | TH-080 |
| Q9 | the theme chooser, its list, and the restart of open tools | TH-090, TH-092 |
| Q10 | delivery: the Feature `workspace/theme` | TH-002 |
| Q11 | the flagged v0 palettes | TH-016 |
| Q12 | Yazi and lnav delivery premises | `consumers` |
| Q13 | dropping the host-appearance detection of v0 | TH-023 |
| Q14 | NO_COLOR keeps decoration | TH-044 |
| Q15 | symlinked native overrides | TH-080 |
| Q16 | where the chooser's choice ranks | TH-025 |
| Q17 | the shell init and the recovery shell | TH-103 |
| Q18 | gallery format | TH-111 |

## Known gaps and unverified premises

- U1 to U5 (Yazi's config home, lnav's `-I` and config location, tmux's `#{d:current_file}` in `source-file -F`, Starship reading `STARSHIP_CONFIG` each prompt, PowerKit reading the custom theme at initialization) and P1 (a persistent home) are `unverified` with an explicit check step in `interfaces.json`.
- The Starship pin is `unverified` in `fixtures/delivery/pins.draft.json`.
- The PUA glyphs of the presets are read from v0's template strings; the Yazi separators are empty strings in v0 and stay empty.
- The v0 behaviour was read from `origin/lts/v0` sources, not run.
- The upstream `check-specs` errors of environment-lifecycle@v2 and harness-state@v2 (91) are not under this directory.
- `roadmap.yaml` gains the `specs` entry `[terminal-workspace@v2, workspace-theme@v1]` for V1-12 in the freeze commit; the figure 76 is already corrected to 82 in the roadmap and the product text.
- Review round 1 (sage) found 2 Critical, 6 High, 12 Medium and 8 Low issues (S1 to S28); this version applies them.
