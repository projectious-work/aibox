# V1-18 local diff and PR review

V1-18 implements `workspace-review@v2` (`spec/workspace-review/v2`; the integration owner's correction of `workspace-review@v1` after the integration run of 2026-12-19, which closes SD-9 to SD-13; v1 stays frozen and unchanged; the decisions in v2 are the integration owner's, under the owner's delegated approval, not answers of the owner). The first implementation was written against v1 (tag `spec/workspace-review/v1`). Implementation commits never
change `spec/`. Branch: `feat/v1-18-impl`, stacked on the V1-12 phase branch (implementation track; the acceptance suite
`tests/acceptance/v1-18` is written by a separate track and was not read here). The contract names `terminal-workspace@v2` and
`operator-interface@v3`; the code reads `terminal-workspace@v3` (v3 only adds background-work attention, which this phase does not
touch) and uses no part of `operator-interface` (gap G4).

## 2026-12-20 Plan and status

| Package | Delivery | Where | Status |
|---|---|---|---|
| WP0 | review core: classifier, remote and web URL, credential categories, renderer, denylist, diff and status parser, doctor report, selection reader | `internal/review`, `internal/review/{gitx,reviewlog,reviewtest}` | done |
| WP1 | opt-in Feature `workspace/review`, pins (delta 0.23.0, gh-dash 4.27.0), marker, include, profile hook | `features/src/workspace/review`, `features/test/review.test.mjs`, `scripts/v1-05-features.{mjs,sh}` | done; pins `unverified` by design |
| WP2 | helper `aibox-review`: diff, status, render, lazygit, classify, doctor | `cmd/aibox-review` | done |
| WP3 | `pr fetch`, `web`, `dash` with the acknowledgement, credential visibility | `cmd/aibox-review/{pr,web,dash,probe}.go`, `internal/review/{denylist,credentials,boundary,remote}.go` | done |
| WP4 | example, six pages, generated blocks, docs check, offline gate, this note | `examples/customized`, `docs-site/content/docs/{workspace/review,credentials/github.md}`, `scripts/spec/{build,check}-review-docs.py`, `scripts/verify-v1-18.sh` | done |

## 2026-12-20 Requirement trace

| Requirement | Code | Test |
|---|---|---|
| RV-001, RV-057, RV-063 (no host authority, no `open`, no `BROWSER`) | `cmd/aibox-review/main.go` dispatch table | `TestSynopsisSubcommands`, `TestVersionUnknownCommandAndRefusedFlags`; `profile.d` test (no `BROWSER`) |
| RV-002, RV-003, RV-004 (one Feature, pins, targets) | `features/src/workspace/review/{install.sh,pins.json}` | `features/test/review.test.mjs` (arch, unverified pin refused before any change, checksum mismatch, packaged pins refused while unverified) |
| RV-005 (tools from the base and git-ui Features) | `probe.go` tool lookup, `doctor.go` | `TestDoctorReports...`, doctor goldens (13 cases) |
| RV-006, RV-007, RV-025, RV-054 (container user, no override, environment allowlist) | `internal/review/gitx/gitx.go` `Environment`, `cmd/aibox-review/main.go` flag parser | `gitx_test.go` environment test, `TestEnvironmentOfTheCallerDoesNotReachGit`, `TestRefsAndPathsAreValidated` |
| RV-009 (options, hosts, aliases, inert keys) | `install.sh` option check, `web.go` hosts and aliases | `review.test.mjs` (aliases), `TestWebHostsFromTmuxAndAliases` |
| RV-010 to RV-018, RV-020, RV-021 (tasks, git invocation, summary, status) | `diff.go`, `internal/review/{diff,utf}.go`, `gitx/repo.go` | `TestDiffAndStatusGoldensThroughTheCommand`, `gitx_test.go` goldens, `TestLargeDiffIsTruncatedAtTheBound`, `TestBinaryAndConflict`, `TestControlCharactersAndNonUTF8Paths`, `TestNothingChangesInTheRepository`, `TestPagerSelectionAndSideBySide` |
| RV-019, RV-023 (`pr fetch`, denylist) | `pr.go`, `internal/review/denylist.go` | `TestPRFetchReadsOneRefAndRefusesUnsafeConfiguration`, `TestPRFetchRefusesUnsafeKeysAndStartsNothing`, `gitx_test.go` denylist goldens |
| RV-022 (exit and error codes) | `internal/review/errors.go`, `main.go` `fail` | `TestVersionUnknownCommandAndRefusedFlags` (error object against the schema) |
| RV-024 (delta `--config`, premise U8) | `diff.go` `runPager` | `TestPagerSelectionAndSideBySide`, `TestDeltaWithoutGeneratedConfigUsesNoGitconfig` |
| RV-030 to RV-033 (no bound key, snippets, collisions) | no code; docs and render allowlist | `check-review-docs.py`; render goldens (no key binding) |
| RV-040 (`classify`) | `internal/review/classify.go`, `web.go` `cmdClassify` | `golden_test.go` (cases), `TestClassifyThroughTheCommand` |
| RV-041 to RV-046 (boundary, `dash`, categories, statements) | `dash.go`, `internal/review/{boundary,credentials}.go` | `TestDashStartsOnlyAfterYes`, `TestDashRefusals`, `TestDashExitCodeAndNativeConfig`, credential goldens, `TestReleaseBinaryHasNoSeamAndRefusesTheLaunch` |
| RV-047 to RV-049 (generated key sets) | `internal/review/render.go` `CheckClosed` | render goldens (7 cases byte for byte) |
| RV-050, RV-051, RV-053 (canary, no credential read, redaction) | `credentials.go`, `errors.go` `RedactURLs` | `TestDashLogHoldsNoCredential`, `TestDoctorReportsCredentialCategoriesWithoutValues`, `TestWebFallback` (canary URL), `TestPRFetch...` (canary in the failure message) |
| RV-052 (review log) | `internal/review/reviewlog` | `TestDashLogHoldsNoCredential` (fields, mode 0600, component, request id) |
| RV-055 (`lazygit` child) | `dash.go` `cmdLazygit`, `LGConfigValue` | `TestLazygitChildGetsTheHookValue` |
| RV-056 (no credential helper by aibox) | render allowlist | render goldens; docs |
| RV-060 to RV-065 (`web`) | `web.go`, `internal/review/remote.go` | web goldens (`golden_test.go`), `TestWebFallback`, `TestWebHostsFromTmuxAndAliases` |
| RV-070 to RV-079 (theme input, closed set, noColor, native overrides) | `selection.go`, `render.go` | `selection_test.go` (22 mutations against the frozen schema), render goldens, `TestRenderGoldensThroughTheCommand`, `TestNativeFilesAreNeverTouched`, `TestRenderRefusesInvalidRecordsAndUnsafeTargets` |
| RV-080 to RV-088 (generation, include, hook, stale) | `cmd/aibox-review/render.go`, `install.sh`, `profile.d/aibox-review.sh` | `TestRenderCrashLeftoversAndRetention`, `review.test.mjs` (include once, hook) |
| RV-090 to RV-094 (doctor) | `doctor.go`, `probe.go`, `internal/review/doctor.go` | doctor goldens, `TestDoctorReports...`, `scripts/verify-v1-18.sh` demo |
| RV-095 (example) | `scripts/spec/render-devcontainer-examples.mjs`, `examples/customized` | `validate-examples.mjs`, `cmd/aibox` `TestV104StarterCLIMCPParity` (list updated) |
| RV-100 to RV-103 (documentation) | `docs-site/content/docs/{workspace/review,credentials/github.md}` | `scripts/spec/check-review-docs.py`, `build-review-docs.py --check`, Hugo build |
| RV-127 (signals; the git group ends with its caller; the pager is not orphaned) | `cmd/aibox-review/signals.go`, `gitx/gitx.go` `Run` | J-RV-06 `hz-signal-fetch` (SIGINT, SIGTERM, SIGHUP), J-RV-02 `hz-signal-pager`, J-RV-14 `hz-hook-timeout-kill` |
| RV-128 (partial clone: `objects_missing`, no connection) | `gitx/gitx.go` `Environment` (`GIT_NO_LAZY_FETCH=1`), `gitx/repo.go` `run` | J-RV-04 `hz-lazy-*` (uploadpack, ssh, credential helper with a loopback listener, submodule) |
| RV-129 (a cut bounded read is `bound_exceeded`) | `gitx/repo.go` `runBounded`, bounds | J-RV-03 `hz-bound-summary`, `hz-bound-status`, `hz-bound-values`; J-RV-04 `hz-config-over-bound` |
| RV-110, RV-111 (v0 mapping) | none (contract check) | `scripts/spec/validate-contracts.py` |
| RV-120 to RV-124 (test seams, release has none) | `seams_release.go`, `seams_rvtest.go` | `TestReleaseBinaryHasNoSeamAndRefusesTheLaunch`, `TestTestBuildHasTheSeams`, the gate |

## 2026-12-20 Readings

- **R-V3**: the contract names `terminal-workspace@v2`; the code is at v3, which adds only background-work attention. Nothing of v3 is used.
- **R-SEAMS** (RV-043, RV-123): the seams exist only with the build tag `rvtest` (`cmd/aibox-review/seams_rvtest.go`). `AIBOX_TEST_RV_ROOT`
  prefixes the absolute system paths (`/usr/local/bin`, `/usr/local/lib/aibox/review`, `/usr/local/share/aibox/review`, `/etc/gitconfig`, `/usr/bin`, `/bin`) and the
  tool search path; `AIBOX_TEST_RV_ANSWER_FILE` names the file from which `dash` reads the answer and skips the terminal check. The release
  binary holds neither string (a test builds it and searches). The offline gate calls `tests/acceptance/v1-18/run.sh --aibox-review <rvtest build>
  --aibox-review-release <release build> --repo <root> [--evidence <dir>]`; this command line is the implementation track's proposal, to be
  reconciled with the tests track.
- **R-CLASSIFY-FETCH** (RV-019 and RV-040): the `pr fetch` child carries `-c` options, which `classify` reads as `unclassified`
  (`config_override`); the class `network_read` of RV-019 is read for the logical command `git fetch -- <remote>`.
- **R-STALE** (RV-077, RV-087): `generation-manifest.schema.json` is closed and has no member for the stale input that `render.staleInput` says is "recorded in the
  manifest". The input digest is kept in the sidecar file `$HOME/.config/aibox/review/stale-input` (64 hex characters); where it is absent
  the manifest's `inputDigest` of the selected generation is compared instead.
- **R-ENV** (RV-025): delta, less and tmux children get the first group of the allowlist, delta and less also `COLORTERM`; `XDG_CONFIG_HOME` goes to every child.
- **R-DOCTOR-VERSIONS**: `expected` is `0.66.2` for lazygit and `2.103.3` for gh (tool-catalog), the pinned delta version from the marker (`deltaPinned`), `null` for git and gh-dash.
- **R-INCLUDE** (RV-082): `include_path_mismatch` is reported only when an include naming `aibox/review/current/gitconfig` exists in `/etc/gitconfig` and expands to a path other than the one of this `HOME`.
- **R-FILTER**: repository filter drivers are not neutralized; the notice `repository_filter_driver` names them (a known limit of the contract). A test with a hostile filter would start the program by design and is therefore a notice test only.
- **R-PINS** (RV-003; superseded on 2026-12-31, see the last section): the packaged `pins.json` records version and both checksums but keeps `status: "unverified"`, because RV-003 sets `verified` only by the release host run. The installer refuses it before any change (asserted offline). Component tests use a test pins file through `AIBOX_REVIEW_PINS_FILE` under a test root.
- **R-PROFILE**: the hook is `profile.d/aibox-review.sh`; it exports `LG_CONFIG_FILE` only where unset and runs `render --if-stale` through `timeout 2`; it is silent and returns 0. Where `timeout` is missing it does not render (no background process).
- **R-BUILD**: `aibox-review` is a separate executable (`cmd/aibox-review`), not a build of `cmd/aibox`; the contract text "a build of the aibox executable" (executables) is read as the Go build of this repository (RV-001 forbids a new command of `aibox`).

## 2026-12-20 Spec defects found

| Id | Defect | Reading |
|---|---|---|
| SD-1 | the manifest schema has no member for the stale input (see R-STALE) | sidecar file |
| SD-2 | RV-019 says `network_read` for the fetch, while the classifier reads the `-c` options as `config_override` | see R-CLASSIFY-FETCH |
| SD-3 | the contract names terminal-workspace@v2 and operator-interface@v3 while v3 and v4 exist | see R-V3 |
| SD-4 | `pins.schema.json` fixes `kind` to `release-archive`, but gh-dash publishes bare executables; delta publishes no checksum file | kind kept; the source field says "bare executable"; the second source for delta is the release asset digest of GitHub |
| SD-5 | `doctor.localDiff.pager` has no `none` value, while the diff summary has one; the doctor reports `less` also where `less` is absent | `less` |
| SD-6 | `log-event.schema.json` `$ref`s the schema of settings-and-logging, so a validator needs it resolved | resolved by the suite and cross-checked with jsonschema (section Log events) |
| SD-7 | `review-error.schema.json` forbids a URL userinfo with a negative lookahead that Go's regular expressions lack | `reviewtest.ValidateErrorObject` removes that keyword and checks it with `HasURLUserinfo` |
| SD-8 | RV-123 mentions a "fake `/proc`" seam; no requirement needs one | not built |
| SD-9 | RV-091 allowed no tool other than the version probes, while `credentials.detection` has doctor run `git config --get-all` and the repository reads | **closed** by workspace-review@v2 C-3: `doctor.gitReads` states `git rev-parse`, `config` and `remote` with the prefix of RV-012; J-RV-10 follows it |
| SD-10 | RV-018 demanded no index refresh, but `git diff` with the frozen prefix and `--no-optional-locks` rewrites the stat data of a stat-dirty index (git 2.47.3) | **closed** by workspace-review@v2 C-4: RV-018 states the equality that holds; J-RV-05 repeats every command on a stat-dirty copy |
| SD-11 | `tasks.gitInvocation.diffFlags` listed `--color=always` for every diff child, RV-013 colours only on a terminal | **closed** by workspace-review@v2 C-5 (`colorFlag`): content child on a terminal only, summary children always; J-RV-02 checks both runs and the equality of the summaries |
| SD-12 | premise U1 false: lazygit 0.66.2 migrated and rewrote the generated file (`git.pagers`, `pager`) | **closed** by workspace-review@v2 C-1, RV-049, RV-125: `git.diffRenderers` with `command` and `colorArg`; goldens of v2; J-RV-13 starts the real lazygit (SHA-256 before and after, then `render` with `changed` false); J-RV-19 repeats it on the host |
| SD-13 | premise U10 false: lazygit 0.66.2 fails on a missing, directory or dangling listed file of `LG_CONFIG_FILE`, which the hook always listed | **closed** by workspace-review@v2 C-2, RV-126: render first, list only regular files or links to one, leave the variable unset where neither exists; the two limits (a native file created later, a native file deleted later) are on `local-diff.md`; J-RV-14 covers the cases |

## 2026-12-20 Third-party pins (evidence of 2026-12-19; nothing is marked verified)

| Tool | Version | Source and checks |
|---|---|---|
| delta | 0.23.0 (0.24.0 and 0.25.0 were less than 14 days old) | `delta-0.23.0-x86_64-unknown-linux-musl.tar.gz` sha256 `1472cad04c27ef25e986a04bdec77f8eb0c2ba3b1a8c9c0a5ac5440e2a10c17a`; `delta-0.23.0-aarch64-unknown-linux-gnu.tar.gz` sha256 `372f3247b8a53201f254a914afebf168e56428d2bb4a2066c6cdf917c6a2ba21`; both equal my download and the digest GitHub shows for the asset; the producer publishes no checksum file; the amd64 binary printed `delta 0.23.0` (run by emulation on an aarch64 host) |
| gh-dash | v4.27.0 (v4.28.0 was published the same day) | `gh-dash_v4.27.0_linux-amd64` sha256 `45f9765e1870e4b81c05b4ee7e87449a8222bf589b69f354484709377275ee5f`; `gh-dash_v4.27.0_linux-arm64` sha256 `06628ac22ef30e9e94237b86fad59c4b04ca9154183e54bfc7b9eea105f2eb05`; both equal the producer's `checksums.txt` and my download; the amd64 binary prints module version v4.27.0 |

## 2026-12-20 Premise observations (version 2 records U1, U2 and U10 as `observed`; the others stay `unverified`)

- U4: git 2.47.3 included `~/.config/aibox/review/current/gitconfig` through `/etc/gitconfig`-style `include.path` and ignored the missing file.
- U5: every syntax theme of the table is listed by `delta --list-syntax-themes` (0.23.0, 29 themes); the rendering of the fixture diff with the generated file was not run on the pinned binary.
- U8: with `--config FILE`, a `delta.file-style` of the repository config had no effect (delta 0.23.0).
- U1, U2, U10 (integration, 2026-12-19, lazygit 0.66.2 from the publisher's release archive, verified against its `checksums.txt`, in the private image `localhost/aibox-docs-build:v118`; the script is `tests/acceptance/v1-18/tools/premises-lazygit.py`, linux/arm64):
  - **U1 false in v1, restated in v2 (observed).** `lazygit --config` of 0.66.2 lists `git.autoFetch` and `update.method`, but no `git.pagers`: the key is now `git.diffRenderers` and `pager` is `command`. At start lazygit migrates the file named by `LG_CONFIG_FILE` and rewrites it ("Renamed git.pagers to git.diffRenderers"). Consequence with delta present: the first lazygit start changes the generated `lazygit.yml`, and the next `aibox-review render` refuses with `target_not_owned` (the generation no longer matches its manifest); reproduced with the rvtest build (spec defect SD-12, closed by workspace-review@v2).
  - **U2 true.** A comma-separated list is read and the later file wins (`gui.showBottomLine` true then false hides the bottom line; the reverse order shows it).
  - **U10 false in v1, restated in v2 (observed).** lazygit exits 1 with "stat ...: no such file or directory" when any file of the list is missing (first, last or alone); it creates nothing. With no `LG_CONFIG_FILE` it creates its own default file. The hook of RV-087 always lists the native path, so a plain `lazygit` in a login shell without a native file does not start (spec defect SD-13, closed by workspace-review@v2); `aibox-review lazygit` lists the native file only where it exists and is not affected.
- U3, U6, U7, U9, U11, U12: need the host run.

## 2026-12-20 Integration (2026-12-19): the suite against the real products

First run of `tests/acceptance/v1-18/run.sh` against the `rvtest` and the release build: 3 journeys passed, 14 failed. Causes (P product, T test, S specification, I infrastructure; the full list with the checks is in `reviews/v118-int1-triage.md`):

| Cause | Kind | Repair |
|---|---|---|
| the test build searched the real `/usr/bin` after its root, so a tool of the machine was found by accident (RV-007, RV-123) | P | `toolPath` returns only the directories below the root; the unit tests link `git` into their root |
| `classify`, `diff`, `render` and `web` printed JSON members in alphabetical order, the contract lists them in order (`members`) | P | an ordered `object` type |
| summary children (`--raw`, `--numstat`) ran with `--no-color`, the prefix flags of the contract name `--color=always` for every diff child | P (SD-11) | `--color=always`; git colours neither format |
| doctor's expected delta version came from a marker member whose type the contract does not fix (a boolean in the suite, a string in the installer) | P | the version of `pins.json`; the marker member is read leniently |
| the profile hook sourced in a non-login bash set `LG_CONFIG_FILE` (RV-087: login shells only, not the recovery shell) | P | the hook does nothing where bash is not a login shell |
| the pages did not name `workspace-review@v1` (now `@v2`) and the Feature version (RV-100: each page) | P | one line on each of the six pages |
| the gate image has no zstd, so the canary scanner cannot read a zstd layer (it must fail, never count as clean) | I | `zstd` in `tools/docs-build/Containerfile` (a private tag `v118` carries it until the shared image is rebuilt) |
| `check-specs` regular expression took "frozen at origin/main" of other specifications for a missing base | T | narrower expression |
| the frozen-feature comparison used `origin/main`, but V1-18 is stacked on V1-12 | T / I | `ACCEPTANCE_FROZEN_BASE` |
| J-RV-02: the colour flag; J-RV-05: a stat-dirty index (SD-10); J-RV-03: `pgrep` saw the git children of other journeys, `status` lists no changed paths; J-RV-08: `--merge-base` matched "merge"; J-RV-09: the release binary can only find `gh-dash` at its real path; J-RV-10: doctor's git reads (SD-9), the log directory is created by the first event; J-RV-11: `web` accepts only GitHub hosts; J-RV-14: the symlink was planted in a generation the next render does not write, a native file leaves `changed` false (RV-088), the hook check split its own diff output; J-RV-15: a comment in the hook, the example comment sits in its header; J-RV-17: invented tier words and "any page names the specification" | T | readings RV-R15 to RV-R23 |

After the repairs all 17 journeys pass. The mutation proof then found four gaps in the suite itself (below), each closed by a check.

## 2026-12-20 Mutants of the security boundary

`tests/acceptance/v1-18/tools/mutate.py` breaks a scratch clone (never the worktree), builds both binaries and runs J-RV-02 to J-RV-16 with four jobs and a limit of 300 seconds per journey and 800 seconds per run. A mutant counts as caught only where the run exits 1 with a failing check that the unmutated baseline does not have; a hang or a timeout counts as not caught (none happened). The raw log with exit status and failing checks is `ev/v118/mutants.jsonl` in the worktree directory of the integrator.

| Mutant | Boundary | Exit | Result | New failing checks | First failing check |
|---|---|---|---|---|---|
| E1-ssh-command-passed | env-allowlist | 1 | caught | 3 | J-RV-04 / environment variables, delta=True / the environment of every git, delta and less child equals the allowlist (no other variable, none of the  |
| E2-whole-environment | env-allowlist | 1 | caught | 287 | J-RV-02 / fake delta present / the delta child got the allowlisted environment |
| E3-less-var-to-pager | env-allowlist | 1 | caught | 2 | J-RV-04 / environment variables, delta=True / the environment of every git, delta and less child equals the allowlist (no other variable, none of the  |
| E4-token-to-plain-git | env-allowlist | 1 | caught | 26 | J-RV-04 / environment variables, delta=True / the environment of every git, delta and less child equals the allowlist (no other variable, none of the  |
| E5-prompt-allowed | env-allowlist | 1 | caught | 4 | J-RV-04 / environment variables, delta=True / the environment of every git, delta and less child equals the allowlist (no other variable, none of the  |
| E6-fetch-loses-proxy | env-allowlist | 1 | caught | 6 | J-RV-06 / passed variables reach the credential helper / NO_PROXY is passed unchanged to the helper |
| D1-core-keys | denylist | 1 | caught | 16 | J-RV-04 / denylist deny-hostile-fetch / the message names the key core.askpass |
| D2-credential-helper | denylist | 1 | caught | 7 | J-RV-03 / large, small bound / json: stdout is JSON |
| D3-remote-uploadpack-vcs | denylist | 1 | caught | 2 | J-RV-04 / denylist deny-hostile-fetch / the message names the key remote.origin.uploadpack |
| D4-protocol-allow (equivalent: the plain key is listed twice; superseded by D4c and D4d) | denylist | 0 | NOT CAUGHT | 0 |  |
| D4b-protocol-name-allow | denylist | 1 | caught | 1 | J-RV-04 / denylist deny-hostile-fetch / the message names the key protocol.ext.allow |
| D5-includes-not-resolved (equivalent: `--includes` is the default of `git config --list`; superseded by D5b) | denylist | 0 | NOT CAUGHT | 0 |  |
| D6-worktree-scope-ignored | denylist | 1 | caught | 3 | J-RV-04 / worktree scope counts like local scope (RV-023: scopes local and worktree) / pr fetch is refused with exit 3 for a key of the worktree scope |
| R1-redaction-off | redaction | 1 | caught | 1 | J-RV-04 / denylist deny-store-relative / the message names the key credential.https://<redacted>@Example.invalid.helper |
| R2-query-not-redacted | redaction | 1 | caught | 2 | J-RV-06 / credential in the remote URL / no canary of the query or the fragment in the message |
| R3-error-message-raw | redaction | 1 | caught | 3 | J-RV-06 / credential in the remote URL / the message matches no ://userinfo@ |
| C1-git-push-local | write-classification | 1 | caught | 17 | J-RV-07 / c05 git push / class |
| C2-gh-write-verbs-local | write-classification | 1 | caught | 34 | J-RV-07 / c29 gh pr create --fill / class |
| C3-gh-merge-comment-unlisted | write-classification | 1 | caught | 4 | J-RV-07 / c32 gh pr merge 7 / class |
| C4-unknown-tool-local | write-classification | 1 | caught | 2 | J-RV-07 / c75 curl -X POST u / class |
| C5-dash-info-only | write-classification | 1 | caught | 2 | J-RV-07 / c68 gh-dash / class |
| A1-anything-is-yes | acknowledgement | 1 | caught | 48 | J-RV-09 / answer 'y\n' / refused with exit 3 (write_not_authorized) |
| A2-y-is-yes | acknowledgement | 1 | caught | 9 | J-RV-09 / answer 'y\n' / refused with exit 3 (write_not_authorized) |
| A3-prompt-skipped | acknowledgement | 1 | caught | 71 | J-RV-09 / answer 'y\n' / refused with exit 3 (write_not_authorized) |
| A4-no-terminal-check | acknowledgement | 1 | caught | 7 | J-RV-09 / no terminal (stdin a pipe), rvtest build, no answer file / refused with exit 3 |
| A5-release-has-seam | acknowledgement | 1 | caught | 5 | J-RV-09 / release binary: the seam does not exist / on a terminal the release binary asks the terminal, not the file |
| A6-release-seam-opens-file (equivalent: `answerFile()` stays empty; superseded by A6b) | acknowledgement | 0 | NOT CAUGHT | 0 |  |
| A7-eof-is-yes | acknowledgement | 1 | caught | 9 | J-RV-09 / answer '' / refused with exit 3 (write_not_authorized) |
| A8-acknowledgement-after-launch-dry | acknowledgement | 1 | caught | 48 | J-RV-09 / answer 'y\n' / refused with exit 3 (write_not_authorized) |
| N1-diff-fetches | no-network | 1 | caught | 13 | J-RV-05 / diff --format json / the repository and the user files are byte-, mode- and owner-equal after the command |
| N2-web-dials-proxy | no-network | 1 | caught | 1 | J-RV-05 /  / the loopback listener named by http_proxy and https_proxy received no connection |
| N3-status-fetches | no-network | 1 | caught | 2 | J-RV-05 / origin is the listener: no task of T1 to T5 connects (RV-018) / the listener that is the origin and the proxy received no connection |
| N4-diff-starts-gh | no-network | 1 | caught | 12 | J-RV-02 / working / the fake gh/gh-dash was not started (it was: ['gh']) |
| D4c-protocol-allow-both-forms | denylist | 1 | caught | 1 | J-RV-04 / denylist deny-hostile-fetch / the message names the key protocol.ext.allow |
| D5b-includes-switched-off | denylist | 1 | caught | 10 | J-RV-04 / denylist deny-hostile-include / pr fetch is refused with exit 3 (repository_config_unsafe) |
| R1b-userinfo-not-redacted | redaction | 1 | caught | 7 | J-RV-04 / denylist deny-store-relative / the message names the key credential.https://<redacted>@Example.invalid.helper |
| A6b-release-seam-behaviour-only | acknowledgement | 1 | caught | 8 | J-RV-09 / release binary: the seam does not exist / the release binary refuses without a terminal although the answer file says yes |
| D4d-plain-protocol-allow | denylist | 1 | caught | 2 | J-RV-04 / every key of the contract denylist alone: protocol.allow / protocol.allow refuses pr fetch with exit 3 (repository_config_unsafe) |

The four gaps found by the first pass: the worktree scope of the denylist, the query of a URL in a message (RV-053), `status` reaching a remote (the origin is now a listener), and the plain `protocol.allow` key (each key of the denylist is now proved alone). The gate also catches a network package in the dependencies (mutant N5: `import _ "net/http"` makes `go list -deps` list `net`).

## 2026-12-20 Move to workspace-review@v2 (2026-12-19)

The integration owner froze `workspace-review@v2` (the decisions are the integration owner's, under the owner's delegated approval). `FREEZE.sha256` of v2 exists; the tag `spec/workspace-review/v2` is the integration owner's step and was not made here. The branch moved the code, the suite, the gate and the docs; it did not touch `spec/`.

| Change of v2 | Code | Suite and gate |
|---|---|---|
| C-1 `git.diffRenderers`, `command`, `colorArg` (RV-049, RV-125) | `internal/review/render.go`; goldens read from v2 (`reviewtest.Spec`, `TestRenderGoldensThroughTheCommand`) | J-RV-13: keys of the file checked against `render.allowedKeys.lazygit` of v2, no `git.pagers`; the real lazygit (below) |
| C-2 render first, list only regular files or links to one, unset where neither (RV-055, RV-087, RV-126) | `features/src/workspace/review/profile.d/aibox-review.sh`; `cmd/aibox-review/dash.go` `LGConfigValue`, `cmdLazygit` | `features/test/review.test.mjs` (absent, present, directory, dangling, link, generated absent, created later, render fails, render hangs); J-RV-14 (the same with the real helper as login shell and `aibox-review lazygit`) |
| C-3 `doctor.gitReads` (RV-091) | none | J-RV-10 comment and check (already allowed `rev-parse`, `config`, `remote`) |
| C-4 RV-018 equality | none | J-RV-05: every command repeated on a stat-dirty copy |
| C-5 `colorFlag` (RV-013) | none (SD-11 was repaired in the integration) | J-RV-02: pipe run (content child without the flag, summary children with it) and equal summaries |
| C-6 premises U1, U2, U10 `observed` | none | docs table, `check-review-docs.py` accepts `observed`; J-RV-19 records U10 |
| C-7 version references | `$id`-independent: paths and names in code, tests, gate, docs | `scripts/verify-v1-18.sh` checks FREEZE.sha256 of v1 and v2 and the tags where they exist |

**Real lazygit (RV-125).** J-RV-13 renders each of the seven inputs with the real `aibox-review`, starts the pinned lazygit (`/opt/lazygit/lazygit` of `localhost/aibox-docs-build:v118`, 0.66.2) in a private tmux server with the generated file alone and then with a native file listed, compares the SHA-256 before and after, looks for a migration or unknown-key message and runs `render` again (exit 0, `changed` false); a case also proves that lazygit exits 1 for a listed missing file. Where lazygit or tmux is missing the checks fail by name; nothing is skipped. J-RV-19 (`scripts/verify-v1-18-host.py`) does the same on the host for the workspace's file and the seven goldens, with the native file absent and present, through a login shell; its selftest plants six more defects.

**Mutants of the changes** (`tests/acceptance/v1-18/tools/mutate-rv2.py`, scratch copy, Go tests, the Feature test and J-RV-13 and J-RV-14; each mutant fails at least one check that the unmutated tree passes):

| Mutant | Go tests failing | Feature test failing | Suite checks failing | First failing check |
|---|---|---|---|---|
| M1 old key names (`git.pagers`, `pager`) | 7 | 0 | 80 (J-RV-13) | J-RV-13 real lazygit: the generated file equals the golden digest |
| M2 hook always lists the native path | 0 | 4 | 8 (J-RV-14) | J-RV-14 hook: native absent lists the generated file alone |
| M2b `aibox-review lazygit` always lists the native path | 4 | 0 | 3 (J-RV-14) | J-RV-14 lazygit: no native file exists |
| M3 hook exports before the render | 0 | 4 | 1 (J-RV-14) | J-RV-14 hook: the list of the first login follows its own render |
| M4a hook lists a directory | 0 | 2 | 1 (J-RV-14) | J-RV-14 hook: native a directory is not listed |
| M4b `aibox-review lazygit` lists a directory | 4 | 0 | 1 (J-RV-14) | J-RV-14 lazygit: a directory is not listed |
| M5 hook fails the shell where the render fails | 0 | 2 | 7 (J-RV-14) | J-RV-14 hook: the render fails and no file exists |

The host selftest catches `lazygit-rewrites`, `lazygit-migrates`, `lg-render-changed`, `lg-render-refuses`, `native-changed` and `hook-lists-missing`.

## 2026-12-20 Verification round 1 (2026-12-19; `reviews/v118-verify-r1.md`)

The corrections are made in `workspace-review@v2` (not merged, no v3; decisions of the integration owner under the owner's delegated approval, never of the owner) and in the code. Every blocking and major finding is a permanent check on the RELEASE build against real git (`tests/acceptance/v1-18/rv18/hazards.py`, one case per `fixtures/diff/hazards.json` entry): the hostile program writes a marker, and the same repository run by git alone (the negative control) must show the marker, the connection or the changed ref, so the check cannot pass because the attack does nothing.

| Finding | Fix | Proving test (J-RV, case) |
|---|---|---|
| B1 lazy fetch of a partial clone runs the repository's programs | `GIT_NO_LAZY_FETCH=1` for every git child except the fetch of `pr fetch`; `objects_missing` (exit 4) names the partial clone | J-RV-04 `hz-lazy-uploadpack`, `hz-lazy-ssh`, `hz-lazy-credential`, `hz-lazy-submodule` |
| B2 submodule diff runs the submodule's external diff | `--submodule=short`; filter drivers of populated submodules are named `<name>@submodule` in the notice (limit documented) | J-RV-04 `hz-submodule-ext-diff`, `hz-submodule-filter` |
| B3 a configuration over the read bound hides keys | a cut configuration list is `repository_config_unsafe` for `pr fetch` and `bound_exceeded` elsewhere | J-RV-04 `hz-config-over-bound` (and a 256 KiB benign file is read completely) |
| B4 `gc.*` runs after the fetch | `--no-auto-maintenance --no-write-commit-graph` | J-RV-06 `hz-fetch-maintenance` (hook, loose objects) |
| B5 a second refspec writes more refs | `--refmap=` | J-RV-06 `hz-fetch-refmap` (two mappings) |
| M1 `aibox-review lazygit` keeps a stale list | rebuilds where the inherited value names the generated file; a user's value stays | J-RV-14 `hz-lazygit-stale-list` (five cases, real fake lazygit) |
| M2 host verifier | stdout only for the login form; the variable by `docker exec -e`; delta checked in a pane and plain over exec; first `dash` refusal is `no_tty`; candidate pins; registry comparison (RV-R7) | `unit/test_host.py` (the stand-in `docker exec` fails on the old commands), selftest mutations |
| M3 classifier | unique prefixes, bundles for `gh api`, `clone -c/--config` unclassified, three remote forms | J-RV-07 (166 invocations), Go goldens |
| M4 bounds | `bound_exceeded` for summary, status, values, names | J-RV-03 `hz-bound-*`, `hz-bound-values` |
| M5 signals | `signals.go`; SIGINT, SIGTERM, SIGHUP end the group (130, 143, 129) | J-RV-06 `hz-signal-fetch`, J-RV-02 `hz-signal-pager` |
| M6 no checks for the above; surviving X2, X4, X6 | the hazard cases; `tools/mutate-rv3.py` | 21 mutants, all caught (below) |
| m1 `dash -c/tmp/x` | refused (`-c…`, `-d…`, `--config=`, `--debug`) | J-RV-09 `hz_dash_args` |
| m2 `fetch.prune`, cookies, bundle URIs | `-c` pairs of `prFetchExtra`; cookie keys on the denylist | J-RV-06 `hz-fetch-prune-and-graph`, `hz-fetch-bundle-uri`, `hz-fetch-cookies`, `hz-fetch-all-settings` |
| m3 `HOME` unset, empty, relative | `invalid_input` | J-RV-05 `hz-home-unset` |
| m4 hook ignores SIGTERM | `timeout -k 0.5 2` | J-RV-14 `hz-hook-timeout-kill` |
| m6 `internal_error` | new error code and schema value; a JSON object on stdout | J-RV-03 `hz-internal-json` |
| m7 FIFO as selection | non-blocking open and an fstat regular-file check | J-RV-10 `hz-fifo-selection` |
| m8 duplicate reading ids | RV-R25 and RV-R26 renumbered | `unit/test_pure.py` `Readings` |
| RV-R7 | registry comparison in J-RV-18 | `registry_equal_with_and_without_feature`; selftest mutation `registry-differs` |

**Further fetch settings found** (all settled by argv or by the denylist, see `tasks.prFetch.otherSettings`): `fetch.writeCommitGraph`, `fetch.prune`, `fetch.pruneTags`, `remote.<name>.prune`, `remote.<name>.followRemoteHEAD` (git 2.48 and later), `transfer.bundleURI`, `fetch.bundleURI`, `gc.*` and `maintenance.*` (by `--no-auto-maintenance`), `fetch.fsck*` and `fetch.negotiation*` (no program), `http.cookieFile` and `http.saveCookies` (denied).

**Mutants of the round** (`tests/acceptance/v1-18/tools/mutate-rv3.py`, scratch copy, release and rvtest builds, the journeys that hold the case; 21 mutants, 21 caught, no survivor): B1 environment off, B1 error not mapped, B2 `--submodule=short` off, B3 bound ignored, **X6** configuration bound 4 KiB, **X4** worktree scope ignored, **X2** git not killed at the bound, B4 `--no-auto-maintenance` off, B5 `--refmap=` off, m2 bundle URI keys off, m2 prune flags off, m2 cookies not denied, M4 summary bound off, M5 signals not handled, M5 pager not registered as the foreground child, m1 dash `-c…` allowed, m3 HOME not checked, m7 blocking open, m6 no `internal_error`, M1 list kept, m4 hook without `-k`.

## 2026-12-20 Verification round 2 (2026-12-20; `reviews/v118-verify-r2.md`)

The specification is corrected first, in place, in `workspace-review@v2` (not merged, not tagged; decisions of the integration owner under the owner's delegated approval, `SPEC.toml` and `CHANGES.md` C-18 to C-24). Every blocking and major finding is a permanent case on the RELEASE build against real git in `tests/acceptance/v1-18/rv18/hazards2.py` (and the changed `hazards.py`), each with a negative control that shows the effect with git alone.

| Finding | Fix | Proving test (J-RV, case) |
|---|---|---|
| B1 a symbolic target ref moves a branch | `git symbolic-ref -q` before the fetch; `unsafe_ref_path` (exit 3) | J-RV-06 `hz-fetch-symref-branch`, `-dangling`, `-reftable`, the checked-out branch |
| B2 links on the paths the fetch writes (reflog, ref directories, `objects`, `packed-refs`, `shallow`) | strict lstat walk of the names as written (never `git --git-path`, which resolves a link: found by the case `hz-fetch-link-inside`); lenient check of the object paths; own identity of the fetch | J-RV-06 `hz-fetch-link-components` (12 components), `-inside`, `-reflog`, `hz-fetch-identity`, `-lenient`, `-worktree` |
| M1 host verifier fails on a correct product | whole `--version` output, the text of the `no_credential` refusal, an `origin` remote in `project()`, `devcontainer exec` for J-RV-20, `project` no longer hidden by `v11.Host.project`, delta paging in a pane with a control, pins of both architectures; the selftest has realistic stand-ins | `--selftest` (new `project_problems`, logo in the `gh-dash` stand-in); `host-drive/drive.sh` (see Open work: not run here) |
| M2 ssh question hangs 120 s | `Setsid` (no controlling terminal) | J-RV-06 `hz-fetch-ssh-no-tty` (stand-in ssh on `/dev/tty`, control: git alone asks) |
| M3 classifier too low | rules of the round and 209 fixture cases; option review; unknown is `unclassified` | J-RV-07, Go goldens, `hz-classify-effects` (real git effects against the class, 39 forms) |
| M4 submodule filters | `--ignore-submodules=dirty` for diff and status | J-RV-04 `hz-submodule-filter` (same-size change, control), `-nested`, `-nogitmodules` |
| M5 credential-weakening settings | repository settings that receive or weaken the credential, and `http://` remotes (loopback exempt), are refused; the user's own global settings stand | J-RV-06 `hz-fetch-curlopt-resolve`, `hz-fetch-ssl-verify` (32 denied, 9 standing), `hz-fetch-http-remote` |
| m1 pins per architecture | `qualify_pins` hashes amd64 and arm64; `pins_checksums_compared` | selftest |
| m2 split index | `-c core.splitIndex=false` | J-RV-04 `hz-split-index` |
| m3 `.git/lazygit.yml` | notice `repository_lazygit_config`; documented | J-RV-14 `hz-lazygit-repo-config` |
| m5 signals | an ignored SIGHUP stays ignored; lazygit and gh-dash get the signal once and are not killed; their exit code is returned | J-RV-06 `hz-signal-nohup`, `hz-signal-lazygit` (4 cases) |
| m6 replace refs | `GIT_NO_REPLACE_OBJECTS=1` | J-RV-04 `hz-replace-ref` |
| m7 docs | cookie keys, denied settings, notices in `local-diff.md` | J-RV-17 |
| m8 surviving mutants | pre-fetch git children are environment-checked; SIGTERM and SIGHUP reach the pager | J-RV-06 `pr fetch 7`, J-RV-02 `hz-signal-pager SIGTERM`/`SIGHUP`; `mutate-rv3.py` |
| m9 flaky J-RV-06 check | not reproduced: 30 of 30 runs passed in three parallel streams under load (pids 150 to 260 of 1200); the one failure happened while the cgroup held 1165 of 1200 processes (fork errors); the check now reports git's stderr and the number of requests of the fake server | `/home/aibox/worktrees/ev/m9` |
| m10 U8 with `--paging=never` | delta runs in a pane without `--paging=never`; the control (no `--config`) must run the marker pager | `run_j19` `delta_config_flag_ignores_repository` |

**Mutants of the round**: `mutate-rv3.py` now refuses a mutant that does not compile (it proves nothing: three of the first ones did not and were rewritten). Caught: pre-fetch reads without `GIT_NO_LAZY_FETCH`, SIGTERM not passed to the pager, symbolic-ref check off and not asked, strict walk off (survived until the case `hz-fetch-link-inside` and the lexical walk), lenient check off, own identity off, http remote allowed, `sslVerify` and `curloptResolve` not denied, `Setpgid` for `Setsid`, `--ignore-submodules=dirty` off, split index on, replace refs honoured, ignored signal handled, lazygit notice off.

## 2026-12-20 Log events

Seven events of `review.log` (rendered, diff, pr_fetched, web_url, dash_acknowledged, dash_refused, doctor) written by the rvtest build were validated with `jsonschema` and `referencing` against `log-event.schema.json` with the schema of settings-and-logging resolved (`tests/acceptance/v1-18/tools/crosscheck-log.py`; `uv run --with jsonschema --with referencing`): 7 lines, 0 invalid, no canary in the log, mode 0600; a missing `sequence`, a bad timestamp and an extra member are rejected, so the reference is applied. J-RV-01 repeats the rejection with the suite validator (RV-R24).

## 2026-12-20 Logbook

| Step | Result |
|---|---|
| core packages and goldens (`internal/review`) | all goldens equal: classify (more than 100 cases), remotes and URLs, credentials, 7 render cases and manifests, invalid inputs, 13 doctor cases, diff and status with real git |
| helper and its tests | `go test ./cmd/aibox-review` and with `-tags rvtest` pass; `-race` passes (re-run at integration, commit `358b71cf`) |
| Feature | `node --test features/test/` passes in the gate image (the hook test now runs as a login shell and proves the recovery shell is left alone) |
| acceptance suite, first run (`b7c2cee4`) | 3 of 17 passed; causes in the section Integration |
| acceptance suite, after the repairs | J-RV-01 to J-RV-17 pass: 17 of 17, 0 failed checks, run by `scripts/verify-v1-18.sh --no-chain` on the clean tree `358b71cf` (gate image `localhost/aibox-docs-build:v118` = the shared gate image plus `zstd` and lazygit 0.66.2, `ACCEPTANCE_FROZEN_BASE=6ee29690`, the V1-12 stack tip) |
| gate | `scripts/verify-v1-18.sh --no-chain` exit 0 on `358b71cf` (clean committed tree) |
| mutants | 35 boundary mutants caught, 3 equivalent ones superseded by caught ones, 0 hangs; see the section Mutants |
| log events | 7 events, 0 invalid, base schema resolved (section Log events) |
| premises | U1 false, U2 true, U10 false with lazygit 0.66.2 (section Premise observations); the others unchanged |
| pins | `pins.json` stays `unverified` for delta and gh-dash (RV-003: the release host run sets `verified`) |
| workspace-review@v2 move (2026-12-19) | `scripts/verify-v1-18.sh --no-chain` exit 0 on the clean committed tree `6af61b17` (gate image `localhost/aibox-docs-build:v118`, `ACCEPTANCE_FROZEN_BASE=6ee29690`): J-RV-01 to J-RV-17 pass, 17 of 17, 0 failed checks, with the real lazygit 0.66.2 in J-RV-13; the chained V1-12 gate was not run (V1-12 is being changed); J-RV-18 to J-RV-20 still need the host; the host selftest passes; the flaky truncation of a diff at the bound (`gitx.Run`) was repaired on the way |
| verification round 1 (2026-12-19) | `scripts/verify-v1-18.sh --no-chain` on the clean committed tree `d0dc8db0` (`ACCEPTANCE_FROZEN_BASE=6ee29690`, gate image `localhost/aibox-docs-build:v118`): J-RV-01 to J-RV-17 pass (17 of 17, 0 failed checks); Go tests, `-tags rvtest` and `-race` pass; `mutate-rv3.py`: 21 of 21 caught; host selftest and `unit/test_host.py` pass. The chained V1-12 gate was not run. |
| verification round 2 (2026-12-20) | `scripts/verify-v1-18.sh --no-chain` on the clean committed tree `a43982af` (`ACCEPTANCE_FROZEN_BASE=6ee29690`, gate image `localhost/aibox-docs-build:v118`): ran to its final lines (`V1-18 offline candidate SHA`), J-RV-01 to J-RV-17 pass (17 of 17, 0 failed checks); the exit code of the run was not captured (the script is `set -e` and prints those lines last); Go tests, `-race`, `-tags rvtest` pass; mutants of the round all caught; host selftest passes; `host-drive/drive.sh` not run (Open work R2-1) |
| chained V1-12 gate | `scripts/verify-v1-12.sh` on `ded94546`: exit 1; journeys J-TH-01, J-TH-08 and J-TH-23 of V1-12 fail (the stack tip is not finished by its own integrator); not repaired here; the chain stays in `verify-v1-18.sh` |

## 2026-12-20 Open work

R2-1. (round 2, M1) `tests/acceptance/v1-18/host-drive/drive.sh` runs the real `run_j18`, `run_j19` and `run_j20` against a Podman container with the installed Feature (real delta, gh-dash, lazygit; stand-ins for `up`, MCP, registry, disconnect, image scan, workspace start, `gh` and `devcontainer exec`). It has NOT run to the end: on this host Podman refused the first container (`crun: open /proc/sys/net/ipv4/ping_group_range: Read-only file system`) without `--pid=host`, which the reviewer's run and `gorun-v118.sh` use, and the auto-mode check refused my adding that flag and re-running; no other way was tried. The faults of M1 are corrected in the verifier and covered by `--selftest`, not yet shown against the real container. Run `tests/acceptance/v1-18/host-drive/drive.sh` on a host where Podman can run it (add `--pid=host` there if needed), expect `== J-RV-18 pass`, `J-RV-19 pass`, `J-RV-20 pass` and exit 0.
R2-2. (round 2, m1) Set `pins.json` `verified` per architecture only from a host comparison of its own checksum (`pins_checksums_compared`).
R2-3. (round 2, m9) The flake of the J-RV-06 credential-helper check was not reproduced (30 of 30 under load); if it comes back, the new `actual` of the check holds git's stderr and the request count.

0. (round 1) The host journeys J-RV-18 to J-RV-20 were changed (stdout-only login form, `docker exec -e`, delta in a pane, candidate pins, registry comparison) and have not run against Docker: only their selftest with the stand-in `docker exec` ran. `ReviewHost.qualify_pins` downloads the pinned artifacts and `candidate_features` builds the copy; neither has been exercised. The integration owner sets the packaged pins `verified` by hand from the evidence (`pins_candidate_qualified`, `pins_match`).

1. Run `./scripts/verify-v1-18.sh` with the chain once the V1-12 branch is finished (the chained gate is not green on this stack; see the logbook).
2. Host journeys J-RV-18 to J-RV-20 on a disposable linux/amd64 host: set both pins `verified` only there (RV-003), verify U1 to U12, run the qualification of gh-dash, re-confirm the newest delta and gh-dash release (delta 0.24.0 and 0.25.0 and gh-dash 4.28.0 were new on 2026-12-19), set `deltaPinned` and `ghDashPinned` as they result, run J-TW-25 and the host journeys of workspace-theme on the changed example.
3. (closed 2026-12-19) Spec defects SD-12 and SD-13 are corrected by workspace-review@v2; see the section Move to workspace-review@v2.
4. The shared gate image `go1.27.0` lacks `zstd` (J-RV-11): rebuild it from `tools/docs-build/Containerfile`, which now installs it.
5. `roadmap.yaml` V1-18 status and evidence are not changed by this track.

## 2026-12-24 workspace-review@v3: diff reads a private copy of the index

RV-018 did not hold: on a stat-dirty index `git diff` rewrote the target of a linked `.git/index`. Every `git diff` child now reads a
private, bounded copy (`workspace-review@v3`, SD-10 replaced). `workspace-preview@v3` needs no change: it builds on the argument prefix of
`gitInvocation` of version 2, which version 3 keeps, and runs no `git diff`.

Left on `workspace-review@v2` on purpose, to keep the bytes of the published Feature: the texts in `features/src/workspace/review`
(`install.sh`, the profile hook) and the source entry of `scripts/v1-05-features.mjs`.

Open before the first beta: the version of Feature `workspace/review` is still 1.0.0 while its binary changed. Whoever installs a Feature
package 1.0.0 that was built before this change gets the old `aibox-review`, whose `diff` can rewrite the target of a linked `.git/index`,
and publishing does not replace a version that exists. Whether such a package is in a registry was not checked.

## 2026-12-31 Third-party pins checked again (still unverified)

The four artifacts of delta 0.23.0 and gh-dash 4.27.0 were downloaded again and equal the pinned SHA-256; gh-dash also equals the producer's `checksums.txt`. A candidate copy of the Feature with `verified` pins installs on linux/amd64 (Docker), and both tools print the pinned version; the packaged Feature is refused as RV-003 requires. The entries stay `unverified`: RV-003 takes them from the release host run of J-RV-19, and the arm64 binary of delta has not run on an arm64 host.

## 2026-12-31 Review pins verified from J-RV-19

J-RV-19 passed at c55a370e on linux/amd64 with Docker (`evidence/v1/V1-22-c55a370e/V1-18/J-RV-19.json`): `pins_checksums_compared` (both tools, amd64 and arm64), `pins_candidate_qualified` and `pins_match` are true. The packaged pins of delta 0.23.0 and gh-dash 4.27.0 are therefore `verified`, and the packaged Feature installs. A further download of the four artifacts gave the same SHA-256 values.

- Kept versions: delta 0.25.0 and later and gh-dash 4.28.0 and later were less than 14 days old, delta 0.24.0 exactly 14 days.
- Open: the arm64 binaries on an arm64 host. This belongs to the Mac tests before the stable release. Under qemu-user emulation (10.0.13, on amd64) both print the pinned version; that is not a native run.
- The component test and J-RV-15 now assert that the shipped pins are verified and that a copy with one unverified entry is refused.
