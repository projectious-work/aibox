---
title: "Select, version and disable optional tools"
description: "Select optional tool Features, pick a catalog version, fix a tool version that is not allowed in devcontainer.json, remove a tool and check that the selected tool is installed."
weight: 80
---

# Select, version and disable optional tools

## applies-to

This guide applies to aibox 1.x. Optional tools are standard Dev Container Features that the project selects in `.devcontainer/devcontainer.json`; aibox installs nothing by itself, and `customizations.aibox` never installs a tool. The full list is the [Tool catalog](../tool-catalog.md). Actor: the user or the project agent edits the files named in this guide.

## prerequisites

- The `aibox` executable on your `PATH` and a project with a Dev Container definition.
- The Feature reference and the version of the tool from the catalog; a Feature that has a `version` option accepts only the listed values.
- The pinned Dev Container CLI to rebuild.

## procedure

1. Find the tool in the [Tool catalog](../tool-catalog.md) and copy its Feature reference and a listed version.
2. In `.devcontainer/devcontainer.json` add the reference to the `features` object with the option, for example `"ghcr.io/projectious-work/aibox-features/node/node:1": { "version": "26.13.0" }`. Omit the option to get the default version.
3. Do not write `latest`, a range or a URL as a version: the build fails. A version outside the listed values is reported by doctor as `feature.options` with the reason `value_outside_enum`; pick a listed value.
4. Select the runtimes that a tool needs yourself where the catalog says "select"; features listed under "adds" are installed automatically. A bundle `.../all` and one of its members at another version cannot be selected together.
5. To disable a tool, remove its Feature from `features`; there is no `enabled` option.
6. Check the definition:

   ```sh
   aibox inspect --context local --project . --format json
   ```

7. Run doctor for the option check and rebuild the container with the Dev Container CLI so that the change takes hold.
8. After the rebuild, run doctor inside the workspace: `feature.installed` is `passed` for each selected Feature that has an install marker. Outside a container the check is `unavailable` with the reason `not_in_container`, and a run that asks for it is then incomplete. It judges only the Features that leave an install record (the Features of the aibox catalog and the project-local Features that hold `lib/aibox-feature.sh`), and only in the container of this project; every other case is `skipped` with the reason `not_applicable`.

## validation

- `aibox inspect --context local --project . --format json` lists each selected Feature reference with its options.
- Doctor reports no failed `feature.options`; a failed `feature.installed` with the reason `not_installed` means the container was not rebuilt after the edit.
- The change is live only after a rebuild; a running container keeps its old image.
- Expected result: doctor shows no failed `feature.options` and the selected tool is installed after the rebuild.

## undo

Remove the Feature entry or restore the previous version in `.devcontainer/devcontainer.json` and rebuild. Home volume data is not removed by a rebuild.

## related

- [Adapt a Feature](adapt-feature.md)
- [Create a Feature from the template](features.md)
- [Diagnose a workspace with doctor](doctor.md)
