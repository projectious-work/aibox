# operator-interface@v3: changes from v2

Version 3 is the minimal companion of `terminal-workspace@v2` (roadmap V1-12). It supersedes v2 (frozen) in full: it is a complete copy, not a delta. Requirement and journey IDs are stable and no requirement is new. Wire-format constants are unchanged. Status is `draft`; it is frozen together with `terminal-workspace@v2` and `workspace-theme@v1`.

Why: OI-330 to OI-332 and OI-345 of version 2 bind the registration of `refresh_workspace`, of the local `inspect_operation` and of the log source `session` to the request, result, record and behaviour of `terminal-workspace@v1`. Version 2 of that specification changes the behaviour (`rebuildRequired` may be true, `theme_deferred` is conditional, the paths of `changedFiles` and of effects carry `file:aibox/`, the generation holds parts), so the pin has to move.

## Changes

| ID | Change | Requirements | Journeys | Files |
|---|---|---|---|---|
| C-1 | The behaviour and payload of the local operations are owned by `terminal-workspace@v2`; OI-330 to OI-332 and OI-345 cite it; `interfaces.json` (`baseline.relation`, `schemaInForce`, `localStore`, `parity`) names its schema, store, scenarios and owner; the `tw:` parity scenarios resolve to its `fixtures/scenarios`. | OI-330, OI-331, OI-332, OI-345 | J-OI-37 | `requirements.md`, `journeys.md`, `interfaces.json`, `overview.md` |

## Mechanical changes

- Every `$id` and every path of this version names `spec/operator-interface/v3`. Files changed for that reason alone: `schemas/cli-case.schema.json`, `schemas/guide-index.schema.json`, `schemas/host-evidence.schema.json`, `schemas/knowledge-result.schema.json`, `schemas/oi-scenario.schema.json`, `schemas/operation-result.schema.json`, `schemas/parity-case.schema.json`, `schemas/product-resource.schema.json`, `schemas/protocol-transcript.schema.json`, `schemas/registry.schema.json`, `schemas/store-source.schema.json`, `schemas/template-index.schema.json`.
- `SPEC.toml`, `overview.md`, `fixtures/INDEX.json` (title only) and `FREEZE.sha256` (absent until the freeze) are changed or not yet present.

## Candidates for a later version (not in this version)

- SD-09: `required` and `optional` of a tool input in the registry golden are sets and are compared sorted.
- SD-43: the order of OI-108 against OI-344 (the cut of a log line before the second redaction).
- SD-44: the selectors of `operation status` in `cli.commands`.
- R-V2-NOT: the seams of the steps C-2 to C-8 and C-11 of the v2 journeys are named but not defined.

## Test impact (V1-11 and V1-09 tests that read the specification)

| Test or reader | Reads | What changes |
|---|---|---|
| parity tests (`cmd/aibox/parity_test.go`, the parity cases) | the `tw:` scenarios | resolve to `spec/terminal-workspace/v2/fixtures/scenarios` and its result fixtures (`file:aibox/...` paths, `reload_skipped_no_server`); the cases are unchanged |
| registry, grammar and schema tests | `fixtures/registry/*.json`, `schemas/*.schema.json` | the spec path moves from v2 to v3; the content is byte-equal |
| `tests/acceptance/v1-09/runner.py` | `journeys.md` | reads v3; J-OI-37 names `terminal-workspace@v2`; nothing else changes |
| `scripts/spec/operator_interface_checks.py` | `spec/operator-interface/v2` | runs for v3 as well (`run(root, True)`); the tw scenario path follows the version of the check |
