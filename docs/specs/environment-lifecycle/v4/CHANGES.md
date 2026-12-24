# environment-lifecycle@v4: changes from v3

Version 4 is a small correcting version for roadmap phase V1-21. It is a complete copy of the frozen `environment-lifecycle@v3` with the corrections that the independent review of the implementation (round 1) led to. Requirement and journey IDs are stable; none is retired or reused. The wire formats keep their names, and no error code, result member or policy member is new. `trust-boundary@v1` stays valid; the table names the requirement of it that each change serves.

## Changes

| Change | Requirements | Serves |
|---|---|---|
| Relative Compose paths, `driver_opts.device` included, resolve against the folder of the first Compose file; only extended content uses its own folder. Version 3 named the folder of the declaring file, which Compose does not use | new LC-379; LC-332 | TR-015, TR-017 |
| Short volume syntax that Compose reads differently from the plain split is `unsupported_definition`, a `:` inside `$${...}` included | new LC-380 | TR-017, TR-020 |
| A carriage return without a line feed in a line comment is refused | new LC-381 | TR-010, TR-020 |
| Before every delegated `up` the whole `configuration` of a `read-configuration` without override, and the workspace folder and mount, must equal what aibox reads from the files | new LC-382; LC-010, LC-330, LC-361, LC-362 | TR-013, TR-017, TR-030 |
| The object keys `__proto__`, `constructor` and `prototype` are refused | new LC-388 | TR-010, TR-020 |
| Values that the pinned CLI writes into generated Compose files and arguments have a closed permitted form | new LC-389 | TR-012, TR-013, TR-017 |
| The user of the base image, which the pinned CLI writes into the generated build file of a Compose definition with a Feature, is determined and checked before `build` and `up`; aibox may `pull` the image for it | new LC-390; LC-103 | TR-012, TR-013 |
| The refusal of a value names a variable that is not passed on, and the documentation lists those that are; the example of an approved credential file uses `HOME` | LC-389, LC-301 | TR-012, TR-013 |
| A top-level `version` of a Compose file is an ordinary key; version 3 refused it as unknown, and many files hold it | LC-333 | TR-012 |
| Correction before publication (2026-12-23): the pinned CLI reads the Dockerfile line by line, so a line of a heredoc or of a continued instruction could be the user that it writes; where its reading and that of Docker differ, or cannot certainly be told to be the same, aibox refuses and names the line. Review of the first correction: characters that only one side reads as a space or line end, names of Object.prototype and of the platform arguments, USER lines that the CLI counts as definitions, the last FROM line, and where an ARG counts | LC-390 | TR-012, TR-013 |
| Correction before publication (2026-12-23): values that the CLI writes unquoted and that a project can influence have forms that name the permitted characters: the label of the base stage of every Compose build, the comment of the copied `version` line (which could end a line for compose-go), the image of the primary service and the bind paths of a Compose definition | LC-389 | TR-012, TR-013, TR-017 |
| Correction before publication (2026-12-23): the CLI parses the output of `compose config`, where a value that ends in U+2028 or U+2029 swallows the next line; no input of that output holds a line end other than LF. A target, image or user that begins like a date is refused, because the CLI reads it as a date | LC-389 | TR-012, TR-013, TR-017 |
| Correction before publication (2026-12-23): the rule against links below the root was passed by another spelling of the root or a link to it; it holds below every folder that is the same file as the root | LC-072 | TR-015 |
| Correction before publication (2026-12-24): the order of precedence of Dockerfile variables was not that of the engine; a variable has a value only where all its definitions agree and it is visible, engine-set names and ONBUILD triggers are undetermined | LC-390 | TR-012, TR-013 |
| A `device` that Compose does not resolve is refused where it is relative | LC-379 | TR-015 |
| Short Feature names that the pinned CLI maps to a registry name are read with the same mapping in the lockfile rules | LC-362, LC-385 | TR-013 |
| The need for a confirmation or for `allowHostHooks` is decided again under the lock; a confirmation counts only for the summary that was written; the refusal names what changed and the command to go on | new LC-383; LC-103 | TR-004, TR-019, TR-030 |
| The hook command is shown complete, at most 16 KiB; values from outside are escaped | new LC-384 | TR-030, TR-052 |
| `resolved` of a lockfile entry, and each registry Feature in `featureSets` | new LC-385 | TR-013 |
| `frozenLockfile` false over MCP is `not_authorized` | new LC-386 | TR-004, TR-013 |
| `runServices` holds only declared services; no argument value starts with `-` | new LC-387 | TR-020, TR-042 |
| A member's volume whose driver options bind the root is a writer | LC-370 | TR-018, TR-026 |
| A loose member of a Compose project that a record proves is an existing environment | LC-368 | TR-019 |
| The check after `up` also runs after a failed, cancelled or timed-out `up`, on every member of the listing | LC-364 | TR-014 |
| A `rebuild` that writes the lockfile ends `partial`; `build --no-frozen-lockfile` first is the way round | LC-375 | TR-027 |
| When the project is listed before the lock | LC-376 | TR-018 |

## Requirements

New: LC-379, LC-380, LC-381, LC-382, LC-383, LC-384, LC-385, LC-386, LC-387, LC-388, LC-389, LC-390. Changed: LC-010, LC-031, LC-103, LC-301, LC-330, LC-332, LC-333, LC-361, LC-362, LC-364, LC-368, LC-370, LC-375, LC-376. Retired: none.

## Deviation from credential-transfer@v3

`modes.file-bind.syntax` of `credential-transfer@v3` lists the mount object with `readOnly: true` "where the pinned CLI accepts it", and its `access` rule reports such a mount as `read_only`. The pinned CLI 0.89.0 drops the member and the mount is writable. LC-389 refuses the form for `build`, `up` and `rebuild`. The string form with `readonly`, and for Compose `volumes` with `:ro` or `secrets` in the Compose file, stay valid. No requirement of `credential-transfer@v3` changes; its next version corrects the two statements.

## Parity with operator-interface@v6

No new version of `operator-interface` is needed. LC-386 is a case of `parity.adapterOnly` of v6 (`the CLI invocation as approval (LC-082): grants apply to MCP only`): over MCP the caller is not the operator, so the invocation approves nothing there, and no grant can allow `frozenLockfile` false. The same request is refused over MCP and runs in the CLI. No parity case of v6 uses `frozenLockfile` false.

## Journeys

No journey is new. Steps are added to J-LC-44, J-LC-45, J-LC-47, J-LC-48, J-LC-49, J-LC-50 and J-LC-54.

## Files

At the freeze, outside this directory: `scripts/verify-v1-21.sh` checks the freeze lists and tags of v3 and v4.

Outside this directory: `scripts/spec` (`spec_paths.py`, `paths.mjs`, `validate-contracts.py`, `check-lifecycle-docs.mjs`, `operator_interface_checks.py`) and `roadmap.yaml` (specifications of V1-21).

`FREEZE.sha256` lists the files of this version; that of v3 is not copied.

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
| `fixtures/cli-answers/legacy-members.json` | new: recorded input and answer |
| `fixtures/cli-answers/proto-key.json` | new: recorded input and answer |
| `fixtures/cli-generated/compose-override.json` | new: Compose override and build files that `up` of the pinned CLI generated, the build file with the user of an image among them |
| `fixtures/cli-generated/image-user.json` | new: users that the pinned CLI wrote for Dockerfiles, with build arguments, targets and images |
| `fixtures/cli-answers/native-existing.json` | new: recorded input and answer |
| `fixtures/cli-answers/native.json` | new: recorded input and answer |
| `fixtures/scenarios/s03-up-create.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s09-up-exit0-no-container.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s10-rebuild-preflight-failure.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s11-cancel-during-up.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s13-cancel-before-effect.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s14-timeout-before-effect.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s24-up-metadata-refused.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s25-up-forbidden-runtime.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s30-rebuild-paused.json` | the call of `readConfigurationOfExisting` before the full one |
| `fixtures/scenarios/s31-up-start-stopped.json` | new: the start of a stopped container |
| `fixtures/results/r50-up-start-stopped.json` | new: its result |
| `journeys.md` | steps listed above |
| `interfaces.json` | `relativeBind`, `shortVolume`, `buildSources`, `textParsing`, `argumentValues`, `metadata`, `readConfigurationOutput`, `approval`, `hostHook`, `textRules`, `failures`, `sequences`, `record`, `mcp`, `messageValues`, `delegation` (the vector `readConfigurationOfExisting`), `compose`, `lockfile`, `writtenValues` (with `imageUser`), `logging` (`pull`), fakes |
| `overview.md` | version 4 |
| `schemas/attack-cases.schema.json` | `$id`, title; members `configuration`, `workspace` and `toolArguments`; `written-cap-add` and `written-security-opt` have no twin |
| `schemas/engine-states.schema.json` | `$id`, title; member names, `rootBind`, volumes, `composeProject`; faults and changes of `up`, `inspect` and `build`; `exit_sidecar`; `baseImage`; `recorded` |
| `schemas/fake-scenario.schema.json` | `$id`; `readConfiguration.configuration` |
| `schemas/host-evidence.schema.json` | `$id`, title, version constant |
| `schemas/operation-record.schema.json` | `$id`, title, `$ref` of the result |
| `schemas/operation-request.schema.json` | `$id`, title |
| `schemas/operation-result.schema.json` | `$id`, title, description |
| `schemas/operator-policy.schema.json` | `$id`, title |
| `fixtures/INDEX.json` | version in the description; the new files; `cliAnswers` |
| `fixtures/attacks.json` | new cases with harmless twins |
| `fixtures/engine-states.json` | their engine states |
| `fixtures/definitions/expected.json` | `credential-file-bind` is refused; new rows `credential-file-bind-unset` and `credential-file-bind-home` |
| `fixtures/definitions/credential-file-bind/.devcontainer/devcontainer.json` | comment |
| `fixtures/definitions/credential-file-bind-home/.devcontainer/devcontainer.json` | new: the source is below `HOME` |
| `fixtures/evidence/host-evidence.example.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.canary-found.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.leftover.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.prune-called.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.wrong-arch.json` | version constant |
