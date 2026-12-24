---
title: "Authorization"
description: "How operator authority is granted, and what is never an approval."
weight: 20
---

# Authorization

## default-off

By default aibox acts on nothing. The knowledge context reads only the release. The local context reads one project, the aibox and session logs and the local operation records, and refreshes only the managed terminal workspace files of the user in the container, with no policy and no grant. Every change to an environment needs the operator context and the operator policy file, which you write outside the project.

## cli-approval

On the command line a destructive command needs `--yes` together with `--resource-id` and `--expected-input-digest`, or a typed confirmation at a terminal, which is the interactive form of the same CLI approval. `--yes` alone never approves anything. The only approval paths are the policy file, a grant in it, and this CLI approval.

## policy-and-grants

Over MCP a mutating call needs one grant in the policy file that matches the requester, the project, the operation, the runtime context, the input digest, the resource ID and an unexpired time. The policy file is loaded once at start and no tool can write it. Reading a runtime log needs `read_logs` in the policy operations and no grant. `migrate_preview` needs the operation and an allowed project root and no grant; a grant of `migrate_apply` or `migrate_rollback` matches the requester, the project root, the operation, the input digest (the plan digest) and the expiry, because these calls name no runtime context and no resource. See [Approval](../lifecycle/approval.md).

## what-is-never-approval

This is never approval: a tool annotation, a client's confirmation dialog, a prompt, the text of a guide, a log line, a project file, a checked-in file, a feature, a hook, the name of a client, or a request from inside the container. The `readOnlyHint` and `destructiveHint` of a tool are hints for the client and carry no authority.

## read-only-reads

The reads are authorized by their context. The local context is not a security boundary on a host: the boundary is where the process runs and what it can reach, never a flag ([Security](../security.md)). A host that starts it can read what the user that started it can read, including the aibox and session logs of every project. The operator reads are bound by the policy file like every operator call.

## policy-rejected

Where the policy file is invalid, `mcp serve --context operator` still starts, emits one `policy.rejected` event and refuses every operator call with `not_authorized`. The event field `reason` is one of a closed set: `path` (not absolute and clean), `unreadable`, `not_regular`, `changed` (the file changed while it was opened), `owner` (not owned by the effective user), `writable` (writable by group or others), `parent` (a parent directory cannot be read or is writable by group or others), `too_large`, `schema` (not valid against the schema, or an unknown or duplicate member) and `principal` (not the effective user).
