# operation-core@v2: changes from v1

One change: OPC-083 accepts, on macOS only, a directory that the group `admin` (gid 80) may write, where others may not and its owner is root or the effective user. It also states what version 1 left to reading: every directory of the resolved path is examined, and the file itself has no exception. Nothing changes on Linux. No requirement is new or retired.

## Requirements

Changed: OPC-083.

## Who has to follow

The wire schemas are those of version 1 apart from `$id`, so aibox keeps embedding the copy of version 1 and `contracts.mjs` keeps generating version 1. No frozen file names version 2: the specifications and the architecture that cite `operation-core@v1` keep doing so for what did not change. The product implements OPC-083 of this version in `internal/process`.

## Files

| File | Change |
|---|---|
| `requirements.md` | OPC-083; precedence names `@v3`; new section Security and data |
| `interfaces.json` | `catalogVersion`, precedence, `executable.writableParent` |
| `journeys.md` | J-OC-07 |
| `overview.md` | version 2 |
| `fixtures/executable-ancestors.json` | new: accepted and refused cases |
| `schemas/operation-request.schema.json` | `$id` |
| `schemas/operation-result.schema.json` | `$id` |
| `schemas/operation-record.schema.json` | `$id`, `$ref` of the result |
| `schemas/operator-policy.schema.json` | `$id` |
