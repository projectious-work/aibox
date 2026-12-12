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
- The gate calls `tests/acceptance/v1-15/run.sh --aibox PATH --evidence DIR` when the file exists, after the convention of V1-10. The spec does not fix the options; the tests track decides, and this call is to be adjusted to it.
- The gate runs `check-processkit-fixtures.py check` and not `goldens`: regeneration would rewrite frozen files of `spec/`.

## Spec defects found

1. `operator-interface@v1` and `@v2` `store.guideSections` and the generator it specifies demand six sections for a guide, while `processkit-integration@v1` `docs.pages` fixes eight other sections for the guide `processkit` (J-PK-05). The specs do not say how a guide declares its own sections. Resolved by the optional `sections` member above; a later `operator-interface` version should state it.
2. The operator-interface registry goldens (`fixtures/registry/*.json`, OI-001 to OI-004) and OI-062 ("the store shall hold no reserved topic") do not allow the guide `processkit`, which `store.reserved` hands to V1-15. The goldens were not edited; the test adds the new topic.
3. `migrationHandoff.rule` refers to the "snippet of docs add-processkit.md"; the recipe is `guides/processkit.md` (`docs.guideTopic`). Read as the recipe.
4. `docs.pages` gives the sections of the guide with underscores (`owner_and_merge`) while the anchors use hyphens and the rule for the shipped guides makes the heading text the anchor; the spec does not say that the heading text of the guide is then the hyphen form.
5. `journeys.md` J-PK-05 checks "the knowledge topic `processkit` is served from `docs-site/content/docs/guides/processkit.md`" but states no check that the generated store file equals it; the gate adds one (`storegen --check`, docs check).

## Logbook

| Date | Step |
|---|---|
| 2026-12-12 | Read spec, harness-state@v2 docs, the knowledge generator. Reserved id and section rule changed; recipe and pages written; store regenerated (`storegen`), tests updated. |
| 2026-12-12 | Gate scripts written. `verify-v1-15.sh` passed (exit 0) on `0784c8f3` in the gate image, including the chained V1-10, V1-07 and V1-06 gates; `phase-gate.sh v115-impl 10` passed on the same commit. The acceptance suite of the tests track was not present and did not run. |
