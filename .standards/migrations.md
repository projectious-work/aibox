# Migrations standard

## Purpose and scope

This standard collects the one-time migrations a repository performs when it
adopts a revision of the company standards, and the legacy states those
migrations leave behind. Each section names the standard it serves. A
repository that has completed a migration skips its section. A rule here MAY
be retired at a later major version once no supported repository needs it.

## Branch model: from version lines

Serves the [Git branching and release standard](git-branching-and-releases.md).

**MIG-001** The Git standard replaces the earlier promotion model
(`vX.x-dev`, `vX.x-pre-release`, `vX.x-release`, `vX.x-maintenance`,
`phase/*`). Each repository migrates once:

1. Inventory every non-`main` branch and its unique commits.
2. For each released older major, the owner decides: freeze it as `lts/vN`
   from its last release tag, or retire it after merging anything unique into
   `main`.
3. If a newer major line has diverged from `main`, first preserve the current
   `main` (as `lts/vN` or a tag), then make `main` point at the newer line
   with its history intact, so existing prerelease tags stay reachable. This
   is the only permitted non-squash change of `main` and needs explicit owner
   approval.
4. Delete the old version-line branches once nothing unique remains. Rename
   topic branches that use other prefixes to the prefixes of `GIT-003` to
   `GIT-009`, or merge and delete them.

## Specifications: from `spec/` to `docs/specs/`

Serves the
[specification layout and lifecycle standard](specification-layout-and-lifecycle.md).

**MIG-002** A repository with specifications under `spec/` moves them once:

1. On a `chore/` branch, run `mkdir -p docs && git mv spec docs/specs` and
   change nothing else in that commit; update paths in documentation and
   agent instructions in a second commit on the same branch.
2. Squash-merge with the title `chore: move specifications to docs/specs`.
3. Keep every tag: `spec/<slug>/v<N>` tags, branch names, and `<slug>@v<N>`
   references are unchanged.

`FREEZE.sha256` manifests stay valid, since they list paths relative to the
version directory (`SPL-032`).

**MIG-003** The tag comparison of `SPL-042` compares the content of the
version directory, wherever the tag stored it (`spec/<slug>/v<N>/` for tags
made before the migration). With `--base`, moving a version directory from
`spec/` to `docs/specs/` with identical content is neither a change nor a
deletion.

**MIG-004** A version frozen before its repository adopted the v3.0.0
layout rules stays valid without `kind`, `basis`, and the security and data
section; it reads as a `feature` with an empty `basis`. Every new version,
including the next version of such a slug, meets all rules of the layout
standard.

## Roadmap and development notes

Serves the
[product roadmap and development evidence standard](product-roadmap-and-development-evidence.md).

**MIG-005** Schema status enums, evidence conditions, validators, and
renderers MUST support `done` and `released` together. During migration,
validators MAY read the former status `shipped` as `released`; afterwards
they reject it.

**MIG-006** Adoption MUST NOT bulk-promote existing items: reconcile each
status against implementation and release evidence.

**MIG-007** A repository with development notes in a root `dev-notes/`
directory moves them with `mkdir -p docs && git mv dev-notes docs/dev-notes`
in one `chore/` pull request and updates every `devNote` path in the same
change.

## Former rule IDs

Before v3.0.0 these rules lived in the standards they serve. They were
moved, not retired; the intent of each rule is unchanged.

| Former ID | Rule ID |
|---|---|
| GIT-072 | MIG-001 |
| SPL-045 | MIG-002 |
| SPL-043 | MIG-003 |
| SPL-044 | MIG-004 |
| RMP-043 | MIG-005 |
| RMP-044 | MIG-006 |
| RMP-045 | MIG-007 |

## Agent briefing

> One-time migrations to the current standards. Version lines become `main`
> plus `lts/*` (`MIG-001`); `spec/` moves to `docs/specs/` in a commit with
> nothing else (`MIG-002`); `dev-notes/` moves to `docs/dev-notes/`
> (`MIG-007`). Legacy frozen specifications stay valid as `feature`
> (`MIG-004`). Never bulk-promote roadmap items on adoption (`MIG-006`).
