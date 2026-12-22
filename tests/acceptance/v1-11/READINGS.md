# Readings of the V1-11 acceptance suite

The suite is written from the frozen contracts `docs/specs/terminal-workspace/v1/` (tag `spec/terminal-workspace/v1`) and
`docs/specs/operator-interface/v2/` (tag `spec/operator-interface/v2`) alone. Where the text leaves a choice, the suite
makes one reading, names it here and keeps it in one place in the code. Where a requirement and a fixture disagree,
the requirement wins and the entry says so. A SPEC DEFECT is a gap or a conflict of the contract that the owner of
the spec should close; the suite follows the reading below until then.

## Spec defects

- **TS-1 The test seams are not named.** `journeys.md` names a fake `/proc` root, an injected clock, a failing reload,
  a failing restore, a kill point, a marker root and a call trace, built with the tag `twtest`, but
  `interfaces.json` `delivery.feature.marker.testSeam` says only "a directory given by the test" and no document gives
  a name or a way to pass them. Reading R-SEAMS: environment variables `AIBOX_TEST_TW_MARKER_ROOT`, `_PROC_ROOT`,
  `_NOW`, `_FAIL_RELOAD`, `_FAIL_RESTORE`, `_KILL_AFTER` and `_TRACE`, as the V1-09 suite does for `aibox_testseams`;
  all names are in `tw11/seams.py`. The trace format is also open; the suite assumes one JSON object per line and
  only searches it for runtime or network words.
- **TS-2 How a definition "selects" processkit is not stated.** TW-141 and the status segments depend on the
  processkit Feature, but the contract gives no Feature identifier or option. Reading: the Feature reference
  `ghcr.io/projectious-work/aibox-features/workspace/processkit:1` (constant `PROCESSKIT_FEATURE` in `tw11/j_render.py`).
- **TS-3 `refresh-theme-scope-refused.json` conflicts with TW-199.** The fixture shows a refusal result, while TW-199
  makes `--scope theme` a usage error (exit 2) and the MCP schema accepts only `tmux` and `all`. The requirement wins:
  CLI exit 2, MCP protocol error -32602.
- **TS-4 The marker file name in `refresh-outside-container.json`** differs from TW-019
  (`/usr/local/share/aibox/terminal/feature.json`). The requirement wins; the suite checks that the message names
  `feature.json`.
- **TS-5 `inspect-operation-succeeded.json`** has `lastConfirmedStep` "inspected" and a tmux effect, which a record
  made by `refresh` without a server cannot have. The suite compares the fixture except `data.lastConfirmedStep`,
  `completedEffects`, `unknownEffects` and `operationId`.
- **TS-6 `refresh-succeeded.json`** shows `sessionRestartRequired` true, but TW-194 and TW-006 make it false without
  a running server and for a change that a live reload applies; and `changedFiles` lists two paths with a placeholder
  generation ID. The requirement wins; `changedFiles` is compared as sorted, relative, and containing the fixture paths
  (R-RESULT).
- **TS-7 The refresh lock is under-specified.** The key is sha256(root NUL config NUL "local"), but the canonical form of
  the config path and the lock kind (`flock` or POSIX) are not stated. The suite computes the key from the real paths
  and holds the lock with both kinds at once.
- **TS-8 The marker `items` content is not stated**, so `Home.write_marker` writes the items the pin and version checks
  of TW-020 need and nothing else.
- **TS-9 There is no seam for a crash of a starter between the temporary write and the rename**, so TW-016 atomicity of
  the starter is checked by file state only.
- **TS-10 TW-114 ("writes nothing") conflicts with the cache of TW-116 and TW-117.** The suite allows files below the
  cache directory named in the cache requirements and nothing else.
- **TS-11 TW-004 forbids environment overrides while the seams are environment variables.** Accepted by the build tag:
  `--aibox-release` runs a release build with every seam set and expects no effect.
- **TS-12 The "response record" of a Codex transcript** (TW-139 question watch) has no stated format. The suite
  writes the `aibox-harness` form of harness-state@v2 fixtures where one exists and otherwise checks only the
  transitions that the fixture `attention/` cases give.
- **TS-13 "families" versus processes in `aibox_ai`** (TW-112) is ambiguous: the suite counts one entry per
  distinct harness and accepts either reading in the fixtures it has.
- **TS-14 The profile script location.** TW-021 names `/etc/profile.d/aibox-tmux.sh` as installed by the Feature,
  but the contract does not say where the source file lives. The suite looks for a file `aibox-tmux.sh` below
  `features/` and fails with "missing input" if there is none.
- **TS-15 The reconciliation of a record in `authorized`.** `journeys.md` J-TW-17 says it "becomes `inspected` then
  `failed`", but `record.outcomes.reconciled` and the record schema have no `inspected` state. The suite checks the end
  state `failed` only (R-RECON).
- **TS-16 Fixture store version checks and `schema-list.json`** (found by the V1-09 migration): see
  `tests/acceptance/v1-09/READINGS.md`.

## Readings

- **R-SANDBOX** Every journey runs in its own temporary home: `HOME`, `XDG_CONFIG_HOME` below it, a `PATH` of two
  directories (wrappers and fakes, and symlinks to a short list of system tools), the project in a sibling directory,
  and the marker root under the sandbox. Wrappers record `calls.jsonl` and exec the product.
- **R-FAKES** The stateful fake `tmux` (with the format evaluator `tw11/tmuxfmt.py`), `devcontainer`, `dpkg-query`,
  `yazi`, `lnav` and harness doubles are the "defined fakes" of the task; the offline-tmux journeys use the real tmux.
- **R-TMUX** The offline-tmux journeys need `tmux -V` to print exactly `tmux 3.5a` (`targets.tmuxVersion`). A missing
  or different tmux fails the journey with "missing input: tmux 3.5a ..." and never passes or skips (TW-202).
- **R-RESULT** Results are compared with the fixtures after normalisation: project path to `/ROOT`, request ID to
  `<ID>`, generation IDs to `<GEN>`, digests to `<DIGEST>`, `error.message` ignored (free text), `schemaVersion`
  ignored, `changedFiles` as in TS-6.
- **R-EXIT** Exit codes follow operation-core OPC-020 to OPC-026 (0, 2, 3, 4, 5, 6, 124, 130), derived from the result.
- **R-RECON** After `SIGKILL` at a step, the next refresh reconciles: `validated`, `authorized`, `staged` become
  `failed` (nothing was selected); `selected` and `reset` become `partial` (an effect is unknown); `reloaded` becomes
  `succeeded` where `current` selects the recorded generation. The suite also accepts no more than this table.
- **R-RETENTION** The retention cases plant records with the states and ages of `retention-case.json`, built from the
  record fixtures of `fixtures/store/`, and run `refresh` with the injected clock. The files compared are those of
  `expectedDeleted`, `expectedTombstones` and `remaining`, with the refresh's own record excluded.
- **R-INSPECT** `aibox operation status ID --context local` and `inspect_operation` are compared on `data` having
  exactly the members of the operation-core payload.
- **R-BOUND** A record file of 2 MiB is refused as `operation_record_unavailable` or `unknown_operation`; never
  returned, never deleted by retention (TW-221, TW-228, TW-271).
- **R-PERM** Permission steps (unwritable and unreadable store) run as uid and gid 65534 through `setpriv` where the
  suite runs as root and fail with "missing input: setpriv" if it is absent; as a non-root user the mode bits apply
  directly.
- **R-PTY** Notifications and title sequences are read from the pseudo-terminal of a real attached tmux client.
  The title push is `CSI 22;0 t`, the empty title `OSC 0 ; ST` with either terminator, the pop `CSI 23;0 t`.
- **R-LIVE** "State of a server started from the new generation" is compared on the names the generation's
  `tmux.conf` sets (options, hooks, bindings, by the suite's own evaluator) plus every `@aibox_` option.
- **R-PROFILE** The login-shell entry is run by sourcing the shipped `aibox-tmux.sh` in `bash -lc` on a
  pseudo-terminal, with a stub `aibox-tmux` that records its arguments (see TS-14).
- **R-HOST** Host journeys J-TW-24 to J-TW-26 are not run by `run.sh`; `run-host.sh` and
  `scripts/verify-v1-11-host.py` run them (see `tests/acceptance/v1-11/README.md`).

## Host journeys (J-TW-24 to J-TW-26): `scripts/verify-v1-11-host.py`

- **R-HOST-1** Evidence is one `host-evidence` document per journey (`J-TW-24.json`, `J-TW-25.json`, `J-TW-26.json`)
  plus `host-run.json` (journeys, check IDs and results, `missingInputs`, cleanup counts). `host.tmuxVersion` is read
  from `tmux -V` in the container, or `0.0` if never observed. Results are booleans; counts hold file counts only.
- **R-HOST-2** `aibox attach` is exercised as LC-147 defines it (`docker exec -it CID bash` under `script(1)`); the
  host `aibox attach` is not run because the container comes from the Dev Container CLI with other id-labels. The check
  is "attach opens a plain bash and starts no tmux".
- **R-HOST-3** The unattended pseudo-terminal is a driver tmux server (`tmux -L drv`) in the container, starting
  `bash -l` or `aibox-tmux session` with `TMUX` and `TMUX_PANE` unset. The generic terminal of J-TW-24 is
  `script -qf` with `TERM=xterm` (terminal id `xterm`, version `pty-recorder`).
- **R-HOST-4** The layout for the login-shell entry is changed by editing `customizations.aibox.workspace.tmux.layout`
  in the project copy and running `aibox refresh`; a fresh driver starts for each layout.
- **R-HOST-5** `switch-layout --confirm` is answered through the driver pane (Down, Enter for No; Enter for Yes);
  this assumes the menu lists `Yes - kill: ...` first, as TW-055 words it.
- **R-HOST-6** Installed files are "files of the image with the Feature minus files of the image without it"; a file is
  explained by a `delivery.feature.installs` row, an apt package list, `/usr/local/share/aibox/<ver>/terminal/` or
  dpkg/apt/log bookkeeping. Anything else is `unexpectedFiles`.
- **R-HOST-7** The corrupt copies (`features-bad-checksum`, `features-bad-unverified`) are published with
  `v1-05-features.sh publish --features-dir DIR --feature workspace/terminal` to a second namespace; if the script
  cannot build the package binaries then, the check fails honestly.
- **R-HOST-8** The human-evidence file (`--human-evidence FILE`, JSON `{terminals, results}`) uses the result names
  `ghosttyTabTitle` and `ghosttyRestored` (required), `ghosttyNotification` (optional), `realClaudeWorking`,
  `realClaudeQuestion`, `realClaudeDone` (required) and `realCodex*`, `realGemini*` (optional). A required key that
  is not true fails the journey; a human check is never inferred.
- **TS-17** (HD-1) No way is named to pass the `twtest` seams on a host, and the host-evidence schema has no field for a
  skipped or needs-human check; the harness records such a check as a failed result.
- **TS-18** (HD-2) J-TW-25 (e) says "narrow" and "low-colour" without a width or terminal; the harness uses 50 columns
  (below the 60-column threshold of TW-093) and `TERM=xterm`.
- **TS-19** (HD-3) "a listing of every file the Feature added" has no stated baseline; R-HOST-6 uses the image of
  case (c) without the Feature.
- **TS-20** (HD-4) J-TW-26 does not say where each harness's hook files land; the harness reads `.claude/settings.json`,
  `.codex/hooks.json` and `.gemini/settings.json`, a guess to confirm against harness-state@v2.
- **TS-21** (HD-5) The host-evidence schema requires one `host.tmuxVersion` per document, but J-TW-24 also runs in a
  terminal outside the container.

## Integration readings (V1-11 gate)

Found when the two tracks were joined. Each is a reading of the suite; the matching spec defect is in `docs/dev-notes/V1-11-terminal-workspace.md`.

- **R-DETACH** The golden keymap binds prefix `d` to `split-window -v` and has no detach binding, so the journeys detach every client of the private server with `tmux detach-client` (SD-12 of the dev note).
- **R-PANE-PATH** `pane_current_path` is empty where the gate container has no `/proc` of its own for the tmux pids; the journeys read `pane_start_path`.
- **R-PLUGIN-OFFLINE** The plugin-owned keys are compared only where the Feature is installed (J-TW-24, J-TW-25); the live-reload journeys put no-op plugin scripts below `/usr/local/share/aibox/<featureVersion>/terminal/tmux/plugins` and remove them (SD-20).
- **R-NOSERVER** The result fixtures that do not list `reload_skipped_no_server` describe a run with a server; the suite sets that warning aside there (SD-08).
- **R-SORT** `changedFiles` is checked as sorted on the real paths, not after the generation ID became `<GEN>`.
- **R-EVIDENCE** (closed) terminal-workspace@v3 `refresh-reload-failed.json` names `operation-record:<requestId>` itself (SD-06 is fixed), so the fixture is compared as it is.
- **R-EFFECTS** `refresh-partial.json` is read as a subsequence of the effects of the record (SD-07).
- **R-HUMAN** A `--format human` run is made without the helper that adds `--format json` (a second `--format` is a usage error).
- **R-SETORDER** `required` and `optional` of a tool input are compared as sets (SD-09).
- **R-SEAM-REJECT** The release binary refuses an unknown `AIBOX_TEST_TW_*` name; that counts as "ignored" when nothing is rendered (SD-23).
- **R-DOCS-BUILD** The Hugo build of J-TW-23 runs `scripts/build-docs.sh`, which provides Go modules and the Tailwind CLI.
- **R-LOGIN** The profile script is sourced in `bash -ic` (an interactive shell; `-l` resets PATH and drops the stub `aibox-tmux`); it replaces SD-14's `bash -lc` of R-PROFILE.
- **R-LAYOUT4** The four layouts of TW-030 are `dev`, `ai`, `focus`, `cowork`.
- **R-HOOKS** A hook is asked for by name (`show-hooks -g pane-died`); the plain list of tmux 3.5a does not show it reliably.
- **R-DROPIN** A layout drop-in creates its session on `$AIBOX_TMUX_SOCKET` (SD-40).
- **R-STOREMODE** Every directory of a store the journey plants is 0700.
- **R-LOGDIR** The log writer may create `aibox/logs`; "no record" is checked on the records only.
- **R-VALIDATION-SERVER** The private validation server of TW-195 is another server in the fake and in the kill checks.
- **R-FAKE-SCRIPT** The fake tmux keeps the lines of a `source-file` script (the product sends reset and load steps as one file that it removes afterwards).
- **R-RESERVED** A guide that the frozen operator-interface lists as `store.reserved` and that `internal/knowledge/store.source.json` registers (V1-15: `processkit`) is expected as a resource on top of the registry golden, as in the V1-09 suite (R-V115-1).
- **R-FILES-BASE** `changedFiles` and the effect resources of results and records are read in the form of `interfaces.json` `files.base` (relative to `$XDG_CONFIG_HOME`, prefix `file:`), which ranks above the fixtures (SD-05 of the dev note); `tw11/core.py` `rebase_paths`.
- **R-WIDTH** TW-093 is checked by expanding `status-format[0]` and `[1]` in a real tmux with `#{client_width}` replaced by 120, 80 and 50; the goldens of terminal-workspace@v3 hold the conditionals themselves (SD-31 of the dev note is closed), so `defaults` and the other cases compare the evaluated options with the golden text unchanged.
- **R-REJECT** A candidate that tmux rejects is made observable by a wrapper at the tmux seam that refuses `source-file` on the validation server (real tmux, J-TW-15) and by the fake's `reject_source` (J-TW-16); both check that current, the generation directory and the live server stay unchanged and that no plugin code ran.
- **R-PLUGIN-GUARD** Each stub plugin script appends a line to a file when it runs; a live reload runs each exactly once, in the live server only (the validation server is guarded by `@aibox_validating`).
- **R-QUOTA-PLUGIN** Quota polling and its `unavailable` display belong to the vendored powerkit plugin; `aibox-status` serves the provider status only, so "`unavailable` where the provider gives none" (TW-117) is not observable offline. The check was deleted; the credential checks (value in no output, no file) stay.
- **R-PANE-ABSENT** `aibox-tmux pane` is TW-056 (a missing binary signals `error` after `unknown`); the single notice of TW-023 belongs to `aibox-tmux session` and is counted once in J-TW-13.
- **R-PINS-OFFLINE** Offline, the pins are checked for shape and for the failure of a build with unverified pins; verified values need the host session (H-8).
- **R-INSTALL-LIB** The Feature's `install.sh` runs against a fake root with its shipped library path.
- **R-OBSERVED** A check is made on what the product printed or wrote, never on the fake's own bookkeeping.
- **R-DEFINITION-INPUT** The definition of a journey is written as the user would (`devcontainer.json` customizations), not as a render input.
- **R-RID** A request ID is given explicitly where a record or result is compared by it.
- **R-CHOOSER** The layout chooser is read from the menu items that tmux shows (`display-menu`), not from the plan.
- **R-TITLE-PROJECT** The title's repository part is the project directory name.
- **R-ARITH** The planted log tree of J-TW-10 has 1+3+4+5+2+1+3 = 19 threads; the earlier 21 was the test's arithmetic.
- **R-SD10** TW-115: no processkit file, hook or service is rendered (SD-30 of the dev note; PK-150).
- **R-TW-021** The fallback of `aibox-tmux session` that cannot start tmux is the user's login shell with `AIBOX_TMUX_AUTOSTART=0` and one notice; J-TW-13 starts it against a tmux seam that names no binary.
- **R-THEME-HELP** TW-074 (version 2) says the human output of `aibox-tmux keys` states that the theme chooser needs the Feature `workspace/theme` where the theme part is not rendered; J-TW-07 matches that sentence (`theme chooser ... needs ... workspace/theme`), not the version 1 wording about themes arriving later.
- **TW-R-SAMEPATH** TW-012 hashes the validated intent, which holds the project name and the pane paths of the plans; the two homes of J-TW-27 "CLI and MCP agree although their environments differ" therefore use one project path (the second home works in the directory of the first, which is finished), so that only the environment differs (V1-12 integration; the same reading as TH-R23 of the V1-12 suite).
- **R-RESET-OPTIONS** TW-201 (version 2) resets `set-option -gu` every option name that the previous `tmux.conf` sets. `reload-theme-cases.json` lists `previousOptions` without some of them (`@aibox_status_hide_right_below` and `@aibox_status_single_row_below` are in `option-cases.json` `defaults`; `@aibox_layout` and `@vim_navigator_mapping_down` are set by the generation too). J-TW-28 therefore requires the golden commands unchanged and in order, and allows only further `set-option -gu <name>` commands for names that the previous conf sets and the golden omits. Recorded as a defect of the fixture for terminal-workspace@v4 (SD-V1-12-3).
- **R-PANE-ORDER** TW-051 and TW-036: the pane option `@aibox_role` equals the plan role of the pane. tmux numbers the panes of a window in layout order, so a pane that a `split` creates stands directly after (right, below) or before (left, above) the pane it was split from; the plan lists `panes` in the order of creation. J-TW-13 compares the roles in that layout order, computed from `splits` of the plan (V1-12 integration; the test had equated pane index and plan order).
- **R-PLUGIN-OFFLINE (addendum)** The stub scripts carry a signature line, so that "a plugin is installed" means a script without it; and the stub paths are one place for every process of the machine, so a journey holds an exclusive `flock` on `/tmp/aibox-acceptance-plugin-stubs.lock` from its first stub until it removes them (the gate runs journeys as parallel processes). Without both, a journey saw the stubs of another one as installed plugins or lost its own (tmux answered 127).
- **R-YAZI-HOOK** TW-291 and TW-021 (corrected in V1-12 round 2; the earlier reading limited the export to the conditions of the exec, which the contract does not say): the profile hook exports `YAZI_CONFIG_HOME` in every interactive shell, before and independent of the `exec`, unless `$XDG_CONFIG_HOME/yazi` is a directory or a link to one; in every other case it neither sets nor unsets it. Only the `exec aibox-tmux session` has conditions (terminal on stdin and stdout, `TMUX` unset, `AIBOX_TMUX_AUTOSTART` not `0`, `aibox-tmux` found). J-TW-29 runs the hook on a pseudo terminal with an `aibox-tmux` that prints the variable instead of starting a session, and also with the opt-out, inside tmux and without `aibox-tmux`; the golden of every case (exported or not exported) holds in each.
- **R-PREVIEW-KEYMAP** The Feature assets of the test marker (`PREVIEW_FILES`) hold `keymap.toml` as well, because `refresh-preview-succeeded.json` lists `yazi/keymap.toml` among the changed files (a result fixture is a subset of the real paths: R-RESULT).
- **R-DONE-TTL** TW-133: the check that a pane is `done` right after the signal counts only a reading that lies within `done-ttl-seconds` (less one second, because the stored time has whole seconds). A later reading is repeated with a longer TTL (2, 8, 30 seconds), because `idle` is then the correct state. Found on a loaded machine: 1 of 12 runs read after the TTL of 2 seconds.
- **R-PLUGIN-SETTLE** TW-195: tmux starts the `run-shell` of each plugin asynchronously, so on a loaded machine (the gate runs four journeys at a time) a script of one reload could write its line after the next step had emptied the file, and the count of "once per plugin" doubled. J-TW-15 waits until the expected lines are there and no line was added for 0.8 s, before it counts and before it empties the file; the check (exactly one run per plugin in the live server) is unchanged.
- **R-PLUGIN-SETTLE (addendum)** The stubs of J-TW-15 write `ran <ACCEPT_STUB_ROLE>` of the environment of the server that ran them. The stub files are one place for all journey processes of the machine, so a server of another journey that sources a generated `tmux.conf` writes to this journey's file as well (`unmarked`); and the fresh comparison server of every step writes late on a loaded machine. Therefore the server of the journey is started with the role `live`, the comparison server with `fresh`, and the `aibox refresh` calls carry the role `validation`, which the private validation server inherits. The checks count exactly one `ran live` per plugin and no `ran validation` (the TW-195 guard), and after a rejected candidate neither of them; lines of other roles are not this journey's.

## V1-16: the registry golden of J-TW-20

J-TW-20 compares the registries of `mcp serve` with the goldens of the operator-interface version that the product implements. V1-16 adds the tools
`check_workspace` and `check_environment` (operator-interface@v4), so the goldens are those of `operator-interface@v4` (before: v2); the shipped and reserved guides are read from
the same version. Nothing else of the journey changes.

## V1-20: the registry golden of J-TW-20

V1-20 adds the tools `migrate_preview`, `migrate_apply` and `migrate_rollback` (operator-interface@v5), so the goldens, the shipped and the reserved guides are those of
`operator-interface@v5` (before: v4). The migration tools are absent in `local` and `knowledge` and present in `operator`, so each context is compared with
the `absent` list of its own golden (before: that of `local` for all). Nothing else of the journey changes.

The registry goldens of v5 do not list the resource of the guide `migration`, although `store.shipped` of v5 holds it (as in OI-R2 of the V1-16 suite). The journey therefore
expects the golden resources plus every guide of `store.shipped`.
