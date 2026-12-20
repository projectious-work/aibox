# V1-17 optional harness-status sidebar

V1-17 implements the frozen specification `harness-sidebar@v1` (tag `spec/harness-sidebar/v1`). Implementation commits never change
`spec/`. Branch: `feat/v1-17-impl`, stacked on the V1-12 branch (implementation track; the acceptance suite
`tests/acceptance/v1-17` is written by a separate track and was not read here). The reference model is
`scripts/spec/harness_sidebar_reference.py`; precedence is schemas, then `interfaces.json`, then requirements, journeys and fixtures.

## Plan and status

| Package | Delivery | Where | Status |
|---|---|---|---|
| WP1 | model: listing, state, metrics, ingest mapping, records, settings, layout, snapshot, render, each against its golden | `internal/sidebar` | done |
| WP2 | `aibox-sidebar`: run, open, close, toggle, collapse, expand, fold, once, ingest | `cmd/aibox-sidebar` | done |
| WP3 | opt-in Feature `workspace/sidebar` 1.0.0, pins (all `unverified`), snippet, component tests | `features/src/workspace/sidebar`, `features/test/sidebar.test.mjs`, `scripts/v1-05-features.{mjs,sh}` | done |
| WP4 | example, four documentation pages and their checker, gate script, this note | `examples/customized`, `docs-site/content/docs/workspace/sidebar`, `scripts/spec/check-sidebar-docs.py`, `scripts/verify-v1-17.sh` | done |

## Requirement trace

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

## Readings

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

## Spec defects and ambiguities

- **SD-1 (retention scope against `list-panes -s`).** Retention deletes records of panes that are absent from the listing and older than 3600 s; the listing covers one tmux server, so a sidebar of one server can delete a stale record of a session of another server of the same user. Harmless for correctness (a stale record is expired anyway) but the scope sentence should say "of this server".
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

## Third-party pins

`features/src/workspace/sidebar/pins.json` is the draft: source `claude-statusline`, `verifiedVersion` null, `context`, `fiveHour` and `weekly` all `unverified`. They change only after the host journey J-SB-19 (pinned Claude Code on a disposable host). Premises U3, U5, U6 and U8 are unverified; U4 is partly verified (the hook fired under an empty configuration; the generation of terminal-workspace@v3 is checked by J-SB-16 and J-SB-18).

## Logbook

1. Model `internal/sidebar` with the nine goldens.
2. Seams, tmux wrapper, store, pins, log, collector.
3. `aibox-sidebar` commands and pane process; tests against a real tmux 3.5a on a private socket.
4. Snippet and `client-attached[91]` test.
5. Feature `workspace/sidebar` and its component tests; the publish script builds the binary.
6. Example, documentation pages and checker, gate script.

8. Gate `scripts/verify-v1-17.sh --no-chain` in the gate image (tmux 3.5a, via `gorun-v112.sh`): exit 0 at commit 86087eca (about 56 s): contract checks, gofmt, vet (also `-tags sbtest`), `go test ./...`, `go test -tags sbtest` and `-race` (both tags) for `./cmd/aibox-sidebar ./internal/sidebar/...`, forbidden-dependency check, two reproducible builds per architecture, no `AIBOX_TEST_SB_` string in the release binary, all Feature component tests (1682 of 1682), the staged package and its SHA256SUMS, the v1 Hugo build and `check-sidebar-docs.py`. `tests/acceptance/v1-17/run.sh` was absent in this worktree. The chained V1-12 gate was not run.

## Integration (the product and the acceptance suite meet)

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

## Open work

- Host journeys J-SB-18 to J-SB-20 and the unverified premises U3, U5, U6, U8 need a disposable host (human phase); the three metric pins stay `unverified` until J-SB-19.
- Offline and offline-tmux journeys J-SB-02 to J-SB-17 of the separate acceptance suite `tests/acceptance/v1-17` were not run here (the suite was not read; the gate calls it when present).
- The chained V1-12 gate is run with `scripts/verify-v1-17.sh` without `--no-chain` (not run by this track, see the gate result below).
- The roadmap entry of V1-17 stays `planned` with a `devNote`; moving it to `done` needs evidence from the integration owner.

## Open work (verification round 1 fixes, paused 2026-12-20)

Paused at the coordinator's request before the move of `spec/` to `docs/specs/` and `dev-notes/` to `docs/dev-notes/`. Nothing of the code part was started.

Done: `harness-sidebar@v2` drafted on branch `spec/harness-sidebar-v2` (commit e261e18c2; no `FREEZE.sha256`, `SPEC.toml` status `draft`). The snippet form (`if-shell -b "! ..."` plus a fixed `display-message`) was proved with tmux 3.5a for keys, hook, refusal, missing executable and hostile output (`check-sidebar-fixtures.py --version 2`).

Spec still to do after the move: (1) `python3 .standards/standards.py check-specs --base origin/main` (only the 91 known errors); (2) set status `frozen`, header comment, overview Approval already written; (3) `FREEZE.sha256` last (`git ls-files` without it, `LC_ALL=C` sort, `sha256sum`); (4) `validate-contracts.py` failed on `images/base-debian/Dockerfile` (blob assertion, not from this change; check on a clean main); (5) paths in `scripts/spec/spec_paths.py` follow the new layout; `scripts/verify-v1-17.sh` must name v2 and its tag.

Code to do (merge the spec branch first): M1 ingest deadline first and over every wait, bounded opens; M2 judge limits robustly (own CPU time, samples, trivial-process comparison), catch the 7 surviving mutants (V02, V06, V09, V10, V12, V13, V14) by suite or Go tests, J-SB-14 p95; M3 `scripts/verify-v1-17-host.py` (user/home from the container, working directory, harness stand-in, MCP operator context and `structuredContent`, fail without strace or on an empty trace or 0 calls, `incomplete` for a missing tool, self-test stand-in that refuses unknown options, wrong user and wrong directory); then SB-123 last-pane close, SB-124 HOME rule, SB-045 future tolerance, retention of old temporary files, `\;` rule, width <4 cut, m1 `lastTried`, m2 fold order, m7 symlinked records directory, m9 definition-not-found message, m10 dev note SD-1 wording (`list-panes -s` is one session), m12 the two checks that cannot fail (`j_tmux.py:277`, `j_real.py` replaced-windows check). Docs: `source_not_qualified` wording in `sources.md` and the example comment; pages name `harness-sidebar@v2`; link source files, no folders. The container rig `scripts/verify-v1-17-host-rig.sh` was refused by the sandbox and is left for the host session. Final gates: `scripts/verify-v1-17.sh --no-chain` (ACCEPTANCE_JOBS=3) and `scripts/verify-v1-19.sh`.
