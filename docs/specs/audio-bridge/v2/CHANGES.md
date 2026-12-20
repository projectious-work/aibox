# audio-bridge@v2: changes from v1

Version 2 allows the read-only audio guide. It supersedes v1 in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; none is new and none is retired. Wire formats, recipes, plans, diagnostics and goldens do not change.

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | The read-only guide `aibox://guides/v1/audio` is the one audio resource that may exist (owner decision of 2026-12-20). Every audio command, tool and option that touches a host stays forbidden. | AU-084 changed | J-AU-11 |
| C-2 | The registries are compared with the `operator-interface` version that the product implements, not with version 1. | AU-084 changed | J-AU-11 |
| C-3 | A section "Security and data" collects what the requirements already state. | none | none |
| C-4 | Layout: `$id` and the paths name version 2. | none | J-AU-01 (text) |

## Files

| File | Change |
|---|---|
| `SPEC.toml` | version, predecessor, basis, status |
| `overview.md` | version, the decision, approval |
| `requirements.md` | AU-084, the section "Security and data", the next version's name |
| `journeys.md` | J-AU-11, the `$id` prefix |
| `interfaces.json` | `baseline.relation`, `forwardRelation` |
| `fixtures/INDEX.json` | the version in the description |
| `schemas/audio-diagnostics.schema.json` | `$id` |
| `schemas/audio-inspection.schema.json` | `$id` |
| `schemas/bridge-recipe.schema.json` | `$id` |
| `schemas/diagnostics-scenario.schema.json` | `$id` |
| `schemas/host-evidence.schema.json` | `$id` |
| `schemas/host-plan.schema.json` | `$id` |
| `CHANGES.md` | this file |
