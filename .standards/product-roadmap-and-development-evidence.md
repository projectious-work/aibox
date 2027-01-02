# Product roadmap and development evidence standard

## Purpose and scope

This standard defines how projectious.work software projects record ideas,
express future direction, track work in tickets, and connect completed and released outcomes
to implementation evidence. It applies once a project discusses future work
beyond the current release.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

**RMP-001** The canonical roadmap MUST be machine-readable YAML in
`roadmap.yaml`, or at a documented project-specific path. A rendered website
or Markdown roadmap MAY be generated from it, but MUST NOT become a competing
source of truth.

## Principles

- **RMP-002** Roadmaps communicate outcomes and commitment, not
  implementation inventory.
- **RMP-003** Status is observed state. It is not a substitute for evidence.
- **RMP-004** Dates are optional and appear only when the project will
  maintain them.
- **RMP-005** Stable identifiers survive title, grouping, and sequencing
  changes.
- **RMP-006** Planned behavior is never presented as released documentation.

## Required model

**RMP-007** The roadmap schema MUST be versioned through a top-level
`schemaVersion` field. It MUST support groups (`id`, `title`) containing
ordered items or phases with these fields:

| ID | Field | Requirement |
|---|---|---|
| **RMP-008** | `id` | Stable and unique within the project; never reused. |
| **RMP-009** | `title` | Short, outcome-oriented name. |
| **RMP-010** | `summary` | User or operator outcome, not only a component name. |
| **RMP-011** | `status` | One of `idea`, `planned`, `in_progress`, `done`, `released`, or `cancelled`. |
| **RMP-012** | `kind` | Optional. `feature` (default) or `phase` for an ordered delivery phase. |
| **RMP-013** | `target` | Optional release, milestone, or date. |
| **RMP-014** | `dependencies` | Optional stable IDs whose outcomes are prerequisites. |
| **RMP-015** | `issues` | Optional ticket references in the repository's ticket system. |
| **RMP-016** | `decisions` | Optional governing decision references. |
| **RMP-017** | `specs` | Frozen `<slug>@v<N>` versions defining the item; a phase lists its features' versions. Required before `in_progress`. |
| **RMP-018** | `devNote` | Required when a non-trivial item becomes `done`; retained when released. |
| **RMP-019** | `release` | Required for `released`; the published release tag (`vX.Y.Z`) containing the outcome. |
| **RMP-020** | `rationale` | Required for `cancelled` unless `decisions` gives the reason. |

**RMP-021** Projects MAY extend this model with product-specific fields.
Extensions MUST not redefine the standard fields or statuses.

## Status semantics

- **RMP-022** `idea`: exploratory and non-committal.
- **RMP-023** `planned`: outcome and rough scope agreed, intended and
  sequenced, but implementation has not started.
- **RMP-024** `in_progress`: active implementation has visible ownership and
  evidence.
- **RMP-025** `done`: the item meets its *Definition of Done*, which is:
  agreed scope implemented and merged into `main` (or its `lts/*` line);
  verification passes without unexplained skips; specification, conformance
  matrix (where one exists, it MUST be accepted), and version-appropriate
  documentation agree; development evidence is complete. Items built through
  the spec-driven cycle also meet `SDD-048`. Publication and release-wide
  gates may still be pending.
- **RMP-026** `released`: available in the named published release and
  supported by conformance evidence, documentation, and a development note
  when required.
- **RMP-027** `cancelled`: intentionally not proceeding; rationale or a
  decision reference is present.

**RMP-028** The normal progression is `planned` → `in_progress` → `done` →
`released`. Merging code alone is insufficient. Incomplete item-level
acceptance remains `in_progress`; a pending release alone does not.

**RMP-029** Statuses record facts that already hold. `done` is set by a
separate `chore/` pull request after the item's merge commit is verified;
`released` (with `release: vX.Y.Z`) is set by a separate `chore/` pull
request after publication and post-publication verification. A prerelease
does not make an item `released`.

**RMP-030** Changing an item to `released` additionally requires the
applicable release gates, publication, and release evidence. Several
dependent items MAY become `done` before a shared release gate and become
`released` together in one named release. An internal foundation MAY remain
`done` when no separate release claim applies.

**RMP-031** Implementation dependencies MAY be satisfied by `done` or
`released` outcomes. A dependency requiring released availability MUST
explicitly require `released` in the consuming item's acceptance criteria or
a documented schema extension. `target` expresses intent and MUST NOT
substitute for actual release evidence.

**RMP-032** Public roadmaps MUST distinguish completion from availability.
Display unreleased `done` outcomes as **Done — awaiting release**;
internal-only foundations MAY use **Done — internal foundation** when that
scope is explicit. Neither label grants a released support claim. Reopen an
item as `in_progress` if its completion evidence no longer supports the
agreed scope.

### Relationship to the spec-driven development cycle

**RMP-033** Projects that follow the [spec-driven development
cycle](spec-driven-development-cycle.md) map its events to statuses:

| Cycle event | Roadmap status |
|---|---|
| Specification versions frozen and plan approved | `planned` (if it was `idea`) |
| Implementation waves start | `in_progress` |
| Pull request merged | unchanged; stays `in_progress` |
| Phase evidence complete | `done` |
| Published with release evidence | `released` |

## Tickets

- **RMP-034** Each repository names its ticket system in `tickets.system` of
  `standards.toml` (default: GitHub Issues), with `tickets.url` where the
  system is not implied by the repository. The system is exchangeable;
  standards and agent instructions say "the ticket system" and never depend
  on one product.
- **RMP-035** Tasks, defects, and follow-up work belong in the ticket system.
  Roadmap items link to their tickets through `issues`; branch names and
  `SPEC.toml` carry ticket numbers as the
  [Git](git-branching-and-releases.md#branch-names) and
  [layout](specification-layout-and-lifecycle.md#names) standards define.

## Development notes

- **RMP-036** Non-trivial roadmap items, material architectural changes,
  migrations, and major release efforts maintain a development note. A
  roadmap item is non-trivial when it changes user-visible behavior, a
  public contract, or persisted data, or spans more than one pull request. A small
  fix MAY omit it when its pull request states why no development-note impact
  exists.
- **RMP-037** Development notes live in `docs/dev-notes/`, one file per
  effort: `docs/dev-notes/<roadmap-id>-<slug>.md` for a roadmap item (for
  example `docs/dev-notes/RM-12-guided-first-upload.md`), and
  `docs/dev-notes/<YYYY-MM-DD>-<slug>.md`, dated when the work started, for
  work without a roadmap item. `<slug>` follows the
  [branch-name slug rules](git-branching-and-releases.md#branch-names).
- **RMP-038** The note grows by dated entries headed
  `## YYYY-MM-DD <topic>`, newest last. An earlier entry is not rewritten; a
  correction is a new entry that names the one it corrects.
- **RMP-039** Across its entries, the note records:
  - roadmap item, scope, status, and intended reader;
  - implemented behavior and important boundaries;
  - decisions, alternatives, and deviations;
  - tests and manual validation, including known gaps;
  - security, compatibility, migration, and operational consequences;
  - documentation and examples changed; and
  - unresolved follow-up work linked to owned tickets.
- **RMP-040** Development notes explain why and what was proven. They do not
  narrate commits or replace stable user documentation.

## Ideas

Ideas are proposals nobody has agreed to pursue yet. They are recorded so
they are not lost, and kept out of the roadmap until someone decides on them.
The chain is: idea → roadmap item → specifications (`concept`, then
`architecture`, then `feature` or fix, see the
[spec-driven development cycle](spec-driven-development-cycle.md)).

- **RMP-047** Ideas live in `docs/ideas/`, one file per idea, named
  `docs/ideas/<YYYY-MM-DD>-<slug>.md`, dated when the idea was recorded.
  `<slug>` follows the
  [branch-name slug rules](git-branching-and-releases.md#branch-names).
  Anyone, person or agent, may add an idea without approval, ticket, or
  specification. Chat, ticket comments, and agent memory are not the record.
- **RMP-048** An idea file starts with YAML front matter and has three
  sections:

  | Field | Requirement |
  |---|---|
  | `title` | Short, outcome-oriented name. |
  | `status` | One of `open`, `adopted`, `declined`, or `superseded`. |
  | `recorded` | Date the idea was recorded (`YYYY-MM-DD`). |
  | `source` | Who or what raised it: a role, a ticket, a review, or a session. Never a private contact detail. |
  | `roadmap` | Required for `adopted`: the roadmap item ID (`RMP-008`). |
  | `rationale` | Required for `declined`: why it is not pursued. |
  | `supersededBy` | Required for `superseded`: the file name of the idea that replaces it. |

  The sections are `## Problem or opportunity`, `## Proposal`, and
  `## Open questions`.
- **RMP-049** An idea stays `open` until the owner decides on it. Adopting it
  creates a roadmap item (status `idea` or `planned`) and records its ID in
  `roadmap`; from then on the roadmap item and its specifications are the
  source, and only the idea's front matter changes. Declining or superseding
  it records the reason. Idea files are never deleted or renamed, so the
  history of what was considered stays visible.
- **RMP-050** Work never starts from an idea directly: implementation needs
  an adopted roadmap item and its specifications. An agent that meets an idea
  outside the scope of its current task records it under `RMP-047` and does
  not widen the change.
- **RMP-051** Projects SHOULD validate ideas: file names, required fields,
  statuses, fields required by the status, and that each `roadmap` ID exists
  in the roadmap.

## Records and where they live

**RMP-046** Development records live where this table says, unless the rule
that owns the record names another place. A repository that keeps one
elsewhere names the location in `AGENTS.md`.

| Record | Location | Content rule |
|---|---|---|
| Cycle record and review designations | The development note of the roadmap item | `SDD-028`, `SDD-050` |
| First phase under the spec-driven cycle | A dated entry in that phase's development note | `SDD-001` |
| Usage of a delegated batch | The development note of the work; without one, the pull request | `BUD-020` |
| Mikado graph | The pull request or the development note | `REF-008` |
| Applicable verification checks | `CONTRIBUTING.md`; without one, `AGENTS.md` | `VER-001` |
| Threat model | The `## Security and data` section of the `architecture` specification, or of the `feature` specification that adds the surface | `SEC-002`, `SDC-015` |
| Flag registry | `flags.toml` in the repository root | `ARC-039` |
| Choice of models per task type | `models.toml` in the repository root, drawn to `docs/models/` | `MRT-001`, `MRT-014` |
| Agent inventory | `.agents/inventory.toml`, or the file `AGENTS.md` names | `ABL-013`, `ABL-014` |
| Agent review session result | The agent's inventory entry and the change it proposes | `ABL-041` |
| Interrupted work | `.agents/handover.md` on the work branch | `AUS-021` |
| Ideas not yet decided | `docs/ideas/<YYYY-MM-DD>-<slug>.md` | `RMP-047` to `RMP-049` |

## Validation

**RMP-041** Projects MUST validate roadmap YAML against the declared schema.
Validation MUST reject duplicate IDs, unknown statuses, missing done or
released evidence (including `released` without `release` and non-trivial
`done` or `released` without `devNote`), broken internal references such as
unknown `dependencies`, and references to absent development notes.

**RMP-042** Generated roadmap pages MUST be reproducible locally and checked
for drift.

## Appendix: `roadmap.yaml` example (informative)

```yaml
schemaVersion: 1
groups:
  - id: onboarding
    title: First-run experience
    items:
      - id: RM-12
        title: Guided first upload
        summary: New users upload and classify their first document without help.
        status: released
        release: v2.4.0
        issues: [PROJ-101]
        specs: [guided-first-upload@v1]
        devNote: docs/dev-notes/RM-12-guided-first-upload.md
      - id: RM-13
        title: Bulk import
        summary: Users import a whole folder in one step.
        status: in_progress
        specs: [bulk-import@v1]
        dependencies: [RM-12]
        target: 2.6.0
      - id: RM-20
        title: Offline mode
        summary: Users keep working without a connection.
        status: idea
```

## Retired rules

- RMP-043: retired in v5.0.0; it was `MIG-005` since v3.0.0
- RMP-044: retired in v5.0.0; it was `MIG-006` since v3.0.0
- RMP-045: retired in v5.0.0; it was `MIG-007` since v3.0.0
- MIG-005: retired in v5.0.0; the schema and `RMP-041` define the statuses
- MIG-006: retired in v5.0.0; the migration of roadmap items is complete
- MIG-007: retired in v5.0.0; the migration from `dev-notes/` is complete

## Agent briefing

> `roadmap.yaml` is the only roadmap source; validate and check drift. Status
> is observed state. `done` needs scope, tests, docs, and a
> dev note if non-trivial; `released` needs a `release`. Tasks go to the ticket
> system. Dev notes: `docs/dev-notes/<roadmap-id>-<slug>.md`, dated entries.
> Ideas: `docs/ideas/<YYYY-MM-DD>-<slug>.md`; adopt into the roadmap before any
> spec; record out-of-scope ideas instead of widening the change.
