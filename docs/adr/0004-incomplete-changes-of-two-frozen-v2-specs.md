# 0004. Incomplete CHANGES.md of two frozen v2 specifications

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** the owner, on the integration owner's proposal (2026-12-06)

## Context

`spec/environment-lifecycle/v2` (frozen 2026-12-06, #540, tag
`spec/environment-lifecycle/v2`) and `spec/harness-state/v2` (frozen
2026-12-05, #539, tag `spec/harness-state/v2`) were frozen with a
`CHANGES.md` that does not list every file differing from v1, as
[specification-layout-and-lifecycle](../../.standards/specification-layout-and-lifecycle.md)
requires. `standards.py check-specs --base origin/main` reports 91 errors:
88 in environment-lifecycle@v2 and 3 in harness-state@v2. Most of the
unlisted files are fixtures and schemas whose only change is the version in a
header comment or `$id`. The integration owner did not run `check-specs`
before either freeze.

A frozen version is never edited, so the lists cannot be completed in place.
Cutting v3 of both only for the lists would re-point V1-08 and V1-10 and
invalidate their evidence while their host runs are pending.

## Decision

- Both v2 versions stay frozen and in force as they are. Their contract is
  complete; only the change list is incomplete. Read the file diff against v1
  (`git diff spec/<slug>/v1 spec/<slug>/v2`) for the full delta.
- The next version of each specification lists every file that differs from
  v2 and, once, names this ADR for the v1→v2 files it missed.
- Every freeze runs `python3 -I .standards/standards.py check-specs --base
  origin/main` on a clean checkout. A new version is frozen only if no error
  names it.

## Consequences

`check-specs` reports these 91 errors on `main` until both v3 versions are
frozen. A check that runs `check-specs` must scope its result to the
specification it verifies (for example `spec/operator-interface/`) until
then.
