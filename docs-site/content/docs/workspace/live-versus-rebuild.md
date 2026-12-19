---
title: "Live versus rebuild"
description: "What a theme or prompt change does in a running workspace: which surface is live, which applies at the next prompt or start, and when an image rebuild is needed."
weight: 65
---

# Live versus rebuild

A theme change never kills, creates or restarts a pane, window, process or container. After you edit the definition or choose a theme, run `aibox refresh` inside the workspace container; aibox renders the files into a new generation and reports, for each surface, when the change takes hold. The scope `theme` is not offered: `aibox refresh --scope theme` is a usage error (exit code 2; the MCP tool answers `-32602`), because the theme part is always rendered by the refresh of the whole generation. `aibox refresh` outside the container is refused (the marker of the Feature `workspace/terminal` is absent, see [refresh](refresh.md)). No file is sent to a pane and no key is sent by a theme command.

## The surfaces and their states {#states}

| State | Meaning |
|---|---|
| `live` | applied to running processes now |
| `next_prompt` | applied at the next prompt of a shell that runs the init of the Feature |
| `next_start` | applied when the tool is started again; a running instance keeps its colours |
| `next_session` | applied when tmux starts (no server is running) |
| `native_override` | the native file of the user governs this surface; the generated one is not delivered or is layered below it |
| `rebuild` | needs a rebuild of the image before it can apply |
| `unavailable` | the surface cannot be determined; aibox never reports `live` for it |

| Surface | Default | Where a native file exists |
|---|---|---|
| `tmux` | `live` with a running server, `next_session` without one | `live` (your `tmux/user.conf` is layered on top) |
| `starship` | `next_prompt` | `native_override` (your `starship.toml` replaces the generated file) |
| `shell` | `next_prompt` | `next_prompt` (your own rc files run after the init and win) |
| `yazi` | `next_start` | `native_override` (your `yazi` directory replaces the generated one) |
| `lnav` | `next_start` | `next_start` (your `lnav/config.json` is layered on top, source native) |

The shell init defines `__aibox_theme_sync`, which at each prompt compares `generated/current` with the last one it saw and sources `theme/env.sh` once when it changed. A running Yazi or lnav keeps its colours until it is started again; `aibox-theme restart-tools` offers to restart the open ones (a pane that runs Yazi or lnav as its own start command, never a harness pane or a shell, with your consent and no `send-keys`).

## Run a refresh {#refresh}

```
aibox refresh --project examples/customized --format json
```

A refresh that renders the theme part lists its files in `changedFiles`. It never sets `sessionRestartRequired` for a theme or prompt change:

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "refresh_workspace",
  "requestId": "refresh-12",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "succeeded",
  "changedResources": [],
  "warnings": [],
  "evidence": [
    "operation-record:refresh-12"
  ],
  "target": {
    "scope": "local",
    "workspaceRoot": "/ROOT"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "data": {
    "changedFiles": [
      "file:aibox/generated/3f9a1c7e5b20/manifest.json",
      "file:aibox/generated/3f9a1c7e5b20/theme/chooser.tmux",
      "file:aibox/generated/3f9a1c7e5b20/theme/env.sh",
      "file:aibox/generated/3f9a1c7e5b20/theme/lnav/configs/aibox/theme.json",
      "file:aibox/generated/3f9a1c7e5b20/theme/selection.json",
      "file:aibox/generated/3f9a1c7e5b20/theme/starship.toml",
      "file:aibox/generated/3f9a1c7e5b20/tmux/palette.conf",
      "file:aibox/generated/3f9a1c7e5b20/tmux/powerkit-theme.sh",
      "file:aibox/generated/3f9a1c7e5b20/tmux/tmux.conf",
      "file:aibox/generated/3f9a1c7e5b20/yazi/theme.toml"
    ],
    "rebuildRequired": false,
    "sessionRestartRequired": false
  }
}
```

## When a rebuild is needed {#rebuild}

`rebuildRequired` is `true` if and only if the definition selects the Feature `workspace/theme` and the marker `/usr/local/share/aibox/theme/feature.json` of the image is absent or has another major version than the renderer accepts. The refresh of the tmux part still succeeds, no theme file is written, and the surfaces wait for a rebuild of the image (`aibox-theme` does not exist yet where the marker is absent, so the flag in the result is the whole report; where the marker is incompatible `aibox-theme status` shows every surface as `rebuild`):

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "refresh_workspace",
  "requestId": "refresh-13",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "succeeded",
  "changedResources": [],
  "warnings": [],
  "evidence": [
    "operation-record:refresh-13"
  ],
  "target": {
    "scope": "local",
    "workspaceRoot": "/ROOT"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "data": {
    "changedFiles": [],
    "rebuildRequired": true,
    "sessionRestartRequired": false
  }
}
```

A Feature that is installed but not selected renders no theme part; `aibox-theme status` then reports every surface as `unavailable` with no selection, and `aibox refresh --scope all` adds the warning `theme_deferred`.

## Status {#status}

```
aibox-theme status --format json
```

reads the `theme/selection.json` of the current generation, the markers of both Features and the native paths (by `stat` only); it resolves nothing itself and starts no process:

```json
{
  "schemaVersion": "aibox.theme-status/v1",
  "installed": true,
  "featureVersion": "1.0.0",
  "generation": "3f9a1c7e5b20",
  "selection": {
    "schemaVersion": "aibox.theme-selection/v1",
    "id": "projectious-deep",
    "family": "projectious",
    "mode": "dark",
    "effectiveMode": "dark",
    "modeSource": "configured",
    "variant": "deep",
    "variantApplied": true,
    "from": "settings",
    "prompt": "powerline-pastel",
    "promptFontClass": "powerline",
    "emphasis": "standard",
    "emphasisRaised": false,
    "emphasisOverrides": {},
    "signals": {
      "colorfgbg": null,
      "noColor": false,
      "italic": true
    }
  },
  "rebuildRequired": false,
  "sessionRestartRequired": false,
  "surfaces": {
    "tmux": {
      "state": "live",
      "source": "generated",
      "rule": null,
      "path": "tmux/user.conf",
      "symlink": false
    },
    "starship": {
      "state": "next_prompt",
      "source": "generated",
      "rule": null,
      "path": "starship.toml",
      "symlink": false
    },
    "shell": {
      "state": "next_prompt",
      "source": "generated",
      "rule": null,
      "path": null,
      "symlink": false
    },
    "yazi": {
      "state": "next_start",
      "source": "generated",
      "rule": null,
      "path": "yazi",
      "symlink": false
    },
    "lnav": {
      "state": "next_start",
      "source": "generated",
      "rule": null,
      "path": "lnav/config.json",
      "symlink": false
    }
  }
}
```

## What does not survive a rebuild {#persistence}

Native override files and the choice file live in your home directory. They survive a rebuild of the image only where the home is persistent (the example project mounts a named volume at `/home/aibox`); without a persistent home they do not, and the generated files come from the definition again. See [native overrides](native-overrides.md).
