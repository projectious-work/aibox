# Audio bridge: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-14, "Restore optional audio". It applies the recommended option of every owner question (Q1 to Q12, below) and is not frozen.

## Goal

Restore, in the v1 architecture of native Dev Container files, what v0 offered for voice-capable tools: opt-in audio client tooling in the container, a bridge for output and input to the host's sound system, and diagnostics that tell a missing host service from a misconfigured client; while keeping every change to a host audio service outside aibox's authority. The roadmap demo is "an opt-in audio example reports its prerequisites and demonstrates available output/input without making audio mandatory".

Four facts shape the design.

1. **Client tooling is a Feature.** `audio/voice` already exists in `tool-catalog@v1` (four Debian packages, atomic). It installs clients and nothing else: no environment, mount, port or hook.
2. **The bridge is a native declaration.** The product description (08, 11, 19) puts the bridge into the definition: `containerEnv` (`PULSE_SERVER`, `AUDIODRIVER`), `portsAttributes`, an optional `runArgs` for Docker Engine and a read-only `asound.conf` mount. v1 ships these as four fixed recipes, a runnable example and per-target documentation. aibox adds no settings key (Q5) and no generator.
3. **Host service setup is not aibox's.** v0's `apply audio` installed software, edited the user's PulseAudio configuration and wrote a LaunchAgent. 13 and 11 forbid that. v1 prints the same steps as a plan that is never executed (Q2) and diagnoses the host read-only.
4. **Frozen contracts cannot move.** `operator-interface@v1` forbids a `doctor` command and new tools, so diagnostics come from a helper executable `aibox-audio` (Q4), like `aibox-harness`; the only change to an aibox result is one more configuration entry, `devcontainer.audio`, which the open `configuration` array already allows.

## What exists and what is new

| Area | Before V1-14 | This version |
|---|---|---|
| Client packages | Feature `audio/voice` (tool-catalog@v1) | unchanged; its manifest must declare no environment, mount or hook |
| Bridge | none | four recipes (`tcp-host-docker`, `tcp-linux-engine`, `tcp-podman`, `socket-linux`), the example `examples/audio`, snippets per target in the docs |
| Inspection | `devcontainer.config`, `devcontainer.features` | adds `devcontainer.audio` (route, server, findings, prerequisites as identifiers) |
| Container diagnostics | none | `aibox-audio check` with eight checks, a verdict, a diagnosis class and cause, optional `--play` and consented `--input-test` |
| Host diagnostics | v0 `doctor audio` | `aibox-audio host check` with the same checks plus exposure classification; read-only; refuses inside a container |
| Host setup | v0 `apply audio` (executes) | `aibox-audio host plan` (prints, undo steps, exposure statement) and documentation |
| Documentation | one v0 page | six pages: enable, host prerequisites per target, privacy, troubleshooting, diagnostics reference |

## v0 inventory and disposition (summary)

The full table, with reasons and the requirements that realize each row, is `interfaces.json` `v0Disposition`.

| v0 | v1 | Disposition |
|---|---|---|
| `[audio] enabled, install, backend, pulse_server`, `[container.audio]` | Feature selection plus native members; `pulse_server` becomes `containerEnv.PULSE_SERVER`; `backend` dropped; legacy table is a converter alias (V1-20) | changed (default server preserved) |
| `PULSE_SERVER`, `AUDIODRIVER=pulseaudio`, port auto-forward ignore | same members in each TCP recipe | preserved |
| `.asoundrc` per-file mount from `.aibox-home` | read-only `/etc/asound.conf` from a project file (Q8) | changed |
| addon `audio-voice`: sox, libsox-fmt-pulse, pulseaudio-utils, libasound2-plugins | Feature `audio/voice` | preserved (all or none) |
| packages stay in the image when audio is off | none without the Feature | changed |
| `doctor audio`: install, daemon, TCP module, persistence, listening, launchd, connectivity (port fixed at 4714) | host checks of the same names; `--port` honoured; skipped is never healthy | preserved, defects fixed |
| `apply audio`: brew install, default.pa edit, LaunchAgent, load-module | operator steps in a printed plan | changed (Q2) |
| ACL of three private ranges on all interfaces; manual docs with `auth-anonymous=1` | loopback plus engine subnet; open or broad exposure is a finding | changed (Q9) / dropped |
| Podman: "use the host IP" | recipe with `host.containers.internal`, unverified | changed (Q10) |
| OAuth callback note on the audio page | belongs to credential and harness pages | dropped |

## Exposure and privacy in one paragraph

A PulseAudio server over TCP lets any permitted client both play and record. Declaring the bridge therefore gives every process in the container, including an AI agent, access to the host's speakers and microphone, and the declaration is not a security boundary. aibox narrows what it can (ACL to the engine subnet, listener on the engine gateway on Linux, a socket route with no listener), never delivers a cookie, never records unless asked with `--input-test` and a typed confirmation, keeps no audio, and reports exposure the operator created (`auth-anonymous`, `0.0.0.0/0`) as a failure. The host operator, not aibox, controls the server, its ACL and the operating system's microphone permission. The documentation says all of this (AU-093).

## What V1-14 makes observable

| Observable | How |
|---|---|
| Audio is off by default and leaves no trace when removed | absence of `devcontainer.audio`; container facts in J-AU-02 and J-AU-37 |
| What a project declares and which operator prerequisites follow | `devcontainer.audio` in `aibox inspect` / `inspect_workspace` (identifiers only; never claims a prerequisite is met) |
| Whether the container side works, and if not, whose problem it is | `aibox-audio check`: class `client_missing`, `client_misconfigured`, `host_service_unreachable` (cause), `host_service_no_device` |
| Whether the host side is ready and not over-exposed | `aibox-audio host check` (read-only) |
| What the operator must do on each target | `aibox-audio host plan` and the host-prerequisites page |

## Boundaries and unverified premises

- Qualification covers `linux/amd64` with Docker and a private PulseAudio with virtual devices (Q6). macOS, arm64 and Podman recipes and plans are specified from v0 and vendor documentation and are marked unverified until V1-22. In particular: that OrbStack and Docker Desktop reach a host PulseAudio at `host.docker.internal` with the stated ACL, that `listen=` on the engine gateway works for the Docker bridge, that PipeWire's PulseAudio server accepts the drop-in of the T04 PipeWire plan, and that `host.containers.internal` works for rootless Podman.
- `pactl` message texts used by the cause table are matched case-insensitively as substrings (`diagnostics.causes`); an unmatched text becomes `unknown`, never a guess.
- The container uid of the starters is assumed to be 1000 for the socket route (`container-uid-matches-host` is a prerequisite identifier, not a check).
- `workspace/runtime` is introduced by `harness-state@v2` and a later tool-catalog version; this version only adds a file to what it installs.
- No Windows host, no remote daemon and no Kubernetes claim (04 T08, T09).

## Owner questions

Every decision that belongs to the owner is a question; the contract is written on option A of each. The questions with their full option text are in `/home/aibox/worktrees/reviews/v114-owner-questions.md`.

| # | Question | Options | Recommendation and why | Changes per other option | Affected |
|---|---|---|---|---|---|
| Q1 | Which bridge routes does v1 offer? | A. TCP on every cell plus a Unix-socket route on Linux cells.  B. TCP only (v0 parity).  C. Unix socket where possible, TCP only where the engine runs in a VM. | **A**: the socket route needs no network listener (AC-AUDIO: no broad unauthenticated listener) and is verifiable offline and on the qualified Linux host; TCP is the only route for macOS VM runtimes and keeps v0 parity. | B drops AU-014, recipe `socket-linux`, J-AU-34 and the `unix-socket` check; C changes the default recipe of T04 to `socket-linux`. | AU-010, AU-014, AU-123 |
| Q2 | Who sets up the host audio server? | A. The operator, following a printed, never-executed plan (`aibox-audio host plan`) and the documentation.  B. A bounded `aibox-audio host apply` that performs the plan after an explicit confirmation (the v0 `apply audio` behaviour, narrowed).  C. Documentation only, no plan output. | **A**: 13 and 11 forbid aibox from changing host services without explicit external authorization; a printed plan keeps v0's usability (exact commands) without aibox acquiring host write authority. B can follow as a separately authorized helper in a later version once its authorization model exists. | B adds a command, a confirmation and authorization model, host-writing tests and a new risk class; C removes AU-080 to AU-083 and J-AU-10. | AU-080 to AU-084, AU-090 |
| Q3 | Is audio input (microphone) part of the bridge? | A. Yes: the bridge carries both directions (the server decides); input is tested only on request, with a confirmation, and nothing is kept.  B. Output only: the plans and documentation configure playback, and the input test is dropped. | **A**: F39 and AC-AUDIO name output and input; voice tools need the microphone; PulseAudio over TCP cannot separate the directions in the declaration, so the honest course is to disclose that the bridge exposes both (privacy page) and to never record silently. | B removes AU-061, AU-062, J-AU-32 and the `input-level` check, and the privacy page would still have to say that the server exposes the microphone. | AU-061, AU-062, AU-093 |
| Q4 | How are diagnostics delivered? | A. A new executable `aibox-audio` (container copy through `workspace/runtime`, host copy as a release asset).  B. Commands of `aibox` (`doctor audio`, `audio check`), which needs `operator-interface@v2`, V1-16 and an MCP decision.  C. Documentation commands only, no executable. | **A**: operator-interface@v1 is frozen and forbids `doctor` and new tools; V1-16 owns the general `check_environment`; a helper like `aibox-harness` needs no change to frozen contracts, works inside the container where the client checks belong, and can later be folded into V1-16. | B moves AU-050 to AU-079 into an operator-interface@v2 change and adds MCP parity requirements; C drops the diagnostics requirements and the AC-AUDIO distinction between host service and client. | AU-050 to AU-079, AU-084 |
| Q5 | Where does the audio opt-in live? | A. Only in native declarations (Feature reference, `containerEnv`, `runArgs`, `mounts`, `portsAttributes`).  B. Also an aibox key `customizations.aibox.audio` (needs `workspace-customization@v2`). | **A**: 02 gives each setting one owner; audio install is a Feature and the bridge is a native declaration; an aibox key would duplicate both and need a frozen change. | B adds a v2 of workspace-customization, a schema member and converter targets. | AU-002 |
| Q6 | Which cells do the V1-14 host journeys qualify? | A. `linux/amd64+docker` (T04) against a private PulseAudio with virtual devices; T01 to T03, T05 and T06 are specified and documented but unqualified until V1-22.  B. A plus macOS arm64 with OrbStack and a real device (human).  C. All six cells. | **A**: consistent with V1-07 and V1-10 (OQ-3); virtual devices make the journeys unattended and repeatable; V1-22 owns cross-platform audio cells (F39 row). | B adds a human, real-device journey for T01 (J-AU-36) before V1-14 closes; C needs hardware that does not exist in the release hosts and delays V1-14. | AU-121, AU-083, AU-122 |
| Q7 | Which project is the V1-14 demo? | A. A new `examples/audio`; the roadmap demo `run` changes to it (as V1-07 and V1-10 did).  B. Turn audio on in `examples/customized`. | **A**: `customized` shows optional preferences with everything off by default; making audio active there contradicts "without making audio mandatory" and the off-by-default requirement AU-001. | B changes AU-001 (examples with audio) and J-AU-02 and the example `customized`. | AU-017 |
| Q8 | How does ALSA reach PulseAudio? | A. A project file `.devcontainer/audio/asound.conf` bind-mounted read-only at `/etc/asound.conf`.  B. `workspace/runtime` writes `/etc/asound.conf` when `audio/voice` is present.  C. Drop ALSA routing. | **A**: v0 mounted `.asoundrc` per file from `.aibox-home`, which v1 no longer has; a visible project file keeps the behaviour reviewable and does not couple two Features. | B couples a Feature to `audio/voice` presence and changes `workspace/runtime`; C removes AU-015, the `alsa-route` check and the finding `alsa_config_missing`. | AU-015, AU-055 |
| Q9 | How narrow is the default exposure? | A. Narrow: loopback plus the engine subnet in the ACL, and on Linux a listener bound to the engine gateway address only; `auth-anonymous` and `0.0.0.0/0` are findings.  B. v0 parity: ACL `127.0.0.1;172.16.0.0/12;10.0.0.0/8;192.168.0.0/16` on all interfaces. | **A**: AC-AUDIO forbids a broad unauthenticated listener; v0's ACL admits whole private ranges including the LAN; narrowing costs one read-only discover step. macOS plans still bind all interfaces with an ACL until V1-22 shows a narrower bind works there. | B changes AU-075 (`broad` threshold) and AU-082 and weakens the privacy statement. | AU-075, AU-082 |
| Q10 | Podman? | A. Document the cell `T06` with `host.containers.internal` and the socket route, marked unverified until V1-22.  B. Make no Podman audio claim. | **A**: 04 says Podman is not disposable optional parity; v0 only said "use the host IP"; an explicit unverified cell is more honest than silence. | B removes the recipe `tcp-podman`, the T06 plan and the Podman page section. | AU-010, AU-083, AU-101 |
| Q11 | How are legacy `[audio]` and `[container.audio]` converted? | A. As in `interfaces.json` `converter` (enabled to nothing or Feature plus recipe; install false to no Feature; pulse_server to `containerEnv.PULSE_SERVER`; backend dropped), executed by V1-20.  B. Do not convert; the user re-declares audio. | **A**: 19 treats them as converter aliases and requires recorded information loss; the mapping is total and small. | B removes AU-111 and the converter block; V1-20 reports audio as unconverted. | AU-111 |
| Q12 | How is the microphone test consented? | A. The flag `--input-test` plus a yes typed on the controlling terminal; no terminal means no test.  B. The flag only.  C. Never from inside the container (host-side test only). | **A**: an AI agent in the container can pass flags but a non-interactive shell cannot answer a terminal prompt, which stops accidental recording; it is a courtesy, not a boundary, and the docs say so (AU-093). | B removes the terminal rule of AU-061; C moves the input test to `host check` and drops it from the container executable. | AU-061 |

## Remaining open points

- The roadmap `V1-14` demo `run` still names `examples/customized`; implementing Q7 (A) edits `roadmap.yaml`, which is the owner's file.
- `aibox-audio` build, signing and release-asset naming follow the release engineering of V1-23; this version fixes only what the contract needs (a digest per asset).
- `docs-site` page files and `examples/audio` are implementation deliverables checked by J-AU-13, J-AU-03 and J-AU-04; none exists in this draft.
