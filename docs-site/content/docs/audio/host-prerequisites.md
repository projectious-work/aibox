---
title: "Host prerequisites"
description: "What the host operator must provide for audio on each target, the plans aibox prints, and which cells are qualified."
weight: 20
---

# Host prerequisites

The container side is a declaration; the sound server on the host is not. aibox never installs, starts or configures it.

## Who does what {#who-does-what}

| Who | What |
|---|---|
| You, in the project | Select the Features, add the bridge recipe, rebuild. |
| aibox | Reports the declaration and its prerequisites as identifiers (`aibox inspect`), prints a host plan (`aibox-audio host plan`) and reads the host without changing it (`aibox-audio host check`). It runs no step of a plan and writes no host file. |
| The host operator (you or your administrator) | Installs and configures the sound server, restricts who may connect, and controls the operating system's microphone permission. Follows the plan outside aibox; every plan step that changes the host has an undo step. |

The prerequisites that `aibox inspect` names for the TCP route are `host-pulse-server`, `host-tcp-listener`, `host-acl-scoped`, `engine-reaches-host` and `host-audio-permission`. For the socket route they are `host-pulse-server`, `host-socket-present`, `container-uid-matches-host` and `host-audio-permission`. They are identifiers of conditions you own; `inspect` never states that one is met.

## Target table {#target-table}

Only cell T04 with PulseAudio, over TCP and over the socket, is qualified, on `linux/amd64` with Docker Engine and a private PulseAudio server with virtual devices. Every other cell is written from the v0 behaviour and vendor documentation and is untested until V1-22. A plan is marked verified only for a qualified cell, server and route; every other plan says `unverifiedUntil` V1-22.

| Cell | Host and runtime | Route | Host server | Recipe | Extra declaration | Host prerequisites | Plan | Qualified |
|---|---|---|---|---|---|---|---|---|
| T01 | macOS arm64, OrbStack | TCP via `host.docker.internal` | PulseAudio (Homebrew) | `tcp-host-docker` | none | the five TCP prerequisites | `aibox-audio host plan --target T01` | no, untested until V1-22 |
| T02 | macOS arm64, Docker Desktop | TCP via `host.docker.internal` | PulseAudio (Homebrew) | `tcp-host-docker` | none | the five TCP prerequisites | `aibox-audio host plan --target T02` | no, untested until V1-22 |
| T03 | macOS amd64, compatible Docker runtime | TCP via `host.docker.internal` | PulseAudio (Homebrew) | `tcp-host-docker` | none | the five TCP prerequisites | `aibox-audio host plan --target T03` | no, untested until V1-22 |
| T04 | Linux amd64, Docker Engine | TCP, or the socket | PulseAudio or PipeWire's PulseAudio server | `tcp-linux-engine`, or `socket-linux` | the `--add-host` value of `runArgs` (TCP); `XDG_RUNTIME_DIR` set (socket) | the five TCP prerequisites, or the four socket prerequisites | `aibox-audio host plan --target T04` (`--server pipewire`, `--route socket`) | yes for PulseAudio over TCP and over the socket; PipeWire is not exercised |
| T05 | Linux arm64, Docker Engine | TCP, or the socket | PulseAudio or PipeWire's PulseAudio server | `tcp-linux-engine`, or `socket-linux` | as T04 | as T04 | `aibox-audio host plan --target T05` (`--route socket`) | no, untested until V1-22 |
| T06 | Linux or macOS, Podman with a Compose provider | TCP via `host.containers.internal`, or the socket | PulseAudio | `tcp-podman`, or `socket-linux` | none for TCP; `XDG_RUNTIME_DIR` set (socket) | as T04 | `aibox-audio host plan --target T06` (`--route socket`) | no, untested until V1-22 |

The Debian container with local helpers (T07) runs the container checks only. A machine reached over SSH, Kubernetes, Windows native and Alpine make no audio claim.

## macOS {#macos}

OrbStack and Docker Desktop reach the host as `host.docker.internal`. The plan installs PulseAudio with Homebrew, creates `~/.config/pulse/default.pa` with the system defaults and a TCP module that listens on and allows only the loopback address, starts the server with the Homebrew service, and tells you where macOS asks for microphone permission. The loopback-only setup rests on the runtime forwarding container traffic to the host's loopback address, which is unverified until V1-22. Anyone on the Mac can use that listener, and so can every container of the runtime.

<!-- recipe: tcp-host-docker -->
```json
{
  "containerEnv": {
    "PULSE_SERVER": "tcp:host.docker.internal:4714",
    "AUDIODRIVER": "pulseaudio"
  },
  "runArgs": [],
  "mounts": [
    "source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly"
  ],
  "portsAttributes": {
    "4714": {
      "onAutoForward": "ignore"
    }
  }
}
```

```sh
aibox-audio host plan --target T01
```

The plan prints the steps, their scope (`user` or `system`) and an undo step for each change. Run `aibox-audio host check --port 4714` afterwards; on macOS a refused or ACL-denied connection is reported by the check `tcp-module`, never as a stopped server.

## Linux {#linux}

On Docker Engine the plan listens only on the container engine's gateway address and allows only the engine's subnet. A discover step prints both as one line `SUBNET GATEWAY`; you substitute them for the placeholders `<ENGINE_SUBNET>` and `<ENGINE_GATEWAY>`, which aibox never fills in itself because it reads no host state. The module line sits between `.nofail` and `.fail` so that an absent engine network cannot stop the sound server from starting.

TCP, Docker Engine:

<!-- recipe: tcp-linux-engine -->
```json
{
  "containerEnv": {
    "PULSE_SERVER": "tcp:host.docker.internal:4714",
    "AUDIODRIVER": "pulseaudio"
  },
  "runArgs": [
    "--add-host=host.docker.internal:host-gateway"
  ],
  "mounts": [
    "source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly"
  ],
  "portsAttributes": {
    "4714": {
      "onAutoForward": "ignore"
    }
  }
}
```

```sh
aibox-audio host plan --target T04
aibox-audio host plan --target T04 --server pipewire
aibox-audio host plan --target T04 --port 4800
```

PipeWire's PulseAudio server takes the drop-in of the PipeWire plan; that `pipewire-pulse` honours `listen` and `auth-ip-acl` there is unverified. A port other than 4714 changes the plan and adds a note step that tells you to update `PULSE_SERVER` and `portsAttributes` in the project definition; the recipes keep 4714.

Socket, no listener at all: the server's own socket is the bridge. It needs the server to run for your user, `XDG_RUNTIME_DIR` set where the container tool starts, and your user id equal to the container user's (1000 in the aibox starters). The mount is the directory, not the socket file, so that a server restart that recreates the socket stays reachable; it is read-only, so that no container process can delete or replace the socket.

<!-- recipe: socket-linux -->
```json
{
  "containerEnv": {
    "PULSE_SERVER": "unix:/run/user/1000/pulse/native",
    "AUDIODRIVER": "pulseaudio"
  },
  "runArgs": [],
  "mounts": [
    "source=${localEnv:XDG_RUNTIME_DIR}/pulse,target=/run/user/1000/pulse,type=bind,readonly",
    "source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly"
  ]
}
```

Through aibox, write the directory literally (`/run/user/<number>/pulse`, the number of `id -u`) in place of `${localEnv:XDG_RUNTIME_DIR}/pulse`; see [Enable audio](enable-audio.md).

```sh
aibox-audio host plan --target T04 --route socket
```

## Podman {#podman}

Podman is documented and untested until V1-22. The TCP recipe uses `host.containers.internal`; whether that name reaches the host from a rootless Podman network is unverified. The socket recipe is the same as on Docker Engine.

<!-- recipe: tcp-podman -->
```json
{
  "containerEnv": {
    "PULSE_SERVER": "tcp:host.containers.internal:4714",
    "AUDIODRIVER": "pulseaudio"
  },
  "runArgs": [],
  "mounts": [
    "source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly"
  ],
  "portsAttributes": {
    "4714": {
      "onAutoForward": "ignore"
    }
  }
}
```

```sh
aibox-audio host plan --target T06
aibox-audio host plan --target T06 --route socket
```

## Unqualified cells {#unqualified-cells}

The cells T01, T02, T03, T05 and T06, PipeWire on T04 and any real sound device are untested until V1-22. The unverified premises are: that OrbStack and Docker Desktop reach the host's loopback listener from a container; that `listen=` on the engine gateway works for the Docker bridge; that PipeWire's PulseAudio server accepts the drop-in; that `host.containers.internal` works for rootless Podman; that `.nofail` keeps PulseAudio starting when the engine network is absent; and that a Unix socket can be used through a read-only bind mount on every Linux filesystem. If a premise fails on your machine, `aibox-audio host check` and `aibox-audio check` say which check failed; they do not guess.

## Undo {#undo}

Every plan step that changes the host has an undo step that names it. They are printed with the plan, in the order to run them: for example restart the server after removing the lines, delete the lines from `~/.config/pulse/default.pa`, stop and remove the Homebrew service, and optionally uninstall PulseAudio. aibox never runs them; removing the bridge from your project does not touch the host either.
