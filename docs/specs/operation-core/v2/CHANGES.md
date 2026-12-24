# operation-core@v2: changes from v1

Four changes, the first for macOS only, the others on Linux too:

1. OPC-083 accepts, on macOS, a directory that the group `admin` (gid 80) may write, where others may not.
2. The directories and links on the way to a program count like the resolved path: they are examined (OPC-083), every directory now has to have a trusted owner, a followed link too and none may lie in the project (new OPC-086), and the links are protected against mounts (new OPC-087). Version 1 examined the resolved path only, so a container with a mount of the folder of a link could choose what aibox starts on the host.
3. OPC-085 said that the resolver was not wired to a policy. It is.
4. An owner without an account is accepted like root (OPC-089). The interpreter of a script is examined, determined by aibox and started by its path (OPC-097, OPC-098); version manager shims are refused (OPC-099).

## Requirements

Changed: OPC-082, OPC-083, OPC-085. New: OPC-086 to OPC-089, OPC-097 to OPC-099.

## Who has to follow

The wire schemas are those of version 1 apart from `$id`, so aibox keeps embedding the copy of version 1 and `contracts.mjs` keeps generating version 1. No frozen file names version 2: the specifications and the architecture that cite `operation-core@v1` keep doing so for what did not change. The product implements OPC-089 and OPC-097 to OPC-099 (`protected()` and the start of the CLI in `internal/lifecycle`), OPC-083, OPC-086 and OPC-088 (`resolveTools` says only "cannot be used") in `internal/process` and OPC-087 in the protected paths of `internal/lifecycle`. `environment-lifecycle@v5` states these for the lifecycle operations and is frozen and merged with this version.

## Files

| File | Change |
|---|---|
| `requirements.md` | OPC-082, OPC-083, OPC-085 to OPC-089, OPC-097 to OPC-099; precedence names `@v3`; new section Security and data |
| `interfaces.json` | `catalogVersion`, precedence, `executable.writableParent` |
| `journeys.md` | J-OC-07 |
| `overview.md` | version 2, links |
| `fixtures/executable-ancestors.json` | new: accepted and refused cases |
| `schemas/operation-request.schema.json` | `$id` |
| `schemas/operation-result.schema.json` | `$id` |
| `schemas/operation-record.schema.json` | `$id`, `$ref` of the result |
| `schemas/operator-policy.schema.json` | `$id` |
