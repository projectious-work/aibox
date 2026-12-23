---
title: "Environment lifecycle"
description: "Build, start, stop, attach to and remove exactly the Dev Container environment of a project, with explicit approval and a recoverable record."
weight: 25
---

# Environment lifecycle

aibox v1 builds, starts, stops, attaches to, removes and rebuilds the Dev Container environment of one project. It does this by delegating to the pinned Dev Container CLI 0.89.0 and to the container engine named in your operator policy. aibox does not resolve definitions, install Features, build images or create containers itself, and it never runs a command that a request did not name.

The pages of this section:

- [Commands](commands.md): the CLI commands, the input digest and the MCP tools.
- [Retention](retention.md): what `stop`, `remove` and `rebuild` keep, and the single purge of the home volume.
- [Recovery](recovery.md): partial results, `operation status`, stale records and the refusals `identity_changed` and `busy`.
- [Approval](approval.md): the policy file, `--yes`, MCP grants, host hooks and sensitive requests.
- [Compose](compose.md): environments that use `dockerComposeFile`.

## Try it on a disposable host

aibox 1.0 supports Linux on amd64 and macOS on Apple silicon. Qualification is `linux/amd64` with Docker only: no run on macOS is recorded yet, and `linux/arm64` hosts, Podman and a remote daemon are untested. Run the first lifecycle on a disposable machine, in a copy of an example outside your home, with a policy file that names only that machine's engine. Remove the copy and its resources afterwards with the native tools: aibox never removes an image, and it removes a volume only in the one case that [Retention](retention.md#purging-the-home-volume) describes.

```sh
aibox build --project examples/minimal --format json
aibox up --project examples/minimal --format json
aibox status --project examples/minimal --format json
aibox stop --project examples/minimal --format json
```

Every command needs an operator policy file that you wrote outside the project; see [Approval](approval.md#policy-file). Without one, a mutating command is refused with `not_authorized`.

## What aibox promises and does not promise

- A request acts on one exact container, named by its full ID, and never on another container with the same name or labels.
- A failure is reported with the effects that completed and the effects that are unknown. aibox never retries, resumes or rolls back by itself.
- The native tools stay the diagnosis path: `docker ps`, `docker logs <ID>` and `devcontainer exec` work on the same environment, and `attach` bypasses tmux, Yazi and status tooling so that it still works when those are broken.
- [Security](../security.md) states what aibox claims against the agent in the container, what it does not claim and what the controls cost.
- aibox passes no credential and no host authority to the container, and it does not claim that any container, image or volume holds no secret.

## Not in this version

Purging a Compose home volume is refused; the exact scoped purge of Compose volumes is a follow-up in V1-20. Image, network and other volume cleanup stays native.
