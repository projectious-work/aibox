# workspace-review@v2: changes from v1

Version 2 corrects `workspace-review@v1` after the integration run of V1-18 against the real tools (2026-12-19; spec defects SD-9 to SD-13 of `dev-notes/V1-18-diff-review.md`). It supersedes v1 (frozen) in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; no ID is retired; RV-125 and RV-126 are new, RV-127 to RV-129 (round 1) and RV-130 and RV-131 (round 2), no journey is new. The changes are decisions of the integration owner under the owner's delegated approval; they are not answers of the owner. Changes C-8 to C-17 are the corrections after the independent verification round 1 of V1-18 (2026-12-19; `reviews/v118-verify-r1.md`); `workspace-review@v2` was neither merged nor tagged, so they are made in version 2 and there is no version 3; RV-127 to RV-129 are new. The wire formats (`aibox.review-*/v1`) do not change. `FREEZE.sha256` is recreated after every correction of the unmerged version.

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
| C-8 | Verification round 1, B1: `GIT_NO_LAZY_FETCH=1` in the environment of every git child except the fetch of `pr fetch`; the error `objects_missing` (exit 4) names the partial clone; a submodule that is itself a partial clone is covered. | RV-012, RV-025 changed; RV-128 new | J-RV-04 |
| C-9 | B2: `--submodule=short` in `diffFlags`; the notice `repository_filter_driver` and the known limits name the filter drivers of a populated submodule (`<name>@submodule`). | RV-012, RV-024 changed | J-RV-04 |
| C-10 | B4, B5, m2 and the further fetch settings: `prFetchExtra` and the argv of `pr fetch` carry `--no-auto-maintenance`, `--refmap=`, `--no-prune`, `--no-prune-tags`, `--no-write-commit-graph`, the bundle-URI keys and `followRemoteHEAD=never`; `tasks.prFetch.otherSettings` settles each key by argv or denylist; the denylist gains the cookie-file keys; `pr fetch` writes exactly one ref. | RV-019, RV-023 changed | J-RV-06, J-RV-04 |
| C-11 | B3, M4: every bounded read other than the content of the diff fails with the new error `bound_exceeded`; `pr fetch` refuses where the configuration read is cut and where its output was cut. | RV-023 changed; RV-129 new | J-RV-03, J-RV-04 |
| C-12 | M3: the classifier matches unique abbreviations of dangerous long options, bundled short options of `gh api`, `clone -c/--config/--template` as `unclassified`, and the three remote forms (`remote prune`, `remote set-head -a`, `submodule add`) as `network_read`; 36 fixture cases. | RV-040 changed | J-RV-07 |
| C-13 | M5, m5: signal handling of `aibox-review` (`executables.aibox-review.signals`, exit 129, 130, 143) and the pager that is not orphaned. | RV-127 new | J-RV-06, J-RV-02 |
| C-14 | M1: `aibox-review lazygit` rebuilds the list where the inherited value names the generated file and keeps a value that the user set. m4: the hook uses `timeout -k 0.5 2`. | RV-055, RV-087 changed | J-RV-14 |
| C-15 | m1: `dash` refuses every argument that begins with `-c` or `-d`. m3: `HOME` unset, empty or relative is refused (`homeRule`). m7: `selection.json` is read only as a regular file. m6: the error `internal_error` (exit 1) and the error object in the JSON form. | RV-044, RV-006, RV-091, RV-022 changed | J-RV-09, J-RV-14, J-RV-10, J-RV-03 |
| C-16 | Pins: `delivery.feature.pinsQualification` defines a narrow candidate path for the host run (a candidate copy in a throwaway loopback registry; the packaged pins stay `unverified` until the integration owner sets them); the evidence gains the checks `pins_candidate_qualified` and `registry_equal_with_and_without_feature` (the live comparison of the registry of operations, RV-R7). No precedent exists in V1-11 or V1-12 for a host run that qualifies unverified pins. | RV-003 changed | J-RV-19, J-RV-18 |
| C-17 | New fixture `fixtures/diff/hazards.json` (26 cases, one per attack or fault, each with the negative control); new repositories `hostile-fetch-settings` and `hostile-cookies`; the op `config_add` of the reference builder; the checks assert the hazards. | none | J-RV-04, J-RV-06 |
| C-18 | Verification round 2, R2-B1 and R2-B2: `pr fetch` refuses, before the fetch, a symbolic target ref (also dangling and in reftable) and every symbolic link or wrong type among the components that the fetch writes (`tasks.prFetch.pathChecks`: strict for the ref, its lock and its reflog and their directories, lenient for `packed-refs`, `shallow` and `objects` where a link stays inside the common git directory); the identity of the fetch is set on the command line (`prFetchIdentity`) so that no repository text reaches a reflog line; the new error `unsafe_ref_path` (exit 3). | RV-019 changed; RV-130 new | J-RV-06 |
| C-19 | R2-M5: the denylist gains the settings by which a repository can receive or weaken the protection of the credential of the user (`http.sslVerify` false, `sslCAInfo`, `sslCAPath`, `sslCert`, `sslKey`, `sslBackend`, `sslVersion`, `sslCipherList`, `curloptResolve`, `proxy`, `proxyAuthMethod`, `proxySSL*`, `remote.<name>.proxy`, `credential.*` with any value, `delegation`, `proactiveAuth`, `emptyAuth`, and the `http.<url>.*` form of each); `url.<base>.insteadOf`, `pushInsteadOf` and `http.extraHeader` stand with a reason; an http remote with a host that is not a loopback address is refused (`unsupported_remote`, `tasks.prFetch.remoteUrl`); the global and system values of the user stand; the false statement that `http.sslVerify` and `http.sslCAInfo` are named in `knownLimits` is corrected. | RV-019, RV-023 changed; RV-131 new | J-RV-04, J-RV-06 |
| C-20 | R2-M3: the classifier reads the global options `--shallow-file` and `--attr-source` (a value), an unknown global option as `unclassified`, the letters of a push bundle from the left with `-o` taking the rest, abbreviated value options of push, a program option of a push (`unclassified`), the options before a `remote` verb, `remote add` with a bundle or abbreviation of `-f`, `remote show -n`, an unknown remote verb, `archive` with an abbreviated `--remote` or `--exec`, and `gh api -F=NAME=VALUE`; `classification.optionReview` records the comparison with git 2.47.3; 43 new fixture cases; the suite compares the effect with real git. | RV-040 changed | J-RV-07 |
| C-21 | R2-M4: `--ignore-submodules=dirty` on every diff and status child; the notice no longer names submodule drivers (git reads no submodule configuration); the dirty mark of a submodule work tree is not shown. m2: `-c core.splitIndex=false`. m6: `GIT_NO_REPLACE_OBJECTS=1`. | RV-012, RV-018, RV-024, RV-025 changed | J-RV-04, J-RV-05 |
| C-22 | R2-M2: the git children run in a session of their own without a controlling terminal (`Setsid`), so that ssh cannot ask on `/dev/tty`; the credential path of the user is the helper, the agent and the askpass program. m5: a signal ignored at the start stays ignored; lazygit and gh-dash get the signal once and are never killed by aibox-review. | RV-054, RV-127 changed | J-RV-06 |
| C-23 | m1: pins are qualified per architecture; m3: the notice `repository_lazygit_config`, the plain warning for `.git/lazygit.yml`, premise U9 observed; m4: `objects_missing` names the command; m7: the docs list; M1, m9, m10: host journeys J-RV-18 to J-RV-20 (a remote for doctor, the delivery by the recipe, the dash refusal text, U8 without `--paging=never`). | RV-003, RV-024, RV-128, RV-131 | J-RV-14, J-RV-18, J-RV-19, J-RV-20 |
| C-24 | Fixtures: 25 new hazard cases (`hz-fetch-symref-*`, `hz-fetch-link-*`, `hz-fetch-identity`, `hz-fetch-curlopt-resolve`, `hz-fetch-ssl-verify`, `hz-fetch-http-remote`, `hz-fetch-ssh-no-tty`, `hz-signal-nohup`, `hz-signal-lazygit`, `hz-submodule-nested`, `hz-submodule-nogitmodules`, `hz-classify-effects`, `hz-split-index`, `hz-lazygit-repo-config`, `hz-objects-missing-command`, `hz-replace-ref`), the repositories `hostile-credential-settings` and `benign-http-settings`, two denylist cases, 43 classify cases. | none | J-RV-04, J-RV-06, J-RV-07 |

## Files

Round 1 also changes `fixtures/classify/cases.json`, `fixtures/diff/repos.json`, `fixtures/diff/denylist.json`, `fixtures/diff/hazards.json`, `fixtures/errors/valid.json`, `fixtures/docs/required.json`, `fixtures/INDEX.json`, `schemas/review-error.schema.json` (three codes), `schemas/host-evidence.schema.json` (two checks), `requirements.md` (RV-003, RV-006, RV-012, RV-019, RV-022 to RV-025, RV-040, RV-044, RV-055, RV-087, RV-091, RV-127 to RV-129), `journeys.md` (J-RV-02, 03, 04, 06, 07, 09, 14, 18, 19, 20), `overview.md`, and outside this directory `scripts/spec/workspace_review_reference.py` and `scripts/spec/workspace_review_checks.py`.

| File | Change |
|---|---|
| `SPEC.toml` | version, predecessor, decisions |
| `CHANGES.md` | new |
| `overview.md` | status, the changes of version 2, the proof against the real lazygit, premises |
| `requirements.md` | RV-013, RV-018, RV-049, RV-055, RV-078, RV-087, RV-090, RV-091, RV-101, RV-125 (new), RV-126 (new), precedence rule |
| `journeys.md` | J-RV-01 (schema address), J-RV-02, J-RV-05, J-RV-10, J-RV-14, J-RV-19 |
| `interfaces.json` (also round 1: `tasks.gitInvocation`, `tasks.prFetch`, `tasks.repositoryDenylist`, `tasks.knownLimits`, `tasks.boundedReads`, `tasks.hazards`, `classification.rules`, `errors`, `executables.aibox-review` exit, signals, homeRule, lazygitChild, `boundary.dash.argumentRefusal`, `delivery.feature.pinsQualification`) | `schemaVersion`, `render.allowedKeys.lazygit`, `render.lazygitDiffRenderer` (new), `theme.nativeOverrides.lazygit`, `delivery.feature.profileHook`, `doctor.gitReads`, `tasks.gitInvocation.colorFlag`, `v0Mapping` row L03, `premises` U1, U2, U10 |
| `fixtures/INDEX.json` | description names version 2 |
| `fixtures/diff/hazards.json`, `repos.json`, `denylist.json`, `fixtures/classify/cases.json`, `schemas/review-error.schema.json` | round 2: new cases and repositories, the error code `unsafe_ref_path` |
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
