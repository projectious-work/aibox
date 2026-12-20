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
- D-4 (AU-084 against the audio guide) is untouched; the owner has been asked.
- Still open in the suite: `harness.*` of c15 and c16 is compared by shape (READINGS "Still compared by shape").

### For operator-interface@v5 (not drafted now)

- **OI-S1.** Name the `--runtime-context` of a real Docker engine (the fixtures say `fake`; the host script takes `--runtime-context NAME`, default `default`).
- **OI-S2.** `journeys.md` J-OI-02 says the local registry "lists `inspect_operation` and `refresh_workspace`" while `registry.absent` no longer holds `refresh_workspace` and the registry fixture also lists `check_workspace`; make the journey say what the fixtures say.
- **OI-S4.** `$id` and path prefixes of operator-interface@v4 carry the former `spec` prefix; v5 carries `docs/specs`.
