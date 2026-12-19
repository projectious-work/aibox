# Terminal workspace: acceptance journeys

Normative. `interfaces.json` prevails over this file. Journeys come in three kinds:

- **offline** journeys run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built `aibox` executable and helpers, the Go SDK client of the pinned module, fake `tmux`, `devcontainer` and harness executables, and the reference model `scripts/spec/terminal_workspace_reference.py`. They need no container engine and no network.
- **offline-tmux** journeys additionally need a real `tmux` of the version `targets.tmuxVersion` and a pseudo-terminal; they are offline in every other respect (Q13: tmux 3.5a must be added to the gate image; until then they run on a developer host and the gate lists them as skipped, and TW-202 says that a skipped journey does not accept the phase).
- **host** journeys run on a disposable `linux/amd64` Docker host with a real Ghostty and a real harness that a human starts, and write evidence that holds only booleans, counts, versions and fixed identifiers (`schemas/host-evidence.schema.json`). A human confirms that the host is disposable.

Test-only seams (a fake `/proc` root, an injected clock, a failing reload, a kill point, a marker root directory that replaces `/usr/local/share/aibox` so that the marker of the Feature `workspace/terminal` can be present in an unprivileged gate) exist only in binaries built with the tag `twtest`; the release binary has none (harness-state@v2 D23).

## Common setup

- `H` is a new temporary home with `XDG_CONFIG_HOME`, `XDG_STATE_HOME` and `HOME` set below it; no developer settings, credentials or network are used.
- `P` is a copy of `examples/customized` (or the definition of the case) in a new temporary directory. A CLI call is `aibox <command> --project P --format json --request-id <ID>`; an MCP call goes through the SDK client with the same values. `<ID>` is unique per call.
- Placeholders in fixtures (`<ROOT>`, `/ROOT`, `<ID>`) are replaced by the test; results are compared after replacing timestamps and operation IDs.

## Journeys

### J-TW-01: Contract coherence

- **Kind:** offline.
- **Covers:** TW-001, TW-005, TW-139.
- **Steps:** Run `uv run --script scripts/spec/validate-contracts.py` with the checks of this version registered and `python3 .standards/standards.py check-specs --base origin/main`.
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` `https://github.com/projectious-work/aibox/blob/main/spec/terminal-workspace/v3/schemas/<name>`; every fixture of `fixtures/INDEX.json` validates, every `invalid` fixture is rejected; the goldens equal what the reference model `scripts/spec/terminal_workspace_reference.py` computes; `v0Mapping.inventory` is complete and names disposition and reason; `attention.hookWiring` lists the events outside the harness-state merge; every requirement cites existing journeys and every journey is cited; `check-specs` reports no error under `spec/terminal-workspace/` (the 91 errors of environment-lifecycle@v2 and harness-state@v2 are upstream).

### J-TW-02: Layout plans

- **Kind:** offline.
- **Covers:** TW-030, TW-031, TW-033, TW-034, TW-036.
- **Steps:** Run `aibox-tmux plan --layout L --format json` for each case id of `fixtures/plan/cases.json` with the definition and the installed-Feature set of the case in a temporary home.
- **Expected:** The printed plan equals `expected` byte for byte after canonical JSON, validates against `schemas/session-plan.schema.json`, equals `plan.<layout>.json` of the generated generation, and the window, pane, split and focus order is the golden's.

### J-TW-03: Layout and session-name selection

- **Kind:** offline.
- **Covers:** TW-032, TW-033, TW-034, TW-035, TW-037.
- **Steps:** Evaluate the cases `default`, `override`, `order`, `requested-not-installed`, `continue` and the session-name cases of `fixtures/plan/cases.json`, with `--layout` and `layout` given and absent, and a drop-in layout script `~/.config/tmux/layouts/mine.sh` (owned, mode 0755) and one with mode 0777.
- **Expected:** The layout precedence is tmux.layout, workspace.layout, dev; the invocation-only layout leaves every file other than the new generation unchanged; session names equal the goldens; the user drop-in runs with the four output variables and the writable one is refused.

### J-TW-04: Generation, ownership and determinism

- **Kind:** offline.
- **Covers:** TW-008, TW-009, TW-010, TW-011, TW-012, TW-013, TW-015, TW-016, TW-017, TW-022.
- **Steps:** Run `aibox refresh` three times in a temporary home with a fake tmux (no server), plus the sequence A, B, A of intents, the starter creation (checked by file state only: no temporary file remains and an existing file is never replaced; no seam interrupts it), and `aibox-tmux session` (fake tmux, marker root seam) with an empty home, with `generated/current` present and after a change of `workspace.tmux.title.max-length`; the offline Feature checks: two builds of the four executables give one SHA-256 per executable and architecture, `pins.json` is valid against `schemas/pins.schema.json` (the draft fixture is, a verified entry with a null value is not) and the static checks of `install.sh` (reads the target first, verifies `SHA256SUMS`, declares no lifecycle hook, installs only the paths of `delivery.feature.installs`); compare file trees with checksums; pre-create `~/.config/tmux/tmux.conf` and `user.conf` in a second home; kill the process after staging in a third.
- **Expected:** One generation directory per distinct intent with the files of `files.generation` and a manifest valid against `schemas/generation-manifest.schema.json`; the second run changes nothing; the same input in two homes gives the same `generationId` and bytes; `current` is the only symbolic link; user files and every file outside `files.writes` are byte-equal; the starter is created only when absent and the include line is reported otherwise; the previous generation survives one change and older ones are removed; a stale staging directory and `.current-*` link are removed and never selected; a return to an earlier intent (A, B, A) selects the existing verified generation; a foreign directory, a symlinked generation and a directory whose name is not twelve hex digits are never deleted; a symlinked `~/.config/tmux` owned by the user is accepted and a symlinked `generated` is refused; `aibox-tmux session` runs exactly one refresh where `generated/current` is absent and none where it is present; a failing first refresh leaves the recovery entry and a tmux-defaults session; the two builds are byte-identical, the pins file validates and `install.sh` passes its static checks; the installed items equal the pins only in the host journey J-TW-25.

### J-TW-05: Effective options and status modes

- **Kind:** offline.
- **Covers:** TW-002, TW-018, TW-090, TW-091, TW-092, TW-093, TW-094, TW-095, TW-096, TW-166, TW-168.
- **Steps:** For each case of `fixtures/render/option-cases.json` render the generation and evaluate its tmux.conf with the option evaluator (a recorded `tmux -f` run in offline-tmux where tmux exists, the evaluator of the reference otherwise).
- **Expected:** The effective options equal `expected` for the modes extended, plain and disabled, every title, notification, separator, refresh, label and element case; disabled title and header leave `set-titles off` and an empty title string; the append hook `pane-died[90]` is present only where title or notifications are enabled; no colour literal exists without `palette.conf`; the width thresholds are present.

### J-TW-06: Configuration refusals

- **Kind:** offline.
- **Covers:** TW-002, TW-111, TW-162.
- **Steps:** Run `aibox refresh` on each value of `fixtures/title/invalid-formats.json` and `invalid-values.json` and on a `layout` list with an unknown segment, a duplicate segment, an empty label and an interval of 0 and 3601.
- **Expected:** Each is refused with `invalid_input`, the offending path and the valid names where a list applies, before any change: no generation, no record, no file differs.

### J-TW-07: Keymap

- **Kind:** offline.
- **Covers:** TW-057, TW-070, TW-071, TW-072, TW-073, TW-074, TW-075, TW-282.
- **Steps:** Render `default.json` and each case of `fixtures/keymap/variants.json`; read `tmux/keymap.json` and the tmux.conf; run `aibox-tmux keys --format json` and `text`.
- **Expected:** The bindings equal the goldens; the prefix and the unbind of `C-b` are as configured; the chooser exists in the menu and table styles with and without confirm and not when disabled; no theme chooser; `d` splits the pane downward and no key detaches (the journeys detach with `tmux detach-client`); `R`, `?`, `o`, `q`, `g` and `s` run the commands of TW-075; the help lists every binding with its note and states that the theme chooser is delivered with themes; the plugin bindings of TW-071 are present and no `C-j` root binding exists.

### J-TW-08: Status layout

- **Kind:** offline.
- **Covers:** TW-094, TW-095, TW-096, TW-110, TW-115, TW-119.
- **Steps:** Resolve every case of `fixtures/status/layout-cases.json` and read the `@powerkit_plugins` lines for each line of the rendered configuration.
- **Expected:** The four segment lists equal `expected`; processkit gating, toggles, provider segments and explicit lists behave as the cases; an unknown or duplicate name is refused (J-TW-06).

### J-TW-09: Collectors, plugin JSON and providers

- **Kind:** offline.
- **Covers:** TW-112, TW-113, TW-114, TW-116, TW-117, TW-118, TW-119.
- **Steps:** Run `aibox-status --plugin-json` for each collector against a fake `/proc` and cgroup tree (a directory given by the test seam of the build tag `twtest`, absent from release binaries) with normal, missing, huge and hostile files (control characters, `#(`, 100 KiB lines, 5000 processes); start a local HTTP fake for provider status and the quota variable.
- **Expected:** Each output is one JSON object with `pluginJson` members; unreadable inputs give `unavailable`, never `0`; limits of TW-114 and TW-118 hold; with every segment of `status.networkSegments` off (the default) no connection is opened (the fake sees none) and with each switched on exactly its documented connection is opened; on, one poll per TTL and `unknown` for a failed poll; the credential value never appears in any output, file or log.

### J-TW-10: Attention lifecycle

- **Kind:** offline.
- **Covers:** TW-130, TW-131, TW-132, TW-133, TW-134, TW-135, TW-136, TW-140, TW-141, TW-163, TW-167, TW-300, TW-301.
- **Steps:** Replay each case of `fixtures/attention/cases.json` through `aibox-agent-signal` against a fake tmux that records options (`fixtures/attention/` steps), with an injected clock; then replay the cases for clear, done-TTL, watch-codex-question and a malformed state. Replay each case of `fixtures/attention/hook-input-cases.json` the same way: for each step run `aibox-agent-signal STATE --harness HARNESS --hook-input` with `stdin` as its standard input, byte for byte.
- **Expected:** Window and pane options and notifications equal `expected` after each step: ranks, `unknown` rather than `idle`, done TTL, transition-only notification, bounds and control-character stripping, repository and branch derivation; the case `codex-partial-no-stop` leaves the window `working` after a prompt with no `Stop`; an unknown state exits 2 and an unset `TMUX` exits 0 with no change. For the hook-input cases every step exits 0, the pane option `_state` equals `expected.state`, `_background` is `1` or unset as `expected.background` says, a step with `expected.stored` false changes no pane or window option, and a done timer is scheduled only where `expected.state` is `done` and the step is stored; no option, log line or notification holds the canary `CANARY-TASK` of the inputs.

### J-TW-11: Hook wiring and integration levels

- **Kind:** offline.
- **Covers:** TW-056, TW-132, TW-137, TW-138, TW-139, TW-141.
- **Steps:** Validate `fixtures/managed/aibox-attention.entries.json` against the harness-state@v2 managed-entries schema; run `aibox-harness merge --source` for the supported events in a fake home; run a pane lifecycle (a fake harness that exits 0, 1 and is missing).
- **Expected:** The document validates and has one command per listed event; the merge of the installed document applies the supported events per harness and reports the unsupported ones (the map of `attention.hookWiring`, equal to the computed difference from harness-state@v2) as skipped, and each written command runs harmlessly where `aibox-agent-signal` is absent; `refresh` never merges; a pane signals `unknown` first and `done` or `error` at its end.

### J-TW-12: Title rendering

- **Kind:** offline.
- **Covers:** TW-136, TW-161, TW-163, TW-164.
- **Steps:** Evaluate each case of `fixtures/title/cases.json`: build `set-titles-string` and run `aibox-tmux title --preview` with the case values.
- **Expected:** `expression` equals the golden string, the preview equals `expected`, the default title has the stable prefix and no path, task, message or token, and the path and content placeholders appear only when written in the format.

### J-TW-13: Session entry and resume

- **Kind:** offline-tmux.
- **Covers:** TW-007, TW-009, TW-021, TW-023, TW-036, TW-037, TW-050, TW-051, TW-052, TW-053, TW-056, TW-071, TW-202.
- **Steps:** With a real tmux server on a private socket in a pseudo-terminal, run `aibox-tmux session` for each layout in a temporary home with fake harness binaries and with and without lazygit; detach and run it again; run it with a user drop-in; run `aibox attach` (fake) with tmux absent; in a pseudo-terminal run a login shell that sources `/etc/profile.d/aibox-tmux.sh` (a copy of the installed file) with `AIBOX_TMUX_AUTOSTART` unset, with it set to `0`, with `TMUX` set, with standard input not a terminal, and a non-login `bash` as `aibox attach` runs it; run with `aibox-harness` absent; compare `list-keys` for `R`, the prefix letter and the keys of `fixtures/keymap/plugin-owned.json`.
- **Expected:** Windows, panes, names, directories and focus equal the plan; the second run attaches without changing anything; panes end in `bash`; the Yazi pane waits for a client; the prefix and status are active on first attach; the recovery entry works without tmux or a generation; the login shell with the variable unset, outside tmux and on a terminal runs `aibox-tmux session` by `exec`, and in every other case the shell stays untouched and prints nothing; a failing session start leaves the user's shell with `AIBOX_TMUX_AUTOSTART=0`; without `aibox-harness` the harness panes are shells with one notice; `R` and the prefix letter are the aibox bindings. Each pane has the pane option `@aibox_role` equal to the role of the plan (TW-051).

### J-TW-14: Live title and notification

- **Kind:** offline-tmux.
- **Covers:** TW-054, TW-133, TW-134, TW-160, TW-161, TW-165, TW-167, TW-168, TW-202.
- **Steps:** In a pseudo-terminal that records the bytes written to it, run a session and signal each state from a pane; quit with the `q` binding and with a killed client; set the notification protocols; add canary values with `#(`, `#{`, back tick, escape and line break; with no tty.
- **Expected:** The recorded title sequences are `set-titles` output only plus the push at start and the empty title and pop at end; titles follow the state with the stable prefix; notifications occur once per enabled transition; canaries are literal or stripped and nothing runs; a missing tty gives no error and no change of the title.

### J-TW-15: Live reload and layout switch

- **Kind:** offline-tmux.
- **Covers:** TW-055, TW-075, TW-093, TW-194, TW-195, TW-196, TW-201, TW-202.
- **Steps:** In a running session with three panes executing `sleep 600`, run `aibox refresh` with a changed header mode, prefix, title and status refresh; with a changed layout; with a candidate configuration that tmux rejects; from generation A to B with the layout chooser and the title turned off (compare the commands sent with `fixtures/render/reload-cases.json` and `list-keys`, `show-options -g` and `show-hooks -g` with those of a server started from B); with a reload that fails after the switch (a test seam of the build tag `twtest`); turn off, one at a time, the layout chooser, the title, the notifications and the extended mode, change the prefix, and turn each back on; run `aibox-tmux switch-layout` with confirm and No, and Yes; with the status mode `extended`, resize the pseudo-terminal client to 59, 99 and 120 columns and read `#{E:status-format[0]}` and `#{E:status-format[1]}` with `display-message -p -c <client>`.
- **Expected:** The panes keep their process IDs on a live reload; after every step `show-options -g`, `list-keys` and `show-hooks -g` of the aibox-owned state equal those of a server started from the new generation (the fresh-render golden), with nothing of the old generation left; a candidate that tmux rejects in the private validation server runs no plugin code; the new options are in effect; a rejected candidate fails with `invalid_input` and changes nothing; a failed reload restores the previous generation and reports `reload_failed` or `partial` truthfully; `sessionRestartRequired` is true exactly for the items of TW-194; switch-layout with No changes nothing and with Yes yields the new windows with the session and server running; at 59 columns the second row is empty and the first row has no right part, at 99 columns the first row has no right part and the second row holds only its left list, and at 120 columns both rows hold both lists (TW-093).

### J-TW-16: Refresh operation

- **Kind:** offline.
- **Covers:** TW-006, TW-014, TW-015, TW-016, TW-019, TW-020, TW-032, TW-190, TW-191, TW-192, TW-193, TW-194, TW-195, TW-198, TW-199, TW-200, TW-222, TW-229, TW-271, TW-273, TW-292.
- **Steps:** Run `refresh` through the CLI and the MCP tool (the SDK client) for the cases of `fixtures/results/refresh-*.json`: succeeded, no change, replay, inactive integration, scope all, input changed, not-owned symbolic link, busy (a held lock), request ID reused, tmux absent, `--layout`, outside a container (marker absent) and a plugin at another version than its pin.
- **Expected:** Each result equals the fixture after normalization and validates against `schemas/local-operation-result.schema.json`; a refusal leaves every file unchanged and no record; CLI and MCP results and records are equal as TW-200 states; the refusals outside a container and at a pin conflict change nothing; exit codes are those of operation-core; the result is the only standard output.

### J-TW-17: Crash recovery and rollback

- **Kind:** offline.
- **Covers:** TW-013, TW-017, TW-192, TW-196, TW-197, TW-198, TW-201, TW-226, TW-232.
- **Steps:** Terminate `refresh` (SIGKILL) after each step of `record.steps` through the build-tag seam, then run `refresh` again and `operation status`; repeat with a tmux that fails reload and with a restore that fails; leave a record in `validated`, one in `authorized`, one in `executing` after the reload was confirmed and one in `executing` with an unknown effect.
- **Expected:** After each kill the record is in the last confirmed state; the next refresh reconciles first and records it, never resumes blindly; a failed reload restores the pointer; a failed restore is `partial` with effect lists; no generation is half-selected; `validated` becomes `failed`, `authorized` becomes `inspected` then `failed`, `executing` becomes `succeeded` where `current` selects the recorded generation and the reload is confirmed, `partial` where an effect is unknown and `failed` where nothing was selected (`record.outcomes.reconciled`).

### J-TW-18: Local record store

- **Kind:** offline.
- **Covers:** TW-220, TW-221, TW-222, TW-228, TW-229, TW-230, TW-232, TW-233.
- **Steps:** Run `refresh` and the read operations; read `${XDG_STATE_HOME}/aibox/local-operations`; run the retention case `fixtures/store/retention-case.json` with an injected clock; make the directory unwritable, a symbolic link, and a file 2 MiB; present request ID reuse, also for an ID that exists only in a tombstone (`fixtures/results/refresh-request-id-reused-tombstone.json`); run the second case of the retention fixture (105 eligible records, an eligible tombstone and a stray file).
- **Expected:** Only `refresh` writes records, in a 0700 directory with 0600 files, valid against `schemas/local-operation-record.schema.json`; `fixtures/store/invalid/` are rejected; each outcome produces the states and steps of `record.outcomes`; retention keeps non-terminal and partial records, replaces terminal ones at 30 days (by `updatedAt`) with a tombstone valid against `schemas/local-tombstone.schema.json` and drops tombstones at 180 days (by `deletedAt`) exactly as the case states, oldest first, only at the start of a refresh under the store lock, at most 100 deletions, never a stray file; each case of the fixture gives its `expectedDeleted`, `expectedTombstones` and `remaining`, the second case deletes exactly the 100 oldest files; an unusable store refuses before any change.

### J-TW-19: Local inspect_operation

- **Kind:** offline.
- **Covers:** TW-220, TW-223, TW-224, TW-225, TW-226, TW-227, TW-230, TW-273.
- **Steps:** Create records with `refresh` (succeeded, no change, partial, executing with a free and a held lock); run `aibox operation status ID --context local` and the MCP tool; query an ID of another project root, an absent ID, and an ID that exists only in the operator store (a record placed there by the test); query with the operator context.
- **Expected:** Results equal `fixtures/results/inspect-operation-*.json`; the effects are verbatim, `nextAction` follows TW-227; the same result for an absent ID and for another root; no cross-store read in either direction; no file, record or tmux state changes; with an unreadable store the code is `operation_record_unavailable`.

### J-TW-20: Registry and parity

- **Kind:** offline.
- **Covers:** TW-001, TW-003, TW-004, TW-007, TW-190, TW-199, TW-200, TW-224, TW-231, TW-251, TW-272, TW-283.
- **Steps:** Start `mcp serve --context local`, `knowledge` and `operator`; list tools and resources; call the tools; run the CLI and MCP of the same requests and compare; run the build checks of A1 to A5 of operator-interface; execute the helpers under strace-like tracing (the test seam records process and network calls).
- **Expected:** The local registry equals `fixtures/registry/local.json` of operator-interface@v3; the other contexts are unchanged and `refresh_workspace` is in none of them; no request member accepts a theme, mode, policy or store; results are equal as TW-200; the helpers make no network, host, runtime or MCP call and no write outside `files.writes`; no container is started or stopped.

### J-TW-21: Session log source

- **Kind:** offline.
- **Covers:** TW-250, TW-251, TW-273.
- **Steps:** Run the helpers to produce `session.log`; rotate it by size; run `read_logs` and `aibox logs --context local --source session` with tail, since and bounds; with a missing file; with source session in the operator context; with canary log content.
- **Expected:** Events validate against the log-event schema and carry no message, task, prompt or credential; the result equals `fixtures/results/read-logs-session.json` in shape; truncation members follow operator-interface; a missing file is `source_unavailable`; the operator context refuses; untrusted is true and control characters are absent.

### J-TW-22: Hostile input

- **Kind:** offline.
- **Covers:** TW-003, TW-004, TW-014, TW-117, TW-118, TW-135, TW-165, TW-250, TW-270, TW-271, TW-272.
- **Steps:** Pass hostile values to every helper and to refresh: a harness named `$(touch X)`, a task with a line break and `#(touch Y)`, a message with ESC, a layout name `../../x`, a symbolic link at `generated/current` pointing outside, a status URL with credentials, a 5 MiB hook payload, a slow child.
- **Expected:** No file X or Y appears; no value is run, expanded or used as a path; the symbolic link is refused with `target_not_owned`; credentials are not logged or stored; oversize input is refused or truncated with a stated outcome and within the child limit.

### J-TW-23: Documentation

- **Kind:** offline.
- **Covers:** TW-023, TW-137, TW-164, TW-274, TW-302.
- **Steps:** Build the documentation with Hugo in the gate image; check the pages and sections of `docs.pages`, run each `docs.examples` command, and compare each `docs.responseExamples` block with its fixture.
- **Expected:** Pages and sections exist; each example runs as written; each response block equals its fixture; the pages state live, new-session and rebuild effects per setting, the integration level of each harness, what the optional placeholders show, and the terminals that disable title changes; the attention page makes each statement of TW-302; no uniform coverage claim.

### J-TW-24: Ghostty and generic terminal titles (host)

- **Kind:** host.
- **Covers:** TW-054, TW-160, TW-166, TW-275, TW-276.
- **Steps:** A human starts Ghostty and a generic xterm-compatible terminal on a disposable host; start a session in each; drive a harness (or a stub) through `working`, `question`, `done`; enable `osc-9`; quit; write evidence.
- **Expected:** The tab or window title follows the state with a stable prefix and no path or token, is restored on exit, the notification appears where supported and nothing breaks where not; the evidence validates against `schemas/host-evidence.schema.json` and holds only booleans, counts, versions and fixed identifiers; its `host.tmuxVersion` is the version of the container's tmux, also for the checks that run outside the container, and a check that was skipped or needs a person is recorded as failed.

### J-TW-25: Workspace demo and Feature conformance on Docker (host)

- **Kind:** host.
- **Covers:** TW-008, TW-018, TW-020, TW-021, TW-022, TW-057, TW-093, TW-275, TW-277, TW-291.
- **Steps:** On a disposable linux/amd64 Docker host with the isolation of harness-state@v2 `hostIsolation`: (a) publish the Features, including `workspace/terminal` and `workspace/runtime`, to the test registry with `scripts/v1-05-features.sh publish` (extended for this Feature), copy `examples/customized` with the test registry prefix, run `devcontainer build` and `up`, and `exec`: `tmux -V`, `dpkg-query -W -f='${Version}' tmux`, `yazi --version`, `lnav -V`, `aibox --version` and each helper's `--version`, the `.aibox-pin` of each plugin, the marker `feature.json`, `stat` and `sha256sum` of each executable, `ls` of `/etc/profile.d/aibox-tmux.sh`, and a listing of every file the Feature added compared with `delivery.feature.installs` and `notInstalled`; (b) set the Feature option `version` to `0.0.1` and build; (c) build without selecting the Feature and `exec` the same commands; (d) corrupt one checksum of `pins.json` in a copy of the package (and in a second build one entry marked unverified) and build; (e) start `examples/customized` in each of the four layouts through a login shell (the profile entry) and through `aibox-tmux session`; open a narrow terminal and a `TERM=xterm` terminal; run `refresh` with a changed header mode, title and prefix, and with a changed layout; run `aibox attach` and confirm that it opens a plain `bash`; write evidence.
- **Expected:** (a) each pinned value equals the marker and the observed value, the files, as the difference from the image of case (c), are exactly those of `delivery.feature.installs`, no `tpm`, `tmux-resurrect` or `tmux-continuum`; (b) the build fails with `AIBOX_FEATURE_UNSUPPORTED_VERSION` and no image with the run tag exists; (c) none of the files that the Feature alone owns exists (the four executables, yazi, lnav, `/etc/profile.d/aibox-tmux.sh`, the marker and the asset root; the example installs its own tmux, so `tmux` and `/etc/tmux.conf` are not compared) and `aibox-harness` and `attach` still work; (d) both builds fail with `AIBOX_FEATURE_VERIFICATION_FAILED` before any change; (e) every layout, the keymap and each header mode work; the narrow (50 columns) and low-colour (`TERM=xterm`) terminals stay legible, the second row and the right sections going at 59 and 99 columns by `#{client_width}` (TW-093); the refresh changes the header, title and prefix without killing a pane, a layout change gives `sessionRestartRequired` true and kills no pane, and `aibox-tmux switch-layout` with consent switches the layout; a login shell enters the session, `AIBOX_TMUX_AUTOSTART=0` does not, and `aibox attach` starts no tmux; the evidence validates.

### J-TW-26: Native harness attention (host)

- **Kind:** host.
- **Covers:** TW-275, TW-278, TW-300, TW-301.
- **Steps:** With a real Claude harness (and Codex or Gemini where logged in) started by a human on the host of J-TW-25 with the managed hooks merged, run a prompt that asks a question and one that finishes. With Claude also run a prompt that starts `sleep 90` as a background shell and ends its turn, and send nothing until the shell has ended and Claude has answered; then the same with a background subagent that runs `sleep 20`.
- **Expected:** The window state follows the native events from `working` through `question` to `done`; in the two background runs the state is `working` from the end of the first turn until Claude has answered the end of the task, also after the idle reminder at about 60 seconds, and then `done` (results `backgroundShellWorking`, `backgroundSubagentWorking`, `idleReminderIgnored` and `doneAfterBackground`); evidence records per harness which events arrived as booleans; a harness without hooks stays `unknown` or follows its pane lifecycle.

### J-TW-27: The theme part of the generation (version 2)

- **Kind:** offline.
- **Covers:** TW-008, TW-010, TW-012, TW-072, TW-074, TW-194, TW-199, TW-280, TW-281, TW-282, TW-283.
- **Steps:** With the test seam markers of both Features (build tag `twtest`), run `aibox refresh` (scope `tmux`, then `all`, CLI and MCP) for every case of `fixtures/refresh/theme-cases.json`, with definitions whose `features` keys are the rows of `fixtures/refresh/theme-feature-match.json`; run `aibox-tmux session` under the seam with `COLORFGBG`, `NO_COLOR` and `TERM` set, read `terminal-signals.json`, then run the CLI and the MCP refresh from processes whose own environment differs; set a `theme_switch` prefix key that collides with a binding (`fixtures/keymap/theme-collisions.json`); compare with `fixtures/results/refresh-theme-*.json`; run `aibox-tmux keys`.
- **Expected:** The theme part (`files.themePart`) is in the generation and its manifest exactly where TW-281 says it applies, and a generation without it is byte-equal to the golden of this version without the part (the option cases and the manifest of a plain generation); `rebuildRequired`, the warning `theme_deferred` and the files of every case equal the fixture, and the refusal of an incompatible or absent marker changes no theme file and does not fail; CLI and MCP results are equal although their environments differ, because both read only the recorded signals file; the recorded file validates against `schemas/terminal-signals.schema.json` and equals the fixtures for the given inputs; a colliding key is refused with `invalid_input` naming the binding, a free key gives the row of `fixtures/keymap/theme.json`, which `aibox-tmux keys` lists; a second identical refresh is `no_change`.

### J-TW-28: Palette load order, reload and reset (version 2)

- **Kind:** offline-tmux.
- **Covers:** TW-018, TW-075, TW-201, TW-280.
- **Steps:** Start a private tmux 3.5a server with `-f /dev/null`, source a generation that has `tmux/palette.conf` with the pinned PowerKit and read `#{E:status-format[0]}`, `show-options -g` and `list-keys -T prefix`; check the order of the include line against the first `run-shell` that loads a plugin (`fixtures/render/palette-include.json`); reload from the generation with a palette to one without it (`fixtures/render/reload-theme-cases.json`) and compare with a server started from the second; open the log popup command with and without the theme part.
- **Expected:** `palette.conf` loads in the fresh server without error and PowerKit shows the palette colours of the case at its first start (premises U3 and U5 of the theme specification hold, or the failing premise is recorded); after the reload no option, environment variable or binding of the palette remains and the options of the user are untouched; the commands equal the golden; the log popup uses `lnav -I` of the theme part only where it is rendered.

### J-TW-29: The preview part and the Yazi configuration home (version 2)

- **Kind:** offline.
- **Covers:** TW-010, TW-020, TW-021, TW-194, TW-199, TW-290, TW-291, TW-292.
- **Steps:** (1) With the test seam markers of the terminal Feature and of a Feature `workspace/preview` (build tag `twtest`, the roots `AIBOX_TEST_TW_MARKER_ROOT` and `AIBOX_TEST_TW_PREVIEW_MARKER_ROOT`; the preview marker has `featureVersion`, `assetRoot`, `yaziPin` and `items`, and `<assetRoot>SHA256SUMS` lists the files below `<assetRoot>yazi/`), run `aibox refresh` (scope `tmux`, then `all`, CLI and MCP) for every case of `fixtures/refresh/preview-cases.json`, with and without the theme part, and read the generation, its manifest (`fixtures/render/manifest-preview.example.json` shows the shape) and the result (`fixtures/results/refresh-preview-succeeded.json`, `refresh-preview-skipped.json`); (2) alter one asset byte, replace one by a symbolic link, add a file over 1 MiB, add 257 files, give the marker an `assetRoot` of another version, then the marker's `yaziPin` (also to null), then remove the marker (silent skip), and refresh again; (3) refresh with a definition that selects `workspace/preview` and no marker (`rebuildRequired` true, no warning, `fixtures/results/refresh-preview-rebuild-required.json`); (3b) run refresh with a symbolic link at `~/.config/yazi` and read that no file below `~/.config/yazi` was written; (4) source `/etc/profile.d/aibox-tmux.sh` in an interactive shell for every case of `fixtures/refresh/yazi-config-home-cases.json` (native directory, link to a directory, a regular file, no generation, a generation without `yazi/`, a theme part only, a preview part only, both) and read `YAZI_CONFIG_HOME`, and source `theme/env.sh` to read that it neither sets nor unsets the variable; (5) refresh a preview change with a running fake tmux server and read the flags; (6) read `aibox --version`, the `yaziPin` comparison and the `files.generation` list.
- **Expected:** The preview part is in the generation and its manifest exactly where TW-290 says it applies, byte-identical to the Feature's assets, and a generation without any part is byte-equal to the golden of this version without the part (the option cases and the manifest of a plain generation) (TW-010); an altered asset, a symbolic link, an oversized or a too numerous set, a mismatched `assetRoot`, a wrong or null Yazi pin and a collision with `yazi/theme.toml` skip the part with the single warning `preview_part_skipped` and the reason in the human output and the log, the tmux part still succeeds, `rebuildRequired` is false, and an absent marker skips it silently without a warning and sets `rebuildRequired` only where the definition selects `workspace/preview` (TW-292, TW-199, TW-020); CLI and MCP results are equal; nothing is written below `~/.config/yazi` (TW-290); `YAZI_CONFIG_HOME` equals the golden of each case and is exported by the hook alone (TW-291, TW-021); `sessionRestartRequired` is false for a preview change and the human output names the restart of Yazi (TW-194); a second identical refresh is `no_change`.
