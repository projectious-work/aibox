# terminal-workspace@v3: changes from v2

Version 3 keeps the attention state of a Claude pane at `working` while background work that the harness started is still running. In version 2 the `Stop` hook always stored `done`, so the mark of the tab title disappeared although an agent or a shell was still at work. It supersedes v2 (frozen) in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; no ID is retired. No setting, hook command, title format, state, rank or Feature option changes.

## Changes

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| B-1 | A `done` signal of Claude whose hook input lists a running shell, subagent or workflow is stored as `working`. | added TW-300; changed TW-141 (two more members are read; a member of an unexpected type counts as absent on its own) | J-TW-10, J-TW-26 |
| B-2 | The idle reminder of Claude does not replace that `working`; a new pane option records why the pane is `working`. | added TW-301; changed TW-134 (the pane option `_background`), TW-141 | J-TW-10, J-TW-26 |
| B-3 | The documentation states what counts as background work and the known limits. | added TW-302 | J-TW-23 |
| B-4 | Version references. | precedence rule of `requirements.md` | J-TW-01 |

## Files

| File | Change |
|---|---|
| `SPEC.toml` | version, predecessor, decisions |
| `overview.md` | the reason, the observations and the limits of version 3 |
| `requirements.md` | TW-134, TW-141, TW-300 to TW-302, precedence rule |
| `journeys.md` | J-TW-01 (schema address), J-TW-10, J-TW-23, J-TW-26 |
| `interfaces.json` | `schemaVersion`, `baseline.relation.version`, `attention.paneOptions`, `attention.backgroundWork` (new) |
| `fixtures/INDEX.json` | version, the new file |
| `fixtures/attention/hook-input-cases.json` | new: replay of hook inputs |
| `schemas/hook-input-case.schema.json` | new: schema of that replay |
| `schemas/attention-case.schema.json` | `$id` and title name version 3 |
| `schemas/feature-marker.schema.json` | `$id` and title name version 3 |
| `schemas/generation-manifest.schema.json` | `$id` and title name version 3 |
| `schemas/host-evidence.schema.json` | `$id` and title name version 3 |
| `schemas/keymap.schema.json` | `$id` and title name version 3 |
| `schemas/local-operation-record.schema.json` | `$id` and title name version 3 |
| `schemas/local-operation-result.schema.json` | `$id` and title name version 3 |
| `schemas/local-tombstone.schema.json` | `$id` and title name version 3 |
| `schemas/pins.schema.json` | `$id` and title name version 3 |
| `schemas/preview-marker.schema.json` | `$id` and title name version 3 |
| `schemas/session-plan.schema.json` | `$id` and title name version 3 |
| `schemas/terminal-signals.schema.json` | `$id` and title name version 3 |
| `schemas/title-case.schema.json` | `$id` and title name version 3 |

## Test impact

The code on `main` implements `terminal-workspace@v1`; the V1-12 implementation, which moves it to version 2, has not started and can move to version 3 directly. Beyond the test impact of version 2, `aibox-agent-signal` reads two more members of the hook input and writes the pane option `@aibox_attention_background`, and the acceptance suite replays the new hook-input cases. The goldens of version 2 are unchanged. The Feature stays at `featureVersion` `1.1.0`, which no release carries yet.
