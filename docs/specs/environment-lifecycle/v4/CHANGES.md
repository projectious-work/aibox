# environment-lifecycle@v4: changes from v3

Version 4 is a small correcting version for roadmap phase V1-21. It is a complete copy of the frozen `environment-lifecycle@v3` with the corrections that the independent review of the implementation (round 1) led to. Requirement and journey IDs are stable; none is retired or reused. The wire formats keep their names, and no error code, result member or policy member is new. `trust-boundary@v1` stays valid; the table names the requirement of it that each change serves.

## Changes

| Change | Requirements | Serves |
|---|---|---|
| Relative Compose paths, `driver_opts.device` included, resolve against the folder of the first Compose file; only extended content uses its own folder. Version 3 named the folder of the declaring file, which Compose does not use | new LC-379; LC-332 | TR-015, TR-017 |
| Short volume syntax that Compose reads differently from the plain split is `unsupported_definition`, a `:` inside `$${...}` included | new LC-380 | TR-017, TR-020 |
| A carriage return without a line feed in a line comment is refused | new LC-381 | TR-010, TR-020 |
| `configuration` of `read-configuration` must equal the document that the pinned CLI read, in sixteen members, before every delegated `up` | new LC-382 | TR-013, TR-030 |
| `read-configuration` also runs before an `up` of an existing container, without merged configuration and override | LC-010, LC-330, LC-361, LC-362 | TR-013, TR-030 |
| The need for a confirmation or for `allowHostHooks` is decided again under the lock; the refusal names what changed and the command to go on | new LC-383; LC-103 | TR-004, TR-019, TR-030 |
| The hook command is shown complete, at most 16 KiB; values from outside are escaped | new LC-384 | TR-030, TR-052 |
| `resolved` of a lockfile entry, and each registry Feature in `featureSets` | new LC-385 | TR-013 |
| `frozenLockfile` false over MCP is `not_authorized` | new LC-386 | TR-004, TR-013 |
| `runServices` holds only declared services; no argument value starts with `-` | new LC-387 | TR-020, TR-042 |
| A member's volume whose driver options bind the root is a writer | LC-370 | TR-018, TR-026 |
| A loose member of a Compose project is an existing environment | LC-368 | TR-019 |
| The check after `up` also runs after a failed, cancelled or timed-out `up`, on every member of the listing | LC-364 | TR-014 |
| A `rebuild` that writes the lockfile ends `partial`; `build --no-frozen-lockfile` first is the way round | LC-375 | TR-027 |
| When the project is listed before the lock | LC-376 | TR-018 |

## Requirements

New: LC-379, LC-380, LC-381, LC-382, LC-383, LC-384, LC-385, LC-386, LC-387. Changed: LC-010, LC-103, LC-330, LC-332, LC-361, LC-362, LC-364, LC-368, LC-370, LC-375, LC-376. Retired: none.

## Parity with operator-interface@v6

No new version of `operator-interface` is needed. LC-386 is a case of `parity.adapterOnly` of v6 (`the CLI invocation as approval (LC-082): grants apply to MCP only`): over MCP the caller is not the operator, so the invocation approves nothing there, and no grant can allow `frozenLockfile` false. The same request is refused over MCP and runs in the CLI. No parity case of v6 uses `frozenLockfile` false.

## Journeys

No journey is new. Steps are added to J-LC-44, J-LC-45, J-LC-47, J-LC-48, J-LC-49, J-LC-50 and J-LC-54.

## Files

Outside this directory: `scripts/spec` (`spec_paths.py`, `paths.mjs`, `validate-contracts.py`, `check-lifecycle-docs.mjs`, `operator_interface_checks.py`) and `roadmap.yaml` (specifications of V1-21).

`FREEZE.sha256` of v3 is not copied; a draft has none.

Changed:

| File | Change |
|---|---|
| `CHANGES.md` | replaced by this list |
| `SPEC.toml` | version, supersedes, status, header |
| `requirements.md` | rows listed above; two new sections; Security and data |
| `fixtures/cli-answers/build.json` | new: recorded input and answer of `read-configuration` of the pinned CLI 0.89.0 |
| `fixtures/cli-answers/comment-carriage-return.json` | new: recorded input and answer |
| `fixtures/cli-answers/compose.json` | new: recorded input and answer |
| `fixtures/cli-answers/feature.json` | new: recorded input and answer |
| `fixtures/cli-answers/legacy-build.json` | new: recorded input and answer |
| `fixtures/cli-answers/native-existing.json` | new: recorded input and answer |
| `fixtures/cli-answers/native.json` | new: recorded input and answer |
| `fixtures/scenarios/s31-up-start-stopped.json` | new: the start of a stopped container |
| `fixtures/results/r50-up-start-stopped.json` | new: its result |
| `journeys.md` | steps listed above |
| `interfaces.json` | `relativeBind`, `shortVolume`, `buildSources`, `textParsing`, `argumentValues`, `metadata`, `readConfigurationOutput`, `approval`, `hostHook`, `textRules`, `failures`, `sequences`, `record`, `mcp`, `messageValues`, `delegation` (the vector `readConfigurationOfExisting`), `compose`, fakes |
| `overview.md` | version 4 |
| `schemas/attack-cases.schema.json` | `$id`, title; members `configuration` and `toolArguments` |
| `schemas/engine-states.schema.json` | `$id`, title; member names, `rootBind`, volumes, `composeProject`; faults and changes of `up`, `inspect` and `build` |
| `schemas/fake-scenario.schema.json` | `$id`; `readConfiguration.configuration` |
| `schemas/host-evidence.schema.json` | `$id`, title, version constant |
| `schemas/operation-record.schema.json` | `$id`, title, `$ref` of the result |
| `schemas/operation-request.schema.json` | `$id`, title |
| `schemas/operation-result.schema.json` | `$id`, title, description |
| `schemas/operator-policy.schema.json` | `$id`, title |
| `fixtures/INDEX.json` | version in the description; the new files; `cliAnswers` |
| `fixtures/attacks.json` | new cases with harmless twins |
| `fixtures/engine-states.json` | their engine states |
| `fixtures/evidence/host-evidence.example.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.canary-found.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.leftover.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.prune-called.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.wrong-arch.json` | version constant |
