# V1-21: Harden the two-actor trust boundary

Implementation track of roadmap phase V1-21 against the frozen contracts `docs/specs/trust-boundary/v1` (leading), `docs/specs/environment-lifecycle/v3`, `docs/specs/credential-transfer/v3` and `docs/specs/operator-interface/v6`. Branch `feat/v1-21-trust-boundary`. The acceptance suite (`tests/acceptance/v1-21`) belongs to the tests track and is not written or read here. Every product test runs against the fake Dev Container CLI and the fake container engine; no real engine was used.

## 2026-12-22 Plan and state

1. Classifier of `credential-transfer@v3` (`internal/credentialdelivery`). Done.
2. Lifecycle of `environment-lifecycle@v3` (`internal/lifecycle`, `internal/operation`, `cmd/aibox`). Done.
3. `operator-interface@v6`, redaction, harness merge, `SECURITY.md`. Done.
4. Security page, changed pages, knowledge store, this note, `scripts/verify-v1-21.sh`. Done.
5. Older suites: see "Older suites and gates".

Open before the phase is closed: the host journeys of the specification on a disposable `linux/amd64` host with Docker, the acceptance suite of the tests track, and the review of both.

## 2026-12-22 Trace

Code paths are below `internal/`. `attacks` is `TestTrustBoundaryAttacksAndTwins` (`lifecycle/attacks_test.go`): every case of `environment-lifecycle/v3/fixtures/attacks.json` and its twin, named by case ID. The case of a CLI usage error (a flag that does not exist) is left to the grammar tests.

| Requirement | Code | Test |
|---|---|---|
| TR-001, TR-002, TR-072 claims, limits, costs | `docs-site/content/docs/security.md` | read; `scripts/build-docs.sh` |
| TR-003, TR-005 nothing from inside the container gives authority | `lifecycle/service.go` (operator policy), shipped Templates unchanged | `TestPolicyRefusalsLeaveNoRecord`, `TestMCPGrants`; on a host: J-TR-01, J-TR-12 |
| TR-004 authority only from the policy | `lifecycle/policy.go`, `approval.go` | `TestInvalidPolicyFixturesAreRefused`, `TestMCPGrants`, `attacks` (grant cases) |
| TR-010 one read | `lifecycle/inputs.go` | `attacks` (digest cases), `TestSeamFile` (tag `trtest`) |
| TR-011, TR-012, LC-360 local Features | `lifecycle/localfeatures.go` | `attacks` (feature cases) |
| TR-013, LC-361 to LC-363 merged configuration, private copy, lockfile | `lifecycle/preflight.go` | `attacks` (metadata cases), `TestDelegatedArgv` |
| TR-014, TR-016, LC-364, LC-365 running and stopped members | `lifecycle/runtimechecks.go` | `attacks` (runtime, mount and stopped cases) |
| TR-015, TR-017, TR-024, LC-366, LC-367 mounts, build sources, protected paths | `lifecycle/sources.go`, `substitute.go`, `protected.go`, `composetrust.go` | `attacks` (protected, bind and Compose cases) |
| TR-018, TR-025 to TR-027, LC-370 to LC-376 writers, pause, unpause, revalidation | `lifecycle/writers.go`, `ops_build_up.go`, `ops_rebuild.go`, `journal.go`, `ops_read.go` | `attacks` (pause cases) |
| TR-019, LC-368 changed input | `lifecycle/changed.go`, `approval.go` | `attacks` (changed cases) |
| TR-020 refusals without approval | `lifecycle/definition.go`, `credentialdelivery` | `TestGateRefusals`, `attacks` |
| TR-021 workspace mount | `lifecycle/runtime.go` | `TestNativeArgvIsExact`, `attacks` (`gitroot-worktree`) |
| TR-022, TR-023 build options and namespaces | `credentialdelivery` | `TestTrustBoundaryRules`, the v3 fixtures |
| TR-028, LC-369 variables and booleans | `lifecycle/definition.go`, `composetrust.go` | `attacks` (variable cases) |
| TR-030, TR-035 host hooks | `lifecycle/hookfiles.go`, `approval.go`, `policy.go` | `attacks` (hook cases) |
| TR-040, TR-041 no effect of a refusal, no widening | `lifecycle/service.go`, `mutate.go` | `TestDefinitionRefusalsMakeNoChildCall`, `TestReplayAndRequestIDReuse`, `attacks` |
| TR-042, TR-043 exact deletion | `lifecycle/ops_stop_remove.go`, `identity.go` | `TestRemoveRunningAndAgain`, `TestPurgeRefusals`, `TestIdentitySwapBetweenDiscoveries`, `attacks` |
| TR-050 to TR-053, LC-377 secrets and control characters | `redact/clean.go`, `redact/redact.go`, `logread`, `logging`, `output`, `lifecycle/text.go` | `TestSplitSecretsAreRedacted`, `TestSecretLinesAreRedacted`, `TestTail`, `TestSplitFormatCharacterInTheFixtureLog` |
| TR-060 harness merge | `harnessmerge/run.go` | `TestLinksPlacedDuringARun` (tag `trtest`), `TestMakeDirectoriesChmodsOnlyWhatItCreated` |
| TR-070 | `SECURITY.md` | read |
| TR-071 | repository setting: private vulnerability reporting answered `enabled: true` on 2026-12-22 | J-TR-16 |
| LC-378 older records | `operation/record.go` (new members are optional) | `TestStatusAndOperationStatus` |
| OI-035, OI-040, OI-108 | `mcpserver`, `schematest`, `lifecycle/policy.go`, `logread` | `TestOutputSchemasAreTheFrozenContractFiles`, `TestRegistryMatchesTheGoldens`, `attacks` (grant), `TestSplitFormatCharacterInTheFixtureLog` |

## 2026-12-22 Readings

Where two texts differ or a text is silent, the reading that refuses more was taken.

1. `--device-cgroup-rule` without a value is `privileged`.
2. `forbiddenRuntime` applies `CapAdd`, `SecurityOpt` and `Devices` also where the definition states them; a definition that states them is refused as `privileged` before.
3. **Contradiction.** LC-366 speaks of a mount source "of any origin", but the fixtures `compose-volume-*` expect `not_authorized` for a volume whose `device` option names a folder. The fixtures hold: such a `device` is not a mount source. It is still checked against the protected paths, except where the device is a broad folder.
4. The file format of the seams is not specified; it is fixed for both hooks. `AIBOX_TEST_TR_SWAP_AFTER_READ` and `AIBOX_TEST_TR_BEFORE_WRITE` name a JSON array of `{"path","content"}` or `{"path","symlink"}`, applied in order, paths relative to the project root; `symlink` replaces whatever is at the path. A file that is missing, unreadable or malformed, a path that is not local and a failed write end the `trtest` build with status 70 and a message on standard error.
5. `aibox-harness merge` refuses a variable `AIBOX_TEST_TR_*` in a build without the tag `trtest`.
6. A volume of a member counts as writing the project where the definition declares its bind `device`; no further engine call is made for it.
7. The folder of the log file is a protected path as written. A log file directly in the home folder therefore refuses every source below the home folder.
8. A link or an absent source that the engine reports for a stopped member is `invalid_input`, as the attack case expects.
9. LC-082 with `--yes`: the summary is written to standard error before the delegated `up`; discovery calls may precede it.
10. In `read_logs` the new first redaction step does not change which lines count as cut.

## 2026-12-22 Older suites and gates

Go tests of earlier phases that were changed because the contract changed the behaviour:

- `lifecycle`: the argument vectors of `up` and `exec` hold `--mount-workspace-git-root false`; `build` discovers the environment before it delegates; `up` of a stopped container is confirmed where no run is recorded; the fake CLI answers `read-configuration` and the fake engine `pause`, `unpause` and the new inspect members; host hooks are no longer refused at the gate; `PreUpCheck` returns the loose members too; test roots moved out of the folder of the lock directory, which is now a protected path.
- `logread`, `lifecycle`, `knowledge`, `architecture`, `mcpserver`, `cmd/aibox`: the contract files of `operator-interface@v5` are read from version 6.
- `mcpserver`, `schematest`: the result schemas of `inspect_workspace` and of the lifecycle tools are those of `operator-interface@v6` and `environment-lifecycle@v3`.
- `scripts/spec/check-lifecycle-docs.mjs` (run by the V1-08 and V1-09 gates) reads `environment-lifecycle@v3`; the statement that host hooks are refused with the follow-up V1-09 became the statement that the command runs on this computer.
- `harnessmerge`: a directory behind a link that leaves the project is no longer created.

## 2026-12-23 Values that CLI 0.89.0 writes into generated files

Read from the source of the vendored CLI. "up file" and "build file" are the two
Compose files that it generates for a Compose definition; YAML ends a line at
LF, CR, U+0085 (YAML 1.1 and compose-go), U+2028 and U+2029. Every unquoted
value that a project can influence has an allow-list (LC-389).

| Value and file | From | Quoting | Bounded by |
| --- | --- | --- | --- |
| version line, both files | first `^\s*(version:.*)$` of the first Compose file | none | version form; the comment names its characters |
| service name, both | `devcontainer.json` | none in the build file, `'` in the up file | service form |
| `_DEV_CONTAINERS_BASE_IMAGE`, build | `build.target`, else label of the last `^\s*FROM.*` | none | target form, also for the label; same last FROM as Docker; `dockerfile_inline` refused |
| `_DEV_CONTAINERS_IMAGE_USER`, build | `USER` (Features only) | none | LC-390, user form |
| `user:`, `cap_add`, `security_opt`, up | configuration, Features, image metadata | none | user, capability, security option forms |
| volume `source:target`, volume keys, up | mounts of the same origins | none | Compose path form, volume form |
| `image:`, up | name of the CLI, or primary `image` with `-uid` | none | image form |
| `environment`, up | `containerEnv` | `'`, escaped | name form, value form |
| `labels`, up | CLI, `--id-label`, and `devcontainer.metadata` with project values such as `customizations` (`up` without a build or Feature) | `'`, `$` and `'` doubled | the quoting |
| `entrypoint` lines, up | Features, image metadata | inside `"`, not escaped | entrypoint form (no `"`, `\`, `$`, control) |
| image entrypoint and command, up | image, configuration | JSON | JSON escaping |
| `cache_from`, build | `--cache-from`, which aibox does not pass | none | not of the project |
| `dockerfile`, `context`, `additional_contexts`, build | cache folders of the CLI | none | not of the project |
| `BUILDKIT_INLINE_CACHE`, `init`, `privileged`, gpu block | constants | none | |

The generated Dockerfiles (FROM, `# syntax`, ENV, LABEL, Feature option files)
run in the build only; `updateUID` and builds without Compose take argument
vectors. `testdata/cli-image-user/record.py` records the base image value with
and without a Feature.

## 2026-12-23 Two readers of `compose config` (R4-1)

The CLI parses what `compose config` prints with js-yaml, which ends a line at
LF and CR. compose-go v2.17.0 writes a value of several lines that ends in
U+2028 or U+2029 as a block without a line feed, so the next line of the output
belongs to the value for the CLI. LC-389 now refuses such characters in every
key and value of the definition (`internal/lifecycle/composechars.go`).

An LF value hides nothing: compose-go output read by the `load` of the CLI's
bundle gave every value and its neighbours back for the chosen cases (leading
blanks, `|+`, trailing `\`, 60000 characters) and for 18000 random values.

A comparison of the printed model with the checked one is not built: aibox
runs no `compose config` (LC-331), so it needs a new call of the runtime in
the frozen contract and a second YAML reader with the line rules of the CLI.

A target, image or user of the primary service that begins like a date
(`2200-33-32`) is refused: `compose config` may write it without quotes and the
CLI reads a date (`writtenValues.dateLike`). Fuzzing compose-go v2.17.0 against
the CLI's js-yaml load showed no other type change of a string.

## 2026-12-24 Variables in USER and FROM (LC-390)

The gate showed `ARG E=global` / `FROM base` / `USER $E` accepted as `global`
where the engine takes `E` of the base image. aibox no longer follows an order
of the builder: a variable has a value only where every place that defines it
(ARG, ENV, build argument, base image) gives the same one, and a stage sees a
preamble ARG only where it declares the name. Differential fuzzing against
`podman build` checks that no accepted Dockerfile ends with another user.
An `ONBUILD` trigger of the base image, or of a parent stage, that sets `ARG`,
`ENV` or `USER` is refused.

`lineend-passed-variable` was a case error: `TERM` reaches the attach child
only, so no child of `build` or `up` holds it.
