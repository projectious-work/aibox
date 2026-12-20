# V1-20: Migrate a v0 project to v1

Implementation track of roadmap phase V1-20 against the frozen contract `docs/specs/v0-migration/v1` (and `docs/specs/operator-interface/v5` for the command). Branch `feat/v1-20-migration`. The acceptance suite (`tests/acceptance/v1-20`) belongs to the tests track and is not written or read here.

## 2026-12-20 Plan and state

1. Package `internal/migrate`, domain and plan: safe reading of the v0 sources, mapping, decisions, secret rules, plan with digest, findings, goldens. Done.
2. Apply with journal, backup, temporary names, no-replace creation, link checks, lock, free space, resume; rollback with its own journal records and resume. Done.
3. CLI `migrate preview|apply|rollback`. Done.
4. Catalogue (package, state location ST-14), architecture page, this note. Done.

Not in this phase, open until the merge of V1-16 (see "Open points"): the three MCP tools, OI-346, OI-347, the guide topic `migration`, the knowledge store.

## Reference model

`scripts/spec/migration_{reference,run,cases,catalog}.py` is non-normative but exact. The Go plan is a port of `plan()`; the apply and rollback are a port of `Run`, with `tick()` at the same places, so the number of durable effects of every case equals the model. `internal/migrate/testdata/export-cases.py` (a `uv` script) writes `projects.json` (the 72 projects that the case file generates, with their facts and decisions) and `model-plans.json` (what the model computes for each); the tests read both. The embedded catalogue and Template files in `internal/migrate/data/` are copies; `TestEmbeddedDataEqualsTheSources` fails if one drifts from its frozen source or Template.

## Trace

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
| MG-091 limits written down | the comparison and the rename are two steps (MG-084); the limit is stated in "Readings" below | the guide that states it is open (MG-120) |
| MG-100, MG-101 rollback, kept files, order | `rollback.go` | `TestRollbackAfterEditKeepsTheEdit`, `TestRollbackInterruptedKeepsEveryEdit`, `TestEveryDurableEffectIsAnInterruptionPoint` (rollback part) |
| MG-103 repeat, unknown plan, other root, digest | `service_apply.go` (`rollbackLocked`) | `TestRollbackRefusals`, `TestStaleDigestAndUnknownPlanOfTheParityCases`, `TestJournalWithoutManifestChangedNothing` |
| MG-104 backup digest check before the first change | `rollback.go` (`verifyBackups`) | `TestRollbackRefusals` (truncated backup) |
| MG-105 lock, engine, no directory removed | `service_apply.go`, `rollback.go` (no `Remove` of a directory) | `TestLockEngineAndJournalRefusals` |
| MG-110, MG-111 envelope, codes, exit classes | `result.go`, `service_apply.go` | `TestSummaryMatchesTheGolden`, `TestMigrateCLIFollowsTheParityCases`; every scenario test checks the exit |
| MG-112 MCP registration | not done (open) | open |
| MG-113 operation record | `service_apply.go` (`recorder`) | `TestOperationRecordsEndInTheStateOfTheOutcome` |
| MG-120 guide topic `migration` | not done (open) | open |
| MG-130 untrusted input | `source.go`, `engine.go` (confined `os.Root`) | `TestRealLinksInTheProjectAreNeverFollowed`, `TestNothingIsDoneThroughALinkedParent` |
| MG-131 to MG-143 fixtures, seams, tests | `cmd/aibox/migrate_seams_on.go` (tag `mgtest`), `internal/settings/seamenv_mg_*.go` | `TestMigrationSeamVariablesAreUnknownNamesWithoutTheTag`, `go vet -tags mgtest` |
| MG-140 catalogue coverage | the embedded catalogue is the frozen one | `TestEmbeddedDataEqualsTheSources` |
| AR-043 state location | `docs/architecture/catalog.json` ST-14 | `scripts/spec/check-architecture.py` |

Every scenario of `fixtures/scenarios.json` has a test (the names above). The interruption table of `fixtures/interrupts.json` runs for the four cases: apply effects 46, 46, 67 and 46 (c01, c06, c07, c23), rollback effects 47 (c01) and 47 (c06), each equal to the model, with the tree after the apply and the original tree equal to the model's hashes.

## Readings and deviations

Where the model and the text differ, the text holds.

1. **Lock key (MG-082).** The key names `.devcontainer/devcontainer.json`, but the lock of operation-core needs an existing regular file below the root, and the migration may be the one that creates it. The lock is taken on `aibox.toml` (a v0 project always has it and the migration never replaces it), and additionally on `.devcontainer/devcontainer.json` where that is a regular file in a real directory. `up`, `stop` and `rebuild` take the second key, so they are excluded where a definition exists. A start in the short window after the migration created the definition and before it released the lock is not excluded; that window does not exist when the definition was there before.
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
15. **Grammar test.** `cmd/aibox/grammar_test.go` now runs `operator-interface/v5/fixtures/cli/grammar.json`. Two cases are listed as open (g41, g42 of `mcp serve --migration-decisions`); g03 does not require `aibox doctor` yet (V1-16).
16. **Limit of MG-084 (MG-091).** The comparison of a file with the plan and its rename are two steps. A user who writes the file between them can lose that write: for a replaced file the rename replaces it. For a created file the no-replace rename or the hard link fails if the path exists, and nothing is overwritten. The replaced file's backup holds the content that the plan saw, not the late write. This is the limit that the guide has to state.

## Spec defects and questions

None blocks the work. Items 1, 2 and 4 above are gaps in the text that the safest reading closes; the integration owner may want to name them in the next version of the specification:

- MG-082 names a key file that does not exist before the migration (reading 1).
- MG-082 and the command list give `migrate` no way to select the policy that names the runtime (reading 2).
- `interfaces.json` `testSeams` does not say how a list is written for the variables `KINDS`, `OWNERS`, `SIZES` and `UNREADABLE` (reading 11).
- The model and the parity case p48 differ on the identifier check (reading 4).

## Open points

Waiting for the merge of V1-16 (nothing of this exists here, nothing was started):

- the MCP tools `migrate_preview`, `migrate_apply`, `migrate_rollback` in the context `operator` (MG-112, OI-001, OI-003, parity cases p45 to p51 on the MCP side, p51 is MCP only);
- OI-346 (reduced start of `mcp serve` with a rejected user settings file) and OI-347 (`mcp serve --migration-decisions`; grammar cases g41 and g42);
- the guide topic `migration` (MG-120, `guidance@v3`) and the embedded knowledge store, and the `docs.mustMention` terms of the pages (OI-303);
- the `doctor` entry of the help text (grammar g03).

Open in this phase:

- the operation record of a run that is killed stays in the state `executing`; `migrate` does not reconcile such records (the lifecycle service does this in `BeginMutation`, LC-354, for the records of its own environments). The journal of the plan is the authority for what happened and the next apply resumes from it; a decision is needed whether the next migrate call shall close the stale record (operation-core@v1 states no rule for a record without a lifecycle environment).

Not done and not claimed:

- no run with a real container engine, no host journey (J-MG-30 to J-MG-34), no network;
- `tests/acceptance/v1-20` is not written (an independent person writes it);
- the Hugo documentation build was not run for the changed architecture page.
