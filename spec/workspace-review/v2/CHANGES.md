# workspace-review@v2: changes from v1

Version 2 corrects `workspace-review@v1` after the integration run of V1-18 against the real tools (2026-12-19; spec defects SD-9 to SD-13 of `dev-notes/V1-18-diff-review.md`). It supersedes v1 (frozen) in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; no ID is retired; RV-125 and RV-126 are new, no journey is new. The changes are decisions of the integration owner under the owner's delegated approval; they are not answers of the owner. The wire formats (`aibox.review-*/v1`) do not change. `FREEZE.sha256` does not exist yet: the integration owner freezes.

## Changes

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | SD-12: the generated `lazygit.yml` lists the delta renderer as `git.diffRenderers` with `command` and `colorArg`, the names that lazygit 0.66.2 writes itself; v1 wrote `git.pagers` with `pager`, which lazygit 0.66.2 renames and rewrites at its start, so that the next `render` refused the generation. `render.allowedKeys.lazygit` follows. | changed RV-049; added RV-125 (bytes equal before and after a start of the pinned lazygit; a following `render` does not refuse) | J-RV-13, J-RV-19 |
| C-2 | SD-13: lazygit 0.66.2 exits 1 when a listed file is missing, is a directory or is a dangling link. The profile hook and `aibox-review lazygit` list a file in `LG_CONFIG_FILE` only where it exists when they run, and leave the variable unset where neither exists. A native file created later applies from the next login shell or through `aibox-review lazygit`. `doctor` keeps `lazygitConfigApplied` (the generated file is listed) and does not compare the list with the native file. The docs list gains the limit. | added RV-126; changed RV-055, RV-078, RV-087, RV-090, RV-101 | J-RV-14, J-RV-19 |
| C-3 | SD-9: RV-091 allowed no tool other than the version probes, while `credentials.detection` has doctor read `git config`, `rev-parse` and `remote`; the new member `doctor.gitReads` states the reads. No behaviour change. | changed RV-091 | J-RV-10 |
| C-4 | SD-10: RV-018 said "no index refresh", but `git diff` rewrites the stat data of a stat-dirty index even with `--no-optional-locks` (git 2.47.3); the sentence now states the exception and the equality that holds. No behaviour change. | changed RV-018 | J-RV-05 |
| C-5 | SD-11: `--color=always` of `diffFlags` is on the content child only on a terminal and on the summary children (`--raw`, `--numstat`) always, git writing no colour there; the new member `tasks.gitInvocation.colorFlag` and RV-013 say so. No behaviour change. | changed RV-013 | J-RV-02 |
| C-6 | Premises U1, U2 and U10 are recorded as `observed` with the result, lazygit 0.66.2, linux/arm64, 2026-12-19; the text of U1 and U10 is restated to what was observed. U9 and the others are unchanged. | none | J-RV-19 |
| C-7 | Version references and `$id` name version 2; the precedence rule names `workspace-review@v3` for the next defect fix. | precedence rule of `requirements.md` | J-RV-01 |

## Files

| File | Change |
|---|---|
| `SPEC.toml` | version, status draft, predecessor, decisions |
| `CHANGES.md` | new |
| `overview.md` | status, the changes of version 2, the proof against the real lazygit, premises |
| `requirements.md` | RV-013, RV-018, RV-049, RV-055, RV-078, RV-087, RV-090, RV-091, RV-101, RV-125 (new), RV-126 (new), precedence rule |
| `journeys.md` | J-RV-01 (schema address), J-RV-02, J-RV-05, J-RV-10, J-RV-14, J-RV-19 |
| `interfaces.json` | `schemaVersion`, `render.allowedKeys.lazygit`, `render.lazygitDiffRenderer` (new), `theme.nativeOverrides.lazygit`, `delivery.feature.profileHook`, `doctor.gitReads`, `tasks.gitInvocation.colorFlag`, `v0Mapping` row L03, `premises` U1, U2, U10 |
| `fixtures/INDEX.json` | description names version 2 |
| `fixtures/docs/required.json` | one more limitation (a native lazygit file created later) |
| `fixtures/render/r01-gruvbox-dark/lazygit.yml` | `git.diffRenderers` form |
| `fixtures/render/r01-gruvbox-dark/manifest.json` | `generationId`, SHA-256 of `lazygit.yml` |
| `fixtures/render/r02-github-light/lazygit.yml` | `git.diffRenderers` form |
| `fixtures/render/r02-github-light/manifest.json` | `generationId`, SHA-256 of `lazygit.yml` |
| `fixtures/render/r03-andromeeda-base16/lazygit.yml` | `git.diffRenderers` form |
| `fixtures/render/r03-andromeeda-base16/manifest.json` | `generationId`, SHA-256 of `lazygit.yml` |
| `fixtures/render/r04-neutral/lazygit.yml` | `git.diffRenderers` form |
| `fixtures/render/r04-neutral/manifest.json` | `generationId`, SHA-256 of `lazygit.yml` |
| `fixtures/render/r05-gruvbox-nocolor/lazygit.yml` | `git.diffRenderers` form |
| `fixtures/render/r05-gruvbox-nocolor/manifest.json` | `generationId`, SHA-256 of `lazygit.yml` |
| `fixtures/render/r07-emphasis-none/lazygit.yml` | `git.diffRenderers` form |
| `fixtures/render/r07-emphasis-none/manifest.json` | `generationId`, SHA-256 of `lazygit.yml` |
| `schemas/diff-summary.schema.json` | `$id` and title name version 2 |
| `schemas/generation-manifest.schema.json` | `$id` and title name version 2 |
| `schemas/host-evidence.schema.json` | `$id` and title name version 2 |
| `schemas/log-event.schema.json` | `$id` and title name version 2 |
| `schemas/pins.schema.json` | `$id` and title name version 2 |
| `schemas/repo-status.schema.json` | `$id` and title name version 2 |
| `schemas/review-error.schema.json` | `$id` and title name version 2 |
| `schemas/review-status.schema.json` | `$id` and title name version 2 |
| `schemas/web-result.schema.json` | `$id` and title name version 2 |

Unchanged: `fixtures/render/r06-gruvbox-nodelta/*` (no delta, so no renderer entry), all gitconfig and gh-dash goldens, the doctor goldens, every other fixture.

Outside this directory: `scripts/spec/workspace_review_reference.py` (`render(inp, version)`: version 1 keeps `git.pagers`), `scripts/spec/workspace_review_checks.py` (`run(root)` for v1 and v2), `scripts/spec/spec_paths.py` and `scripts/spec/validate-contracts.py` (v2 registered).

## Test impact

The V1-18 code and suite (branch of V1-18, `tests/acceptance/v1-18/`, not changed here) move from `workspace-review@v1` to `@v2`:

- **Generator** (`aibox-review render`, the `lazygit.yml` writer): `git.diffRenderers` / `command` instead of `git.pagers` / `pager`; the goldens it is compared with are the six `lazygit.yml` and six `manifest.json` above (`generationId` and the SHA-256 of `lazygit.yml`); the unit tests of the renderer and the allowed-key list change with them.
- **Profile hook** (`profile.d/aibox-review.sh`) and **`aibox-review lazygit`**: list each file only where it is a regular file or a link to one, render first, leave `LG_CONFIG_FILE` unset where neither exists. J-RV-14 (hook cases: native absent, present, directory, dangling link, generated absent, native created later) and R-PROFILE of the readings change. `doctor` needs no code change; its goldens are unchanged.
- **Suite:** J-RV-14, J-RV-19 (host: the start of the pinned lazygit, SHA-256 before and after, `render` afterwards), J-RV-05 (stat-dirty case already exists as RV-R20), J-RV-10 (doctor's git reads, RV-R15), J-RV-02 (colour flag, SD-11); readings RV-R15, RV-R20 and the SD-9 to SD-13 rows of the dev note become statements of the specification; the reference of the suite and the docs pages (`docs-site/content/docs/workspace/review/`) add the limit of RV-126 and name `workspace-review@v2` (RV-100). The Feature version and the pins are unchanged by this specification.
