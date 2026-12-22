# processkit-integration@v2: changes from v1

Version 2 lets the v0 migration name processkit in order to read and report it. It supersedes v1 in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; none is new and none is retired. The contract of a content Feature, the guarantees, the documentation statements, the fixtures and the goldens do not change.

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | Exception (4) of PK-150: named files of `internal/migrate/`, its tests and test data may name processkit solely to read and report the v0 configuration as `v0-migration@v1` states; no installation, pin, download or invented reference (decision of the integration owner under delegated approval, open to the owner's veto). | PK-150 changed | J-PK-02 |
| C-2 | `interfaces.json` `independence` lists the files and the patterns that they shall not match; J-PK-02 gains steps (e) and (f). | PK-150 changed | J-PK-02 |
| C-3 | A reading rule: "not read by aibox v1" means that the v0 keys configure nothing. | none | none |
| C-4 | A section "Security and data" collects what the requirements already state. | none | none |
| C-5 | Layout: `$id` and the paths name the current directories. | none | J-PK-02 (text) |

## Files

| File | Change |
|---|---|
| `SPEC.toml` | version, kind, predecessor, basis, roadmap, decisions |
| `overview.md` | version, the decision, approval, one path |
| `requirements.md` | PK-150, the reading rule, the section "Security and data" |
| `journeys.md` | J-PK-02, the paths |
| `interfaces.json` | `catalogVersion`, `independence`, `dependsOn`, the paths |
| `fixtures/INDEX.json` | the schema path |
| `schemas/host-evidence.schema.json` | `$id` |
| `schemas/merge-case.schema.json` | `$id` |
| `CHANGES.md` | this file |
