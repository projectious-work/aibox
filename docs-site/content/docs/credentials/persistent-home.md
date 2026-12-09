---
title: "Persistent container home"
description: "Keep a credential that you create inside the container in the named home volume."
weight: 20
---

# Persistent container home

**Status:** qualified

## When to use

You log in to a provider tool inside the container and want the login to survive a container restart. This is not a host transfer: nothing is copied from the host.

## Do not use when

You want to reuse a host login. Do not mount the host home, `~/.ssh` or `~/.config`. Moving a host auth directory into the volume needs an explicit, scoped migration, which aibox does not provide before V1-20.

## Risk

A credential established inside the container stays in the named home volume after the container is removed. The entire home volume is sensitive data, and so is every backup of it. This page makes no claim about what the volume holds beyond that all of it is sensitive, and aibox does not scan it for absence.

## Visibility

Every process of the container user and every backup of the volume.

## Prerequisites

The home mount of a native starter (below). Decide who may read the volume and its backups before you log in.

## Review card

| Field | Value |
|---|---|
| `mode` | `persistent-home` |
| `hostSource` | none (the credential is created inside the container) |
| `containerTarget` | `/home/aibox` (the home of `containerUser`) |
| `access` | read and write |
| `permissions` | owner and mode as observed in J-CT-19, see Configuration; restrict provider credential files to the container user |
| `lifetime` | until you delete the named volume |
| `providerCommand` | the provider's own login command, run inside the container |
| `devcontainerInput` | the `mounts` entry `source=aibox-home-${devcontainerId},target=/home/aibox,type=volume` |
| `cleanupStep` | `docker volume rm` of the exact volume, after you have decided what to keep |
| `revocationOwner` | you, at the provider, for each token you created inside the container |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

```jsonc
"mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"]
```

The named volume belongs to this Dev Container (`${devcontainerId}`). aibox never seeds it from a host directory and never reads or copies a host file into it.

Observation, as J-CT-19 records it: the owner and mode of `$HOME` and of a credential file that a provider tool wrote inside the container are recorded in the evidence of the host run. They have not been observed yet, so this page lists none. aibox changes no starter and tests no pass or fail mode of the home. Whatever the observed values are, restrict provider credential files to the container user (for example `umask 077` before the login, and `chmod 600` on the file).

## Run

```sh
devcontainer up --workspace-folder <dir>
devcontainer exec --workspace-folder <dir> <provider login command>
```

The login happens in the container; nothing is transferred from the host.

## Failure behavior

Not applicable: there is no host input. If the login fails, the provider tool reports it; no file is created from a fallback. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`persistent-home`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | unchanged | stopped | stays | holds the credential you created |
| After a failed start | unchanged | none or stopped | stays | may hold a partial login state |
| After removal | unchanged | removed | stays until you remove it | stays and still holds the credential |

Removing a container retains its named home. To delete the credential, delete the volume itself and any private backup of it; see the [checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: you. Log in again with a new token inside the container, then delete the old token at the provider.

## Revocation

Owner of the step: you, at the provider. Removing a container does not revoke a provider token that is stored in the named home, and deleting the volume does not either.

## Platform support

Qualified target: `linux/amd64` with Docker only. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22.

## Evidence

No host journey has run yet; this page states the intended behavior and what each journey will check. The host run for `linux/amd64` with Docker records its evidence under `evidence/v1/V1-07-<commit>/` (canary scan table, UIDs, engine and CLI versions, authorization and cleanup state), as booleans, hashes and counts only. Journeys: J-CT-19 records the owner and mode of the home and of a provider-written file, that the file persists after removal, and that no project file or aibox output holds it.
