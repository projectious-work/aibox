---
title: "OpenBao or another established broker"
description: "A manual native workflow with a broker that issues leases; aibox does not automate or advertise it."
weight: 70
---

# OpenBao or another established broker

**Status:** manual

This is a **manual native workflow**: aibox does not automate or advertise it, and lists below what was not tested.

## When to use

You already run OpenBao or a similar broker and want a workload identity and a lease instead of a long-lived file.

## Do not use when

You would pass an operator root token or any operator broker credential into the container, or expect aibox to configure the broker.

## Risk

The credential is a lease rendered to a file for the lease's lifetime. The broker is the owner of its store; aibox cannot see or limit it. An outage or expiry must be visible to you and never hidden by stale plaintext.

## Visibility

The rendered file for the lease.

## Prerequisites

If the broker or its agent is not available, stop; do not use another mode or a plaintext copy instead. A broker you operate, a role for the workload (`<ROLE_NAME>`) with the least privilege, and the broker address `<BROKER_ADDR>`. No operator root token and no operator broker credential is mounted or passed into the container.

## Review card

| Field | Value |
|---|---|
| `mode` | `broker-openbao` |
| `hostSource` | the broker at `<BROKER_ADDR>`; nothing on the host |
| `containerTarget` | a file rendered by the broker's agent, for example `<ABSOLUTE_CONTAINER_PATH>` |
| `access` | as the agent renders it; read only for the workload |
| `permissions` | set by the broker agent template; restrict to the container user |
| `lifetime` | the lease; the agent re-renders or the file expires |
| `providerCommand` | the broker's own CLI or agent, run by you or as a sidecar |
| `devcontainerInput` | none shipped by aibox; your own native Feature or Compose fragment |
| `cleanupStep` | stop the agent, let the lease lapse or revoke it, remove the rendered file |
| `revocationOwner` | the broker operator, you or the person who runs the broker |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

This mode is a **manual native workflow**. aibox does not automate or advertise it, ships no Feature and no Compose fragment for it, and ran no journey. What follows is the shape of the pattern only; take the exact syntax from the broker's documentation.

```text
# shape only, not tested by aibox
broker address:   <BROKER_ADDR>
workload role:    <ROLE_NAME>   (workload identity, least privilege)
rendered file:    <ABSOLUTE_CONTAINER_PATH>   (rendered by the broker agent, for the lease)
```

Documentation: the OpenBao documentation (see the OpenBao project).

Not tested by aibox: any broker, any agent or sidecar, lease renewal, outage and expiry behavior, workload identity setup, and the permissions of the rendered file.

## Run

Start the broker agent or sidecar with the broker's own tooling, confirm that the file is rendered, then start the workspace with the native tool. No operator root token and no operator broker credential is mounted or passed. aibox does not run any of this.

## Failure behavior

Not tested by aibox. By design an outage or an expired lease must be visible (the tool fails or the file disappears); a stale plaintext copy must never replace it. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`broker-openbao`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | agent and lease as the broker defines | stopped | none from aibox | unchanged |
| After a failed start | none from aibox | none | none | unchanged |
| After removal | lease lapses or is revoked | removed | no credential in any layer | stays |

Stop the agent, revoke or let the lease lapse, and delete the rendered file. See the [checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: the broker operator. Rotation is the broker's: shorter leases and re-rendering.

## Revocation

Owner of the step: the broker operator. Revoke the lease or the role at the broker; removing the container does not revoke it. Removing a container retains its named home and does not revoke any provider token.

## Platform support

Not qualified: `manual`. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host; a remote daemon is untested until V1-22.

## Evidence

None. Qualified broker delivery was dropped by the owner decision of 2026-12-04; no journey runs for this mode. The statements above come from the broker documentation, not from an aibox run.
