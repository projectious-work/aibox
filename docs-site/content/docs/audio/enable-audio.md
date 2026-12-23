---
title: "Enable audio"
description: "Select the audio Features, declare the bridge, pick the recipe for your target and check it."
weight: 10
---

# Enable audio

Audio is enabled only by native declarations in `.devcontainer/devcontainer.json`: the Feature references and the members `containerEnv`, `runArgs`, `mounts` and `portsAttributes`. aibox has no audio setting, no `customizations.aibox` member for audio, no command-line option and no MCP input for it.

## Select the feature {#select-the-feature}

Select the client tools:

```json
"features": {
  "ghcr.io/projectious-work/aibox-features/audio/voice:1": {}
}
```

The Feature installs `sox`, `libsox-fmt-pulse`, `pulseaudio-utils` and `libasound2-plugins` and nothing else. It starts no service and asks nothing of the host. Without a bridge it reports the notice `client_without_bridge`.

## Select the helper {#select-the-helper}

Add the diagnostics helper next to it:

```json
"features": {
  "ghcr.io/projectious-work/aibox-features/audio/voice:1": {},
  "ghcr.io/projectious-work/aibox-features/audio/diagnostics:1": {}
}
```

`audio/diagnostics` installs `/usr/local/bin/aibox-audio` and nothing else. It may be selected without `audio/voice`; the checks then report `client_missing`.

## Declare the bridge {#declare-the-bridge}

The bridge is four native members. Copy the file `.devcontainer/audio/asound.conf` from [`examples/audio`](https://github.com/projectious-work/aibox/blob/main/examples/audio/.devcontainer/audio/asound.conf) into your project; every recipe mounts it read-only at `/etc/asound.conf` so that ALSA applications use the PulseAudio protocol:

```
# aibox audio bridge: route ALSA applications to the PulseAudio protocol server.
pcm.!default {
  type pulse
}
ctl.!default {
  type pulse
}
```

Every recipe sets `PULSE_SERVER` and `AUDIODRIVER=pulseaudio` in `containerEnv`. A TCP recipe also sets `portsAttributes.<port>.onAutoForward` to `ignore`, so that the Dev Container tooling does not forward the audio port. No recipe contains a privileged flag, an added capability, a security option, a host network or IPC namespace, a device mount of `/dev/snd`, a cookie or the Docker socket.

## Pick the recipe {#pick-the-recipe}

There are exactly four recipes. Pick by the target of the machine that runs the container engine; the [target table](host-prerequisites.md#target-table) lists the cells.

`tcp-host-docker` for OrbStack and Docker Desktop on macOS (cells T01 to T03). It keeps the v0 default server `tcp:host.docker.internal:4714`:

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

`tcp-linux-engine` for Docker Engine on Linux (cells T04, T05). Only this recipe adds a `runArgs` value, because Docker Engine does not define `host.docker.internal` by itself:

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

`tcp-podman` for Podman (cell T06; untested until V1-22):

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

`socket-linux` for a Linux host: it mounts the directory `${localEnv:XDG_RUNTIME_DIR}/pulse` read-only at `/run/user/1000/pulse`, opens no network listener, and assumes that the container user id equals your user id (1000 in the aibox starters). It needs `XDG_RUNTIME_DIR` set in the environment of the tool that starts the container:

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

**Through aibox.** aibox does not pass `XDG_RUNTIME_DIR` to the Dev Container CLI ([variables of a definition](../lifecycle/approval.md#variables-of-a-definition)), so the reference in the recipe is read as empty and the mount would name `/pulse`. Write the directory of your user instead: `id -u` on the host prints the number that stands in `/run/user/<number>`. For the number 1000 the first mount is:

```json
"source=/run/user/1000/pulse,target=/run/user/1000/pulse,type=bind,readonly"
```

The bind of a host directory is a sensitive request, so `build` and `up` ask for your confirmation.

Each recipe lists the members to add; keep your other members. Leave out `runArgs` when it is empty. A TCP recipe for another port changes the port in `PULSE_SERVER` and in `portsAttributes` together; the recipes themselves keep 4714.

## Run diagnostics {#run-diagnostics}

Inside the container, with both Features selected:

```sh
aibox-audio check
```

The command runs eight checks, changes nothing and prints a verdict (`ready`, `ready_with_warnings`, `not_ready` or `incomplete`), a diagnosis class that says whose problem it is, and the exit code. Add `--format json` for the document. Two optional tests exist and neither runs by default:

```sh
aibox-audio check --play
aibox-audio check --input-test
```

`--play` plays a half-second tone once. `--input-test` reads the microphone for two seconds (`--seconds` 1 to 5), prints the line `aibox-audio: reading the microphone for N seconds; no audio is kept.` to standard error before it starts, keeps nothing and reports only the class `silent` or `signal`. Read [privacy and exposure](privacy.md) before you use it. On the host, `aibox-audio host check` is the read-only host counterpart; see the [diagnostics reference](diagnostics.md). Where the result is not `ready`, [troubleshooting](troubleshooting.md) has a row for each diagnosis.

## Disable audio {#disable-audio}

Remove both Feature references and every bridge member (`PULSE_SERVER` and `AUDIODRIVER` from `containerEnv`, the audio mounts, the `portsAttributes` entry and the `--add-host` value of `runArgs`), then rebuild. The rebuilt environment holds none of the four packages, no `/usr/local/bin/aibox-audio`, no audio variable, mount or port attribute. aibox leaves no inert packages in the base image. Nothing changes on the host: [undo the host steps](host-prerequisites.md#undo) yourself if you no longer need the sound server.

## Inspect {#inspect}

```sh
aibox inspect --context local --project examples/audio --format json
```

adds the configuration entry `devcontainer.audio` after `devcontainer.features`, only where the definition selects one of the Features or sets a bridge member. Its value lists the declared Feature references, the route (`none`, `tcp`, `socket` or `unrecognized`), the server string where it has a recognized form, the prerequisites as identifiers and the findings as a sorted list of identifiers:

| Finding | Severity | Meaning |
|---|---|---|
| `client_without_bridge` | notice | `audio/voice` is selected and no bridge is declared. |
| `bridge_without_client` | warning | a bridge is declared and `audio/voice` is not selected. |
| `server_unrecognized` | warning | `PULSE_SERVER` has neither the `tcp:` nor the `unix:` form that aibox recognizes. |
| `server_remote` | warning | the TCP host is not a local alias or loopback address. |
| `host_alias_needs_add_host` | notice | `host.docker.internal` is used without the `--add-host` value; needed on Docker Engine, not on OrbStack or Docker Desktop. |
| `port_forward_not_ignored` | notice | the audio port is not set to `onAutoForward: ignore`. |
| `server_unset` | warning | a socket mount exists and `PULSE_SERVER` is absent. |
| `socket_path_mismatch` | warning | the `unix:` path matches neither the mount target nor the mount target followed by `/native`. |
| `alsa_config_missing` | notice | no mount targets `/etc/asound.conf`. |
| `audio_driver_unset` | notice | `AUDIODRIVER` is not `pulseaudio`. |
| `diagnostics_helper_absent` | notice | `audio/voice` is selected and `audio/diagnostics` is not. |
| `bridge_exposes_input` | notice | every recognized bridge gives container processes playback and recording access to the host server. |
| `helper_without_client` | notice | `audio/diagnostics` is selected and `audio/voice` is not. |

The example project reports `bridge_exposes_input` and `host_alias_needs_add_host`: the second is expected on OrbStack and Docker Desktop and means the Docker Engine recipe on Linux. The entry never states that a host prerequisite is met; use `aibox-audio host check` on the host for that.
