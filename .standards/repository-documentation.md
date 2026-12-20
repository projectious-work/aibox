# Repository documentation standard

## Purpose and scope

This standard defines the documentation rules for every projectious.work
repository, public or not: where documentation lives, which language it uses,
how it stays true to the code, the changelog, and how text is written. Public
repositories also apply the
[open-source documentation strategy](open-source-documentation-strategy.md),
which owns public presentation: README, documentation site, community files,
release notes, and deployment.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Source of truth

**RDO-001** The repository is the source of truth (*Docs-as-Code*).
Documentation, examples, media, build configuration, and changelog entries
(the source of release notes) live with the code; there is no wiki-only
source. Unlike common Docs-as-Code setups, there is no CI pipeline
(`VER-002`).

**RDO-017** Documentation follows implementation. Every user-visible change
updates its documentation in the same change, and documentation describes
shipped behavior. Development notes explain how the system grew; stable pages
distill the implemented result. `RDO-011` and `RDO-013` define the per-change
checks; `RMP-006` covers planned behavior.

## Repository documentation layout

- **RDO-002** Project documentation lives under `docs/`. Managed project
  documentation has fixed directories with one owning standard each:

  | Directory | Contents | Owning standard |
  |---|---|---|
  | `docs/specs/` | Specifications, `docs/specs/<slug>/v<N>/` | [Specification layout](specification-layout-and-lifecycle.md) |
  | `docs/adrs/` | Architecture decision records, `docs/adrs/NNNN-<slug>.md` | [Architecture](software-architecture-and-code-design.md#architecture-documentation) |
  | `docs/dev-notes/` | Development notes | [Roadmap and development evidence](product-roadmap-and-development-evidence.md#development-notes) |
  | `docs/ideas/` | Ideas not yet decided, `docs/ideas/<YYYY-MM-DD>-<slug>.md` | [Roadmap and development evidence](product-roadmap-and-development-evidence.md#ideas) |

- **RDO-003** Managed directories are excluded from the user documentation
  navigation and search by default. A project that publishes them labels
  them as project records, not user documentation.
- **RDO-004** Everything else under `docs/` is user and contributor
  documentation.
- **RDO-005** Code comments and doc comments follow the
  [architecture standard](software-architecture-and-code-design.md); this
  standard does not restate them.

## Writing language

- **RDO-006** Each repository declares the natural language of its
  human-facing text in `writing.language` of `standards.toml` (a BCP 47
  language tag such as `en`, `de-CH`, `zh-Hant`, or `es-419`; default `en`;
  see the
  [schema](schemas/repository-settings-v1.schema.json)). `writing.surfaces`
  MAY override it per surface: `docs`, `ui`, `comments`, `commits`,
  `pull_requests`.
- **RDO-007** Every text on a surface uses the language that applies to it.
  Commit messages and pull requests follow the
  [Git standard](git-branching-and-releases.md#commit-messages).
- **RDO-008** Code identifiers, configuration keys, and machine-interface
  names are always English, whatever the writing language.

## Documentation and implementation

**RDO-009** A disagreement between code and documentation is corrected or
explicitly tracked; documentation MUST NOT silently redefine a contract to
match accidental behavior.

**RDO-010** Generated CLI, API, schema, configuration, and machine-interface
reference material has a local drift check. Maintained examples are
executable promises and validate against the current implementation or
published schema where practical.

**RDO-011** Every implementation change includes a documentation-impact
assessment. A change with no documentation update states why.

## Changelog

**RDO-012** `CHANGELOG.md` is the curated cumulative history in *Keep a
Changelog* format. Commit history is not a substitute.

**RDO-013** Every user-visible change adds its changelog entry under
`Unreleased` in the same change.

## Writing quality

**RDO-014** Documentation is reviewed with the same seriousness as code.

**RDO-015** Text meets *Plain Language (ISO 24495)*. English prose follows
*Plain English according to Strunk & White*. German text follows *Gutes Deutsch nach Wolf Schneider*.
Procedures, CLI and error messages, and agent instructions follow the writing
rules of *Simplified Technical English (ASD-STE100)*; its controlled
dictionary is not required.

**RDO-016** Documentation, CLI messages, release notes, and commit messages
use the product's Ubiquitous Language of `ARC-011`.

## Former rule IDs

Before v3.0.0 these rules were part of the open-source documentation
strategy. They were moved, not retired; the intent of each rule is unchanged.

| Former ID | Rule ID |
|---|---|
| DOC-002 | RDO-001 |
| DOC-009 | RDO-002 |
| DOC-010 | RDO-003 |
| DOC-011 | RDO-004 |
| DOC-012 | RDO-005 |
| DOC-013 | RDO-006 |
| DOC-014 | RDO-007 |
| DOC-015 | RDO-008 |
| DOC-056 | RDO-009 |
| DOC-057 | RDO-010 |
| DOC-068 | RDO-011 |
| DOC-058 | RDO-012 |
| DOC-059 | RDO-013 |
| DOC-073 | RDO-014 |
| DOC-074 | RDO-015 |
| DOC-075 | RDO-016 |

## Agent briefing

> Docs, examples, and changelog live in the repository and change with the
> code; every change assesses its documentation impact. Managed docs:
> `docs/specs/`, `docs/adrs/`, `docs/dev-notes/`, `docs/ideas/`, outside user navigation.
> Language per `writing.language`; identifiers English. Text meets
> *Plain Language (ISO 24495)* and the product's Ubiquitous Language. Every
> user-visible change adds a *Keep a Changelog* entry under `Unreleased`.
