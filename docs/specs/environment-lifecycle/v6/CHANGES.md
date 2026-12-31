# environment-lifecycle@v6: changes from v5

Version 6 corrects one rule of version 5 and is otherwise a complete copy of it.
No wire format, error code or policy member is new.

## Changes

| Change | Requirements | Serves |
|---|---|---|
| The name of the `containerFeatures` override file may end in a random UUID | LC-351, `interfaces.json` (`com.docker.compose.project.config_files`) | LC-337, LC-338, LC-350, LC-355, LC-376 |

The pinned Dev Container CLI 0.89.0 names its `build` override file by the time
and its `containerFeatures` file by the time and a random UUID. Compose records
both names in a label. Version 5 allowed digits only, so an implementation true
to it took every sidecar for a shared container and refused `stop`, a second
`up` and `remove` with `ambiguous_environment`. The host run of 2026-12-31 on
linux/amd64 with Docker 29.10.2 showed this. A name with digits only stays
allowed; another suffix is still refused.

## Who has to follow

`internal/lifecycle/compose.go` (`extraConfigFile`) implements this version.

## Files

`FREEZE.sha256` lists the files of this version; that of v5 is not copied.

| File | Change |
|---|---|
| `CHANGES.md` | replaced by this list |
| `SPEC.toml` | version, supersedes, status, header |
| `requirements.md` | LC-351 |
| `interfaces.json` | the pattern of LC-351, the version in the contract name |
| `overview.md` | a section on this version |
| `fixtures/scenarios/s17-compose-two-services.json` | the file name that the pinned CLI writes |
| `fixtures/INDEX.json` | the version in the contract name or `$id` |
| `fixtures/evidence/host-evidence.example.json` | the version in the contract name or `$id` |
| `fixtures/evidence/invalid/host-evidence.canary-found.json` | the version in the contract name or `$id` |
| `fixtures/evidence/invalid/host-evidence.leftover.json` | the version in the contract name or `$id` |
| `fixtures/evidence/invalid/host-evidence.prune-called.json` | the version in the contract name or `$id` |
| `fixtures/evidence/invalid/host-evidence.wrong-arch.json` | the version in the contract name or `$id` |
| `schemas/attack-cases.schema.json` | the version in the contract name or `$id` |
| `schemas/engine-states.schema.json` | the version in the contract name or `$id` |
| `schemas/fake-scenario.schema.json` | the version in the contract name or `$id` |
| `schemas/host-evidence.schema.json` | the version in the contract name or `$id` |
| `schemas/operation-record.schema.json` | the version in the contract name or `$id` |
| `schemas/operation-request.schema.json` | the version in the contract name or `$id` |
| `schemas/operation-result.schema.json` | the version in the contract name or `$id` |
| `schemas/operator-policy.schema.json` | the version in the contract name or `$id` |
