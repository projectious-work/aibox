# Audio bridge: requirements

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go executable (`aibox inspect`, `mcp serve`); "`aibox-audio`" means the helper executable of `interfaces.json` `executable`. "Operator" means a human acting outside aibox. Names in `code` refer to `interfaces.json` unless a path is given. IDs are never reused.

## Precedence and reading rules

- The schemas under `schemas/` prevail over `interfaces.json`; `interfaces.json` prevails over this file, over `journeys.md` and over the fixtures. A difference is a specification defect fixed in `audio-bridge@v2`. `overview.md` is not normative.
- Column **Source** names what a requirement restates or tightens: a chapter number of `docs/product/v1` (02, 04, 08, 10, 11, 13, 14, 15, 19), **AC-AUDIO** (`05-acceptance.md`), **F39** (`feature-trace.md`), **command-disposition**, **v0** (the `lts/v0` files of `interfaces.json` `v0Inventory`), or a frozen specification. It adds nothing.
- Column **Verified by** names journeys of `journeys.md`. Every requirement is verified by at least one journey and every journey verifies at least one requirement. Offline journeys run in the gate image (`localhost/aibox-docs-build:go1.27.0`) with no container engine and no audio device; host journeys run on a disposable `linux/amd64` Docker host (`targets.qualified`).
- A requirement marked *(Qn)* depends on owner question n of `overview.md`; the contract is written on the recommended answer and changes if the owner decides otherwise.
- **Frozen contracts built on, not contradicted:** `operation-core@v1`, `settings-and-logging@v1`, `tool-catalog@v1`, `native-starters@v1`, `workspace-customization@v1`, `environment-lifecycle@v2`, `harness-state@v2`, `operator-interface@v1`. `interfaces.json` `baseline.relation` says how.
- **Host authority.** Everything that would change a host audio service is outside this contract's executable behaviour: it is an operator action or a separately authorized helper. aibox reads, prints and diagnoses; it never configures the host.
- Out of scope: the credentials and harness pages (V1-10 and V1-19), the migration run itself (V1-20), cross-platform qualification (V1-22), speech recognition or synthesis tools, and Windows hosts.

## Opt-in and the client Feature

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-001 | Where a definition selects no `audio/voice` Feature and sets none of `bridge.signals`, aibox shall report no `devcontainer.audio` entry, and no starter, template or example of the repository other than `examples/audio` shall contain any of `bridge.signals`. | 11 (With audio off, no bridge mount or audio packages are present); AC-AUDIO | J-AU-02, J-AU-04 |
| AU-002 | aibox shall take the opt-in only from native declarations (the Feature reference and the native members `containerEnv`, `runArgs`, `mounts` and `portsAttributes` of `.devcontainer/devcontainer.json`), and shall add no aibox settings key, no `customizations.aibox` member, no CLI option and no MCP input for audio *(Q5)*. | 02 (Audio: Feature plus environment/mount intent); 19; 02 One owner for each setting | J-AU-04, J-AU-11 |
| AU-003 | Where a definition drops the Feature and every member of `bridge.signals`, the rebuilt environment shall hold none of the packages of `feature.packages`, none of the variables of `bridge.environment`, no audio mount and no audio port attribute; aibox shall not leave the v0 residue of inert packages in the base image. | 11; AC-AUDIO; v0 audio.md (Disabling audio) | J-AU-02, J-AU-37 |
| AU-004 | The Feature `audio/voice` shall be exactly the atomic Feature of `tool-catalog@v1` (`feature.id`, packages `sox`, `libsox-fmt-pulse`, `pulseaudio-utils`, `libasound2-plugins`, no options, no sub-tool route and no `all` bundle), and this version shall change none of its members. | 08 Feature composition contract; tool-catalog@v1; v0 addons/tools/audio-voice.yaml | J-AU-05 |
| AU-005 | The manifest of `audio/voice` shall declare none of the members of `feature.mustNotDeclare` (no `containerEnv`, `mounts`, `ports`, `privileged`, `capAdd`, `securityOpt`, `init`, `entrypoint` and no lifecycle command), so that selecting the Feature installs client tools and creates no bridge, mount, listener or host request. | 13 (host authority); AC-AUDIO (Enabled client tooling honors install selection) | J-AU-05, J-AU-30 |
| AU-006 | Where a definition selects `audio/voice`, the environment shall hold all four packages, and where it does not, none of them, whatever other Features are selected; a v0 selection that disabled only some members shall install all of them or none. | tool-catalog@v1 (audio-voice atomic); AC-AUDIO | J-AU-05, J-AU-30 |

## Bridge recipes and the example

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-010 | aibox shall publish exactly the bridge recipes of `recipes` as the fixture files `fixtures/recipes/<id>.json`, each valid under `schemas/bridge-recipe.schema.json`, and shall offer no other route. | 08 (platform-qualified native environment/mount bridge); owner question Q1 | J-AU-03 |
| AU-011 | Each recipe shall set `containerEnv.PULSE_SERVER` and `containerEnv.AUDIODRIVER` to `pulseaudio`, and shall preserve the v0 default server `tcp:host.docker.internal:4714` and port 4714 in `tcp-host-docker` and `tcp-linux-engine`. | v0 config.rs default_pulse_server; generate.rs (PULSE_SERVER, AUDIODRIVER) | J-AU-03 |
| AU-012 | Each TCP recipe shall set `portsAttributes.<port>.onAutoForward` to `ignore` for its port, and the socket recipe shall set no `portsAttributes`. | v0 generate.rs (portsAttributes ignore, issue 11) | J-AU-03 |
| AU-013 | Only the recipe `tcp-linux-engine` shall add a `runArgs` member, the single value `--add-host=host.docker.internal:host-gateway`; the other recipes shall add none. | 04 (T04, T05 Docker Engine networking); v0 audio.md (Linux) | J-AU-03 |
| AU-014 | The recipe `socket-linux` shall mount the host socket `${localEnv:XDG_RUNTIME_DIR}/pulse/native` at `/run/user/1000/pulse/native`, set `PULSE_SERVER` to `unix:/run/user/1000/pulse/native`, and need no network listener; its cells shall be Linux cells only *(Q1)*. | AC-AUDIO (no broad unauthenticated listener); owner question Q1 | J-AU-03, J-AU-34 |
| AU-015 | Each recipe shall bind the project file `.devcontainer/audio/asound.conf` read-only at `/etc/asound.conf`, and that file shall be byte-equal to `fixtures/recipes/asound.conf` *(Q8)*. | v0 runtime_home.rs (.asoundrc); owner question Q8 | J-AU-03 |
| AU-016 | No recipe, example, plan or document of aibox shall contain a member of `bridge.forbidden` (a privileged container, added capability, security option, host network or IPC namespace, a device mount of `/dev/snd`, a cookie or credential value or mount, `auth-anonymous`, or the address range `0.0.0.0/0`). | 13 (no silent grant); AC-AUDIO (no broad unauthenticated listener) | J-AU-03, J-AU-11 |
| AU-017 | The example `examples/audio` shall have a `.devcontainer/devcontainer.json` whose audio members equal the recipe `tcp-host-docker` and which selects `audio/voice`, the file `.devcontainer/audio/asound.conf`, and no lifecycle command; the roadmap demo of V1-14 shall run `aibox inspect --context local --project examples/audio --format json` *(Q7)*. | roadmap V1-14 demo; owner question Q7 | J-AU-03, J-AU-04 |
| AU-018 | The snippets of the documentation pages for each target shall equal the members of the recipe that `targets.cells` names for that target. | 15 (documentation); AC-AUDIO | J-AU-13 |

## Inspection of the declaration

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-030 | Where a definition selects `audio/voice` or sets a member of `bridge.signals`, `inspect_workspace` and `aibox inspect --context local` shall add the configuration entry `devcontainer.audio` with the layer `project`, the source `.devcontainer/devcontainer.json`, the domain `native`, `redacted` false and `invocationOnly` false, and shall add it in no other case. | operation-core OPC-112 pattern; roadmap V1-14 demo | J-AU-04 |
| AU-031 | The value of the entry shall validate against `schemas/audio-inspection.schema.json` and equal, for each declaration of `fixtures/declarations`, the member `entry` of its `*.expected.json`. | roadmap V1-14 demo | J-AU-04 |
| AU-032 | aibox shall classify the route by `inspection.route` (`none`, `tcp`, `socket`, `unrecognized`) and shall parse `PULSE_SERVER` only in the two forms of `inspection.server` (`tcp:HOST[:PORT]` with the default port 4713, and `unix:/ABSOLUTE/PATH`). | v0 config.rs pulse_server; PulseAudio server syntax | J-AU-04 |
| AU-033 | The value of the entry shall hold no environment value except the string of `PULSE_SERVER` where it has a recognized form, no mount source and no option of a Feature. | 13 (secrets not in logs/guides); OPC-112 (without options or secrets) | J-AU-04 |
| AU-034 | aibox shall report exactly the findings of `inspection.findings` under the conditions that table states, as a sorted list of identifiers without prose. | 05 (distinguish missing host service from client misconfiguration) | J-AU-04 |
| AU-035 | aibox shall report the prerequisites of the route (`inspection.prerequisites`) as identifiers only, and `inspect_workspace` shall run no process, open no network connection, touch no audio device and read no file other than `.devcontainer/devcontainer.json`, so that the entry never states that a host prerequisite is met. | 13 (host authority); OPC-115; command-disposition (not false healthy results) | J-AU-04, J-AU-11 |
| AU-036 | The CLI and the MCP tool shall return the same entry for the same definition (OPC-116 applies), the result shall stay valid under the frozen result schemas, and the entries other than `devcontainer.audio` and the result for `examples/minimal` shall not change. | operation-core OPC-116; operator-interface OI-017 | J-AU-04 |

## The helper executable and container diagnostics

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-050 | aibox shall provide the executable `aibox-audio` with the commands of `executable.commands` and no other, run as the unprivileged container user inside the container or as the user on a host, and `aibox-audio --version` shall print one line `aibox-audio <version>` and exit 0 *(Q4)*. | command-disposition (doctor audio, apply audio); owner question Q4 | J-AU-12 |
| AU-051 | The container copy of `aibox-audio` shall be delivered only by the aibox-owned Feature `workspace/runtime` at `/usr/local/bin/aibox-audio` and the host copy only as a release asset with a published digest; `audio/voice` shall not carry it. | harness-state OQ-6 (workspace/runtime); 14 (release assets) | J-AU-12, J-AU-05 |
| AU-052 | `aibox-audio check` shall run the container checks of `diagnostics.container.checks` in the stated order, change nothing, and print a document that validates against `schemas/audio-diagnostics.schema.json` with `--format json` and the same facts in human form otherwise. | command-disposition (doctor audio: container checks inside) | J-AU-06, J-AU-12 |
| AU-053 | Where a required binary of `diagnostics.container.checks.client-binaries` is missing, `client-binaries` shall fail with the missing names and the diagnosis `client_missing`; where `PULSE_SERVER` is absent or unrecognized, `bridge-env` shall fail with the diagnosis `client_misconfigured`; an `AUDIODRIVER` other than `pulseaudio` shall make `bridge-env` warn. | AC-AUDIO (distinguish missing host service from client misconfiguration) | J-AU-06 |
| AU-054 | `server-reachable` shall run `pactl info` once with a limit of 5 seconds, pass with the flavor `pulseaudio` or `pipewire`, and otherwise fail with the diagnosis `host_service_unreachable` and the first matching cause of `diagnostics.causes` (`unknown` when none matches); it shall never print the output of the child. | v0 audio.rs check_connectivity; AC-AUDIO; 13 (redacted) | J-AU-06, J-AU-33 |
| AU-055 | `sink-present` shall fail with the diagnosis `host_service_no_device` where `pactl list short sinks` lists no sink; `source-present` shall warn where no source other than a monitor exists; `alsa-route` shall warn where `/etc/asound.conf` does not route the default PCM to `pulse`. | v0 doctor.rs (.asoundrc check) | J-AU-06 |
| AU-056 | aibox-audio shall derive the verdict, the diagnosis and the exit code by `diagnostics.verdict` (0 for `ready` and `ready_with_warnings`, 1 for `not_ready`, 3 for `incomplete`, 2 for a usage error) and shall report `ready` only where every required check passed and no requested test was skipped or failed. | command-disposition (explicit skipped/not-authorized findings, not false healthy results) | J-AU-06, J-AU-12 |
| AU-057 | A check that was not run shall have the status `skipped` with one reason of `diagnostics.reasons` (`not_requested`, `command_absent`, `not_authorized`, `prerequisite_failed`, `not_applicable`), and no other status shall carry a reason. | command-disposition | J-AU-06, J-AU-08 |
| AU-058 | With `--format json` aibox-audio shall write only the document to standard output and diagnostics of its own to standard error, shall use no terminal control sequence, and shall print no environment value other than the `PULSE_SERVER` string of a recognized form and no output of a child. | 10 (output channels); 13 | J-AU-12, J-AU-06 |

## Output and input tests

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-060 | aibox-audio shall play sound only with `--play`, then run `play -q -n synth 0.5 sine 440` once with a limit of 10 seconds, and shall otherwise report `output-play` as skipped with the reason `not_requested`. | AC-AUDIO (Test playback ... explicitly authorized) | J-AU-07 |
| AU-061 | aibox-audio shall read from the microphone only with `--input-test` and only after the user confirms on the controlling terminal; without a terminal it shall run no recording child and report `input-level` as skipped with the reason `not_authorized`; the test shall run `parec` for 2 seconds by default (`--seconds` 1 to 5) *(Q3, Q12)*. | AC-AUDIO (No silent microphone enablement); 13 | J-AU-07, J-AU-32 |
| AU-062 | aibox-audio shall hold the recorded samples in memory only, shall reduce them to the class `silent` (peak at most 3) or `signal`, and shall write no sample to a file, a log, a document, standard output or standard error, and shall delete no file other than its own; the document shall hold no audio bytes. | AC-AUDIO (no ... stored transcript/credential leak); 13 | J-AU-07, J-AU-32 |
| AU-063 | aibox-audio shall open no listener and make no network call of its own; it shall start only the children of `executable.children` with a fixed argument vector and no shell, the environment of `executable.environment`, and the limits of that table. | 13 (subprocesses); standard-security | J-AU-11, J-AU-09 |

## Host diagnostics

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-070 | `aibox-audio host check` shall run only on a host: where it detects a container (`/.dockerenv` or `/run/.containerenv`), it shall run no probe, report every check as skipped with the reason `not_authorized`, the verdict `incomplete`, the diagnosis `host_scope_refused` and exit 3. | command-disposition (container checks inside; host readiness checks outside); 11 | J-AU-08, J-AU-15 |
| AU-071 | `aibox-audio host check` shall run only the probes of `hostProbes` (fixed argument vectors, no shell, 5 seconds), none of which changes a service, a module, a file, a setting or a device, and shall read only the files of `hostProbes.files`. | 13 (host authority) | J-AU-09 |
| AU-072 | `aibox-audio host check` shall run the host checks of `diagnostics.host.checks` in the stated order for the route `tcp` (default) or `socket` (`--route`) and the port of `--port` (1024 to 65535, default 4714), and the port shall apply to every check. | v0 audio.rs (doctor audio ignored the --port value) | J-AU-08 |
| AU-073 | `server-installed` shall pass where `pactl` exists, `server-running` shall pass where `pactl info` succeeds and report the flavor `pulseaudio` or `pipewire`, so that PipeWire's PulseAudio server is accepted as v0 did. | v0 audio.rs check_pulseaudio_installed/running | J-AU-08 |
| AU-074 | For the route `tcp`, `tcp-module` shall fail with the diagnosis `tcp_module_missing` where `pactl list short modules` lists no `module-native-protocol-tcp`, and warn where its `port` differs from the requested port. | v0 audio.rs check_tcp_module | J-AU-08 |
| AU-075 | `tcp-exposure` shall classify the module's arguments by `diagnostics.host.exposure`: `open` (`auth-anonymous=1` or the ACL `0.0.0.0/0`) shall fail with the diagnosis `exposure_open`; `broad` (a prefix shorter than /16) and `cookie_only` (no ACL) shall warn; `scoped` shall pass. | AC-AUDIO (no broad unauthenticated listener); v0 manual docs (auth-anonymous=1) | J-AU-08 |
| AU-076 | `tcp-listening` shall read the listener with `ss -ltnH` or, where `ss` is absent, `lsof`, fail with the diagnosis `port_not_listening` where none exists, warn where the bind address is loopback only, and be skipped with the reason `command_absent` where neither tool exists. | v0 audio.rs check_port_listening | J-AU-08 |
| AU-077 | `persistence` shall read the user's `~/.config/pulse/default.pa` (or, where absent, the system file) and warn where no uncommented `module-native-protocol-tcp` line with the requested port exists; `autostart` shall read `launchctl list` on macOS only and warn where no PulseAudio agent is listed; `loopback-connect` shall run `pactl info` against `tcp:127.0.0.1:<port>` and warn on failure. | v0 audio.rs check_tcp_persistence, check_macos_launchd, check_connectivity | J-AU-08 |
| AU-078 | A host check shall report `ready` only where every required check passed and no check failed, and shall never report a skipped required check as passed. | command-disposition | J-AU-08 |
| AU-079 | aibox-audio host probes shall leave the host unchanged: the tree of the user's home, the output of `pactl list short modules` and the processes of the server shall be equal before and after, and no probe shall use a verb of `hostProbes.forbiddenVerbs`. | 13 (must not change host services without explicit external authorization) | J-AU-09, J-AU-35 |

## Host plans and absence of host setup

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-080 | `aibox-audio host plan --target T01..T06 [--server pulseaudio|pipewire] [--route tcp|socket] [--port N]` shall print the plan of `fixtures/host-plan` that matches the arguments, valid under `schemas/host-plan.schema.json`, with `execution` `never` and `executedByAibox` false in every step, and shall start no child, write no file and read no host state *(Q2)*. | command-disposition (apply audio: host setup guidance); owner question Q2 | J-AU-10 |
| AU-081 | Every plan step that changes the host shall have `changesHost` true and a `scope` of `user` or `system`, shall be an operator action, and shall have an undo step that names it in `undoes`. | 13; command-disposition (never available inside the container) | J-AU-10 |
| AU-082 | Every TCP plan shall bind the listener as the plan's `exposure.listener` states, restrict clients by an address ACL naming the loopback address or the container engine's subnet only, state who can reach the listener and that clients can play and record, and shall contain neither `auth-anonymous` nor a range of `bridge.forbidden` *(Q9)*. | AC-AUDIO; v0 apply audio (private ranges 172.16/12, 10/8, 192.168/16) | J-AU-10, J-AU-03 |
| AU-083 | A plan shall mark itself `verified` only for a cell that `targets.qualified` lists; every other plan shall carry `unverifiedUntil` `V1-22` and the documentation shall say so. | 04 (qualify each advertised combination with evidence) | J-AU-10, J-AU-13 |
| AU-084 | aibox shall provide no command, operation, MCP tool, resource or option that installs, starts, stops or configures a host audio service or writes a host file for audio: `aibox apply audio`, `aibox doctor audio`, any `audio` command of `aibox` and any audio tool or resource shall be absent, and the registries of `operator-interface@v1` shall stay unchanged. | command-disposition (apply audio: never available inside the container); operator-interface OI-006 | J-AU-11 |

## Authority, privacy and degradation

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-090 | Neither aibox, `aibox-audio`, the Feature, a recipe, the example nor a lifecycle command of aibox shall install, start, stop, reload, configure or persist a host audio service, load or unload a server module, edit a host file, create a launch agent or change a host audio policy; only a human operator acting outside aibox may follow a plan. | 13 (host authority); 11 (cannot create host services or alter host audio policy); F39 | J-AU-09, J-AU-10, J-AU-11 |
| AU-091 | aibox shall deliver no PulseAudio cookie, credential or token to the container and shall mount no cookie file. | 13 (auth tokens and audio sockets not copied); AC-AUDIO | J-AU-03, J-AU-11 |
| AU-092 | No audio data, transcript, cookie or secret shall be stored in an image layer, in Git, in a log, in telemetry, in a guide, in a document of aibox-audio or in evidence; evidence shall hold booleans, digests, counts, versions and fixed identifiers only. | 13; AC-AUDIO | J-AU-07, J-AU-32, J-AU-35 |
| AU-093 | The documentation shall state that the bridge gives every process in the container, including an AI agent, the playback and recording access of the host server; that the declaration of a bridge is not a security boundary; and that the host operator controls the server, its ACL and the operating system's microphone permission. | 13; 11 (a local agent cannot alter host audio policy); operator-interface OI-035 (candid boundary) | J-AU-13 |
| AU-094 | A missing, stopped or unreachable host bridge shall degrade audio only: the environment shall start, no lifecycle command of the recipes or the example shall depend on the server, and the other tools shall work. | 11 (A missing host bridge degrades the workspace rather than failing unrelated tools) | J-AU-15, J-AU-33 |

## Documentation

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-100 | The documentation shall contain the pages and sections of `docs.pages` under `docs.dir`, each section a heading whose anchor is the identifier with underscores replaced by hyphens, and the site shall build offline with no broken internal link. | 15 (documentation); roadmap V1-14 docs | J-AU-13 |
| AU-101 | The documentation shall give for each cell of `targets.cells` its runtime route, host server, recipe, extra declaration, host prerequisites, plan, and whether it is qualified. | 04 (T01 to T06); roadmap V1-14 docs (per supported target) | J-AU-13 |
| AU-102 | The troubleshooting page shall contain one row for each diagnosis class and cause of `diagnostics.classes` and `diagnostics.causes`, naming the check, the likely reason and the operator action; the privacy page shall state each fact of `docs.privacyFacts`. | 05 AC-AUDIO; roadmap V1-14 docs (privacy and troubleshooting) | J-AU-13 |

## v0 disposition

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-110 | `interfaces.json` `v0Disposition` shall give a disposition (`preserved`, `changed` or `dropped`) and a reason for every item of the v0 audio inventory (settings, environment, packages, files, mounts, commands, checks and documentation), and every `audio.*` and `container.audio.*` row of the configuration ledger and the rows `apply audio` and `doctor audio` of the command disposition shall resolve to one item. | feature-trace F39; ledger/v0-parity configuration; command-disposition | J-AU-14 |
| AU-111 | The mapping of `converter` (legacy `[audio]` and `[container.audio]` to the native declaration) shall be total over the four v0 members and shall be consumed by the migration of V1-20 as stated: `enabled` false maps to no audio members; `install` false maps to no Feature; `pulse_server` maps to `containerEnv.PULSE_SERVER`; `backend` is dropped *(Q11)*. | 19 (audio.*, container.audio.* are converter aliases); owner question Q11 | J-AU-14 |

## Host evidence

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-120 | Host evidence shall validate against `schemas/host-evidence.schema.json`: the qualified target, digests, versions, counts and the booleans of `evidence.facts`, `virtualDevices` true, `audioBytesStored` false and `canaryFound` false, and an operator's confirmation that the host is disposable. | 14 (verification and release); operator-interface host evidence pattern | J-AU-30, J-AU-31, J-AU-32, J-AU-33, J-AU-34, J-AU-35 |
| AU-121 | Host journeys shall run on `targets.qualified` only against a private PulseAudio instance with virtual devices that the journey starts under a temporary configuration directory, shall remove exactly the containers, images, volumes and server process they created by identifier, and shall claim nothing for a cell that `targets.qualified` does not list *(Q6)*. | 04 (qualification with evidence); owner question Q6 | J-AU-30, J-AU-31, J-AU-37 |
| AU-122 | Where a human runs the real-device journey J-AU-36 for a cell, the evidence shall record the cell, the runtime route, and whether playback was audible and the input level class was `signal`, as booleans and fixed identifiers. | AC-AUDIO (Test playback and explicitly authorized input on qualified host routes); 04 | J-AU-36 |
| AU-123 | Output over the TCP route shall reach the host server's virtual sink and input shall reach the container from the virtual source, as the journeys J-AU-31 and J-AU-32 measure; the same shall hold for the socket route (J-AU-34). | F39 (output/input); AC-AUDIO | J-AU-31, J-AU-32, J-AU-34 |
| AU-124 | `aibox-audio host check` and `host plan` run on the host against the private server shall return the verdicts and plan of `fixtures` for the same inputs and shall leave the host unchanged. | 13; command-disposition | J-AU-35 |
| AU-125 | Removing the Feature and the bridge members and rebuilding shall leave no audio package, variable, mount or port attribute in the container and no host change; the journeys shall clean up exactly what they created. | 11; AC-AUDIO (Disabled audio installs/opens nothing unexpected) | J-AU-37 |

## Coherence

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AU-140 | The specification shall be coherent: every schema valid Draft 2020-12 with an `$id` of this version, every fixture valid under its schema and every `invalid` fixture rejected, every golden equal to the reference model of `scripts/spec/audio_bridge_reference.py`, every requirement citing existing journeys and every journey cited, and `python3 .standards/standards.py check-specs --base origin/main` reporting no error under `spec/audio-bridge/`. | standard: specification layout | J-AU-01 |
