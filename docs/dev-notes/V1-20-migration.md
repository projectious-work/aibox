# V1-20: Migrate a v0 project to v1

Implementation track of roadmap phase V1-20 against the frozen contract `docs/specs/v0-migration/v1` (and `docs/specs/operator-interface/v5` for the command). Branch `feat/v1-20-migration`, continued on `feat/v1-20-impl2` after V1-16 and V1-17 were merged. The acceptance suite (`tests/acceptance/v1-20`) belongs to the tests track and is not written or read here.

## 2026-12-20 Plan and state

1. Package `internal/migrate`, domain and plan: safe reading of the v0 sources, mapping, decisions, secret rules, plan with digest, findings, goldens. Done.
2. Apply with journal, backup, temporary names, no-replace creation, link checks, lock, free space, resume; rollback with its own journal records and resume. Done.
3. CLI `migrate preview|apply|rollback`. Done.
4. Catalogue (package, state location ST-14), architecture page, this note. Done.

## 2026-12-22 Second work package (after the merge of V1-16)

1. MCP tools `migrate_preview`, `migrate_apply`, `migrate_rollback` in the context `operator`. Done. A separate fix: an interrupted rollback reports its confirmed effects.
2. `mcp serve --migration-decisions` (OI-347) and the reduced start (OI-346). Done.
3. Guide `migration`, knowledge store with 15 guides, interface pages. Done.
4. Go tests on `operator-interface@v5` and `guidance@v3`; older suites (see "Older suites and gates"). Done.
5. The record of a killed run is closed by the next apply or rollback. Done.
6. `scripts/verify-v1-20.sh`, architecture page, this note. Done.

## 2026-12-22 Reference model

`scripts/spec/migration_{reference,run,cases,catalog}.py` is non-normative but exact. The Go plan is a port of `plan()`; the apply and rollback are a port of `Run`, with `tick()` at the same places, so the number of durable effects of every case equals the model. `internal/migrate/testdata/export-cases.py` (a `uv` script) writes `projects.json` (the 72 projects that the case file generates, with their facts and decisions) and `model-plans.json` (what the model computes for each); the tests read both. The embedded catalogue and Template files in `internal/migrate/data/` are copies; `TestEmbeddedDataEqualsTheSources` fails if one drifts from its frozen source or Template.

## 2026-12-22 Trace

| Requirement | Code | Test |
|-------------|------|------|
| MG-001, MG-004 operations, core package, one use case each | `service.go` (`Preview`), `service_apply.go` (`Apply`, `Rollback`); the CLI only parses and prints | `TestMigrateCLIFollowsTheParityCases`; `docs/architecture/catalog.json` (`internal/migrate`, core) |
| MG-002 no other command reaches the migration | `cmd/aibox/migratecmd.go` is the only caller | `TestMigrateFormatsAndFlagRules` |
| MG-003 preview writes nothing | `Service.Preview` takes no lock, store or engine | `TestPreviewWritesNothingAndMigratesInPlaceOnly`, `TestMigrateCLIFollowsTheParityCases` |
| MG-010, MG-011, MG-012 pure plan, closed document, digest and id | `plan.go` (`ComputePlan`), `json.go` (`Canon`, `Pretty`) | `TestPlanMatchesTheReferenceModel` (72 cases: id, digest, outputs, findings), `TestGoldenPlansAndOutputsMatchByteForByte`, `TestCanonicalJSON`, `TestPlanDoesNotDependOnTheClock` |
| MG-013, MG-014, MG-015 outcome, findings, evidence lines | `result.go` (`previewResult`, `evidenceLines`), `findings.go` | `TestPreviewResultsMatchTheGoldens`, `TestSummaryMatchesTheGolden` (72 cases) |
| MG-016 limits | `source.go`, `catalog.go` (limits), `plan.go` | `TestPlanMatchesTheReferenceModel` (b-cases with sizes, extra files) |
| MG-020, MG-021, MG-022 unknown keys, invalid values, aliases | `catalog.go` (`unknownKeys`), `toml.go`, `schema.go`, `effective.go` | `TestPlanMatchesTheReferenceModel` |
| MG-023 pinned version | `plan.go` (`parseLock`, version check) | `TestPlanMatchesTheReferenceModel` (`unsupported_v0_version`), `TestSummaryMatchesTheGolden` |
| MG-024 reads below the root, no link | `source.go` (`OpenSource` on `os.Root`, `O_NOFOLLOW`, per-prefix `Lstat`) | `TestRealLinksInTheProjectAreNeverFollowed`, plan cases with the facts `kinds` |
| MG-026, MG-027 existing outputs, edited generated files | `plan.go` (`newOutput`, `editedDefinition`) | `TestPlanMatchesTheReferenceModel`, `TestEditBeforeRenameIsNeverOverwritten` |
| MG-028 files not named stay | `engine.go` only touches the outputs of the plan | `TestUserFilesWithOurLookingNamesAreNeverTouched`, `TestEveryDurableEffectIsAnInterruptionPoint` (`userFilesUntouched`) |
| MG-029 in place | `service.go` (`canonicalProject`), `cmd/aibox/migratecmd.go` (no `--source`, no `--destination`) | `TestPreviewWritesNothingAndMigratesInPlaceOnly`, grammar cases g28, g38, g39, g40 |
| MG-030 `.gitignore` lines | `plan.go` (`gitignored`) | `TestPlanMatchesTheReferenceModel`, `TestReplacedFileKeepsItsMode` |
| MG-040 to MG-056 conversion | `effective.go`, `definition.go`, `plan.go` | `TestPlanMatchesTheReferenceModel` (outputs byte for byte), `TestGoldenPlansAndOutputsMatchByteForByte` |
| MG-060 to MG-063 private values, key-name hashes, private outputs | `effective.go` (`isSecret`), `source.go` (`structureDigest`), `engine.go` (private outputs 0600/0700) | `TestSecretPatterns`, `TestPlanMatchesTheReferenceModel` (private sha), `TestPrivateOutputsMigrateOnce` |
| MG-064, MG-070 to MG-074 home | `plan.go` (`homeScan`, `homeMounts`) | `TestPlanMatchesTheReferenceModel`, `TestHomeNamesAreNotInThePlan` |
| MG-065 decisions file | `service.go` (`readDecisions`), `plan.go` (`loadDecisions`) | `TestMigrateDecisionsFileIsReadFromOutsideTheProject`, `TestPlanMatchesTheReferenceModel` |
| MG-080, MG-086, MG-087 recompute, resume | `service_apply.go` (`applyLocked`, `resumeChanged`) | `TestEveryDurableEffectIsAnInterruptionPoint`, `TestStaleDigestAndUnknownPlanOfTheParityCases`, `TestJournalWithoutManifestChangedNothing` |
| MG-081 `--yes` with the digest, never a prompt | `service_apply.go` (`Confirmed`), `migratecmd.go` | `TestMigrateCLIFollowsTheParityCases` (`not_authorized` without `--yes`) |
| MG-082 steps, lock, engine identity, journal | `engine.go` (`Run.Apply`, `jappend`, `openJournal`), `journal.go`, `service_apply.go` (`lockedOp`, `lockKeys`), `migratecmd.go` (`engineIdentity`) | `TestLockEngineAndJournalRefusals`, `TestJournalTailIsCutBeforeAppending`, `TestOpenJournalOfAnotherPlanAndDamagedJournal`, `TestJournalLineRoundTrip`, `TestMigrateWithoutAnEngineEndsBeforeAnyEffect` |
| MG-083 backup with bytes and mode, temporary names | `engine.go` (`mkTemp`, `stateWrite`, `cleanupTemps`) | `TestReplacedFileKeepsItsMode`, `TestEveryDurableEffectIsAnInterruptionPoint` (clean and torn) |
| MG-084 compare before activation, no-replace creation, link checks | `engine.go` (`cur`, `parentsOK`, `createFile`), `tree.go`, `tree_linux.go` | `TestEditBeforeRenameIsNeverOverwritten`, `TestEditOfAnActivatedOutputStopsTheApply`, `TestRollbackLeavesTheUsersFile`, `TestNothingIsDoneThroughALinkedParent`, `TestCreateWithoutReplace`, `TestEveryInterruptionPointWithOnlyAHardLink` |
| MG-085 no container, no child except the identity query | `internal/migrate` imports no process package; `migratecmd.go` runs one query | `internal/migrate` imports (`check-architecture.py`), `TestMigrateWithoutAnEngineEndsBeforeAnyEffect` |
| MG-088 plan in progress blocks a preview | `plan.go` (`OtherOpen` hook), `journal.go` (`OtherOpen`) | `TestOpenJournalOfAnotherPlanAndDamagedJournal`, `TestJournalOfAnotherProjectDoesNotCount` |
| MG-089 repeat is `no_change` | `engine.go` (`committed`), `service_apply.go` | `TestApplyRepeatRollbackSequence`, `TestPrivateOutputsMigrateOnce` |
| MG-090 no space, I/O error, partial, timeout, cancel | `engine.go` (`tick`, free-space check), `service_apply.go` (`ioFailure`) | `TestNoSpaceBeforeTheFirstChange`, `TestIOErrorDuringApplyIsPartialAndResumes`, `TestCancelledApplyStopsAtABoundaryAndResumes` |
| MG-091 limits written down | the comparison and the rename are two steps (MG-084); the limit is stated in "Readings" below | the guide `migration`, section `undo` (no test reads the sentences) |
| MG-100, MG-101 rollback, kept files, order | `rollback.go` | `TestRollbackAfterEditKeepsTheEdit`, `TestRollbackInterruptedKeepsEveryEdit`, `TestEveryDurableEffectIsAnInterruptionPoint` (rollback part) |
| MG-103 repeat, unknown plan, other root, digest | `service_apply.go` (`rollbackLocked`) | `TestRollbackRefusals`, `TestStaleDigestAndUnknownPlanOfTheParityCases`, `TestJournalWithoutManifestChangedNothing` |
| MG-104 backup digest check before the first change | `rollback.go` (`verifyBackups`) | `TestRollbackRefusals` (truncated backup) |
| MG-105 lock, engine, no directory removed | `service_apply.go`, `rollback.go` (no `Remove` of a directory) | `TestLockEngineAndJournalRefusals` |
| MG-110, MG-111 envelope, codes, exit classes | `result.go`, `service_apply.go` | `TestSummaryMatchesTheGolden`, `TestMigrateCLIFollowsTheParityCases`; every scenario test checks the exit |
| MG-112 MCP registration and grant | `internal/mcpserver/migrate.go`, `lifecycle.MatchDigestGrant`, `cmd/aibox/lifecycle.go` | `TestMigrateMCPParityAndAuthorization` (p45 to p51), `TestMigrationProgressNotifications`, `TestRegistryMatchesTheGoldens`, `TestOutputSchemasAreTheFrozenContractFiles` |
| MG-113 operation record | `service_apply.go` (`recorder`), `stale.go` | `TestOperationRecordsEndInTheStateOfTheOutcome`, `TestTheRecordOfAKilledRunIsClosed`, `TestARecordOfAnotherPlanStays` |
| MG-120, GD-058 guide topic `migration` | `docs-site/content/docs/guides/migration.md`, `internal/knowledge/store.source.json` | the guide lint in `storegen`, `TestStoreSourceIsTheCatalog`, `TestTaskQueriesRetrieveTheRecipe`; the twelve statements are checked by reading only; the commands on a host are J-MG-33 and J-MG-34 (not run) |
| OI-346, OI-347 | `internal/settings/resolve.go` (`ReducedStart`), `internal/mcpserver/server.go`, `cmd/aibox/lifeflags.go` | `TestMCPServeStartsReducedWithARejectedUserSettingsFile`, grammar cases g41 and g42 |
| MG-130 untrusted input | `source.go`, `engine.go` (confined `os.Root`) | `TestRealLinksInTheProjectAreNeverFollowed`, `TestNothingIsDoneThroughALinkedParent` |
| MG-131 to MG-143 fixtures, seams, tests | `cmd/aibox/migrate_seams_on.go` (tag `mgtest`), `internal/settings/seamenv_mg_*.go` | `TestMigrationSeamVariablesAreUnknownNamesWithoutTheTag`, `go vet -tags mgtest` |
| MG-140 catalogue coverage | the embedded catalogue is the frozen one | `TestEmbeddedDataEqualsTheSources` |
| AR-043 state location | `docs/architecture/catalog.json` ST-14 | `scripts/spec/check-architecture.py` |

Every scenario of `fixtures/scenarios.json` has a test (the names above). The interruption table of `fixtures/interrupts.json` runs for the four cases: apply effects 46, 46, 67 and 46 (c01, c06, c07, c23), rollback effects 47 (c01) and 47 (c06), each equal to the model, with the tree after the apply and the original tree equal to the model's hashes.

## 2026-12-22 Readings and deviations

Where the model and the text differ, the text holds.

1. **Lock key (MG-082).** The key names `.devcontainer/devcontainer.json`, but the lock of operation-core needs an existing regular file below the root, and the migration may be the one that creates it. The lock is taken on `aibox.toml` where that is a regular file (the migration never replaces it), and on `.devcontainer/devcontainer.json` where that is a regular file in a real directory; with neither, apply and rollback end with `io_error` and a message that names the file to put back. `up`, `stop` and `rebuild` take the second key, so they are excluded where a definition exists. A start in the short window after the migration created the definition and before it released the lock is not excluded; that window does not exist when the definition was there before.
2. **Engine identity (MG-082).** The query is `info --format {{.ID}}` through the runtime that the operator policy names (default policy path), as environment-lifecycle@v2 does. `migrate` has no `--policy`, so without a loadable policy there is no runtime to ask and apply and rollback end with `dependency_missing` (exit 4) before any effect. A project can never choose the program.
3. **Apply without `--yes`.** The spec says that `--yes` with the digest is the approval and that the CLI never prompts. Apply and rollback without `--yes` end with `not_authorized` (exit 3, `refused`) before any effect. `--plan-id` and `--digest` are required by the command in every case (`usage_error`); `--yes` alone is `usage_error` (grammar g40).
4. **Identifier and digest order (parity p48, p50).** The identifier is the head of the digest. For an apply, an identifier that is not the head of the given digest gives `input_changed` when the digest is not the plan of the current sources and no journal of that digest exists (parity p48: the real identifier with a stale digest), and `plan_not_found` otherwise. The model derives the identifier from the digest and does not show p48; the parity case holds.
5. **Plan root.** The golden plans name `/ROOT`; a run names the canonical root, so its plan id and digest differ from the golden ones. The tests give the golden root as display root for the byte-for-byte comparison and use the real root for the use-case tests. No output file contains the root, so the trees equal the model's tree hashes.
6. **Executor.** The envelope has `actors.executor` `aibox` (`contract.NewResult`); the goldens of the model hold `operator`. The result tests compare as JSON values and normalise this member; plans and outputs are compared byte for byte.
7. **Owners.** The check for a file of another owner compares the real uid of the file with the effective uid of the process and uses the facts of the seam where given; the model only has the injected facts.
8. **Large output files.** An existing output file over 1 MiB is not read as a v0-generated text; it is reported as `destination_exists` (MG-130 reads each file once up to 1 MiB).
9. **Schema validator.** `customization.schema.json` is checked by a small validator for the keywords that the schema uses (type, enum, const, minimum, required, properties, additionalProperties, items, uniqueItems), to add no dependency. It reports the instance paths of all violations and caps them at eight as the model does. A new keyword in the schema fails the drift test only through its copy; add the keyword to `schema.go` when the schema changes.
10. **Ordered documents.** The plan documents keep the order of the model (`json.dumps(indent=2)` keeps insertion order). `json.go` has an ordered object type and its own `Pretty` and `Canon`. TOML is parsed with the ordered tree of `go-toml/v2/unstable` after `toml.Unmarshal` validated it, so converted files keep the key order of the source.
11. **Test seams.** The build tag is `mgtest` (MG-141), not `aibox_testseams`. The names of the seams are accepted by `internal/settings` only in such a build (`seamenv_mg_on.go`); any other build refuses every `AIBOX_TEST_` name as unknown (exit 2). A crash seam ends the process with exit 137 as a kill would. `AIBOX_TEST_KINDS`, `OWNERS`, `SIZES` and `UNREADABLE` take comma separated `path=value` pairs (the spec does not say how to separate them).
12. **Cancellation.** The context is checked before every durable effect, so a timeout or a cancel stops at a boundary: `partial` with `operation_timeout` (exit 124) or `operation_cancelled` (130) after the first activation, `timed_out` or `cancelled` before it. The journal stays resumable.
13. **Operation record.** The states follow operation-core@v1 (`validated`, `authorized`, `executing`, `inspected`, terminal). The record holds the plan identifier and digest, not the plan.
14. **Human output.** `--format human` adds the plan, digest, manifest, activated flag, changed files and findings to the common summary; its wording is not a contract.
15. **Grammar test.** `cmd/aibox/grammar_test.go` runs every case of `operator-interface/v5/fixtures/cli/grammar.json`; none is left out.
16. **Limit of MG-084 (MG-091).** The comparison of a file with the plan and its rename are two steps. A user who writes the file between them can lose that write: for a replaced file the rename replaces it. For a created file the no-replace rename or the hard link fails if the path exists, and nothing is overwritten. The replaced file's backup holds the content that the plan saw, not the late write. This is the limit that the guide has to state.

17. **Grant of a migration call (MG-081, MG-112).** A grant matches on requester, project root, operation, input digest and expiry. The calls have no configuration path and no runtime context, so these two members of a grant, which the policy schema requires, are not compared. A grant with a resource ID or `allowPurgeHome` never matches.
18. **Refusal order over MCP.** `migrate_preview` needs the operation and an allowed root (LC-081). Without a grant, `apply` and `rollback` end with `not_authorized` before any lock or record when the given digest names the plan; a digest that does not name it gives `input_changed`. An expired grant is `not_authorized` (MG-111 has no `approval_expired`).
19. **Grant in the record.** A CLI record carries the grant `cli-<requestId>`, an MCP record the policy grant. Neither carries a `policyDigest`, so that the two records differ only in the members that `parity.record` allows.
20. **Progress.** `migrate_apply` and `migrate_rollback` send one notification per saved record step, as every mutating operation does (OI-148).
21. **Resume and digest.** A resume needs the whole confirmed digest; before this package only its head was compared through the plan identifier.
22. **Record of a killed run.** Under the environment lock, the next apply or rollback of the same project and digest closes records in `executing` with `operation.InspectInterruption`: `partial` where an output or a remaining temporary file shows an effect or an effect cannot be excluded, `cancelled` only where every output is proven untouched. No warning is added to the result of the run that closes it.
23. **Reduced start (OI-346).** "Selected" files are those of `--settings-file` and `--env-file`. A default user file that is not a regular file is therefore no selection defect, also for the diagnostic resolution of doctor (`Loaded.userSelected`).
24. **Manual home copy (MG-120).** The guide creates a named volume, copies into it and then has the user put its name in place of `aibox-home-${devcontainerId}` in the definition, because the value of `devcontainerId` is not known before the first start. The journey J-MG-33 does not list that edit.
25. **v0 names in the guide.** The page check of docs-matrix@v1 refuses the text of the v0 apply command and of the v0 settings file name, and the guide lint refuses the v0 home name in a fenced block. The guide writes "the `apply` command of v0 `aibox`" and uses the variable `V0_HOME` in fenced commands.

## 2026-12-22 Older suites and gates

Adapted, because the product now implements `operator-interface@v5` and `guidance@v3`:

| File | Change | Reason |
|------|--------|--------|
| `tests/acceptance/v1-16/dr16/contract.py` | reads `guidance@v3` and `operator-interface@v5` | the operator registry has the three migration tools, help lists `migrate`, the schemas are those of v5 |
| `tests/acceptance/v1-16/dr16/j_guidance1.py` | 15 guides; `migration` is no longer a reserved id; the schema `$id` of v3 | `guidance@v3` |
| `tests/acceptance/v1-16/dr16/j_oi.py`, `READINGS.md` OI-R2 | the expected resources are the golden ones plus `aibox://guides/v1/migration` | the v5 registry goldens do not list it |
| `tests/acceptance/v1-14/au14/j_inspect.py`, `READINGS.md` R-X11 | the same addition to the expected resources | as above |
| `scripts/spec/guidance_reference.py` | the lint reads `migrate <sub>` as one command | without it no guide can show a migration command (GD-024) |

`scripts/verify-v1-16.sh` is unchanged: its contract list checks frozen directories, which did not change.

Run against the binaries of this branch and of `origin/main` (2026-12-22, container of the gate image on arm64): the V1-16 suite passes 41 of 41. The other suites differ from `origin/main` only as follows:

- `tests/acceptance/v1-15`, J-PK-02 (a) fails: `processkit-integration@v1` PK-150 allows the name `processkit` in `cmd/`, `internal/` and `features/` only in the knowledge package and one identifier, while `v0-migration@v1` (MG-051, MG-065, `processkitFeature`) requires the migration to name it. The check is **not** changed; it needs a decision.
- `tests/acceptance/v1-09` was already failing on `origin/main` (it reads `operator-interface@v3`, without doctor); it now also reports the migration tools, the command and the guide. It is not changed.
- `tests/acceptance/v1-08`, `v1-11` (J-TW-20), `v1-14` and `v1-18`: no difference beyond the adaptation above; journeys with a missing input (audio builds, lazygit) fail as before.

## 2026-12-22 Spec defects and questions

None blocks the work. Items 1, 2 and 4 above are gaps in the text that the safest reading closes; the integration owner may want to name them in the next version of the specification:

- MG-082 names a key file that does not exist before the migration (reading 1).
- MG-082 and the command list give `migrate` no way to select the policy that names the runtime (reading 2).
- `interfaces.json` `testSeams` does not say how a list is written for the variables `KINDS`, `OWNERS`, `SIZES` and `UNREADABLE` (reading 11).
- The model and the parity case p48 differ on the identifier check (reading 4).
- The reference model (`migration_run.py`) reports a rollback that stops on an I/O error as `failed` with no effect, also after it changed files; MG-090 asks for `partial` with the effects. The product follows MG-090.
- The reference lint of `guidance@v3` (`guidance_reference.py`) reads only `mcp serve` and `operation status` as two-word commands, so it reports `unknown_command` for `aibox migrate preview`, which its own `grammar.json` lists (GD-024). The product lint reads `migrate <sub>`.
- PK-150 of `processkit-integration@v1` and MG-051 of `v0-migration@v1` contradict each other on the name `processkit` in product code.
- The registry goldens of `operator-interface@v5` do not list the resource of the guide `migration` that `store.shipped` of the same version holds.
- MG-120 names the v0 command and MG-091/MG-120 the v0 home, which the page and guide checks refuse as text (reading 25).
- The policy schema requires `configPath` and `runtimeContext` in a grant, which the migration calls do not have (reading 17).
- `operator-interface@v5` `progress.operations` says "the five mutating operations", while OI-148 speaks of every mutating operation and v5 has seven or more (reading 20).

## 2026-12-22 Open points

No item here is a decision of the owner.

- A record of a killed run that stayed in `validated` or `authorized` holds no effect and is not closed: operation-core@v1 gives no transition from these states to `partial`, and the run never said that it executes. A record is closed only by a later apply or rollback of the same plan.
- The lock holds per engine endpoint (MG-091). A run against another endpoint that is still alive is not excluded, so its record could be closed while it runs.
- A request ID that is used again keeps the terminal record of the first run; the second run writes none. This is older than this package.

Not done and not claimed:

- no run with a real container engine, no host journey (J-MG-30 to J-MG-34);
- `scripts/verify-v1-20.sh` was run by this track only as a trial copy with `--no-chain`, without `standards.py check` and without the limit on `check-specs` errors (that run passed); this track did not run it as a whole. An earlier version of this note said that the 96 `check-specs` errors seen then came from no file of this branch. That was wrong: the five errors above the 91 known ones came from the undated `## ` headings of this note, which have since been dated. `standards.py check` needs `standards.py sync` first in a fresh worktree;
- `tests/acceptance/v1-20` is not written or read by this track (an independent person writes it).

## 2026-12-22 Verification round 1

The findings F1 to F6 and the minors 1 to 6 and 8 to 11 are fixed with Go tests; minor 7 is documented (guide, limits). The integration owner decided how (approval delegated on 2026-12-04; these are not answers of the owner).

Choices made in these fixes:

- A path setting that names a private file, or a file with a second hard link, is not read and reports `input_not_read`, also where nothing of it would be read. Private is `.aibox-local.*`, the configured local env file and everything below `.aibox-home` and `.root`, by cleaned path without regard to case and by file identity.
- An audio setting that replaces another value of `PULSE_SERVER` or `AUDIODRIVER` reports `conflicting_alias`, which blocks. The registry has no acknowledge code for it.
- A relative mount source of a project whose Compose file is not in `.devcontainer` reports `volume_manual`.
- A snapshot file that cannot be read reports `source_unreadable`; a snapshot folder with files to export and no `aibox.toml` reports `input_not_read`.
- A token-shaped `config_schema`, `apiVersion`, `kind` or image version is written as `<not written>` with `secret_not_written`; a token-shaped value in a finding message is `<unrepresentable>`.
- The `.gitignore` test is stricter than the reference model: only a line that git honours for the file counts. The model accepts some lines that git does not honour.
- A policy inside the project is refused by `migrate apply` and `rollback` on the CLI (`not_authorized`), and an unusable state directory is `io_error` (MG-111), not `operation_record_unavailable`.

Spec defects for `v0-migration@v2`:

- To be clarified, not a contradiction: a stop midway is `refused` in the frozen scenarios. OPC-103 of `operation-core@v1` (`partial` once effects exist) belongs to the rules of `InspectInterruption`. OPC-012 allows the effect lists only with `partial`, so a refused result names the effects in `changedResources` and in evidence lines, and the record holds `completedEffects`.
- The secret pattern does not cover what MG-060 names: `ENV DB_PASS=...`, `ENV MYSQL_PWD ...`, `ARG PRIVATE_KEY=...` and `ENV API_TOKEN "..."` in `Dockerfile.local` are copied. The product follows the normative pattern.
- The remediation text of `input_not_read` does not mention a private file or a hard link.
- The registry has no code for a value of the user that the audio settings replace.
- Case `c07-named-environments` has a folder below `.aibox-env` without `aibox.toml` and expects no finding, so such a folder is reported only where it holds `AGENTS.md`, `CLAUDE.md` or `context/`.
- The reference model has the looser `.gitignore` rule (see above).

## 2026-12-22 Verification round 2

Verdict READY, eight minor findings. Fixed: an env file that only a snapshot names is private too; `x/**` and `x//` do not ignore the file `x`; a rollback that a damaged journal refuses closes the record of the killed run as `partial` with an unknown effect; the MCP client of the suite waits for the last stderr lines; the guide says how to solve an audio conflict.

Known limits, not fixed:

- If `aibox.toml` is deleted while the first apply of a project runs, a rollback takes another lock key and can run beside it. One more rollback restores the tree.
- A rollback without recorded state can create an empty lock folder in a project that holds the state directory. The same happens with an apply where `<state>/aibox` is a link into the project.
- A token-shaped file name in `docker_compose_override` is written to the plan and the operation record.
- For `v0-migration@v2`: the remediation of `conflicting_alias` does not fit the audio conflict; a code of its own is needed.

## 2026-12-31 v0-migration@v2: newer Debian snapshot of the Template

The starters move to the Debian snapshot 20261230T000000Z (reason: V1-13, vim). MG-043 copies the Template `minimal` byte for byte and the goldens of `v0-migration@v1` hold it, so version 2 is version 1 with regenerated goldens and the new version name; `CHANGES.md` lists the files. No requirement changes. The product, the reference model, the acceptance suite and the gate read version 2.

The points noted above as defects for `v0-migration@v2` are not part of it; they wait for the next version. The tag `spec/v0-migration/v2` is set on the merge commit after the approval; before that the gate needs a local tag.
