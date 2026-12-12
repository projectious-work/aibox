# Terminal workspace: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas and the fixtures are the contract.

## What this version is

`terminal-workspace@v1` is the contract of roadmap phase V1-11, "Restore tmux layouts, status and titles". It describes the terminal workspace that a v1 Dev Container gives a person who attaches: four tmux layouts, a navigation keymap, a configurable two-row header, status segments, attention signals from agent harnesses, terminal titles that work in Ghostty and other xterm-compatible terminals, and a refresh that changes all of this safely while the session runs.

It also delivers the local half of two operator-interface decisions: the local `inspect_operation`, with a local record store that is separate from the operator store (D15, Q14 of operator-interface@v1), and the local log source `session`.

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

The contract is written for the recommended answer of each question. The full text with options is in `v111-owner-questions.md` of the review directory.

| Question | Topic | Recommended | Requirements |
|---|---|---|---|
| Q1 | refresh scope `theme` | `tmux` and `all` only | TW-190, TW-199 |
| Q2 | retention of local records | next refresh, bounded | TW-228 |
| Q3 | which local operations record | only `refresh_workspace` | TW-222 |
| Q4 | how attention hooks are merged | explicit merge only | TW-138 |
| Q5 | hook events the merge does not support | report, close in harness-state@v3 | TW-138, TW-139 |
| Q6 | default prefix | `C-g` | TW-070 |
| Q7 | which v0 keymap | effective applied keymap | TW-071 |
| Q8 | colours before themes | none | TW-018 |
| Q9 | theme chooser | none | TW-074 |
| Q10 | narrow thresholds | fixed 100 and 60 | TW-093 |
| Q11 | `unknown` symbol | fixed `? ` | TW-163 |
| Q12 | default title content | v0 default, explicit opt-in for paths | TW-136, TW-164 |
| Q13 | tmux in the gate image | add tmux 3.5a | journeys J-TW-13 to J-TW-15 |

## Known gaps and unverified premises

- harness-state@v2 does not support all hook events that the attention wiring needs (`attention.hookWiring.unsupportedByHarnessState`); the gap is recorded, not fixed.
- The v0 keymap and title behaviour were read from `origin/lts/v0` sources, not run.
- The upstream `check-specs` errors of environment-lifecycle@v2 and harness-state@v2 (91) are not under this directory.
- The `roadmap.yaml` `specs` entry for this phase is added when the version is frozen.
