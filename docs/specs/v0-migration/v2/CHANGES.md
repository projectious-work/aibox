# v0-migration@v2: changes from v1

MG-043 copies the Template `minimal` of native-starters byte for byte. That Template moves from the Debian snapshot
`20261028T000000Z` to `20261230T000000Z`, because the old snapshot lacks the vim update that the Feature
`workspace/preview` pins (`2:9.1.1230-2+deb13u2`), so the Feature did not install on the starters. The package
versions that the starter names, and their SHA-256, are the same in both snapshots for amd64 and arm64.

| Change | Requirements |
|---|---|
| The goldens hold the Dockerfile of the new Template and the digests, plan IDs and tree hashes that follow from it | MG-043, MG-011, MG-012 |
| `contract` of the plan is `v0-migration@v2`, so every plan digest and plan ID differs from version 1 | MG-011, MG-012 |

No requirement, journey, catalogue row, finding, error or format changes. A plan of version 1 cannot be applied by an
executable of version 2: preview again. No release of aibox v1 wrote a plan of version 1.

Frozen specifications that name `v0-migration@v1` (`operator-interface`, `guidance`) keep that text; what they adopt from it is
unchanged in version 2.

## Files that differ from v1

- `CHANGES.md`: new
- `SPEC.toml`: version, predecessor, state
- `fixtures/interrupts.json`: regenerated golden
- `fixtures/outputs/c01-minimal/.devcontainer/Dockerfile`: regenerated golden
- `fixtures/outputs/c23-root-user-and-layers/.devcontainer/Dockerfile`: regenerated golden
- `fixtures/plans/c01-minimal.plan.json`: regenerated golden
- `fixtures/plans/c02-full.plan.json`: regenerated golden
- `fixtures/plans/c23-root-user-and-layers.plan.json`: regenerated golden
- `fixtures/plans/c31-real-init-rich.plan.json`: regenerated golden
- `fixtures/results/preview-refused.json`: regenerated golden
- `fixtures/results/preview-succeeded.json`: regenerated golden
- `fixtures/results/summary.json`: regenerated golden
- `fixtures/scenarios.json`: regenerated golden
- `interfaces.json`: the version name
- `overview.md`: the version name, the approval, the note on version 2
- `requirements.md`: the version name
- `schemas/case.schema.json`: the version name in `$id` and title
- `schemas/decisions.schema.json`: the version name in `$id` and title
- `schemas/host-evidence.schema.json`: the version name in `$id` and title
- `schemas/interrupts.schema.json`: the version name in `$id` and title
- `schemas/journal.schema.json`: the version name in `$id` and title
- `schemas/plan.schema.json`: the version name in `$id` and title; the constant `contract`
- `schemas/v0-mapping.schema.json`: the version name in `$id` and title

Every other file is byte-identical to version 1. `FREEZE.sha256` lists all files of this version except itself.
