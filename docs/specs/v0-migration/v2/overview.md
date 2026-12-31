# V0 migration: overview

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `catalog/v0-mapping.json`, `journeys.md`, `schemas/` and `fixtures/`. Version 2 differs from version 1 only in the starter that MG-043 copies (`CHANGES.md`). It belongs to roadmap phase V1-20, "Migrate v0 projects and named environments"; the integration owner reviews and freezes it. Its reference model and checker are `scripts/spec/migration_reference.py`, `migration_catalog.py`, `migration_cases.py` and `check-v0-migration-fixtures.py`.

## Goal

Give the operator of a v0 project (aibox 0.35.x, the Rust line, 0.35.7 included) one way to move it, in place, to a native Dev Container project of v1 that can be reviewed first, applied once, interrupted at any point and rolled back to the pinned v0 version. Nothing starts, builds or pulls; no secret is copied or printed; no v0 file is deleted, and the rollback deletes nothing either: it moves what the migration made, or what was edited afterwards, into a folder of the migration state.

Five facts shape the design.

1. **The operations already exist.** `operation-core@v1` freezes `migrate_preview`, `migrate_apply` and `migrate_rollback` with closed requests (`projectRoot`, `sourceRoot`, `destinationRoot`; `planId`, `expectedInputDigest`) and a closed `data` (`planId`, `manifest`, `conflicts`, `activated`). This version adds no request or result member. It fixes what those members hold.
2. **The confirmation is the plan digest.** A closed request cannot carry a choice (the home mode, a processkit reference), so every choice that is not the default lives in an operator-owned **decisions file** whose content digest is part of the plan (D3). The operator confirms the digest and nothing else.
3. **The plan is a function.** The project files, the decisions, the Template files and this contract give one plan, byte for byte, at any time: the plan holds no time value and its digest leaves out exactly `planId` and `confirmation.digest`. That is what makes the preview reviewable, the apply checkable and the resume possible: a resume compares the sources and the output contents with the recorded manifest and every file, directly before it is replaced, with its recorded before state.
4. **A table decides every v0 field.** `catalog/v0-mapping.json` has 537 rows and one disposition per row (389 converted, 37 kept, 67 for manual action, 44 dropped with a reason). The checker compares the rows with the v0 names that are derived from the v0 source at the recorded commit (the committed snapshot `catalog/v0-derived.json`, so that it also runs in a `git archive` export), so a missing or extra row fails the gate; the release 0.35.7 is covered because its configuration, lock, environment and home-mount source are blob-equal to the recorded commit's. There is no catch-all copy of an unknown key.
5. **Honest limits.** v0 stores no hash of a generated file, so a hand edit of a generated file is detectable only in one case (an unknown top-level key of the definition). The contract says so and keeps every replaced file in a backup. A process that writes a file in the instant between the comparison and the rename can lose its edit; the contract names that window (MG-091) and does not pretend to close it.

## What is built on

`operation-core@v1`, `operator-interface@v4`, `architecture@v1` (basis), `harness-state@v2` (identities, managed entries, authority requests), `processkit-integration@v1` (the recommendation), `workspace-customization@v1` and `workspace-theme@v1` (the schema and the catalogue that receive the converted values), `workspace-preview@v3`, `terminal-workspace@v3`, `tool-catalog@v1` (the Feature of each tool row), `audio-bridge@v1` (AU-111), `native-starters@v1` (the `minimal` Template), `credential-transfer@v2`, `environment-lifecycle@v2` and `settings-and-logging@v2`.

## Tool form

`aibox migrate preview|apply|rollback`, and the same three operations as MCP tools in the **operator** context only. Preview is the default and writes nothing, not even the manifest; apply and rollback are explicit and carry the digest. There is no separate resume: an apply of a plan whose journal is in progress resumes it. The migration is a one-time host utility: no other command, Template, Feature or in-container agent reaches it (MG-002).

The preview reaches an MCP client as `data.conflicts` (the findings) and `evidence` lines; stdout carries the envelope only. The CLI prints the same plan as text, or the envelope with `--format json`.

## Gaps against frozen specifications

`interfaces.json` `gaps` lists them with their exact text.

- **G1 (blocks implementation): operator-interface@v4** forbids registering the three operations and the command `migrate` (OI-006, `registry.absent`, `notIncluded`) and lists them as unavailable (OI-303, OI-321). The text for `operator-interface@v5` is the six edits of `gaps[0].text`: register the three tools in the context `operator` only, remove them from `absent` and `notIncluded` (the CLI has no `--source` and no `--destination`), rewrite OI-006, unreserve the guide `migration` (OI-062), delete migrate from OI-303 and OI-321, and add the process option `--migration-decisions PATH` of `aibox mcp serve`.
- **G2: guidance@v2** reserves the guide topic `migration`; `guidance@v3` declares it with the content of MG-120.
- **G3: the live architecture catalogue** needs the package `internal/migrate` and the state location **ST-14** (ST-01 to ST-13 are taken in `docs/architecture/catalog.json`; ST-14 is free there and in the other specifications) at `${XDG_STATE_HOME:-$HOME/.local/state}/aibox/migrations/<planId>/`, data class sensitive user data (backups and kept files can hold private data). No new external system or role is needed and AR-057 holds as read here: the rollback moves and deletes nothing; the only files that aibox removes are its own journaled temporary files (scratch objects of the operation, never a project file). If the architecture owner reads AR-057 more strictly, MG-083 needs a different cleanup of those temporary files; `architecture@v2` is not required.
- **G4: roadmap.yaml** V1-20 has no `specs` entry; it should name `v0-migration@v2`.
- **G5: operation-core@v1** needs no change. Its required `data.manifest` is the path that apply writes; preview returns that path and writes nothing.

## Hand-overs from frozen specifications

| ID | Specification | Duty (source) | Handled by | Disposition |
|---|---|---|---|---|
| H01 | audio-bridge@v1 | AU-111 converter of `[audio]` | MG-047 | converted |
| H02 | harness-state@v2 | D21 state migration with backup and compatibility check; selection and order rows | MG-045, MG-046, MG-070, MG-100 | converted; the compatibility check is the version mapping of the harness Feature; retained harness state is named, never read (D8) |
| H03 | harness-state@v2 | D12 `purge_disabled_harness_state` | MG-050 | reported |
| H04 | harness-state@v2 | `v0Mapping` mcpServers, gateway, authorityRequests | MG-049, MG-050 | converted and reported |
| H05 | harness-state@v2 | managed-entries owner `migration` | MG-049 | converted |
| H06 | processkit-integration@v1 | `migrationHandoff`; named environments and snapshots unspecified | MG-051, MG-052, MG-028 | recommendation; environments here |
| H07 | workspace-theme@v1 | TH-026, TH-053 legacy names | MG-044 | converted |
| H08 | workspace-customization@v1 | WC-016, WC-022 (migration reference) | MG-044, MG-120 | converted; reference is the guide |
| H09 | workspace-preview@v3 | `[latex]` and preview files | MG-048 | converted and reported |
| H10 | tool-catalog@v1 | TOOL-006 per-tool switches in atomic groups | MG-046 | reported |
| H11 | credential-transfer@v2 | home backup, host auth directory, v0 credentials, exported snapshots | MG-064, MG-074, MG-052, MG-120 | `.ssh` mounted read-only as v0 did, never copied; backup documented |
| H12 | environment-lifecycle@v2 | LC-345 and D30 Compose volume purge; operations-store retention | MG-113, MG-120 | documented workflows (D6, D7) |
| H13 | operator-interface@v4 | migrate absent, guide reserved | MG-001, MG-112, MG-120 | G1, G2 |
| H14 | operation-core@v1 | the three operations, exit order | MG-110, MG-111, MG-080 | built on |
| H15 | terminal-workspace@v3 | defers `migrate_*` | MG-001 | delivered |
| H16 | settings-and-logging@v2 | converting v0 preferences | MG-141, MG-130 | nothing to convert: v0 keeps none outside `aibox.toml`; of its variables only `AIBOX_HOST_ROOT` matters (it can place the v0 home elsewhere) and it is not read (limit, MG-074 `home_not_found`) |
| H17 | native-starters@v1 | `minimal` Template, named environments, persistence | MG-043, MG-052, MG-054, MG-070 | converted; the Template files are used byte for byte |

## v0 inventory and disposition

`interfaces.json` `v0Inventory` and `v0Disposition` and `catalog/v0-mapping.json` hold the inventory. The kinds are CFG (265 rows of the v0 parity ledger; `config.rs` is byte-identical at the ledger baseline v0.35.0, at the recorded commit v0.35.6 and at the tag v0.35.7), LOCK (20), ADDON (98 tools in 41 recipes), THEME (82), PROMPT (9 with the alias), LAYOUT (4), HARNESS (12), HOME (23), ENV (6), GEN (16) and LOCAL (2). The converters are tables; the checker also runs every theme, prompt, layout and harness row through the converter and validates the result against `customization.schema.json`.

## Findings that contradict between sources

These are decisions taken on the code, recorded for the owner.

1. **`aibox.profile`.** Chapter 19 assigns it a Template choice and a preserved headless launch. In v0 it only drives an addon-compatibility warning and changes no generated file (`addon_loader.rs`). The catalogue drops it and reports the profile `headless-runner` as information (D5).
2. **`local.mcp.gateway` and `local.mcp.permissions`.** The ledger and harness-state class them as requests. v0 parses them and ignores them (`AiboxLocalConfig`; `load_or_default` reads `mcp.servers` only). They are dropped.
3. **MCP permissions.** processkit-integration says "dropped", harness-state "manual (report)", chapter 19 "native policy where expressible". All three are authority requests; the catalogue reports them (MG-050).
4. **Personal MCP entries.** harness-state says they go to the user's own native files; the managed-entries merge writes project-scope files. Personal entries therefore go to a private document that the operator merges, never to the project.
5. **Conflicting aliases.** Chapter 12 and 19 differ: v0 precedence versus failure. The contract applies v0 precedence for agreeing spellings and fails for conflicting ones, as chapter 19 says.
6. **Unknown keys.** Chapter 12 says they block apply; v0 ignores them (only `doctor` reported them). They block here (MG-020).
7. **`latex.preview`.** Chapter 19 maps it to Compose; the v1 starters are single-container. It is reported (MG-048).
8. **The old home shadows v1 overrides.** v0 generated about 45 files into the home, several on paths that v1 treats as native overrides (`.config/starship.toml`, `.config/yazi`, `.config/tmux/tmux.conf`, `lnav`). Retaining the home as chapter 12 says can leave the v1 theme and prompt without effect; MG-071 reports it and says so.
9. **Addon defaults.** At the recorded commit v0.35.6 the defaults of 19 addons differ from the ledger baseline v0.35.0 and exceed the Feature enums of tool-catalog@v1; the tool and recipe name sets are equal. The converter maps a value that v1 does not offer to the highest version of the same major release, else to the v1 default, and never blocks (MG-046, D9).
10. **"Missing destination blocks apply"** (chapter 12 for fields without a destination in v1) is read as: that field is not converted and is reported for manual action; the confirmation of the digest acknowledges it. The apply is not blocked as a whole.
11. **Chapter 12 lists three home modes, this version has two.** `copy-with-consent` is not implemented (D2); the guide documents a tested manual copy. This departs from chapter 12 and is the one point the owner may veto.
12. **What v0 itself writes does not fit what the first draft accepted.** A real `aibox init` of v0.35.7 writes `enable = true` (alias of `enabled`), the section `[customization.tmux.status.model-providers]`, `version = "latest"` and `install = true`; the first draft blocked on all of them. The checker now converts two real v0.35.7 projects (`fixtures/real-init/`).
13. **v0 listed the generated definition in `.gitignore`.** Committing the new native definition needs those two lines removed; the plan changes exactly v0's own lines (MG-030).
14. **The ledger baseline** is `9061bf76` (v0.35.0), not the recorded commit `7d5b9310` (v0.35.6); the checker proves the one file that matters is identical.

## Offline and host verification

Offline journeys J-MG-01 to J-MG-29 use 72 cases (`fixtures/cases.json`; the checker generates each project from its compact definition in `scripts/spec/migration_cases.py`, or from the stored bundles of `fixtures/real-init/`, and expects 33 hand-written results for 27 of them) and the reference models. The interruption journey kills apply after every durable effect (48 to 71 per case, clean and torn) and proves that resume equals the uninterrupted run, that a rollback directly after the crash and after every torn resume equals the original, and that a rollback killed at every one of its own effects resumes to the same tree. `fixtures/scenarios.json` records the edits during and after the apply, the lock, the foreign journal, the damaged journal, the missing space, the I/O error and the clock independence. Host journeys J-MG-30 to J-MG-34 run on a disposable linux/amd64 Docker host against a project created by the real v0 release; they record booleans, counts and digests only.

## Trade-offs worth knowing

- **One finding per fact.** A project with many unknown keys gets many blockers, bounded at 1000. The closed `data` has no place for a list inside a finding.
- **The model proves the contract, not the Go code.** It uses the same file operations (write, fsync-less rename, journal lines) in Python; the Go implementation must reproduce the goldens. A real fsync and a real power loss are not simulated.
- **Per-file activation is not one atomic step.** Between two renames the project holds some new and some old files; the journal and the resume make that state recoverable but visible.
- **Backups can hold private data.** The plan says so (`backup_may_hold_private_data`) and the guide says how to remove them; the migration never removes them itself (AR-057).
- **The fixtures are small by construction.** Projects are generated, full goldens exist for four plans and two output sets, the rest are summaries and the parts a case is about; the whole directory is well under 1 MiB.

## Decisions

These are decisions of the **integration owner under the owner's delegated approval of 2026-12-04**. They are not answers of the owner; each can be vetoed, and D2 departs from chapter 12 on purpose (marked). The contract is written on them. They replace the open questions of the first draft (Q1 to Q8; the numbering of the sources that cite `Qn` is kept as `Dn`).

| ID | Decision | Consequence in this version |
|---|---|---|
| D1 (Q1) | **In place only.** There is no separate destination. | The three requests of operation-core@v1 carry it unchanged: `migrate_preview` takes `projectRoot`, `sourceRoot` and `destinationRoot`, which must canonically equal one another, otherwise `invalid_input`; apply and rollback take `projectRoot` only; the CLI has no `--source` and no `--destination` (MG-029). |
| D2 (Q2) | **Home modes `retain` (default) and `new-home` (an empty new volume). There is no copy mode in aibox.** A documented, tested manual copy in the guide replaces it. **This departs from chapter 12, which lists `copy-with-consent` as a third mode. The owner may veto it.** | No home copy, no engine inspection, no `home_too_large`, `runtime_unavailable`, `v0_container_running`. The host journey J-MG-33 runs the manual copy (MG-070, MG-120). |
| D3 (Q3) | **The decisions file holds the home mode and the processkit reference only, no rollback choice.** | Rollback choices do not exist: the rollback never overwrites an edited file without keeping it (MG-101). `--decisions` and `--migration-decisions` stay. |
| D4 (Q4) | **0.35.x, including 0.35.7.** | The tag `v0.35.7` was read for one check only: its `config.rs`, `lock.rs`, `env.rs` and `runtime_home.rs` are blob-equal to the recorded commit's (`catalog/v0-derived.json` `compat`, checked in `check-v0-migration-fixtures.py`); `generate.rs` differs in one test line and is not a configuration source. |
| D5 (Q5) | **`aibox.profile` is dropped**, with an information finding for `headless-runner`. | `profile_headless_runner` (MG-056). |
| D6 (Q6) | **No `prune`, `backup` or `reset` command**; documented workflows, now with a warning that backups can hold private data and how to remove them, and that running v0 `aibox apply` after the migration overwrites the v1 definition. | MG-120, `backup_may_hold_private_data` (MG-064). |
| D7 (Q7) | **The migration state is kept until the operator removes it.** | ST-14, retention in the catalogue entry. |
| D8 (Q8) | **Stale v0-generated home files are reported, not moved.** With `retain` the v1 theme and prompt can stay without effect; the plan says so. | `home_shadow` (MG-071). |
| D9 | **A v0 value that v1 does not offer never blocks.** It maps to the highest v1 version with the same major and minor number, else of the same major release, else to the v1 default, with an information finding that names the old and the new value; `latest`, `enable = true` and `install = false` convert. Only unreadable or contradictory input blocks. | MG-046, MG-045. |
| D10 | **The Dockerfile is the Template's**, read from `templates/src/minimal`, plus `Dockerfile.local` between `USER root` and `USER ${USERNAME}`. `user = "root"` is a manual finding. | MG-043, MG-055. |
| D11 | **The retained home mounts what v0 mounted**, with the same access, and not more. | MG-074. |
| D12 | **Anything that could be a credential is never written** to a versioned file and is named without its value. **Patterns alone are never complete:** a value that comes from a private source (local override, env files, home, personal MCP entries) never reaches a versioned file at all, whatever it looks like; the normative patterns (`secretPatterns`) are a second net for values from files that are already versioned, and the guide says that they cannot find every credential. | MG-060, MG-049, MG-120. |
| D13 | **Personal overrides win where they won in v0**; named environments and Compose volumes and variables convert correctly or are manual findings. | MG-054, MG-052. |
| D14 | **Rollback deletes nothing (AR-057).** It restores the originals; every file that the migration created or that was changed afterwards is first moved with its content into `rolled-back/<time>/` of the migration state; the rollback has its own journal states and resumes; every backup digest is verified before the first change. The apply compares each file with the plan directly before it replaces it, uses exclusive random temporary names that the journal records, and removes only those. | MG-082 to MG-091, MG-100 to MG-105. |
| D15 | **One read-only identity query of the engine, nothing else.** The environment lock of operation-core@v1 is keyed on the endpoint fingerprint, so apply and rollback ask the engine for its identity once (the query of environment-lifecycle@v2 LC-046) and nothing more. Without an answer they end with `dependency_missing` (exit 4) before any effect; a preview needs no engine. | MG-082, MG-085, MG-105. |
| D16 | **A new file is created by a no-replace rename, else by a hard link, else the apply stops** with `io_error` before the first change. | MG-084, MG-100. |

Also decided in this version, without a question: `--plan-out` is not offered (preview writes nothing); the journal and the backup live in the state directory, never in the project; a blocker never stops the other findings from being collected; an input that is an absolute path, contains `..`, is a link or a special file is a finding and is never read or copied (MG-024).

## What changed after the second review

The independent review `v120-spec-r2` found 4 blockers, 10 major and 8 minor points and judged the draft freezable after the corrections, without a third review. All 22 are applied; each has a permanent case or scenario in the checker, so that a Go implementation is measured by it and not only the model: B1 `engine-unreachable`; B2 `rollback-interrupted-keeps-every-edit`, `rollback-leaves-the-users-file`; B3 `rollback-through-linked-parent`, `apply-through-linked-parent`; B4 `journal-of-another-project`, `journal-without-manifest`; M1 `exit-classes.json`; M2 `c36-credential-shapes`, `c37-private-values-never-versioned`, `c43-command-substitution-is-no-credential`; M3 `c33-version-release-line`; M4 `c34-*`, `c31-real-init-rich`; M5 `c35-continue-and-mistral`; M6 `edit-of-an-activated-output`, `b30-invalid-latex-engine`; M7 `home-names-are-not-in-the-plan`; M8 `c38-gitignore-not-utf8`, `c39-dockerfile-local-too-large`, `b33-snapshot-too-many-files`; M9 `journal-tail` and the journal fields of the checker; M10 `create-without-replace`, `link-only-interruptions`; m1 `private-outputs-migrate-once`; m2 `c41-*`; m3 `c35-*`; m4 `b31-*`, `b32-*`; m5 `replaced-file-keeps-its-mode`, `c42-*`; m6 `c40-retain-without-home`; m7, m8 the text of MG-120 and MG-091. r1 m7 (`AIBOX_HOST_ROOT`) is closed: the variable is not read, H16 and the catalogue say so, and `home_not_found` tells the operator.

## What changed after the first review

The independent review `v120-spec-r1` found 11 blockers, 20 major and 13 minor points. The per-finding account (what changed, which case proves it) is in the report of the rework and is reproduced in `git log`; the structural changes are the decisions above, the model files `migration_reference.py` (plan) and `migration_run.py` (apply, journal, rollback), the checker's generated projects, and the withdrawn requirements MG-025, MG-072 and MG-102 (their identifiers are not reused).

## Approval

Version 2 is frozen by the owner's approval of the pull request that adds it (projectious-work/aibox#629). The rest of this section is the record of version 1; its decisions still govern.

`v0-migration@v1` is frozen on 2026-12-20 by the **integration owner under the owner's delegated approval of 2026-12-04**. This is not an answer of the owner, and the owner may veto it.

- **Reviews.** The independent reviews `v120-spec-r1` (11 blockers, 20 major, 13 minor) and `v120-spec-r2` (4 blockers, 10 major, 8 minor) are fully applied; the second review judged the draft freezable after its corrections, without a third review. Every finding of the second review has a permanent case or scenario in `scripts/spec/check-v0-migration-fixtures.py`, so that a Go implementation is measured by it and not only the model (the list is under "What changed after the second review").
- **Departure from chapter 12.** D2: there is no copy-with-consent home mode. Chapter 12 of the product description lists it as a third mode; this version offers `retain` and `new-home` and a documented, tested manual copy instead (MG-070, MG-120, journey J-MG-33). The owner may veto D2; a veto means a new version of this specification.
- **Other decisions that the owner may veto** (D1 to D16 above): in place only; the decisions file without a rollback choice; 0.35.x including 0.35.7; no `prune`, `backup` or `reset` command; a v0 value that v1 does not offer never blocks; rollback deletes nothing; one read-only identity query of the engine for the environment lock, without which apply and rollback end with `dependency_missing` before any effect; no-replace creation with a hard-link fallback.
- **Gaps that block implementation, not the freeze.** G1 to G5 name the texts that the owners of `operator-interface`, `architecture` and the other frozen specifications must adopt (hand-over table H01 to H17). They are not applied here: a frozen specification changes only by a new version.
- **What was not run.** No container engine, no host journey and no Go implementation exist for this version; J-MG-30 to J-MG-34 and the `AIBOX_TEST_*` behaviour are specified and have expected shapes, and are run when V1-20 is implemented.
