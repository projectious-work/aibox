# Terminal workspace: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas and the fixtures are the contract. This version is **frozen** (2026-12-19). It is `terminal-workspace@v2` (frozen 2026-12-13) with one change: background work of a harness keeps the attention state at `working` (`CHANGES.md`, and "Version 3 and background work" below). The sections before that one are carried over from version 2 and describe its history.

## What this version is

`terminal-workspace@v3` is the contract of roadmap phases V1-11 and V1-12, "Restore tmux layouts, status and titles". It describes the terminal workspace that a v1 Dev Container gives a person who attaches: four tmux layouts, a navigation keymap, a configurable two-row header, status segments, attention signals from agent harnesses, terminal titles that work in Ghostty and other xterm-compatible terminals, and a refresh that changes all of this safely while the session runs.

It also delivers the local half of two operator-interface decisions: the local `inspect_operation`, with a local record store that is separate from the operator store (D15; carried by operator-interface@v2 as owner question Q14 answered), and the local log source `session`.

## How the contract is built

- Product behaviour that is data (layouts, keymap, header options, titles, attention) is specified as goldens produced by a stdlib reference model (`scripts/spec/terminal_workspace_reference.py`), so a test track can compare a Go implementation to the goldens without reading any code.
- The refresh result and record reuse the operation-core schemas by `allOf`; only the local constraints are added.
- Offline journeys need no container engine. Three journeys need a real tmux and a pseudo-terminal (kind `offline-tmux`); three need a real host with Ghostty and a real harness.

## Preserved, changed, dropped from v0

The authoritative list is `interfaces.json` `v0Mapping`. In short:

- **Preserved:** the four layouts and their windows, the keymap and its prefix `C-g`, layout switch with confirm, status modes and every option name and default, the PowerKit aibox plugins and the provider status, attention states, ranks, TTL and bounds, title placeholders, `osc-9` and `bell` notifications, the title push and pop.
- **Changed:** the Rust layout script becomes a data plan run by `aibox-tmux`; managed files go into a generation directory with an atomic `current` pointer instead of an in-place rewrite; hooks become a managed-entries source merged only on request; collectors report `unavailable` instead of `0`; no environment variable is read as input.
- **Dropped:** regeneration into the image (`aibox sync`), the image-baked `tmux.conf` and its `C-j` binding, and the environment seams (D23).

## Owner questions

The owner has answered every question: (A), the recommended answer, for Q1 to Q19 and Q21 to Q23 including the reworded Q5, with these two refinements. Q14 (A): operator-interface@v2 is drafted in `spec/operator-interface/v2/` and is frozen together with this version, which depends on it. Q20: V1-11 does not grow `workspace/runtime` or `harness-state@v2`; the tools are delivered by the own opt-in Feature `workspace/terminal` (`interfaces.json` `delivery.feature`), and V1-14 will use the same pattern with `audio/diagnostics`.

| Question | Topic | Answer | Requirements |
|---|---|---|---|
| Q14 | conflict with operator-interface@v1 | (A, answered) freeze operator-interface@v2 with this version; depend on it | TW-231, TW-251 |
| Q20 | delivery of tools and plugins, first render | answered: own opt-in Feature `workspace/terminal`, pins in `pins.json`, tmux by the Debian package, entry by a login-shell profile snippet, first render by `aibox-tmux session` | TW-008, TW-009, TW-020 |
| Q15 | `refresh` on a host | refuse outside the container | TW-019 |
| Q16 | layout precedence | settings layers, project `tmux.layout` first | TW-032 |
| Q17 | network segments by default | off | TW-119 |
| Q18 | codex attention under harness-state@v2 | `partial` until harness-state@v3 | TW-137, TW-139 |
| Q19 | dropped v0 behaviours | drop agent-model inference, resurrect, continuum, extra layouts; lnav first | TW-008, TW-075, TW-141 |
| Q21 | layout change through refresh | `sessionRestartRequired` only | TW-194, TW-277 |
| Q22 | where attention hooks live | guarded commands | TW-138 |
| Q23 | header content of chapter 11 | `git` on, attention symbol in the window list | TW-096 |
| Q1 | refresh scope `theme` | `tmux` and `all` only | TW-190, TW-199 |
| Q2 | retention of local records | next refresh, bounded | TW-228 |
| Q3 | which local operations record | only `refresh_workspace` | TW-222 |
| Q4 | how attention hooks are merged | explicit merge only | TW-138 |
| Q5 | hook events the merge does not support | per harness map, close in harness-state@v3 | TW-139 |
| Q6 | default prefix | `C-g` | TW-070 |
| Q7 | which v0 keymap | effective applied keymap | TW-071 |
| Q8 | colours before themes | none | TW-018 |
| Q9 | theme chooser | none | TW-074 |
| Q10 | narrow thresholds | fixed 100 and 60 | TW-093 |
| Q11 | `unknown` symbol | fixed `? ` | TW-163 |
| Q12 | default title content | v0 default, explicit opt-in for paths | TW-136, TW-164 |
| Q13 | tmux in the gate image | add tmux 3.5a; the phase is not accepted while skipped | TW-202 |

## Review log

Round 1 (independent review, findings S1 to S31) was applied in the commits after the first draft; the findings that depend on an owner answer are the questions above. Round 2 is the application of the owner answers (operator-interface@v2, the Feature `workspace/terminal`).

## Known gaps and unverified premises

- harness-state@v2 does not support all hook events that the attention wiring needs (`attention.hookWiring.unsupportedByHarnessState`, per harness and computed by the checks); every hook harness is `partial` by the rule of TW-137 (the level is derived from the computed gap and checked); Claude and Gemini cover most states, Codex and Cursor fewer; the gap is recorded, not fixed.
- The pins of Yazi, lnav, PowerKit and the plugins (and the tmux package version for the starter snapshot) are `unverified` in `fixtures/delivery/pins.draft.json`, each with an explicit check step; the Feature build and the acceptance gate refuse an unverified entry (TW-022). The tmux-sensible bindings that collide with aibox keys are unverified at the pin (`fixtures/keymap/plugin-owned.json`).
- The v0 keymap and title behaviour were read from `origin/lts/v0` sources, not run.
- The upstream `check-specs` errors of environment-lifecycle@v2 and harness-state@v2 (91) are not under this directory.
- The `roadmap.yaml` `specs` entry for this phase (`operator-interface@v3`, `terminal-workspace@v2` and `workspace-theme@v1`) is added in the freeze commit.

## How the workspace is entered, compared with v0

In v0 `aibox attach` and `aibox start` ran `aibox-tmux-session` and so opened the tmux session. In v1 `attach` is the recovery entry and starts no tmux (LC-148). The closest equivalent that the frozen rules allow is a Feature-installed login-shell snippet, `/etc/profile.d/aibox-tmux.sh` (TW-021): a login shell on a terminal, outside tmux, runs `aibox-tmux session`; `AIBOX_TMUX_AUTOSTART=0` turns it off; the `bash` that `attach` runs is not a login shell and is not affected. The first render happens in that command (TW-009), because a Feature has no lifecycle hook. This is recorded as `changed` in `v0Mapping` (F18-e).

## Version 2 and the theme part

Version 1 left room for themes (`palette.conf` was reserved) but could neither load a palette, bind a theme chooser, reset palette state on reload, report that a Feature needs a rebuild, nor tell a refresh with a theme part from one without. Version 2 adds exactly that and nothing else: the theme part of the generation (TW-280), the rule that decides when it applies and when a rebuild is needed (TW-281), the chooser row of the keymap (TW-282), the recorded terminal signals (TW-283), the palette include before the plugins (TW-018), the reset of palette state (TW-201) and `featureVersion` 1.1.0 of `workspace/terminal`, whose `aibox` executable carries the renderer. The content of the theme part (catalog, selection, files, accessibility, prompts, overrides) is `workspace-theme@v1`. The scope `theme` stays refused, so operator-interface and operation-core need no new version.

### Owner decisions of the V1-12 batch

The owner accepted the first option (A) of every question on 2026-12-12. Those that this version carries:

| Question | Topic | Decision (A, owner answer 2026-12-12) | Requirements |
|---|---|---|---|
| Q1 | how refresh applies themes | co-freeze with `workspace-theme@v1`; the theme part is rendered under the scopes `tmux` and `all` | TW-280, TW-281, TW-194, TW-199 |
| Q3 | the auto mode signal | recorded by `aibox-tmux session` in `terminal-signals.json` | TW-283 |
| Q9 | the theme chooser | a keymap row of source `theme` | TW-282 |
| Q12 | Yazi delivery | `YAZI_CONFIG_HOME` is exported by the profile hook of this Feature (TW-291) and points at the generation | TW-290, TW-291 |

## Approval

- Version 1 was frozen 2026-12-12 for V1-11 (see its overview). Version 2 is a draft until the freeze: the owner answered Q1 of the V1-12 batch on 2026-12-12 (A, co-freeze with `workspace-theme@v1`, the change of the terminal binary).

## Approval

- Frozen 2026-12-13 for V1-12 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `ae09c2f8`. Owner answers of 2026-12-13 are recorded in SPEC.toml `decisions`. Co-frozen with operator-interface@v3, terminal-workspace@v2 and workspace-theme@v1 in one commit (V1-12). Q17 realized as login shells and tmux panes, never the recovery shell.
- Version 3 was frozen 2026-12-19 for V1-12 on the small-change path of the spec-driven cycle: the owner asked for the change, answered the question on monitors and approved the freeze on 2026-12-19. No independent review round took place; the contract checks passed.

## Version 3 and background work

Claude Code fires `Stop` when the main turn ends, also while a background shell or agent that it started still runs. Version 2 stored `done` there, so after ten seconds the tab title looked idle.

Observed with Claude Code 2.1.353 on 2026-12-19, in throwaway sessions whose hooks recorded their input:

| Situation | What the hooks delivered |
|---|---|
| turn ends, background task runs | `Stop` with `background_tasks`: one object per task with `id`, `type`, `status` `running`, `description` and, by type, `command` or `agent_type`; seen types `shell`, `subagent`, `monitor` |
| a task ends by itself | `UserPromptSubmit` (its prompt is a task notification), later `Stop` with an empty `background_tasks` |
| 60 seconds without input while a shell runs | `Notification` with `notification_type` `idle_prompt`; it does not list the tasks, hence the pane option of TW-301 |
| the last task is stopped by hand | no hook within more than a minute |

Limits and premises:

- The type name `workflow` comes from the hook documentation of Claude Code and was not observed. The minimum Claude Code version that sends `background_tasks` is unknown; without the member the behaviour is that of version 2.
- After a stop by hand the mark stays on until the next prompt. This version has no time limit: one would also end the mark of a long build or test run, and the person who stopped the task is at that pane.
- A development server in a background shell keeps the mark on and silences the idle reminder. Shells count all the same, because builds and test runs are shells as well (owner answer of 2026-12-19).
- Whether Codex, Gemini or Cursor report background work was not examined; they keep the behaviour of version 2.
- In the observed `Stop` inputs `effort` is an object (`{"level": "medium"}`), while TW-141 reads a string, so the effort of a Claude pane stays empty. This version only makes sure that it does not disturb the other members; reading the level is left to a later decision.
