# environment-lifecycle@v5: changes from v4

Version 5 is a small version for the macOS pull request before alpha.2. It goes
with `operation-core@v2` and is a complete copy of the frozen
`environment-lifecycle@v4` with what that version and macOS need. No wire format,
error code or policy member is new. V1-21 is published with version 4, whose last
corrections (at 75c110abe) this version holds.

## Changes

| Change | Requirements | Serves |
|---|---|---|
| A launcher script is started by the interpreter that aibox determined, so `#!/usr/bin/env node` is accepted | LC-011 | TR-013 |
| Executables and interpreters are resolved by `operation-core@v2` | LC-013, LC-352 | TR-013 |
| The links to executables and interpreters and the searched folders are protected against mounts | `protectedPaths`, `protectedPathRule` | TR-017 |
| On macOS five system folders are always refused as mount sources, and paths are compared by file identity | new LC-391 | TR-017 |

## Who has to follow

The product implements these with `operation-core@v2` and reads the fixtures of
this version. The behaviour on a Mac is checked by the owner's host run.

## Files

`FREEZE.sha256` lists the files of this version; that of v4 is not copied.

Changed:

| File | Change |
|---|---|
| `CHANGES.md` | replaced by this list |
| `SPEC.toml` | version, supersedes, status, header |
| `requirements.md` | LC-011, LC-013, LC-352, new LC-391 |
| `interfaces.json` | launcher, launcher script, protected paths and their rule, Compose executable |
| `journeys.md` | a step each in J-LC-22 and J-LC-46 |
| `fixtures/INDEX.json` | the new fixture |
| `fixtures/protected/macos-mounts.json` | new: mount sources on macOS |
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
