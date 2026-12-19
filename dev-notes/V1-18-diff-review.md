# V1-18 local diff and PR review

V1-18 implements the frozen specification `workspace-review@v1` (tag `spec/workspace-review/v1`). Implementation commits never
change `spec/`. Branch: `feat/v1-18-impl`, stacked on the V1-12 phase branch (implementation track; the acceptance suite
`tests/acceptance/v1-18` is written by a separate track and was not read here). The contract names `terminal-workspace@v2` and
`operator-interface@v3`; the code reads `terminal-workspace@v3` (v3 only adds background-work attention, which this phase does not
touch) and uses no part of `operator-interface` (gap G4).

## Plan and status

| Package | Delivery | Where | Status |
|---|---|---|---|
| WP0 | review core: classifier, remote and web URL, credential categories, renderer, denylist, diff and status parser, doctor report, selection reader | `internal/review`, `internal/review/{gitx,reviewlog,reviewtest}` | done |
| WP1 | opt-in Feature `workspace/review`, pins (delta 0.23.0, gh-dash 4.27.0), marker, include, profile hook | `features/src/workspace/review`, `features/test/review.test.mjs`, `scripts/v1-05-features.{mjs,sh}` | done; pins `unverified` by design |
| WP2 | helper `aibox-review`: diff, status, render, lazygit, classify, doctor | `cmd/aibox-review` | done |
| WP3 | `pr fetch`, `web`, `dash` with the acknowledgement, credential visibility | `cmd/aibox-review/{pr,web,dash,probe}.go`, `internal/review/{denylist,credentials,boundary,remote}.go` | done |
| WP4 | example, six pages, generated blocks, docs check, offline gate, this note | `examples/customized`, `docs-site/content/docs/{workspace/review,credentials/github.md}`, `scripts/spec/{build,check}-review-docs.py`, `scripts/verify-v1-18.sh` | done |

## Requirement trace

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
| RV-110, RV-111 (v0 mapping) | none (contract check) | `scripts/spec/validate-contracts.py` |
| RV-120 to RV-124 (test seams, release has none) | `seams_release.go`, `seams_rvtest.go` | `TestReleaseBinaryHasNoSeamAndRefusesTheLaunch`, `TestTestBuildHasTheSeams`, the gate |

## Readings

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
- **R-PINS** (RV-003): the packaged `pins.json` records version and both checksums but keeps `status: "unverified"`, because RV-003 sets `verified` only by the release host run. The installer refuses it before any change (asserted offline). Component tests use a test pins file through `AIBOX_REVIEW_PINS_FILE` under a test root.
- **R-PROFILE**: the hook is `profile.d/aibox-review.sh`; it exports `LG_CONFIG_FILE` only where unset and runs `render --if-stale` through `timeout 2`; it is silent and returns 0. Where `timeout` is missing it does not render (no background process).
- **R-BUILD**: `aibox-review` is a separate executable (`cmd/aibox-review`), not a build of `cmd/aibox`; the contract text "a build of the aibox executable" (executables) is read as the Go build of this repository (RV-001 forbids a new command of `aibox`).

## Spec defects found

| Id | Defect | Reading |
|---|---|---|
| SD-1 | the manifest schema has no member for the stale input (see R-STALE) | sidecar file |
| SD-2 | RV-019 says `network_read` for the fetch, while the classifier reads the `-c` options as `config_override` | see R-CLASSIFY-FETCH |
| SD-3 | the contract names terminal-workspace@v2 and operator-interface@v3 while v3 and v4 exist | see R-V3 |
| SD-4 | `pins.schema.json` fixes `kind` to `release-archive`, but gh-dash publishes bare executables; delta publishes no checksum file | kind kept; the source field says "bare executable"; the second source for delta is the release asset digest of GitHub |
| SD-5 | `doctor.localDiff.pager` has no `none` value, while the diff summary has one; the doctor reports `less` also where `less` is absent | `less` |
| SD-6 | `log-event.schema.json` `$ref`s the schema of settings-and-logging, so a validator needs it resolved | tests resolve it; see Open work |
| SD-7 | `review-error.schema.json` forbids a URL userinfo with a negative lookahead that Go's regular expressions lack | `reviewtest.ValidateErrorObject` removes that keyword and checks it with `HasURLUserinfo` |
| SD-8 | RV-123 mentions a "fake `/proc`" seam; no requirement needs one | not built |

## Third-party pins (evidence of 2026-12-19; nothing is marked verified)

| Tool | Version | Source and checks |
|---|---|---|
| delta | 0.23.0 (0.24.0 and 0.25.0 were less than 14 days old) | `delta-0.23.0-x86_64-unknown-linux-musl.tar.gz` sha256 `1472cad04c27ef25e986a04bdec77f8eb0c2ba3b1a8c9c0a5ac5440e2a10c17a`; `delta-0.23.0-aarch64-unknown-linux-gnu.tar.gz` sha256 `372f3247b8a53201f254a914afebf168e56428d2bb4a2066c6cdf917c6a2ba21`; both equal my download and the digest GitHub shows for the asset; the producer publishes no checksum file; the amd64 binary printed `delta 0.23.0` (run by emulation on an aarch64 host) |
| gh-dash | v4.27.0 (v4.28.0 was published the same day) | `gh-dash_v4.27.0_linux-amd64` sha256 `45f9765e1870e4b81c05b4ee7e87449a8222bf589b69f354484709377275ee5f`; `gh-dash_v4.27.0_linux-arm64` sha256 `06628ac22ef30e9e94237b86fad59c4b04ca9154183e54bfc7b9eea105f2eb05`; both equal the producer's `checksums.txt` and my download; the amd64 binary prints module version v4.27.0 |

## Premise observations (not the checks of the contract; every premise stays `unverified`)

- U4: git 2.47.3 included `~/.config/aibox/review/current/gitconfig` through `/etc/gitconfig`-style `include.path` and ignored the missing file.
- U5: every syntax theme of the table is listed by `delta --list-syntax-themes` (0.23.0, 29 themes); the rendering of the fixture diff with the generated file was not run on the pinned binary.
- U8: with `--config FILE`, a `delta.file-style` of the repository config had no effect (delta 0.23.0).
- U1, U2, U10: the development container has lazygit 0.50.0, not the pinned 0.66.2, so none was checked.
- U3, U6, U7, U9, U11, U12: need the host run.

## Logbook

| Step | Result |
|---|---|
| core packages and goldens (`internal/review`) | all goldens equal: classify (more than 100 cases), remotes and URLs, credentials, 7 render cases and manifests, invalid inputs, 13 doctor cases, diff and status with real git |
| helper and its tests | `go test ./cmd/aibox-review` and with `-tags rvtest` pass; `-race` passes |
| Feature | `node --test features/test/` 1679 tests pass in the gate image |
| gate | `scripts/verify-v1-18.sh --no-chain` passes in the gate image on a clean tree (see the last commit of the branch in the report of the caller); the chained V1-12 gate and the acceptance suite were not run by this track |
| example | `cmd/aibox` `TestV104StarterCLIMCPParity` lists the Feature selection of the example; the list now has the three review refs (the example change is the requirement RV-095, nothing was weakened); `validate-contracts.py` accepts them |

## Open work

1. Run `./scripts/verify-v1-18.sh` (with the chain, in the gate image) and the acceptance suite once `tests/acceptance/v1-18/run.sh` exists; reconcile the command line of R-SEAMS.
2. Host journeys J-RV-18 to J-RV-20 on a disposable linux/amd64 host: set both pins `verified` only there (RV-003), verify U1 to U12, run the qualification of gh-dash, re-confirm the newest delta and gh-dash release (delta 0.24.0 and 0.25.0 and gh-dash 4.28.0 were new on 2026-12-19), set `deltaPinned` and `ghDashPinned` as they result, run J-TW-25 and the host journeys of workspace-theme on the changed example.
3. Validate the lines of `review.log` against `log-event.schema.json` with the settings-and-logging schema resolved (SD-6); the fields were built from the table of `logs.events` and checked by hand.
4. `roadmap.yaml` V1-18 status and evidence are not changed by this track.
5. The Hugo build passes; the left-over `docs` links to `credentials/github.md` from `credentials/_index.md` (a row in the table of pages) were not added: the page is reachable from the review pages and by the section listing.
