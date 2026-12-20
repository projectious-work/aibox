---
title: "Write a content Feature that cooperates with aibox"
description: "The small contract that a third-party content Feature follows: one owner name, one merge call from postCreateCommand, and no writes to aibox-owned or personal entries."
weight: 20
---

# Write a content Feature that cooperates with aibox

## The contract {#contract}

A content Feature is a Dev Container Feature that installs a content product. To cooperate with aibox it follows eleven rules, CF-1 to CF-11 in the specification: it chooses one owner name; it registers MCP servers and hooks only through `aibox-harness merge` from `postCreateCommand`; its source document names environment variables only and gives every entry a `harnesses` list without `cursor`; it prints one line and exits 0 when the helper is absent; it passes no `--harness`; it writes no file that the merge owns and no entry that it does not own; its registration is idempotent; it ships a detach call and a status call; it is referenced by tag or digest; and it asks for no extra authority. The sections below give each rule. A Feature that follows them gets the guarantees of [Your entries stay yours](personal-entries.md).

## Owner name {#owner-name}

Choose one owner name that matches `^[a-z][a-z0-9-]{0,31}$` and is your own. The names `aibox` and `migration` are reserved, and `processkit` is reserved for the processkit Feature. The name is the namespace of every entry that the Feature registers. Uniqueness among publishers is by convention; there is no registry. The merge accepts any name of the pattern without a change to aibox.

## Registration from postCreateCommand {#postcreate-merge}

Run `aibox-harness merge --source FILE --project DIR --kind all --format json` from the `postCreateCommand` declared in `devcontainer-feature.json`, never from `install.sh`: the project is not mounted while the image builds. DIR is the working directory of the lifecycle command, which is the workspace folder, or a `--project` argument of a manual run. Declare `installsAfter` for `ghcr.io/projectious-work/aibox-features/workspace/runtime`, which delivers `aibox-harness`. Registration at container creation is an act of the user who added the Feature.

Running the registration again with nothing changed changes no file. A detach call is the same merge with a source of your owner that holds `mcpServers: []` and `hooks: []`; a status call is the same merge with `--dry-run`. The fixture Feature `pkfix` in `docs/specs/processkit-integration/v1/fixtures/project/.devcontainer/pkfix` is a complete example.

## The harnesses member {#harness-member}

The source document validates against the `managed-entries` schema of harness-state@v2. Every entry of `mcpServers` and `hooks` carries `harnesses`, a non-empty list of the harnesses that the Feature supports, without `cursor`. The Feature passes no `--harness`, so the merge targets only the harnesses that the project definition includes and reports the others as `unsupported` with exit 0. A named harness would be written even when the project did not select it.

## Cursor is the host {#cursor-is-host}

Registered entries are never written to Cursor files because Cursor runs on the host. The files `.cursor/mcp.json` and `.cursor/hooks.json` are read by the editor on the host with host authority; a Feature never writes below `.cursor/`.

## No permissions {#no-permissions}

No permission, allow-list or approval setting is written. The source document holds no permission, allow, deny, approval, sandbox, trust, network, header or value member; the schema has none. An entry names environment variables, never a value, a token or a header.

## Absent helper {#absent-helper}

When `aibox-harness` is not on `PATH`, the registration call prints one line on stderr and the call is a no-op with exit 0, so that a workspace without the runtime Feature still starts.

## Refused merge {#refused-merge}

A merge that exits non-zero, for example because a harness file of the user is not strict JSON, is reported in one line on stderr. From `postCreateCommand` the call then ends with exit 0, so that a refused file never fails the container creation. A manual register, status or detach passes the exit code on unchanged.

## Authority {#authority}

A content Feature runs its publisher's code in the container with your user's authority. A Feature declares none of `privileged`, `capAdd`, `securityOpt`, `init`, `entrypoint`, a `mounts` entry of a runtime socket or a host path, and puts no secret value in `containerEnv`. It never writes the files that the merge owns other than through the merge, never writes the project definition, `customizations.aibox`, `aibox.lock` or `.devcontainer/devcontainer-lock.json`, and never edits an entry that it does not own. Put other files of a harness directory (skills, commands) under a path namespaced by your owner name. Document the Feature reference, so that users can pin it by tag or digest.
