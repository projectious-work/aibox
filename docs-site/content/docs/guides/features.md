---
title: "Create a Feature from the template"
description: "Create a project-local Dev Container Feature from the read-only feature template, give it a version option and a pinned digest, select it in devcontainer.json, check it and fix a stale lock file."
weight: 60
---

# Create a Feature from the template

## applies-to

This guide applies to aibox 1.x. It creates a project-local Dev Container Feature for a tool that you own: a directory below `.devcontainer/features/`, selected from `.devcontainer/devcontainer.json` as `./features/<id>`. To copy an existing aibox Feature and add a version instead, read [Adapt a Feature](adapt-feature.md). Actor: the user or the project agent edits the files named in this guide.

## prerequisites

- The `aibox` executable on your `PATH` and a project with a Dev Container definition.
- The producer's release archive of your tool and its SHA-256 for every architecture that you support (amd64 and arm64).
- The pinned Dev Container CLI to build; aibox does not build for you in this task.

## procedure

1. Read the template `feature` from the store: the resource `aibox://templates/v1/feature`, or the tool `get_template` with the template `feature`. It holds `devcontainer-feature.json`, `install.sh`, `lib/catalog.sh` and `lib/aibox-feature.sh`. The template is read-only; aibox writes no project file.
2. Create `.devcontainer/features/<id>/` and write the four files into it, keeping the directory layout. Use a lowercase `<id>` made of letters, digits and dashes.
3. In `.devcontainer/features/<id>/devcontainer-feature.json` set `id` and `name` to `<id>` and list your versions in the `enum` of `options.version`; the `default` must be one of them.
4. In `.devcontainer/features/<id>/lib/catalog.sh` set `AIBOX_FEATURE_ID` to `local/<id>` and `AIBOX_FEATURE_VERSIONS` and `AIBOX_FEATURE_DEFAULT_VERSION` to the same versions as the manifest.
5. In `.devcontainer/features/<id>/install.sh` replace the URL and the installed name, and replace the all-zero placeholder of each version and architecture by the SHA-256 of the producer's archive. While a placeholder is left, the installer fails closed with `AIBOX_FEATURE_VERIFICATION_FAILED` and doctor reports `feature.adaptation` with the reason `digest_malformed`.
6. Select the Feature in `.devcontainer/devcontainer.json`, with the option `version`:

   ```jsonc
   "features": {
     "./features/example": { "version": "1.0.0" }
   }
   ```

7. Run doctor and fix the findings of this guide: `feature.reference` (a reference is a registry reference or a `./` path below `.devcontainer` and its directory exists), `feature.manifest` (the `id` equals the directory name and the defaults are in their enums), `feature.options` (set only declared options with declared values) and `feature.lock`:

   ```sh
   aibox doctor --context local --project . --format json
   ```

8. If the lock file is missing or old (`feature.lock`), or a registry digest changed (`feature.lock-current`, online in the operator context only), create or refresh `.devcontainer/devcontainer-lock.json` with the pinned Dev Container CLI, review it and commit it.
9. Rebuild the container with the Dev Container CLI so that the Feature is installed.

## validation

- Doctor reports no failed finding of severity `error` for the Feature codes, and `feature.adaptation` passes once the digests are real.
- `aibox inspect --context local --project . --format json` lists `./features/<id>` as a Feature reference with its option.
- After the rebuild the tool runs in the container and the install marker of `local/<id>` names the version.
- The change is live only after the rebuild; a running container keeps its old image.
- Expected result: doctor shows no failed Feature finding and the tool runs in the rebuilt container.

## undo

Remove the `./features/<id>` entry from `.devcontainer/devcontainer.json`, delete the directory `.devcontainer/features/<id>` and rebuild. The lock file entries of registry Features are not touched by this.

## related

- [Adapt a Feature](adapt-feature.md)
- [Select, version and disable optional tools](tools.md)
- [Diagnose a workspace with doctor](doctor.md)
