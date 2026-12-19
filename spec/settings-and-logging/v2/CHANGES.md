# settings-and-logging@v2: changes from v1

Version 2 lets aibox run inside the themed workspace that aibox itself creates. It supersedes v1 (frozen) in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; no ID is retired by this version.

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | The prefix family `AIBOX_THEME_` and the name `AIBOX_FZF_BASE` are registered runtime identifiers (84 entries instead of 82). | CFG-040, CFG-041 (text unchanged, the fixture changed) | added J-CFG-25 |
| C-2 | Every `AIBOX_` name that aibox places in the environment of the workspace is registered. | added CFG-045 | added J-CFG-25 |
| C-3 | Version references, including `catalogVersion` and the `$id` of the three schemas. No schema rule changes. | precedence paragraph of `requirements.md` | none |

## Files

| File | Change |
|---|---|
| `SPEC.toml` | version, predecessor, decisions |
| `overview.md` | reason and limit of version 2, approval |
| `requirements.md` | CFG-045, precedence paragraph |
| `journeys.md` | J-CFG-25 |
| `fixtures/registered-environment.json` | the two new entries, description |
| `interfaces.json` | `catalogVersion` names version 2 |
| `schemas/log-event.schema.json` | `$id` names version 2 |
| `schemas/operation-result.schema.json` | `$id` names version 2 |
| `schemas/process-settings.schema.json` | `$id` names version 2 |

Test impact: `internal/settings/registered.go` and its drift test read the fixture of this version. The journeys of V1-06 stay valid.
