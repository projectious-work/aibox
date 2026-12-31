---
title: "Supported targets"
description: "Host, container runtime and architecture combinations of aibox 1.x, what was tested on each, and what is still open."
weight: 28
---

# Supported targets

This page applies to aibox 1.x, which is in development and not released. aibox 1.0 supports Linux on amd64 and macOS on Apple silicon. A target counts as **qualified** only where a recorded run on that kind of machine passed. No target is fully qualified yet.

## Targets

| Cell | Host | Container runtime | Status | What a recorded run shows |
|---|---|---|---|---|
| T01 | macOS on Apple silicon | OrbStack | not tested | nothing yet |
| T02 | macOS on Apple silicon | Docker Desktop | not tested | nothing yet |
| T03 | macOS on Intel | compatible Docker runtime | not supported in 1.0 | nothing |
| T04 | Linux amd64 | Docker Engine | partly tested | tool catalog; environment lifecycle; command line and MCP server; harnesses; terminal workspace, themes, previews, sidebar and diff review except the steps for a person; audio; third-party content Features; doctor and guides |
| T05 | Linux arm64 | Docker Engine | partly tested | tool catalog only |
| T06 | Linux or macOS | Podman | not tested | nothing yet |
| T07 | Debian container, amd64 and arm64 | none, helpers in the container | partly tested | the tools of the catalog, inside the container |
| T08 | prepared machine over SSH | the engine of that machine | not tested | nothing; remote engines are refused |
| T09 | Kubernetes, Windows, Alpine | any | not supported | nothing |

The tool catalog ran on an amd64 machine that was translated on Apple silicon. The other Linux amd64 runs used a native amd64 cloud machine with Docker Engine 29.10.2.

## What was tested on Linux amd64

| Area | Host journeys | Status |
|---|---|---|
| Tool catalog | V1-05 suite | passed, sampled scope |
| Environment lifecycle | J-LC-30 to J-LC-42 | passed |
| Command line and MCP server | J-OI-30 to J-OI-36 | J-OI-30, 31, 34, 35 and 36 passed; J-OI-32 and 33 not run, they need a person at a terminal |
| Harnesses and private state | J-HS-10 to J-HS-17 | passed |
| Terminal workspace | J-TW-24 to J-TW-26 | J-TW-25 passed; J-TW-24 and 26 passed all automatic checks, steps for a person with Ghostty and a real Claude session are open |
| Themes and prompts | J-TH-30 to J-TH-36 | J-TH-30, 32 and 35 passed; J-TH-31 and 36 passed all automatic checks, steps for a person are open; J-TH-33 and 34 not run, they need a person |
| Previews and LaTeX | J-PV-30 to J-PV-38 | J-PV-30 to 35 and J-PV-38 passed; J-PV-36 and 37 passed all automatic checks, one step each for a person is open |
| Audio | J-AU-30 to J-AU-35, J-AU-37 | passed with a private PulseAudio server and virtual devices |
| Third-party content Features | J-PK-06, J-PK-07 | passed |
| Harness sidebar | J-SB-18 to J-SB-20 | J-SB-20 passed; J-SB-18 passed 9 of 10 checks, the last one waits for the steps for a person of the terminal workspace; J-SB-19 not run, it needs a person |
| Diff review | J-RV-18 to J-RV-20 | passed |
| Doctor and guides | J-DR-30 to J-DR-33, J-GD-30 to J-GD-32 | J-DR-30, 32, 33 and J-GD-30, 32 passed; J-DR-31 failed because the machine has cgroup v1 and doctor reads cgroup v2; J-GD-31 failed because a guide does not state the observed result yet |

A journey that was not run says nothing about the function: the offline tests of each area, with stand-ins for the container engine, are recorded separately.

## Limits

- The tmux workspace starts in about 4 seconds. On a heavily loaded machine the start can exceed its limit of 5 seconds and fail; start it again when the machine is idle.
- The resource check of `aibox doctor` needs a host with cgroup v2. With cgroup v1 it reports `unavailable`.
- A remote container engine is refused. The engine must answer on a local Unix socket.
- The host programs are built for Linux and macOS. The preview, copy and sidebar programs run inside the container only.
- On macOS, two answers are open until the first run: which path the engine reports for a bind mount, and which host settings it adds to a container. If they differ from what aibox expects, `aibox up` stops with `postcondition_failed` and names both values.

The records are in [`evidence/v1`](https://github.com/projectious-work/aibox/tree/main/evidence/v1). The steps for a run on a Mac or on Linux arm64 are in the [host run sheet](https://github.com/projectious-work/aibox/blob/main/docs/engineering/v1-host-run-sheet.md).
