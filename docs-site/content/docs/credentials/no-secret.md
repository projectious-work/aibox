---
title: "Credential-free start"
description: "Start and work in a Dev Container workspace with no credential and no host authority."
weight: 10
---

# Credential-free start

**Status:** qualified

## When to use

You do not need a credential in the container, or you have not yet reviewed one. This is the default of every aibox v1 starter and example other than the four credential examples: the workspace builds, starts and works with no host file other than the project, no host socket and no environment variable.

## Do not use when

You must reach a private repository, a provider API or a registry from inside the container. Pick the [recipe that fits](_index.md) instead of weakening this one.

## Risk

None from credential transfer: no credential and no host authority is delivered. The container still has the project folder and its named home volume, so treat what you create there as in [persistent home](persistent-home.md).

## Visibility

Nothing is delivered, so nothing is visible.

## Prerequisites

A container engine and the pinned Dev Container CLI of the native starters. Nothing else.

## Review card

| Field | Value |
|---|---|
| `mode` | `no-secret` |
| `hostSource` | none |
| `containerTarget` | none |
| `access` | not applicable |
| `permissions` | not applicable |
| `lifetime` | not applicable |
| `providerCommand` | none |
| `devcontainerInput` | none; the `minimal` starter has no `containerEnv`, `remoteEnv`, `runArgs`, `secrets`, hook or credential mount |
| `cleanupStep` | none beyond removing the container |
| `revocationOwner` | not applicable; nothing was issued |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

```jsonc
{
  "name": "Native Dev Container",
  "build": {"dockerfile": "Dockerfile", "context": "."},
  "containerUser": "aibox",
  "remoteUser": "aibox",
  "mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"]
}
```

This is the shape of the [`minimal` starter](https://github.com/projectious-work/aibox/tree/main/examples/minimal): one home volume, no credential input.

## Run

```sh
devcontainer read-configuration --workspace-folder <dir>
devcontainer up --workspace-folder <dir>
devcontainer exec --workspace-folder <dir> env
```

`env` lists the container environment; it lists no variable that carries a credential of yours.

## Failure behavior

Not applicable: there is no input that can be absent. The workspace starts without any credential. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`no-secret`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | nothing delivered | container stopped | built image stays | named home stays |
| After a failed start | nothing delivered | none, or a stopped one | built image may stay | named home may exist |
| After removal | nothing delivered | removed | stays until you remove it | named home stays |

After removal the named home volume stays. See the [cleanup checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: the operator; nothing to rotate, because no credential was delivered.

## Revocation

Owner of the step: the operator; nothing to revoke, because nothing was issued. Removing a container retains its named home and does not revoke any provider token you created inside it; see [persistent home](persistent-home.md).

## Platform support

Qualified target: `linux/amd64` with Docker only. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22.

## Evidence

No host journey has run yet; this page states the intended behavior and what each journey will check. The host run for `linux/amd64` with Docker records its evidence under `evidence/v1/V1-07-<commit>/` (canary scan table, UIDs, engine and CLI versions, authorization and cleanup state), as booleans, hashes and counts only. Journeys: J-CT-10 checks that the no-secret start has no decoy credential in the container, image, environment, logs or outputs.
