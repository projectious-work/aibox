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
| T04 | Linux amd64 | Docker Engine | partly tested | tool catalog; environment lifecycle; command line and MCP server; harnesses; audio; third-party content Features |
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
| Terminal workspace | J-TW-24 to J-TW-26 | not run |
| Themes and prompts | J-TH-30 to J-TH-36 | not run |
| Previews and LaTeX | J-PV-30 to J-PV-38 | not run |
| Audio | J-AU-30 to J-AU-35, J-AU-37 | passed with a private PulseAudio server and virtual devices |
| Third-party content Features | J-PK-06, J-PK-07 | passed |
| Harness sidebar | J-SB-18 to J-SB-20 | not run |
| Diff review | J-RV-18 to J-RV-20 | J-RV-19 passed; J-RV-18 and 20 are repeated on the next candidate |

A journey that was not run says nothing about the function: the offline tests of each area, with stand-ins for the container engine, are recorded separately.

## Limits

- A remote container engine is refused. The engine must answer on a local Unix socket.
- The host programs are built for Linux and macOS. The preview, copy and sidebar programs run inside the container only.
- On macOS, two answers are open until the first run: which path the engine reports for a bind mount, and which host settings it adds to a container. If they differ from what aibox expects, `aibox up` stops with `postcondition_failed` and names both values.

The records are in [`evidence/v1`](https://github.com/projectious-work/aibox/tree/main/evidence/v1). The steps for a run on a Mac or on Linux arm64 are in the [host run sheet](https://github.com/projectious-work/aibox/blob/main/docs/engineering/v1-host-run-sheet.md).
