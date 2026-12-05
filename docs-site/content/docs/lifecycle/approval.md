---
title: "Approval"
description: "How a lifecycle request is authorized: the confirmation, the policy file, grants, host hooks and sensitive requests."
weight: 40
---

# Approval

Approval is a decision of the human operator outside the repository. A checked-in file, a Feature, a lifecycle hook, a tool annotation, a client's confirmation dialog, a prompt or a request from inside the container never approves anything.

## CLI confirmation

`status`, `stop` and `operation status` are authorized by the invocation. `build` and `up` are authorized by the invocation unless the definition holds a sensitive request. `remove` and `rebuild` need a confirmation, in one of two forms:

- `--yes` together with `--resource-id` and `--expected-input-digest`. `--yes` is only an acknowledgement and never stands in for the container ID or the digest; without them the command fails with `usage_error`.
- At a terminal, where `--no-input` is not given, a typed confirmation of the first 12 characters of the container ID (for `build` and `up`: the first 12 digits of the input digest) after aibox shows the operation, project, runtime context, full container ID, image, input digest, retained data and a sentence about the consequence.

The approval is bound to the ID and the digest: a request approved for one container never acts on another, and a different container found under the lock is `identity_changed`. The confirmation creates one in-memory grant for the one invocation, recorded as `cli-<requestId>`.

## Policy file

Every mutating command and every read needs an operator policy file, loaded once at start, from `--policy` or from `$XDG_CONFIG_HOME/aibox/operator-policy.json` (default `~/.config/aibox/operator-policy.json`). It must be an absolute path to a regular file that you own, with no group or other write bit, outside the project root and not below a directory that others can write. Its `principal` must be your login name. It names the executables (`devcontainer`, `runtime`, and `compose` for Compose environments), the allowed project roots, the runtime contexts with the fingerprint of each engine, the permitted operations and the grants. Without a valid policy file the result is `not_authorized`. No tool, flag or repository file can write it.

## Grants

Over MCP a mutating call needs one grant in the policy file that matches, at the same time, the requester, the project root, the configuration path, the operation, the runtime context, the input digest, the resource ID (where the call has one) and an expiry in the future. A grant that matches except for its expiry is `approval_expired`. The digest binds the grant to the exact input that you reviewed: a changed input needs a new grant. A purge from the CLI needs `--purge-home` with `--home-volume NAME` and its own confirmation ([Retention](retention.md#purging-the-home-volume)). A grant with `allowPurgeHome` authorizes only `remove_environment` with `purgeHome` and a `homeVolume` equal to the request, and a grant without it never authorizes a purge. The member `allowHostHooks` has no effect.

## Host hooks

Host hooks run on the host, outside the container, with your authority. `initializeCommand` is the example, and every other member that the inspect command classifies as `host_hook` is the same. In this version aibox refuses `build`, `up` and `rebuild` for a definition that holds one, with `unsupported_definition` and no effect, whatever flag or grant is present. There is no `--allow-host-hooks` flag. The refusal names the member and never its value. Allowing a host hook safely needs an operator-controlled read-only snapshot of the definition, which is a follow-up in V1-09. Remove the hook from the definition, or run the native tool yourself.

## Sensitive requests

The inspect command classifies each credential-bearing request of the definition. A request of the kinds `runtime_socket_mount`, `privileged`, `host_namespace` or `broad_bind_mount` is refused with `sensitive_request_refused` and no effect; no grant, flag or confirmation approves it. Any other sensitive entry (for example a secret-shaped environment variable) makes `build`, `up` and `rebuild` need the confirmation or the grant above, and where Features are not inspected aibox adds the warning `features_not_inspected`. aibox does not inspect what a Feature installs, so a clean classification is a review aid and not a guarantee.
