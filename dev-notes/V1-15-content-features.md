# V1-15 support third-party content Features

V1-15 implements the frozen specification `processkit-integration@v1`
([`spec/processkit-integration/v1/`](../spec/processkit-integration/v1/), tag
`spec/processkit-integration/v1`). Implementation commits carry
`Spec: processkit-integration@v1` and never change `spec/`.

The owner decision (D-OWN-1) is that aibox holds no processkit-specific code.
processkit is a third-party Dev Container Feature that registers through
`aibox-harness merge` of harness-state@v2 under its own owner name. The product
work is therefore small: the contract assigns to aibox only the documentation
recipe and its knowledge topic, the independence guarantees and the gate.

Status: implementation track delivered on `feat/v1-15-impl`. The acceptance
tests (`tests/acceptance/v1-15`), the host journeys J-PK-06 and J-PK-07
(`scripts/verify-v1-15-host.py`) and the verification are separate tracks. The
roadmap status of V1-15 is not changed by this note.

## Plan

| Step | Delivery | Where |
|---|---|---|
| 1 | The topic id `processkit` is no longer reserved; a guide may list its own level-2 sections in the store source | `internal/knowledge/manifest.go`, `generate.go` |
| 2 | The recipe, written as the guide; the store entry and the regenerated store | `docs-site/content/docs/guides/processkit.md`, `internal/knowledge/store.source.json`, `generated/` |
| 3 | The pages of the section: index, contract for publishers, personal entries, v0 differences; link from the docs index; row in the resource table | `docs-site/content/docs/content-features`, `interfaces/resources.md` |
| 4 | Gate checks: inspect equality over CLI and MCP, documentation statements | `scripts/spec/check-content-feature-inspect.py`, `check-content-feature-docs.py` |
| 5 | Offline gate | `scripts/verify-v1-15.sh` |

No code of `aibox-harness` changes: the merge already accepts any owner name of
the pattern (HS owner, PK-166) and the fixtures of the spec show the third-party
behaviour (`check-processkit-fixtures.py`).

## Trace

| Requirement | Code, docs or test |
|---|---|
| PK-002 (harness-only workspace unchanged) | no product code; `check-content-feature-inspect.py`; docs `_index.md` section harness-only |
| PK-150 (no processkit code) | `check-processkit-fixtures.py` independence search (`cmd`, `internal`, `features`, tool catalog, `examples`); the only product mention is the topic in `internal/knowledge/` |
| PK-151 (no fetch, verify, pin, install) | no code; docs guide `pin`, `_index.md` section aibox-does-not-install; docs check |
| PK-152 (no member, operation, error code, tool) | no code; inspect check compares the member set of `data`; Go tests of `inspection` and `mcpserver` registry unchanged but for the guide resource |
| PK-153 (no write of AGENTS.md, context/) | no code; docs statement; fixture check J-PK-04 |
| PK-154 to PK-160, PK-162, PK-170 to PK-172, PK-174, PK-175 (contract of a Feature) | fixture Feature `pkfix` and `check-processkit-fixtures.py` (J-PK-03); docs `write-a-content-feature.md` |
| PK-161 (pin by tag or digest, aibox does not resolve) | docs guide `pin`; `check-content-feature-docs.py` |
| PK-163 to PK-166, PK-159 (guarantees of the merge for a third owner) | `harnessmerge` unchanged; goldens `fixtures/merge` through the reference model; docs `personal-entries.md`, guide `owner-and-merge`, `detach-first` |
| PK-167 (inspect cannot list entries; interim) | docs guide `status`, `personal-entries.md` status-gap; spec `gaps` G1 |
| PK-168 (inspect equal) | `scripts/spec/check-content-feature-inspect.py`, run by the gate |
| PK-114 (Cursor not written) | docs statement in the guide and in `write-a-content-feature.md` |
| PK-131 (site, guide `processkit`, Hugo build) | `guides/processkit.md`, `store.source.json`, `generated/guide-processkit.md`; `TestCommittedStoreHoldsTheProcesskitGuide`, `TestGuideWithOwnSections`, `TestProcesskitIsNoLongerReserved`, `TestEmbeddedStoreServesTheShippedSet`, `TestResourceTablesAreTheGeneratedIndexes`, `TestRegistryMatchesTheGoldens`; gate Hugo build and docs check |
| PK-132, PK-133, PK-173 (v0 table, handoff) | `content-features/v0-differences.md` (13 rows, dispositions); ledger cross-check in `check-processkit-fixtures.py`; docs check |
| PK-169 (roadmap, path files) | already applied by the spec branch; checked by `check-processkit-fixtures.py` |
| PK-171, PK-176 (authority, git status statements) | docs guide `trust`, `first-run`; docs check of `requiredStatements` |
| PK-140 (fixtures reproduce) | `check-processkit-fixtures.py check` in the gate |
| PK-141, PK-142 (host journeys J-PK-06, J-PK-07) | `scripts/verify-v1-15-host.py` of the tests track; not run here |

## Implementation readings

- The generator required the six sections of `store.guideSections` for every guide of the manifest, while `docs.pages` gives the guide `processkit` eight sections of its own. `guideSectionNote` binds only the shipped guides. A guide of the manifest may now carry an optional `sections` list that replaces the six; the four shipped guides leave it out.
- The headings of the guide are the section ids with hyphens (`owner-and-merge`), as the headings of the shipped guides are, so that Hugo gives the anchors the spec asks for and the stored body is the source verbatim. The other pages use readable headings with explicit anchors (`## Owner name {#owner-name}`).
- `required statements` are written as plain text, without code formatting, so that the whitespace-insensitive match of the check holds; the docs check works on the sources and on the built anchors.
- The cell of the v0 table whose key holds a pipe (`[context].mode = processkit | harness-only`) is written with the escaped pipe `\|`; the check escapes the same way.
- The operator-interface registry goldens list the four shipped guides. The registry test now adds the topics of the embedded guide index that the golden lacks (one: `processkit`) and keeps every other comparison exact.
- PK-150 forbids the word in any file name or content below `cmd`, `internal` and `features` except `internal/knowledge/`; Go tests outside that directory therefore derive the new guide from the embedded index instead of naming it.
- The gate builds `aibox` and `aibox-harness` and calls `tests/acceptance/v1-15/run.sh --aibox PATH --aibox-harness PATH --evidence DIR`, the options of the suite (runner.py).
- The gate runs `check-processkit-fixtures.py check` and not `goldens`: regeneration would rewrite frozen files of `spec/`.

## Spec defects found

Reconciled across the implementation track (impl) and the tests track (tests). The spec is frozen and was not edited; each entry gives the reading both tracks follow.

| ID | Where | Defect | Reading taken |
|---|---|---|---|
| SD-1 | operator-interface `store.guideSections` / generator vs processkit-integration `docs.pages` (impl SD-1, tests SD-4) | Six sections are demanded for every guide; the guide `processkit` has eight others (J-PK-05). Nothing says how a guide declares its own. | `guideSectionNote` binds only the shipped guides. A manifest guide may carry an optional `sections` member that replaces the six; the four shipped guides omit it. The headings of the guide are the section ids with hyphens. J-PK-05 accepts this (the guide has the eight anchors, `storegen --check` passes). |
| SD-2 | operator-interface registry goldens, OI-001 to OI-004, OI-062, `store.shipped`/`store.reserved` (impl SD-2) | The goldens and the V1-09 suite list four guides and hand `processkit` to V1-15 only as reserved. | The V1-09 suite (`tests/acceptance/v1-09`, R-V115-1) and the Go registry test add the guide `processkit` to the expected index, table and registry resources; the frozen goldens are read unchanged. V1-09 passes 27 of 27 offline journeys. |
| SD-3 | `migrationHandoff.rule` (impl SD-3) | Refers to "docs add-processkit.md". | Read as the recipe `guides/processkit.md` (`docs.guideTopic`). |
| SD-4 | `docs.pages` section names (impl SD-4) | Sections use underscores, anchors use hyphens; the heading text is not stated. | The guide headings are the hyphen form; the other pages use readable headings with explicit `{#anchor}` ids. The suite takes the heading slug as the anchor when no explicit id is present. |
| SD-5 | J-PK-05 (impl SD-5) | No check that the generated store file equals the page. | The gate adds `storegen --check` and the docs check. |
| SD-6 | J-PK-02 (c) (new) | Says to call `inspect_workspace` over `aibox mcp serve`, but a bare `mcp serve` is the read-only knowledge context without that tool; it needs `--context local`. | Both CLI and MCP runs use `--context local`; the equality of `data` ignores the per-call `observedAt` timestamp. |
| SD-7 | overview.md (tests SD-1) | Non-normative text cites retired PK-065 and PK-134. | Not a failure; J-PK-01 notes it. |
| SD-8 | J-PK-02 (b) (tests SD-2) | Forbids "processkit" in `examples/`, yet a schema-derived comment names ProcessKit before `processkit_mcp_python_warn`. | Reading R-PK-3 of the suite. |
| SD-9 | roadmap `roadmapWording.demoRun` (tests SD-3) | A parenthetical gloss is not part of the command. | The command before the parenthetical is compared. |

## For v2

- `operator-interface`: state that a guide may declare its own `sections`, and move `processkit` from `store.reserved` to `store.shipped` with its registry golden.
- `processkit-integration`: name the transport option (`--context local`) in J-PK-02 (c); state the heading rule of the guide; fix the stale PK ids and the `examples/` comment rule.
- `harness-state@v3` (gap G1): a `status` for entries so that CF-9 no longer needs `--dry-run`.

## Logbook

| Date | Step |
|---|---|
| 2026-12-12 | Read spec, harness-state@v2 docs, the knowledge generator. Reserved id and section rule changed; recipe and pages written; store regenerated (`storegen`), tests updated. |
| 2026-12-12 | Gate scripts written. `verify-v1-15.sh` passed (exit 0) on `0784c8f3` in the gate image, including the chained V1-10, V1-07 and V1-06 gates; `phase-gate.sh v115-impl 10` passed on the same commit. The acceptance suite of the tests track was not present and did not run. |
| 2026-12-12 | Integration (v115-phase): merged impl and tests tracks. Gate failures: J-PK-02 and J-PK-05. I: the gate did not pass `--aibox-harness` (fixed, also builds it). T: `mcp serve` needs `--context local`; MCP/CLI data compared with `observedAt`; Hugo writes unquoted `id=`, anchors taken from heading slugs. P (docs): CF-1..CF-11 named, `exit 0` and `@sha256:` wording, guide snippet a complete JSON object (store regenerated). V1-09 suite failed J-OI-02, 07, 25 on the fifth guide: T/S (SD-2), suite adapted (R-V115-1). Final: V1-15 gate green, 5 of 5 journeys; V1-10 and V1-09 gates green; V1-09 suite 27 of 27; V1-15 unit tests 64 OK; host selftest OK. |
