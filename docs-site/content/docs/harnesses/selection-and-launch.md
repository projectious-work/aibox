---
title: "Selecting and launching harnesses"
description: "Install a harness with its Feature, request it in customizations.aibox.harnesses, and see what aibox-harness launch does."
weight: 10
---

# Selecting and launching harnesses

Installing and launching are two separate choices, both made in the checked-in `.devcontainer/devcontainer.json`.

## Install {#install}

Select the Feature of the harness in `features`. The Feature installs the pinned executable at `/usr/local/bin/<binary>` in an image layer, so it is not in the home volume and it survives a rebuild unchanged. The `version` option accepts only the pin; any other value fails the build with `AIBOX_FEATURE_UNSUPPORTED_VERSION` and no image is produced. Installing a harness does not launch it. To use the launcher, also select `workspace/runtime`, which installs `/usr/local/bin/aibox-harness`.

```jsonc
"features": {
  "ghcr.io/projectious-work/aibox-features/ai/claude:1": {},
  "ghcr.io/projectious-work/aibox-features/node/node:1": {},
  "ghcr.io/projectious-work/aibox-features/ai/pi:1": {},
  "ghcr.io/projectious-work/aibox-features/workspace/runtime:1": {}
}
```

`ai/codex` and `ai/pi` require `node/node`, so select it too; without it the build fails with `DEPENDENCY_MISSING`. The example `examples/harnesses` selects `ai/claude`, `ai/opencode`, `ai/codex`, `ai/pi`, `node/node` and `workspace/runtime`, and its starter image installs no harness itself (`HARNESS=none`).

The Features are published with the aibox v1 releases. The example in the repository was made before the first one and still marks them unpublished.

## Launch {#launch}

Launch intent comes only from `customizations.aibox.harnesses`:

```jsonc
"customizations": {
  "aibox": {
    "schemaVersion": "1",
    "harnesses": {
      "order": ["claude", "opencode"],
      "launch": {"codex": {"enabled": false}}
    }
  }
}
```

A harness is requested when `launch.<id>.enabled` is true, or when it is in `order` and `enabled` is not false. `aibox-harness launch <id>` starts the harness at `/usr/local/bin/<binary>` with no argument and with exactly one added environment variable, `AIBOX_AGENT_HARNESS`. When the harness cannot be started, it prints one warning line and starts a login-like shell, so the pane always gives a shell. No harness receives the Docker socket or a host credential, and aibox never transfers a host credential to a harness; credential delivery stays the explicit, reviewed paths of the [credentials](../credentials/_index.md) recipes.

## Ordered panes {#ordered-panes}

The panes are the requested container harnesses in `order` sequence, followed by the other requested ones in catalog order. A harness that is requested but not installed keeps its pane position and starts a shell with a warning. `cursor` is never a pane. An identifier that is not valid or not in the catalog is ignored and reported once, without echoing it. A `harnesses` section that does not match the customization schema is ignored as a whole and reported as `launch_config_invalid`.

## Unavailable harness {#unavailable-harness}

When the executable is missing or not executable, the container still starts, the pane shows the warning line and a shell, and no other pane is affected. The warning line has the form `aibox-harness: <code> harness=<id> <detail>` and names one of `binary_missing`, `binary_not_executable`, `host_only`, `not_requested`, `not_in_catalog`, `no_selection` or `harness_exited`. A copy of a harness in the home, for example from a self-update, is never run by `aibox-harness`; after a rebuild the pinned executable runs again. Run `aibox-harness plan --probe` to see `binary_missing`, `binary_not_executable`, `binary_version_mismatch` and `home_copy_present`.

## Inspect {#inspect}

`aibox inspect --context local --project <dir> --format json` always returns `data.harnessState`: the status of each harness, the panes, the home and its mount, the authority summary and the findings. `aibox-harness plan` inside the container returns the same document without `--probe`; with `--probe` it adds whether each executable is present and matches its pin. For the example project the panes are `claude` and `opencode`, `codex` and `pi` are `installed_not_launched`.

## Upstream changes {#upstream-changes}

A pin changes only with a new tool catalog version. When a download or verification fails, the build fails with the error line of the tool catalog and no image is produced; the home volume is untouched. When a native file of a harness changes shape, the merge refuses that file and leaves it byte-identical. The upstream self-update switches are listed in the [catalog](_index.md#catalog) as information only.
