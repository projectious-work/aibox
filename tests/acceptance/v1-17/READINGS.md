# V1-17 readings, specification defects, coverage and open work

Suite for `harness-sidebar@v2` (frozen). Black box: only the specification, the reference model, the built products and a real tmux 3.5a on a
private socket. Style precedent: `tests/acceptance/v1-12` and `v1-11` (framework `tw11` is imported, not copied; evidence format; poll-then-judge).
Identifiers `R-*` are readings of an ambiguous sentence, `SD-*` are defects of the specification (v2 settled SD-11 to SD-14; a further defect is fixed only in `harness-sidebar@v3`).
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
- **R-TIMING**. Every wait polls up to a limit (usually 20 to 40 seconds) and judges afterwards. Limits that the specification gives in seconds are judged with slack: ingest (2 s), the exit of the pane process (1 s) and the end with the last other pane (2 s) are judged at the limit of the contract plus 0.3 s plus the wall time of a trivial process at that moment (`process_overhead`); a state shown within 2 s is still judged at 25 s. The measured values are in the evidence of failures. Records and processes are counted only below the journey's own temporary directory and socket.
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
- **SD-11** (settled in harness-sidebar@v2: the framework record is a named install) `delivery.feature.installs` is silent about the framework record `var/lib/aibox-features/<id>/version` that every Feature writes (`aibox-feature.sh af_finish`); SB-005 says "exactly". Smallest proposal: name the file in `installs` or exclude the framework state.
- **SD-12** (settled in v2: `usage_error` is the wrong syntax, `invalid_input` a value out of range) `invalid_input` has no stated trigger; SB-007 gives `usage_error` for unknown subcommands, options and test names only. Smallest proposal: say that a value of the wrong syntax is `usage_error` and a well-formed value outside its range is `invalid_input`.
- **SD-13** (settled in v2: `tmux.argumentRule`) `tmux.allowedCommands` and the call forms do not say that an argument that ends in `;` must be written `\;`; every value that a user controls (NO_COLOR, a path) can end in one. Smallest proposal: a sentence in `tmux` and a fixture case.
- **SD-14** (settled in v2: the global tmux environment) The seam environment names (`AIBOX_TEST_SB_*`) cannot be in the environment of a process that runs `aibox` (CFG-045 rejects them), but `delivery.feature.testSeams` has no word on where a test sets them for a pane started by `open`. Smallest proposal: the seam is the global tmux environment for panes and `run-shell`.

## Readings of the integration (V1-17 first run against the real builds)

- **R-SOCKET.** `aibox-agent-signal` and `aibox-tmux` act only on `$HOME/.tmux/aibox.sock` (TW-004). The plain-tmux builder of J-SB-12 to J-SB-17 therefore uses that socket; with a private socket every signal was a silent no-op and the first run showed every pane `unknown` (J-SB-13, J-SB-14) and the attention-untouched checks of J-SB-12 held for nothing.
- **R-REAL-SESSION** (closes the open work of the builder). `sb17/j_real.py` starts the real `aibox-tmux session LAYOUT` on a pseudo-terminal (`tw11.j_tmux.Client`) in a `tw11` Home laid over the directories of a `Box`. The harness panes of the plan hold an interactive shell; the case starts a link to `sleep` named after the harness there (`R-STUB-JOBCONTROL`). J-SB-12 runs the four layouts, one sidebar per window, `aibox-tmux switch-layout ai --no-confirm` and `open --auto`, and the owner's request of terminal-workspace@v3 (a `done` hook with a running background task keeps the pane `working`; the sidebar changes neither the options of the pane nor any title, name or window flag).
- **R-SEAM-ENV.** `aibox` rejects an `AIBOX_TEST_` name that is not one of its own seams (CFG-045), so the sidebar seams are never in the environment of the session client; `RealSess` sets them in the global environment of the tmux server after the start, where only panes created later inherit them.
- **R-COMMENTS.** `install.sh` says in a comment that it installs no `profile.d` file; the check "no profile.d file" reads code lines only.
- **R-GATE-NESTED.** SB-113 asks J-SB-01 to run `scripts/verify-v1-17.sh`; the gate runs this suite, so J-SB-01 starts it as `verify-v1-17.sh --no-chain` with `V117_NESTED_GATE=1`, which skips the acceptance step and the chained gate. It is run by its own interpreter line (`bash`), not by `sh` (the first run used `sh`; `build-docs.sh` and the gate need bash).
- **R-GENERATION-ROOT / R-GENERATION-DEFINITION.** The generation id and the input digest contain the project path, so the comparison of J-SB-10 uses one home: refresh, read, remove the generation, add the marker, refresh, read. Both runs have the same definition (the section enabled). `aibox` needs `--aibox-status` for the observable of the terminal marker (optional flag of the runner).
- **R-FRAMEWORK-STATE** (SD-11). The Feature framework records the installed version at `var/lib/aibox-features/<id>/version`; `delivery.feature.installs` does not name it. That one file is accepted, and nothing else below `var/lib`.
- **R-INVALID-INPUT** (SD-12). A `--width` that is no integer is a `usage_error` (exit 2), an integer outside 4 to 1000 is `invalid_input` (exit 3). The contract names `invalid_input` and gives no trigger.
- **R-TRAILING-SEMICOLON.** tmux reads a final `;` of an argument vector as the end of a command. A value such as `NO_COLOR=1;` made `-P` a command and `open` failed; the product writes `\;` (tmux turns it back into `;`). J-SB-12 runs `open` with `NO_COLOR=x;` and reads the value in the pane process.
- **R-RETENTION-TIMING.** J-SB-04 starts `run` under strace with an expired record of an absent pane, an expired record of a present pane, a non-record file and a directory; after the first deletion a new expired record must survive 45 seconds and go within 100 seconds more; one `unlink` per record.
- **R-STRACE-IDS.** The user check traces `set*uid`, `set*gid`, `chown*`, `setns`, `unshare` and `capset` of `once`, `ingest` and `open` and expects none (signal and exit lines are not syscalls).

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
| SB-005 | J-SB-08 | J-SB-08 | covered in the gate image (root): owner root:root of every installed file is read in J-SB-08; where the suite does not run as root the check says so; no command at container start is read from `devcontainer-feature.json` and `install.sh` |
| SB-006 | J-SB-08, J-SB-01 | J-SB-08, J-SB-01 | covered |
| SB-007 | J-SB-08, J-SB-06 | J-SB-08, J-SB-06 | covered: foreign environment variables (directory, socket, tmux binary, threshold, interval, credential names) change nothing (J-SB-06); no change of user, group or owner under strace |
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
| SB-047 | J-SB-04, J-SB-17 | J-SB-04, J-SB-17 | covered: J-SB-04 starts `run` under strace; one `unlink` each, at most one pass per 60 seconds (a record that expires after a pass survives 45 seconds), no other file or directory is touched |
| SB-048 | J-SB-04, J-SB-11 | J-SB-04, J-SB-11 | covered |
| SB-049 | J-SB-04, J-SB-11 | J-SB-04, J-SB-11 | covered |
| SB-050 | J-SB-12, J-SB-07 | J-SB-12, J-SB-07 | covered |
| SB-051 | J-SB-12, J-SB-16 | J-SB-12, J-SB-16 | covered |
| SB-052 | J-SB-06, J-SB-07, J-SB-13 | J-SB-06, J-SB-07, J-SB-13 | covered |
| SB-053 | J-SB-16 | J-SB-16 | covered |
| SB-054 | J-SB-10, J-SB-16 | J-SB-10, J-SB-16 | covered |
| SB-055 | J-SB-10, J-SB-12, J-SB-16 | J-SB-10, J-SB-12, J-SB-16 | covered |
| SB-056 | J-SB-05, J-SB-12, J-SB-15 | J-SB-05, J-SB-12, J-SB-15 | covered |
| SB-057 | J-SB-12 | J-SB-12 | covered: J-SB-12 runs the real `aibox-tmux session` of the four layouts and `aibox-tmux switch-layout`, then `open --auto` |
| SB-058 | J-SB-12, J-SB-14 | J-SB-12, J-SB-14 | covered |
| SB-059 | J-SB-15 | J-SB-15 | covered |
| SB-122 | J-SB-16, J-SB-10 | J-SB-16, J-SB-10 | covered: not enabled, below 40 columns, a hostile refusal text and no helper on `PATH`; only the line ` message: ` of `show-messages` proves that the text was shown (the key and the command are logged with the same text) |
| SB-123 | J-SB-12 | J-SB-12 | covered: a window of several, the last window of its session, `remain-on-exit` |
| SB-124 | J-SB-04, J-SB-05, J-SB-06 | J-SB-04, J-SB-05, J-SB-06 | covered |
| SB-060 | J-SB-05 | J-SB-05 | covered |
| SB-061 | J-SB-05 | J-SB-05 | covered |
| SB-062 | J-SB-05 | J-SB-05 | covered |
| SB-063 | J-SB-05, J-SB-11 | J-SB-05, J-SB-11 | covered |
| SB-066 | J-SB-14 | J-SB-14 | covered: 25 presses of `r` in one second give no two collections closer than 0.8 of the forced minimum (J-SB-14) |
| SB-067 | J-SB-14, J-SB-20 | J-SB-14, J-SB-20 (host) | covered: calls, reads, rows and RSS; the 95th percentile is measured on 30 runs of `once` (J-SB-14: CPU time, and wall time beyond a trivial tmux call; J-SB-20 on a host, see R-HOST-P95), not inside the pane process |
| SB-068 | J-SB-14 | J-SB-14 | partial: the header, the age, the log event and the recovery are observed; the exact recomputed values of `fixtures/redraw` are not (no moving clock seam, R-REDRAW) |
| SB-069 | J-SB-14, J-SB-20 | J-SB-14, J-SB-20 (host) | covered |
| SB-070 | J-SB-14 | J-SB-14 | covered |
| SB-075 | J-SB-06, J-SB-18 | J-SB-06, J-SB-18 (host) | covered |
| SB-076 | J-SB-06, J-SB-16 | J-SB-06, J-SB-16 | covered |
| SB-077 | J-SB-03, J-SB-06 | J-SB-03, J-SB-06 | covered |
| SB-078 | J-SB-12, J-SB-16 | J-SB-12, J-SB-16 | covered: SIGTERM, SIGHUP and SIGINT end the pane process within the limit; the terminal attributes and the paired modes (alternate screen, cursor, wrap, mouse, paste) are given back (J-SB-12) |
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

Not covered by this suite: the exact redraw values (SB-068, SB-081; SD-7).

## Open work

- The real-session builder (`sb17/j_real.py`, `RealSess`) is used by J-SB-12 only (four layouts, switch-layout, the owner's mark request, the environment); J-SB-13 to J-SB-17 still run on the plain tmux session (now on `$HOME/.tmux/aibox.sock`, so that the real signals reach it).
- The host script was never run against a host; `_up_equal` (MCP `start_environment`, command `aibox mcp serve`, argument `project`) is untested. Two defects were found by reading against the real products (not run on a host): its private socket made every signal a no-op (now `$HOME/.tmux/aibox.sock`), and `docker save` takes an image, not a container (now `docker export`). `scripts/verify-v1-17-host-rig.py` (a Podman rig after the V1-12 precedent) was written and never ran: Podman refused its container (`crun: open /proc/sys/net/ipv4/ping_group_range: Read-only file system`).
- The suite has run against the real builds (integration triage `v117-int1-triage.md` of the integration owner); the stand-in self-tests were not rerun after the integration changes.
