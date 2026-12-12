---
title: "Login and private state"
description: "Where harness logins and private files live, what survives which event, and the native commands that delete them."
weight: 20
---

# Login and private state

A harness writes its login and its private files into the home of the container user, through its own login command. aibox never reads, copies, prints, logs or transfers them.

## Where state lives {#where-state-lives}

All private state is in one place: the home of the container user (`/home/aibox` for the user `aibox`, `/home/dev` for `dev`, `/root` for root). The starter template mounts a project-scoped named volume there, and a bind mount is the alternative. aibox adds no volume, no per-harness mount and no reconciler. The state directories of each harness are in the [catalog](_index.md#catalog). The entire home volume is sensitive data (credential-transfer@v2 CT-014). Shell history, tool configuration and caches sit next to the logins.

The harness executables are not state. They are image layers in `/usr/local/bin`.

## What survives {#what-survives}

| Event | Home | Project |
|---|---|---|
| Container stop | kept | kept |
| Container removal | kept | kept |
| Image rebuild, a changed Feature or base | kept | kept |
| A harness is disabled | kept | kept |
| A harness Feature is removed and the image rebuilt | kept | kept |
| `customizations.aibox` edited, `aibox-harness merge` run | kept | only managed entries change |
| The project folder is moved or renamed | the old named volume stays and a new empty one is created | kept |
| You delete the volume or the bind directory | lost | kept |

## Disable and remove {#disable-and-remove}

State of a disabled or removed harness is kept; there is no purge. Removing it from `order`, setting `enabled` to false or removing its Feature leaves its directories as inert files, and a later reinstall finds the login again.

## Moving a project {#moving-a-project}

The named volume is scoped to the Dev Container identity, which changes when the project folder moves or is renamed. The old volume stays, and the new container starts with an empty home, so you log in again. Copy the state yourself with native commands if you want to keep it, and delete the old volume when you no longer need it.

## Deleting state {#deleting-state}

aibox has no command that deletes state. The native commands below are yours to run, after you have decided what to keep. Each one destroys every login it covers.

```sh native-cleanup
# on the host: list, then delete the named home volume of this project (all logins and all private files)
docker volume ls
docker volume rm <exact volume name>
```

```sh native-cleanup
# in the container: delete the state of one harness (that login only), after the harness has stopped
# claude
rm -r "$HOME/.claude" "$HOME/.claude.json"
# codex
rm -r "$HOME/.codex"
# gemini
rm -r "$HOME/.gemini"
# aider
rm -r "$HOME/.aider"
# continue
rm -r "$HOME/.continue"
# copilot
rm -r "$HOME/.copilot"
# opencode
rm -r "$HOME/.config/opencode" "$HOME/.local/share/opencode" "$HOME/.local/state/opencode"
# hermes
rm -r "$HOME/.hermes"
# tau
rm -r "$HOME/.tau"
# vibe
rm -r "$HOME/.vibe"
# pi
rm -r "$HOME/.pi"
```

For a bind home, delete the bind directory on the host with your own tools.

## Custom user and bind home {#custom-user-and-bind-home}

The home path follows `remoteUser`, else `containerUser`: `/home/aibox` for the default, `/home/dev` for the `custom-user` example. `aibox inspect` reports the home, its mount kind (`named_volume`, `bind`, `other`, `none` or `not_inspected`) and whether it is persistent. The `bind-home` example mounts `${localWorkspaceFolder}/.aibox-home`, which the project ignores; the state is then files on the host, owned by the host user's mapping. Without a mount at the home path the state is lost with the container, which `aibox inspect` reports as `home_not_persistent`.

## Not a secret store {#not-a-secret-store}

The home volume is a convenience for logins that the harnesses make, not a vault. Do not rely on it to protect a credential, and do not store a credential there that you cannot revoke. aibox never transfers a host credential to a harness. To deliver one, use the explicit paths of the [credentials](../credentials/_index.md) pages and read their review cards first.
