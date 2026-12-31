---
title: "Install, update and uninstall aibox"
description: "Install the aibox v1 executable from a release, verify it, check for a newer version, update, go back and uninstall."
weight: 12
---

# Install, update and uninstall aibox

The installer `aibox-install.sh` is part of every v1 release. It works on Linux and macOS, on amd64 and arm64, and needs `bash`, `curl`, `tar` and a SHA-256 tool. It needs no root rights.

aibox itself has no command that updates or removes it, and the MCP server cannot do it either.

## Install

1. Download the installer of the release that you want:

   ```sh
   curl -fsSLO https://github.com/projectious-work/aibox/releases/download/v1.0.0-beta.1/aibox-install.sh
   ```

2. Read it, then see what it would do:

   ```sh
   bash aibox-install.sh install --version 1.0.0-beta.1 --dry-run
   ```

3. Install:

   ```sh
   bash aibox-install.sh install --version 1.0.0-beta.1
   aibox --version
   ```

The executable goes to `~/.local/bin/aibox`; choose another place with `--prefix DIR`. Shell completions for bash, zsh and fish, the licence and the third-party notices go below `share/` of the same prefix. Without `--version` the installer takes the newest stable v1 release, or the newest prerelease while there is no stable one.

To work with environments you also need Docker and the Dev Container CLI 0.89.0; see [Environment lifecycle](lifecycle/_index.md).

### If aibox v0 is installed

v0 uses the same path. The installer refuses to replace a file that it did not install. Either keep both, with `--prefix "$HOME/.local/aibox-v1"`, or pass `--replace-other`: the old executable then stays as `aibox.before-v1` in the same directory. Convert projects with the [migration guide](guides/migration.md).

## Verify

The installer stops when the archive does not match `SHA256SUMS`. To check who made the checksums, use a release that has `SHA256SUMS.sig` and a file of allowed signers that you trust, in the format of `ssh-keygen`:

```sh
bash aibox-install.sh install --version 1.0.0-beta.1 --allowed-signers ./allowed_signers
```

Each archive has an SBOM in SPDX format beside it. The file `aibox-v1.0.0-beta.1.provenance.json` names the source commit, the toolchain and the digest of every published file, Feature, Template and image.

## Check and update

```sh
bash aibox-install.sh check
bash aibox-install.sh update --dry-run
bash aibox-install.sh update
```

`check` changes nothing. `update` never goes back to an older version by itself; name the version with `--version` to do that.

## Uninstall

```sh
bash aibox-install.sh uninstall --dry-run
bash aibox-install.sh uninstall
```

Only the files that the installer wrote are removed, and a file that you changed is kept. Settings, logs, operation records, container homes, images and projects stay. There is no purge option: remove `~/.config/aibox` and `~/.local/state/aibox` yourself if you no longer need them. aibox v0 uses `~/.config/aibox` too.

## Features, Templates and the preview image

These are OCI artifacts that the Dev Container CLI and the container engine fetch; the installer does not touch them.

| Artifact | Reference |
|---|---|
| Features | `ghcr.io/projectious-work/aibox-features/<id>:1`, see the [tool catalog](tool-catalog.md) |
| Templates | `ghcr.io/projectious-work/aibox-templates/minimal:1` and `ghcr.io/projectious-work/aibox-templates/curated:1` |
| Preview image | `ghcr.io/projectious-work/aibox-preview`, by digest, see [LaTeX preview](workspace/latex-preview.md) |

Create a project from a Template:

```sh
devcontainer templates apply --workspace-folder . --template-id ghcr.io/projectious-work/aibox-templates/minimal:1
```
