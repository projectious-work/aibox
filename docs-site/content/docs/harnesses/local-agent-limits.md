---
title: "What a local agent can and cannot do"
description: "The authority of an agent that runs in the Dev Container, what aibox-harness does, and the host-only Cursor."
weight: 40
---

# What a local agent can and cannot do

A harness runs as the container user, inside the container, with the environment of that user plus `AIBOX_AGENT_HARNESS`.

## Authority model {#authority-model}

The local agent can edit the files of its project and run `aibox-harness` as the container user. It cannot start, stop, rebuild or remove the container, and no operator capability is registered for it. aibox reports the requests in the definition that would widen this as `authority` in `aibox inspect`: a broad bind mount, a runtime socket mount, a privileged container, a host namespace or a host hook. The count is 0 for the example project. Credentials are not delivered by aibox: it never transfers a host credential to a harness.

## No host access {#no-host-access}

No harness receives the Docker socket or a host credential. The container holds no `docker`, `podman` or `nerdctl` executable because of aibox, no operator MCP configuration and no host-management credential. `aibox-harness plan --probe` reports `runtime_endpoint_visible` when `DOCKER_HOST` or `CONTAINER_HOST` is set or a runtime socket exists in the container. `aibox-harness` opens no network connection, calls no container runtime and has no tmux or Docker code.

## What the launcher does {#what-the-launcher-does}

`aibox-harness launch` runs one harness from `/usr/local/bin/<binary>` with no argument and one added variable, `AIBOX_AGENT_HARNESS`; when that is not possible it prints a warning line and starts a shell. It never runs a copy from the home or from `PATH`. It deletes nothing and rewrites no state. `aibox-harness plan` reads the project definition only; `--probe` also runs `--version` of each selected harness once, with `PATH`, `HOME` and `LANG` only. `aibox-harness merge` writes only the project-scope files described in [MCP files and hooks](mcp-and-hooks.md). Installing a harness does not launch it.

## Host-only Cursor {#host-only-cursor}

Cursor is an editor on the host. It has no Feature, no executable in the container and no pane, and nothing here claims an in-container Cursor CLI. The files .cursor/mcp.json and .cursor/hooks.json are executed on the host by Cursor, not in the container; a merged Cursor entry runs on the host, with the authority of the host user. Review such an entry as a host command before you let `merge` write it.
