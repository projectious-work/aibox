# processkit integration: requirements (version 2)

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go
executable (`inspect`, `mcp serve`). "`aibox-harness`" is the container-local
executable of `harness-state@v2`. A "content Feature" is a third-party Dev
Container Feature that installs a content product (processkit, or any other)
and is built and released by its publisher. "processkit" is the worked example;
the fixture product `pkfix` stands in for it in every journey. "Owner" means the
owner name of `harness-state@v2` managed entries. Names in `code` refer to
`interfaces.json` unless a file is named. IDs are never reused.

## Precedence and reading rules

- `interfaces.json` and the schemas prevail over this file and over
  `journeys.md`. A difference is a specification defect fixed in the next
  version of this specification.
- This version supersedes the first draft, which specified an aibox-owned
  installer, Feature, pin and lock for processkit. The owner decided on
  2026-12-12 that aibox has no processkit-specific code (`overview.md`). The
  identifiers of the first draft are kept as a ledger in the last section; none
  is reused, and the two that changed meaning (PK-065, PK-134) are retired.
  Kept with revised text: PK-002, PK-114, PK-131, PK-132, PK-133 and the
  identifiers PK-140, PK-141 and PK-142.
- The statement of `docs.requiredStatements` that the v0 keys of
  `[processkit]` are not read by aibox v1 means that they configure nothing:
  `aibox migrate` reads them only to report them, under exception (4) of
  PK-150.
- Column **Source** names the part of the v1 product description (or the
  ledger) that a requirement restates or tightens: **11** is
  `docs/product/v1/11-workspace-experience.md`; **12** is
  `12-migration-and-state.md`; **13** is `13-security.md`; **19** is
  `19-configuration-realization.md`; **01** is `01-product.md` (R-BOUNDARY);
  **08** is `08-native-artifacts.md`; **AC-PK** is `05-acceptance.md`; **HS**
  names a requirement or rule of `harness-state@v2`; **CF** names a rule of the
  contract (`interfaces.json` `contract`); **CFG** names rows of
  `ledger/v0-parity/configuration.json`; **Owner** is a decision of the owner
  (`overview.md`).
- Column **Verified by** names a journey of `journeys.md`.
- A requirement marked ** depends on the open round 2 owner question.
- Qualification covers `linux/amd64` with Docker only (`targets.qualified`).
  Every other target is untested until V1-22.
- V1-08 (lifecycle commands) is not available. No requirement of this version
  needs `build`, `up`, `exec`, `stop`, `remove` or `rebuild` of aibox; host
  journeys use the pinned Dev Container CLI and native `docker`.

## Independence

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-002 | A workspace whose definition holds no content Feature (a harness-only workspace) shall work unchanged: it shall hold no processkit file, executable, process, mount or environment variable that aibox put there, and `aibox inspect` shall give it the same `data.harnessState` and the same members as before this version. | AC-PK ("no mandatory processkit files/services/hooks"); 11 | J-PK-02, J-PK-07 |
| PK-150 | aibox shall contain no code that installs, configures, pins, locks or integrates processkit, and no processkit Feature, option, schema, executable or installer interface: no file of `cmd/`, `internal/` or `features/` shall name processkit, except (1) the knowledge topic `processkit` and its generated store files (`internal/knowledge/`), (2) the identifier `processkit_mcp_python_warn` of the frozen diagnostics warning, (3) the docs recipe, and (4) the v0 migration, solely to read and report the v0 configuration as `v0-migration@v1` states, in `internal/migrate/definition.go`, `internal/migrate/plan.go`, `internal/migrate/data/interfaces.json`, `internal/migrate/data/v0-derived.json`, `internal/migrate/data/v0-mapping.json`, the `_test.go` files of `internal/migrate/` and `internal/migrate/testdata/` (the command `aibox migrate` prints that report; no file of `cmd/` names processkit). Exception (4) allows no installing, configuring, pinning, locking, downloading or integrating of processkit: a Feature reference shall be written only where the decisions file supplies it, none shall be invented (`v0-migration@v1` MG-051), and the files that it names, other than tests and test data, shall hold no processkit URL, Feature or registry reference, archive name, version or digest and shall import no network or subprocess package. `tool-catalog@v1` shall hold no processkit Feature. | Owner D-OWN-1, D-OWN-4; 01 (R-BOUNDARY); 11; operator-interface@v1 store.reserved; workspace-customization@v1; v0-migration@v1 MG-020, MG-040, MG-051, MG-065 | J-PK-02 |
| PK-151 | aibox shall not build, fetch, verify, pin or install a content Feature beyond what the Dev Container CLI does for every Feature, and shall run no content-product installer. | Owner D-OWN-1; 13 | J-PK-02, J-PK-05 |
| PK-152 | This version shall add no member to `customizations.aibox`, no member to the inspect result, no operation, no error code and no MCP tool. | Owner D-OWN-1; operation-core | J-PK-02 |
| PK-153 | aibox, including `aibox-harness merge`, shall never write `AGENTS.md`, `CLAUDE.md`, `context/` or any other file of a content product; a merge shall change no file other than the native harness files of `harness-state@v2`, and a file that it does not target shall keep its bytes. | Owner D-OWN-1; 11; HS merge M7 | J-PK-04, J-PK-06 |

## The contract of a third-party content Feature

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-154 | A content Feature shall choose one owner name that matches `^[a-z][a-z0-9-]{0,31}$`, is not `aibox` or `migration`, and is `processkit` only for the processkit Feature. (CF-1) | HS owner; Owner | J-PK-03 |
| PK-155 | A content Feature shall register its MCP servers and hooks only by running `aibox-harness merge --source FILE --project DIR --kind all --format json` (and `--dry-run` for status), from a `postCreateCommand` declared in its `devcontainer-feature.json`, never from `install.sh`, and shall declare `installsAfter` for `workspace/runtime`. (CF-2) | HS merge; 11; Owner | J-PK-03, J-PK-06 |
| PK-156 | The source document of a content Feature shall validate against `harness-state@v2` `managed-entries.schema.json`, shall have the owner of PK-154, shall name environment variables only, shall hold no permission, allow, deny, approval, sandbox, trust, network, header or value member, and shall give every `mcpServers` and `hooks` entry a non-empty `harnesses` list without `cursor`. (CF-3) | HS-057; 13 | J-PK-03, J-PK-04 |
| PK-157 | When `aibox-harness` is not on `PATH` the registration call of a content Feature shall print one line on stderr and exit 0. (CF-4) | 11 (processkit optional); 13 (fails visibly) | J-PK-03 |
| PK-158 | A content Feature shall not write the files that `aibox-harness merge` owns (`.mcp.json`, `.claude/settings.json`, `.cursor/mcp.json`, `.cursor/hooks.json`, `.gemini/settings.json`, `.codex/config.toml`, `.codex/hooks.json`, `.continue/mcpServers/*.json`, `.pi/mcp.json`) other than through the merge, shall not write the project definition, `customizations.aibox`, `aibox.lock` or `.devcontainer/devcontainer-lock.json`, shall edit no entry that it does not own, and should put other files in a harness directory under a path namespaced by its owner name and never below `.cursor/`. (CF-6) | HS merge M5, M6; 08 | J-PK-03, J-PK-04 |
| PK-159 | Running the registration again with nothing changed shall change no file (`unchanged`); a Feature shall not make the second run differ. (CF-7) | HS merge M8 | J-PK-03, J-PK-04, J-PK-06 |
| PK-160 | A content Feature shall ship a detach call that runs the same merge with an empty source of its owner; the documentation shall tell the user to run it before removing the Feature from the definition. (CF-8) | HS merge M6; 12 | J-PK-03, J-PK-04, J-PK-05, J-PK-07 |
| PK-161 | The documentation shall tell the user to reference a content Feature by version tag or, better, by digest (`@sha256:`), and shall state that aibox does not resolve or verify it. (CF-10) | 13 (pin, verify); Owner D-OWN-1 | J-PK-05 |
| PK-162 | A content Feature shall ship a read-only status call that runs the same merge with `--dry-run` and its own source, and the documentation shall name it as the way to list a Feature's entries until the gap G1 is closed. (CF-9) | HS merge M10 | J-PK-03, J-PK-04, J-PK-05 |

## Guarantees of aibox to a content Feature

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-163 | An entry of the same name that the user wrote (no marker) shall never be replaced by a content Feature's registration (`skipped`, `name_collision`); an entry of another owner shall not be replaced (`foreign_owner`); an entry that the user edited shall not be replaced (`user_edited`); this shall hold for the owner `pkfix` as it does for `aibox`. | HS merge M5; 11 | J-PK-04, J-PK-06 |
| PK-164 | A merge with an empty source of the Feature's owner shall remove only the unedited entries and hooks of that owner and shall keep every personal entry, every entry of another owner, every edited entry and every member that is not an entry (such as a `permissions` member). | HS merge M6, M7; 12 | J-PK-04, J-PK-06, J-PK-07 |
| PK-165 | The merge shall write no permission, allow, deny, ask, approval, sandbox, trust or network member and shall write no value of an environment variable. | HS-057; 13 | J-PK-04 |
| PK-166 | The merge shall accept any owner name that matches the pattern of PK-154 without a change to `aibox-harness`, and the documentation shall state the reserved names and that uniqueness among publishers is by convention. | HS owner; Owner | J-PK-04, J-PK-05, J-PK-06 |
| PK-167 | The specification shall state that inspect cannot show the registered entries and their owner because `harness-state@v2` makes inspect static, that this needs `harness-state@v3` (owner decision D-OWN-3: not in V1-15), and shall give the interim of PK-162. | HS inspection.static; Owner | J-PK-01, J-PK-05 |
| PK-168 | A content Feature in the definition shall not change `data.harnessState`, the inspect schema or any other inspect member: the real `aibox inspect` and `inspect_workspace` of `fixtures/project` and of `fixtures/project-harness-only` shall give equal `data.harnessState` and the same member set of `data`. | HS inspection; Owner D-OWN-1 | J-PK-02 |

## Documentation and migration

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-114 | The documentation shall state that Feature entries are not written to Cursor files because Cursor runs on the host. (Q9) | HS cursorHostNote; 13 | J-PK-05 |
| PK-131 | The documentation site shall publish the pages of `docs` with their sections and the `requiredStatements`, including the guide `processkit` (the knowledge topic that `operator-interface@v1` reserves for V1-15) whose source is the recipe "Add processkit (or another content product) as a Dev Container Feature" with the `devcontainer.json` snippet, the pin and the lockfile, forks, the owner name, the merge call from `postCreateCommand`, the detach and the status call, and the trust statement; it shall build with the pinned Hugo of the gate image. | roadmap V1-15 docs; 11 | J-PK-05 |
| PK-132 | The pages shall hold the v0-to-v1 table of `v0Mapping` and shall state that conversion of v0 projects is V1-20. | 12; 02 | J-PK-01, J-PK-05 |
| PK-133 | Every row of `ledger/v0-parity/configuration.json` in the processkit scope of `v0MappingCoverage` shall be covered by a `v0Mapping` row with a disposition of `moved`, `kept` or `dropped`. | CFG; F02, F15, F17 | J-PK-01 |
| PK-169 | `roadmap.yaml` shall carry the V1-15 wording of `roadmapWording` (title, summary, docs, dependency V1-10, `specs` `processkit-integration@v1`, demo `run` and `expect`), and `scripts/spec/spec_paths.py` and `scripts/spec/paths.mjs` shall register this specification. | roadmap; Owner D-OWN-5 | J-PK-05 |

## Fixtures and host qualification

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-140 | The fixtures shall reproduce: the goldens of `fixtures/merge`, `fixtures/calls` and `fixtures/inspect` equal the output of the reference model and of the script runs; every `valid` document validates and every `invalid` document is rejected by `managed-entries.schema.json`; the requirement, journey, retired-identifier and v0 ledger cross-checks hold. | AC-CONTRACTS | J-PK-01 |
| PK-141 | The host journeys shall run on `linux/amd64` with Docker only, under host isolation, and write `host-run.json` that validates against `schemas/host-evidence.schema.json`. | 14; HS-119 | J-PK-06, J-PK-07 |
| PK-142 | The host journeys shall run one project with and without the content Feature and shall show that each runs without the other's parts. | AC-PK; roadmap V1-15 demo | J-PK-06, J-PK-07 |
| PK-170 | The fixture Feature `pkfix` shall be a complete content Feature that follows the contract (`fixtures.feature`) and shall be the only content product used by the journeys; J-PK-01, J-PK-03 and J-PK-04 shall need only Python and the shell, and no offline journey shall need Docker or a network. | AC-CONTRACTS; Owner | J-PK-01, J-PK-03 |
| PK-171 | A content Feature shall declare none of `privileged`, `capAdd`, `securityOpt`, `init`, `entrypoint`, a `mounts` entry of a runtime socket or a host path, and shall put no secret value in `containerEnv`; the documentation shall state that a content Feature runs its publisher's code with the user's authority, that aibox's guarantees cover only the entries registered through the merge, and that inspect cannot see a Feature's metadata requests. (CF-11) | 13; HS authority; Owner | J-PK-03, J-PK-05 |
| PK-172 | The registration call shall pass no `--harness`, so that the merge targets only the harnesses that the definition includes and reports the others as `unsupported` with exit 0, and shall create no file of a harness that the definition does not include. (CF-5) | HS-052; HS merge M1; HS cursorHostNote | J-PK-03, J-PK-04 |
| PK-173 | `migrationHandoff` shall hold: a v0 `[processkit]` configuration converts to a recommendation of a Feature reference and installs nothing; the converter does not invent a reference or a digest; a v0 `context/`, `AGENTS.md` and mirror stay untouched. | 12; 19; Owner D-OWN-1 | J-PK-01, J-PK-05 |
| PK-174 | The call that a content Feature runs from `postCreateCommand` shall report a non-zero exit of the merge in one line on stderr and exit 0, so that a refused harness file does not fail the container creation; a manual register, status or detach shall pass the exit code on unchanged. (CF-4) | HS-043; 11 | J-PK-03, J-PK-06 |
| PK-175 | The call shall use the working directory of the lifecycle command, or a `--project DIR` argument, as the project of the merge. (CF-2) | HS merge M13 | J-PK-03, J-PK-06 |
| PK-176 | The documentation shall state that adding a content Feature lets it add marked entries to the project's harness files when the container is created, and that they appear in `git status`. (D-PK-7) | HS D22; 11 | J-PK-05 |

## Retired identifiers

The first draft specified an aibox-owned installer. These identifiers no longer
exist; none is reused. New identifiers start at PK-150.

| ID | Reason |
|---|---|
| PK-001 | opt-in by the presence of an aibox Feature `process/processkit`; there is no such Feature |
| PK-003 to PK-009 | options, patterns and inspect rules of that Feature, `data.processkit` |
| PK-010 to PK-065 | Feature options, pins, forks, staging, archive safety, the installer protocol and its contract check, apply, ownership, lock, create-only rules, selection and the MCP entries that `aibox-processkit` derived |
| PK-066 to PK-113 | merge call of the helper, upgrade and re-pin classes, detach and verify of the helper, `data.processkit`, installer sandbox, security of the installer |
| PK-115 to PK-130 | persistence of the lock and the staged payload, the example project `examples/processkit` |
| PK-134 to PK-139 | PK-134 was the digest rule of the migration handoff of the first draft (now PK-173); the others were unused |
| PK-143 to PK-149 | requirements added in review round 1 for the helper (runtime check, refusal documents, symbolic links, serving arguments, version comparison, overwrite, shared options package) |


## Security and data

This section collects the security and data content that the requirements above state in detail (SDC-015). It adds nothing.

- **Trust boundaries.** A content Feature is publisher code that runs with the user's authority; aibox's guarantees cover only the entries registered through the merge (PK-171). A v0 project and the decisions file are inputs of the migration, which grants processkit nothing (PK-150 exception 4).
- **Access.** A registration adds no permission, allow-list or approval setting (PK-165) and changes no personal entry (PK-163, PK-164).
- **Supply chain.** aibox installs, fetches, verifies and pins no content Feature; the user pins it by tag or digest (PK-151, PK-161). The migration writes only a reference that the decisions file supplies (PK-150, PK-173).
- **Secrets.** The merge writes no value of an environment variable (PK-165) and a content Feature puts no secret in `containerEnv` (PK-171).
- **Data.** aibox writes no content-product file (PK-153); host evidence records booleans, counts, digests and closed identifiers only.
