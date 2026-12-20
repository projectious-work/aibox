---
title: "Use audio in the workspace"
description: "Enable the optional audio bridge, check the container and host prerequisites with the audio helper and know what doctor does not probe."
weight: 120
---

# Use audio in the workspace

## applies-to

This guide applies to aibox 1.x. Audio is optional and is enabled only by native declarations in `.devcontainer/devcontainer.json`: the audio Features and the members `containerEnv`, `runArgs`, `mounts` and `portsAttributes`. aibox has no audio setting, option or tool. Doctor never reads an audio device; its finding `audio.delegated` only points you to the audio helper that runs inside the workspace. Actor: the user edits the files named in this guide.

## prerequisites

- A host that runs a PulseAudio or PipeWire server that the container can reach; the [target table](../audio/host-prerequisites.md) lists the host targets and what to prepare on each.
- The pinned Dev Container CLI to rebuild the container.
- The file `.devcontainer/audio/asound.conf` of your project, copied from the example project `examples/audio`.

## procedure

1. In `.devcontainer/devcontainer.json` select the client tools and the helper in `features`: the Features `audio/voice` and `audio/diagnostics` of the aibox Feature registry.
2. Copy `examples/audio/.devcontainer/audio/asound.conf` to `.devcontainer/audio/asound.conf` in your project.
3. Pick the recipe for your host from [Enable audio](../audio/enable-audio.md) and copy its four members (`containerEnv`, `runArgs`, `mounts`, `portsAttributes`) into `.devcontainer/devcontainer.json`.
4. Rebuild the container with the Dev Container CLI.
5. Inside the container, check the bridge:

   ```text
   aibox-audio check
   ```

6. Add `--play` to hear a short tone, or `--input-test` to read the level of the microphone for a few seconds; both are skipped unless you ask.
7. On the host, `aibox-audio host plan --target T01` prints the steps to follow and changes nothing; the host check refuses to run inside a container.
8. Run doctor from the project. `audio.delegated` is an information finding that says doctor read no audio device:

   ```sh
   aibox doctor --context local --project . --format json
   ```

## validation

- `aibox-audio check` passes its required checks: client binaries, the bridge environment, a reachable server and a sink.
- Doctor reports `audio.delegated` as `skipped` with the reason `delegated` for each selected audio Feature, and as `skipped` with the reason `not_applicable` where none is selected; it is of severity `info` and never changes the exit code.
- The change needs a rebuild of the container; it is not live.
- Expected result: `aibox-audio check` passes its required checks after the rebuild and doctor shows `audio.delegated` without any change of the exit code.

## undo

Remove the two Features and the four native members from `.devcontainer/devcontainer.json`, delete `.devcontainer/audio/asound.conf` and rebuild. Host settings that you made for the bridge are yours to revert; aibox changes none of them.

## related

- [Diagnose a workspace with doctor](doctor.md)
- [Select, version and disable optional tools](tools.md)
