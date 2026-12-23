---
title: "Native environment variable"
description: "Deliver a value as an environment variable through the native tool, with its known leak locations."
weight: 50
---

# Native environment variable

**Status:** qualified

## When to use

A tool needs a token in its environment and no file or agent is available. Prefer [file-bind](file-bind.md) or [agent-socket](agent-socket.md) where they work.

## Do not use when

You can use a file or an agent instead. Never write the value into `devcontainer.json`, a Compose file, an image, a command-line argument or a log.

## Risk

The value is visible to other container processes, their descendants and runtime inspection (`docker inspect`). Whether a variant also leaves it in image metadata (the `devcontainer.metadata` label) is not yet verified; each variant below is marked by the result of J-CT-13.

## Visibility

Other container processes, process descendants and runtime inspection.

## Prerequisites

- This recipe holds no secret literal in `devcontainer.json`, Compose files, image metadata, the image, CLI arguments or logs; only a reference to a host variable (`${localEnv:NAME}`) or a private env file path appears in configuration.
- The variable set in the shell of the native tool, or a private provider env file outside the project. aibox does not set it.
- A work-scoped token that grants no access to the daemon host.
- The aibox process `--env-file` and `AIBOX_ENV_FILE` of the settings do **not** inject values into the container; they only configure aibox itself.

## Review card

| Field | Value |
|---|---|
| `mode` | `env-var` |
| `hostSource` | `${localEnv:EXAMPLE_API_TOKEN}`, one host environment variable or a private env file (`<HOST_FILE>`) outside the project |
| `containerTarget` | the container variable `EXAMPLE_API_TOKEN` (`<NAME>`) |
| `access` | not applicable (an environment variable) |
| `permissions` | a private env file, if used, has mode 0600 and lies outside the project and Git |
| `lifetime` | while the container exists; also in the host process environment of the native tool |
| `providerCommand` | none; you obtain the token with the provider's own tool |
| `devcontainerInput` | `remoteEnv.EXAMPLE_API_TOKEN` of `.devcontainer/devcontainer.json` |
| `cleanupStep` | unset the variable on the host and remove the container |
| `revocationOwner` | you, at the provider |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

```jsonc
  "mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"],
  "remoteEnv": {"EXAMPLE_API_TOKEN": "${localEnv:EXAMPLE_API_TOKEN}"}
```

The region is the one between `// BEGIN recipe:env-var` and `// END recipe:env-var` in the [example](https://github.com/projectious-work/aibox/tree/main/examples/credential-env/.devcontainer/devcontainer.json): the `remoteEnv-localEnv` variant. A value reaches the container only through a variant of this table.

**Through aibox.** aibox does not pass your variable to the Dev Container CLI ([variables of a definition](../lifecycle/approval.md#variables-of-a-definition)), so the `localEnv` variants give the container an empty value, without an error. Never write the token into the definition instead; use [file-bind](file-bind.md), or run this recipe with the Dev Container CLI yourself.

| Variant | Definition | Status |
|---|---|---|
| `containerEnv-localEnv` | `containerEnv` with `${localEnv:NAME}` | unverified until J-CT-13 |
| `remoteEnv-localEnv` | `remoteEnv` with `${localEnv:NAME}` (the example) | unverified until J-CT-13 |
| `runArgs-env-file` | `runArgs` `["--env-file","<HOST_FILE>"]` | unverified until J-CT-13 |
| `compose-env_file` | Compose `env_file` | unverified; documented only, no example or fixture runs it |

Each tested variant is marked `recommended`, `not_recommended` or `unverified` by the result of J-CT-13. A variant is `recommended` only if the canary is found only in the host process environment, the container process environment and runtime inspection of the environment; any other place makes it `not_recommended`, and a variant whose value reaches the argv of a host `docker` call is `not_recommended`.

**Status of this mode.** It is undecided until J-CT-13 has run on `linux/amd64` with Docker. If at least one variant is `recommended`, the mode is `qualified` and this page names the recommended variants. If none is, the mode is `manual`: this page then lists the exact locations of the canary for each tested variant, says that it is a manual workflow, and points to [file-bind](file-bind.md) or [agent-socket](agent-socket.md) as preferred. The decision is recorded on this page and in the evidence, not in the specification. Until then the table above lists no variant as `recommended`.

**What `inspect` cannot see.** `inspect` does not read Compose files or Feature metadata; it reports each `dockerComposeFile` and each Feature as a `not_inspected` entry, so an empty list never means that nothing was requested. A `compose-env_file` variant is invisible to it.

## Run

```sh
export EXAMPLE_API_TOKEN=<value from your provider tool>   # never put the value on a command line you save
devcontainer up --workspace-folder examples/credential-env
devcontainer exec --workspace-folder examples/credential-env sh -c 'test -n "$EXAMPLE_API_TOKEN"'
```

Do not print the value. Leak locations to expect: the host process environment, the container's `/proc/*/environ` and `docker inspect` of the container.

## Failure behavior

With the variable unset on the host, the container variable is unset and the tool reports its own missing-credential error. Nothing falls back to another mode. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`env-var`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | variable set in your shell until you unset it | stopped; its environment stays in `docker inspect` | no value if the variant leaves none in labels | unchanged |
| After a failed start | variable still set | none, or a stopped one | no value if the variant leaves none in labels | unchanged |
| After removal | unset the variable yourself | removed | check the labels; no value in any layer | stays |

Unset the variable, remove the container, and delete any saved `docker inspect` output. The named home volume stays. See the [checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: you. Issue a new token at the provider, export it, and recreate the container (the environment is fixed at creation).

## Revocation

Owner of the step: you, at the provider. Removing a container does not revoke the token.

## Platform support

Qualified target: `linux/amd64` with Docker only. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22.

## Evidence

No host journey has run yet; this page states the intended behavior and what each journey will check. The host run for `linux/amd64` with Docker records its evidence under `evidence/v1/V1-07-<commit>/` (canary scan table, UIDs, engine and CLI versions, authorization and cleanup state), as booleans, hashes and counts only. Journeys: J-CT-13 (each variant, every location, and the status decision), J-CT-18, J-CT-20.
