# Harness sidebar: acceptance journeys

Normative. `interfaces.json` prevails over this file. Journeys come in three kinds:

- **offline** journeys run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built `aibox-sidebar`, a stub `tmux` that answers the listing of a case and records its argv (`AIBOX_TEST_SB_TMUX`), the clock seam, the records directory of a test home and the reference model. They need no container engine, no tmux server and no network (premise U6 for `strace`).
- **offline-tmux** journeys run in the gate image with tmux 3.5a, a pseudo-terminal and the Feature `workspace/terminal` built from the same commit. They need no container engine and no network.
- **host** journeys run on a disposable `linux/amd64` Docker host that a human confirmed to be disposable; the only credentials are per-run canaries; no real provider account is used except by a human in J-SB-19, whose evidence holds no value. They write evidence that holds only booleans, versions, fixed identifiers and integer measurements (`schemas/host-evidence.schema.json`).

Test seams (the clock, the tmux executable, the marker root, the trace) exist only in binaries built with the tag `sbtest`; the release binary has none (SB-111).

## Common setup

- `H` is a new temporary home with `HOME`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME` set below it. No developer settings, credentials or network are used.
- The clock is `1796000000` (2026-11-30T00:53:20Z) unless a journey says otherwise, the records directory is `H/.local/state/aibox/sidebar`, and `pins` are the files of `fixtures/delivery/`.
- Outputs are compared as canonical JSON (sorted keys); text outputs are compared line by line after replacing the temporary root.

## Journeys

### J-SB-01: Contract coherence

- **Kind:** offline.
- **Covers:** SB-001, SB-006, SB-027, SB-037, SB-079, SB-090, SB-095, SB-110, SB-113, SB-114, SB-120, SB-121.
- **Steps:** Run `uv run --script scripts/spec/check-sidebar-fixtures.py`, `uv run --script scripts/spec/validate-contracts.py`, `node scripts/spec/validate.mjs`, `python3 .standards/standards.py check` and `python3 .standards/standards.py check-specs --base origin/main`.
- **Expected:** Every schema is a valid Draft 2020-12 schema with the `$id` `https://github.com/projectious-work/aibox/blob/main/spec/harness-sidebar/v2/schemas/<name>`; every valid fixture validates and every invalid fixture is rejected; every golden equals what the reference model computes; `fixtures/INDEX.json` lists exactly the files that exist; the catalog agrees with the frozen terminal-workspace@v3 (attention states, integration levels, pane options), harness-state@v2 (twelve identities) and workspace-customization@v1 (the section `workspace.sidebar`); the keys of the snippet collide with no key of terminal-workspace@v3; requirements and journeys cite each other; the inventory has a disposition and a reason for every row and each blob identifier equals `git rev-parse origin/lts/v0:<path>`; the status of `SPEC.toml` agrees with the presence of `FREEZE.sha256`, and every fixture of `fixtures/snippet/refusal.json` behaves against tmux 3.5a as it says; `check-specs` reports no error under `spec/harness-sidebar/` (the 91 known errors are under other specifications).

### J-SB-02: State derivation and listing

- **Kind:** offline.
- **Covers:** SB-020, SB-021, SB-022, SB-023, SB-024, SB-025, SB-026.
- **Steps:** Run the helper with the test seam of its tmux (an executable that prints the listing of a case) for every case of `fixtures/listing/cases.json` and `fixtures/state/cases.json` with the clock of the case (`AIBOX_TEST_SB_NOW`), and ask `once --format json` for the resulting state.
- **Expected:** The parsed rows, the dropped-line counts and every state, reason, age and stale flag equal the goldens `fixtures/listing/cases.golden.json` and `fixtures/state/cases.golden.json`; a pane without a signal is `unknown` and never `idle`; a pane whose foreground command is a shell is `stopped` (`exited_with_error` after a recorded error) unless its signal is younger than 3 seconds or its recorded state is `working` or `question`, which a shell in the foreground never stops; `waiting_for_user` appears only for a recorded `question`; a listed pane never has the role `sidebar`.

### J-SB-03: Metric reliability and freshness

- **Kind:** offline.
- **Covers:** SB-030, SB-031, SB-032, SB-033, SB-035, SB-036, SB-037, SB-038, SB-077.
- **Steps:** For every case of `fixtures/metrics/cases.json` give the helper the record (as a file of the records directory under the test root), the pins (`verified` or `unverified`, or a pins entry with a status per metric and a verified `major.minor`) and the clock, and read the metric in `once --format json`.
- **Expected:** Every metric equals `fixtures/metrics/cases.golden.json`: availability, reason, value, age and stale flag; the boundaries hold (age 300 is fresh and 301 stale, 3600 stale and 3601 expired, 5 seconds ahead accepted and 6 rejected, a reset time equal to the clock has reset; 99.5 percent shows 99; a record of another minor version is `version_not_qualified`; one unverified metric does not unqualify the others; `usage` is `no_source` for every harness); a harness without a source, an unqualified source and a missing record are each `unavailable` with their own reason; no `unavailable` metric holds a value, a time or an age.

### J-SB-04: Ingest, records and secrets

- **Kind:** offline.
- **Covers:** SB-032, SB-040, SB-041, SB-042, SB-043, SB-044, SB-045, SB-046, SB-047, SB-048, SB-049, SB-095, SB-116, SB-124.
- **Steps:** For every case of `fixtures/ingest/cases.json` run `aibox-sidebar ingest --source claude-statusline` with the payload on standard input and `TMUX_PANE` and `TMUX` set as the case says, capturing standard output, standard error, the exit status, the records directory and the log; then run the account-merge cases and the cases that give the records of an earlier run (the same values keep the earlier `observedAt`, a changed value or version takes the new one); build the documents of the `text` and `pad` cases byte for byte as the case says; then run it with an oversized input, with input that never ends (also while another process holds the lock of the log, and with a log, a lock or a record that is a named pipe), with a leftover temporary file older than 3600 seconds, with an account record dated 6 seconds ahead of the clock and one dated 5 seconds ahead, with `HOME` unset, empty and relative (the current directory is a temporary directory that must stay empty), and with a payload that carries the canaries of `fixtures/secrets/canaries.json` in members, in the environment and in a provider file of the test home; scan everything produced for the canaries and for `transcript_path`, `session_id` and the working directory.
- **Expected:** The records equal `fixtures/ingest/cases.golden.json` and validate against `schemas/metrics-record.schema.json`; the exit status is 0 and standard output and standard error are empty in every case; the directory has mode 0700 and each record 0600; an older account record never replaces a newer one, but a record dated more than 5 seconds ahead of the clock is replaced and one dated at most 5 seconds ahead is kept; every case ends within 2 seconds, however many waits it combines; the leftover temporary file is removed by the retention pass and a younger one is not; with no usable `HOME` nothing is created, the output is empty and the exit status is 0; a `current_usage` of `null` or of zeros gives no context metric; `total_input_tokens`, `total_output_tokens`, `cost` and `spend_limit` map to nothing; a `resets_at` outside the window is ignored; a duplicate member, a fraction or exponent where an integer is required, `-0`, NaN, nesting deeper than 64 and a document over 1 MiB are refused as the goldens say; the oversized input and the input that never ends end within 2 seconds with the log reason `too_large` or `timeout` and no record; the log holds no payload member; no canary and none of the listed members is in any record, log, output or file; the provider file of the test home is unchanged.

### J-SB-05: Settings and layout resolution

- **Kind:** offline.
- **Covers:** SB-008, SB-029, SB-056, SB-060, SB-061, SB-062, SB-063, SB-124.
- **Steps:** Run `once --format json --config <definition>` for every case of `fixtures/settings/cases.json`, run `open` and `toggle` for a disabled and an enabled definition against a stub tmux, and resolve every case of `fixtures/layout/cases.json` through the stub (window size given by the listing); run `open` with `HOME` unset and relative.
- **Expected:** The effective settings, the clamp flag and the errors equal `fixtures/settings/cases.golden.json` (validated against `schemas/sidebar-settings.schema.json`); a disabled sidebar refuses `open` and `toggle` with `sidebar_disabled` (exit 3) and `open --auto` does nothing with exit 0; an invalid section is `definition_invalid`; the layout results equal `fixtures/layout/cases.golden.json`, including the refusal below 40 columns and 8 rows and the automatic collapse below 80 columns; without a usable `HOME` the command refuses with `invalid_input` (exit 3) and creates no file.

### J-SB-06: Snapshot and the once command

- **Kind:** offline.
- **Covers:** SB-004, SB-007, SB-021, SB-026, SB-027, SB-028, SB-029, SB-034, SB-052, SB-075, SB-076, SB-077, SB-090, SB-124.
- **Steps:** For every case of `fixtures/snapshot/cases.json` run `aibox-sidebar once --format json` (listing, records, pins and clock given through the seams) and `once --format text --width 40`; run it without the terminal marker; run it with an unknown option, with `--format xml`, with `--width abc` and `--width 3` (`fixtures/cli/triggers.json`) and with `HOME` unset.
- **Expected:** Every snapshot equals `fixtures/snapshot/cases.golden.json` and validates against `schemas/sidebar-snapshot.schema.json` with the member `setup`; host-only identities, unknown ids, sidebar panes and plain shells are not listed; a second pane of one harness is labelled with its ordinal and its account is shown once; the row cap is 24 with the rest counted; unknown rows are counted in `hiddenUnknown` where `showUnknown` is false; hostile text is cleaned; the run without the marker works and reports `terminalFeature` false; the unknown option, the format and the width that is no integer give exit 2 and the width outside 4 to 1000 gives exit 3 (`invalid_input`), each with the error object of `schemas/sidebar-error.schema.json`; without a usable `HOME` the command refuses with `invalid_input` and creates no file; the command writes no file.

### J-SB-07: Rendering

- **Kind:** offline.
- **Covers:** SB-028, SB-033, SB-034, SB-036, SB-050, SB-052, SB-080, SB-081, SB-082, SB-083, SB-084.
- **Steps:** Render every case of `fixtures/render/cases.json` with `once --format text --width N` and, for the colour cases, through the frame of `run` captured from a pseudo-terminal with `TERM` set; repeat the colour cases with `NO_COLOR=1` set only in the shell that runs `open` (not in the tmux server), with `NO_COLOR` empty and with `TERM=dumb`; draw the cases of `fixtures/redraw/cases.json` from a stopped collection.
- **Expected:** The lines equal `fixtures/render/cases.golden.json` and `fixtures/redraw/cases.golden.json` at the widths 1 to 3 (cut to the width, no colour), 4, 20, 30 and 60 and at the short heights (the header is always the first line, the overflow line counts what is hidden and the selected row is visible); the collapsed strip has the header `HS` or `HS!` and the stale mark `!` of a stale row; a stopped collection shows `stale` and the age of the last success in the header and recomputed ages; no line is wider than the pane in display columns (wide characters count 2); the escape sequences are only those of `render.sgr` and `render.frame`; with `NO_COLOR` set and not empty or `TERM` dumb or unset no escape sequence of colour is written, and the glyph and label of every state stay; an `unavailable` metric always shows the word and its reason; no control or format character of the input reaches the output.

### J-SB-08: Feature delivery (static)

- **Kind:** offline.
- **Covers:** SB-001, SB-003, SB-004, SB-005, SB-006, SB-007, SB-038, SB-106, SB-111.
- **Steps:** Statically check `features/src/workspace/sidebar/` (`devcontainer-feature.json`, `install.sh`, `pins.json`, `lib/`): the options, `installsAfter`, the installed paths, the marker, the metadata that must be absent; run the install in a test root for amd64 and arm64 with the draft pins file, with the verified example, with a malformed file, with a missing and an extra entry and with a changed package byte; build the release binary twice and with the tag `sbtest`; run the release binary with an `AIBOX_TEST_` name; list every path of the test root after the install (the framework record `var/lib/aibox-features/workspace/sidebar/version` is the only one below `var/lib`); validate `examples/customized` with the Feature and the key; run the terminal journeys on the changed example.
- **Expected:** The Feature declares only `version`, depends on nothing and installs after the runtime and the terminal Feature; the install writes exactly the listed paths and the marker valid against `schemas/feature-marker.schema.json`; an unverified entry installs and leaves the source unqualified; a malformed file, a missing or an extra entry and a changed byte fail the build with `AIBOX_FEATURE_VERIFICATION_FAILED` before any change; two builds give one SHA-256 per architecture; the release binary has none of the seams and refuses every `AIBOX_TEST_` name with `usage_error` except in `ingest`, which exits 0 and logs it; the root without the Feature holds none of the installed paths; without the terminal marker the subcommands refuse with `terminal_feature_missing` except `ingest`, `once` and `--version`; `examples/customized` validates and the terminal and theme journeys give their earlier outcomes.

### J-SB-09: No network, confinement and bounds

- **Kind:** offline.
- **Covers:** SB-002, SB-009, SB-010, SB-024, SB-032, SB-042, SB-044, SB-111, SB-116.
- **Steps:** Run `go list -deps ./cmd/aibox-sidebar` and a search of the sources for `os/exec`; run every subcommand of the helper (against the stub tmux) under `strace -f -e trace=network` and in a network namespace without an interface; take the SHA-256, mode and owner of every file of `files.neverWrites` and of the provider and credential paths of the test home before and after; run `once` and `ingest` with the canaries in the environment and the provider files; read the tmux trace of every run.
- **Expected:** None of `imports.forbiddenPackages` is a dependency and the only program started is the tmux executable; no `socket` call with `AF_INET` or `AF_INET6` is made and every command still succeeds in the empty network namespace; no file of `files.neverWrites` and no provider or credential file changed or was opened for reading (the trace of file opens); the tmux trace holds only `tmux.allowedCommands`; no canary is in any output; `once` finishes within 2 seconds.

### J-SB-10: Keys, snippet and collisions

- **Kind:** offline.
- **Covers:** SB-054, SB-055, SB-122.
- **Steps:** Compare `fixtures/snippet/sidebar.tmux.conf` with `keys.prefixTable`, `keys.hookCommand` and `tmux.hook`, and check that the only message in it is `keys.refusal.message`; compute the used key set from the fixtures `default`, `theme` and `plugin-owned` of terminal-workspace@v3, from its `tmux-default-bindings.json` and from the chooser key `L`, and check each bound key and each negative key of `fixtures/keys/cases.json` against it; compare the generation of terminal-workspace (its `keymap.json` and every file) with and without the Feature.
- **Expected:** The snippet binds exactly `S` and `e` in the table `prefix` and the hook `client-attached[91]`, sends no key and is read-only; neither key is in the used set and every negative key is; the hook index differs from `pane-died[90]`; the generation of terminal-workspace is byte-equal with and without the Feature.

### J-SB-11: Documentation

- **Kind:** offline.
- **Covers:** SB-027, SB-030, SB-048, SB-049, SB-063, SB-085, SB-091, SB-100, SB-101, SB-102, SB-121.
- **Steps:** Build the v1 site with `./scripts/build-docs.sh`; compare the pages of `docs.pages` with `fixtures/docs/required.json`; run every command that the pages show and that needs no tmux against the fixtures.
- **Expected:** The site builds without a broken link; the four pages exist, name `harness-sidebar@v2` and the Feature version and contain every required string on the named page; the pages say what is not delivered, list the premises with their status, state per harness the integration level, the signals and the metric source or its absence, say that a changed setting applies at the next open, say that v0 had no harness sidebar and that quota polling is not carried over; the shown commands behave as written.

### J-SB-12: Open, close and fold on the four layouts

- **Kind:** offline-tmux.
- **Covers:** SB-008, SB-050, SB-051, SB-055, SB-056, SB-057, SB-058, SB-078, SB-110, SB-123.
- **Steps:** For each layout `dev`, `ai`, `focus` and `cowork` start a session with `aibox-tmux session` (stub harness launchers) on a pseudo-terminal of 160x50 with the sidebar enabled; record the panes (ids, commands, sizes); run `aibox-sidebar open --window ID`, `fold`, `fold`, `close`, `toggle`, `toggle`, `open --auto` with the session option `hidden` and with it unset, and `open` twice, with `NO_COLOR` set only in the calling shell (once with the value `x;`); open it from a second session of the same server; end every other pane of a window, then of a window that is the last of its session, and set `remain-on-exit on` for one more run; run `select-layout` once in a window with the sidebar; repeat after `aibox-tmux switch-layout`.
- **Expected:** The sidebar pane is created at the left of every other pane of the window, over the full height, with the role `sidebar`, without taking focus (premise U2), once per window; `fold` gives a strip of 4 columns and back to the configured width; `close` removes the pane and a second `close` changes nothing; every other pane keeps its id, command and process, and the session shows no extra window; `toggle` opens and closes the window that `--window` names, also with two sessions on the server; the pane process sees `NO_COLOR`; `open --auto` opens in the window of the first harness pane; `select-layout` may move the pane (documented) and nothing re-places it; `open --auto` opens where the option is unset and does nothing where it is `hidden`; after the layout switch the pane is gone and `open` brings it back in the state of the option; the plans and window names equal those without the Feature; the process of the pane exits within 1 second of the close; the value `x;` of `NO_COLOR` reaches the pane process unchanged; the sidebar pane ends within 2 seconds of the end of the last other pane, also with `remain-on-exit on`, and the window and the session end with it (a dead pane of the user keeps the window and the sidebar).

### J-SB-13: Live state and session scoping

- **Kind:** offline-tmux.
- **Covers:** SB-020, SB-021, SB-022, SB-023, SB-052.
- **Steps:** In a session with three harness panes (claude twice, codex once; stub launchers that stay in the foreground) and a second session on the same server with its own harness pane, open the sidebar and send signals with `aibox-agent-signal` (`working`, `question` with a message, `done`, `error`, `idle`), end one stub so that its pane runs a shell after a `done` and one after an `error`, run a shell in the foreground of a pane that is `working`, kill one pane, set no `@aibox_role` on the panes, and watch the pane through `capture-pane`; advance the test clock beyond 600 seconds for a `working` pane; repeat the listing with `LC_ALL=C` and with no locale variable set and a message that holds a character outside ASCII.
- **Expected:** The sidebar lists exactly the harness panes of its own session and none of the other session; each signal appears within 2 seconds as its state with the age; a pane without a signal shows `unknown` and `no signal yet`; the ended stubs show `stopped` and `stopped (exited with error)` (premise U5), the pane that is `working` with a shell in the foreground does not, panes are found without `@aibox_role`, and the killed pane disappears; a `working` pane past 600 seconds shows `no signal <age>` with the stale mark and no other state does; the second pane of claude is labelled `claude 2`; a `question` shows its cleaned message; no state is shown that no signal, shell or dead pane supports; the rows and the message are the same in every locale.

### J-SB-14: Cadence, cost, hidden and event storm

- **Kind:** offline-tmux.
- **Covers:** SB-040, SB-058, SB-066, SB-067, SB-068, SB-069, SB-070.
- **Steps:** With the trace seam run the sidebar for 30 seconds with 12 harness panes; then send 100 signals per second and 100 ingests per second for 10 seconds; stop the sidebar process with `SIGSTOP` and type into a shell pane and a harness pane; kill the tmux server connection (an unreachable tmux) for 5 seconds; close the sidebar and observe for 3 seconds; measure the collection time and the resident memory of the process.
- **Expected:** There is at most one `list-panes` per second and no other tmux call per collection, at most 64 record reads of at most 4096 bytes and no other process; the 95th percentile of 30 collections is at most 50 ms and the memory at most 64 MiB; the signal and ingest storms do not raise the call rate of the sidebar and an ingest finishes within 2 seconds; the stopped sidebar does not block any other pane; the unreachable tmux gives `collection.ok` false, the word `stale` in the first line and the log event `sidebar.collection_failed`, and the next period recovers; after `close` no tmux call and no record read occurs for 3 seconds; opening and closing 50 times leaves no extra process or pane.

### J-SB-15: Narrow terminals and resize

- **Kind:** offline-tmux.
- **Covers:** SB-056, SB-059, SB-084.
- **Steps:** Open the sidebar in clients of 200, 100, 80, 79, 60, 40 and 39 columns and of 8 and 7 rows, in that order resize the client of one session between them, and fold at each size.
- **Expected:** The effective state and width equal `fixtures/layout/cases.golden.json` at every size; below 80 columns an expanded sidebar collapses by itself and expands again when the window is wide enough and its desired state is `expanded`; below 40 columns or 8 rows `open` refuses and creates no pane; the other panes keep at least 36 columns at 80 columns; no rendered line exceeds the pane width.

### J-SB-16: Keys and tmux commands in a live session

- **Kind:** offline-tmux.
- **Covers:** SB-001, SB-002, SB-010, SB-051, SB-053, SB-054, SB-055, SB-076, SB-078, SB-079, SB-082, SB-085, SB-122.
- **Steps:** Include the snippet from a `user.conf` of the test home, attach, list the keys of the table `prefix` before and after, press `prefix S`, `prefix e`, `prefix S`, then, with the sidebar not enabled, with the window below 40 columns and with `aibox-sidebar` absent from `PATH`, press `prefix S` and `prefix e` and attach a client, with a refusal text that holds `#(touch MARK)`, `#{pane_id}` and `#[bg=red]`, run `aibox-tmux reload`, press the keys in the pane (`j`, `k`, `Enter`, `c`, `r`, `?`, `x`, `q`) and other keys, attach a second client, and change the Feature version of the test root and attach again; read the trace of every tmux call and the log; compare the files of `files.neverWrites`.
- **Expected:** Only `S` and `e` are bound or changed in the table `prefix` and the keys of terminal-workspace are unchanged (premises U4, U8); the keys open, close and fold the sidebar; a refused or missing command shows `keys.refusal.message` once, no pane of the window is in a mode (`pane_in_mode` 0 for every pane), the harness pane keeps its output and its input, no marker file appears and the message log of tmux holds no text of the refusal; the hook opens the sidebar at the first attach and not again at the second client; the keys survive the reload and the Feature upgrade (the include path has no version); `Enter` selects the window and pane of the selected row and sends nothing to it; `c` folds, `q` closes, `r` collects at most once per second, `?` shows the key list for one period and any other key does nothing; the trace holds only `tmux.allowedCommands` and no `send-keys`; `once --format json` reports `snippetIncluded` and `keysBound` truthfully; the log holds the events of `logs.events` and no value of `logs.fieldsNeverHold`; no file of `files.neverWrites` changed; the sidebar process leaves the terminal modes as it found them.

### J-SB-17: Metrics end to end

- **Kind:** offline-tmux.
- **Covers:** SB-034, SB-043, SB-045, SB-047.
- **Steps:** In a session with two claude panes and one codex pane run `aibox-sidebar ingest --source claude-statusline` in each claude pane (real `TMUX` and `TMUX_PANE`) with payloads of `fixtures/ingest/cases.json`, with the verified example pins and with the draft pins; advance the clock past 300, 3600 and a reset time; delete a pane and wait for the retention.
- **Expected:** Each claude pane shows its own context and `usage unavailable (no_source)`; a status line run again with the same values does not reset the age; the account allowances are shown once for claude and `unavailable (no_source)` for codex; the later observation wins for the account; with the draft pins every metric shows `source_not_qualified`, and with a pins entry that verifies only `fiveHour` and `weekly` the context shows `source_not_qualified` and the allowances show values; the metrics turn `stale` after 300 seconds and `expired` after 3600 seconds, and the allowance turns `window_reset` at its reset time; a record of a deleted pane older than 3600 seconds is removed and no other file is; the server pid of the record equals `#{pid}` (premise U7).

### J-SB-18: Demo on Docker (host)

- **Kind:** host.
- **Covers:** SB-003, SB-044, SB-075, SB-106, SB-107, SB-110, SB-112, SB-116.
- **Steps:** On the disposable host start `examples/customized` (with the Feature `workspace/sidebar` selected and `workspace.sidebar.enabled` true) with `aibox up --project examples/customized --format json` and with the MCP tool `start_environment` for the same request; attach a terminal with tmux 3.5a, include the snippet, let the sidebar open, send signals from a harness stub, run `aibox-sidebar once --format json` and `aibox-sidebar ingest` with canaries in `docker exec`, remove the Feature in a second definition and rebuild; scan the container, the image layers and the outputs for the canaries; check for sockets with `strace`.
- **Expected:** The two `up` results are equal as environment-lifecycle@v2 says and equal to the results without the Feature; the sidebar opens on attach (premise U4), shows the signalled states, and `once --format json` shows fresh states and metrics that are `available` or explicitly `unavailable` with a reason; the second definition has none of the installed paths; no canary is anywhere and no network socket is opened; the evidence validates against `schemas/host-evidence.schema.json` and has `canaryFound` false.

### J-SB-19: Source qualification (host)

- **Kind:** host.
- **Covers:** SB-038, SB-112.
- **Steps:** With the pinned Claude Code on the disposable host and a status-line command that records, for each pointer of `sources.claude-statusline.units`, only whether it exists, its JSON type and booleans for the value-free relations of `sources.claude-statusline.relations` (a percentage from 0 to 100, a reset time within its window, the sum of the context members at most the window) and the version read as `/version` (at most 32 bytes of the pattern `x.y.z`), run one session of a few prompts with a disposable account that a human provides, and compare with the unit and meaning table of the provider documentation of the pinned version; repeat after a version change.
- **Expected:** The pointers, types, units and relations equal the table (premise U3) or the differences are recorded; the version is recorded; each metric is set `verified` or left `unverified` on its own (a disposable API-key account that has no `rate_limits` leaves `fiveHour` and `weekly` `unverified` and may still verify `context`); the entry holds the verified `major.minor` and a later patch release does not need a new check; where a pointer or relation fails the metric stays `source_not_qualified`; this journey is a human-run qualification step whose result is `pins.json` and its evidence and not a pass or fail gate of the phase (SB-112); the evidence holds names, types and versions and no value, no prompt and no account data.

### J-SB-20: Usability under load (host)

- **Kind:** host.
- **Covers:** SB-067, SB-069, SB-112.
- **Steps:** In the container of J-SB-18 run a harness stub that prints 100 000 lines, open the sidebar with 12 harness panes, stop the sidebar process, and type in a shell pane; measure the collection time and the memory of the sidebar; leave it running for 10 minutes.
- **Expected:** The shell and the stub stay usable with the sidebar stopped and running; the 95th percentile of the collection time is at most 50 ms and the memory at most 64 MiB; no growth of the memory over 10 minutes beyond 8 MiB; the evidence holds the integer measurements only.
