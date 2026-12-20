# harness-sidebar@v2: changes from v1

DRAFT (not frozen: no FREEZE.sha256, no tag). Version 2 corrects `harness-sidebar@v1` (frozen, tagged, never edited) after the first independent verification of V1-17 (`reviews/v117-verify-r1.md`: M4, m4, m5, m6, m8, m11) and the readings SD-11 to SD-14 of the test track. It is a complete copy, not a delta. IDs are stable; SB-122 to SB-124 are new. The changes are decisions of the integration owner under the owner's delegated approval, not answers of the owner, who may veto. Wire formats do not change.

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | M4: keys and hook run through `if-shell -b "! aibox-sidebar ..."` and show one fixed `display-message` on refusal or missing helper; no pane enters a mode. Proved with tmux 3.5a (`fixtures/snippet/refusal.json`). | SB-054, SB-055; SB-122 new | J-SB-10, J-SB-16 |
| C-2 | m8: an existing record dated more than `skewSeconds` (5) after receipt is ignored by ingest. | SB-033, SB-045 | J-SB-04, J-SB-17 |
| C-3 | m4: the sidebar ends its own pane (`kill-pane`) when no other pane than sidebar panes is left in its window; no change to terminal-workspace@v3. | SB-123 new | J-SB-12 |
| C-4 | m6: no file relative to the current directory without an absolute `HOME`; refusal `invalid_input`, `ingest` silent, exit 0. | SB-124 new | J-SB-04, J-SB-05, J-SB-06 |
| C-5 | m3: every metric of 1.0.0 reads `source_not_qualified`; `not_configured` only for a qualified metric. | SB-048 | J-SB-04, J-SB-11 |
| C-6 | SD-11: the framework record `var/lib/aibox-features/workspace/sidebar/version` is a named install. | SB-005 | J-SB-08 |
| C-7 | SD-12: `usage_error` wrong syntax, `invalid_input` well-formed value out of range. | SB-007 | J-SB-06, J-SB-08 |
| C-8 | SD-13: an argument ending in `;` is written `\;`. | SB-050 | J-SB-12 |
| C-9 | SD-14: seams are set in the global tmux environment. | none | J-SB-12 |
| C-10 | M1: the 2 s limit of ingest starts first and covers every wait. | SB-040 | J-SB-04 |
| C-11 | m11: retention removes old `.<record>.tmp-*` files. | SB-047 | J-SB-04 |
| C-12 | m5: below 4 columns lines are cut to the width. | SB-084 | J-SB-07 |
| C-13 | M3: host evidence may mark a check `incomplete`. | none | J-SB-18 |
| C-14 | Version references, `$id`; the check requires the v0 commit of the inventory to be in the history of `origin/lts/v0`, not its tip. | SB-100 | J-SB-01, J-SB-11 |

## Files

Outside this directory: `scripts/spec/spec_paths.py`, `scripts/spec/harness_sidebar_reference.py`, `scripts/spec/check-sidebar-fixtures.py` (`--version`), `roadmap.yaml`.

Changed: `SPEC.toml`, `overview.md`, `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/host-evidence.schema.json` (member `incomplete`), the other seven schemas (`$id`, title), `fixtures/snippet/sidebar.tmux.conf`, `fixtures/ingest/cases.json`, `fixtures/ingest/cases.golden.json`, `fixtures/render/cases.json`, `fixtures/render/cases.golden.json`, `fixtures/docs/required.json`, `fixtures/INDEX.json`.
New: `CHANGES.md`, `fixtures/snippet/refusal.json`, `fixtures/lastpane/cases.json`, `fixtures/lastpane/cases.golden.json`, `fixtures/dirs/cases.json`, `fixtures/dirs/cases.golden.json`, `fixtures/tmux/args.json`, `fixtures/tmux/args.golden.json`, `fixtures/cli/triggers.json`, `fixtures/evidence/incomplete.example.json`, `fixtures/evidence/invalid/incomplete-passed.json`, `fixtures/evidence/invalid/incomplete-not-boolean.json`.
All other files are unchanged copies of v1.
