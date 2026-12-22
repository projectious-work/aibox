# credential-transfer@v3: changes from v2

Version 3 is `credential-transfer@v2` plus the changes that `trust-boundary@v1`
lists under `credential-transfer@v3`, for roadmap phase V1-21. It supersedes v2
in full. It is a draft.

## Requirements

- **Added:** none.
- **Changed:** CT-106 (a wrong-typed element of `build.options` or
  `build.cacheFrom` is a `privileged` entry).
- **Retired:** none (CT-055 and CT-056 stay retired).
- The precedence section names version 3, and the section "Security and data"
  is new.

## Interface catalog

- `inspection.scope.members` gains `build.cacheFrom`.
- `otherMembers.buildOptions` is rewritten; `otherMembers.cacheFrom` is new.
- `runArgs.variableFlag`, `runArgs.restart` and `runArgs.networkLongForm` are
  new; `--restart` leaves `runArgs.ignored`; `runArgs.hostNamespace` also covers
  `container:` and `${`; `runArgs.privileged` gains `--volumes-from`,
  `--device-cgroup-rule` and `--use-api-socket`.
- `runArgs.cluster` is new: a joined cluster of short flags such as `-itv/s:/d`
  is `privileged`; a cluster of the boolean letters `d i t P q` only, or one that
  starts with `a` or `c`, keeps its class.
- `otherMembers.buildOptions`: the keys of a `--secret` value are compared in
  lower case and `type=env` is `variable_reference`.
- `wrongTypes.containers` and `wrongTypes.otherElements`.
- `fieldRules.target` names the targets of the new rules.
- `fixtures.classificationGolden`, `catalogVersion`, `supersedes`.

## Schemas

The `target` of a `privileged` entry may also be `runArgs`, `--volumes-from`,
`--device-cgroup-rule`, `--use-api-socket`,
`build.options`, a flag of `build.options` or `cacheFrom`, the last three only with an `input`
below the member. Without this the new entries fail the schema. `$id` and title
name version 3.

## Fixtures

For each changed rule `fixtures/classification` holds a request that gives an
entry and a twin that gives none (the twin of a flag rule may give the ordinary
entry of its own flag). One case of v2 expects another result:
`build-options-non-string` (three entries instead of none). No fixture of v1
or v2 and no definition fixture changes its result through the cluster rule, the
two added flags or the lower-cased keys. In `classification` the entry of the
final `--env` moved to a later pointer because new elements stand before it.

## Files that differ from v2

- `SPEC.toml`
- `CHANGES.md`
- `overview.md`
- `requirements.md`
- `interfaces.json`
- `journeys.md`
- `schemas/credential-delivery.schema.json`
- `schemas/operation-result.schema.json`
- `fixtures/classification/devcontainer.json`
- `fixtures/classification/expected.json`
- `fixtures/classification/wrong-types.json`

`FREEZE.sha256` of v2 is not part of this draft. Every other file is
byte-identical to v2.

## Rationale

v2 gave no entry for most build flags, for `build.cacheFrom`, for a namespace
shared with another container or for a restart policy, and reported a variable
in place of a flag, or `--volumes-from`, as `unrecognized`, which approval can
pass.
