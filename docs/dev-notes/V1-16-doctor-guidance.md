# V1-16: doctor and task-sized guidance (implementation track, in progress)

Status: paused at the request of the coordinator (the move of `docs/specs/` to `docs/specs/` and of `docs/dev-notes/` to `docs/dev-notes/` is coming). Specs: doctor@v2, guidance@v2, operator-interface@v4.

## 2026-12-20 Trace (done)

- WP2 doctor: `internal/doctor` (pure core, closed registry of 45 codes, 27 golden cases), `internal/doctorfacts` (adapters: container, markers, cgroup, harness state, credentials by stat and access, anonymous registry read), `internal/usecase/doctor.go` (CheckWorkspace), `internal/lifecycle/ops_check.go` (CheckEnvironment), CLI `aibox doctor` (`cmd/aibox/doctorcmd.go`), MCP tools `check_workspace` and `check_environment`, human projection (`internal/output/doctor.go`), diagnostic settings resolution (`settings.ResolveDiagnostic`), seams under tag `drtest` (`internal/doctor/seam`, `internal/settings/seamenv_dr_on.go`).
- WP1 operator-interface@v4: existing suites re-pointed from v3 to v4; registry goldens, 7 schemas (check-result added), 28 resources, output schema of the check tools composed from the operation-core envelope and check-result.
- WP3 guidance: guide lint (`internal/knowledge/lint.go`, `lintprofile.go`, goldens pass), generator runs the lint (`Options.Lint`), 9 new guide pages, templates `feature` and `local-feature` (`templates/knowledge`), retained guides updated (operations, start, authority, lifecycle), `docs-site/guide-lint.json`, tests in `guidance_test.go` (catalog, task facts, retrieval 22 queries, index size, templates, the recipe followed literally with omission variants, finding tables).
- WP4 docs: `docs/doctor/{_index,findings,provenance}.md`, resources and operations pages, `examples/doctor-fault`, `scripts/verify-v1-16.sh` (extended).

## 2026-12-20 Readings and spec defects

- D-1: case c16 golden takes the selected Feature ids as a fact (`[]`) while its project selects two Features; `feature.installed` is dropped from that one comparison in `internal/doctor/golden_test.go`.
- D-2: static `harness.*` findings: DR-029 says passed/failed, all goldens show skipped `not_applicable` outside a container. Implemented: skipped outside the container, mirroring harness state inside.
- D-3: `grammar.json` is derived from per-command flags only, so lifecycle commands lack the global selectors (`--project` on `status`); the retained guide authority.md used it, so its example was changed to `aibox status --format json`.
- Container detection is `<root>/.dockerenv` only (doctor@v2 testSeams).
- A settings defect without a key (unknown environment name) is named by its source.
- `environment.drift` is realised from operation records (`CreationInput`), not an "input digest label".
- Guides front matter `examples:` entries are `run:` and `exit:` (my reading; no runner exists yet).
- The store catalog now reserves only sidebar, review, migration, latex, previews; the old v3 test that expected `doctor` reserved was changed to `sidebar`.

## 2026-12-20 Layout move (company standards v3.4.0)

origin/main (6f891ee14, #582) was merged, not rebased. The specs live in `docs/specs/`, the notes in `docs/dev-notes/`. The migration script `scripts/migrations/standards-v3-paths.py` rewrote the paths of the code, the tests, `lintprofile.go`, `store.source.json` and the gate script; its `--check` is clean. The gate script now uses `scripts/lib/frozen-spec.sh`. The knowledge store was regenerated; nothing below `docs/specs/` differs from main.

## 2026-12-20 Further readings and defects

- Container detection: doctor@v2 testSeams says `inContainer` is "create <root>/.dockerenv" and DR-029 "present if and only if". `/run/.containerenv` (Podman) is therefore NOT read; `TestInContainerIsTheDockerenvFileAlone` fixes this. Supporting Podman needs a contract change in doctor@v2.
- D-4 (spec conflict, open): `tests/acceptance/v1-14` J-AU-11 now compares with the registries of operator-interface@v4 (as asked). Two checks, "knowledge: no tool or resource mentions audio" and "local: ...", fail because v4 lists the guide `aibox://guides/v1/audio` (AU-084 predates guidance@v2). I did not loosen the test of the V1-14 suite. The coordinator has to decide: exempt exactly that one resource in the test, or amend AU-084. The third failed check of that journey is only the missing `--aibox-audio-test` input of my run.
- The 16 findings per code, 256 files and 1 MiB limits are proven by the golden and core tests of `internal/doctor`; the adapter test covers links out of the project and a 3 MiB file.

## 2026-12-20 Tests added in this step

`cmd/aibox/doctor_test.go` (read-only by tree hash, hostile project, p43, p44), `doctor_release_test.go` (release build refuses every `AIBOX_TEST_` name), `doctor_online_test.go` (tag `drtest`: registry host and CA seam, anonymous request), `guide_examples_test.go` (the `examples:` lines and fenced `aibox` lines of the guides, GD-024), `internal/doctorfacts/{registry,facts}_test.go`. The `check_environment` seam wiring of the MCP root is reviewed in `internal/mcpserver/operator.go` and has no own online test.

## 2026-12-20 Open work

1. Gate results: see the logbook below.
2. D-1 to D-4 wait for the coordinator.

## 2026-12-20 Logbook of the gates

On the merged tree in the gate image: `go vet ./...` and `go vet -tags drtest ./...` clean; `go test ./...` and `go test -tags drtest` for cmd/aibox, doctor, doctorfacts and settings pass; `go test -race` passes for cmd/aibox, doctor, doctorfacts, lifecycle, mcpserver, knowledge, output, settings and usecase; `scripts/verify-v1-16.sh --no-chain` exit 0 (check-specs: 91 known errors, none new); `scripts/verify-v1-19.sh` exit 0 (10 journeys passed, 4 not run: host journeys). `python3 .standards/standards.py sync` was needed once in the fresh worktree to create the ignored generated views. J-AU-11 of the V1-14 suite fails on D-4 (see above).

## 2026-12-20 Integration 1 with the acceptance suite

The suite of the tests track (tests/acceptance/v1-16) was brought in and run in the gate image: 22 of 41 journeys passed at first, 37 after the corrections (suite defects in tests/acceptance/v1-16/READINGS.md, "Integration of V1-16"; product defects: definition above 1 MiB is unavailable probe_failed (DR-053), the human note about --online (DR-012), storegen without the lint for a foreign manifest, guide statements of actor, expected result and activation (GD-012), "reserved" in interfaces/resources.md). Four journeys fail on specification defects (D-1, DR-S8, GD-S5, OI-S3) and keep failing; `scripts/verify-v1-16.sh` therefore exits 1 at the suite step. The proposals are in reviews/v116-int1-triage.md of the coordinator. D-1 to D-4 stay open; D-4 (J-AU-11 of V1-14) is not touched.

## 2026-12-20 doctor@v2 and guidance@v2

doctor@v2 and guidance@v2 (frozen 2026-12-20, tags `spec/doctor/v2` and `spec/guidance/v2`) are decisions of the integration owner under the owner's delegated approval of 2026-12-04, not answers of the owner, who may veto them. This branch builds on them; v1 stays frozen.

- Settled by v2: D-1 (c16 facts), D-2 (DR-029), DR-S1 to DR-S9, D-3, GD-S1 to GD-S5. Product changes with a test that failed before: an `unknown` credential source carries the mount source as written (`internal/doctorfacts`), a rejected invocation layer keeps a valid `--format` and `--log-format` (`internal/settings`), the lint grammar gives lifecycle commands the selector flags (`internal/knowledge`), `examples` of a guide is a list of `command` and `exit`. The c16 exception of `internal/doctor/golden_test.go` is gone.
- OI-S3 is a reading, not a defect: OI-053 and OI-067 give `sourceDigest` to guides and schemas only, so the J-OI-05 check of the product resource was a suite defect (class b, READINGS IN-13).
- D-4 (AU-084 against the audio guide): **decided** by the owner on 2026-12-20: the read-only audio guide is allowed. audio-bridge@v2 (tag `spec/audio-bridge/v2`, commit 85eb6f98a) is merged into this branch; the J-AU-11 check of the V1-14 suite accepts the guide entry `aibox://guides/v1/audio` as the only mention of audio (two negative controls), and `scripts/verify-v1-14.sh` also checks the freeze of version 2.
- Still open in the suite: `harness.*` of c15 and c16 is compared by shape (READINGS "Still compared by shape").

### For operator-interface@v5 (not drafted now)

- **OI-S1.** Name the `--runtime-context` of a real Docker engine (the fixtures say `fake`; the host script takes `--runtime-context NAME`, default `default`).
- **OI-S2.** `journeys.md` J-OI-02 says the local registry "lists `inspect_operation` and `refresh_workspace`" while `registry.absent` no longer holds `refresh_workspace` and the registry fixture also lists `check_workspace`; make the journey say what the fixtures say.
- **OI-S4.** `$id` and path prefixes of operator-interface@v4 carry the former `spec` prefix; v5 carries `docs/specs`.

## 2026-12-20 doctor@v3 (Part B: the product and the suite follow the verification report)

doctor@v3 (tag `spec/doctor/v3`) is a decision of the integration owner under the delegated approval of 2026-12-04, not an answer of the owner. The independent verification (`v116-verify-r1`) found blockers, majors, minors and 25 surviving mutants. The rule that governs all corrections: **what doctor did not look at or could not read is `unavailable` or `skipped` with the true reason, never `passed`.** Each product change below has a test that failed on `b408af242` (the head before this step) and passes now; the baseline was checked in a copy of that tree.

| Finding | Change | Test that failed before |
|---|---|---|
| F1 | `feature.dependencies`: three-colour search that visits each Feature once (40 Features with every dependency took minutes) | `internal/doctor` TestDependenciesAreLinear, TestCycleIsFoundOnce |
| F2 | `internal/jsonc`: one depth check (limit 10000, in one place) before every parse of JSON with comments, 9 sites including `inspect_workspace` | eight `deep_test.go` files (stack overflow), `internal/jsonc/jsonc_test.go` |
| F3, F4 | a probe that cannot be read is `unavailable`, not `passed`: manifests, catalog, install files, records, metrics, `oom_kill` | `findings_test.go` (unexamined manifest, unreadable catalog, unread metric) |
| F5 | `feature.lock-current` never passes: nothing compared is `skipped` | TestLockCurrentNeverPasses |
| F6, F17 | each probe, child process and registry request has its own 5 second bound, the run goes on and the findings made are kept; a request is not started where the remaining time is shorter than its bound | `cmd/aibox/doctor_probes_test.go` (hung probes), `registry_v3_test.go` (slow registries) |
| F7 | `Facts.OwnContainer` and the `feature.installed` rule of DR-077: only where the record is defined and only in the container of this project | TestInstalledOnlyWhereDefined, facts tests |
| F8 | the same, in `golden_test.go` through the stand-in of `lib/aibox-feature.sh` | goldens c02, c15, c35 |
| F9 | registry client: https only, no redirect with userinfo or to another host, at most 2 redirects, no Referer, TLS 1.2 or later, manifest 64 KiB, digest and schema checked, proxy variables read on each call | `registry_v3_test.go` (one test for each registry-client mutant) |
| F10 | token flow: one anonymous token for each reference after a 401 with a Bearer challenge; realm on the same host, https, no userinfo, scope pull on the repository, 16 KiB, in memory, never logged; foreign realm is `registry_auth_required`; one retry | `TestTwoReferencesOfOneRegistryEachHaveTheirOwnToken`, token refusal table, suite journey J-DR-12 (two public references of one registry, each with its own token) |
| F11 to F16 | build inputs at the top level and in `build`, `source` and `src` in a mount, a dangling link, a control character in a path is `<invalid>`, sibling prefix of the project root, a file counted once, the record store opened with `O_NONBLOCK`, a damaged record counted | `findings_test.go`, `osproject_test.go`, `record_fifo_test.go` |
| F13, F14, F18 | a reference with `..` is invalid; JSONC in a local manifest is accepted as the Dev Container CLI accepts it; the Dev Container CLI is checked in `tools/vendor` | `findings_test.go` |
| F19 | guide texts: `audio.delegated` is `skipped delegated`; `feature.installed` outside a container is `unavailable not_in_container`; the JSON of doctor is in the order of the registry and only the human form sorts | store regenerated, J-GD-02/05/08, J-OI-07 |
| F20 | guide lint: autolinks before raw HTML, reference links, continuation lines, command prefixes | `internal/knowledge/lint_test.go` |
| F21 | suite: J-DR-05 runs each case under strace (writes, changes of the file system, credential files, network), the time bound is judged as stated (500 ms plus the cost of a trivial process measured at the same moment), the five feature codes of c15, c16 and c25 are compared by status and reason, the site is built once for J-DR-17, J-GD-10 and J-OI-25 | `tests/acceptance/v1-16/dr16/straced.py` |
| F22 | the two walks of redaction are one (`doctorfacts.Redact`) | `internal/usecase/doctor_test.go` |
| F24 | architecture pages and `docs/architecture/catalog.json` name the doctor, its registry client and `internal/jsonc` (AR-052) | `check-architecture.py` and its self-test |

### Mutants of the review (25 survivors)

Killed by a test that fails when the mutation is applied by hand: m04, m09 (thresholds at the edge), m06 (local escape), m11 (pinned digest), m13, m14 (sibling prefix), m15, m16 (customization schema), m17 (a credential FIFO is never opened), m21, m23, m24, m25, m26, m28, m29, m30 (`settings` order, selection defects, rejected layer left out), m31 (every hidden character), m33 (link to a directory), m34 (human order), m36 (redaction of `check_workspace`), m38 (an endpoint that is not `unix://`), m39 (drift judged only with a known creation record), m41 (digest of a project without a definition).
Equivalent: **m12.** A prior `Lstat` of the same path has refused every link and every other type, so the open that the mutation changes can only open a regular file; there is no window to exploit that a test could reach, as the path cannot change type between two calls of one run without another writer, and the read-only rule of doctor already treats a changed tree as a changed input.
The mutations of the review were applied again by a script in a scratch copy of the tree (one exact replacement for each mutant, the Go tests of the packages named in the table, the tag `drtest`): all 24 mutants of this list fail a test of the product (the 25th, m12, is the equivalent one); among them m11, m13, m26 and m30, which first survived and were then given a strict test (m11: the first test had a wrong condition; m13: the test used the constant of the product; m26: the scheme check can only be told from the host check where one port serves http and https; m30: only an environment file keeps assignments made before the defect, so the test needs one). m12 is equivalent and not run. The script is not part of the repository; the mutations that the review made on the knowledge store, the output and the use case (m31, m33, m34, m36) are in the same list. The mutants of the review that were killed already in its first run (m01 to m03, m05, m07, m08, m10, m18 to m20, m22, m27, m32, m35, m37, m40) were not run again.

### Deviations from the reference model and from the goldens, to be settled in doctor@v4

- `feature.lock-current` where nothing was compared and nothing failed is `skipped not_applicable` in the product; the reference model says `passed`. DR-023 and the principle above conflict; no golden covers it.
- `feature.options` with nothing checked is `not_applicable` (golden c33), where a strict reading of DR-072 asks for `prerequisite_failed`; the product follows the golden.
- `runtime.engine` may say `unresponsive` (a probe that reached its bound); the reference model knows only `up` and `down`.
- The reference model and the product share the assumptions of the same author; the independent check is the suite and the goldens of the spec, not the reference model.
- doctor@v3 says in words that the probe codes of a container come from the probe (IN-20), and the stall journey no longer expects exit 124: with `--timeout` shorter than the probe bound no probe is started, with the default every probe is bounded by itself, so the run answers `succeeded` with the findings made. 124 stays the answer where the use case itself overruns; that is covered by the tests of `usecase.Execute` and not by a journey (DR-044 has two sentences that do not meet).

### For operator-interface@v5 (F23, recorded, no product change)

With an unknown key in the user settings file the CLI doctor reports `settings.resolve` failed, while `aibox mcp serve` does not start, so `check_workspace` cannot report it. The v4 contract gives the diagnostic resolution to the command doctor only. v5 should say whether the MCP server starts with a defective settings file.

### Left for the next version of the guidance contract

The guide lint still does not look at inline commands outside code fences, at fences without a language, and at injection phrases that span lines; the contract says so for none of them yet.

### D-4 and the V1-14 suite (2026-12-20)

audio-bridge@v2 is merged (no fetch; the object was in the shared repository). The suite of V1-14 compares J-AU-11 with the goldens of `operator-interface@v4`, accepts as the one mention of audio the guide entry (URI, name, title, description) and fails any other (an audio tool, a second audio resource, a template, a changed member); reading the guide starts no process and writes no file beyond what starting the server writes. READINGS R-I6a and R-I6b of `tests/acceptance/v1-14`. `operator-interface@v5` and `guidance@v3` are implemented with V1-20, not here.
