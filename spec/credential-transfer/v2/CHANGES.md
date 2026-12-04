# credential-transfer@v2: changes from v1

Version 2 fixes the contract gaps that the independent verification of V1-07
found. Owner decision of 2026-12-04; nothing else changes. Requirement IDs are
stable; no ID is retired in this version (CT-055 and CT-056 stay retired as in
v1).

## Requirements

- **Added:** CT-105 (mount strings with a repeated key or two aliases of one
  field, a `${...}` span with a comma, a `${` target, a comma in an object-form
  member, a non-string object-form `type`, `source` or `target`, a `${` in
  any mount value other than `source` and `target`, a `volume` source with a
  `${` other than `${devcontainerId}`, or both `readOnly` and `readonly` are
  `unrecognized`, never `ordinary`), CT-106 (wrong-typed scope members),
  CT-107 (record-only `read-configuration` probe).
- **Changed:** CT-070 (the `allowedLocationConditions` of a mode apply),
  CT-090 and CT-093 (the equivalence rule: `data` identical after removing
  `observedAt` and the `output.format` configuration entry, with the same log
  flags on both sides), CT-092 (cites `wrongTypes`).
- **Retired:** none.

## Interface catalog

- `mountGrammar`, `mountRules` 1 and 6, `wrongTypes`, `otherMembers.privileged`
  and `workspaceMount`, `equivalence`.
- `modes.buildkit.allowedLocations` gains `host_process_env`, with
  `allowedLocationConditions` (only for an `env=` secret source, and only for
  the process that runs the build).
- New `evidence.readConfigurationProbe`; `fixtures` entries for `typeProbe` and
  `classificationWrongTypes`.
- `catalogVersion` is `credential-transfer@v2`; `supersedes` is added.
- The result schema is unchanged apart from `$id` and title.

## Files that differ from v1

- `SPEC.toml`, `CHANGES.md` (new), `requirements.md`, `interfaces.json`,
  `journeys.md`, `overview.md`.
- `schemas/credential-delivery.schema.json` and
  `schemas/operation-result.schema.json` (`$id` and title only).
- `fixtures/classification/devcontainer.json` and
  `fixtures/classification/expected.json` (new cases),
  `fixtures/classification/wrong-types.json` (new),
  `fixtures/type-probe/.devcontainer/devcontainer.json` and
  `fixtures/type-probe-mounts/.devcontainer/devcontainer.json` (new).

Every other file is byte-identical to v1.

## Rationale

Docker takes the last value of a repeated mount key and the Dev Container CLI
joins object-form members into one string, so an opaque or repeated span could
hide a host path behind a classification of `ordinary`; a scope member of the
wrong type could request privilege without an entry; the CLI and MCP results
differ by an invocation-layer entry; and `buildkit` with `env=` puts the
canary in the build process's environment by design.
