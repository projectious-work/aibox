# V1-16: doctor and task-sized guidance (implementation track, in progress)

Status: paused at the request of the coordinator (the move of `docs/specs/` to `docs/specs/` and of `docs/dev-notes/` to `docs/dev-notes/` is coming). Specs: doctor@v1, guidance@v1, operator-interface@v4.

## Trace (done)

- WP2 doctor: `internal/doctor` (pure core, closed registry of 45 codes, 27 golden cases), `internal/doctorfacts` (adapters: container, markers, cgroup, harness state, credentials by stat and access, anonymous registry read), `internal/usecase/doctor.go` (CheckWorkspace), `internal/lifecycle/ops_check.go` (CheckEnvironment), CLI `aibox doctor` (`cmd/aibox/doctorcmd.go`), MCP tools `check_workspace` and `check_environment`, human projection (`internal/output/doctor.go`), diagnostic settings resolution (`settings.ResolveDiagnostic`), seams under tag `drtest` (`internal/doctor/seam`, `internal/settings/seamenv_dr_on.go`).
- WP1 operator-interface@v4: existing suites re-pointed from v3 to v4; registry goldens, 7 schemas (check-result added), 28 resources, output schema of the check tools composed from the operation-core envelope and check-result.
- WP3 guidance: guide lint (`internal/knowledge/lint.go`, `lintprofile.go`, goldens pass), generator runs the lint (`Options.Lint`), 9 new guide pages, templates `feature` and `local-feature` (`templates/knowledge`), retained guides updated (operations, start, authority, lifecycle), `docs-site/guide-lint.json`, tests in `guidance_test.go` (catalog, task facts, retrieval 22 queries, index size, templates, the recipe followed literally with omission variants, finding tables).
- WP4 docs: `docs/doctor/{_index,findings,provenance}.md`, resources and operations pages, `examples/doctor-fault`, `scripts/verify-v1-16.sh` (extended).

## Readings and spec defects

- D-1: case c16 golden takes the selected Feature ids as a fact (`[]`) while its project selects two Features; `feature.installed` is dropped from that one comparison in `internal/doctor/golden_test.go`.
- D-2: static `harness.*` findings: DR-029 says passed/failed, all goldens show skipped `not_applicable` outside a container. Implemented: skipped outside the container, mirroring harness state inside.
- D-3: `grammar.json` is derived from per-command flags only, so lifecycle commands lack the global selectors (`--project` on `status`); the retained guide authority.md used it, so its example was changed to `aibox status --format json`.
- Container detection is `<root>/.dockerenv` only (doctor@v1 testSeams).
- A settings defect without a key (unknown environment name) is named by its source.
- `environment.drift` is realised from operation records (`CreationInput`), not an "input digest label".
- Guides front matter `examples:` entries are `run:` and `exit:` (my reading; no runner exists yet).
- The store catalog now reserves only sidebar, review, migration, latex, previews; the old v3 test that expected `doctor` reserved was changed to `sidebar`.

## Open work

1. Tests of the adapters not yet written: read-only proof by hashing, bounds (256 files, 1 MiB, 16 per code), operator-context test with the lifecycle fakes (parity p43, p44 are not run), `drtest` seam wiring of the registry host/CA in the composition roots, release build refusing `AIBOX_TEST_` names (the gate script asserts it, no Go test yet), running the `examples:` lines of the guides.
2. `check_environment` flow is untested end to end; the `--online` registry path is untested.
3. Run `scripts/verify-v1-16.sh --no-chain` on a clean committed tree (never run; the script was written last), then `scripts/verify-v1-19.sh`, and fix what they report.
4. Dev-note sections still to fill: logbook with gate results.
5. After the move on main: rebase, update paths `docs/specs/` to `docs/specs/` and `docs/dev-notes/` to `docs/dev-notes/` in code (`internal/knowledge/lintprofile.go`, `store.source.json`, tests, scripts/verify-v1-16.sh, doctor tests), regenerate the store with `go run ./internal/knowledge/cmd/storegen`.
