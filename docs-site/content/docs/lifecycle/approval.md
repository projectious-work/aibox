---
title: "Approval"
description: "How a lifecycle request is authorized: the confirmation, the policy file, grants, host hooks and sensitive requests."
weight: 40
---

# Approval

Approval is a decision of the human operator outside the repository. A checked-in file, a Feature, a lifecycle hook, a tool annotation, a client's confirmation dialog, a prompt or a request from inside the container never approves anything.

## CLI confirmation

`status`, `stop` and `operation status` are authorized by the invocation. `build` and `up` are authorized by the invocation unless the definition holds a sensitive request, the input changed since the last build or start (see [Changed input](#changed-input)) or `up` would run a [host hook](#host-hooks) that has not been approved for this input. `remove` and `rebuild` need a confirmation, in one of two forms:

- `--yes` together with `--resource-id` and `--expected-input-digest`. `--yes` is only an acknowledgement and never stands in for the container ID or the digest; without them the command fails with `usage_error`.
- At a terminal, where `--no-input` is not given, a typed confirmation of the first 12 characters of the container ID (for `build` and `up`: the first 12 digits of the input digest) after aibox shows the operation, project, runtime context, full container ID, image, input digest, retained data and a sentence about the consequence.

The approval is bound to the ID and the digest: a request approved for one container never acts on another, and a different container found under the lock is `identity_changed`. The confirmation creates one in-memory grant for the one invocation, recorded as `cli-<requestId>`.

## Policy file

Every mutating command and every read needs an operator policy file, loaded once at start, from `--policy` or from `$XDG_CONFIG_HOME/aibox/operator-policy.json` (default `~/.config/aibox/operator-policy.json`). It must be an absolute path to a regular file that you own, with no group or other write bit, outside the project root and not below a directory that others can write. Its `principal` must be your login name. It names the executables (`devcontainer`, `runtime`, and `compose` for Compose environments), the allowed project roots, the runtime contexts with the fingerprint of each engine, the permitted operations and the grants. Without a valid policy file the result is `not_authorized`. No tool, flag or repository file can write it.

### The programs of the policy {#executables}

Each executable is an absolute path to a program that you or root can write, in folders of that kind; a number without an account on this system counts like root. A launcher that begins with `#!` is accepted, `#!/usr/bin/env node` included: aibox looks the name up in the folder of the launcher and then in the `PATH` that it gives the child (the folder of the runtime, `/usr/local/bin`, `/usr/bin`, `/bin`), examines what it finds and starts it itself. Shims of version managers (`volta-shim`, `mise`, any `shims` folder) are refused: configure the program itself, as `volta which`, `mise which`, `asdf which` or `nodenv which` names it. Where the folder of that program holds no `node`, as in the package layout of Volta, put links to the launcher and to `node` into one folder of your own and configure the link there. No mount may be or hold one of these programs, interpreters, their links or the searched folders.

## Grants

Over MCP a mutating call needs one grant in the policy file that matches, at the same time, the requester, the project root, the configuration path, the operation, the runtime context, the input digest, the resource ID (where the call has one) and an expiry in the future. A grant that matches except for its expiry is `approval_expired`. The digest binds the grant to the exact input that you reviewed: a changed input needs a new grant. A purge from the CLI needs `--purge-home` with `--home-volume NAME` and its own confirmation ([Retention](retention.md#purging-the-home-volume)). A grant with `allowPurgeHome` authorizes only `remove_environment` with `purgeHome` and a `homeVolume` equal to the request, and a grant without it never authorizes a purge. The member `allowHostHooks` approves the host hooks of exactly the input that the grant names.

## Host hooks

`initializeCommand` runs on your computer, outside the container, with your rights. Before the first start of a definition that holds one, and after each change of its input, `up` needs a confirmation that shows the command, the files it names and the sentence "this command runs on this computer with your rights". At a terminal you type the first 12 digits of the input digest; otherwise pass `--yes` with `--expected-input-digest`. `rebuild` shows the same with its confirmation. Over MCP the grant needs `allowHostHooks` true. `build` does not run the hook. There is no `--allow-host-hooks` flag.

The approval is bound to the input digest, which covers the command and the files that aibox can see it names. It does not cover what the command loads from other files, or names through a shell variable or a command substitution. A hook that writes a file of the input set leads to a new confirmation at the next start. A hook that names a symbolic link below the project root is refused.

## Sensitive requests

The inspect command classifies each credential-bearing request of the definition. A request of the kinds `runtime_socket_mount`, `privileged`, `host_namespace` or `broad_bind_mount`, and a mount or build source that meets one of aibox's own paths, is refused with `sensitive_request_refused` and no effect; no grant, flag or confirmation approves it. Any other sensitive entry (for example a secret-shaped environment variable) makes `build`, `up` and `rebuild` need the confirmation or the grant above, and where Features are not inspected aibox adds the warning `features_not_inspected`. aibox does not inspect what a Feature installs, so a clean classification is a review aid and not a guarantee.

### Variables of a definition

aibox starts the Dev Container CLI with a narrow environment. `${localEnv:NAME}` and `${env:NAME}` of a definition can read only these variables:

| Variable | What the CLI receives |
| --- | --- |
| `HOME` | the home directory of your user |
| `PATH` | the directory of the container runtime, then `/usr/local/bin:/usr/bin:/bin` |
| `LANG` | always `C.UTF-8` |
| `DOCKER_HOST` | yours, only where it begins with `unix://` |
| `TERM` | yours, for `attach` only |

Every other variable is read as empty, or as the default after a second colon, also where your shell has it set. Instead of such a variable, write a literal path, or a path below `${localEnv:HOME}`:

```json
"mounts": ["type=bind,source=${localEnv:HOME}/credential,target=/run/secrets/example-credential,readonly"]
```

Where the empty value is not a permitted one, `build`, `up` and `rebuild` fail with `unsupported_definition`, and the message names the variable. Do not write a secret value into the definition in place of a variable.

## Changed input

The agent in the workspace can edit the definition that you run next. Where the input digest differs from that of the last recorded build or start, the command line asks for a confirmation and lists the changed, added and removed files. A file that can hold a secret is recorded without a digest and listed as not compared. Where a container exists but no earlier run is recorded, the confirmation says so.
