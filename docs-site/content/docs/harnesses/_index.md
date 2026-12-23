---
title: "Harnesses"
description: "The agent harnesses of an aibox v1 workspace: which are installed, which are launched, and where their private state lives."
weight: 35
---

# Agent harnesses in a Dev Container workspace

A harness is an agent command-line tool (Claude Code, Codex, pi and others) that you run inside the Dev Container. aibox v1 installs a harness as a pinned Feature, starts the harnesses you ask for in ordered panes, merges project-scope MCP and hook entries on request, and keeps every login and private file in the persistent home that the starter template mounts. It never copies a credential to a harness and never deletes state.

Supported hosts: Linux amd64 and macOS on Apple silicon; the harnesses are qualified on `linux/amd64` with Docker only, and other targets are untested until V1-22. macOS (OrbStack and Docker Desktop), `linux/arm64`, Podman and a remote daemon are untested.

The pages of this section: [selecting and launching](selection-and-launch.md), [login and private state](login-and-state.md), [MCP files and hooks](mcp-and-hooks.md) and [what a local agent can and cannot do](local-agent-limits.md). The example project is [`examples/harnesses`](https://github.com/projectious-work/aibox/tree/main/examples/harnesses).

## Catalog {#catalog}

Twelve identities exist: eleven run in the container and `cursor` is a host editor. A pinned version changes only with a new tool catalog version and a new version of the harness specification. The state directories are relative to the home of the container user. The upstream self-update switch column is information from the vendors, listed without a guarantee: aibox sets no environment variable that enables or disables a self-update.

| Harness | Name | Feature | Pinned version | Executable | State directories | Upstream self-update switch |
|---|---|---|---|---|---|---|
| `claude` | Claude Code | `ai/claude` | `2.1.308` | `/usr/local/bin/claude` | `~/.claude`, `~/.claude.json` | `DISABLE_UPDATES` (documented by Claude Code) |
| `codex` | OpenAI Codex CLI | `ai/codex` | `0.165.0` | `/usr/local/bin/codex` | `~/.codex` | none documented |
| `gemini` | Gemini CLI | `ai/gemini` | `0.66.0` | `/usr/local/bin/gemini` | `~/.gemini` | none documented |
| `aider` | Aider | `ai/aider` | `0.86.2` | `/usr/local/bin/aider` | `~/.aider` | none documented |
| `continue` | Continue CLI | `ai/continue` | `1.5.47` | `/usr/local/bin/cn` | `~/.continue` | none documented |
| `cursor` | Cursor (host editor) | none (host only) | none | none | none (host only) | none documented |
| `copilot` | GitHub Copilot CLI | `ai/copilot` | `1.0.105` | `/usr/local/bin/copilot` | `~/.copilot` | none documented |
| `opencode` | opencode (anomalyco) | `ai/opencode` | `1.19.5` | `/usr/local/bin/opencode` | `~/.config/opencode`, `~/.local/share/opencode`, `~/.local/state/opencode` | none documented |
| `hermes` | Hermes Agent | `ai/hermes` | `0.19.0` | `/usr/local/bin/hermes` | `~/.hermes` | none documented |
| `tau` | Tau | `ai/tau` | `0.3.13` | `/usr/local/bin/tau` | `~/.tau` | none documented |
| `vibe` | Mistral Vibe | `ai/vibe` | `3.0.3` | `/usr/local/bin/vibe` | `~/.vibe` | none documented |
| `pi` | pi coding agent | `ai/pi` | `1.8.0` | `/usr/local/bin/pi` | `~/.pi` | none documented |

`pi` is owned by this version of aibox (the Feature `ai/pi` installs `@earendil-works/pi-coding-agent` from a committed lockfile into a private tree, and `/usr/local/bin/pi` is a link into it). The Feature `workspace/runtime` installs the small `aibox-harness` program that launches and merges; no `ai/*` Feature installs it.

**Cursor is host-only.** It has no Feature, no executable in the container, no pane and no pinned version, and aibox claims no in-container Cursor CLI. The editor runs on the host and keeps its own state there.

Untested targets are marked: every row above is qualified on `linux/amd64` with Docker only.

## Statuses {#statuses}

`aibox inspect` reports a status for each harness that is installed or named. The entries are in catalog order, in `data.harnessState.harnesses`.

| Status | Meaning |
|---|---|
| `launchable` | The Feature is selected and the harness is requested. |
| `installed_not_launched` | The Feature is selected and the harness is not requested. |
| `requested_not_installed` | The harness is requested and its Feature is not selected; its pane starts a shell with a warning. |
| `not_requested` | The harness is named, not installed and not requested. |
| `host_only` | `cursor`, named. It never has a pane. |

## Install versus launch {#install-versus-launch}

Installing a harness does not launch it. A harness is installed when `features` of `devcontainer.json` selects its Feature, and it is launched only when `customizations.aibox.harnesses` names it in `order` or enables it under `launch`. Without a `harnesses` section no pane exists, whatever is installed. A rebuild installs the pinned version again; the pinned executable in `/usr/local/bin` is the one that runs.
