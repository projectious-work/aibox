# V1-17 optional harness-status sidebar

V1-17 implements the frozen specification `harness-sidebar@v2` (tag `spec/harness-sidebar/v2`, which supersedes the frozen v1 after verification round 1). Implementation commits never change
`spec/`. Branch: `feat/v1-17-impl`, stacked on the V1-12 branch (implementation track; the acceptance suite
`tests/acceptance/v1-17` is written by a separate track and was not read here). The reference model is
`scripts/spec/harness_sidebar_reference.py`; precedence is schemas, then `interfaces.json`, then requirements, journeys and fixtures.

## 2026-12-20 Plan and status

| Package | Delivery | Where | Status |
|---|---|---|---|
| WP1 | model: listing, state, metrics, ingest mapping, records, settings, layout, snapshot, render, each against its golden | `internal/sidebar` | done |
| WP2 | `aibox-sidebar`: run, open, close, toggle, collapse, expand, fold, once, ingest | `cmd/aibox-sidebar` | done |
| WP3 | opt-in Feature `workspace/sidebar` 1.0.0, pins (all `unverified`), snippet, component tests | `features/src/workspace/sidebar`, `features/test/sidebar.test.mjs`, `scripts/v1-05-features.{mjs,sh}` | done |
| WP4 | example, four documentation pages and their checker, gate script, this note | `examples/customized`, `docs-site/content/docs/workspace/sidebar`, `scripts/spec/check-sidebar-docs.py`, `scripts/verify-v1-17.sh` | done |

## 2026-12-20 Requirement trace

| Requirement group | Code | Test |
|---|---|---|
| listing, state, freshness, metrics, ingest, settings, layout, snapshot, render, redraw (goldens) | `internal/sidebar/*.go` | `internal/sidebar/golden_test.go` (nine golden groups), `store_test.go` |
| records, retention, log events, pins | `store.go`, `pins.go`, `log.go` | `store_test.go` |
| tmux calls (`-u`, allowed commands, 2 s limit), collection (one `list-panes -s`) | `tmux.go`, `collect.go` | `cmd/aibox-sidebar/e2e_sbtest_test.go` (real tmux 3.5a on a private socket) |
| commands, exit codes, error objects, refusals | `cmd/aibox-sidebar/{main,control}.go` | `main_test.go`, `e2e_sbtest_test.go` |
| pane process: keys, cadence, hidden, narrow collapse, stale frame | `cmd/aibox-sidebar/run.go` | `e2e_sbtest_test.go` |
| ingest: bounded stdin, always exit 0, secrets never kept | `cmd/aibox-sidebar/ingest.go`, `internal/sidebar/ingest.go` | `e2e_sbtest_test.go`, golden ingest group |
| snippet, keys, hook `client-attached[91]` | `features/src/workspace/sidebar/snippet/sidebar.tmux.conf` | `e2e_sbtest_test.go` (tmux -C attach), `features/test/sidebar.test.mjs` |
| no network, no plugin, no test seam in the release binary | seam package with build tag `sbtest` | `main_test.go` (dependency and source scan), `scripts/verify-v1-17.sh` |
| Feature delivery, pins per metric, marker | `features/src/workspace/sidebar/install.sh`, `internal/sidebar/pins.go` | `features/test/sidebar.test.mjs` |
| example (SB-106) | `scripts/spec/render-devcontainer-examples.mjs`, `examples/customized` | `validate-examples.mjs`, `render-devcontainer-examples.mjs --check` |
| documentation (SB-100 to SB-102) | `docs-site/content/docs/workspace/sidebar/*.md` | `scripts/spec/check-sidebar-docs.py` |

## 2026-12-20 Readings

- **Seams (build tag `sbtest` only).** `AIBOX_TEST_SB_MARKER_ROOT`, `AIBOX_TEST_SB_NOW`, `AIBOX_TEST_SB_TMUX`, `AIBOX_TEST_SB_TRACE`, `AIBOX_TEST_SB_PROC_ROOT`: all five are named by the contract; no `AIBOX_TEST_SB_*` name of my own. `AIBOX_TEST_SB_PROC_ROOT` is declared and nothing reads it. The release binary refuses any `AIBOX_TEST_*` name (`usage_error`; `ingest` logs `sidebar.refused` and exits 0); an `sbtest` build ignores unknown ones. The trace format is my choice: `{"kind":"tmux","command":C,"argv":[...]}` (argv includes `-u` and `-S`) and `{"kind":"open","path":P}`.
- **Socket.** With `TMUX` set plain `tmux` is used (no `-S`); without it `-S $HOME/.tmux/aibox.sock`.
- **Argument errors.** A bad `--width` or `--window` value is `invalid_input` (exit 3); an unknown option or bad `--format` is `usage_error` (exit 2); `--format json` is detected before parsing so the error is a JSON object.
- **`open --auto`.** Every refusal is logged and exits 0; it also sets the session option to `expanded`. A second `open` with a pane present changes nothing.
- **`fold`.** `collapsed` or `hidden` becomes `expanded`; `expanded` becomes `collapsed`; an unset option with a pane present counts as `expanded`. `collapse`, `expand` and `fold` create the pane when absent. `close` reads no settings and sets `hidden` before the kill.
- **Pane command.** Literally `exec aibox-sidebar run --window W --config P` (the binary must be on the `PATH` of the tmux server); `open` passes its own `NO_COLOR` with `-e`.
- **Definition path.** `--config`, else the `configPath` of the terminal marker, else `cwd/.devcontainer/devcontainer.json`, else `cwd/.devcontainer.json`.
- **Run process.** The desired state is read at start; afterwards `show-options` only when the pane width differs from the effective width and nobody here set it, to keep one tmux call per collection. `q` sets `hidden` and kills its own pane. The frame omits the final LF when the lines fill the pane height (otherwise the header scrolls away).
- **`setup.sources[].qualified`.** All metrics the source provides are verified and a verified version exists.
- **Retention.** The age comes from the record `observedAt` (mtime as fallback); the log deduplication reads the tail of the sidebar's own log.
- **Metric time.** The `observedAt` of a metric is the last change of its values (D9), not the last receipt.
- **Width tables.** `internal/sidebar/width_tables.go` is generated from Python 16.0.0 `unicodedata` (East Asian W/F; Mn, Me, Cf, Cc).
- **Feature install.** `install.sh` validates `pins.json` with a strict line reader (canonical two-space JSON, one source, `verifiedVersion` null or `major.minor`, a verified metric needs a version, `check` text 27 to 417 per line) and fails before any change. The pins file seam `AIBOX_SIDEBAR_PINS_FILE` is read only under a test root.
- **Catalog extension.** `scripts/v1-05-features.sh` builds `aibox-sidebar` for both architectures when `workspace/sidebar` is selected (the publish test needs it).

## 2026-12-20 Spec defects and ambiguities

- **SD-1 (retention scope against `list-panes -s`).** Retention deletes records of panes that are absent from the listing and older than 3600 s; `list-panes -s -t <session>` covers one session, not one server (m10), so a sidebar can delete a stale record of a pane of another session of the same server or of another server of the same user. Harmless for correctness (a stale record is expired anyway); the scope sentence of the contract should say "of this session".
- **SD-2 (`setup.sources[].qualified`).** Its meaning is not stated; see the reading above.
- **SD-3 (`fold` from `hidden`).** Not specified; implemented as expand.
- **SD-4 (frame at full height).** The render golden ends every line with LF; at full pane height the last LF scrolls the first line away. The product drops the last LF in that case; the golden has no full-height case.
- **SD-5 (`AIBOX_TEST_*` in the release binary).** The contract says the release binary ignores or refuses them; `ingest` must exit 0 either way. Implemented: refuse everywhere, log in `ingest`.
- **SD-6 (`open` pane command).** `exec aibox-sidebar` relies on `PATH` in the tmux server environment; the Feature installs into `/usr/local/bin`, which is on it.
- **SD-7 (`keysBound`, `snippetIncluded`).** Definitions are implied by the golden: `keysBound` is "both keys are bound in the table `prefix`" (read with `list-keys -T prefix`), `snippetIncluded` is "both bindings point at `aibox-sidebar`".
- **SD-8 (`once` outside a pane).** Without `TMUX_PANE` the most recent session is chosen; tests set `TMUX_PANE`.
- **SD-9 (`AIBOX_TEST_SB_PROC_ROOT`).** The seam is named and no requirement reads `/proc`; it stays unused.
- **SD-10 (JSON schema for `once`).** The Go tests compare the goldens; the schema validation of `once` output is done by the Python checker on the goldens, not on live output.
- **SD-11 (`once --format text` marker).** The golden `>* codex` marks the selected row with `>` followed by the state glyph.
- **SD-12 (workspace folder).** TW-009 says "workspace folder"; the definition is searched from the working directory of the process.
- **SD-13 (`check-specs`).** `check-specs --base origin/main` reports errors in frozen `CHANGES.md` files of other specifications; the gate filters on `spec/harness-sidebar/` (as the specification gate did).

## 2026-12-20 Third-party pins

`features/src/workspace/sidebar/pins.json` is the draft: source `claude-statusline`, `verifiedVersion` null, `context`, `fiveHour` and `weekly` all `unverified`. They change only after the host journey J-SB-19 (pinned Claude Code on a disposable host). Premises U3, U5, U6 and U8 are unverified; U4 is partly verified (the hook fired under an empty configuration; the generation of terminal-workspace@v3 is checked by J-SB-16 and J-SB-18).

## 2026-12-20 Logbook

1. Model `internal/sidebar` with the nine goldens.
2. Seams, tmux wrapper, store, pins, log, collector.
3. `aibox-sidebar` commands and pane process; tests against a real tmux 3.5a on a private socket.
4. Snippet and `client-attached[91]` test.
5. Feature `workspace/sidebar` and its component tests; the publish script builds the binary.
6. Example, documentation pages and checker, gate script.

8. Gate `scripts/verify-v1-17.sh --no-chain` in the gate image (tmux 3.5a, via `gorun-v112.sh`): exit 0 at commit 86087eca (about 56 s): contract checks, gofmt, vet (also `-tags sbtest`), `go test ./...`, `go test -tags sbtest` and `-race` (both tags) for `./cmd/aibox-sidebar ./internal/sidebar/...`, forbidden-dependency check, two reproducible builds per architecture, no `AIBOX_TEST_SB_` string in the release binary, all Feature component tests (1682 of 1682), the staged package and its SHA256SUMS, the v1 Hugo build and `check-sidebar-docs.py`. `tests/acceptance/v1-17/run.sh` was absent in this worktree. The chained V1-12 gate was not run.

## 2026-12-20 Integration (the product and the acceptance suite meet)

Decisions of this section are the integration owner's, not the owner's. Triage of the first run: `/home/aibox/worktrees/reviews/v117-int1-triage.md`
(P product, T test, S specification, I infrastructure). The readings of the suite side are in `tests/acceptance/v1-17/READINGS.md` (R-SOCKET, R-REAL-SESSION,
R-SEAM-ENV, R-COMMENTS, R-GATE-NESTED, R-GENERATION-*, R-FRAMEWORK-STATE, R-INVALID-INPUT, R-TRAILING-SEMICOLON, SD-11 to SD-14).

Product changes (Spec: harness-sidebar@v1; none changes `spec/`):

- `run` checks the terminal marker before TMUX (SB-004: every subcommand but `ingest`, `once` and `--version` exits 4 without the marker).
- `ingest` logs the reason of a refused document (`invalid_json` for a document that is no object).
- `once --width x` (no integer) is a `usage_error` (exit 2); an integer outside 4 to 1000 stays `invalid_input` (reading changed; SD-12).
- `install.sh` reads any JSON text of `schemas/pins.schema.json` (white space and member order free), not only its own canonical form; the failure reasons are
  `unexpected-member-<path>` and the earlier ones.
- Every tmux argument that ends in `;` is sent as `\;` (`NO_COLOR=1;` made `-P` a command and `open` failed). SD-13 asks the contract to say it.

Seams: `aibox` (twtest) rejects `AIBOX_TEST_SB_*` as unknown environment names (CFG-045), so a test sets them in the global environment of the tmux server and
never in the environment of a client that runs `aibox` (SD-14).

Host rig: `scripts/verify-v1-17-host-rig.{sh,py}` and `scripts/host-rig-v1-17/` follow the V1-12 precedent and have **not run**. Podman refused the first
container (`crun: open /proc/sys/net/ipv4/ping_group_range: Read-only file system`, with `--network none`); a rerun with `--network host` was attempted and blocked
by the auto-mode check, and the rig was not pursued further. The host script `verify-v1-17-host.py` was corrected by reading (private socket, `docker save`) and is
still unproven on a host.

Gate (integration owner): `scripts/verify-v1-17.sh` with the chained V1-12 gate on a clean committed tree at `4d3d99a43` (gate image, `gorun-v112.sh`):
all V1-17 stages passed (contract checks, Go tests incl. sbtest, node tests, docs, acceptance J-SB-01 to 17: 17 of 17, host journeys not run). The chained
V1-12 gate passed 47 of 48 journeys; **J-TH-01 failed** (`check-specs --base origin/main`: 170 errors "frozen at origin/main" in `environment-lifecycle/v2`,
`harness-state/v2`, `workspace-review/v2`). Judgement: infrastructure, not this work. The branch is 6 commits behind `origin/main` (`3ce2b056b`), which changed
those frozen files after the branch point; `check-specs` compares the tree with `origin/main`. It needs the branch to take `origin/main` (a decision of the
owner; the brief forbids merges to main and forced pushes), after which the gate is to be run again. A plain rerun was not made: the failure is deterministic.
Evidence: `/home/aibox/worktrees/ev/v117/gate1.log`.

## 2026-12-20 Round 1 of the independent verification: fixes

Specification `harness-sidebar@v2` (supersedes the frozen v1; decisions of the integration owner under the owner's delegated approval of 2026-12-04, not an answer of the owner, who may veto). Each fix has a test that fails on the code of v1.

| Finding | Fix | Test that proves it |
|---|---|---|
| M1 ingest limit | the 2 s limit starts as the first statement of every `ingest` path (also the refusal path); the log opens only where it is written, waiting at most 500 ms for its lock; a held lock, a pipe in place of the log and an open stdin end in time | `TestIngestDeadlineCoversEveryWait`, `TestIngestDoesNotHangOnAPipeInPlaceOfTheLog` (cmd, `sbtest`); suite R-TIMING judges 2.5 s |
| M2 limits, mutants | see the table of mutants; J-SB-14 p95 of 30 collections by own CPU time and by wall time beyond a trivial tmux call; the two checks that never failed now can (`or True` removed; the replaced-windows check compares real pane ids) | the mutants below; `j_tmux.py` J-SB-14, `j_real.py` |
| M3 host script | user, HOME, PATH and project folder are read from the container (`discover`); `-u` and `-w` on `docker exec`; the socket is `$HOME/.tmux/aibox.sock` of that user; a `claude` stand-in is put into the scratch directory; `_up_equal` runs `aibox up` and MCP `start_environment` in the operator context with `requestId`, `projectRoot`, `runtimeContext`, `expectedInputDigest`, reads `structuredContent`, compares with the project without the Feature (SB-107) and removes only the members named in `VARYING`; no strace or an empty trace or 0 calls fail; a missing tool, container, policy or evidence is `incomplete` and not passed | `--selftest` cases wrong-user, wrong-dir, no-strace, net, poll-fast, leak, ingest-block, bad-human (the stand-in refuses unknown options, a wrong HOME and a wrong directory); the check functions were also run against the real executables and tmux 3.5a in the gate image |
| m1 | `lastTried` is cleared when the width is right and after a correction, so every drag is corrected | `TestEveryDragOfThePaneIsCorrected` |
| m2 | `fold` sets the option before it resizes | `TestFoldSetsTheOptionBeforeItResizes` |
| m3 | `sources.md` and the example comment say `source_not_qualified` | `check-sidebar-docs.py` (required strings) |
| m4 / SB-123 | the sidebar ends its own pane with `kill-pane` when no other pane is left (a dead pane counts) | `TestSidebarEndsWithTheLastOtherPane`, `TestSidebarEndsWithTheLastPaneAlsoWithRemainOnExit`, `TestAloneInWindowFixtures` |
| m5 | below 4 columns every line is the 20-column render cut to the width, without colour | golden `render/cases` widths 1 to 3 |
| m6 / SB-124 | HOME that is not absolute: every subcommand but `ingest` is refused (`invalid_input`, exit 3), `ingest` is silent with exit 0, no file is created in the current directory | `TestNothingIsCreatedWithoutAnAbsoluteHome`, `TestDirsFixtures` |
| m7 | a records directory that is a link is refused and its target is not changed | `TestARecordsDirectoryThatIsALinkIsRefused` |
| m9 | `open` without a definition says "no definition was found" | `TestAMissingDefinitionIsNamed` |
| m10 | this note (SD-1: one session) | - |
| m11 | retention removes `.session-*.tmp-*` and `.account-*.tmp-*` files older than 3600 s | `TestRetentionRemovesOldTemporaryFiles` |
| m12 | see M2 | - |
| SB-045 | a record dated more than 5 s ahead is ignored, not kept and not blocking | `TestIngestIgnoresARecordAheadOfTheClock`, ingest goldens |

Mutants that survived the first verification, and what kills each now (each run by changing the line, running the test, restoring it):

| Mutant | What it changed | Killed by |
|---|---|---|
| V02 | an allowance that has reset still shows | `TestRedrawEndsAnAllowanceAtItsResetTime` (caught) |
| V06 | the 10 s freshness boundary | `TestFreshnessBoundariesOfARedraw` (caught) |
| V09 | the 500 ms log lock wait raised to 6 s | `TestIngestDeadlineCoversEveryWait` (caught) |
| V10 | the path of the definition not quoted in the pane command | `TestPaneCommandQuotesThePathOfTheDefinition` (caught) |
| V12 | `ReadRecord` accepts links and foreign files | `TestReadRecordRefusesLinksPipesAndForeignFiles` (caught) |
| V13 | `Enter` does not change the window | `TestEnterChangesTheWindow` (caught) |
| V14 | `open --auto` ignores the window of the first harness pane | `TestOpenAutoTargetsTheWindowOfTheFirstHarnessPane` (caught) |

Storm load of J-SB-14: about 40 starts per second (not 100) for 10 s, at most 24 processes in flight, and a steady state of 12 s (not 30 s); the limits are the contract's and are not widened. Where a limit depends on the load of the machine, the suite subtracts the wall time of a trivial process measured at the same moment (`process_overhead`) or uses the CPU time of the process.

## 2026-12-20 Round 2 of the independent verification: fixes

Program names with TAB or LF forged or dropped rows of the listing, so control commands and the last-pane rule decide from
`ControlFormat` (no program name, agent or message); simultaneous commands keep one sidebar (`keepOneSidebar`); retention refuses a
linked records directory; J-SB-16 counts shown messages only. Tests: `fixes2_sbtest_test.go`, `TestRetentionDeletesNothingThroughALink`.

## 2026-12-20 Open work

- The container rig `scripts/verify-v1-17-host-rig.sh` was **not run** (not allowed in this session) and no container engine was used: it is left for the host session, together with the host journeys J-SB-18 to J-SB-20 (`scripts/verify-v1-17-host.py` with `--confirm-disposable`, `--container`, `--container-without`, `--mcp-policy`) and the unverified premises U3, U5, U6, U8. The metric pins stay `unverified` until J-SB-19.
- The tag `spec/harness-sidebar/v2` is created by the integration owner; the long chain of `scripts/verify-v1-17.sh` needs it.
- The roadmap entry of V1-17 stays `planned` with a `devNote` until the host evidence exists.
