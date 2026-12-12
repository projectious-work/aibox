---
title: "Privacy and exposure"
description: "What the audio bridge gives to every process in the container, what aibox narrows, and what it never does."
weight: 30
---

# Privacy and exposure

## What the bridge exposes {#what-the-bridge-exposes}

A PulseAudio server cannot separate playback from recording: a client that may connect may do both.

- every process in the container, including an AI agent, can play and record through the bridge
- the declaration of a bridge is not a security boundary
- the host operator controls the server, its ACL and the operating system's microphone permission

Selecting the Features without a bridge exposes nothing: the clients have no server. Declaring a bridge gives the container the access of the server's ACL, and aibox cannot narrow what the server grants beyond what its plans and recipes set. `aibox inspect` reports the notice `bridge_exposes_input` for every recognized bridge so that this is visible where you look.

## Microphone {#microphone}

- aibox-audio records only with --input-test, tells you when it does, keeps nothing and reports a class; an agent may run the test, never silently, and the flag is not a security boundary

`aibox-audio check --input-test` prints one line to standard error before it reads (`aibox-audio: reading the microphone for N seconds; no audio is kept.`), reads the default source for 1 to 5 seconds (2 by default) only after the server, a real source and the default-source test passed, reduces the samples in memory to the class `silent` or `signal`, and writes no sample to a file, a log, a document or the screen. There is no terminal prompt: an agent that can run commands in the container can run the test, and an agent that can run `parec` directly needs no test at all. The real controls are the host server and the operating system's microphone permission.

## Listener and ACL {#listener-and-acl}

- the listener is restricted by address ACL; auth-anonymous and 0.0.0.0/0 are findings, not options
- aibox delivers no cookie and no credential

On Linux the plans bind the listener to the engine gateway address and allow the engine's subnet only; the socket route has no listener. On macOS the plans bind and allow the loopback address only, which every process on the Mac and every container of the runtime can reach. `aibox-audio host check` classifies the exposure of the server's TCP modules: anonymous access in any spelling or an all-addresses ACL (`0.0.0.0/0` or `::/0`) is `open` and fails; a range wider than /16 (IPv4) or /64 (IPv6) is `broad` and warns; no ACL is `cookie_only` and warns, because a container without the cookie is refused and aibox delivers none; narrower ranges are `scoped` and pass. With several listeners the worst counts.

## What aibox never does {#what-aibox-never-does}

- audio is off unless the Feature and the bridge are declared
- the diagnostics helper comes from the Feature audio/diagnostics

aibox does not install, start, stop, reload or configure a host sound server, load or unload a module, edit a host file, create a launch agent, or change volume, default device or any audio policy. It opens no listener of its own, stores no audio, transcript, cookie or secret in an image layer, in Git, in a log, in a document or in evidence, and registers no MCP tool or operator capability for audio. The helper starts only fixed argument vectors, with no shell and a minimal environment, and prints no output of a child.

## Agents in the container {#agents-in-the-container}

A local agent runs as the container user and can reach the bridge like any other process: it can play a sound, run `aibox-audio check --play` and, with `--input-test`, read the microphone while a notice goes to standard error. aibox cannot stop it from running `parec` or `pactl` itself. If you do not want an agent to hear your room, leave the bridge out of the definition, set the host server's ACL accordingly, or deny the microphone permission at the operating system. See [what a local agent can and cannot do](../harnesses/local-agent-limits.md) for the rest of the agent boundary.
