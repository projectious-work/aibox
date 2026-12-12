---
title: "Diagnostics reference"
description: "The commands, checks, exit codes and document of aibox-audio."
weight: 50
---

# Diagnostics reference

`aibox-audio` has four commands and no other. It runs as the invoking user, never needs privilege, opens no listener, dials nothing itself and starts only the fixed argument vectors listed here, with no shell, with `LC_ALL=C`, a private temporary `HOME` and `XDG_CONFIG_HOME` that it creates and removes, and only `PATH`, `XDG_RUNTIME_DIR`, `AUDIODRIVER` and (in the container) `PULSE_SERVER` from your environment. `aibox-audio --version` prints one line, `aibox-audio <version>`. The container copy comes from the Feature `audio/diagnostics`; the host copy is a release asset with a published digest (the first one is published by V1-23).

## Check {#check}

```sh
aibox-audio check [--play] [--input-test] [--seconds N] [--format json|human]
```

Runs eight checks in order inside the container and changes nothing:

| Check | Required | Passes when |
|---|---|---|
| `client-binaries` | yes | `pactl`, `parec`, `sox` and `play` are on `PATH` and the ALSA pulse plugin exists |
| `bridge-env` | yes | `PULSE_SERVER` is set (warns on an unrecognized form or an `AUDIODRIVER` other than `pulseaudio`) |
| `server-reachable` | yes | `pactl info` answers within 5 seconds; reports the flavor `pulseaudio` or `pipewire` |
| `sink-present` | yes | `pactl list short sinks` lists a sink |
| `source-present` | no | a source that is not a monitor exists (warns otherwise) |
| `alsa-route` | no | `/etc/asound.conf` routes `pcm.!default` to the pulse plugin (warns otherwise) |
| `output-play` | no | with `--play`: `play -q -n synth 0.5 sine 440` exits 0 within 10 seconds |
| `input-level` | no | with `--input-test`: the default source delivers a `signal`; `silent` warns |

Both optional tests are skipped with the reason `not_requested` unless asked for. `--input-test` runs only after `server-reachable` and `source-present` passed and the default source is not a monitor; otherwise it is skipped with `prerequisite_failed`. `--seconds` is 1 to 5 (default 2). The notice line goes to standard error before the microphone is read.

## Host check {#host-check}

```sh
aibox-audio host check [--route tcp|socket] [--port N] [--format json|human]
```

Runs on a host only: where it finds `/.dockerenv` or `/run/.containerenv` it runs no probe, reports every check as skipped with `not_authorized`, the verdict `incomplete` and the diagnosis `host_scope_refused`, and exits 3. Otherwise it runs read-only probes (`pactl info`, `pactl list short modules`, `ss -ltnH`, `lsof -nP -iTCP:<port> -sTCP:LISTEN`, `launchctl list`, `pgrep -x pulseaudio`), each with an explicit server address so that libpulse never starts a server, and reads only the server configuration files. `--port` is 1024 to 65535 (default 4714) and applies to every check.

| Check | Required | What it looks at |
|---|---|---|
| `pactl-present` | yes | `pactl` is on `PATH` |
| `server-running` | yes | a server answers (Linux) or a `pulseaudio` process exists (macOS, TCP route) |
| `tcp-module` (`unix-socket` for the socket route) | yes | the TCP module is loaded, on the requested port; or the socket exists |
| `tcp-exposure` | TCP route | the worst class of all TCP modules: `scoped`, `cookie_only`, `broad` or `open` |
| `tcp-listening` | TCP route | something listens on the port; the bind class `any`, `loopback` or `specific` |
| `persistence` | no | the user's `default.pa` loads the module on the requested port |
| `autostart` | no | macOS only: a PulseAudio launch agent is listed |
| `loopback-connect` | no | Linux only: `pactl info` over the loopback address works |

Where the Linux socket is absent on the TCP route the check fails without connecting; where a socket-activated server could start on a connection, that is the host's own configuration and not the probe.

## Host plan {#host-plan}

```sh
aibox-audio host plan --target T01..T06 [--server pulseaudio|pipewire] [--route tcp|socket] [--port N] [--format json|human]
```

Prints the steps an operator follows. It starts no child, writes no file, reads no host state and contacts nothing; every step has `executedByAibox` false. T01 to T03 have the PulseAudio TCP plan; T04 to T06 are chosen by `--server` (default `pulseaudio`) and `--route` (default `tcp`). A combination without a plan, an unknown target, a port outside 1024 to 65535 and `--port` with the socket route are usage errors (exit 2). Placeholders (`<ENGINE_SUBNET>`, `<ENGINE_GATEWAY>`) stay literal and a discover step prints their values. Each plan states its exposure: who can reach the listener and that clients can play and record. Plans carry `verified` true only for T04 with PulseAudio; all others say `unverifiedUntil` V1-22.

## Exit codes {#exit-codes}

| Code | Meaning |
|---|---|
| 0 | `ready` or `ready_with_warnings`; a plan was printed; `--version` |
| 1 | `not_ready` |
| 2 | usage error: unknown option, a bad port or number of seconds, an unknown target, a combination without a plan |
| 3 | `incomplete` |

## Document {#document}

With `--format json` standard output holds exactly one JSON document and nothing else, with no terminal control sequence; diagnostics of `aibox-audio` itself go to standard error. The document has `schemaVersion` `aibox.audio-diagnostics/v1`, `scope` (`container` or `host`), `route` (`tcp`, `socket` or `unknown`), `verdict`, `diagnosis` (`class` and `cause`), `checks` (`id`, `status`, `required`, an optional `reason` on skipped checks and an optional `detail` of identifiers and counts), `summary` and `optionalTests`. It never holds the output of a child, an environment value other than a recognized `PULSE_SERVER` string, or any audio. The human form (the default) carries the same facts as text.
