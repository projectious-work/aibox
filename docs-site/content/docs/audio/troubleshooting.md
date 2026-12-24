---
title: "Troubleshooting"
description: "Read the verdict of aibox-audio, tell a missing host service from a misconfigured client, and fix the usual audio problems."
weight: 40
---

# Troubleshooting audio

## Read the verdict {#read-the-verdict}

`aibox-audio check` (in the container) and `aibox-audio host check` (on the host) print a verdict, a diagnosis and one result per check. The diagnosis is the class of the first failed check, and its `cause` is a fixed word, never the text of the failing program.

| Verdict | Meaning | Exit code |
|---|---|---|
| `ready` | every required check passed, nothing warned, no requested test was skipped | 0 |
| `ready_with_warnings` | nothing failed; at least one check warned | 0 |
| `not_ready` | a check failed; the diagnosis names the class of the first failure | 1 |
| `incomplete` | nothing failed, but a required check or a requested test was skipped | 3 |

A usage error exits 2. A skipped check always carries one reason: `not_requested`, `command_absent`, `not_authorized`, `prerequisite_failed` or `not_applicable`. A skipped required check is never reported as passed. The diagnosis classes tell you whose problem it is: the client in the container (`client_missing`, `client_misconfigured`), the host service (`host_service_unreachable` and its cause, `host_service_no_device`) or the host setup (the classes of `host check`).

| Class | Check | Likely reason | What to do |
|---|---|---|---|
| `none` | none | nothing failed | read the warnings, if any |

## Client problems {#client-problems}

These come from `aibox-audio check` and concern the container.

| Class | Check | Likely reason | What to do |
|---|---|---|---|
| `client_missing` | `client-binaries` | `pactl`, `parec`, `sox`, `play` or the ALSA pulse plugin is not installed; `detail.missing` names them | select the Feature `audio/voice` and rebuild |
| `client_misconfigured` | `bridge-env` | `PULSE_SERVER` is not set in the container | add the recipe's `containerEnv` and rebuild; `aibox inspect` shows the declared bridge |
| `output_failed` | `output-play` | the test tone exited with an error or took more than 10 seconds | check the sink on the host (`pactl list short sinks` in the container) and the volume and mute state of the host device |
| `input_failed` | `input-level` | the recording exited with an error or produced no sample in time | check that a real source exists on the host and that the operating system allows the server to use the microphone |
| missing diagnostics helper | none; `aibox-audio` is not found | the Feature `audio/diagnostics` is not selected, and `aibox inspect` reports `diagnostics_helper_absent` | select the Feature and rebuild |

A `bridge-env` warning means `PULSE_SERVER` has a form that aibox does not recognize (only `tcp:`, `tcp4:`, `tcp6:` with a host and an optional port, and `unix:/ABSOLUTE/PATH` are) or `AUDIODRIVER` is not `pulseaudio`. The later checks tell the truth about the server. An `alsa-route` warning means `/etc/asound.conf` does not route `pcm.!default` to the pulse plugin; mount the project file `.devcontainer/audio/asound.conf` read-only at `/etc/asound.conf`.

## Host service problems {#host-service-problems}

`host_service_unreachable` means the container reached for the server and did not get an answer. The cause is the first matching row below; text that matches nothing is `unknown`, never a guess.

| Cause | Check | Likely reason | What to do |
|---|---|---|---|
| `timeout` | `server-reachable`, `sink-present` or `source-present` | the server did not answer in 5 seconds: the address is silently dropped, the server is hung or the host is suspended | check the host address and any firewall; run `aibox-audio host check` on the host |
| `access_denied` | `server-reachable` | the server refused the client: no cookie, or the ACL does not allow the container's address | check the host ACL against the engine subnet; aibox delivers no cookie, so the ACL is the way in |
| `connection_refused` | `server-reachable` | nothing listens at that address and port: the server is stopped, the TCP module is not loaded, or the port differs | start the server, load the module, or fix the port in `PULSE_SERVER` and `portsAttributes` |
| `name_not_resolved` | `server-reachable` | the host name in `PULSE_SERVER` does not resolve inside the container | on Docker Engine add `--add-host=host.docker.internal:host-gateway`; on Podman use `host.containers.internal` |
| `socket_missing` | `server-reachable` | the Unix socket path does not exist inside the container | check the mount of `${localEnv:XDG_RUNTIME_DIR}/pulse` and that the server runs for the user that started the container |
| `connection_terminated` | `server-reachable` | the server closed the connection at once, often an address ACL refusal | check that the ACL names the engine subnet (Linux) or the loopback address (macOS) |
| `unknown` | `server-reachable` | the failure text matches no listed cause | run `pactl info` yourself in the container and read the message |

| Class | Check | Likely reason | What to do |
|---|---|---|---|
| `host_service_unreachable` | `server-reachable`, `sink-present`, `source-present` | see the causes above | follow the row of the cause |
| `host_service_no_device` | `sink-present` | the server runs and has no playback device | load a sink on the host (a real device, or `module-null-sink` for tests) |

The host-side classes come from `aibox-audio host check`, run on the host:

| Class | Check | Likely reason | What to do |
|---|---|---|---|
| `host_scope_refused` | all | `host check` was run inside a container | run it on the host; inside the container use `aibox-audio check` |
| `host_tools_missing` | `pactl-present` | `pactl` is not on the host's `PATH` | install the PulseAudio client tools |
| `server_not_running` | `server-running` | the server is stopped, or its socket is absent | start the server for your user (see the plan of your target) |
| `tcp_module_missing` | `tcp-module` | the server runs without `module-native-protocol-tcp`, or the module list could not be read | add the module line of the plan and restart the server |
| `port_not_listening` | `tcp-listening` | the module is loaded but nothing listens on the requested port | check `port=` of the module line and the `--port` of the check |
| `socket_missing` | `unix-socket` | the route is `socket` and `${XDG_RUNTIME_DIR}/pulse/native` does not exist | start the server for your user; see the [target table](host-prerequisites.md#target-table) |
| `acl_refuses_loopback` | `tcp-module` | on macOS the server answered the loopback connection with access denied or terminated it | allow `127.0.0.1` in `auth-ip-acl` of the module line |

## Exposure findings {#exposure-findings}

| Class | Check | Likely reason | What to do |
|---|---|---|---|
| `exposure_open` | `tcp-exposure` | a TCP module allows anonymous access (any true spelling of `auth-anonymous`) or an all-addresses ACL (`0.0.0.0/0` or `::/0`); anyone who can reach the port can play and record | remove the setting and use the narrow ACL of the plan; this is a failure, not an option |

`broad` (a range wider than /16 for IPv4 or /64 for IPv6) and `cookie_only` (no ACL) warn. The check `tcp-listening` warns on Linux when the listener binds only a loopback address, because a container cannot reach it; on macOS that is expected. The check `loopback-connect` warns when the host's own loopback connection fails.

## No sound {#no-sound}

Run `aibox-audio check --play`. If `output-play` passes and you hear nothing, the host is the problem: the sink the server plays to may be a null device, the output may be muted, or another default sink may be selected. `pactl info` in the container shows the server's default sink name. If `output-play` fails, read the row for `output_failed` above. If `sink-present` passes with a count of 1 and the sink is a monitor or a virtual device, that is what the host exposes.

## Choppy sound {#choppy-sound}

Stutter on the TCP route usually comes from the host: a busy machine, a sink with a small buffer, or a network path between the container VM and the host. Try the socket route on Linux, which has no network hop, or stop other heavy work. aibox does not tune the server.

## XDG runtime dir unset {#xdg-runtime-dir-unset}

| Class | Check | Likely reason | What to do |
|---|---|---|---|
| `XDG_RUNTIME_DIR` unset | `server-running` (host), or the mount `${localEnv:XDG_RUNTIME_DIR}/pulse` (socket recipe) | the tool that starts the container, or the shell that runs `aibox-audio host check` on Linux, has no `XDG_RUNTIME_DIR`; the socket path cannot be formed | log in through a session that sets it (it is `/run/user/<uid>` on systemd systems), or export it before starting the Dev Container tool; the host check is skipped with `prerequisite_failed` until then |

Through aibox the variable never reaches the Dev Container CLI, also where your shell has it set: write the directory literally, as [Enable audio](enable-audio.md) shows.

## Server restart {#server-restart}

| Class | Check | Likely reason | What to do |
|---|---|---|---|
| server restarted | `server-reachable` after it passed earlier | the host's PulseAudio restarted; a TCP connection is made anew by each command, so a new `aibox-audio check` usually passes; a running audio program may need to reconnect | rerun the command; on the socket route the mounted directory stays valid because it holds the socket, not a file that a restart replaces |

If a restart keeps the server away, `aibox-audio host check` shows `server_not_running` or `tcp_module_missing`; on systemd hosts a socket-activated server may start when a client first connects, which is the host's own configuration and not aibox.
