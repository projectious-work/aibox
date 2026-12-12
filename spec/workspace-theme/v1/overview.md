# Workspace theme: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas, the catalog and the fixtures are the contract. This version is a **draft** for roadmap phase V1-12, "Restore themes and prompts".

## What this version is

`workspace-theme@v1` is the contract that gives a v1 Dev Container the v0 colour system back: 37 theme families with 82 variants, light, dark and automatic modes, the accessibility families and emphasis levels, eight Starship prompt presets, and a durable way for a user to override any of it. It also states, per surface, what a refresh changes in the running workspace at once, what needs a new prompt or a restart of one tool, and what needs a rebuild.

## How it is built

- **Data first.** The catalog (`catalog/`) is generated from the final v0 sources and checked against them (`scripts/spec/build-theme-catalog.py`). A reference model (`scripts/spec/workspace_theme_reference.py`) computes every golden: the resolution of 3 modes by every family and variant, the emphasis levels, the contrast audit, the rendered files of eight inputs, the chooser menus, the liveness cases and the overrides. A test track compares a Go implementation to the goldens without reading any code.
- **Same refresh, same generation.** `terminal-workspace@v1` already has the managed generation, the atomic pointer, the reload and the refresh command and reserves `palette.conf` for this phase. The theme part is rendered by the same `aibox refresh` into the same generation, so atomicity, retention and recovery are inherited and no new command is needed.
- **One opt-in Feature.** `workspace/theme` installs `aibox-theme`, Starship and a small shell init. Not selecting it leaves a V1-11 workspace byte-for-byte as it was.
- **Native overrides.** aibox writes no file the user owns. A user override is the tool's own native file in the persistent home (`starship.toml`, `tmux/user.conf`, a `yazi` directory, `lnav/config.json`); the generated file is layered below it or not delivered, and the choice of the in-session chooser is a small state file that only the chooser writes.
- **Truthful reporting.** The closed refresh result has two flags, so the per-surface truth is `aibox-theme status`: `live`, `next_prompt`, `next_start`, `next_session`, `native_override` or `rebuild` per surface, and a host journey proves each claim.

## Findings that shaped the contract

- v0 has **82 variants**, not 76: 76 is the number of screenshots of the v0 gallery. The six retro variants (borland, norton, phosphor, classic and optimized) have none.
- The v0 concrete theme `projectious` was reachable only by its old name; the contract gives it the variant name `legacy`.
- `pastel` and `powerline-pastel` render the same file in v0; eight names, seven distinct templates.
- v0 documented a minimum emphasis per accessibility variant but did not enforce it; the contract does.
- The v0 audit reported four failing contrast pairs; with the checks defined here the audit finds eight (four Projectious surface steps, four selection steps), listed as exceptions.
- v0's `aurora-x`, `dracula-soft`, `min-dark`, `min-light` and `red` palettes are flagged suspect in v0's own data; they are kept and flagged.
- v0's tier 1 theme refresh typed commands into other panes with `send-keys`; this version replaces it by a prompt hook that sources the new environment itself.
- The v0 docs spell `synthwave-84` and `vscode`; the frozen schema's `synthwave84` and `vs-code` govern.

## Gaps against the frozen specifications

`interfaces.json` `gaps` lists ten. The ones that matter for the demo: terminal-workspace@v1 closes the refresh request to two scopes, emits `theme_deferred` unconditionally on `all`, fixes `rebuildRequired` to false and does not load `palette.conf` or reset its options; operation-core@v1's closed `data` has no member for per-surface state. This version renders the theme under the existing scopes and records the statements it supersedes (owner question Q1); a later `terminal-workspace@v2` and `operator-interface@v3` should absorb them.

## Owner questions

Thirteen questions are open (file named in `SPEC.toml`); the requirements are written on the recommendations and marked `(Qn)`.

| Question | Topic | Requirements |
|---|---|---|
| Q1 | how refresh applies themes without a new scope; which frozen sentences are superseded | TH-006, TH-062, TH-063, TH-065 |
| Q2 | keep all 82 variants; the variant name `legacy` | TH-011, TH-013 |
| Q3 | the `auto` mode signal | TH-023 |
| Q4 | which v0 theme consumers V1-12 delivers | TH-038 |
| Q5 | default family | TH-021 |
| Q6 | default prompt; `pastel` and `powerline-pastel` as two names | TH-021, TH-050, TH-051 |
| Q7 | accessibility modes kept and enforced; the eight exceptions | TH-043, TH-045 |
| Q8 | where user overrides live | TH-080 |
| Q9 | the theme chooser and the restart of open tools | TH-090, TH-092 |
| Q10 | delivery: the Feature `workspace/theme` | TH-002 |
| Q11 | the flagged v0 palettes | TH-016 |
| Q12 | Yazi and lnav delivery premises | `consumers` |
| Q13 | dropping the host-appearance detection of v0 | TH-023 |

## Known gaps and unverified premises

- U1 to U4 (Yazi's config home, lnav's `-I`, tmux's `#{d:current_file}` in `source-file -F`, Starship reading `STARSHIP_CONFIG` each prompt) and P1 (a persistent home) are `unverified` with an explicit check step in `interfaces.json`.
- The Starship pin is `unverified` in `fixtures/delivery/pins.draft.json`.
- The PUA glyphs of the presets are read from v0's template strings; the Yazi separators are empty strings in v0 and stay empty.
- The v0 behaviour was read from `origin/lts/v0` sources, not run.
- The upstream `check-specs` errors of environment-lifecycle@v2 and harness-state@v2 (91) are not under this directory.
- `roadmap.yaml` gains the `specs` entry `workspace-theme@v1` for V1-12 in the freeze commit.
