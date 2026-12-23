---
title: "Lifecycle commands"
description: "The lifecycle commands, their flags, the input digest and the MCP tools."
weight: 10
---

# Lifecycle commands

All commands accept `--project PATH` (default: the working directory), `--config PATH`, `--runtime-context NAME`, `--policy ABSOLUTE_PATH`, `--request-id ID`, `--no-input` and the common output flags such as `--format`. The result of a command is written to standard output only, as one envelope for `json`. `attach` is the one exception.

Each mutating command acts on the definition of the selected `devcontainer.json`, through the native Dev Container CLI that the policy names.

## Build

`build` runs the native Dev Container CLI `build` and reports the inspected image identities.

```sh
aibox build --project examples/minimal --format json
```

Flags: `--expected-input-digest DIGEST`, `--frozen-lockfile` or `--no-frozen-lockfile` (the default is frozen), `--no-cache` and `--yes`. `--yes` requires `--expected-input-digest`. A build needs approval where the definition holds a sensitive request or its input changed since the last build or start ([Approval](approval.md)).

## Up

`up` creates and starts the environment, or starts a stopped one. It reports `no_change` where the primary container is already running and the input digest is unchanged, and `rebuild_required` where the input digest changed since the container was created.

```sh
aibox up --project examples/minimal --format json
```

The flags are those of `build` without `--no-cache`. The result lists the retained data, including the home volume.

## Status

`status` reads the environment and changes nothing. It reports the state (`absent`, `created`, `running`, `stopped` and others), the full container ID, the input digest and the classification of the definition. It needs no confirmation and takes no lock. Where a container is paused, the human output names it with the native command that unpauses it.

```sh
aibox status --project examples/minimal --format json
```

## Attach

`attach` is a human-only command with no MCP tool and no result envelope. It requires exactly one running container of the environment, rejects `--format json` and `--format yaml`, runs the native `exec` with `bash` and exits with the status of the child. `attach --harness NAME` is the emergency entry: it prints a briefing with the native recovery commands to standard error and starts the named harness binary directly, with no tmux, Yazi or status tooling. `cursor` is host-only and is refused. Where the container is not running, `attach` writes one line `aibox: <code>: <message>` to standard error.

## Stop

`stop` stops the running container by its exact ID. A container that is already stopped is `no_change`; a container that is absent is `identity_changed`, never `no_change`.

```sh
aibox stop --project examples/minimal --format json
```

## Remove

`remove` removes the container, never an image, and keeps every volume. It needs a confirmation: `--yes` together with `--resource-id` and `--expected-input-digest`, or a typed confirmation at a terminal.

```sh
aibox remove --project examples/minimal --resource-id <ID> --expected-input-digest <DIGEST> --yes --format json
```

`--yes` is a boolean flag. The ID and the digest that bind it are separate options, and `--yes` without them is a `usage_error` before the operation starts. See [Retention](retention.md) for what is kept and for `--purge-home`.

## Rebuild

`rebuild` builds first and only removes the old container where that preflight build succeeded, then runs `up`. It needs the same confirmation as `remove`. A failed build leaves the container untouched. It requires an existing container; creating an environment from nothing is `up`.

## Operation status

`operation status OPERATION_ID` reads the durable record of one operation: its state, the last confirmed step, the completed and unknown effects and the next action. It changes nothing. See [Recovery](recovery.md#operation-status).

```sh
aibox operation status <OPERATION_ID> --project examples/minimal --format json
```

### The input digest

Every request is bound to an input digest: a SHA-256 over the declared set of files of the definition (the configuration file, the lockfile and the files that the configuration names), bound to the policy and to the Dev Container CLI launcher. The digest detects changes in that declared set only. It does not cover the build context beyond the named files, a script's own dependencies, a base image tag or anything fetched at build time, and aibox does not claim that those are immutable. A local Feature counts with every file of its folder, and a file that a host hook names counts too. A changed digest between your check and the effect is `input_changed` and nothing happens. Without `--expected-input-digest`, the CLI binds the request to the digest it computed before taking the lock.

## MCP tools

`mcp serve --context operator --policy POL` serves seven tools: `inspect_environment`, `build_environment`, `start_environment`, `stop_environment`, `remove_environment`, `rebuild_environment` and `inspect_operation`. They run the same use case as the CLI and return the same result. There is no tool that approves, grants or edits policy, and no tool takes an actor, a policy path or an executable path as input; a mutating call needs a matching policy grant ([Approval](approval.md#grants)). `attach` has no tool.
