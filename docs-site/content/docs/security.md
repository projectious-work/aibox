---
title: "Security"
description: "Who may do what, what aibox 1.x claims and does not claim, its controls, their costs, and how to report a vulnerability."
weight: 27
---

# Security

This page applies to aibox 1.x, which is in development and not released. aibox 1.0 supports Linux on amd64 and macOS on Apple silicon. The v1 host claim is verified for `linux/amd64` with Docker only; no run on macOS is recorded yet, and other targets are untested.

## Actors and authority

Two actors work with a project:

- **You, on the host.** You hold the operator policy and confirm changes. A policy file that passes the checks and lies outside the project is the only source of host authority.
- **The agent, in the workspace container.** It edits the project, including the definition that aibox later reads. Everything that comes from the project is untrusted input: the definition, Compose files, Dockerfiles, local Features, hooks, file names and container output.

No repository file, project setting, tool input, client name or `--yes` on its own gives authority. On the command line, `--yes` counts only together with the input digest and, where the operation names one, the container ID.

The boundary is where a process runs and what it can reach. No flag makes it. The context `local` is not a security boundary on a host: a host that starts it reads what you can read. An agent that has a shell on your host can use the command line with `--yes` and the digest that a refusal returns, without any grant.

## What aibox claims

A process in a workspace that aibox built and started from a definition it accepted gets no host lifecycle authority and no host credential through aibox, and cannot widen the operator policy.

This holds under these conditions:

- the host is `linux/amd64` with Docker, and the engine is not reachable from the container over the network without authentication;
- no mount or forwarding that the operator approved gives that authority;
- the workspace was built and started through aibox, not through a native tool.

## What aibox does not claim

- control over `docker`, `devcontainer` or an editor that a human starts directly;
- protection from a host hook that the operator approved, or from code that such a hook loads from files its command does not name; a shell variable or a command substitution in the hook text names no file;
- protection from a process of the same operating system user on the host;
- protection when the engine restarts or starts a container without aibox;
- protection from a kernel or engine escape;
- review of what a base image or Feature does beyond the checked members;
- that the context `local` limits a process that runs on the host;
- that two services of one Compose environment cannot affect each other while they start;
- filtering of what a container prints to a terminal during `attach`;
- any limit for an agent that has a shell on the host: it can use the CLI with `--yes` and the digest that a refusal returns, without a grant.

## Controls

Before anything is built or started, aibox reads the project once, computes an input digest and refuses what it cannot inspect.

- **Refused without any approval:** a runtime socket, `privileged`, a host namespace, a broad host mount, a mount or build source that meets one of aibox's own paths (policy, records, settings, executables, the engine socket), build options outside the allowed list, and variables in the members that name files, folders, services and caches.
- **Needs approval:** sensitive requests of the definition, each bound to the exact input digest.
- **Changed definition:** when an input changed since the last build or start, aibox asks you to confirm and lists the changed files.
- **Host hooks:** `initializeCommand` runs on your computer only after a confirmation that shows the command and the files it names, bound to the input digest. An MCP grant approves it only with `allowHostHooks`.
- **Checked as used:** the Dev Container CLI receives a private copy of the configuration with Feature digests pinned from the lockfile, and the workspace mount is fixed to the project root. The merged configuration that images and Features add is checked before `up`.
- **Writers are stopped from changing inputs:** containers that can write the project are paused while aibox builds, and the inputs are checked again. After `up`, and before a stopped container starts, aibox inspects mounts, capabilities and devices.
- **Exact deletion:** aibox removes containers by full ID and a home volume only after a confirmed `--purge-home`. It never forces and never selects by name pattern.
- **Secrets:** known and secret-shaped values are redacted in results, records, messages and logs, also where control characters split them. Control and format characters are removed from logs and human output, and shown as escapes in names that you are asked to confirm.

[Approval](lifecycle/approval.md) describes the confirmations and grants, and [Grant operator authority](guides/authority.md) the policy file.

## What this costs

- A running agent in the workspace is frozen, with all its processes, while aibox builds, which can take as long as the operation time limit; its requests in flight can time out.
- `up` is refused while a Compose sidecar that can write the project is running; stop the environment first.
- Git does not work in a project that is a subfolder of a repository unless that repository is the project root.
- Another running container that mounts a parent of the project, the project root or a path inside it writable blocks `build` and `up` (for example a separate database with `./data`).
- A bind source or `env_file` that `initializeCommand` or Compose would create must exist before `up`, because an absent one is refused before the hook runs.
- A host hook that names a symbolic link below the project root, also one that it creates itself, is refused; let the command name the real file.
- Features and images that add capabilities or sensitive mounts are refused unless the definition states the mount itself.
- A Feature that another Feature requires through a moving reference blocks `up` and `rebuild` when that reference names another release than the lockfile records, until the lockfile is updated.
- Variables are refused in the members that name files, folders, services and caches.
- Before `up` creates a container, aibox can pull the base image and fetch Features to read their metadata.
- A changed definition is confirmed before it runs.
- A definition with `initializeCommand` is confirmed at its first start and after each change; a hook that writes a file of the input set leads to a new confirmation at the next start.
- `rebuild` builds before the hook runs, so a file that only the hook creates is missing in the first build.

**Upgrading:** a container whose workspace mount was above the project root, or whose mounts the definition no longer states, is not started; it needs one `aibox rebuild`.

## Report a vulnerability

Do not open a public issue for a suspected vulnerability or an exposed secret. Use GitHub's [private vulnerability reporting form](https://github.com/projectious-work/aibox/security/advisories/new). The [security policy](https://github.com/projectious-work/aibox/blob/main/SECURITY.md) lists what to include.

Findings of `aibox doctor` are diagnostics of your own setup, not a disclosure channel.
