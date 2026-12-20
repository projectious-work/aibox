# V1-10 preserve harnesses and private state

V1-10 implements the frozen specification `harness-state@v2`
([`spec/harness-state/v2/`](../specs/harness-state/v2/), tag
`spec/harness-state/v2`, frozen by #539 at `4c6b910f`), which supersedes
`harness-state@v1` (v1 stays in the tree as the earlier frozen version, see
[`CHANGES.md`](../specs/harness-state/v2/CHANGES.md)). Implementation commits
carry `Spec: harness-state@v2` and never change `spec/`. Wire constants
(`aibox.harness-state/v1`, `aibox.harness-merge/v1`) are unchanged.

Status: implementation track delivered on `feat/v1-10-impl`. The acceptance
tests (`tests/acceptance/v1-10`), the host run (J-HS-10 to J-HS-17) and the
verification are separate tracks. The roadmap status of V1-10 is not changed by
this note.

## 2026-12-09 Plan

| Step | Delivery | Where |
|---|---|---|
| 1 | Catalog of twelve identities, drift tests against `interfaces.json` and the tool catalog | `internal/harnessstate/catalog.go` |
| 2 | Static projection (rules R1 to R9) and the plan goldens | `internal/harnessstate/state.go`, `internal/contract/harness.go` |
| 3 | `data.harnessState` always in `inspect` (HS-090); result schema of harness-state@v1 | `internal/inspection/workspace.go`, `internal/schematest` |
| 4 | Probe (`--probe`) | `internal/harnessstate/probe.go` |
| 5 | Launch decision list, warning line, child run and fallback shell | `internal/harnesslaunch` |
| 6 | Merge M1 to M14: JSON, TOML (go-toml/v2 2.2.4), per-file, hook groups and flat | `internal/harnessmerge` |
| 7 | `aibox-harness` and the `harnesstest` build | `cmd/aibox-harness` |
| 8 | Features `ai/pi` and `workspace/runtime`; publish builds the binaries | `features/src`, `scripts/v1-05-features.{sh,mjs}` |
| 9 | Example `examples/harnesses`, five documentation pages | `scripts/spec/render-devcontainer-examples.mjs`, `docs-site/content/docs/harnesses` |
| 10 | Offline gate and fixture, documentation checks | `scripts/verify-v1-10.sh`, `scripts/spec/check-harness-{fixtures,docs}.py` |

The branch started from the freeze commit, which lacked the V1-07 implementation;
`feat/v1-07-impl` was merged first (commit 1) because V1-10 extends its
`credentialdelivery` and `inspect` code.

## 2026-12-09 Trace

| Requirement | Code | Test |
|---|---|---|
| HS-001 to HS-006, HS-121 (identities, pins) | `harnessstate/catalog.go` | `TestCatalogMatchesInterfaces`, `TestPinsEqualToolCatalog` |
| HS-010 to HS-024 (selection, statuses, findings, plan equals inspect) | `harnessstate/state.go` | `TestPlanGoldens`, `check-harness-fixtures.py` plan |
| HS-090 to HS-093 (inspect, schema) | `inspection/workspace.go`, `schematest` | `usecase`, `cmd/aibox` tests, fixture script |
| HS-025 to HS-029, HS-102, HS-103 (launcher) | `harnesslaunch`, `cmd/aibox-harness/launch_unix.go` | `launch_tagged_test.go`, fixture script launch |
| HS-030 to HS-060, HS-122, HS-126 (merge, markers, paths) | `harnessmerge` | `golden_test.go`, `paths_test.go`, fixture script merge and path |
| HS-104 (probe) | `harnessstate/probe.go` | `cmd/aibox-harness/main_test.go` |
| HS-118, HS-121 (Features) | `features/src/workspace/runtime`, `features/src/ai/pi` | `features/test/owned.test.mjs`, publish test |
| HS-114, HS-115 (example, roadmap) | `examples/harnesses` | `validate-examples.mjs`, gate demo |
| HS-106, HS-110, HS-112, HS-113, HS-085 (docs) | `docs-site/content/docs/harnesses` | `check-harness-docs.py` |
| HS-123 (no seam in the shipped binary) | `seams_prod.go`, `seams_tagged.go` | `TestShippedBinary*`, gate string check |

## 2026-12-09 Implementation readings

- Probe `binaryPresent` and `binaryVersionMatches` are added for container harnesses; for the host-only `cursor` entry neither member is present, with or without `--probe` (SD-2 of harness-state@v2; before the move `binaryPresent` was `false` because the v1 probed schema required it, see "Spec defects" 2).
- The warning detail texts, the path and format placeholders for `unsupported` elements and the meaning of the order of `owners` are not fixed by the spec; the implementation uses short closed texts, the native path of the harness (or the empty string) and the sorted owner names.
- A refusal by rule M13 makes every default element refused, so no file is written when the project is a home.
- `crypto/sha256` and `os/user` (passwd home, M13) are the only members of the crypto and user families in `go list -deps ./cmd/aibox-harness`; the gate forbids the network, TLS, key and Docker families.
- Reading R30 (J-HS-09 (d), HS-064): the shared Feature library keeps the readable `rm -rf`. The search is a text heuristic for HS-064, which forbids deleting, emptying, chowning or rewriting the home volume, a bind home or a `stateDirs` path. The four removals are `af_cleanup` (the build temporary directory `$AF_TMP`, the apt lists `$AF_APT_LISTS/*`, the paths install.sh registered with `af_cleanup_path`) and the `ai/pi` private prefix `$AF_ROOT/usr/local/lib/aibox-pi`, which that Feature creates and replaces itself; none is under a home, a mount or a `stateDirs` path. An earlier spelling `rm -r -f` only dodged the text search and is reverted. `scripts/spec/check-harness-docs.py` allows exactly those four lines (file and text) and flags any other `rm -rf` in the owned Features and pages. The frozen offline journey J-HS-09 (d) searches by pattern and will report these lines until its test track records the same exclusion (as R27 for the starter).
- Reading SD-6 (example Features, HS-114, HS-121): the frozen `interfaces.json` `example.features` lacks `node/node`, but `ai/codex` and `ai/pi` require it (`requires`), so a build of the enumerated list fails with `DEPENDENCY_MISSING`. HS-114 and HS-121 (the example builds and inspects) win over the enumerated list. `examples/harnesses` therefore also selects `ghcr.io/projectious-work/aibox-features/node/node:1`, pinned and marked unpublished like the others, and its starter Dockerfile sets `ARG HARNESS=none` because `ai/codex` already installs codex. harness-state@v2 should add `node/node` to `example.features`.
- Empty array across runs (M6, HS-033): a user's empty array that aibox fills and later empties again is removed, since M6 keeps an array only when it was empty before the run. harness-state@v2 should say whether the array survives. CT-093's "equal to the settings-and-logging@v1 result" no longer holds literally once `harnessState` is always present (HS-091, D17); v2 should say so.
- The Feature marker file `/var/lib/aibox-features/<id>/version` of the shared library is written by both new Features like by every Feature; HS-118 "exactly one file" is read as one installed file besides the library marker.
- `tool-catalog@v1` is frozen: both owned Features are appended to the catalog at load time from `interfaces.json` `ownedFeatures`, and loading fails once the tool catalog gets an `ai/pi` row.

- Older suites validate `inspect` with the in-force schema (D17, same supersession mechanism as V1-07 D11): `RESULT_SCHEMA` of tests/acceptance/v1-06, the result-schema constants and labels of tests/acceptance/v1-07 (including the CT-093 check) and `scripts/verify-v1-03.sh` point to `spec/harness-state/v1/schemas/operation-result.schema.json`. Only schema paths and labels changed; the home-made validators of both suites gained `uniqueItems`, which that schema uses.

## 2026-12-09 Spec defects found

1. `merge-result.schema.json` limits `files[].harness` to the harnesses with a native target, yet HS-031 and J-HS-06 (g) require an `unsupported` element for `aider`, `copilot`, `opencode`, `hermes`, `tau` and `vibe`. The gate validates the schema only for supported harnesses.
2. The probed `harness-state` schema requires `binaryPresent` for `cursor` while the text confines it to container harnesses.
3. HS-097 (1 MiB definition) and the OPC-110 reader limit (2 MiB) differ; the projection enforced 1 MiB; harness-state@v2 (SD-3) sets 2 MiB everywhere and `MaxDefinitionBytes` is `2 << 20`.
4. J-HS-09 forbids "cryptography" packages while the markers need SHA-256.
5. The frozen manifest listed fifteen files that `.gitignore` hid (fixed by the integration owner).
6. (SD-6) `example.features` lacks `node/node`, which `ai/codex` and `ai/pi` require; read as in "Implementation readings", fix in harness-state@v2.

## 2026-12-09 Logbook

- 2026-12-05 merged `feat/v1-07-impl`; catalog, projection, goldens.
- 2026-12-05 inspect wiring; schematest gained `uniqueItems`.
- 2026-12-05 launcher, merge and `aibox-harness`; merge and path goldens pass.
- 2026-12-05 Features, example, documentation, gate script; npm lockfile generated from the registry (122 packages, `protobufjs` has an install script that `--ignore-scripts` skips).
- 2026-12-05 merged `origin/main` (moved freeze tag, environment-lifecycle spec).
- 2026-12-05 integration run 1: V1-06 and V1-07 suites re-pointed to the harness-state result schema; V1-07 6/6, V1-06 41/41, unit tests 44 and 192 pass on the gate binary.
- 2026-12-05 Integration run 1 at `6d36b84f` (integration owner `claude-opus-5-5`): gate passed; J-HS-02, 03, 05, 07 passed; test defects T1 (pi `--before` in the shared library, R23), T2 (`--log-file` outside the log directory, R24), T3 (duplicate-marker cases run jointly, R25), T4 (HS-113 one-row reading, R26), T5 (starter apt cleanup, R27); product defect P1 (older suites not re-pointed to the harness-state result schema, D17, as V1-07 D11). V1-06 14/41 and V1-07 4/6 on the new binary before P1.
- 2026-12-05 Integration run 2 at `9c9c8d2b`: gate passed; 8/9 V1-10 journeys, V1-07 6/6, V1-06 41/41; J-HS-08 test defects T6 (Cursor heading, R28) and T7 (`not published yet`, R29); unit test defect T8 (depended on the absent example).
- 2026-12-05 Integration run 3 at `fd194b43`: offline gate passed; **9 of 9** V1-10 offline journeys, **6 of 6** V1-07 and **41 of 41** V1-06 journeys on the gate binary (SHA-256 `7019e09f…`, `-trimpath`); harness unit tests 71 (V1-10), 192 (V1-07), 44 (V1-06) passed. Evidence: [`evidence/v1/V1-10-fd194b43/`](../../evidence/v1/V1-10-fd194b43/). Open spec defects of harness-state@v1 for the next version: merge-result harness enum lacks the unsupported harnesses; `binaryPresent` required for host-only cursor; HS-097 1 MiB vs OPC-110 2 MiB; J-HS-09 "cryptography forbidden" vs `crypto/sha256`. Next: independent verification, then the owner's linux/amd64 host run (J-HS-10..17). V1-10 also depends on V1-07, which closes first.
- 2026-12-05 Independent verification round 1 (sage, Opus) at `30b6ad11`: **ready after fixes**. Blocking: B-1/B-2 (readings R25/R24 had weakened J-HS-06(b) and J-HS-04(a)); H-1 (the example lacked `node/node`, SD-6); H-2..H-8 and W-1..W-4 in the host harness. Integration-owner decisions: SD-6 reading (frozen list plus `node/node`; `HARNESS=none`); H-8 is a test defect (codex not in `order` is `not_requested`); readable `rm -rf` restored on the four self-created paths, allowed by exact file and text in both the docs check and J-HS-09(d) (T9, R33).
- 2026-12-05 Integration run 4 at `1a7f1121`: 8/9 (J-HS-09(d), T9). Integration run 5 at `12b668c7`: gate passed; **9 of 9** V1-10, **6 of 6** V1-07, **41 of 41** V1-06 offline journeys; harness unit tests 82, 194, 46 passed; aibox SHA-256 unchanged `7019e09f…`. Evidence: [`evidence/v1/V1-10-12b668c7/`](../../evidence/v1/V1-10-12b668c7/).
- 2026-12-05 Move to harness-state@v2 (#539, `4c6b910f`): SD-2 (`binaryPresent` and `binaryVersionMatches` absent for `cursor` in `plan`, `plan --probe` and `inspect`), SD-3 (`MaxDefinitionBytes` 2 MiB; exactly 2 MiB accepted, 2 MiB + 1 refused by `inspect`, `plan` and `launch`); schemas, spec paths, `verify-v1-10.sh` (freeze manifest and tag `spec/harness-state/v2`), the docs check, the in-force result schema of the V1-06 and V1-07 suites and the Feature tooling name v2. Unit tests: SD-2, SD-3, the M11 row order against `fixtures/merge/unsupported-rows.json` and the M5 pi rename in both directions (both already conformed).
- 2026-12-05 Independent verification round 2 (sage) at `eebbe940`: **ready for host run**. The owner decided the open spec defects: harness-state@v2 now, SD-3 2 MiB everywhere. harness-state@v2 (SD-1 to SD-4, SD-6, SD-7) was reviewed in two rounds and frozen (#539, tag `spec/harness-state/v2`). Both tracks moved to v2 (product: cursor without binary members, 2 MiB for `inspect`, `plan` and `launch`; tests: v2 paths, J-HS-02 negatives, J-HS-07 cursor probe with an SD-2 mutation, J-HS-06(f) 2 MiB/3 MiB, J-HS-08 v2 registration and exact feature list).
- 2026-12-05 Integration run 6 at `c03f894b` (on harness-state@v2): gate passed; **9 of 9** V1-10, **6 of 6** V1-07, **41 of 41** V1-06 offline journeys; harness unit tests 88, 194, 46 passed; aibox SHA-256 `14ddf986…`. The verification gate had used its two rounds; the integration owner checked the v2 product delta (`probe.go` SD-2, `MaxDefinitionBytes = 2 << 20` with boundary tests). Evidence: [`evidence/v1/V1-10-c03f894b/`](../../evidence/v1/V1-10-c03f894b/). Next: the owner's linux/amd64 host run (J-HS-10..17).
- 2026-12-09 **Owner decision:** the host run J-HS-10 to J-HS-17 is skipped, and the phase merges on offline integration run 6 (`c03f894b`: 9 of 9 V1-10, 6 of 6 V1-07, 41 of 41 V1-06) and verification round 2 ("ready for host run"). main, with V1-07, V1-08 and V1-09, was merged in before the merge gate. The next V1-10 host run must cover J-HS-10 to J-HS-17. The run should use the harness at this branch's head; it was last reviewed at `b3942266`.
