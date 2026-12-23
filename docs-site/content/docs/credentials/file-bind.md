---
title: "Explicit read-only file bind"
description: "Bind exactly one named credential file into the container, read only."
weight: 30
---

# Explicit read-only file bind

**Status:** qualified

## When to use

A tool in the container needs one credential file, for example a provider token file or an SSH key file, and you can give its real path on the daemon host.

## Do not use when

The source would be your home, `~/.ssh`, `~/.config` or a parent of the file; the file would let a holder reach the daemon host; or you need to write to it from the container.

## Risk

The file is visible to any process of the container user that can read the target, for as long as the container exists. The mount is read only, so the container cannot change the host file, but it can copy its content.

## Visibility

Any process of the container user that can read the target.

## Prerequisites

- A work-scoped credential file at its real path on the daemon host. Check that it is not a symlink: `test ! -L <HOST_FILE>`. Docker follows a symlink in a bind source, so a link can hide a different file. aibox does not check this for you.
- Host file mode 0600, owned by the host user. On Linux the container user reads it only if the UIDs match (`updateRemoteUserUID`) or the mode allows it; note both UIDs and whether the engine is rootful or rootless.
- The pinned Dev Container CLI of the native starters and Docker on `linux/amd64`.

## Review card

| Field | Value |
|---|---|
| `mode` | `file-bind` |
| `hostSource` | `${localEnv:EXAMPLE_CREDENTIAL_FILE}`, set to `<HOST_FILE>`, the real path of one file on the daemon host |
| `containerTarget` | `/run/secrets/example-credential` (`/run/secrets/<NAME>`) |
| `access` | read only (`readonly`) |
| `permissions` | host file mode 0600 owned by the host user; readable in the container only if the UIDs match |
| `lifetime` | while the container exists; the host file persists until you rotate it |
| `providerCommand` | none; you obtain the file with the provider's own tool, outside aibox |
| `devcontainerInput` | `mounts[1]` of `.devcontainer/devcontainer.json`, string form |
| `cleanupStep` | remove the container; the host file is yours to delete or keep |
| `revocationOwner` | you, the operator who approved this card, at the provider |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

```jsonc
  "mounts": [
    "source=aibox-home-${devcontainerId},target=/home/aibox,type=volume",
    "type=bind,source=${localEnv:EXAMPLE_CREDENTIAL_FILE},target=/run/secrets/example-credential,readonly"
  ]
```

The region is the one between `// BEGIN recipe:file-bind` and `// END recipe:file-bind` in the [example](https://github.com/projectious-work/aibox/tree/main/examples/credential-file-bind/.devcontainer/devcontainer.json). The home mount stays; the second entry is the credential. Bind exactly one named file or one named directory, always with `readonly`.

**Through aibox.** aibox does not pass `EXAMPLE_CREDENTIAL_FILE` to the Dev Container CLI ([variables of a definition](../lifecycle/approval.md#variables-of-a-definition)), so it refuses the recipe as written with `unsupported_definition`. Write the path of the file in place of the reference: literally, or below your home directory, as in `source=${localEnv:HOME}/<FILE>`.

Where the pinned CLI accepts it, the object form is `{"type":"bind","source":"<HOST_FILE>","target":"<CONTAINER_TARGET>","readOnly":true}`; the string form above is the one qualified for the pinned CLI. Docker does not expand `$HOME` in a mount target, so a target of your own choice must be an absolute path such as `<ABSOLUTE_CONTAINER_PATH>`.

**Target.** Prefer `/run/secrets/<NAME>`. A target inside the named home volume makes Docker create root-owned stub directories and a stub file in the volume; they persist after removal.

**Custom user.** With the `custom-user` starter (user `dev`, home `/home/dev`) a target under `/run/secrets` works for any user that can read the file; a target under the home must name `/home/dev/...` explicitly. Owner and mode of the target are those of the host file as seen by the container user, so check that the container user can read it and that its parent directory is not world-writable, and apply the provider's own permission rules (an SSH client refuses a key file that is too open).

**Remote daemon.** A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22. With a remote daemon the source would have to exist on the daemon host, which changes who can read it; do not use this recipe there.

## Run

```sh
export EXAMPLE_CREDENTIAL_FILE=<HOST_FILE>
test -f "$EXAMPLE_CREDENTIAL_FILE" && test ! -L "$EXAMPLE_CREDENTIAL_FILE"
devcontainer read-configuration --workspace-folder examples/credential-file-bind
devcontainer up --workspace-folder examples/credential-file-bind
devcontainer exec --workspace-folder examples/credential-file-bind test -r /run/secrets/example-credential
```

Run the native tool yourself, after you have reviewed the card. To see the request before you act: `aibox inspect --context local --project examples/credential-file-bind --effective-config --format json`.

## Failure behavior

If the file is absent, the native tool fails the start with the engine's missing-source error. There is no fallback to another mode and no empty substitute. The container user cannot write, append, replace or delete the target; each attempt fails with a read-only error. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`file-bind`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | source file unchanged in content, owner and mode | stopped | no copy of the file | unchanged; a target inside it leaves root-owned stub directories and a stub file |
| After a failed start | source file unchanged | none if the engine refused the mount | no copy of the file | stub directories and file remain if the target was inside it |
| After removal | source file unchanged; aibox cleanup does not remove it | removed, and the bind with it | no copy of the file | stays, including any stub directories and the stub file |

Remove the container with its exact ID. The named home volume stays; if you used a target inside it, the root-owned stub directories and the stub file stay in the volume after removal. A bind-mounted host file stays owned by the host user and is not removed by aibox cleanup. Save no `docker inspect` output of the container without deleting it later; see the [checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: you, the operator. Replace the host file with a new credential from the provider (write a new file and rename it into place), restart the container, and confirm the old credential no longer works.

## Revocation

Owner of the step: you, at the provider. Revoke the credential there. Removing the container does not revoke it, and the host file remains yours. Removing a container retains its named home and does not revoke any provider token.

## Platform support

Qualified target: `linux/amd64` with Docker only. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22.

## Evidence

No host journey has run yet; this page states the intended behavior and what each journey will check. The host run for `linux/amd64` with Docker records its evidence under `evidence/v1/V1-07-<commit>/` (canary scan table, UIDs, engine and CLI versions, authorization and cleanup state), as booleans, hashes and counts only. Journeys: J-CT-11 (read, no write, absent file), J-CT-17 (custom user), J-CT-18 (nothing else is in the container), J-CT-20 (cleanup state).
