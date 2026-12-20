---
title: "Select and launch AI harnesses"
description: "Select harness Features, request their launch, keep the private home persistent, find out why an agent does not start after a rebuild and read the harness findings of doctor."
weight: 130
---

# Select and launch AI harnesses

## applies-to

This guide applies to aibox 1.x. Installing a harness and launching it are two separate choices, both made in `.devcontainer/devcontainer.json`: the Feature installs the pinned executable in the image, and `customizations.aibox.harnesses` requests the launch. aibox never reads, copies or transfers a harness login. The detail is in [Selecting and launching harnesses](../harnesses/selection-and-launch.md).

## prerequisites

- The Feature references of the harnesses and of `workspace/runtime`, which installs the launcher `aibox-harness`.
- The Feature `node/node` for harnesses that need it, such as `ai/codex` and `ai/pi`.
- A persistent home for the container user: a named volume or a reviewed bind mount in `mounts`.

## procedure

1. In `.devcontainer/devcontainer.json` select the harness Features in `features` and add `workspace/runtime`. Leave the option `version` at its default: a harness accepts only its pin.
2. Request the launch in `customizations.aibox.harnesses`: the list `order` and, per harness, `launch.<id>.enabled`. A harness is requested when `enabled` is true, or when it is in `order` and `enabled` is not false.
3. Persist the home of the container user with a mount, so that logins and private files survive a rebuild. A read-only home mount stops the harness from writing its state.
4. Do not request sensitive delivery of a host credential for a harness; doctor reports it.
5. Rebuild the container with the Dev Container CLI. The executable is an image layer in `/usr/local/bin`; the home volume keeps your login.
6. Read the harness state before and after the rebuild:

   ```sh
   aibox inspect --context local --project . --format json
   ```

7. Run doctor and read the harness findings: the static ones come from the definition and the probes run inside the container only.
8. If an agent does not start after a rebuild, read the warning line of its pane: `binary_missing` or `binary_not_executable` means the image lacks the executable, `not_requested` means step 2 is missing, `not_in_catalog` means the identifier is wrong.

## validation

- `data.harnessState` of the inspect result lists each harness, the panes, the home and its mount, and the findings. The panes are the requested harnesses in `order`.
- Doctor reports these codes, each with the fix: `harness.launch_config_invalid` (the harnesses section does not match its schema and was ignored; correct it), `harness.harness_invalid_id` and `harness.harness_not_in_catalog` (fix the identifier), `harness.launch_requested_not_installed` (select the Feature), `harness.installed_not_launched` and `harness.order_entry_disabled` (information: request the launch or leave it), `harness.host_only_no_pane` (a host-only harness never has a pane), `harness.version_unsupported` (use the pinned version), `harness.home_user_unknown` (name a valid `remoteUser` or `containerUser`), `harness.home_not_persistent`, `harness.home_not_inspected` and `harness.home_read_only` (mount a writable persistent home), `harness.sensitive_request_present` (remove the request), `harness.binary_missing`, `harness.binary_not_executable` and `harness.binary_version_mismatch` (rebuild the image), `harness.home_copy_present` (remove the copy of the executable in the home bin directory) and `harness.runtime_endpoint_visible` (do not expose the container runtime endpoint in the workspace).
- The change needs a rebuild of the container.

## undo

Remove the Feature, the entries of `harnesses` and the mount you added from `.devcontainer/devcontainer.json` and rebuild. Disabling or removing a harness keeps the home; delete the volume yourself with the native tools to remove a login.

## related

- [Grant operator authority](authority.md)
- [Diagnose a workspace with doctor](doctor.md)
- [Select, version and disable optional tools](tools.md)
