---
title: "aibox v1.0.0-beta.1"
description: "Release notes of the first beta of aibox v1."
draft: false
---

# aibox v1.0.0-beta.1

The first beta of aibox v1. v1 is a new product line: one Go executable that
works on standard Dev Container definitions and delegates to the pinned Dev
Container CLI. aibox v0 stays the current release. Use the beta to evaluate v1
and to try the migration on a copy of a project.

`v1.0.0-alpha.1` came from an earlier design that was given up. Nothing of its
configuration or commands applies to this release.

## What you get

- **The `aibox` executable** for Linux and macOS, on amd64 and arm64: inspect a
  project, build, start, stop, rebuild and remove its environment, attach to
  it, read logs, run `doctor`, and migrate a v0 project. The same operations
  are available to MCP clients through `aibox mcp serve`.
- **Tool Features** at `ghcr.io/projectious-work/aibox-features`: languages,
  AI harnesses, cloud and infrastructure tools, documentation tools, LaTeX,
  previews and the tmux workspace, each selected in `devcontainer.json`.
- **Templates** at `ghcr.io/projectious-work/aibox-templates`: `minimal` and
  `curated`.
- **The preview image** `ghcr.io/projectious-work/aibox-preview` for the
  read-only LaTeX preview in a browser.

## Changed from v0

- The project configuration is the standard `.devcontainer/devcontainer.json`.
  aibox v1 reads no `aibox.toml` except to migrate it.
- An operation that changes something on the host needs an operator policy
  that you write outside the project.
- aibox does not update or remove itself. The installer does that.
- processkit is no longer built in. It is one possible third-party Feature.

## Limits of this beta

- Operations with containers were tested on Linux on amd64 with Docker Engine
  only. macOS and Linux on arm64 have no such test yet. The page "Supported
  targets" of the documentation lists what was tested. Remote container engines
  are refused.
- The tmux workspace needs about 4 seconds to start. When a loaded machine needs
  more than 5 seconds, aibox opens a plain shell instead.
- The Features carry their own versions, not the version of aibox. The `aibox`
  inside a workspace reports the version of the Feature `workspace/terminal`.
- The documentation of the current v0 release stays at the root of the site.

## Install

Download the installer, read it, and run it:

```sh
curl -fsSLO https://github.com/projectious-work/aibox/releases/download/v1.0.0-beta.1/aibox-install.sh
bash aibox-install.sh install --version 1.0.0-beta.1
```

The installer checks the archive against `SHA256SUMS`. It does not replace an
aibox v0 that it finds unless you pass `--replace-other`, and then it keeps the
old executable.

## Verify

Each archive has an SPDX SBOM beside it. `aibox-v1.0.0-beta.1.provenance.json`
names the source commit and tree, the toolchain and the digest of every file
and OCI artifact. If the release has a `SHA256SUMS.sig`, it is an SSH signature
over `SHA256SUMS`.

## Go back

```sh
bash aibox-install.sh uninstall
```

Settings, logs, container homes and projects stay. `aibox migrate rollback`
undoes a migration.
