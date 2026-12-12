# Audio bridge: acceptance journeys

Normative. `interfaces.json` and the schemas prevail over this file. Journeys come in two kinds:

- **Offline** journeys (J-AU-01 to J-AU-15) run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built `aibox` and `aibox-audio` executables, the test build `aibox-audio-test` (which honours the seams of `diagnostics.scenarios`), and fake `pactl`, `parec`, `sox`, `play`, `ss`, `lsof` and `launchctl` executables that answer from the scenario files and log every argument vector. They need no container engine, no network and no audio device. A fake that receives an argument vector outside its scenario fails the journey.
- **Host** journeys (J-AU-30 to J-AU-37) run on a disposable `linux/amd64` Docker host that a human confirms (`targets.qualified`, owner question Q6). They use the pinned Dev Container CLI of native-starters@v1, native `docker`, the Feature test registry of `tool-catalog@v1` (`localhost:5000/aibox-features`, published with `scripts/v1-05-features.sh publish`, extended for `workspace/runtime`) and the private PulseAudio instance of `hostRun.server` with virtual devices. J-AU-36 uses real devices and a human, for cells added to `targets.qualified` later. Evidence follows `schemas/host-evidence.schema.json` and holds booleans, digests, counts, versions and fixed identifiers only.

## Common setup (offline)

- `P` is a copy of `examples/audio` (or a fixture declaration) in a new temporary directory. Home, state and environment of every run are temporary; no developer settings, credentials or network are used.
- Placeholders in plans (`<ENGINE_SUBNET>`, `<ENGINE_GATEWAY>`) stay literal. Scenario `expected` files are compared as canonical JSON.
- The audio canary of `interfaces.json` `canary` is generated per run and scanned for in every output, file and the environment.

## Journeys

### J-AU-01: Contract coherence

- **Kind:** offline.
- **Covers:** AU-140.
- **Steps:** Run `uv run --script scripts/spec/check-audio-fixtures.py` and `python3 .standards/standards.py check-specs --base origin/main`.
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` of the form `https://github.com/projectious-work/aibox/blob/main/spec/audio-bridge/v1/schemas/<name>`. Every fixture of `fixtures/INDEX.json` validates against its schema with format checks and every `invalid` fixture is rejected. Every declaration golden, scenario golden and the plan invariants equal what `scripts/spec/audio_bridge_reference.py` computes from `interfaces.json` rules. Each `v0Disposition` item cites existing requirements and each requirement cites existing journeys; every journey is cited. `check-specs` reports no error for a path under `spec/audio-bridge/` (the 91 errors of environment-lifecycle@v2 and harness-state@v2 are upstream defects). Tracked files equal files on disk with nothing ignored.

### J-AU-02: Off by default and clean disable

- **Kind:** offline.
- **Covers:** AU-001, AU-003.
- **Steps:** (a) Run `aibox inspect --context local --format json` on `examples/minimal`, every other directory of `examples/` except `audio`, and every project that `templates/src` renders for a starter. (b) Search the same files and the rendered starter files for the members of `bridge.signals`. (c) Take the `examples/audio` definition, drop the Feature and every member of `bridge.signals`, and inspect it again.
- **Expected:** (a) No result holds `devcontainer.audio`; the results of `examples/minimal` are byte-equal to the frozen goldens. (b) No file other than `examples/audio` holds a signal. (c) The entry is absent and no audio member remains in the definition.

### J-AU-03: Recipes and the example

- **Kind:** offline.
- **Covers:** AU-010, AU-011, AU-012, AU-013, AU-014, AU-015, AU-016, AU-017, AU-082, AU-091.
- **Steps:** Validate the four recipe fixtures and the `invalid` ones (`r01` to `r07`). Compare `examples/audio/.devcontainer/devcontainer.json` members with the recipe `tcp-host-docker`, its `asound.conf` with `fixtures/recipes/asound.conf`, and search every recipe, the example and the plan fixtures for `bridge.forbidden`.
- **Expected:** Valid recipes validate and invalid ones are rejected. The example's audio members equal the recipe, selects `audio/voice`, holds no lifecycle command; `asound.conf` is byte-equal. The default server is `tcp:host.docker.internal:4714`, TCP recipes ignore auto-forward of their port, only `tcp-linux-engine` adds the `--add-host` argument, `socket-linux` has the socket mount and no port attribute, and no forbidden member appears anywhere, including no cookie variable or mount.

### J-AU-04: Inspection of the declaration

- **Kind:** offline.
- **Covers:** AU-001, AU-002, AU-017, AU-030, AU-031, AU-032, AU-033, AU-034, AU-035, AU-036.
- **Steps:** For each `fixtures/declarations/<id>.devcontainer.json` (d01 to d11) run `aibox inspect --context local --project P --format json` and the MCP tool `inspect_workspace` (context `local`) on a copy as `.devcontainer/devcontainer.json`. Validate the entry against `schemas/audio-inspection.schema.json`. Compare each result with `<id>.expected.json`. Run `inspect` for `examples/audio`. Run under a recorder that fails on any child process, network connection or file access outside `.devcontainer/devcontainer.json`.
- **Expected:** The entry equals the golden (absent for d01), keyed `devcontainer.audio`, layer `project`, domain `native`; the CLI and the MCP tool return equal results apart from `observedAt`, request ID and initiator; the other entries and, for d01, the whole result are unchanged; the JSONC variant d11 parses (a `//` inside a string is not a comment); no environment value except a recognized `PULSE_SERVER` string and no mount source appears in the result; no process, connection or file access is recorded; the prerequisites list is identifiers only. The `examples/audio` result has route `tcp`, no finding of severity `warning` and the TCP prerequisites.

### J-AU-05: The client Feature

- **Kind:** offline.
- **Covers:** AU-004, AU-005, AU-006, AU-051.
- **Steps:** Read `features/src/audio/voice/devcontainer-feature.json` and `install.sh`, the `audio/voice` entry of `tool-catalog@v1`, and the manifest of `workspace/runtime`. Run the Feature installer against a fake `apt-get` that logs. Select another Feature alone and run its installer under the same fake.
- **Expected:** The Feature has no options, its packages are exactly `feature.packages`, and its manifest declares none of `feature.mustNotDeclare`. The fake `apt-get` receives one install of all four packages and nothing else; another Feature's installer never names them. `aibox-audio` is not in `audio/voice`; `workspace/runtime` installs `/usr/local/bin/aibox-audio`.

### J-AU-06: Container diagnostics from scenarios

- **Kind:** offline.
- **Covers:** AU-052, AU-053, AU-054, AU-055, AU-056, AU-057, AU-058.
- **Steps:** For each container scenario `c01` to `c19` run the test build of `aibox-audio check` (flags from the scenario; fakes and seams of `diagnostics.scenarios`) with `--format json` and compare with `expected`. Validate each document, and each `diagnostics/invalid/x*.json` must be rejected.
- **Expected:** Each document equals its golden and validates. Verdicts and diagnoses are as the goldens state: `client_missing`, `client_misconfigured`, each of the five causes of `host_service_unreachable` (refused, name, timeout, denied, unknown), `host_service_no_device`, `output_failed`; `ready` only where every required check passed and no requested test was skipped; the exit code follows the verdict. No raw stderr or stdout of a fake appears in any output; no check other than the stated ones runs. Skipped checks carry exactly one reason; others none.

### J-AU-07: Consent and privacy of the output and input tests

- **Kind:** offline.
- **Covers:** AU-060, AU-061, AU-062, AU-092.
- **Steps:** Run scenarios `c11` to `c16` with a fake `parec` that emits a marker (the audio canary) and a fake `play`. Run `check --input-test` without a terminal, with the test terminal that answers yes, and with one that answers no. Scan standard output, standard error, the temporary tree and the process environment of the run for the canary and for any new file.
- **Expected:** `play` runs only with `--play` and with the stated arguments; `parec` runs only with `--input-test` and a yes on the terminal, for the default 2 seconds or `--seconds` 1 to 5 (6 and 0 are usage errors, exit 2); without a terminal or on no, the check is skipped `not_authorized` and `parec` is never started. The documents hold the class `silent` or `signal` and nothing else; the canary and its bytes appear nowhere and no file is created.

### J-AU-08: Host diagnostics from scenarios

- **Kind:** offline.
- **Covers:** AU-057, AU-070, AU-072, AU-073, AU-074, AU-075, AU-076, AU-077, AU-078.
- **Steps:** For each host scenario `h01` to `h18` run the test build of `aibox-audio host check` with the route and port of the scenario, `--format json`, and compare with `expected`.
- **Expected:** Each document equals its golden and validates. Exposure classes are `open` (fail, `exposure_open`), `broad`, `cookie_only` (warn) and `scoped` (pass); the bind classes, the missing module, the wrong port, the loopback-only listener, the absent `ss` and `lsof`, PipeWire (persistence not applicable), macOS launch agent presence and absence, the socket route and `--port 4800` behave as the goldens say. In the container scenario every check is skipped `not_authorized`, the verdict is `incomplete`, the diagnosis `host_scope_refused` and the exit code 3. No host check is reported passed while skipped.

### J-AU-09: Host probes are read-only

- **Kind:** offline.
- **Covers:** AU-063, AU-071, AU-079, AU-090.
- **Steps:** Run every host scenario under recorders: the fakes log each argument vector, the home tree is hashed before and after, and a static check lists the argument vectors in the source of `aibox-audio host`.
- **Expected:** Every recorded vector equals one of `hostProbes.argv` or its override form, with no shell, within 5 seconds; none contains a `hostProbes.forbiddenVerbs` word; the home tree hash is unchanged; files read are within `hostProbes.files`; the static list equals `hostProbes.argv`.

### J-AU-10: Host plans

- **Kind:** offline.
- **Covers:** AU-080, AU-081, AU-082, AU-083, AU-090.
- **Steps:** Run `aibox-audio host plan` for every fixture under `host-plan` (`--target`, `--server`, `--route`, `--port` as named) with `--format json`, with an empty `PATH` containing a recorder, a read-only home and a fake network namespace; also run for an unknown target, for `T01` with `--route socket` and for `--port 80`.
- **Expected:** Each output equals its fixture and validates; the invalid plans are rejected. The recorder sees no child, no file is written, no host state is read and nothing is contacted. Every step has `executedByAibox` false; every step with `changesHost` has a scope and an undo step; TCP plans use only the loopback address and the engine subnet in the ACL, never `auth-anonymous` or a forbidden range, and state who can reach the listener and that clients can play and record; unverified plans carry `V1-22`; usage errors exit 2.

### J-AU-11: Authority and absence

- **Kind:** offline.
- **Covers:** AU-002, AU-016, AU-035, AU-063, AU-084, AU-090, AU-091.
- **Steps:** (a) Start `aibox mcp serve` in each context and compare the registries with `operator-interface@v1` goldens. (b) Print the help of `aibox` and search for `audio`. (c) Run `aibox apply audio`, `aibox doctor audio`, `aibox audio`. (d) Check imports and calls: `aibox-audio` has no listener and no dial; `inspect_workspace` code starts no process. (e) Compare the operator policy and error-code schemas with the frozen ones. (f) Run the full set of `aibox-audio` journeys with a recorder of host-writing system calls (file creation outside the temporary tree, `launchctl`, `systemctl`, `brew`).
- **Expected:** The registries are unchanged; no help line or command mentions audio; the commands of (c) are usage errors; there is no listener, dial or process start where (d) forbids it; the policy and error codes are unchanged; no host-writing call occurs. No document, recipe or plan contains a cookie or a credential.

### J-AU-12: Executable, output channels and delivery

- **Kind:** offline.
- **Covers:** AU-050, AU-051, AU-052, AU-056, AU-058.
- **Steps:** Run `aibox-audio --version`, `check`, `host check` and `host plan` with each option set of `executable.commands`, with an unknown option, with `--port 1023`, and with `--format json` while capturing both streams. Read the manifest of `workspace/runtime` and the release asset list.
- **Expected:** The version line is `aibox-audio <version>` and exit 0; exit codes are those of `executable.exitCodes`; with JSON, standard output is exactly one document with no control sequence and diagnostics go to standard error; the human form carries the same verdict and check results; the container copy is delivered by `workspace/runtime` at `/usr/local/bin/aibox-audio`, the host copy is a release asset with a digest, and `audio/voice` carries neither.

### J-AU-13: Documentation

- **Kind:** offline.
- **Covers:** AU-018, AU-083, AU-093, AU-100, AU-101, AU-102.
- **Steps:** Build the v1 Hugo site in the gate image. Read `docs-site/content/docs/audio/`. Extract the fenced blocks preceded by `<!-- recipe: ID -->`. Extract the rows of the troubleshooting page and the statements of the privacy page.
- **Expected:** Every page and section of `docs.pages` exists with the anchors stated; the build has no broken internal link. Each cell of `targets.cells` has its row with runtime route, server, recipe, extra declaration, prerequisites, plan and qualification; unqualified cells are marked as such and name V1-22. Snippets equal the recipe members. The troubleshooting page has one row for each class and cause of `diagnostics.classes` and `diagnostics.causes`; each fact of `docs.privacyFacts` is present; no Claude Code OAuth text remains on an audio page.

### J-AU-14: v0 disposition and conversion data

- **Kind:** offline.
- **Covers:** AU-110, AU-111.
- **Steps:** Read `interfaces.json` `v0Inventory`, `v0Disposition` and `converter`; read the `audio.*` and `container.audio.*` rows of `ledger/v0-parity/configuration.md`, the rows `apply audio` and `doctor audio` of `docs/product/v1/command-disposition.md`; diff against `git show origin/lts/v0:cli/src/audio.rs` function names (`cmd_audio_check`, `cmd_audio_setup`, `check_*`, `setup_*`).
- **Expected:** Every ledger row, every command-disposition row and every public function of the v0 file resolves to an item of `v0Disposition` with a disposition and a reason; every item cites existing requirements; the converter covers `enabled`, `install`, `pulse_server`, `backend` and the legacy table.

### J-AU-15: Degradation and scope refusal

- **Kind:** offline.
- **Covers:** AU-070, AU-094.
- **Steps:** (a) Read the example and every recipe for lifecycle commands and for any call of `aibox-audio`. (b) Run `aibox-audio check` where no `PULSE_SERVER` is set and no server exists. (c) Run `aibox-audio host check` in a scenario that simulates a container.
- **Expected:** (a) No lifecycle command and no call of `aibox-audio` exists in them, so nothing waits on the server. (b) The document says `not_ready` with the diagnosis `client_misconfigured` or `client_missing`, exit 1, within 10 seconds, and nothing else changes. (c) Exit 3, `host_scope_refused`, no probe.

### J-AU-30: Client tooling on a real image

- **Kind:** host.
- **Covers:** AU-005, AU-006, AU-120, AU-121.
- **Steps:** Build and start the project copy of `examples/audio` with the recipe `tcp-linux-engine` (and the registry prefix of its Feature rewritten to the test registry). In the container run `command -v pactl parec sox play` and `dpkg-query` for the four packages. Build a second copy that drops the Feature and the bridge members. Record `docker inspect` of both.
- **Expected:** With the Feature: the four packages and executables exist, the container has `PULSE_SERVER` and `AUDIODRIVER` and the read-only `/etc/asound.conf`, no privileged flag, capability, device or host network. Without it: none of the packages, no audio variable, mount or port attribute. Evidence: `packagesPresentWithFeature`, `packagesAbsentWithoutFeature`, `audioEnvAbsentWithoutBridge`.

### J-AU-31: Output over TCP

- **Kind:** host.
- **Covers:** AU-120, AU-121, AU-123.
- **Steps:** Start the private server with a null sink and the TCP module bound to the engine gateway address with the ACL of the engine subnet. In the container run `aibox-audio check --play --format json`. On the host, read the sink's monitor for 1 second during the tone and compute its peak; repeat with the container stopped.
- **Expected:** The container document verdict is `ready` with `output-play` pass; the monitor peak is above silence during the tone and at silence without it. Evidence: `outputPeakObserved`.

### J-AU-32: Input over TCP with consent

- **Kind:** host.
- **Covers:** AU-061, AU-062, AU-092, AU-120, AU-123.
- **Steps:** With a virtual source fed by a sine tone, run `aibox-audio check --input-test --format json` in the container under a pseudo-terminal answering yes, then without a terminal. Scan the container, image layers, evidence and logs for the audio canary.
- **Expected:** With the terminal the `input-level` check passes with peak class `signal`; without it the check is skipped `not_authorized` and the server shows no recording client. No audio byte or canary is stored anywhere. Evidence: `inputClassSignal`, `audioBytesStored` false, `canaryFound` false.

### J-AU-33: Failure causes and degradation

- **Kind:** host.
- **Covers:** AU-054, AU-094, AU-120.
- **Steps:** With the Feature installed: (1) stop the server; (2) set `PULSE_SERVER` to an unresolvable name; (3) unload the TCP module while the server runs; (4) start the module with an ACL that excludes the engine subnet; (5) remove the Feature from a copy. Run `aibox-audio check --format json` after each; start the environment with the server down.
- **Expected:** (1) `host_service_unreachable` with `connection_refused` or `timeout`; (2) `name_not_resolved`; (3) `connection_refused`; (4) `access_denied` or `connection_terminated`; (5) `client_missing`. The environment starts and other tools run with the server down. Evidence: `causesClassified`, `containerStartedWithServerDown`.

### J-AU-34: Socket route

- **Kind:** host.
- **Covers:** AU-014, AU-120, AU-123.
- **Steps:** Start the private server with its native socket in a temporary runtime directory; start a container from the recipe `socket-linux` whose mount source is that directory and whose user id equals the host user's. Run `aibox-audio check --play --input-test` under a pseudo-terminal.
- **Expected:** No TCP listener exists for the server (`ss` shows none); the document is `ready`, playback reaches the sink monitor and the input class is `signal`.

### J-AU-35: Host check and plan against a real server

- **Kind:** host.
- **Covers:** AU-079, AU-092, AU-120, AU-124.
- **Steps:** Run `aibox-audio host check --format json` for the TCP route against the private server (scoped ACL), after changing the module to `auth-anonymous=1`, to a broad ACL, and with the server stopped; run `host plan --target T04`. Before and after each run, record `pactl list short modules`, the server's process list and the hash of the private home tree.
- **Expected:** The verdicts are `ready`, `not_ready` with `exposure_open`, `ready_with_warnings`, and `not_ready` with `server_not_running`; the plan equals its fixture. Modules, processes and the tree are equal before and after every run of `aibox-audio` (the journey itself changes the module only between runs and says so in evidence). Evidence: `hostStateUnchanged`.

### J-AU-36: Real-device cells

- **Kind:** host.
- **Covers:** AU-122.
- **Steps:** Run by a human, per cell of `targets.cells` that is to be claimed, and only after the cell is added to `targets.qualified`: follow the documentation's host steps for the cell (T01 or T02 on macOS, T04 or T05 on Linux with a real sound card), start the environment from `examples/audio` with the cell's recipe, run `aibox-audio host check`, `aibox-audio check --play`, and with the microphone permission granted `aibox-audio check --input-test`.
- **Expected:** The tone is audible, the input class is `signal`, the verdicts are `ready` or `ready_with_warnings` with only the documented warnings, and the operating system's microphone prompt appeared only at the input test. Not run for V1-14 (`targets.untestedUntilV1-22`); the cell is not claimed until it is.

### J-AU-37: Disable and cleanup

- **Kind:** host.
- **Covers:** AU-003, AU-121, AU-125.
- **Steps:** After J-AU-30 to J-AU-35, remove the Feature and every bridge member from the project copy, rebuild, and inspect the container. Remove the containers, images, volumes and the private server by recorded identifier. List what remains.
- **Expected:** No audio package, variable, mount or port attribute remains; the host shows no change from aibox; exactly the created objects were removed and no other object was touched (the recorder shows no deleting call outside the list). Evidence: `disabledLeavesNoTrace`.
