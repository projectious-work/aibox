# Readings of processkit-integration@v1 by the V1-15 tests

The suite follows `docs/specs/processkit-integration/v1`. Requirement text beats fixtures; where they disagree the tests follow the requirement and a SPEC DEFECT entry records it. Where the text is exact the tests follow it and no entry appears here.

## Readings

| ID | Req | Reading |
|---|---|---|
| R-PK-1 | CF-1, PK-114..117 | The Feature `pkfix` is checked as shipped in `fixtures/project/.devcontainer/pkfix/`. Merge, calls and inspect goldens are regenerated from the frozen reference model `scripts/spec/harness_state_reference.py` and compared byte for byte (rows and digests). |
| R-PK-2 | schemas | The schema documents are validated with the suite's own stdlib validator (`pk15/schema.py`, with `oneOf`). `check-processkit-fixtures.py` (a uv script needing jsonschema) runs only when `uv` exists; a non-runnable result is a note, not a failure. |
| R-PK-3 | PK-002, J-PK-02(b) | The tool catalog and the examples must not name processkit. The one allowed text is the schema-derived comment line directly before the identifier `processkit_mcp_python_warn` (see SD-2). |
| R-PK-16 | PK-150, J-PK-02 | PK-150 and J-PK-02 (a), (e), (f) are read as `processkit-integration@v2` states them: exception (4) for the v0 migration, with the files and patterns of its `interfaces.json` `independence`. The rest of the suite follows version 1. |
| R-PK-4 | PK-002 | "No inspect member added" is tested as: the `data` member set equals the set of `examples/harnesses`, plus the freeze checks on the other specs; the real `aibox inspect` output on both fixture copies equals the goldens. |
| R-PK-5 | PK-17x docs | Each documentation section of `docs.pages` is checked by the keywords of `SECTION_WORDS` in `pk15/j_docs.py` and by the required statements of the spec; backticks and emphasis are removed before comparing. |
| R-PK-6 | docs v0 table | A table row stands for a `v0Mapping` row when it holds the v0 text (markdown `\|` unescaped) or all its key tokens (`[table].key`, file names, `aibox.lock`). |
| R-PK-7 | CF-7, PK-159 | The real `aibox-harness merge` is compared by meaning: JSON and TOML are parsed and compared as data; TOML fence lines compare as a set. Actions and reasons are exact; non-native file digests are exact. A second registration must also change no file byte for byte. |
| R-PK-8 | HS rows | Extra `unsupported` or `not_selected` rows are tolerated only for harnesses that the definition does not include. |
| R-PK-9 | CF-4 | The helper is absent in every mode (postcreate, register, status, detach): the script exits 3 when `aibox-harness` is not on PATH, except that postcreate reports one line on stderr and exits 0 (PK-174). The stub records argv and the call count. |
| R-PK-10 | PK-166 | Owner names are tested with `acme-docs`, `x`, a 32-character name and `pk-9`; the marker owner is the name the Feature passes, nothing else. |
| R-PK-11 | PK-165 | "No permission member" means no new `permissions`, `allow`, `deny`, `ask`, `approval`, `sandbox`, `trust` or `network` key anywhere in a native file, and an existing `permissions` member is unchanged. |
| R-PK-12 | PK-163 | The env value is never written: the token `PKFIX_TOKEN=TOKEN_VALUE` is set in the environment of the real merge and must appear in no file. |
| R-PK-13 | roadmap | `roadmap.yaml` is JSON. The demo `run` is compared by its command (see SD-3); `expect` is the text of overview.md. |
| R-PK-14 | docs | The `now` text of the product deltas is checked by key phrases, not whole sentences. |
| R-PK-15 | ledger | Retired identifiers are looked for only in requirement rows and in the journeys Covers column (see SD-1). |
| R-PK-H1 | J-PK-06 | The disposable project copy is made world-writable so that the container user (uid 1000) can write it whatever host uid owns it. |
| R-PK-H2 | J-PK-06 | `postcreate_project_is_workspace` is shown by the native files appearing in the workspace and in no other directory. |
| R-PK-H3 | cleanup | An image is removed only if it was absent before the run, no container uses it, and it is named for this run, is the pinned base of the fixture Dockerfile, or was built by the Dev Container CLI. A container is removed only if its full ID is in the ledger and its label carries the run ID. Volumes come from ledger containers' mounts and go last. |
| R-PK-H4 | J-PK-06 | `status` listing the entries is recorded with `recordOnly`, because the schema gives the check ids but not the output form of status. |
| R-PK-H5 | J-PK-07 | `harness_only_has_no_content_parts` runs nine probes (file, executable, process, mount, env, search of `/usr/local`, `/opt`, `/etc`); the host `aibox inspect` of both fixture projects must give equal `harnessState`. |
| R-PK-H6 | J-PK-07 | J-PK-07 continues in the container and project copy of J-PK-06; it is refused when selected alone. |
| R-PK-H7 | host | `aibox lifecycle` does not exist yet (V1-08), so the container is built with the Dev Container CLI 0.89.0 only; the Features are published to a local `registry:2` pinned by digest and the project copy has the registry prefix substituted. |
| R-PK-H8 | host | `tests/acceptance/run-orbstack-amd64.sh` needs no change: it derives `tests/acceptance/<phase>/run-host.sh` from the phase and forwards `--output`. `run-host.sh` runs the selftest first. |

## SPEC DEFECT entries

| ID | Where | Defect and reading |
|---|---|---|
| SD-1 | overview.md | Non-normative text cites retired `PK-065` (Q9 row) and `PK-134` (v0 handoff line). Not a failure; J-PK-01 notes it. |
| SD-2 | journeys.md J-PK-02(b) | Forbids any "processkit" mention in `examples/`, yet the examples carry the schema-derived comment "ProcessKit MCP Python process count" before `processkit_mcp_python_warn`. Reading R-PK-3. |
| SD-3 | roadmap `roadmapWording.demoRun` | Has a parenthetical gloss "(same harnessState as the harness-only project)" that is not part of the command in `roadmap.yaml`. The command before the parenthetical is compared. |
| SD-4 | docs.pages vs knowledge store | The guide `processkit` needs the sections snippet, pin, forks, owner_and_merge, first_run, detach_first, status and trust, but `internal/knowledge` (`GuideSections`, storegen) requires exactly applies-to, prerequisites, procedure, validation, undo, related for every guide. The implementation must resolve the conflict (storegen or the section list). |
