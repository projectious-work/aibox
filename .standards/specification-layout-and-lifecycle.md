# Specification layout and lifecycle standard

## Purpose and scope

This standard defines which specifications a product has, where they live,
what one specification version contains, and how it is frozen and changed. It
applies to every projectious.work repository that implements against
specifications. The
[spec-driven development cycle](spec-driven-development-cycle.md) defines how
work proceeds against them.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Specification kinds

| ID | Kind | Contract | `basis` |
|---|---|---|---|
| **SPL-001** | `concept` | The product concept: problem, users, scope, and non-goals. | empty |
| **SPL-002** | `architecture` | The architecture contract. Its structure follows *arc42 Architecture Documentation* and *C4-Diagrams* as the [architecture standard](software-architecture-and-code-design.md#architecture-documentation) defines. | the concept version it implements, or empty when it covers the concept itself (`SPL-005`) |
| **SPL-003** | `feature` | One feature, module, or element of the product: its observable behavior. | the architecture versions it builds on; the concept version only when the repository has no architecture specification |

- **SPL-004** All three kinds are frozen, versioned, self-sufficient
  specifications with the same names, layout, lifecycle, and freeze rules
  (sections below). A slug keeps its kind in every version.
- **SPL-005** Minimum per product: before the first `feature` version
  freezes, the product has a frozen `concept` or `architecture`
  specification. A small product MAY have a single `architecture`
  specification that also covers the concept: its `basis` is empty, and its
  `requirements.md` states problem, users, scope, and non-goals in a
  `## Concept` section. A product with more than one `architecture`
  specification, or whose concept changes while its architecture does not,
  has a separate `concept` specification.
- **SPL-006** A change starts at the highest affected kind. It creates the
  next version there, then a new version of each lower specification it
  affects (concept, then architecture, then feature), each through its own
  `spec/` branch. A version freezes only after every version in its `basis`
  is frozen.
- **SPL-007** A new version cites in `basis` the latest frozen version of each
  specification it builds on. When a basis specification gets a new version,
  the owner of each dependent specification reads its `CHANGES.md`: if
  nothing the dependent specification relies on changed, the dependent
  version stays valid; otherwise it gets a new version.

## What gets a specification

- **SPL-008** Every **feature** gets a `feature` specification. It is the
  feature's contract.
- **SPL-009** A **fix** cites the specification version that already states
  the correct behavior. It adds a new version only when the specification was
  wrong or silent about the case.
- **SPL-010** A **roadmap phase** has no specification of its own. It
  references the specifications of its features (`specs` in `roadmap.yaml`,
  see the [roadmap standard](product-roadmap-and-development-evidence.md)).
- **SPL-011** Concept and architecture are contracts (see
  [Specification kinds](#specification-kinds)). A glossary, user guides, and
  architecture decision records are documentation, not contracts; they live
  under `docs/` as the
  [repository documentation standard](repository-documentation.md#repository-documentation-layout)
  defines, and specifications may cite them.

## Names

| ID | Artefact | Pattern | Example |
|---|---|---|---|
| **SPL-012** | Directory | `docs/specs/<slug>/v<N>/` | `docs/specs/payments-api/v2/` |
| **SPL-013** | Branch | `spec/[<issue>-]<slug>-v<N>` | `spec/123-payments-api-v2` |
| **SPL-014** | Tag | `spec/<slug>/v<N>` | `spec/payments-api/v2` |
| **SPL-015** | Reference | `<slug>@v<N>` | `payments-api@v2` |

- **SPL-016** `<slug>` follows the branch-name rules of the
  [git standard](git-branching-and-releases.md#branch-names), must not end in
  `-v<digits>`, is unique in the repository across all kinds, and never
  changes or is reused.
- **SPL-017** Ticket numbers appear only in branch names and in `SPEC.toml`;
  tickets change, a frozen directory name cannot.
- **SPL-018** `N` starts at 1 and increases by 1. There are no minor or patch
  versions.
- **SPL-019** `docs/specs/` contains one directory per slug, and a slug
  directory contains only its version directories `v1` … `v<N>`. There are no
  month, `current/`, or `archive/` folders; all versions stay side by side.

## Contents of a version

**SPL-020** Every version directory is self-sufficient: reading it together
with the exact versions named in its `basis` gives everything needed to
implement and test it. It never depends on an earlier version of its own slug
or on any other document; documents it cites, such as decision records
(`SPL-027`) or a glossary, give context only.

```text
docs/specs/<slug>/v<N>/
  SPEC.toml         required  slug, kind, version, status, supersedes, basis,
                              roadmap, issues, decisions
  requirements.md   required  normative EARS requirements with stable IDs,
                              including the security and data section
  interfaces.*      required  machine-readable interface catalog (TOML, YAML,
                              or JSON), validated with the specification
  journeys.md       required  acceptance journeys citing requirement IDs
  overview.md       required  non-normative context, rationale, boundaries
  CHANGES.md        N > 1     delta to v<N-1>
  FREEZE.sha256     frozen    hash manifest of every other file
  schemas/          optional  schemas referenced by the interface catalog
  fixtures/         optional  test data and golden output
  examples/         optional  maintained, runnable examples
  diagrams/         optional  diagram sources; rendered images only if needed
  design/           optional  user-facing alternatives and mockups
  artifacts.toml    optional  large binaries by reference
```

**SPL-021** The required files above are required for every kind. Their
content follows the kind: a `concept` catalogs the product's public surfaces
and journeys at user level; an `architecture` catalogs its containers,
module interfaces, and crosscutting rules; a `feature` catalogs what it makes
observable.

`SPEC.toml`:

```toml
slug = "payments-api"
kind = "feature"                 # concept | architecture | feature
version = 2
status = "frozen"                # draft | frozen
supersedes = "payments-api@v1"   # omitted for v1
basis = ["shop-architecture@v3"]
roadmap = ["RM-31"]
issues = ["123"]
decisions = ["ADR-0007"]
```

| ID | Field | Rule |
|---|---|---|
| **SPL-022** | `slug`, `version` | Required; equal to the directory names. |
| **SPL-023** | `kind` | Required; `concept`, `architecture`, or `feature`; the same in every version of the slug. |
| **SPL-024** | `status` | Required; `draft` or `frozen`. |
| **SPL-025** | `supersedes` | `<slug>@v<N-1>` for `N > 1`; omitted for `v1`. |
| **SPL-026** | `basis` | Required list of `<slug>@v<N>` references, which may be empty only where [Specification kinds](#specification-kinds) allows it. A `concept` has an empty list. An `architecture` names at most one `concept`. A `feature` names one or more `architecture` versions, or exactly one `concept` when the repository has no `architecture` specification. Every reference resolves to an existing version of another slug of the required kind; in a frozen version, to a frozen one. A frozen `feature` version whose `basis` names a `concept` stays valid after an `architecture` specification is added; the requirement to name an `architecture` applies to draft versions and to versions frozen after it exists. |
| **SPL-027** | `roadmap`, `issues`, `decisions` | Optional lists of roadmap item IDs, ticket references, and architecture decision records; a decision is cited as `ADR-NNNN`, the number of `docs/adrs/NNNN-<slug>.md`. |

- **SPL-028** **Requirement IDs** (for example `PAY-012`) are unique per slug
  and never reused across versions; a removed requirement keeps its ID
  retired.
- **SPL-029** **Security and data section:** `requirements.md` of every
  version contains a section headed exactly `## Security and data`, with the
  content `SDC-015` requires. The section is never empty; a version that
  handles no secrets or data says so and why.
- **SPL-030** **Interface catalog:** everything the specification makes
  observable, such as operations, artifacts, options and defaults, result
  fields, error codes, supported targets, and the observable check for each
  effect, including absence when something is disabled.
- **SPL-031** **`CHANGES.md`** lists added, changed, and retired requirement
  IDs, every file that differs from `v<N-1>`, and one line of rationale.
  Every file it does not list is byte-identical to the previous version.
- **SPL-032** **`FREEZE.sha256`** uses `sha256sum` format, one line per file
  in the version directory except itself, sorted by path, each path relative
  to the version directory.
- **SPL-033** **Large binaries** (over 1 MB) are never copied into a version.
  They are referenced from `artifacts.toml` with URI, SHA-256, size, and media
  type.
- **SPL-034** Code, test implementations, and evidence ledgers are not part of
  a specification; they live in the repository's source, test, and evidence
  locations.

## Lifecycle

1. **SPL-035** **Draft.** Create `docs/specs/<slug>/v<N>/` with
   `status = "draft"` on branch `spec/[<issue>-]<slug>-v<N>`. A draft is
   edited freely, and only on its `spec/` branch.
2. **SPL-036** **Review.** The specification must be **test-ready**: an
   author who reads only this version and its `basis` versions can derive
   every acceptance test without reading code and without inventing an
   identifier, option, default, result field, error code, or supported
   target, and its security and data section is complete. The review follows
   the
   [spec-driven cycle](spec-driven-development-cycle.md#4-review-the-plan-against-the-complete-baseline);
   on its small-change path, the owner's request replaces the review, but the
   version must still be test-ready.
3. **SPL-037** **Freeze.** After the owner approves the content (`SDD-032`),
   the last commit on the branch sets `status = "frozen"` and adds
   `FREEZE.sha256`. The branch is squash-merged into `main` with the title
   `docs(spec): freeze <slug>@v<N>`, and the squash commit is tagged
   `spec/<slug>/v<N>` by the agent or person who merged it. The frozen
   version is the contract. A freeze is a risky change under the
   [Git standard](git-branching-and-releases.md#approval-and-merge-authority):
   its merge always needs a person's approval (`GIT-058`).
4. **SPL-038** **Change.** A frozen version is never edited or deleted, and
   moved only by the migration of `MIG-002`.
   Every change, including a typo, creates `v<N+1>` as a full copy with its
   `CHANGES.md`, through its own `spec/` branch and the same review and
   freeze. All versions stay in the tree.
5. **SPL-039** **Implement.** Implementation pull requests (`feat/`, `fix/`,
   `chore/`) carry one `Spec: <slug>@v<N>` line per specification, naming a
   frozen version. They never change files under `docs/specs/`, except the
   one-time migration of `MIG-002`.

### Work in flight when a new version freezes

**SPL-040** The integration owner reads `CHANGES.md` for every open branch
that cites the previous version. If no requirement the branch implements
changed, the `Spec:` line moves to the new version without further review.
Otherwise the affected work stops and the
[baseline-change rule](spec-driven-development-cycle.md#7-control-discoveries-and-baseline-changes)
applies. Released work keeps citing the version it was released against.

## Reading rule for agents

**SPL-041** Agents read the latest frozen version of a specification and its
`basis` versions, or the draft they are working on. They read older versions
only to compare, for example with
`git diff --no-index docs/specs/<slug>/v1 docs/specs/<slug>/v2`.

## Validation

**SPL-042** `python3 .standards/standards.py check-specs --base main` (in the
standards repository: `python3 scripts/standards.py check-specs --base main`)
runs locally before every merge, and without `--base` on `main` after tagging.
It fails on:

- a `spec/` directory with specifications at the repository root (migrate it,
  `MIG-002`);
- directory, slug, or version-number violations, entries other than version
  directories in a slug directory, missing required files, or an invalid
  `SPEC.toml`, including `kind` and `basis` violations;
- a `requirements.md` without a non-empty `## Security and data` section;
- a frozen version whose files do not match `FREEZE.sha256`, or whose tag is
  missing or differs from its content (with `--base`, only for versions
  already frozen there, since the tag follows the merge);
- a draft or frozen status that contradicts the presence of `FREEZE.sha256`;
- `CHANGES.md` missing, or not listing exactly the files that differ from the
  previous version;
- an interface catalog that is not `interfaces.toml`, `.yaml`, `.yml`, or
  `.json`;
- with `--base <ref>`: any change to a frozen version, or any deletion of a
  version directory, compared with `<ref>`.

Legacy layouts and the move from `spec/` follow `MIG-002` to `MIG-004`.

## Agent briefing

> Kinds: `concept` → `architecture` → `feature`, linked by `basis` in
> `SPEC.toml`; a change starts at the highest affected kind. Versions live in
> self-sufficient `docs/specs/<slug>/vN/` (`SPEC.toml`, *EARS* requirements
> with `## Security and data`, interface catalog, journeys). Freeze = approval,
> `FREEZE.sha256`, squash merge, tag `spec/<slug>/vN`; frozen versions never
> change, any change is `vN+1`. Read the latest frozen version; cite `Spec: <slug>@vN`.
