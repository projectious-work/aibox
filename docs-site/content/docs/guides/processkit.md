---
title: "Add processkit (or another content product) as a Dev Container Feature"
description: "Add a content product such as processkit to a workspace as a third-party Dev Container Feature: the devcontainer.json snippet, the pin, forks, the owner name, the first run, detach and status."
weight: 40
---

# Add processkit (or another content product) as a Dev Container Feature

processkit, and any other content product that brings skills, context files or MCP servers, reaches a workspace as a Dev Container Feature that its publisher builds and releases. aibox does not install, fetch, verify or configure processkit; the Dev Container CLI installs the Feature like any other. A workspace without a content Feature is a complete harness-only workspace.

## snippet

Add the runtime Feature of aibox, which delivers `aibox-harness`, and the reference of the content Feature to `features` in `.devcontainer/devcontainer.json`. The reference of the processkit Feature is whatever its publisher releases; it is shown here as a placeholder, because no release is verified yet.

```json
{
  "features": {
    "ghcr.io/projectious-work/aibox-features/workspace/runtime:1": {},
    "<processkit-feature-reference>@sha256:<digest>": {}
  }
}
```

Read the options and the first-run notes of the publisher before you build. Rebuild the Dev Container to install the Feature.

## pin

Pin the Feature by version tag or, better, by digest (`@sha256:<digest>`); the Dev Container CLI records it in .devcontainer/devcontainer-lock.json; aibox does not resolve it. aibox does not fetch, verify or install the Feature beyond what the Dev Container CLI does for every Feature. Commit the lockfile with the definition, and review a change of the reference like any other change of a dependency.

## forks

A fork of processkit is another Feature reference; pin it the same way. aibox has no list of known forks and no fork option. A fork that registers entries should use an owner name of its own (see the owner-and-merge section).

## owner-and-merge

The Feature registers its MCP servers and hooks by calling aibox-harness merge from postCreateCommand under its own owner name. Every entry that the merge writes carries a marker with that owner. The owner name matches `^[a-z][a-z0-9-]{0,31}$`. The names `aibox` and `migration` are reserved by aibox, and `processkit` is reserved for the processkit Feature. Uniqueness among publishers is by convention: two Features that use one owner name treat each other's entries as their own.

The Feature passes no `--harness`, so the merge targets only the harnesses that your definition includes and reports the others as `unsupported`. Registered entries are never written to Cursor files because Cursor runs on the host. No permission, allow-list or approval setting is written, and no value of an environment variable.

A personal entry with the same name is never replaced; removing the Feature's entries never touches personal entries. An entry of another owner and an entry that you edited are kept in the same way. aibox never writes AGENTS.md, context/ or other files of a content product; what the product installs there is its publisher's business.

## first-run

Adding a content Feature lets it add marked entries to your project's harness files when the container is created; they appear in git status. Review and commit them like any other change. A second run with nothing changed changes no file. If a harness file of yours is not valid JSON, the merge refuses it, leaves it byte-identical and reports one line on stderr; the container still starts.

If `aibox-harness` is not on `PATH`, because the runtime Feature is not in the definition, the Feature prints one line and registers nothing.

## detach-first

Run the Feature's detach call before you remove the Feature from devcontainer.json. The detach call runs the same merge with an empty source of the owner; it removes the unedited entries and hooks of that owner and nothing else. The Dev Container specification has no uninstall step, so entries stay, marked with their owner, if you remove the Feature first. Run the merge by hand with an empty source of the owner to remove them later.

## status

inspect does not list the entries of a Feature yet; use the Feature's status call. The status call is the same merge with `--dry-run` and the Feature's own source: it lists each entry with the action and the reason and writes nothing. Listing registered entries in inspect needs a later version of the harness state contract (harness-state@v3).

## trust

A content Feature runs its publisher's code in the container with your user's authority. aibox's guarantees cover only the entries it registers through aibox-harness merge, and inspect cannot see what a Feature's metadata requests. Read a Feature's `devcontainer-feature.json` before you add it: it should declare none of `privileged`, `capAdd`, `securityOpt`, `init`, `entrypoint`, a mount of a runtime socket or of a host path, and no secret value in `containerEnv`.

To write a Feature that follows this contract, read [Write a content Feature that cooperates with aibox](../content-features/write-a-content-feature.md). To see what stays yours, read [Your entries stay yours](../content-features/personal-entries.md). Coming from v0, read [From aibox v0](../content-features/v0-differences.md).
