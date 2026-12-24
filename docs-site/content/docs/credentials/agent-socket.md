---
title: "SSH agent or provider socket forwarding"
description: "Forward one agent socket so that the container can sign without holding the private key."
weight: 40
---

# SSH agent or provider socket forwarding

**Status:** qualified

## When to use

A tool in the container needs to authenticate with an SSH key and you can run a per-run `ssh-agent` on the host. The private key never enters the container.

## Do not use when

The socket would be a Docker or Podman socket, or the agent holds your personal key. Never mount a runtime socket.

## Risk

While the container is connected, any process with access to the socket can sign as you, with every key the agent holds. The container never sees the key itself, but it can use it. Use a dedicated work key held with `ssh-add -c` (confirm each use) or a destination-constrained key (`ssh-add -h`, OpenSSH 8.9 or later).

## Visibility

Any process with access to the socket can sign as the user while connected.

## Prerequisites

- A per-run `ssh-agent` holding one dedicated work key: `eval "$(ssh-agent -s)"` then `ssh-add -c <KEY_FILE>`; the key must not grant access to the daemon host.
- `SSH_AUTH_SOCK` set in the shell that runs the native tool. Check first: `command -v ssh-agent >/dev/null && command -v ssh-add >/dev/null || { echo "missing prerequisite: ssh-agent or ssh-add" >&2; exit 1; }`. If a prerequisite is missing, stop; do not use another mode or a key file instead.
- On Linux the socket is usable in the container only if the host and container UIDs match (`updateRemoteUserUID`); record both and whether the engine is rootful or rootless.

## Review card

| Field | Value |
|---|---|
| `mode` | `agent-socket` |
| `hostSource` | `${localEnv:SSH_AUTH_SOCK}`, the socket of the per-run agent (`<AGENT_SOCKET>`) |
| `containerTarget` | `/run/host-agent.sock`, with `SSH_AUTH_SOCK=/run/host-agent.sock` in `remoteEnv` |
| `access` | read and write on the socket (a socket needs it); signing requires your confirmation with `ssh-add -c` |
| `permissions` | socket owned by the host user; usable only if the UIDs match |
| `lifetime` | while the container is connected and the agent runs |
| `providerCommand` | `ssh-agent` and `ssh-add -c`, run by you on the host |
| `devcontainerInput` | `mounts[1]` and `remoteEnv.SSH_AUTH_SOCK` of `.devcontainer/devcontainer.json` |
| `cleanupStep` | stop the agent (`ssh-agent -k`) and remove the container |
| `revocationOwner` | you, at the provider, by removing the work key's public part |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

```jsonc
  "mounts": [
    "source=aibox-home-${devcontainerId},target=/home/aibox,type=volume",
    "type=bind,source=${localEnv:SSH_AUTH_SOCK},target=/run/host-agent.sock"
  ],
  "remoteEnv": {"SSH_AUTH_SOCK": "/run/host-agent.sock"}
```

The region is the one between `// BEGIN recipe:agent-socket` and `// END recipe:agent-socket` in the [example](https://github.com/projectious-work/aibox/tree/main/examples/credential-agent/.devcontainer/devcontainer.json). It mounts exactly one agent socket, sets only the agent variable `SSH_AUTH_SOCK` to the in-container path and copies no private key.

**Through aibox.** aibox never passes `SSH_AUTH_SOCK` to the Dev Container CLI ([variables of a definition](../lifecycle/approval.md#variables-of-a-definition)), so it refuses the recipe as written with `unsupported_definition`. Give the agent a fixed socket, for example `ssh-agent -a "$HOME/agent-work.sock"`, and write `source=${localEnv:HOME}/agent-work.sock` in place of the reference.

The exact mount for `linux/amd64` with Docker, the only qualified target: the host path in `SSH_AUTH_SOCK` is bind-mounted read-write at `/run/host-agent.sock` in the container. Docker Desktop on macOS, Podman, `linux/arm64` and a remote daemon are untested; a bind source is resolved on the daemon host.

## Run

```sh
eval "$(ssh-agent -s)"
ssh-add -c <KEY_FILE>
devcontainer up --workspace-folder examples/credential-agent
devcontainer exec --workspace-folder examples/credential-agent ssh-add -l
```

`ssh-add -l` lists the public key; the private key is in the agent only. When you are done, stop the agent with `ssh-agent -k`.

## Failure behavior

If the agent socket is absent, the start fails with the engine's missing-source error; if the agent holds no key, `ssh-add -l` reports it. In both cases no private key file is created and none is used as a fallback. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`agent-socket`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | agent still runs until you stop it; the key stays in the agent | stopped | no key | unchanged |
| After a failed start | agent unchanged | none if the engine refused the mount | no key | unchanged |
| After removal | stop the agent yourself | removed | no key | stays |

Stop the per-run agent (`ssh-agent -k`) and remove the container. The named home volume stays. See the [checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: you. Generate a new work key, add it to the provider and to a new agent, retire the old key from the agent (`ssh-add -d`) and from the provider.

## Revocation

Owner of the step: you, at the provider. Remove the work key's public part there. Stopping the agent ends signing at once, but does not revoke the key. Removing a container retains its named home and does not revoke any provider token.

## Platform support

Qualified target: `linux/amd64` with Docker only. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22.

## Evidence

No host journey has run yet; this page states the intended behavior and what each journey will check. The host run for `linux/amd64` with Docker records its evidence under `evidence/v1/V1-07-<commit>/` (canary scan table, UIDs, engine and CLI versions, authorization and cleanup state), as booleans, hashes and counts only. Journeys: J-CT-12 (sign through the agent, absent agent), J-CT-18 (no runtime socket, only the work key), J-CT-20 (cleanup state).
