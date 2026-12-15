# operator-interface@v4: changes from v3

Version 4 is the minimal companion of `doctor@v1` and `guidance@v1` (roadmap V1-16). It supersedes v3 (frozen) in full: it is a complete copy, not a delta. Requirement and journey IDs are stable and no requirement is new. Wire-format constants and every error code are unchanged. Status is `draft`; it is frozen together with `doctor@v1` and `guidance@v1`.

Why: OI-006, OI-003 and OI-333 of version 3 forbid the registration of `check_workspace`, `check_environment` and the command `doctor`; `registry.absent`, `notIncluded` and the registry goldens say the same; OI-061, OI-062, `store.shipped` and `store.reserved` fix the guide and template set. The frozen journeys J-OI-02, J-OI-25 and J-OI-26 would turn red the moment doctor is registered, so a declaration of supersession in `doctor@v1` is not enough.

## Changes

| ID | Change | Requirements | Journeys | Files |
|---|---|---|---|---|
| C-1 | `check_workspace` (context local) and `check_environment` (context operator) are operations with the command `doctor`; behaviour, findings and schema are owned by `doctor@v1`. | OI-001, OI-003, OI-004, OI-006 | J-OI-02, J-OI-26 | `requirements.md`, `interfaces.json` (`operations`, `registry`, `tools`, `cli.commands`, `notIncluded`) |
| C-2 | The registry goldens hold the two tools and the resource list of the new catalog. | OI-003, OI-333 | J-OI-02, J-OI-37 | `fixtures/registry/knowledge.json`, `fixtures/registry/local.json`, `fixtures/registry/operator.json` |
| C-3 | The CLI grammar lists `doctor` with `--context local|operator`, `--check`, `--online` and `--expected-input-digest`; help lists it. | OI-211, OI-212 | J-OI-08, J-OI-26 | `interfaces.json` (`cli.commands`), `fixtures/cli/grammar.json` |
| C-4 | `isError` of the two tools follows the outcome and not the exit code; the exit code is derived from the findings (supersession of operation-core@v1 `exitCodes`, first rule). | OI-015 | J-OI-09 | `requirements.md`, `interfaces.json` (`baseline`, `parity.isError`) |
| C-5 | Doctor resolves settings in a diagnostic way (supersession of settings-and-logging@v1 CFG-006 for the command doctor and the two tools; the start of `mcp serve` still follows CFG-006). | OI-011 | J-OI-09 | `interfaces.json` (`baseline`) |
| C-6 | `store.shipped` is the catalog of `guidance@v1` (14 guides, 4 templates) plus the schema `check-result` (seven schemas); `store.reserved` holds `latex`, `previews` (V1-13), `sidebar` (V1-17), `review` (V1-18) and `migration` (V1-20). | OI-061, OI-062, OI-063, OI-067 | J-OI-05, J-OI-07, J-OI-27 | `interfaces.json` (`store`), `requirements.md` |
| C-7 | The retained guide `processkit` is exempt from the section rule. | OI-054 | J-OI-04, J-OI-07 | `requirements.md`, `interfaces.json` (`store.guideSectionExempt`), `journeys.md` (J-OI-07 expected) |
| C-8 | Events `doctor.check` and `doctor.finished`; the operation events apply to the two tools. | OI-250 | J-OI-23 | `interfaces.json` (`logging`) |
| C-9 | Six parity cases for the doctor tools; the parity-case schema accepts the two operations. | OI-011, OI-016 | J-OI-09, J-OI-11 | `fixtures/parity/cases.json`, `schemas/parity-case.schema.json`, `interfaces.json` (`parity.placeholders`) |
| C-10 | The pages and statements: doctor is available; the reserved guides are not. | OI-300, OI-303, OI-321 | J-OI-25 | `requirements.md`, `interfaces.json` (`docs`) |

## Mechanical changes

- Every `$id` and every path of this version names `spec/operator-interface/v4`. Files changed for that reason alone: `schemas/cli-case.schema.json`, `schemas/guide-index.schema.json`, `schemas/host-evidence.schema.json`, `schemas/knowledge-result.schema.json`, `schemas/oi-scenario.schema.json`, `schemas/operation-result.schema.json`, `schemas/product-resource.schema.json`, `schemas/protocol-transcript.schema.json`, `schemas/registry.schema.json`, `schemas/store-source.schema.json`, `schemas/template-index.schema.json`; `schemas/parity-case.schema.json` changes the `$id` and the enum of `operation`.
- `SPEC.toml`, `overview.md`, `journeys.md` (the version in its title; the changes of C-6 and C-7) and `fixtures/INDEX.json` (title only) are changed; `FREEZE.sha256` is absent until the freeze.

## Not changed

Every error code, exit class, request branch, result schema, settings key and policy member; OI-322 and every other requirement not listed above.

## Test impact

| Test or reader | Reads | What changes |
|---|---|---|
| registry tests (J-OI-02, J-OI-37) | `fixtures/registry/*.json` | two tools and the longer resource lists; the spec path moves from v3 to v4 |
| grammar and help tests (J-OI-08, J-OI-26) | `fixtures/cli/grammar.json` | `doctor` is listed in help and accepted; `migrate` is the unknown command of g06; three doctor usage cases |
| parity tests (`cmd/aibox/parity_test.go`) | `fixtures/parity/cases.json` | six cases p39 to p44; the isError rule of OI-015 has the exception for the two tools |
| store and knowledge tests (J-OI-04, J-OI-05, J-OI-07, J-OI-27) | `interfaces.json` `store`, the generated store | 14 guides, 4 templates, 7 schemas; `processkit` is not checked for the six sections |
| `tests/acceptance/v1-09/runner.py` | `journeys.md` | reads v4; no journey is new |
| `scripts/spec/operator_interface_checks.py` | `spec/operator-interface/v4` | runs for v4 as well (`run(root, True)`); the shipped sets, the roadmap and the supersession follow the version of the check |
