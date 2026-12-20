---
title: "Credentials"
description: "Opt-in, reviewed ways to give a Dev Container workspace a credential with the native tools, and what each leaves behind."
weight: 30
---

# Credentials in a Dev Container workspace

A workspace starts and works with no credential and no host authority. When you want to give it one (an SSH key, a provider token, a build-time secret), the native tools deliver it: the Dev Container CLI, Docker, Compose, BuildKit, SOPS, age, `ssh-agent` or a broker. **aibox delivers nothing, mounts nothing, decrypts nothing and cleans nothing up.** `build`, `up` and `exec` stay with the native tools until V1-08. You decide what is delivered, in what form, to what target and for how long, after you have read the review card of the recipe and the exact request in the checked-in `devcontainer.json`.

Each recipe below has the same sections, in the same order: when to use, do not use when, risk, visibility, prerequisites, review card, configuration, run, failure behavior, cleanup, rotation, revocation, platform support and evidence. Risk, cleanup and rotation are on the same page as the configuration snippet.

## Modes

| Mode | Status | Qualified targets | Risk class | Example |
|---|---|---|---|---|
| [`no-secret`](no-secret.md) | qualified | `linux/amd64+docker` | `none` | none |
| [`persistent-home`](persistent-home.md) | qualified | `linux/amd64+docker` | `stored_in_volume` | none |
| [`file-bind`](file-bind.md) | qualified | `linux/amd64+docker` | `file_visible_to_container_user` | [`credential-file-bind`](https://github.com/projectious-work/aibox/tree/main/examples/credential-file-bind) |
| [`agent-socket`](agent-socket.md) | qualified | `linux/amd64+docker` | `acts_as_user_while_connected` | [`credential-agent`](https://github.com/projectious-work/aibox/tree/main/examples/credential-agent) |
| [`env-var`](env-var.md) | qualified | `linux/amd64+docker` | `visible_to_processes_and_inspection` | [`credential-env`](https://github.com/projectious-work/aibox/tree/main/examples/credential-env) |
| [`sops-age`](sops-age.md) | qualified | `linux/amd64+docker` | `host_plaintext_during_lifetime` | [`credential-sops`](https://github.com/projectious-work/aibox/tree/main/examples/credential-sops) |
| [`broker-openbao`](broker-openbao.md) | manual | none (manual) | `lease_bound` | none |
| [`buildkit`](buildkit.md) | conditional | `linux/amd64+docker` (when the probe selects a branch) | `build_time_only` | none |

For GitHub (`gh`, `git`, lazygit and gh-dash) see [GitHub](github.md): it maps these recipes to the tools and says what `aibox-review doctor` reports.

Status values: `qualified` (a recipe with an example, run on the qualified target), `manual` (a native workflow that aibox does not automate or advertise, listing what was not tested) and `conditional` (the invocation depends on the first host run).

- **Qualification is `linux/amd64` with Docker only.** Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon are untested until V1-22. A bind source is resolved on the daemon host.
- **No host journey has run yet.** The statuses above are the ones the catalog assigns; the host run records the evidence under `evidence/v1/V1-07-<commit>/`.
- **`env-var` is provisional.** It stays `qualified` only if the host run (J-CT-13) marks at least one variant `recommended`; if it marks none, the mode becomes `manual`, lists the exact leak locations, and points to [file-bind](file-bind.md) or [agent-socket](agent-socket.md) as preferred. Prefer a file or an agent where available.
- **`buildkit` is conditional.** The first host run probes the pinned Dev Container CLI and records the selected branch in `buildkit-probe.json`; both branches are written on the [page](buildkit.md) and only one applies. A build secret is not a runtime credential.
- **`broker-openbao` is manual.** aibox ships no Feature or Compose fragment for it.

## Review before you act

Every recipe has a review card with these fields: `mode`, `hostSource`, `containerTarget`, `access`, `permissions`, `lifetime`, `providerCommand`, `devcontainerInput`, `cleanupStep`, `revocationOwner` and `grantsHostAccess`. The last must be `no`: a credential that can reach the daemon host is not approvable as a work credential, and the credential must be work-scoped.

Approval is a decision of the human operator outside the repository; a checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of the card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point, and aibox policy does not mediate a native tool that you invoke yourself.

To see the exact requests of a project before you approve anything, run the read-only inspection:

```sh
aibox inspect --context local --project examples/credential-file-bind --effective-config --format json
```

With `--effective-config` (or `effectiveConfig` in the MCP tool `inspect_workspace`) the result carries `data.credentialDelivery`: one entry for each credential-bearing request of `.devcontainer/devcontainer.json`, in document order, with a `kind`, a `class` (`sensitive` or `ordinary`), the form of the source (`variable_reference`, `absolute_path`, ...), the target, the access and a JSON pointer to the member. It never prints a value, a source path or a secret id, reads no credential source, contacts no engine and runs no hook. Anything it does not recognize is `sensitive`, and a list that is cut at 256 entries sets `credentialDeliveryTruncated`.

- **`inspect` does not read Compose files or Feature metadata.** Each `dockerComposeFile` and each Feature is reported as a `not_inspected` entry, so an empty list never means that nothing was requested.
- It is a review aid, not a detector: a literal secret under a harmless name with no known shape is reported `ordinary`. Read the file.
- aibox reports no `missing`, `not_authorized` or `unknown` credential status; that belongs to `doctor` (V1-16).

For example, the `credential-file-bind` example gives one `ordinary` home volume entry and one `sensitive` `bind_mount` entry with source form `variable_reference` and access `read_only`.

## Sensitive requests

`aibox inspect --effective-config` reports every request below with class `sensitive`, and a sensitive request must not be approved without review. Use the kind names of the result:

- `broad_bind_mount`: a bind mount of a broad host directory (your home, `~/.ssh`, `~/.config`, `/etc`, `/var`, a parent of the file you mean to deliver).
- `runtime_socket_mount`: a Docker, Podman, containerd or BuildKit socket, which hands the container the host.
- `privileged`: a privileged container, added capabilities, a security option or a device; `host_namespace` is the host network, PID, IPC, user or UTS namespace.
- `host_hook`: a host-executed hook (`initializeCommand`), which runs on your host before the container exists.
- `secret_literal`: a `containerEnv` or `remoteEnv` entry with a literal value that is classed `sensitive` (a `container_env` or `remote_env` entry with source form `literal`).

Also always sensitive: `agent_socket_mount`, `run_args_env`, `build_arg`, `feature_option`, `build_secret`, `unrecognized` and `not_inspected`. The negative example is the fixture [`malicious-project`](https://github.com/projectious-work/aibox/tree/main/docs/specs/credential-transfer/v2/fixtures/malicious-project), which requests a host hook, a privileged container, a home mount, a `~/.ssh` mount, a Docker socket and a literal token; `inspect` reports each as `sensitive` and still succeeds, with no side effect.

## Cleanup, archive, retention and secure-delete checklist

One list for every mode. Removing a container retains its named home volume and does not revoke any provider token. The entire home volume is sensitive data, and so is every private backup of it.

- [ ] The delivered file or socket: stop the container and remove it by its exact ID. A bind-mounted host file stays owned by the host user and is not removed by aibox cleanup; delete or rotate it yourself. Stop a per-run agent (`ssh-agent -k`).
- [ ] The host plaintext of a SOPS output: remove it after the container stops and after any failed start, then check that it is gone.
- [ ] The named home volume: decide whether to keep it; delete it (and the credentials in it) with `docker volume rm` on the exact volume.
- [ ] Private backups of the home: they hold whatever the volume held. Keep them private, set a retention period, and delete them with the volume. Archive a project without the volume.
- [ ] Saved `docker inspect` output: it can show environment values. Delete it, or keep it only as private as the credential.
- [ ] Secure delete: deleting a file is not secure erasure on journaling or copy-on-write file systems or on SSDs. Prefer a memory-backed directory for host plaintext, and revoke the credential at the provider, which is the step that ends the exposure.

## Examples

Four disposable, opt-in examples hold placeholders only; the credential is supplied by you and never committed. Each is a native Dev Container project with one home volume, and each has a `.gitignore` for the files it must never track.

| Example | Mode |
|---|---|
| [`credential-file-bind`](https://github.com/projectious-work/aibox/tree/main/examples/credential-file-bind) | [file-bind](file-bind.md) |
| [`credential-agent`](https://github.com/projectious-work/aibox/tree/main/examples/credential-agent) | [agent-socket](agent-socket.md) |
| [`credential-env`](https://github.com/projectious-work/aibox/tree/main/examples/credential-env) | [env-var](env-var.md) |
| [`credential-sops`](https://github.com/projectious-work/aibox/tree/main/examples/credential-sops) | [sops-age](sops-age.md) |

The configuration snippet on each recipe page is the region between `// BEGIN recipe:<mode>` and `// END recipe:<mode>` in its example, byte for byte.
