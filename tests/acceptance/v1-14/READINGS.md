# V1-14 readings

Every place where this suite had to interpret the contract `docs/specs/audio-bridge/v1/` (tag `spec/audio-bridge/v1`).
Format: **ID** - requirement or journey text; fixture; the reading. Where the requirement text and a fixture
differ, the requirement text wins (`interfaces.json` and the schemas prevail over the requirements, journeys and
fixtures). A reading marked **SPEC DEFECT** is a defect of the contract that the owner should fix in a later version;
the suite works around it as stated.

## Test seams and scenarios

- **R-S1** - `interfaces.json` `executable.seams` names `--test-root DIR` and does not say where the flag sits. The suite
  puts it after the subcommand (`check --test-root DIR`); on a usage error (exit 2) before any child ran it tries it
  before the subcommand and records which form worked (`notes.rootFlagPosition`). Both forms are accepted by the suite.
- **R-S2 - SPEC DEFECT.** Scenarios h13 to h27 have `platform: darwin`, but the only seam is `--test-root`. A product cannot
  know it should behave as on macOS. The suite adds `--test-platform darwin` for those scenarios (a flag in the family
  `--test-*` that the shipped build must reject, AU-064). A product without that flag fails these scenarios with a usage
  error; the contract should name the seam.
- **R-S3** - A scenario's `files` and `commands` are materialized under the test root: `.dockerenv` where `inContainer`,
  `etc/asound.conf`, `usr/lib/x86_64-linux-gnu/alsa-lib/libasound_module_pcm_pulse.so`, the pa files, a real Unix socket at
  `run/user/1000/pulse/native` where `xdgSocket`. The caller's HOME is `/home/tester` and `XDG_RUNTIME_DIR` is
  `/run/user/1000`, both resolved under the test root (so `~/.config/pulse/default.pa` is `<root>/home/tester/.config/...`).
  `commands` are wrappers on a PATH that holds nothing else.
- **R-S4** - `probeKey` says a fake answers from the scenario and "an argument vector outside the scenario fails the
  journey". Scenarios h24 to h27 list `launchctl list` in `expectedCalls` without a probe. The suite reads "the scenario"
  as `probes` plus `expectedCalls`, and answers an expected call that has no probe with exit 0 and empty output. The
  reference model treats an absent probe as empty output as well. A call in neither list is a violation (exit 97).
- **R-S5** - A probe with an overriding `PULSE_SERVER` is keyed `<argv>@<server>`. The suite logs a call under the `@` key
  where the scenario holds that key (probes or expectedCalls) for the child's `PULSE_SERVER`; all other calls are logged
  by argv. `expectedCalls` must equal the logged keys exactly, in order and count.
- **R-S6** - Children are fakes that read their environment from `/proc/self/environ`. `PWD`, `OLDPWD`, `SHLVL` and `_` are
  ignored (a shell wrapper sets them); everything else outside `executable.environment` is a failure. A `LANG` of `de_DE.UTF-8`
  and a decoy variable are set by the suite and must never reach a child.
- **R-S7** - `executable.environment`: `PULSE_SERVER` and `AUDIODRIVER` are passed for container checks as the scenario
  gives them. For host checks the suite requires that every `pactl` child names its server explicitly
  (`server-running` rule and `hostProbes.server`): on Linux `unix:${XDG_RUNTIME_DIR}/pulse/native`, on macOS the TCP
  listener; a `pactl` without `PULSE_SERVER` is an `autospawn` violation.

## Diagnostics (J-AU-06 to J-AU-09, J-AU-12, J-AU-15)

- **R-D1** - Scenario `expected` documents are compared as canonical JSON (sorted keys, no whitespace), after schema
  validation. The suite also keeps its own table of the verdict and diagnosis class per host scenario, written from the
  journey and requirement text (AU-070 to AU-078), and compares it to the goldens, so that a wrong golden is found
  as well as a wrong product. No difference was found.
- **R-D2** - Timing: a timed-out `pactl` probe is bounded by 5 s, `play` by 10 s, `parec` by N + 5 s (`limitsSeconds`).
  The suite accepts the limit minus 0.7 s up to the limit plus 6 s (process start and a loaded machine).
- **R-D3** - The notice line must appear exactly once on standard error, before `parec` starts (wall-clock of the stderr
  line, read from the pipe, against the start time the fake logs). It must not appear when `parec` is skipped
  (`prerequisite_failed`) because nothing is read; the contract says "before reading the microphone" only.
- **R-D4** - SIGTERM after N seconds is measured from the fake's start of `parec`: N - 0.6 to N + 1.6 s. A `parec` that exits
  by itself (c23) is sent no signal. A `timedOut` `parec` ignores SIGTERM and must be killed 2 s later (total at most N + 9 s).
- **R-D5** - The peak class comes from raw bytes: the fake writes N seconds of s16le samples at `samplePeak` and then the
  audio canary marker (16 samples of magnitude at most 3, so the marker never changes the class). The marker must appear in
  no output and no file; the suite scans standard output, standard error, the test root, the caller's home, the temporary
  tree and the working directory, in the raw, hex, base64, escaped and signed-sample forms.
- **R-D6** - "Nothing else changes": the suite hashes the test root (content included) and the caller's home before and after
  each run and requires the temporary tree (where the private HOME is made) to be empty afterwards.
- **R-D7** - `--format` default for `check` is human (`executable.commands`). The human form must carry the verdict, the
  diagnosis class and every check id; its exact text is not specified and is not compared.
- **R-D8** - J-AU-12 "ignores AIBOX_AUDIO_* variables ... the real root is read": the suite sets the variables to the fake tree
  and requires the document to treat the ALSA plugin as absent exactly when the real machine has no
  `/usr/lib/*/alsa-lib/libasound_module_pcm_pulse.so`. The test is therefore valid on any machine.
- **R-D9** - Container detection (`/.dockerenv`, `/run/.containerenv`) in J-AU-15 is checked for both files with the test root.
- **R-D10** - J-AU-09 "files within hostProbes.files": observed with strace (`openat`, `open`) for four scenarios; opens of
  system libraries and `/proc`, `/sys`, `/dev` are ignored, opens under the temporary tree (private HOME) are allowed,
  every other path must be in `hostProbes.files` (existence checks of the two container marker files are `stat`/`access`
  and are not opens).
- **R-D11 - SPEC DEFECT.** `diagnostics.host.checks.server-running` says the explicit address is "unix:${XDG_RUNTIME_DIR}/pulse/native
  or the value of --server", but `executable.commands` gives `host check` no `--server` option (only `host plan` has one).
  The suite never passes `--server` to `host check`.

## Inspection (J-AU-02, J-AU-04, J-AU-11)

- **R-I1** - J-AU-02 (a): "results of examples/minimal are byte-equal to the frozen goldens". No inspection golden of
  `examples/minimal` exists in the frozen specifications. The suite reads this as: two runs give equal bytes after removing
  `observedAt`, request IDs and initiators, and no result holds `devcontainer.audio`.
- **R-I2** - The inspection golden `<id>.expected.json` holds `{"entry": VALUE}` (INDEX `member: entry`). The suite compares
  `value` of the `devcontainer.audio` entry, validates it with `audio-inspection.schema.json`, and checks layer `project`,
  domain `native`, `redacted` false, `invocationOnly` false and a source ending in `.devcontainer/devcontainer.json`.
- **R-I3** - "appended after devcontainer.features where present, else after devcontainer.config": checked as the entry
  index equals the index of that entry plus one. The suite also requires exactly one such entry.
- **R-I4** - The recorder of J-AU-04 is `strace -f -e trace=%file,%process,connect`. A failure is any file system call on a
  path inside the project other than the project directory, `.devcontainer` and `.devcontainer/devcontainer.json`, any path
  naming `/dev/snd`, `pulse` or `asound`, any `execve` after the first, and any `connect` to an inet address. The
  MCP server is traced the same way but its `execve` count is not checked (the server is started by the recorder).
- **R-I5** - "no environment value except a recognized PULSE_SERVER string": the caller's `PULSE_SERVER` and a decoy are
  set in the environment of `aibox`; neither may appear in any result. A declaration with a secret in an unrelated
  `containerEnv` member and in a mount source must leak into no entry.
- **R-I6** - J-AU-11 (a): the registries of the `knowledge` and `local` contexts are compared with
  `operator-interface@v1` `fixtures/registry/<context>.json` (names, descriptions, annotations, required and optional
  members; required lists as sets). The `operator` context needs an operator policy and fake engine executables; the suite
  starts it with the logs policy fixture adapted (principal, roots, stand-in executables) and compares names; if it cannot
  start with that stand-in policy it records a note and does not fail (R-O1).
- **R-I6a** - J-AU-11 (a), audio-bridge@v2 (AU-084, owner decision of 2026-12-20: the read-only audio guide is allowed). The registries are compared
  with the goldens of `operator-interface@v4` (the version the product implements): tool names, descriptions, annotations and members as before, and now also the
  resource URIs and the resource templates. Every entry of the three listings that mentions audio (`audiodriver` apart) is collected; the only one that may exist is
  the resource `aibox://guides/v1/audio` with exactly one occurrence and its URI, name (`guide-audio`), title and description (the title and summary of the guide in the
  catalog of `guidance@v2`). Any further mention fails: `unit/test_suite.py` `AudioMentions` holds the two negative controls (an audio tool, a second audio resource) and
  the controls for a template, a changed member and a missing or doubled entry. Nothing else of the journey is loosened: the help, the commands, the policy, the error
  codes and the recorder of host-writing calls are as before.
- **R-I6c** - the result schema of a tool (`outputSchema`) is not part of what J-AU-11 scans: it is a result contract, and that of `check_workspace` lists the
  closed finding codes of `doctor@v3`, among them `audio.delegated`. Names, titles, descriptions, annotations, input members, URIs and templates are scanned. This is the
  one narrowing of the scan; the unit test `AudioMentions` shows that an audio member in an input schema still fails.
- **R-I6b** - reading the guide starts no process and writes no file: the server is started twice under `strace -f -e trace=%file,%process,connect`, once only
  initialized and once also asked `resources/read` for the guide; the processes that were executed and the files that were created or changed must be the same in both
  journals, and the guide text must be non-empty. Without strace the check is a recorded missing input, never a pass.
- **R-I7** - J-AU-11 (d): "imports and calls" are read as a source scan of `cmd/aibox-audio` and the non-test Go files of
  `internal/*audio*` for listeners, dials, HTTP and shells, and of the non-test Go files that mention `devcontainer.audio`
  for `os/exec`, `net` and `net/http`.
- **R-I8** - J-AU-11 (e): "unchanged" is read as the FREEZE digests of `operation-core@v1` and `operator-interface@v1` and
  no `audio` member in the policy and operation schemas.
- **R-I9** - J-AU-11 (f): "the full set of aibox-audio journeys" under a recorder is read as six scenarios (three container
  and three host, covering play, input and both platforms) run under strace with file-creation, rename, unlink and process
  syscalls. A write outside the temporary tree, a `systemctl` or `brew` call, or a `launchctl` call other than `list` fails.

## Repository, Features, documentation (J-AU-01, J-AU-03, J-AU-05, J-AU-13, J-AU-14)

- **R-F1 - SPEC DEFECT.** J-AU-03 names the invalid recipes `r01` to `r07`; `fixtures/INDEX.json` lists eight (`r08-rw-socket-dir`).
  The suite uses the INDEX (eight) and also requires that all of them are rejected by the schema.
- **R-F2** - J-AU-03 "search for bridge.forbidden": `privileged`, `capAdd` and `securityOpt` as JSON keys, `--network=host`,
  `--ipc=host`, `--pid=host`, `--device=/dev/snd` and any `/dev/snd` text, `cookie` (any case) for "a cookie mount", `docker.sock`,
  `auth-anonymous` and `0.0.0.0/0` as text. The documentation pages are exempt (`docsMention`).
- **R-F3** - J-AU-05: the package of `audio/diagnostics` (`bin/` and `SHA256SUMS`) is "built by the publish step". The
  suite builds `./cmd/aibox-audio` twice per architecture with the stated command, compares the SHA-256, stages `bin/` and
  `SHA256SUMS` in a copy of the Feature directory, and runs the installer against fake `dpkg`, `apt-get` and `apt-cache`
  with `AIBOX_FEATURE_ROOT` as the root (the convention of the shared installer library). Root ownership cannot be checked
  without privilege and is not; mode 0755 is. Staging is recorded in `notes.packageStaging`.
- **R-F4** - J-AU-05 "a fake apt-get that logs ... exactly one install invocation": one `apt-get install` naming exactly the
  four packages; other verbs (`update`, `clean`) are allowed. Another Feature (`diagramming/graphviz`) runs under the same fake.
- **R-F5** - J-AU-13 snippet equality: each fenced block after `<!-- recipe: ID -->` parses as JSON(C) (a bare member list is
  wrapped in braces) and every member of the recipe's `devcontainer` equals the same member of the snippet; extra
  members in a snippet are tolerated.
- **R-F6** - J-AU-13 cell rows: a Markdown table row that names the cell id (`T01` to `T06`) holds the recipe id, the first word
  of the host and of the runtime, `qualified` for T04, and `V1-22` with `unqualified`, `untested` or `not qualified` for the
  others; the prerequisites identifiers and the plan fixture name (or `--target Tnn`) appear on the pages.
- **R-F7** - J-AU-13 troubleshooting: "one row for each class and cause" is a table row (line starting with `|`) that contains the
  class or cause identifier. `none` has no row. Rows for `XDG_RUNTIME_DIR`, `restart` and `diagnostics_helper_absent` are required (AU-102).
- **R-F8** - J-AU-13 builds the site with `scripts/build-docs.sh --destination` and checks internal links of the audio pages only
  (hrefs under `/aibox/v1.x/` or site-absolute or relative; external and fragment-only links are skipped).
- **R-F9** - J-AU-14: a v0 function resolves to an item by a fixed pattern (`V0_MAP` in `j_repo.py`): the two commands to the
  `doctor audio` and `apply audio` items, and each `check_*` and `setup_*` to the item that names its concept. A new public or
  `check_*`/`setup_*` function without a pattern fails the journey. The converter must mention `[audio]` and `[container.audio]`
  (the legacy table is the latter) and have a rule for each v0 member.
- **R-F10** - J-AU-01 uses the repository's own checker and `check-specs`; it accepts `check-specs` failures that are not under
  `docs/specs/audio-bridge/` (the upstream defects the journey names). It also re-validates the fixtures with this suite's own validator.

## Host journeys (J-AU-30 to J-AU-35, J-AU-37)

- **R-H1** - The harness starts its own PulseAudio (`pulseaudio -n -F default.pa`) with `module-null-sink`, `module-pipe-source`
  fed by a thread that writes a 1 kHz tone (amplitude 12000) in 100 ms chunks, each chunk preceded by the audio canary
  marker, and `module-native-protocol-tcp` on the engine gateway with the subnet ACL. It refuses when port 4714 listens or
  any `pulseaudio` or `pipewire-pulse` process runs (it never touches a server of the user). The 32-byte random marker
  "written into a file only the journey reads" is the marker in the stream; it is also what the scan looks for.
- **R-H2** - The container user must equal the host user's id (J-AU-34); the harness sets `containerUser` to the numeric host
  uid in every project copy.
- **R-H3** - J-AU-30 reads the installed binary's SHA-256 in the container and compares it to the SHA-256 of the binary the run
  builds (or is given with `--aibox-audio`); `aiboxAudioDigest.container` is the installed digest and `.host` the build.
- **R-H4** - J-AU-32 "the notice is on standard error before the recording client appears on the server": the harness reads the
  container's standard error through a pipe, polls `pactl list short source-outputs` every 30 ms, and accepts the
  notice if its arrival time is at most 0.25 s after the first recording client (transport lag of `docker exec`), and it
  must be present exactly once.
- **R-H5** - J-AU-33 counts a cause as classified when the diagnosis class and the cause are in the stated set; `causesClassified`
  is the number of the five cases that match (0 to 5; the schema allows 0 to 7).
- **R-H6** - J-AU-35 snapshots `pactl list short modules`, the process list filtered for `pulseaudio` and a hash of the private
  home tree before and after every `host check`. `client.conf` with `autospawn = yes` is written into the private home so that
  a probe that lacked an explicit server could start one.
- **R-H7** - J-AU-37 cleanup: containers are stopped and removed by recorded ID only after `docker inspect` shows this run's
  label; images are removed by recorded ID only when no container uses them; volumes by recorded name last; never `-f`, never a
  prune; the private server is ended by a recorded PID after its command line is proven to name this run's configuration. The
  inventory of containers, images and volumes before the run must equal the inventory after it, and the shim log must
  show no deleting call outside the ledger.
- **R-H8** - Partial runs (`--journey`) write evidence in which every journey that did not run has `passed: false` and zero
  checks, because the schema requires all seven journeys; such evidence is not a gate pass. J-AU-31 to J-AU-33 and J-AU-37
  need J-AU-30 (its container); the harness refuses a selection without it.
- **R-H9** - `--operator-is-human` is accepted and recorded as the operator's statement; no journey asks anything (the journeys
  are unattended, with one terminal). `operatorConfirmedDisposable` in the evidence is true exactly when `--confirm-disposable` was given.
- **R-H10 - SPEC DEFECT.** `host-evidence.schema.json` has no place for a per-journey failure reason or for the cleanup counts that
  the V1-10 evidence has; a failed run writes valid evidence but the labels of the failed checks go to standard error only.

## Environment of the gate image

- **R-E1 - SPEC DEFECT.** J-AU-04, J-AU-09 and J-AU-11 require a recorder of file, process and network access, and J-AU-10 a network
  namespace or strace; `localhost/aibox-docs-build:go1.27.0` (`tools/docs-build/Containerfile`) holds no `strace`. Without it these
  journeys fail with `missing input: strace`. Add `strace` to the gate image (and check that `unshare -rn` works there).

- **R-X1** - The suite's decoy variable was named `AIBOX_V114_DECOY`; `aibox` rejects any unknown `AIBOX_*` environment name
  (`settings.rejected ... unknown_environment_name`, exit 2), correctly. The decoy is now `V114_DECOY`, outside the product's namespace.

- **R-X2** - R-S3 materialized the Unix socket only where `xdgSocket` is true. The host scenarios h01, h04 and the like omit the
  key and expect `server-running` to run `pactl info` (h04 lists it in `expectedCalls`), while h19 sets `xdgSocket: false` and
  expects no call. So an absent key means the socket exists for host scenarios; only an explicit `false` removes it. Fixed in the rig.

- **R-X3** - AU-051 asks that the Feature install `/usr/local/bin/aibox-audio`. The Feature installer states the path through the shared
  function `af_install_bin SOURCE NAME` (`/usr/local/bin/NAME`), as every aibox-owned Feature does. The text check accepts that call
  together with the library line that fixes the directory, next to the literal path. The behaviour is run by J-AU-05's installer rigs.
- **R-X4** - The strace checks of J-AU-09 follow children (`-f`). A fake probe from the rig is a script that starts `python3`; the files
  and processes after the exec of a fake belong to the rig, not to the product, and are not judged.

- **R-X5** - AU-100 says the anchor of a section is the identifier with underscores replaced by hyphens. A Markdown heading may state it
  with a heading attribute (`## What is installed {#what-is-installed}`), which is how the documentation does it. The source check now
  reads that attribute; the built page's `<h2 id>` is checked as before.

- **R-X6** - AU-101 wants the row to say whether the cell is qualified. The table's last column is headed "Qualified" and holds `yes`
  or `no, untested until V1-22`; the check accepts `yes` as well as the word "qualified" for a qualified cell.

- **R-X7** - The target-table row of a cell is the row whose first column is the cell. Matching any row that mentions the cell took
  T05 and T06 ("as T04") for T04 and judged their `V1-22` text against T04.

## Verification round 1 (integration)

- **R-X8** - J-AU-11(f) and J-AU-09 trace `%file,%process,connect`. Go, glibc and coreutils use the `*at` forms
  (`mkdirat`, `unlinkat`, `renameat2`, `fchmodat`, `symlinkat`, `linkat`), and linux/arm64, the gate's architecture, has none of the
  legacy calls; the old list of legacy names saw only `O_CREAT` opens there. `parse_writes` reads every file-changing call, successful
  ones only, and `foreign_connects` fails on any network connect or any Unix connect outside the rig. Planted faults (an `unlinkat` of
  a host file, an `AF_INET` connect) are caught by unit tests and by the journeys.
- **R-X9 - SPEC DEFECT (SD-13).** `diagnostics.causes` names `name_not_resolved` for a host name that does not resolve, but real
  libpulse may fail the connection context with "Connection refused" and log the resolver text at debug level only. The owner's
  reading (delegated approval): J-AU-33 step (2) accepts `name_not_resolved` or `connection_refused`, provided the document names the
  unresolvable host (the `bridge-env` check holds the server string; the document has no remediation text). The cause that real
  libpulse gave is written to `host-notes.json` next to `host-run.json` (the closed evidence schema has no place for it) and
  counted by `causesClassified`.
- **R-X10** - The host harness starts its private server from `HOME/.config/pulse/default.pa` of the private home that `host check`
  also uses, so the `persistence` check finds the TCP module line and J-AU-35 can read `ready` (H-1). A pulled or built image is
  recorded by the inventory difference, removed by tag, child first, never with `-f` (H-2, H-3); an image or volume that existed
  before the run is never removed. The user's `/run/user/<uid>/pulse/native` makes the preflight refuse, and the OrbStack script
  masks the PulseAudio user units globally (H-5). J-AU-33 "other tools run" uses `bash --version` (N-5); the digest of a published
  Feature that cannot be read fails the run (W-5); a journey's duration ends with its last check (W-4).
- **R-X11** - `guidance@v3` (V1-20) ships one more guide, `migration`. The registry goldens of operator-interface do not list its resource (the v5 goldens do not either), so J-AU-11 expects the golden set plus `aibox://guides/v1/migration`.
