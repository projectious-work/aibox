# Company standards: applicability record

This record declares which application profiles of the
[company standards](../../.standards/application-profiles.md) apply to aibox,
and where aibox deviates. Installed version: v5.5.0 (`.standards/lock.json`); the repository settings are in `standards.toml`.
Check the installation with `python3 .standards/standards.py check`.

Review this record when the product boundary or the distribution model
changes.

## Profiles and components

| Profile | Role | Components |
|---|---|---|
| CLI application | primary | v1 Go executable `aibox` (`cmd/aibox`, `internal/`); v0 Rust CLI on `lts/v0` |
| MCP server | secondary | local stdio server `aibox mcp serve` (`internal/mcpserver`) |
| Infrastructure or template product | secondary | Dev Container Templates (`templates/`), first-party Features (`features/`), v0 images and addons (`images/`, `addons/`) |
| Schema, protocol, or process package | secondary | v1 result, request, settings and log schemas and their fixtures (`docs/specs/operation-core/v1/schemas/`, `docs/specs/settings-and-logging/v1/schemas/`, `docs/specs/tool-catalog/v1/`, `docs/specs/workspace-customization/v1/schemas/`) |
| Documentation or website | secondary | Hugo site (`docs-site/`), published from `gh-pages` |
| AI agent | secondary | repository agent instructions (`AGENTS.md`, `.agents/skills/`) |

Not applicable: Service or worker (aibox runs no long-lived service; the MCP
server is local stdio only), User-interface application, Library or SDK
(`internal/` is not a published API).

Overlay: **Host-gated release** applies. The development container has no
macOS host, no amd64 host, no signing key and no publication authority.
Host-only properties are proven by the owner on real hosts: the
`debian-13-amd64` acceptance run, macOS builds, image pushes and publication.

## Platforms and distribution

- v1 (in development, `main`): Linux and macOS hosts, amd64 and arm64;
  Docker, Podman and OrbStack through the pinned Dev Container CLI. The
  qualified target matrix is roadmap phase V1-22; until then each phase
  names the cells it has proven.
- v0 (current release, `lts/v0`): GitHub release binaries for Linux and
  macOS, images on GHCR, installer `scripts/install.sh`.
- Documentation: GitHub Pages, deployed locally.

## Verification and release gates

- Per phase: the phase's offline gate (`scripts/verify-v1-NN.sh`) and its
  container acceptance run (`tests/acceptance/<phase>/run-host.sh`), with
  evidence under `evidence/v1/` and the phase note in `docs/dev-notes/`.
- No CI. Verification runs locally or in the development container, and its
  result goes into the pull request.
- Release gates follow chapter 14 of the v1 specification and the company
  verification and release-engineering standard.

## Twelve-Factor alignment

aibox ships no service or worker. For the CLI and the local MCP server the
company deviations apply as listed in the standard (layered configuration,
local human-controlled release, development containers are not the runtime,
logs on stderr with file sinks). aibox records no further deviation.

## Deviations and deferred requirements

| Requirement | State | Tracking |
|---|---|---|
| Squash-only merges | Two one-time merge commits: #506 (V1-05 landing, keeps the frozen contract commits reachable) and #508 (`main` becomes the v1 line, keeps the v0 history). All later merges are squashes. | #501 |
| GitHub Flow branch model | Adopted. The former version-line branches are deleted only after the owner confirms. The v0 release tooling on `lts/v0` still assumes the former branch names. | #501 |
| Specification layout `docs/specs/<slug>/vN/` | Adopted for every contract; `spec/v1/` no longer exists. `settings-and-logging@v1`, `credential-transfer@v1`, `tool-catalog@v1`, `workspace-customization@v1` and `native-starters@v1` are frozen in the new layout; `operation-core@v1` is a draft until its freeze. The numbered v1 chapters are product documentation in `docs/product/v1/`; ledger, evidence, scripts and examples are outside `spec/` ([path map](spec-layout-migration.md)). With `--base`, `check-specs` reports each file moved out of `spec/v1/` as a deleted specification file, because it compares without rename detection. `spec/v1/` was never a versioned feature specification, so these moves delete no frozen version. | #504 |
| Roadmap `specs` field, root `roadmap.yaml` | `roadmap.yaml` is at the repository root. The `specs` field is adopted (roadmap schema and `roadmap.yaml`). The status `released` is adopted. | #504 |
| CLI command style recorded in an ADR | Recorded: style A, Unix utility with Git-style subcommands, in [ADR 0005](../adrs/0005-cli-command-grammar.md). | #510 |
| Conformance of the v1 code and documents with each selected profile | Not yet audited against v5.5.0; the open points are listed under "Upgrade to company standards v5.5.0" and "Migration to company standards v3.4.0". | #511 |
| ADR location | `docs/adrs/` (moved from `docs/adr/` in the v3.4.0 migration). Decisions before 2026-11-11 are `DEC-*` records under `archive/processkit/decisions/`. | — |

## Upgrade to company standards v5.5.0 (2027-01-02)

From v4.1.0. v5.0.0 is the only release in between with migration steps; the table follows its section *Migration*.

| Change since v4.1.0 | State in aibox |
|---|---|
| `GIT-058`, `BUD-013` replaced | No reference in this repository outside `.standards/`. |
| `MIG-001` to `MIG-007` and `migrations.md` removed | The migrations are finished. Code comments and this record still name the IDs as history; they refer to the standards up to v4.2.0. |
| `SSC-013` (release signature or attestation) | Unchanged, so the exception in `standards.toml` stays until the attestation of a v1 release is verified. |
| `agents.service_data_class` (`SDC-026`) | Set to `internal`, which is also the value without an entry. |
| `check-specs` reports missing freeze tags as warnings | The 91 known errors are the same lines as before, so the count in the gates is unchanged. New warnings name broken links and large files in frozen versions; frozen text cannot change. |
| `SEC-038`, `SCT-026` (products with an AI model) | Not applicable: aibox calls no AI model. |
| New optional parts: `[checks]`, `[adherence]`, `models.toml`, `small-fix`, `theme.file`, guides for web, YAML and Markdown | Not adopted. |

Open, tracked in #511:

| Point | Rule | State |
|---|---|---|
| Penetration test before a release; no release with an open critical, high or medium finding | `SCT-022` to `SCT-025` | Not done. v1.0.0-beta.1 was tagged on 2026-12-31 under v4.1.0; the next release, at the latest v1.0.0, needs it. |
| Review of all specifications as a whole before a major release | `SPL-050` | Not done; due before v1.0.0. |
| Each protection in the security model marked as met, partly met, planned or out of scope | `SEC-037` | Not done in `docs/product/v1/13-security.md`. |
| Each required gate reports how many items it selected and fails on zero | `VER-045` | Not assessed for `scripts/verify-v1-*.sh`. |
| New dependency versions wait seven days | `SSC-031` | No tool enforces it here; until then the release date is checked in the pull request. |
| External skills, plugins, hooks and MCP servers pinned and listed; limits for unattended agent runs | `ABL-046` to `ABL-050`, `BUD-024` to `BUD-027` | Not assessed. |

## Upgrade to company standards v4.1.0 (2026-12-22)

| Change since v3.4.0 | State in aibox |
|---|---|
| `ARC-079`, `ARC-039` (v4.0.0, breaking): release and experiment flags are off by default and listed in `flags.toml` | Not applicable: a search of the code, configuration and documentation on 2026-12-22 found no feature flags, so there is no `flags.toml`. |
| `MRT-001` to `MRT-020` (v4.1.0): the choice of AI models per task type in `models.toml` | Optional; not adopted. There is no `models.toml`; the models stay in `standards.toml` (`agents.models`). |
| `VER-045`, `ABL-044`, `SEC-037` (v4.1.0): what gates, evaluations and security models cover | Recommendations; not yet assessed for aibox. |

## Migration to company standards v3.4.0

Issue #575. The migration follows the section *Migration* of standards release 3.0.0 and `MIG-002` to
`MIG-007`. Settings and exceptions: `standards.toml` holds the profiles, the overlay, the languages (go, rust,
python, typescript, shell, dockerfile), the writing language, the approval mode `owner`, the ticket system and the
agent models. It has no `architecture` table, so the modularization level stays at the default `minimal`.
The file records no `exceptions` entry: an exception needs a person's approval and expiry date.

Done:

| Point | Result |
|---|---|
| Install v3.4.0 | `.standards/` and the `s-*` skills installed unchanged. |
| `standards.toml` | Created (above). |
| `spec/` to `docs/specs/` (`MIG-002`) | A commit with nothing else; frozen versions are byte-identical (tree hashes equal), tags unchanged (`MIG-003`). Frozen text still names `spec/<slug>/vN/` paths; one resolver per language maps them (`scripts/spec/spec_paths.py`, `scripts/spec/paths.mjs`, `internal/schematest`). The shared check `scripts/lib/frozen-spec.sh` compares the content of a version directory in its tag with `docs/specs/` in HEAD. |
| `dev-notes/` to `docs/dev-notes/` (`MIG-007`) | Moved; every `devNote` path updated. |
| ADRs to `docs/adrs/NNNN-<slug>.md` | Moved. |
| Roadmap schema (`MIG-005`, `MIG-006`) | `roadmap.yaml` and `roadmap.schema.json` use `schemaVersion: 1` and `items` per group; all readers and renderers follow. No status changed. |
| Links to `security-and-software-supply-chain.md` | Updated to `software-supply-chain.md`. |
| `TODO` without a ticket (`ARC-034`) | Reworded in `addons/`. |
| Dated entry headings of the development notes (`RMP-038`) | `scripts/migrations/standards-v3-dev-note-dates.py` prefixed 100 undated headings with a date (written in the heading, else the date of its commit); no other text changed. |
| Path updates after the move | `scripts/migrations/standards-v3-paths.py` (idempotent, `--check`). |

Decided on 2026-12-23: `docs-matrix@v1` is the specification of `V1-02`
(`RMP-017`), accepted by the integration owner under the owner's delegated
approval of 2026-12-04. The owner may veto.

Open, tracked in #511 (stated as open points, not as exceptions):

| Point | Rule | State |
|---|---|---|
| Security test plan, one row per applicable class | `SCT-007`, `SCT-008` | Not written. |
| Review of the code against the new MUST rules `SEC-029` to `SEC-034` and `VER-044` (fuzz or property tests for parsers of untrusted input) | `SEC-029`..`SEC-034`, `VER-044` | Not done. |
| Check of the local MCP server against the MCP rules (list fixtures, conformance test, agent evaluation) | `ANI-053` to `ANI-070` | Not done. |
| Concept or architecture specification before the next specification version freezes | `SPL-005` | Not drafted; the next freeze needs it. |
| `DESIGN.md` | `UID-010` to `UID-014` | Only if aibox has a `ui` profile or a documentation site that departs from the company theme; not decided. |
| Frozen `CHANGES.md` of `environment-lifecycle@v2` and `harness-state@v2` | `SPL-031` | 91 errors known before the migration ([ADR 0004](../adrs/0004-incomplete-changes-of-two-frozen-v2-specs.md)); frozen text cannot change. |

## Stronger project requirements

- Every roadmap phase has a runnable demo of the Go executable and matching
  CLI and MCP results (v1 specification, chapters 6 and 14).
- Tool Features install only from producer-documented sources with a pinned
  version and a verified digest per architecture (chapter 8).
