# operator-interface@v6: changes from v5

Version 6 is `operator-interface@v5` plus the changes that `trust-boundary@v1`
lists under `operator-interface@v6`, for roadmap phase V1-21. It supersedes v5
in full. It is a draft. Requirement and journey IDs are stable; none is new or
retired.

## Changes

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | Host hooks run after the approval of TR-030; `allowHostHooks` true in a grant approves them over MCP; no snapshot is delivered. `notIncluded`, `authorization.defaultOff` and `baseline.relation` follow. | OI-040 changed | J-OI-26 |
| C-2 | The context `local` is not a security boundary on a host; the boundary is where the process runs. The texts "until V1-21" are replaced. | OI-035 changed | none |
| C-3 | Composition: every current reference to `environment-lifecycle@v2` names version 3, and `credential-transfer@v2` names version 3. The rows that cite them change in that name only. | OI-007, OI-012, OI-015, OI-032, OI-033, OI-034, OI-041 and others that name the lifecycle specification | those that name it |
| C-4 | The result schema in force for `inspect_workspace` is `schemas/inspect-result.schema.json`: that of `harness-state@v2` with the `credentialDelivery` entries of `credential-transfer@v3`. | OI-035 | J-OI-01 |
| C-6 | `readLogs.entry.order` gets a first step (`textRules.readLogs` of `trust-boundary@v1`): a secret that a Cc or Cf character splits is redacted. | OI-108 changed | J-OI-12, J-OI-13 |
| C-7 | `rebuild_environment` has a succeeded parity case, p52, on `lc:s30-rebuild-paused`. | none | J-OI-10 |
| C-5 | Version, `$id` and paths name version 6; `precedence` and `supersedesVersion` name the right versions. | none | J-OI-01 |

## Files that differ from v5

- `SPEC.toml`, `CHANGES.md`, `overview.md`, `requirements.md`,
  `interfaces.json`, `journeys.md`.
- New: `schemas/inspect-result.schema.json`,
  `fixtures/hooks/devcontainer.json`,
  `fixtures/policy/operator-policy.hook-allowed.json`,
  `fixtures/policy/operator-policy.hook-refused.json`,
  `fixtures/results/r18-inspect-v3-entries.json`,
  `fixtures/results/r19-inspect-target-outside-member.json`.
- New: `fixtures/logs/split/aibox.log`.
- `schemas/oi-scenario.schema.json` (`$id` and the version named in its
  description).
- `fixtures/logs/expected.json` (the member `formatSplit`),
  `fixtures/parity/cases.json` (p52).
- `fixtures/INDEX.json` (the new files).
- `$id` only (and the version in a title where one names it):
  `schemas/cli-case.schema.json`, `schemas/guide-index.schema.json`,
  `schemas/host-evidence.schema.json`, `schemas/knowledge-result.schema.json`,
  `schemas/operation-result.schema.json`,
  `schemas/parity-case.schema.json`, `schemas/product-resource.schema.json`,
  `schemas/protocol-transcript.schema.json`, `schemas/registry.schema.json`,
  `schemas/store-source.schema.json`, `schemas/template-index.schema.json`.

`FREEZE.sha256` of v5 is not part of this draft. Every other file is
byte-identical to v5.

## Test impact

The product implements version 5. No constant of `scripts/spec/spec_paths.py`
moves; `OPERATOR_INTERFACE_V6` is new. `validate-contracts.py` runs
`operator_interface_checks` for v2 to v6. Moved to v6, these break until V1-21
is implemented: the J-OI-26 check of a refused hook, the split-secret log fixture, and the output schema of
`inspect_workspace` that the product embeds (that of `harness-state@v2`).

## Rationale

The owner answered on 2026-12-22 that host hooks shall not simply be refused,
and `credential-transfer@v3` reports entries that the schema in force rejected.
