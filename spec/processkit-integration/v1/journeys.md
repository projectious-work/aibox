# processkit integration: journeys (version 1)

Normative for what each journey does and expects. Offline journeys run in the
gate image with Python and the shell only: no Docker, no network and no Go
binary. Host journeys run on `linux/amd64` with Docker only and are the only
ones that need an engine; there are two. The content product of every journey
is the fixture Feature `pkfix`, not processkit.

## Common setup

- **Fixtures.** `fixtures/project` (definition with `workspace/runtime`, three
  harness Features and the project-local Feature `./pkfix`; user files
  `AGENTS.md` and `context/NOTES.md`) and `fixtures/project-harness-only` (the
  same without `./pkfix`). The Feature is in `fixtures/project/.devcontainer/pkfix`.
- **Offline merge driver.** `scripts/spec/check-processkit-fixtures.py` runs the
  frozen reference model of `harness-state@v2` (`harness_state_reference.py`)
  for owner `pkfix`, harnesses `claude` and `codex`, over a project with
  personal entries, a personal `permissions` member, an aibox-owned entry named
  `pkfix-gamma` and a personal entry named `pkfix-alpha`.
- **Stub helper.** A script named `aibox-harness` that writes its arguments to a
  file; `pkfix-merge.sh` runs with `PKFIX_HOME` set to a temporary directory.
- **Host isolation and canary** as in `interfaces.json` `hostIsolation`.

## Journeys

| ID | Kind | Covers | Steps | Expected |
|---|---|---|---|---|
| J-PK-01 | Offline | PK-132, PK-133, PK-134, PK-140, PK-167, PK-170 | (a) Compile every schema of `schemas/`. (b) Run `check-processkit-fixtures.py check`. (c) Read `interfaces.json` `gaps` and `overview.md` `Gaps`. | The goldens equal the reference output; every `valid` document validates and every `invalid` one is rejected by the frozen `managed-entries.schema.json`; every identifier PK-001 to PK-149 is either live or in `Retired identifiers`, none in both; each live requirement cites a journey and each journey lists exactly its requirements; the v0 ledger rows of the scope are covered; G1 says that inspect cannot list registered entries and that `harness-state@v3` is needed. |
| J-PK-02 | Offline | PK-002, PK-150, PK-151, PK-152, PK-168 | (a) Search `cmd/`, `internal/` and `features/` for `processkit`, case-insensitively, in file names and contents. (b) Search `spec/tool-catalog/v1/interfaces.json` and every directory of `examples/` the same way. (c) Compare `data.harnessState` of `fixtures/project` and `fixtures/project-harness-only` (cases of `fixtures/inspect/cases.json`). (d) Read `interfaces.json` `scope.removedByRedesign` and check that none of its items exists as a file, schema, option or command in the repository. | (a) and (b) only `internal/knowledge/manifest.go` (a topic name) matches; (c) the two states are equal, and no inspect member, operation, error code or `customizations.aibox` member was added; (d) none exists. |
| J-PK-03 | Offline | PK-065, PK-154 to PK-160, PK-162, PK-170 | (a) Read `devcontainer-feature.json` and the scripts of `pkfix`. (b) Validate `managed-entries.json` and `empty-entries.json` against the frozen schema and read their `owner`. (c) Run `pkfix-merge.sh` with the stub for each case of `fixtures/calls/cases.json`: `register`, `status`, `detach`, three harnesses, helper absent, no harness selected, `cursor` in the list, merge exit 3 and a bad mode. | (a) `postCreateCommand` is the register call, `installsAfter` names `workspace/runtime`, `install.sh` does not call `aibox-harness` and no script names a native file, `AGENTS.md` or `context/`; (b) owner `pkfix`, not reserved; (c) each case gives the `exit`, `argv` and `stderr` of the golden: one `merge` call with `--source`, `--project`, one `--harness` per harness, `--kind all` and `--format json` (`--dry-run` for status, the empty source for detach); helper absent and no harness exit 0 with one line and no call; `cursor` exits 2 with no call; exit 3 is passed on; a second `register` makes the same call. |
| J-PK-04 | Offline | PK-153, PK-156, PK-158, PK-159, PK-160, PK-162, PK-163 to PK-166 | For each scenario of `fixtures/merge/cases.json` (`register-and-rerun`, `edited-entry-kept`, `detach-keeps-personal`, `detach-keeps-edited`, `status-writes-nothing`) run the steps in order with the merge driver and compare per file the action and per entry the action and reason, and the digest of every file of the project after each step. | Every step equals its golden: the first `register` adds `pkfix-beta` and the hook, skips the personal `pkfix-alpha` with `name_collision` and the aibox-owned `pkfix-gamma` with `foreign_owner`; the second run is `unchanged` everywhere; an edited `pkfix-beta` is `user_edited` and kept by `register` and by `detach`; `detach` removes only unedited entries of `pkfix` and keeps the personal entries, the `permissions` member, `pkfix-gamma` of owner `aibox` and the personal hook; `status` writes nothing; `AGENTS.md`, `context/NOTES.md` and `.cursor/mcp.json` keep their digests in every step; no file other than the native harness files changes; no permission member is added; no value of an environment variable is written. |
| J-PK-05 | Offline | PK-114, PK-131, PK-134, PK-151, PK-160 to PK-162, PK-166, PK-167, PK-169, PK-132 | Build the v1 Hugo site. Read the pages of `docs.pages` and `overview.md`. Check that `roadmap.yaml` is unchanged. | The site builds; each page exists with its level-2 sections as headings with the anchors of `docs.markup`; every `requiredStatements` text is present; the recipe page holds the `devcontainer.json` snippet with a placeholder reference, the pin by tag or digest, the owner name and reserved names, the merge call from `postCreateCommand`, the detach and the status call; the v0 table has a row for each `v0Mapping` row; `overview.md` holds the proposed roadmap wording; `roadmap.yaml` is not changed by this version. |
| J-PK-06 | Host | PK-141, PK-142, PK-153, PK-155, PK-159, PK-163, PK-164 | Publish the aibox-owned Features of `fixtures/project` to the test registry and copy the project with the registry prefix replaced (as the host journeys of `harness-state@v2`); place a personal entry `mine`, a personal entry `pkfix-alpha` without marker, a personal hook and a `permissions` member in `.mcp.json` and `.claude/settings.json`, an entry in `.cursor/mcp.json`, and commit them; `devcontainer read-configuration`, `build`, `up`; `exec` as the remote user: `command -v aibox-harness`, read the harness files, `git status`, run `/usr/local/share/pkfix/pkfix-merge.sh register` again and `status`; read the recorder log. | The build and `up` succeed; the Feature ran its `postCreateCommand` (recorded as `postcreate_ran_merge`) so that `pkfix-beta`, `pkfix-gamma` and the hook carry the marker with owner `pkfix`; `pkfix-alpha` stays personal; the personal entries, hook and `permissions` member are unchanged; `.cursor/mcp.json`, `AGENTS.md` and `context/NOTES.md` are byte-identical; the second `register` changes no file; `status` lists the entries; the container has no runtime socket and the recorder log is clean. |
| J-PK-07 | Host | PK-002, PK-141, PK-142, PK-160, PK-164 | (a) In the container of J-PK-06 run `pkfix-merge.sh detach`, read the harness files, then remove `./pkfix` from the copy, rebuild and `up`. (b) Build and `up` the copy of `fixtures/project-harness-only`: `command -v` of the Feature's files, `ls /usr/local/share`, `aibox-harness plan --format json`, a `launch` of the first harness with a pseudo-terminal and `exit`; run `aibox inspect` on the host for both projects. | (a) the unedited `pkfix` entries and the hook are gone, the personal entries, `permissions` member and `pkfix-gamma` stay, and after the rebuild no `pkfix` part exists; (b) no content part exists, the harness starts, `data.harnessState` equals that of the project with the Feature, and no processkit file, process, mount or environment variable exists. |

## Coverage

- **Offline gate:** J-PK-01 to J-PK-05 (fixtures and ledgers; independence;
  the contract of a Feature; the merge guarantees with a third-party owner;
  documentation and the roadmap proposal).
- **Host runs, `linux/amd64` with Docker only** (`targets.hostRuns`): J-PK-06
  and J-PK-07. No host journey has run at the time of this draft.
- **Counts:** 5 offline and 2 host journeys.
- **Not verified in V1-15:** a real processkit Feature (none exists; the
  recipe uses a placeholder); that inspect lists registered entries (gap G1);
  conversion of v0 projects (V1-20); doctor findings (V1-16); attack-based
  proofs (V1-21); macOS, Podman, `linux/arm64` and remote daemon (V1-22).
