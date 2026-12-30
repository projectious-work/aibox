---
title: Documentation
description: "v1 implementation status and the planned documentation surface."
weight: 10
---

# v1 documentation

The v1 lifecycle and MCP interfaces are not implemented yet. The former
v1-alpha how-to pages are withheld from the public site because they describe
an earlier design and contain instructions that do not work against the
current specification.

The source-built Go preview can already inspect a native project without a
container runtime; it is not yet an installable release. See the
[runnable preview and current limits](core-status.md) for the exact command.

The [tool catalog](tool-catalog.md) lists the optional tool Features, their
versions, removals and v0 compatibility notes.

[Supported targets](supported-targets.md) lists the host, runtime and architecture
combinations and what was tested on each.

Maintainers can read the [architecture](architecture/_index.md) of the v1
implementation: context, building blocks, crosscutting concepts, decisions
and risks.

As each implementation phase is completed, publish its reviewed user and
maintainer documentation here. Planned material remains separate from
instructions for released software. The phase graph is in the [canonical v1
roadmap](https://github.com/projectious-work/aibox/blob/main/roadmap.yaml).

For the current released aibox product, open the Releases menu and choose "Current: v0.x".

[Settings](settings.md) explains where the executable reads its process
settings and how to see which value won; [logging and redaction](logging.md)
covers the diagnostic events, the log file and what is redacted; and
[troubleshooting](troubleshooting.md) lists every rejection reason and how to
capture the diagnostics of `mcp serve` under systemd and launchd.

The [credentials](credentials/_index.md) section explains how to give a
workspace a credential with the native tools, one reviewed recipe per mode, and
how `aibox inspect --effective-config` lists the credential-bearing requests of
a project before you approve anything.

The [content products](content-features/_index.md) section explains how
processkit, or any other content product, is added as a third-party Dev
Container Feature, the contract that such a Feature follows, and how the v0
processkit keys map to v1.

The [audio](audio/_index.md) section explains the optional audio bridge: the
client and diagnostics Features, the recipe for each supported target, what the
host operator must provide, and the privacy limits of giving a container access
to the host's speakers and microphone.

The [terminal workspace](workspace/_index.md) section explains the opt-in Feature `workspace/terminal`: the tmux layouts and keymap, the header and status segments, attention signals from harnesses, terminal titles and `aibox refresh`.
