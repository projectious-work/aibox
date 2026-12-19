---
title: "Native overrides"
description: "How to keep your own tmux, Starship, Yazi and lnav configuration next to the generated theme, and how aibox treats it."
weight: 64
---

# Native overrides

aibox writes no file that you own. The generated theme files live below `$XDG_CONFIG_HOME/aibox/generated/`; a native override is a file of the consuming tool in your persistent home, which a refresh never touches. aibox only looks at whether the native path exists (`stat`), never reads its content, and never creates, changes, deletes or links it.

## Paths and rules {#paths}

| Consumer | Native path (below `$XDG_CONFIG_HOME`) | Rule |
|---|---|---|
| tmux | `tmux/user.conf` | layered: loaded after the generated configuration and wins key by key |
| Starship | `starship.toml` | replaces: the generated file is not used while the native path exists |
| Yazi | `yazi` (a directory) | replaces: the generated `yazi` directory is not used |
| lnav | `lnav/config.json` | layered: read after the generated theme document |
| shell | none | your own rc files run after the init and win |

A native path counts if `stat` (which follows links) finds a regular file (`starship.toml`, `user.conf`, `config.json`) or a directory (`yazi`). A symbolic link that resolves to the expected kind counts, and `aibox-theme status` shows `symlink` true. Anything else (a directory where a file is expected, a file for a directory, a dangling link) is **ignored** with the reason `not_a_regular_file` or `not_a_regular_directory`, and the generated file applies.

## Start from the generated file {#show}

`aibox-theme show CONSUMER` prints the generated file of the current generation, byte for byte, so that you can start your own file from it:

```
aibox-theme show starship > "${XDG_CONFIG_HOME:-$HOME/.config}/starship.toml"
```

`CONSUMER` is `tmux`, `starship`, `shell`, `yazi` or `lnav`. Without a generation it fails with exit code 1 and a message. aibox never copies a native file back into a generation.

## Project-level overrides {#project}

The setting `customizations.aibox.workspace.emphasis_overrides` of the definition is the project-level override of the decoration of single roles (see [themes](themes.md#emphasis)).

## Persistence {#persistence}

Native files survive a rebuild of the image where the home is persistent (a volume or a reviewed bind mount of `/home/aibox`). Without a persistent home they do not survive, and neither does the choice file of `aibox-theme choose`. See [live versus rebuild](live-versus-rebuild.md#persistence).
