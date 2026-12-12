---
title: "Audio"
description: "Optional audio in an aibox v1 workspace: client tools, a bridge to the host's sound server, diagnostics, and what stays with the host operator."
weight: 36
---

# Audio in a Dev Container workspace

Audio is optional and off by default. A voice-capable tool in the container (a speech tool, a recorder, an agent that plays a sound) needs client tools and a route to a sound server on the host. aibox v1 offers both as native Dev Container declarations: two opt-in Features, four fixed bridge recipes, a diagnostics helper and a printed host plan. It sets up nothing on the host.

The pages of this section: [enable audio](enable-audio.md), [host prerequisites per target](host-prerequisites.md), [privacy and exposure](privacy.md), [troubleshooting](troubleshooting.md) and the [diagnostics reference](diagnostics.md). The example project is [`examples/audio`](https://github.com/projectious-work/aibox/tree/main/examples/audio).

Supported hosts: only Linux amd64 with Docker Engine is qualified, against a private PulseAudio server with virtual devices. macOS, Linux arm64 and Podman recipes and plans are written from the v0 behaviour and the vendors' documentation and are untested until V1-22.

## Overview {#overview}

The roadmap demo is `aibox inspect --context local --project examples/audio --format json`. It reports the declared bridge and the operator prerequisites that follow from it as identifiers, and it never claims that a prerequisite is met: `inspect` runs no process, opens no connection and touches no audio device.

Audio has four parts, and each is separate from the others.

1. The Feature `audio/voice` installs the client tools.
2. The Feature `audio/diagnostics` installs the helper `aibox-audio`.
3. A bridge recipe, which you copy into `.devcontainer/devcontainer.json`, points the clients at the host's sound server.
4. A host sound server, which you or your operator set up outside aibox, following [the host prerequisites](host-prerequisites.md).

A missing, stopped or unreachable host bridge degrades audio only: the environment still starts, no lifecycle command waits for the server, and the other tools work.

## What is installed {#what-is-installed}

| Feature | Reference | Installs |
|---|---|---|
| `audio/voice` | `ghcr.io/projectious-work/aibox-features/audio/voice:1` | the Debian packages `sox`, `libsox-fmt-pulse`, `pulseaudio-utils` and `libasound2-plugins`, which provide `sox`, `play`, `rec`, `pactl`, `parec`, `paplay` and the ALSA pulse plugin. All four or none. |
| `audio/diagnostics` | `ghcr.io/projectious-work/aibox-features/audio/diagnostics:1` | one executable, `/usr/local/bin/aibox-audio`, built from this repository for your architecture and verified against a checksum list before it is installed. |

Neither Feature sets an environment variable, a mount, a port, a privileged flag or a lifecycle command. The helper comes from the Feature `audio/diagnostics`, not from `audio/voice`; where `audio/voice` is selected without it, `aibox inspect` reports the notice `diagnostics_helper_absent`.

## What is not {#what-is-not}

aibox does not install, start, stop, reload or configure a sound server on your host, does not load a server module, edit a file outside your project, create a launch agent or service unit, change volume or default devices, or deliver a PulseAudio cookie or credential to the container. There is no `aibox apply audio`, no `aibox doctor audio` and no MCP tool for audio: the v0 commands of those names are gone. The host steps are an [operator plan](diagnostics.md#host-plan) that `aibox-audio host plan` prints and that you run yourself, with an undo step for every change.

Real sound hardware is not part of the V1-14 qualification; real-device cells belong to V1-22.
