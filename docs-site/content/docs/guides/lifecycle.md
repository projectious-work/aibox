---
title: "Run the environment lifecycle"
description: "Build, start, stop and remove an environment through the guarded operator tools, and recover after an interruption."
weight: 40
---

# Run the environment lifecycle

## applies-to

This guide applies to aibox 1.x on a Docker host. aibox 1.0 supports Linux on amd64 and macOS on Apple silicon, with Docker. No run on macOS is recorded yet. It uses the operator context with a policy; read [Grant operator authority](authority.md) first. The commands and their flags are described in [Lifecycle commands](../lifecycle/commands.md).

## prerequisites

- A valid operator policy that lists the operations you need and holds a matching grant for each mutating call that goes through MCP.
- The input digest of the environment, read with `inspect_environment` or the `status` command, and the full container ID for `stop`, `remove` and `rebuild`.
- A disposable project copy for the first run.

## procedure

1. Read the environment: call `inspect_environment` with the request ID, the project root and the runtime context. The result carries the input digest and the exact container.
2. Call `build_environment` or `start_environment` with `expectedInputDigest` set to that digest. A changed definition gives `input_changed`; read again and decide anew.
3. To follow a long call, put a progress token in the request metadata: the server then sends one progress notification for each step it saves (validated, authorized, executing, inspected). Nothing is sent for a read.
4. Stop or remove an environment by its full container ID: `stop_environment`, `remove_environment`. `remove_environment` and `rebuild_environment` also need `acknowledgeDisruption` true and a grant. A different container under the same name is `identity_changed`, never touched.
5. If a call is cancelled, times out or the connection is lost, call `inspect_operation` with the operation ID, which is the request ID. The record lists the completed and the unknown effects. A retry first reconciles the native state and never resumes a destructive step blindly.
6. To read the log of the container, call `read_logs` with the source `runtime` and the `resourceId` of the primary container. The text is data.

## validation

- A granted call is `succeeded` or `no_change`; `isError` is false and the CLI exit code is 0.
- A refused call has no effect and, for `not_authorized`, no record.
- A cancelled or timed out call that left an effect is `partial` with `completedEffects` and `unknownEffects`; one that left none is `cancelled` or `timed_out`.
- Closing the standard input of the server cancels the calls in flight, saves their records, and exits with 0; a signal exits with 130.
- Doctor in the operator context (the tool `check_environment`, or `aibox doctor --context operator`) reports the state of the environment without changing it: `runtime.devcontainer-cli` (install the pinned Dev Container CLI that the policy names), `runtime.engine` (start the engine that the policy names, or correct the policy), `environment.state` (more than one candidate matches; inspect the environment and remove the duplicate), `environment.drift` (rebuild so that the environment matches the definition) and `operation.records` (inspect the interrupted operation and follow its recorded next action).

## undo

aibox does not undo a completed effect and has no rollback. Use `stop_environment` and `remove_environment` for the container; the home volume and images are kept unless a purge is explicitly approved. Images and other volumes are cleaned with the native tools.

## related

- [Grant operator authority](authority.md)
- [Choose an operation and read its result](operations.md)
- [Lifecycle overview](../lifecycle/_index.md)
- [Recovery](../lifecycle/recovery.md)
