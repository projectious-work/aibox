---
title: "Grant operator authority"
description: "Write the operator policy file, start the operator context, and understand what is never an approval."
weight: 30
---

# Grant operator authority

## applies-to

This guide applies to aibox 1.x. Operator authority is off by default. It is granted only by a policy file that you write outside the project and by the confirmation of a command that you run yourself.

## prerequisites

- A host with Docker that you may change, or a disposable copy of one. aibox 1.0 supports Linux on amd64 and macOS on Apple silicon, with Docker. No run on macOS is recorded yet.
- Each program belongs to you or to `root` and only its owner can write it. Every folder on the way to it, the folders that hold symbolic links included, belongs to you or to `root` and only its owner can write it, apart from a sticky folder of `root` such as `/tmp`. The links belong to you or to `root`, and neither links nor folders lie in the project. A container cannot mount a folder that holds one of these links or programs. On macOS a folder of the group `admin` that its group can write is accepted too: `/Applications`, where OrbStack and Docker Desktop install their programs, is such a folder. An administrator of the Mac can then put another of your or `root`'s programs at such a path. A refusal names the path and what is wrong with it.
- The pinned Dev Container CLI and the container runtime, named in the policy by absolute path.
- A text editor, an absolute path outside every project for the policy file, and the policy rules of [Approval](../lifecycle/approval.md): a regular file that you own, with no group or other write bit.

## procedure

1. Write the policy file. It names your login as `principal`, the executables, the allowed project roots, one runtime context with the fingerprint of its engine, the operations that may run and, where an MCP client may change something, the grants. Reading `inspect_environment`, `check_environment`, `inspect_operation` and `read_logs` needs the operation in `operations` and no grant.
2. Start the operator context with the absolute path of the policy:

   ```sh
   aibox mcp serve --context operator --policy /etc/aibox/operator-policy.json
   ```

3. Check the result of a read before you grant anything. The CLI shows the same state:

   ```sh
   aibox status --format json
   ```

4. To let a client change an environment, add a grant to the policy for one request: the requester, the project root, the configuration, the operation, the runtime context, the input digest, the container ID where the call has one, and an expiry. A grant authorizes exactly that request. On the command line, `--yes` together with the container ID and the input digest is the only other approval; a typed confirmation at a terminal is the interactive form of that same CLI approval.
5. Restart the server after you edit the policy: it is loaded once at start.

## validation

- The operator registry lists every operator tool whatever the policy holds; a call that the policy does not allow returns `not_authorized` and has no effect.
- An invalid policy file starts the server, emits one `policy.rejected` event and refuses every operator call.
- No tool, resource, prompt, tool annotation, client confirmation or client name is an approval. The policy file, a grant and `--yes` are the only approval paths.
- The context `local` is not a security boundary on a host: a host that starts it reads what the user that started it can read. The boundary is where a process runs and what it can reach, never a flag ([Security](../security.md)).
- Doctor in the operator context reports two findings that concern authority, without changing anything: `runtime.endpoint` (the engine endpoint is not the one that the policy fingerprint names; ask the operator to review it and update the policy fingerprint) and `credential.source` (a credential source exists but cannot be read, or is missing; create it or fix its permissions; doctor stats the source and never reads or validates the secret).

## undo

Remove the grant or the operation from the policy file and restart the server, or delete the policy file. Without a valid policy, every operator call is `not_authorized`. aibox never writes the policy and has no tool that changes it.

## related

- [Start with the aibox MCP server](start.md)
- [Run the environment lifecycle](lifecycle.md)
- [Authorization reference](../interfaces/authorization.md)
- [Approval of the lifecycle commands](../lifecycle/approval.md)
