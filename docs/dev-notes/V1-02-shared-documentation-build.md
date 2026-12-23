# V1-02 — shared documentation build

- **Roadmap item:** [V1-02](../../roadmap.yaml), shared Hugo foundation.
- **Scope and status:** Merged documentation infrastructure with independent
  conformance and release acceptance pending; roadmap status is `in_progress`.
- **Reader:** documentation maintainers, release operators and reviewers.

## 2026-09-28 Behavior, decisions and boundaries

PR [#464](https://github.com/projectious-work/aibox/pull/464) moved the v1
preview to the pinned `brand-theme-hugo-vanilla` Hugo module. PR
[#465](https://github.com/projectious-work/aibox/pull/465) aligned v0 release
navigation. Both lines pin theme v0.3.4. The v0 root remains the current
product documentation; v1 is visibly a preview. Old Docsy source is retained
only as excluded migration history rather than forming a second live theme.

The accepted specification chose one shared build shell over maintaining
Docsy and the brand theme in parallel. V1-02 does not publish alpha/beta
snapshots; that is V1-19, with exact candidate and release checks. A local
build is not proof that published pages match a release artifact.

## 2026-09-28 Validation and consequences

[Documentation foundation evidence](../../evidence/v1/docs-foundation-evidence.md)
records the merge commits and local builds. On 2026-09-27, Hugo Extended
v0.165.0 built v1 (31 pages, 142 static files) and v0 (185 pages, 138 static
files). Candidate-specific alpha/beta archival and deployment checks remain
V1-19 work; local builds do not claim those gates passed.

Operational consequence: both lines require the pinned Go/Hugo/Node module
toolchain for local builds. No v1 CLI feature is implied by the preview site.
Documentation changed: the active [v1 site README](../../docs-site/README.md),
[documentation contract](../product/v1/15-documentation.md), navigation and
historical Docsy instructions. Follow-up publication and accessibility
verification remain owned by V1-19.

## 2026-12-23 Theme v0.4.0 and acceptance

`lts/v0` moved to theme v0.4.0 with PR
[#579](https://github.com/projectious-work/aibox/pull/579); `main` now pins the
same version. With v0.4.0 the v1 build stopped: the theme partial
`timeline.html` takes `.items | default .`, so an empty list (v1 has no release
page) falls back to the whole argument dictionary. The site overrides that
partial with one changed line in `docs-site/layouts/partials/timeline.html`; no
release page was invented. To report upstream: the partial should test whether
`items` is set, not whether it is non-empty.

`scripts/verify-v1-19.sh` now fails when the theme versions of the two lines
differ.

Accepted on this date from the
[conformance review](../../evidence/v1/V1-01-V1-02-conformance-review.md) and
the [theme check](../../evidence/v1/V1-02-acceptance.md): `done`, implementation
commit `1904e9574cd44a87c9a85535690eff8b82897c7b` (PR #464). The v0 half is PR
[#465](https://github.com/projectious-work/aibox/pull/465)
(`36a9f4496b5383c231187b030855213d5da6f943`).

- `docs-matrix@v1` is accepted as the specification of V1-02 by the integration
  owner under the owner's delegated approval of 2026-12-04. The owner may veto.
- **Open:** host journey J-DM-30 (browser), which `docs-matrix@v1` asks for
  after a theme bump, goes to the combined host session.
