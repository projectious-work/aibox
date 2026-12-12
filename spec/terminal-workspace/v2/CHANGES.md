# terminal-workspace@v2: changes from v1

Version 2 carries roadmap phase V1-12 (themes and prompts). It supersedes v1 (frozen) in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; new requirements are TW-280 to TW-283 and new journeys are J-TW-27 and J-TW-28. Wire-format constants of the generation, the records and the results are unchanged. Status is `draft`; it is frozen together with `workspace-theme@v1`. The scope `theme` stays refused (TW-199), so `operator-interface@v2` and `operation-core@v1` are not changed.

## Changes

| ID | Change | Requirements | Journeys | Files |
|---|---|---|---|---|
| C-1 | The generation may hold the theme part (`tmux/palette.conf`, `tmux/powerkit-theme.sh`, `theme/**`), rendered by `aibox refresh` under the scopes `tmux` and `all` where TW-281 says it applies; the manifest and the generation ID cover it; a generation without it is byte-equal to a v1 generation. | TW-010, TW-012, TW-280 | J-TW-04, J-TW-27 | `requirements.md`, `interfaces.json` (`files.generation`, `files.themePart`, `scope`) |
| C-2 | Rule for when the theme part applies and `rebuildRequired`: the definition selects `workspace/theme` (matching rule) and its marker is compatible (major 1). | TW-281, TW-194 | J-TW-27, J-TW-16 | `requirements.md`, `interfaces.json` (`refresh.data`, `refresh.themePart`), `fixtures/refresh/theme-feature-match.json`, `fixtures/refresh/theme-cases.json` |
| C-3 | `theme_deferred` on `all` only where the theme part was not rendered. | TW-199 | J-TW-16, J-TW-27 | `requirements.md`; the existing `refresh-all-*` result is unchanged (no theme part) |
| C-4 | The managed `tmux.conf` loads `palette.conf` with `source-file -q -F "#{d:current_file}/palette.conf"` before the first plugin `run-shell`, only in a generation that contains it. | TW-018 | J-TW-05, J-TW-25, J-TW-28 | `requirements.md`, `interfaces.json` (`render.paletteInclude`), `fixtures/render/palette-include.json` |
| C-5 | The keymap holds the theme chooser row (source `theme`) where the theme part applies; the key must not collide; `aibox-tmux keys` lists it. | TW-072, TW-074, TW-282 | J-TW-07, J-TW-27 | `requirements.md`, `schemas/keymap.schema.json` (`source` admits `theme`), `fixtures/keymap/theme.json`, `fixtures/keymap/theme-collisions.json` |
| C-6 | The reload reset also covers the options and the environment variable that the previous `palette.conf` set. | TW-201 | J-TW-15, J-TW-28 | `requirements.md`, `interfaces.json` (`render.reloadSteps`), `fixtures/render/reload-theme-cases.json` |
| C-7 | The terminal signals (`COLORFGBG`, `NO_COLOR`, italic support of `TERM`) are recorded by `aibox-tmux session` in `terminal-signals.json`; `aibox refresh` reads only that file. | TW-283, TW-004 | J-TW-27, J-TW-20 | `requirements.md`, `interfaces.json` (`files.terminalSignals`, `files.writes`, `executables`), `schemas/terminal-signals.schema.json` (new), `fixtures/signals/**` (new) |
| C-8 | `workspace/terminal` is `featureVersion` `1.1.0`: its `aibox` executable embeds the renderer and the catalog of `workspace-theme@v1`; the theme marker is compared by major (`compatibleMajor` 1). | TW-008, TW-020 | J-TW-04, J-TW-25, J-TW-27 | `requirements.md`, `interfaces.json` (`delivery.feature`) |
| C-9 | The log popup starts `lnav -I` of the theme part where it is rendered. | TW-075 | J-TW-28 | `requirements.md` |
| C-10 | Result fixtures of a refresh with the theme part. | TW-194, TW-199 | J-TW-16 | `fixtures/results/refresh-theme-succeeded.json`, `fixtures/results/refresh-theme-rebuild-required.json`, `fixtures/results/refresh-theme-no-change.json`, `fixtures/results/invalid/refresh-theme-data-extra-member.json` (new) |

## Mechanical changes

- Every `$id` and every path of this version names `spec/terminal-workspace/v2`; every title says `terminal-workspace@v2`. Files changed for that reason alone: `schemas/attention-case.schema.json`, `schemas/host-evidence.schema.json`, `schemas/local-operation-record.schema.json`, `schemas/local-operation-result.schema.json`, `schemas/local-tombstone.schema.json`, `schemas/pins.schema.json`, `schemas/session-plan.schema.json`, `schemas/title-case.schema.json`, `schemas/generation-manifest.schema.json` and `schemas/keymap.schema.json` (also C-5); `schemas/terminal-signals.schema.json` is new.
- The new signal fixtures are `fixtures/signals/recorded.json`, `fixtures/signals/absent-defaults.json`, `fixtures/signals/invalid/colorfgbg-injection.json` and `fixtures/signals/invalid/extra-member.json`.
- `SPEC.toml`, `overview.md`, `interfaces.json` (`schemaVersion`, `baseline`), `fixtures/INDEX.json` and `FREEZE.sha256` (absent until the freeze) are changed or not yet present; the reference to `terminal-workspace@v3` for later fixes in `requirements.md`.
- The goldens of the reference model (`scripts/spec/terminal_workspace_reference.py`) are unchanged; `reload_commands` gained an optional list of environment variables (C-6). `scripts/spec/terminal_workspace_checks.py` checks both versions (`run(root)`); the v1 checks are unchanged.
- `operator-interface@v2` (frozen) names `terminal-workspace@v1` scenarios (`tw:` parity cases); they keep resolving in v1, whose scenarios v2 repeats byte for byte.

## Test impact (V1-11 tests that must move to v2)

V1-11 is implemented and integrated against `terminal-workspace@v1`. The V1-12 implementation track moves it to v2 in one mechanical step: change the spec path of every reader from `spec/terminal-workspace/v1/` to `spec/terminal-workspace/v2/` and apply the rows below. Files not listed read the same bytes in v2 and need no change.

| Test or reader | Reads | What changes |
|---|---|---|
| tests of the generation and manifest (J-TW-04) | `files.generation`, `schemas/generation-manifest.schema.json` | the list of files gains the theme part where it applies; without the Feature `workspace/theme` nothing changes |
| tests of the managed `tmux.conf` and options (J-TW-05) | the option cases golden (render, v1 file name option-cases) | unchanged for a generation without the theme part; a generation with `palette.conf` also has the include line before the plugin lines (`fixtures/render/palette-include.json`) |
| keymap tests (J-TW-07) | `fixtures/keymap/*.json`, `schemas/keymap.schema.json` | the `source` pattern admits `theme`; the row of `fixtures/keymap/theme.json` is added only where the theme part applies; `aibox-tmux keys` lists it; the sentence of the human output that says the theme chooser is delivered with the themes is printed only where it does not apply |
| refresh tests (J-TW-16) | `fixtures/results/refresh-*.json` | every existing fixture is unchanged; `data.rebuildRequired` may now be true (TW-194), and `theme_deferred` is absent where the theme part was rendered; new fixtures `refresh-theme-*.json` |
| reload tests (J-TW-15) | the reload cases golden (render, v1 file name reload-cases) | unchanged; new `fixtures/render/reload-theme-cases.json` for the palette reset |
| refresh seam of the terminal marker (build tag `twtest`) | marker root | a second marker root entry for `theme/feature.json` next to `terminal/feature.json` |
| session tests (J-TW-13) | `aibox-tmux session` | writes `terminal-signals.json` (`schemas/terminal-signals.schema.json`, `fixtures/signals/**`); `inputsFromEnvironment` of `aibox-tmux` gains `COLORFGBG` and `NO_COLOR` |
| Feature conformance (J-TW-25, `features/src/workspace/terminal`) | `delivery.feature` | `featureVersion` and the option `version` are `1.1.0`; `aibox --version` equals it; the marker `featureVersion` is `1.1.0` |
| `scripts/spec/terminal_workspace_checks.py` | `spec/terminal-workspace/v1` | runs for v2 as well (`run(root)`); `schemas/terminal-signals.schema.json` is in the expected schema set of v2 |
| acceptance runner of V1-11, if any | `journeys.md` | reads v2; J-TW-27 and J-TW-28 are new; J-TW-07, J-TW-15, J-TW-16 and J-TW-20 expectations as above |
