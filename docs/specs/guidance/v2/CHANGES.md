# guidance@v2: changes from v1

Version 2 corrects `guidance@v1` (frozen 2026-12-15) after the first integration of the implementation with the independently written acceptance suite of V1-16 (`reviews/v116-int1-triage.md`). It supersedes v1 in full: it is a complete copy, not a delta. Requirement, journey and fixture IDs are stable; none is new and none is retired. The changes are decisions of the integration owner under the owner's delegated approval of 2026-12-04; they are not answers of the owner, who may veto them. `kind = "feature"`, basis `architecture@v1`; the free-text decisions are in `overview.md` (Decisions) and `requirements.md` has the section `## Security and data`.

## Changes

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | D-3: the lint grammar gives every command that has no `selectors` member (the lifecycle commands) the `selectorFlags` of operator-interface@v4 `cli` except `--context`; version, help and mcp serve take none; `fixtures/guides/grammar.json` is regenerated. | GD-024 | J-GD-07 |
| C-2 | GD-S1: the host evidence example shows `guideCount` 14, the number of GD-070. | GD-070 | J-GD-32 |
| C-3 | GD-S2: `examples` of a guide front matter is a list of objects `{command, exit}`; `exit` is an integer, default 0. | GD-024 changed | J-GD-07 |
| C-4 | GD-S3: `lint.generator` names the generator and its flags and says that the lint runs for the manifest of the product always and for a `--source` manifest only where the root holds the lint profile. | GD-021 changed | J-GD-05 |
| C-5 | GD-S4: `adaptation.archiveUrlPattern` states the archive URL of the exemplar. | none | J-GD-30 |
| C-6 | GD-S5: the variant `manifest-not-edited` is the adapted tree with the manifest of the source unedited; its golden adds `feature.manifest` `id_mismatch`. | none | J-GD-20 |
| C-7 | Layout of the standards v3: `$id` and the paths carry `docs/specs`; text that called `operator-interface@v4` co-frozen says that it is frozen and built on. | none | none |

## Files

Outside this directory: `scripts/spec/spec_paths.py`, `scripts/spec/check-guidance-fixtures.py` (the grammar), `scripts/spec/spec_check_common.py`, `scripts/spec/guidance_reference.py` (the version and the paths) and `roadmap.yaml` (`specs` of V1-16).

| File | Change |
|---|---|
| `SPEC.toml` | version, predecessor, kind, basis, status, decisions moved to `overview.md` |
| `overview.md` | version, approval, the section Decisions |
| `requirements.md` | the section Security and data (new); GD-021, GD-024 changed; the references to `guidance@v2` and `doctor@v2` |
| `interfaces.json` | `baseline`, `lint.grammar`, `lint.generator`, `adaptation.archiveUrlPattern`, the variant `manifest-not-edited`, the paths and references to version 2 |
| `journeys.md` | the references to version 2 |
| `schemas/host-evidence.schema.json` | `$id` and title name version 2; no member changes |
| `fixtures/guides/grammar.json` | D-3 |
| `fixtures/evidence/host-evidence.example.json` | GD-S1 |
| `fixtures/adapt/recipe.golden.json` | GD-S5 |
