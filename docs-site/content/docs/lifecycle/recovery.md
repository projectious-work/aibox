---
title: "Recovery"
description: "Partial results, the operation record, stale operations and the refusals identity_changed and busy."
weight: 30
---

# Recovery

aibox saves a durable operation record before it acts and updates it after each step. The record is how you, or an agent without your conversation history, find out what happened.

## Partial results

An operation that completed some effects and not others ends `partial`, and a failure before any effect ends `failed`. The result lists the completed effects and the unknown effects. aibox never retries a step, resumes an interrupted operation, rolls an effect back or deletes a volume, image or network on its own after a failure. What to do next is your decision, with the native tools where needed.

## Operation status

Use operation status to read a record. It returns the state, the original operation, the last confirmed step, the completed and unknown effects, the next action, `data.stale` and `data.observed` (a read-only observation of each resource of an unknown effect). It changes no record and no resource and takes no lock. An ID without a record for the project is `invalid_input` with code `unknown_operation`.

```sh
aibox operation status <OPERATION_ID> --project examples/minimal --format json
```

## Stale operations

A record that was left non-terminal (the process was killed, the host restarted) is reported with `stale` true where the environment lock is free. A stale record is inspection-only: it is never resumed. The next mutating operation of the same environment reconciles it under the lock: it observes, read-only, the resource of each unknown effect, promotes an effect whose result it observes, and saves the record as `partial` or `failed` with the last step `reconciled`. Reconciliation never runs a mutating command. A request that carries the ID of a non-terminal record is `busy` while the lock is held and is reconciled otherwise.

## Interrupted up

If `up` was interrupted, the container may exist, may be created but not started, or may not exist. Read the record, then `status`. A record whose `up` effect is unknown names `container:unresolved` until reconciliation finds exactly one new container; where it finds two or more, or cannot read the engine, the result is `recovery_required` and you inspect the engine by hand with `docker ps -a`. Run `up` again only after that; it starts the existing container and does not create a second one.

## Identity changed

`identity_changed` means the container, the runtime endpoint or the labels no longer match the request. It is returned where the ID of the request no longer exists, where the same name belongs to a different ID, where the runtime endpoint fingerprint differs from the one in your policy, or where the member set of a Compose environment changed. aibox applies no effect and never substitutes another container. Run `status` to see the current container and make a new request with its ID and digest.

## Busy

Only one mutating operation runs for an environment. Where the lock is not acquired within `execution.lockWaitSeconds` (default 30), the result is `refused` with the error `busy`, no effect, and evidence that names the newest non-terminal record as `operation-record:<id>`. Read that record with operation status, wait for the operation to end, then try again.

## Paused containers

While aibox builds, it pauses the running containers that can write the project, so that the input cannot change under the build, and unpauses them afterwards. A running agent in the workspace is frozen for that time, with all its processes. Where a container cannot be unpaused, the result is `partial` with `postcondition_failed` and names the container; `status` lists it with the command that unpauses it. The next mutating operation unpauses containers that a stale record lists, before it does anything else.

After an upgrade, a record of an older aibox stays readable. Before a downgrade, let no operation record be non-terminal and no container paused, then move the record directory away: an older aibox cannot read a newer record and behaves as if it did not exist.
