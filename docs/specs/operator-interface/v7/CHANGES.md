# operator-interface@v7: changes from v6

Version 7 is `operator-interface@v6` plus the command of `target-handover@v1`, for roadmap phase V1-24. It supersedes v6
in full. Requirement and journey IDs are stable; none is new or retired.

## Changes

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | `cli.commands` has `target verify DIRECTORY --target-policy FILE`; `--` may end the options before its operand; its time limit is that of the class read. | OI-211 changed | J-OI-08 |
| C-2 | `cliOnlyOperations` is new: an operation with a command and no MCP tool. `operations`, the registries and the parity cases stay as they were. The rule A4, the context `local` and the relation to `architecture@v1` say so. | OI-001, OI-009 changed | J-OI-03 |
| C-3 | Version, precedence (the next version corrects a defect), `$id` and paths name version 7. | none | J-OI-01 |
| C-4 | `logging.reused` names the events of `verify_target`. | none | none |
| C-5 | The redaction leaves `data` of `verify_target` in JSON and YAML as it is, because that operation refuses secret shapes itself. | OI-250 changed | none |

## Files that differ from v6

- `SPEC.toml`, `CHANGES.md`, `overview.md`, `requirements.md`, `interfaces.json`, `journeys.md`.
- `fixtures/cli/grammar.json` (g03 names the command; g43 to g50 are new), `fixtures/INDEX.json` (the version it names).
- `$id` only (and the version in a title or description where one names it):
  `schemas/cli-case.schema.json`,
  `schemas/guide-index.schema.json`,
  `schemas/host-evidence.schema.json`,
  `schemas/inspect-result.schema.json`,
  `schemas/knowledge-result.schema.json`,
  `schemas/oi-scenario.schema.json`,
  `schemas/operation-result.schema.json`,
  `schemas/parity-case.schema.json`,
  `schemas/product-resource.schema.json`,
  `schemas/protocol-transcript.schema.json`,
  `schemas/registry.schema.json`,
  `schemas/store-source.schema.json`,
  `schemas/template-index.schema.json`.

`FREEZE.sha256` of v6 is not copied. Every other file is byte-identical to v6.

## Test impact

`cmd/aibox/grammar_test.go` moves to the grammar of this version with the implementation. The shipped schema resources of
`store.shipped` change their path and `$id`, so the generated store has to be built again. `OPERATOR_INTERFACE_V7` is new
in `scripts/spec/spec_paths.py`; `validate-contracts.py` runs the checks for v2 to v7.

## Rationale

OI-211 and OI-212 allow only the commands of `cli.commands`. The owner agreed on 2026-12-25 that aibox v1.0 reads a target
handover of ainfra.
