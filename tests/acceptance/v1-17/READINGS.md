# V1-17 readings, specification defects, coverage and open work

Suite for `harness-sidebar@v1` (frozen). Black box: only the specification, the reference model, the built products and a real tmux 3.5a on a
private socket. Style precedent: `tests/acceptance/v1-12` and `v1-11` (framework `tw11` is imported, not copied; evidence format; poll-then-judge).
Identifiers `R-*` are readings of an ambiguous sentence, `SD-*` are defects of the specification (fixed only in `harness-sidebar@v2`).
**The implementation should read the `R-*` entries: where it reads a sentence differently, tell the test track.**

## Readings

- **R-SEAMS** (`interfaces.json delivery.feature.testSeams`). The seam environment names are those of the contract: `AIBOX_TEST_SB_MARKER_ROOT`, `_NOW`, `_TMUX`, `_TRACE`. The marker root holds `sidebar/feature.json`, `terminal/feature.json` (with the key `configPath`, as terminal-workspace@v3) and, below `<root>/1.0.0/sidebar/`, `pins.json`; the unversioned snippet is copied to `<root>/sidebar/sidebar.tmux.conf`. `AIBOX_TEST_SB_PROC_ROOT` is not used. Test code reads `SBSTANDIN_*` only in the stand-in.
- **R-TRACE** (SD-6). The trace is read as one JSON object per line; a tmux call is an object whose member `argv` is a list (global flags such as `-u` and `-S SOCKET` may precede the command, they are skipped); a file open is an object with a member `open` holding the path. The suite also keeps its own record of every tmux call through the stub tmux of the offline journeys and reads the real server's effects in the offline-tmux journeys.
- **R-CLIENT-FLAG**. `tmux.clientFlags` is `-u`. Inside a pane `TMUX` is set and a tmux client then keeps UTF-8 whatever the locale, so a missing `-u` has no effect that a black box could observe (measured with tmux 3.5a: it only shows without `TMUX`, where the product refuses). J-SB-13 therefore reads the trace: every tmux call must carry `-u` among its global flags, and rows and a non-ASCII message must be intact with `LC_ALL=C`, with no locale and with no `TERM`.
- **R-ONCE-SESSION**. `once` collects with one `list-panes -s` for the session of the pane `TMUX_PANE` (or of the client); the stub answers the same listing whatever the target.
- **R-INVALID-DEF** (SB-061, SD-4). `once` on an invalid section "reports it and stays read-only": read as exit 3 and the error object `definition_invalid` on standard error (or standard output), nothing written. `open` and the other controls exit 3 and change nothing.
- **R-SETTINGS-OBSERVABLE**. The width and the clamp are observed through `open` (the value of `-l` of `split-window` equals `resolve_layout`), `enabled` through `setup.enabled`, `showUnknown` through `hiddenUnknown`. The definition is also given as JSONC (comment, trailing comma).
- **R-LAYOUT-DESIRED**. A desired `collapsed` is set as the session option before `open`; the stub answers `show-options` from a file.
- **R-KEYSBOUND** (SD-3). `keysBound` is not defined in the sentence of SB-076. Read as: true where `S` and `e` of the table `prefix` are bound to a command that holds `aibox-sidebar`, false where they are not, null without a tmux server.
- **R-SNIPPET-INCLUDED**. `snippetIncluded` is true where `list-keys -T prefix` shows `S` bound to a command that holds `aibox-sidebar` (SB-076).
- **R-LISTED-NEEDS-MARK** (SB-021). A pane without a signal is listed only where the hook options mark it (`@aibox_attention_harness`, TW-056). The tmux journeys set that option when they create a harness stub, as terminal-workspace does at launch.
- **R-STUB-JOBCONTROL**. `pane_current_command` shows a stub only when the stub has its own process group; the stubs run under an interactive `bash` (`bash -i -c 'claude 3600; exec bash -i'`). After the stub is killed the foreground is `bash`.
- **R-STALE-WORKING**. A `working` state older than 600 seconds is produced by setting `@aibox_attention_updated` of the pane to the past (the test clock cannot move inside a running pane process).
- **R-CALLS** (SD-2). One `list-panes` per collection is required and measured. Because the desired state is a session option that is not in the listing format, one further read of that option per collection (`show-options`) and `resize-pane` are accepted; any other call, and any `list-panes` faster than once per second, fails.
- **R-OUTAGE** (SD-1). J-SB-14 says "unreachable tmux for 5 seconds" and expects the word `stale`; SB-068 allows `stale` only when the last success is more than 10 seconds old. The suite checks that the header does not say `stale` after 4 seconds, polls up to 40 seconds for `stale` and for a growing age, then removes the outage and polls for recovery.
- **R-FRAME** (SD-5). A frame of exactly the pane height written with a final LF scrolls the header away. The suite compares frames with the golden lines and accepts a frame without the final LF on the last row.
- **R-TIMING**. Every wait polls up to a limit (usually 20 to 40 seconds) and judges afterwards. Limits that the specification gives in seconds are judged with slack: ingest 2 s is judged at 6 s, the pane process exit of 1 s at 5 s, a state shown within 2 s at 25 s. The measured values are in the evidence of failures. Records and processes are counted only below the journey's own temporary directory and socket.
- **R-RETENTION**. "older than 3600 seconds" is read as the `observedAt` of the record; the file is created with a current mtime and the check passes for a product that reads either. The wait is up to 140 seconds (a pass at most once per 60 seconds).
- **R-REDRAW** (SD-7). There is no seam that moves the clock of a running pane process, so the exact recomputed values of `fixtures/redraw` cannot be reached; J-SB-14 checks the semantics (header word, growing age, recovery).
- **R-INSTALL** (SD-8). The way to run `install.sh` is not specified. Following the theme precedent: `AIBOX_FEATURE_ROOT` names a fake root, `VERSION` the Feature version, the package directory holds `install.sh`, `lib/`, `pins.json`, `bin/aibox-sidebar-linux-<arch>`, `snippet/sidebar.tmux.conf` and `SHA256SUMS`; the architecture is read from `dpkg --print-architecture` or `uname -m` (both are faked). The installed marker's `aibox-sidebar` item `sha256` is read as the digest of the installed executable.
- **R-DOCS**. Wording beyond `fixtures/docs/required.json` is matched by case-insensitive regular expressions (see `j11`); a page that says the same in other words may fail and should be reported, not worked around.
- **R-HOST-P95**. The host script measures the 95th percentile of 30 `once --format json` runs and allows 40 ms for the start of the process; the pane process itself has no timing output in the release build.
- **R-PROCESS-EXEC**. For J-SB-09 `--allow-exec NAME` names interpreters of a stand-in (never needed for a Go build).
- **R-LAYOUT-MATRIX**. The four layouts of J-SB-12 need `aibox-tmux session`; this suite builds a plain tmux session (one window, harness stubs). See open work.

## Specification defects

- **SD-1** J-SB-14 (5 seconds of outage, expects `stale`) against SB-068 and `freshness.collectionStaleSeconds` (10).
- **SD-2** SB-051/SB-059 need the desired state at every collection, `cadence.perCollection.tmuxCalls` is 1 and `tmux.listPanes.format` has no session option.
- **SD-3** `keysBound` is used in the snapshot schema and SB-076 but not defined.
- **SD-4** SB-061 "`once` shall report it" has no output form.
- **SD-5** `render.frame` (`<line> ESC[K LF`) scrolls a full-height frame; SB-084 forbids the header to scroll.
- **SD-6** The trace seam names no member.
- **SD-7** The redraw goldens cannot be reached through a running pane (no clock seam).
- **SD-8** `install.sh` has no invocation interface in the contract (R-INSTALL).
- **SD-9** `delivery.feature.marker.assetRoot` is a constant `/usr/local/share/aibox/1.0.0/sidebar/`, so a test root (SD-8) cannot place assets where the marker says; the seam root replaces `/usr/local/share/aibox` (R-SEAMS).
- **SD-10** `docs/required.json` requires `terminal-workspace@v4` and `harness-state@v3` on `sources.md` although the pages must state "no change to frozen specifications": the pages must name them as proposed successors.

## Self-tests

`python3 -m unittest tests/acceptance/v1-17/unit/test_selftest.py` (slow, several minutes per journey group; at most `SB17_JOBS`=3):

- `Correct`: every offline journey passes against the stand-in (`standin/aibox-sidebar`), a correct product built from the reference model.
- `Defects`: one test per injected defect (`BREAKS` in the file): altered golden, idle for no signal, ignored pins, ingest that prints, a payload kept in a record, an ingest that blocks, no width clamp, a listed sidebar pane, raw message text, Feature metadata, an AF_INET socket, a colliding snippet key, a missing documented string, a second sidebar per window, a write to another pane's attention option, `NO_COLOR` not passed, a session-wide listing, no `-u`, a tmux format executed, a fast poll, no auto-collapse, `send-keys`, an extra key, a refreshed age, an older account record winning, too much retention, no retention. Each must make its journey fail through a check (never a harness exception).
- `Runner`: unknown journey, a host journey and no journey exit 2; a missing binary fails with `missing input: --aibox-sidebar` and is not counted as passed; a release build that reads the seams fails J-SB-08.
- `Host`: `scripts/verify-v1-17-host.py --selftest` (correct stand-in passes J-SB-18 to J-SB-20 on a local tmux and a real pseudo-terminal; broken stand-ins fail) and the refusal of an unprepared run.

Two steps are skipped only in the self-test and by an explicit variable, because the stand-in repository is not a git checkout and has no real `aibox`: `SB17_SELFTEST_NO_GATE` (scripts/verify-v1-17.sh in J-SB-01) and `SB17_SELFTEST_NO_GENERATION` (the byte comparison of the terminal-workspace generation with and without the Feature, J-SB-10). Both run in a real run.

## Requirement to journey (and what is not fully covered)

| Requirement | Journeys of journeys.md | Where this suite checks it | Note |
|---|---|---|---|
| SB-001 | J-SB-01, J-SB-08, J-SB-16 | J-SB-01, J-SB-08, J-SB-16 | covered |
| SB-002 | J-SB-16, J-SB-09 | J-SB-16, J-SB-09 | covered |
| SB-003 | J-SB-08, J-SB-18 | J-SB-08, J-SB-18 (host) | covered |
| SB-004 | J-SB-08, J-SB-06 | J-SB-08, J-SB-06 | covered |
| SB-005 | J-SB-08 | J-SB-08 | partial: owner root cannot be observed in a fake root run by a non-root user; no command at container start is read from install.sh text only |
| SB-006 | J-SB-08, J-SB-01 | J-SB-08, J-SB-01 | covered |
| SB-007 | J-SB-08, J-SB-06 | J-SB-08, J-SB-06 | partial: the refusal of unknown subcommands, options and AIBOX_TEST_ names is tested; that no other environment variable is honoured (no directory, socket, tmux binary, threshold override) and that the helper runs as the container user are not |
| SB-008 | J-SB-05, J-SB-12 | J-SB-05, J-SB-12 | covered |
| SB-009 | J-SB-09 | J-SB-09 | covered |
| SB-010 | J-SB-09, J-SB-16 | J-SB-09, J-SB-16 | covered |
| SB-020 | J-SB-02, J-SB-13 | J-SB-02, J-SB-13 | covered |
| SB-021 | J-SB-02, J-SB-06, J-SB-13 | J-SB-02, J-SB-06, J-SB-13 | covered |
| SB-022 | J-SB-02, J-SB-13 | J-SB-02, J-SB-13 | covered |
| SB-023 | J-SB-02, J-SB-13 | J-SB-02, J-SB-13 | covered |
| SB-024 | J-SB-02, J-SB-09 | J-SB-02, J-SB-09 | covered |
| SB-025 | J-SB-02 | J-SB-02 | covered |
| SB-026 | J-SB-02, J-SB-06 | J-SB-02, J-SB-06 | covered |
| SB-027 | J-SB-01, J-SB-06, J-SB-11 | J-SB-01, J-SB-06, J-SB-11 | covered |
| SB-028 | J-SB-06, J-SB-07 | J-SB-06, J-SB-07 | covered |
| SB-029 | J-SB-05, J-SB-06 | J-SB-05, J-SB-06 | covered |
| SB-030 | J-SB-03, J-SB-11 | J-SB-03, J-SB-11 | covered |
| SB-031 | J-SB-03 | J-SB-03 | covered |
| SB-032 | J-SB-03, J-SB-04, J-SB-09 | J-SB-03, J-SB-04, J-SB-09 | covered |
| SB-033 | J-SB-03, J-SB-07 | J-SB-03, J-SB-07 | covered |
| SB-034 | J-SB-06, J-SB-07, J-SB-17 | J-SB-06, J-SB-07, J-SB-17 | covered |
| SB-035 | J-SB-03 | J-SB-03 | covered |
| SB-036 | J-SB-03, J-SB-07 | J-SB-03, J-SB-07 | covered |
| SB-037 | J-SB-03, J-SB-01 | J-SB-03, J-SB-01 | covered |
| SB-038 | J-SB-03, J-SB-08, J-SB-19 | J-SB-03, J-SB-08, J-SB-19 (host) | covered |
| SB-040 | J-SB-04, J-SB-14 | J-SB-04, J-SB-14 | covered |
| SB-041 | J-SB-04 | J-SB-04 | covered |
| SB-042 | J-SB-04, J-SB-09 | J-SB-04, J-SB-09 | covered |
| SB-043 | J-SB-04, J-SB-17 | J-SB-04, J-SB-17 | covered |
| SB-044 | J-SB-04, J-SB-09, J-SB-18 | J-SB-04, J-SB-09, J-SB-18 (host) | covered |
| SB-045 | J-SB-04, J-SB-17 | J-SB-04, J-SB-17 | covered |
| SB-046 | J-SB-04 | J-SB-04 | covered |
| SB-047 | J-SB-04, J-SB-17 | J-SB-04, J-SB-17 | partial: deletion of the old record of an absent pane and of no other file; one unlink per file and at most once per 60 seconds are not observed |
| SB-048 | J-SB-04, J-SB-11 | J-SB-04, J-SB-11 | covered |
| SB-049 | J-SB-04, J-SB-11 | J-SB-04, J-SB-11 | covered |
| SB-050 | J-SB-12, J-SB-07 | J-SB-12, J-SB-07 | covered |
| SB-051 | J-SB-12, J-SB-16 | J-SB-12, J-SB-16 | covered |
| SB-052 | J-SB-06, J-SB-07, J-SB-13 | J-SB-06, J-SB-07, J-SB-13 | covered |
| SB-053 | J-SB-16 | J-SB-16 | covered |
| SB-054 | J-SB-10, J-SB-16 | J-SB-10, J-SB-16 | covered |
| SB-055 | J-SB-10, J-SB-12, J-SB-16 | J-SB-10, J-SB-12, J-SB-16 | covered |
| SB-056 | J-SB-05, J-SB-12, J-SB-15 | J-SB-05, J-SB-12, J-SB-15 | covered |
| SB-057 | J-SB-12 | J-SB-12 | partial: the plain-tmux builder emulates a layout switch; `aibox-tmux switch-layout` and the four layouts need the real `aibox-tmux session` (open work) |
| SB-058 | J-SB-12, J-SB-14 | J-SB-12, J-SB-14 | covered |
| SB-059 | J-SB-15 | J-SB-15 | covered |
| SB-060 | J-SB-05 | J-SB-05 | covered |
| SB-061 | J-SB-05 | J-SB-05 | covered |
| SB-062 | J-SB-05 | J-SB-05 | covered |
| SB-063 | J-SB-05, J-SB-11 | J-SB-05, J-SB-11 | covered |
| SB-066 | J-SB-14 | J-SB-14 | partial: one collection per second is measured; that `r` is limited to once per second is not measured |
| SB-067 | J-SB-14, J-SB-20 | J-SB-14, J-SB-20 (host) | partial: calls, reads, rows and RSS offline; the 95th percentile of 30 collections at 50 ms is host-only (J-SB-20 measures `once`, see R-HOST-P95) |
| SB-068 | J-SB-14 | J-SB-14 | partial: the header, the age, the log event and the recovery are observed; the exact recomputed values of `fixtures/redraw` are not (no moving clock seam, R-REDRAW) |
| SB-069 | J-SB-14, J-SB-20 | J-SB-14, J-SB-20 (host) | covered |
| SB-070 | J-SB-14 | J-SB-14 | covered |
| SB-075 | J-SB-06, J-SB-18 | J-SB-06, J-SB-18 (host) | covered |
| SB-076 | J-SB-06, J-SB-16 | J-SB-06, J-SB-16 | covered |
| SB-077 | J-SB-03, J-SB-06 | J-SB-03, J-SB-06 | covered |
| SB-078 | J-SB-12, J-SB-16 | J-SB-12, J-SB-16 | partial: exit on `close`/`q` within a generous limit; SIGTERM, SIGHUP and the restore of terminal modes are not observed |
| SB-079 | J-SB-01, J-SB-16 | J-SB-01, J-SB-16 | covered |
| SB-080 | J-SB-07 | J-SB-07 | covered |
| SB-081 | J-SB-07 | J-SB-07 | partial: render goldens by `once --format text` and by the frame of `run`; `fixtures/redraw` goldens only in the contract (J-SB-01), not against the product |
| SB-082 | J-SB-07, J-SB-16 | J-SB-07, J-SB-16 | covered |
| SB-083 | J-SB-07 | J-SB-07 | covered |
| SB-084 | J-SB-07, J-SB-15 | J-SB-07, J-SB-15 | covered |
| SB-085 | J-SB-11, J-SB-16 | J-SB-11, J-SB-16 | covered |
| SB-090 | J-SB-01, J-SB-06 | J-SB-01, J-SB-06 | covered |
| SB-091 | J-SB-11 | J-SB-11 | by regular expressions on the pages (R-DOCS) |
| SB-095 | J-SB-01, J-SB-04 | J-SB-01, J-SB-04 | covered |
| SB-100 | J-SB-11 | J-SB-11 | covered |
| SB-101 | J-SB-11 | J-SB-11 | covered |
| SB-102 | J-SB-11 | J-SB-11 | by regular expressions on the pages (R-DOCS) |
| SB-106 | J-SB-08, J-SB-18 | J-SB-08, J-SB-18 (host) | partial: the example is checked; the terminal and theme journeys are not rerun by this suite (host check `terminal_journeys_unchanged` reads their evidence) |
| SB-107 | J-SB-18 | J-SB-18 (host) | host only and never run by the author: `_up_equal` in scripts/verify-v1-17-host.py |
| SB-110 | J-SB-01, J-SB-12, J-SB-18 | J-SB-01, J-SB-12, J-SB-18 (host) | covered |
| SB-111 | J-SB-08, J-SB-09 | J-SB-08, J-SB-09 | covered |
| SB-112 | J-SB-18, J-SB-19, J-SB-20 | J-SB-18 (host), J-SB-19 (host), J-SB-20 (host) | host only: the evidence schema is checked by the host script and its self-test |
| SB-113 | J-SB-01 | J-SB-01 | by running the named scripts; `check-specs --base origin/main` is run by scripts/verify-v1-17.sh (needs the remote branch) |
| SB-114 | J-SB-01 | J-SB-01 | covered |
| SB-116 | J-SB-04, J-SB-09, J-SB-18 | J-SB-04, J-SB-09, J-SB-18 (host) | offline files, logs, records, outputs and the trace; image layers only in the host script (`docker save`) |
| SB-120 | J-SB-01 | J-SB-01 | by scripts/spec/check-sidebar-fixtures.py (git blob identifiers); the journey adds the disposition and the reason of every row |
| SB-121 | J-SB-01, J-SB-11 | J-SB-01, J-SB-11 | by regular expressions on the pages (R-DOCS) |

Not covered at all by this suite: SB-007 (environment inputs outside the list), the exact redraw values (SB-068, SB-081), the 95th percentile of the collection time offline (SB-067), SIGTERM/SIGHUP and the restore of terminal modes (SB-078), the rate limit of `r` (SB-066), `unlink` counts (SB-047), the four layouts through the real `aibox-tmux session` and `switch-layout` (SB-057), the root ownership of installed files (SB-005).

## Open work

- The real-session builder of J-SB-12 to J-SB-17 (`aibox-tmux session <layout>` through `tw11.j_tmux.Client`, as V1-11 does) is not written; the journeys run on a plain tmux session. Add a `Sess` subclass that starts the real session, marks the panes as `aibox-tmux` does, and put the layout in the case label.
- The host script was never run against a host; `_up_equal` (MCP `start_environment`, command `aibox mcp serve`, argument `project`) and `docker save` scanning are untested.
- The generation comparison of J-SB-10 and `scripts/verify-v1-17.sh` of J-SB-01 are untested in this clone (no real `aibox`, no remote).
- Run the full suite against the real `aibox-sidebar` as soon as it exists and compare the readings above.
