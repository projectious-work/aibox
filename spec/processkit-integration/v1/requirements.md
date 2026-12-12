# processkit integration: requirements (version 1)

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
  is reused.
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
- A requirement marked *(R2-1)* depends on the open round 2 owner question.
- Qualification covers `linux/amd64` with Docker only (`targets.qualified`).
  Every other target is untested until V1-22.
- V1-08 (lifecycle commands) is not available. No requirement of this version
  needs `build`, `up`, `exec`, `stop`, `remove` or `rebuild` of aibox; host
  journeys use the pinned Dev Container CLI and native `docker`.

## Independence

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-002 | A workspace whose definition holds no content Feature (a harness-only workspace) shall work unchanged: it shall hold no processkit file, executable, process, mount or environment variable that aibox put there, and `aibox inspect` shall give it the same `data.harnessState` and the same members as before this version. | AC-PK ("no mandatory processkit files/services/hooks"); 11 | J-PK-02, J-PK-07 |
| PK-150 | aibox shall contain no processkit-specific code, executable, Feature, option, schema, pin, lock, installer interface or manifest: no file of `cmd/`, `internal/` or `features/` shall name processkit (the knowledge topic list of `internal/knowledge/manifest.go` excepted), and `tool-catalog@v1` shall hold no processkit Feature. | Owner D-OWN-1; 01 (R-BOUNDARY); 11 | J-PK-02 |
| PK-151 | aibox shall not build, fetch, verify, pin or install a content Feature beyond what the Dev Container CLI does for every Feature, and shall run no content-product installer. | Owner D-OWN-1; 13 | J-PK-02, J-PK-05 |
| PK-152 | This version shall add no member to `customizations.aibox`, no member to the inspect result, no operation, no error code and no MCP tool. | Owner D-OWN-1; operation-core | J-PK-02 |
| PK-153 | aibox, including `aibox-harness merge`, shall never write `AGENTS.md`, `CLAUDE.md`, `context/` or any other file of a content product; a merge shall change no file other than the native harness files of `harness-state@v2`, and a file that it does not target shall keep its bytes. | Owner D-OWN-1; 11; HS merge M7 | J-PK-04, J-PK-06 |

## The contract of a third-party content Feature

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-154 | A content Feature shall choose one owner name that matches `^[a-z][a-z0-9-]{0,31}$`, is not `aibox` or `migration`, and is `processkit` only for the processkit Feature. (CF-1) | HS owner; Owner | J-PK-03 |
| PK-155 | A content Feature shall register its MCP servers and hooks only by running `aibox-harness merge --source FILE --project DIR --harness ID ... --kind all --format json`, from a `postCreateCommand` declared in its `devcontainer-feature.json`, never from `install.sh`, and shall declare `installsAfter` for `workspace/runtime`. (CF-2) | HS merge; 11; Owner | J-PK-03, J-PK-06 |
| PK-156 | The source document of a content Feature shall validate against `harness-state@v2` `managed-entries.schema.json`, shall have the owner of PK-154, shall name environment variables only and shall hold no permission, allow, deny, approval, sandbox, trust, network, header or value member. (CF-3) | HS-057; 13 | J-PK-03, J-PK-04 |
| PK-157 | When `aibox-harness` is not on `PATH` the registration call of a content Feature shall print one line on stderr and exit 0; a non-zero exit of the merge shall be passed on unchanged. (CF-4) | 11 (processkit optional); 13 (fails visibly) | J-PK-03 |
| PK-065 | The registration call shall pass an explicit list of container harnesses with `--harness` and shall never pass `cursor`; the Feature shall refuse `cursor` in its harness option. (CF-5) | HS cursorHostNote; Owner (Q9) | J-PK-03 |
| PK-158 | A content Feature shall write no harness native file other than through the merge, shall not write `aibox.lock`, the project definition or `customizations.aibox`, and shall edit no entry that it does not own. (CF-6) | HS merge M5, M6; 08 | J-PK-03, J-PK-04 |
| PK-159 | Running the registration again with nothing changed shall change no file (`unchanged`); a Feature shall not make the second run differ. (CF-7) | HS merge M8 | J-PK-03, J-PK-04, J-PK-06 |
| PK-160 | A content Feature shall ship a detach call that runs the same merge with an empty source of its owner; the documentation shall tell the user to run it before removing the Feature from the definition. (CF-8) | HS merge M6; 12 | J-PK-03, J-PK-04, J-PK-05, J-PK-07 |
| PK-161 | The documentation shall tell the user to reference a content Feature by version tag or, better, by digest (`@sha256:`), and shall state that aibox does not resolve or verify it. (CF-10) | 13 (pin, verify); Owner D-OWN-1 | J-PK-05 |
| PK-162 | A content Feature should ship a read-only status call that runs the same merge with `--dry-run` and its own source, and the documentation shall name it as the way to list a Feature's entries until the gap G1 is closed. (CF-9) *(R2-1)* | HS merge M10 | J-PK-03, J-PK-04, J-PK-05 |

## Guarantees of aibox to a content Feature

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-163 | An entry of the same name that the user wrote (no marker) shall never be replaced by a content Feature's registration (`skipped`, `name_collision`); an entry of another owner shall not be replaced (`foreign_owner`); an entry that the user edited shall not be replaced (`user_edited`); this shall hold for the owner `pkfix` as it does for `aibox`. | HS merge M5; 11 | J-PK-04, J-PK-06 |
| PK-164 | A merge with an empty source of the Feature's owner shall remove only the unedited entries and hooks of that owner and shall keep every personal entry, every entry of another owner, every edited entry and every member that is not an entry (such as a `permissions` member). | HS merge M6, M7; 12 | J-PK-04, J-PK-06, J-PK-07 |
| PK-165 | The merge shall write no permission, allow, deny, ask, approval, sandbox, trust or network member and shall write no value of an environment variable. | HS-057; 13 | J-PK-04 |
| PK-166 | The merge shall accept any owner name that matches the pattern of PK-154 without a change to `aibox-harness`, and the documentation shall state the reserved names and that uniqueness among publishers is by convention. | HS owner; Owner | J-PK-04, J-PK-05 |
| PK-167 | The specification shall state that inspect cannot show the registered entries and their owner because `harness-state@v2` makes inspect static, that this needs `harness-state@v3`, and shall give the interim of PK-162. *(R2-1)* | HS inspection.static; Owner | J-PK-01, J-PK-05 |
| PK-168 | A content Feature in the definition shall not change `data.harnessState`, the inspect schema or any other inspect member; `inspect` of the fixture project and of the harness-only project shall give equal `data.harnessState`. | HS inspection; Owner D-OWN-1 | J-PK-02 |

## Documentation and migration

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-114 | The documentation shall state that Feature entries are not written to Cursor files because Cursor runs on the host. (Q9) | HS cursorHostNote; 13 | J-PK-05 |
| PK-131 | The documentation site shall publish the pages of `docs` with their sections and the `requiredStatements`, including the recipe "Add processkit (or another content product) as a Dev Container Feature" with the `devcontainer.json` snippet, the pin, the owner name, the merge call from `postCreateCommand`, the detach call and the status call; it shall build with the pinned Hugo of the gate image. | roadmap V1-15 docs; 11 | J-PK-05 |
| PK-132 | The pages shall hold the v0-to-v1 table of `v0Mapping` and shall state that conversion of v0 projects is V1-20. | 12; 02 | J-PK-01, J-PK-05 |
| PK-133 | Every row of `ledger/v0-parity/configuration.json` in the processkit scope of `v0MappingCoverage` shall be covered by a `v0Mapping` row with a disposition of `moved`, `kept` or `dropped`. | CFG; F02, F15, F17 | J-PK-01 |
| PK-134 | `migrationHandoff` shall hold: a v0 `[processkit]` configuration converts to a recommendation of a Feature reference and installs nothing; the converter does not invent a reference or a digest; a v0 `context/`, `AGENTS.md` and mirror stay untouched. | 12; 19; Owner D-OWN-1 | J-PK-01, J-PK-05 |
| PK-169 | `overview.md` shall hold the proposed `roadmap.yaml` wording of V1-15 (`roadmapWording`), and `roadmap.yaml` shall not be changed by this version. | roadmap; Owner D-OWN-1 | J-PK-05 |

## Fixtures and host qualification

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-140 | The fixtures shall reproduce: the goldens of `fixtures/merge`, `fixtures/calls` and `fixtures/inspect` equal the output of the reference model and of the script runs; every `valid` document validates and every `invalid` document is rejected by `managed-entries.schema.json`; the requirement, journey, retired-identifier and v0 ledger cross-checks hold. | AC-CONTRACTS | J-PK-01 |
| PK-141 | The host journeys shall run on `linux/amd64` with Docker only, under host isolation, and write `host-run.json` that validates against `schemas/host-evidence.schema.json`. | 14; HS-119 | J-PK-06, J-PK-07 |
| PK-142 | The host journeys shall run one project with and without the content Feature and shall show that each runs without the other's parts. | AC-PK; roadmap V1-15 demo | J-PK-06, J-PK-07 |
| PK-170 | The fixture Feature `pkfix` shall be a complete content Feature that follows the contract (`fixtures.feature`) and shall be the only content product used by the offline journeys, which shall need no Docker, no network and no Go binary. | AC-CONTRACTS; Owner | J-PK-01, J-PK-03 |

## Retired identifiers

The first draft specified an aibox-owned installer. These identifiers no longer
exist; none is reused. New identifiers start at PK-150.

| ID | Reason |
|---|---|
| PK-001 | opt-in by the presence of an aibox Feature `process/processkit`; there is no such Feature |
| PK-003 to PK-009 | options, patterns and inspect rules of that Feature, `data.processkit` |
| PK-010 to PK-064 | Feature options, pins, forks, staging, archive safety, the installer protocol and its contract check, apply, ownership, lock, create-only rules, selection and the MCP entries that `aibox-processkit` derived |
| PK-066 to PK-113 | merge call of the helper, upgrade and re-pin classes, detach and verify of the helper, `data.processkit`, installer sandbox, security of the installer |
| PK-115 to PK-130 | persistence of the lock and the staged payload, the example project `examples/processkit` |
| PK-135 to PK-139 | unused numbers of the first draft |
| PK-143 to PK-149 | requirements added in review round 1 for the helper (runtime check, refusal documents, symbolic links, serving arguments, version comparison, overwrite, shared options package) |

