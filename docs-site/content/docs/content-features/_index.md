---
title: "Content products as Dev Container Features"
description: "A content product such as processkit is a third-party Dev Container Feature; aibox guarantees only what passes through aibox-harness merge."
weight: 36
---

# Content products as Dev Container Features

## What it is {#what-it-is}

A content product brings project content and agent tooling to a workspace: skills, context files, processes, MCP servers and hooks. processkit is the worked example. A content product reaches a workspace as a third-party Dev Container Feature that its publisher builds and releases. It registers its MCP servers and hooks through `aibox-harness merge` under an owner name of its own, and aibox guarantees what that merge does, whoever the publisher is.

- [Add processkit (or another content product) as a Dev Container Feature](../guides/processkit.md) is the recipe.
- [Write a content Feature that cooperates with aibox](write-a-content-feature.md) is the contract for publishers.
- [Your entries stay yours](personal-entries.md) states what the merge never changes.
- [From aibox v0](v0-differences.md) maps the v0 keys to this model.

## aibox does not install {#aibox-does-not-install}

aibox does not install, fetch, verify or configure processkit; the Dev Container CLI installs the Feature like any other. aibox has no processkit option, executable, pin, lockfile or installer interface. Pin the Feature by version tag or, better, by digest; the Dev Container CLI records it in .devcontainer/devcontainer-lock.json; aibox does not resolve it. aibox never writes AGENTS.md, context/ or other files of a content product.

## Harness only {#harness-only}

A workspace without a content Feature is a complete harness-only workspace. It holds no file, executable, process, mount or environment variable that aibox put there for a content product, and `aibox inspect` gives it the same `data.harnessState` as a workspace that has a content Feature in its definition: inspect reads only the project definition and never sees what a Feature registers. For the entries of a Feature, use the Feature's status call.
