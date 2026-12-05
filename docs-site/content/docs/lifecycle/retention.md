---
title: "Retention and cleanup"
description: "What stop, remove and rebuild keep, what they remove, and the single purge of the home volume."
weight: 20
---

# Retention and cleanup

Persistent data outlives the container. Every result of `stop`, `remove` and `rebuild` lists what it left behind in `data.retainedData`.

## What is kept

`stop`, `remove` and `rebuild` keep and list, as `volume:<name>`, `bind:<source>`, `image:<id>` and `network:<name>`: every named volume, bind source, anonymous volume, image and non-default network of the container (the networks `bridge`, `host` and `none` are not listed). They also keep your project files and the operation records.

## What is removed

`remove` and `rebuild` remove the container itself. Nothing else is removed, except the one home volume that `--purge-home` removes.

## The home volume

The aibox home volume (a named volume such as `aibox-home-<devcontainerId>`) holds the container user's home, and with it whatever tools wrote there: configuration, history and possibly tokens. `remove` retains the home volume, and it does not revoke any token or session that the volume holds. Treat the home volume as sensitive data. aibox does not claim that a container, an image or a volume holds no secret.

## Images

aibox never removes an image, not on `remove`, not on `rebuild`, and not on any failure. Image IDs are listed as retained data so that you can find them.

## Manual cleanup

Cleaning up volumes, images and networks is manual cleanup with the native tools, after you read the retained data list of the result. For example, `docker volume ls`, `docker image ls` and `docker network ls` show them, and the matching `rm` commands delete them. aibox does not prune, and it never deletes by name pattern. Revoke any credential at its provider; deleting a volume does not do that.

## Purging the home volume

`--purge-home` is the one exception, and it is accepted by `remove` only. It needs `--home-volume NAME` and a confirmation that shows the volume name:

```sh
aibox remove --project examples/minimal --resource-id <ID> --expected-input-digest <DIGEST> --purge-home --home-volume <NAME> --yes --format json
```

The home volume is purged only with `--purge-home` and the typed confirmation of the volume name, or with `--yes` together with `--resource-id`, `--expected-input-digest` and `--home-volume`. At a terminal, aibox shows the volume name, its driver and the containers that reference it, and requires NAME typed exactly. Over MCP, a policy grant with `allowPurgeHome` true is needed ([Approval](approval.md#grants)).

Before any effect, aibox proves that the volume is the home volume of this environment: the name matches `aibox-home-<devcontainerId>`, the primary container mounts it under `/home/` or `/root`, an earlier successful record of this environment lists it, it is a plain `local` volume with no options or labels, and no container outside this operation uses it. A request that fails any proof is refused and removes nothing. After the container is confirmed removed, aibox runs `volume rm NAME`: only that volume. The result lists it in `data.purged`. A repeated request completes an interrupted purge. A Compose environment is refused ([Compose](compose.md#stop-and-remove)).
