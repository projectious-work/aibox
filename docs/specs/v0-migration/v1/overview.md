# V0 migration: overview

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `catalog/v0-mapping.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-20, "Migrate v0 projects and named environments"; the integration owner reviews and freezes it. Its reference model and checker are `scripts/spec/migration_reference.py`, `migration_catalog.py`, `migration_cases.py` and `check-v0-migration-fixtures.py`.

## Goal

Give the operator of a v0 project (aibox 0.35.x, the Rust line) one way to move it to a native Dev Container project of v1 that can be reviewed first, applied once, interrupted at any point and rolled back to the pinned v0 version byte for byte. Nothing starts, builds or pulls; no secret is copied or printed; no v0 file is deleted.

Five facts shape the design.

1. **The operations already exist.** `operation-core@v1` freezes `migrate_preview`, `migrate_apply` and `migrate_rollback` with closed requests (`projectRoot`, `sourceRoot`, `destinationRoot`; `planId`, `expectedInputDigest`) and a closed `data` (`planId`, `manifest`, `conflicts`, `activated`). This version adds no request or result member. It fixes what those members hold.
2. **The confirmation is the plan digest.** A closed request cannot carry a choice (home mode, a processkit reference, which edits a rollback may overwrite), so every choice that is not the default lives in an operator-owned **decisions file** whose content digest is part of the plan (Q3). The operator confirms the digest and nothing else.
3. **The plan is a function.** Source files, destination state, decisions and this contract give one plan, byte for byte. That is what makes the preview reviewable, the apply checkable and the resume possible: a resume does not trust a recomputation of a half-migrated tree; it compares the sources and the output contents with the recorded manifest and the files with their recorded before and planned states.
4. **A table decides every v0 field.** `catalog/v0-mapping.json` has 536 rows and one disposition per row (389 converted, 36 kept, 67 for manual action, 44 dropped with a reason). The checker derives the v0 names from the v0 source at the recorded commit, so a missing or extra row fails the gate. There is no catch-all copy of an unknown key.
5. **Honest limits.** v0 stores no hash of a generated file, so a hand edit of a generated file is detectable only in one case (an unknown top-level key of the definition). The contract says so and keeps every replaced file in a backup.

## What is built on

`operation-core@v1`, `operator-interface@v4`, `architecture@v1` (basis), `harness-state@v2` (identities, managed entries, authority requests), `processkit-integration@v1` (the recommendation), `workspace-customization@v1` and `workspace-theme@v1` (the schema and the catalogue that receive the converted values), `workspace-preview@v3`, `terminal-workspace@v3`, `tool-catalog@v1` (the Feature of each tool row), `audio-bridge@v1` (AU-111), `native-starters@v1` (the `minimal` Template), `credential-transfer@v2`, `environment-lifecycle@v2` and `settings-and-logging@v2`.

## Tool form

`aibox migrate preview|apply|rollback`, and the same three operations as MCP tools in the **operator** context only. Preview is the default and writes nothing, not even the manifest; apply and rollback are explicit and carry the digest. There is no separate resume: an apply of a plan whose journal is in progress resumes it. The migration is a one-time host utility: no other command, Template, Feature or in-container agent reaches it (MG-002).

The preview reaches an MCP client as `data.conflicts` (the findings) and `evidence` lines; stdout carries the envelope only. The CLI prints the same plan as text, or the envelope with `--format json`.

## Gaps against frozen specifications

`interfaces.json` `gaps` lists them with their exact text.

- **G1 (blocks implementation): operator-interface@v4** forbids registering the three operations and the command `migrate` (OI-006, `registry.absent`, `notIncluded`) and lists them as unavailable (OI-303, OI-321). The text for `operator-interface@v5` is the six edits of `gaps[0].text`: register the three tools in the context `operator` only, remove them from `absent` and `notIncluded`, rewrite OI-006, unreserve the guide `migration` (OI-062), delete migrate from OI-303 and OI-321, and add the process option `--migration-decisions PATH` of `aibox mcp serve`.
- **G2: guidance@v2** reserves the guide topic `migration`; `guidance@v3` declares it with the content of MG-120.
- **G3: the live architecture catalogue** needs the package `internal/migrate` and the state location ST-10 (`${XDG_STATE_HOME:-$HOME/.local/state}/aibox/migrations/<planId>/`). No new external system or role is needed (the only engine use is the stop check of MG-072, which AR-009 and AR-012 already permit), so `architecture@v2` is not required.
- **G4: roadmap.yaml** V1-20 has no `specs` entry; it should name `v0-migration@v1`.
- **G5: operation-core@v1** needs no change. Its required `data.manifest` is the path that apply writes; preview returns that path and writes nothing.

## Hand-overs from frozen specifications

| ID | Specification | Duty (source) | Handled by | Disposition |
|---|---|---|---|---|
| H01 | audio-bridge@v1 | AU-111 converter of `[audio]` | MG-047 | converted |
| H02 | harness-state@v2 | D21 state migration with backup and compatibility check; selection and order rows | MG-045, MG-046, MG-070, MG-100 | converted; the compatibility check is the harness version check; retained harness state is named, never read (Q8) |
| H03 | harness-state@v2 | D12 `purge_disabled_harness_state` | MG-050 | reported |
| H04 | harness-state@v2 | `v0Mapping` mcpServers, gateway, authorityRequests | MG-049, MG-050 | converted and reported |
| H05 | harness-state@v2 | managed-entries owner `migration` | MG-049 | converted |
| H06 | processkit-integration@v1 | `migrationHandoff`; named environments and snapshots unspecified | MG-051, MG-052, MG-028 | recommendation; environments here |
| H07 | workspace-theme@v1 | TH-026, TH-053 legacy names | MG-044 | converted |
| H08 | workspace-customization@v1 | WC-016, WC-022 (migration reference) | MG-044, MG-120 | converted; reference is the guide |
| H09 | workspace-preview@v3 | `[latex]` and preview files | MG-048 | converted and reported |
| H10 | tool-catalog@v1 | TOOL-006 per-tool switches in atomic groups | MG-046 | reported |
| H11 | credential-transfer@v2 | home backup, host auth directory, v0 credentials, exported snapshots | MG-064, MG-072, MG-052, MG-120 | `.ssh` never copied; backup documented |
| H12 | environment-lifecycle@v2 | LC-345 and D30 Compose volume purge; operations-store retention | MG-113, MG-120 | documented workflows (Q6, Q7) |
| H13 | operator-interface@v4 | migrate absent, guide reserved | MG-001, MG-112, MG-120 | G1, G2 |
| H14 | operation-core@v1 | the three operations, exit order | MG-110, MG-111, MG-080 | built on |
| H15 | terminal-workspace@v3 | defers `migrate_*` | MG-001 | delivered |
| H16 | settings-and-logging@v2 | converting v0 preferences | MG-141, MG-130 | nothing to convert: v0 keeps none outside `aibox.toml` and no variable is read |
| H17 | native-starters@v1 | `minimal` Template, named environments, persistence | MG-043, MG-052, MG-070 | converted |

## v0 inventory and disposition

`interfaces.json` `v0Inventory` and `v0Disposition` and `catalog/v0-mapping.json` hold the inventory. The kinds are CFG (265 rows of the v0 parity ledger; `config.rs` is byte-identical at the ledger baseline v0.35.0 and at the recorded commit v0.35.6), LOCK (20), ADDON (98 tools in 41 recipes), THEME (82), PROMPT (9 with the alias), LAYOUT (4), HARNESS (12), HOME (22), ENV (6), GEN (16) and LOCAL (2). The converters are tables; the checker also runs every theme, prompt, layout and harness row through the converter and validates the result against `customization.schema.json`.

## Findings that contradict between sources

These are decisions taken on the code, recorded for the owner.

1. **`aibox.profile`.** Chapter 19 assigns it a Template choice and a preserved headless launch. In v0 it only drives an addon-compatibility warning and changes no generated file (`addon_loader.rs`). The catalogue drops it (Q5).
2. **`local.mcp.gateway` and `local.mcp.permissions`.** The ledger and harness-state class them as requests. v0 parses them and ignores them (`AiboxLocalConfig`; `load_or_default` reads `mcp.servers` only). They are dropped.
3. **MCP permissions.** processkit-integration says "dropped", harness-state "manual (report)", chapter 19 "native policy where expressible". All three are authority requests; the catalogue reports them (MG-050).
4. **Personal MCP entries.** harness-state says they go to the user's own native files; the managed-entries merge writes project-scope files. Personal entries therefore go to a private document that the operator merges, never to the project.
5. **Conflicting aliases.** Chapter 12 and 19 differ: v0 precedence versus failure. The contract applies v0 precedence for agreeing spellings and fails for conflicting ones, as chapter 19 says.
6. **Unknown keys.** Chapter 12 says they block apply; v0 ignores them (only `doctor` reported them). They block here (MG-020).
7. **`latex.preview`.** Chapter 19 maps it to Compose; the v1 starters are single-container. It is reported (MG-048).
8. **The old home shadows v1 overrides.** v0 generated about 45 files into the home, several on paths that v1 treats as native overrides (`.config/starship.toml`, `.config/yazi`, `.config/tmux/tmux.conf`, `lnav`). Retaining the home as chapter 12 says would switch off the generated v1 files; MG-071 reports it.
9. **Addon defaults.** At the recorded commit v0.35.6 the defaults of 19 addons differ from the ledger baseline v0.35.0 and exceed the Feature enums of tool-catalog@v1; the tool and recipe name sets are equal. The converter maps a release line to the highest Feature version (MG-046).
10. **"Missing destination blocks apply"** (chapter 12 for fields without a destination in v1) is read as: that field is not converted and is reported for manual action; the confirmation of the digest acknowledges it. The apply is not blocked as a whole.
11. **The ledger baseline** is `9061bf76` (v0.35.0), not the recorded commit `7d5b9310` (v0.35.6); the checker proves the one file that matters is identical.

## Decisions taken without the owner

- The decisions file (Q3) and the process options that carry it.
- `--plan-out` and every other way to write the plan in preview are not offered: preview writes nothing.
- The journal and the backup live in the state directory, never in the project, so that the project tree equals the original after a rollback.
- Activation is per file (atomic rename of each staged file on one filesystem), also for a new destination tree; there is no cross-filesystem copy mode, because the staging directory lies inside the destination root.
- A blocker never stops the other findings from being collected.

## Offline and host verification

Offline journeys J-MG-01 to J-MG-29 use 44 fixture cases (`fixtures/cases`, projects under `fixtures/projects`) and the reference model. The interruption journey kills the model after every durable effect (21 to 44 per case, clean and torn) and proves resume equals the uninterrupted run and rollback equals the original. Host journeys J-MG-30 to J-MG-34 run on a disposable linux/amd64 Docker host against a project created by the real v0 release; they record booleans, counts and digests only.

## Trade-offs worth knowing

- **One finding per fact.** A project with many unknown keys gets many blockers, bounded at 1000. The closed `data` has no place for a list inside a finding.
- **The model proves the contract, not the Go code.** It uses the same file operations (write, fsync-less rename, journal lines) in Python; the Go implementation must reproduce the goldens. A real fsync and a real power loss are not simulated.
- **Per-file activation is not one atomic step.** Between two renames the project holds some new and some old files; the journal and the resume make that state recoverable but visible. A single directory rename would need the whole project to be staged, which Q1 avoids.
- **The home copy is the largest effect.** It is bounded (4096 files, 1 GiB) and verified, and refused unless the container is stopped.

## Open questions

These are the questions whose answer the sources do not give. The contract is written on the recommended option.

**Q1. Is a distinct destination root a full project copy or only the output set?** Options: (a) only the outputs, written into an empty directory; (b) a copy of the whole project plus the outputs. Recommendation: (a). Reason: chapter 12 names a "destination inventory", not a copy; a copy would move the home, the context and secrets into a second tree and would need its own rollback. In-place (`destination` equals `source`) stays the normal case.

**Q2. Does v1 ship the home mode `copy-with-consent`, or only `retain` and `new-home` with a guide for copying?** Options: (a) implement it as a bounded host directory copy (MG-072); (b) document it as a manual workflow. Recommendation: (a). Reason: chapter 12 lists it as a mode, the checks (stopped container, size, hash sample, never delete) are small and testable, and the manual path puts the secret-bearing files out of the journal.

**Q3. How are the non-default choices passed?** Options: (a) an operator-owned decisions file named by a process option (`--decisions`, `--migration-decisions`); (b) new members of the closed requests (an operation-core change); (c) defaults only. Recommendation: (a). Reason: the requests are frozen and closed; the file is outside the project, its digest is in the plan, and the confirmation stays one digest. Option (c) would make `copy-with-consent` and a processkit reference unreachable.

**Q4. Which v0 versions are supported?** Options: (a) 0.35.x only, others fail with `unsupported_v0_version` and a hint to run the v0 line once; (b) every v0 release from the lock `cli_version`. Recommendation: (a). Reason: the catalogue and the ledger are proven for 0.35 only; AC-MIG needs a real v0.35.0 project; older locks (flat shape, `.aibox-version`) are read but not otherwise promised.

**Q5. What happens to `aibox.profile`?** Options: (a) dropped, as v0 code uses it for a warning only; (b) mapped to a Template choice and a headless launch as chapter 19 says. Recommendation: (a). Reason: converting a value that v0 never acted on would change behaviour; chapter 19 describes an intent that the v0 code does not have.

**Q6. Is there an `aibox` command for scoped cleanup (the old F08 `prune`), backup or reset?** Options: (a) documentation with tested native commands only (MG-120); (b) a `prune --preview` command. Recommendation: (a). Reason: chapter 12 says "documented workflows"; a command is a new surface for destructive effects that no source asks for.

**Q7. Retention of the operations store and of the migration state directory.** Options: (a) kept until the operator removes it, with the removal documented; (b) a bounded age and size rule with an `aibox` command. Recommendation: (a). Reason: environment-lifecycle@v2 leaves the retention to V1-20 without a number; a rule that deletes the journal of a committed migration removes the evidence for a later rollback.

**Q8. Stale v0-generated files in a retained home** (the 45 files that v0 wrote and that may shadow v1 overrides). Options: (a) report them and leave them out of a copy; (b) offer a consented move-aside inside `retain`. Recommendation: (a). Reason: moving files inside the home is an effect on personal state that chapter 12 forbids by default; the operator can remove a reported file by hand.
