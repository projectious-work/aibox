---
title: "BuildKit build secret or SSH forwarding"
description: "Use a build secret in one RUN step without leaving it in a layer, with the invocation chosen by the first host run."
weight: 80
---

# BuildKit build secret or SSH forwarding

**Status:** conditional

The invocation of this mode is conditional on the first host run (see Configuration); aibox does not automate it.

## When to use

An image build needs a credential for one step, for example to fetch a private package. A build secret is not a runtime credential: it exists in the build step only.

## Do not use when

You need the credential at runtime, or you would pass it through `ARG`, `ENV` or `COPY`. Those leave it in the image.

## Risk

The secret is mounted as a temporary file only while the `RUN` step executes and is not part of the layer, if the Dockerfile declares it with `RUN --mount=type=secret` (or `RUN --mount=type=ssh`). Using `ARG`, `ENV` or `COPY` for it would put it in the image history or a layer. With an `env=<NAME>` source the value is in the environment of the process that runs the build (and only that process, never `up` or `exec`); with a `src=` source it is not.

## Visibility

The build step only.

## Prerequisites

Check first: `docker buildx version >/dev/null || { echo "missing prerequisite: docker buildx" >&2; exit 1; }`; if it is missing, stop and use neither another mode nor a plaintext copy. A BuildKit-enabled Docker on `linux/amd64` with `docker buildx`, the secret in a host variable `<NAME>` (or a file you name), and a Dockerfile that declares the secret with `RUN --mount=type=secret,id=<SECRET_NAME>`. The fixture [`buildkit-project`](https://github.com/projectious-work/aibox/tree/main/docs/specs/credential-transfer/v2/fixtures/buildkit-project) shows the Dockerfile with `required=true`, so the build fails and produces no image when the secret is not supplied.

## Review card

| Field | Value |
|---|---|
| `mode` | `buildkit` |
| `hostSource` | the host variable `<NAME>`, never a value or a path in the configuration |
| `containerTarget` | `/run/secrets/<SECRET_NAME>`, during the `RUN` step only |
| `access` | read only, in the build step |
| `permissions` | a temporary in-memory mount, not part of any layer |
| `lifetime` | the build step only |
| `providerCommand` | the native build, by the invocation of the selected branch below |
| `devcontainerInput` | `build.options` of `devcontainer.json` (branch A) or the `image` reference after a `docker buildx build` (branch B) |
| `cleanupStep` | unset the variable; remove the image if you do not need it |
| `revocationOwner` | you, at the provider |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

```jsonc
"build": {
  "dockerfile": "Dockerfile",
  "context": ".",
  "options": ["--secret", "id=<SECRET_NAME>,env=<NAME>"]
}
```

This is **branch A**. The Dockerfile declares the secret with `RUN --mount=type=secret,id=<SECRET_NAME>` and uses no `ARG`, `ENV` or `COPY` for it. The configuration names a host variable, never a value or a path.

**Selected branch: not yet recorded.** The first host run decides which branch applies; it probes the pinned Dev Container CLI and records `selectedBranch` (`A`, `B` or `probe_invalid`) in `evidence/v1/V1-07-<commit>/buildkit-probe.json`. The probe was not run before the freeze, and this page states the selected branch once that file exists. Both branches are written here and only one will apply.

- **Branch A** applies only if the probe records `A`: `docker buildx version` works, the build with the secret supplied succeeds, and the build with the variable unset fails and produces no image. Use the `build.options` above with the native `devcontainer build`.
- **Branch B** applies only if the probe records `B`: `docker buildx version` works and the pinned CLI does not pass the secret as branch A says. Build the image with `docker buildx build --secret id=<SECRET_NAME>,env=<NAME>` to a local tag, then reference that tag as `image` in `devcontainer.json`. This build is outside the Dev Container CLI.
- A `probe_invalid` result (buildx missing or not working) selects neither branch; the probe is repeated with buildx available.

## Run

Branch A (applies only if selected):

```sh
export <NAME>=<value from your provider tool>
devcontainer build --workspace-folder <dir>
```

Branch B (applies only if selected):

```sh
docker buildx build --secret id=<SECRET_NAME>,env=<NAME> --tag <local-tag> <dir>
```

## Failure behavior

The build fails at the `RUN` step that needs the secret; there is no empty substitute and, with `required=true`, no image is produced. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`buildkit`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | variable set until you unset it | no container (a build only) | no value in any layer, label, history or build log | not involved |
| After a failed start | variable still set | none | none if the build failed at the secret step | not involved |
| After removal | unset the variable yourself | none | remove the image yourself | not involved |

Unset the variable and remove the image and any build cache you exported. See the [checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: you. Issue a new token, export it, and rebuild.

## Revocation

Owner of the step: you, at the provider. A build secret is not a runtime credential, but the token stays valid until revoked. Removing a container retains its named home and does not revoke any provider token.

## Platform support

Qualified target: `linux/amd64` with Docker only. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22.

## Evidence

No host journey has run yet; this page states the intended behavior and what each journey will check. The host run for `linux/amd64` with Docker records its evidence under `evidence/v1/V1-07-<commit>/` (canary scan table, UIDs, engine and CLI versions, authorization and cleanup state), as booleans, hashes and counts only. Journeys: J-CT-16 (the probe), then J-CT-23 for branch A or J-CT-24 for branch B.
