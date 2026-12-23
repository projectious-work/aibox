---
title: "Migrate a v0 project to v1"
description: "Preview, apply and roll back the in-place conversion of a v0 project, then switch a named environment, export a snapshot, copy the old home into a new volume, back up and remove old files, and recover after a conflict."
weight: 45
---

# Migrate a v0 project to v1

## applies-to

This guide applies to aibox 1.x and to a project that was created by aibox v0. The migration converts the project in place: it writes a Dev Container definition from your v0 settings, keeps a private backup of each file that it replaces, and starts, builds and removes no container. Actor: the user runs the commands and edits the files named in this guide. It is also the migration reference for an unknown `schemaVersion` of `customizations.aibox`: aibox refuses such a definition and does not guess its meaning.

## prerequisites

- The `aibox` executable and the pinned Dev Container CLI, on a host with Docker. aibox 1.0 supports Linux on amd64 and macOS on Apple silicon, with Docker. No run on macOS is recorded yet.
- An operator policy at `~/.config/aibox/operator-policy.json` (or below `XDG_CONFIG_HOME`) that names your container runtime; [Grant operator authority](authority.md) describes it. `apply` and `rollback` ask the engine for its identity to lock the environment.
- The state directory (`XDG_STATE_HOME`, by default `~/.local/state`) outside the project, because it receives private copies. `apply` refuses otherwise.
- The v0 project under version control, or a copy of it. Stop the v0 container first: `docker ps` lists it, `docker stop CONTAINER` stops it.
- A backup of the home and of the project, made with your own tools before the first apply. The v0 home is the directory `.aibox-home` in the project and can hold credentials, so keep the archives private:

  ```sh
  umask 077
  tar -C "$PROJECT/$V0_HOME" -czf "$BACKUP/v0-home.tar.gz" .
  tar -C "$PROJECT" --exclude="./$V0_HOME" -czf "$BACKUP/v0-project.tar.gz" .
  ```

  Set `PROJECT` to the project root, `V0_HOME` to the name of the v0 home and `BACKUP` to a directory outside the project.

## procedure

1. Preview from the project root. It changes nothing and reports the plan, its digest and each finding:

   ```sh
   aibox migrate preview --project . --format json
   ```

   The default home mode `retain` keeps the v0 home and mounts from it what v0 mounted. For an empty new volume instead, write `{"schemaVersion":"aibox.migration-decisions/v1","home":{"mode":"new-home"}}` to a file and give its absolute path with `--decisions` to `preview` and `apply`.
2. Read every finding. If audio is on and your v0 settings also set `PULSE_SERVER` or `AUDIODRIVER` to another value, the preview stops with `conflicting_alias`: remove that variable, or set `pulse_server` in `[audio]` to the same value as `PULSE_SERVER`. A v0 path setting that names a private file, or a file with more than one hard link, is not read (`input_not_read`). A large version step (for example `helm` 3 to 4 or `node` 20 to 26) is information only: the migration does not check that your project works with the newer version.
3. Only for `new-home`, if you want the old content: with the v0 container stopped, copy the old home into a new named volume. Set `OLD_HOME` to the absolute path of the v0 home and `VOLUME` to a name that no volume has:

   ```sh
   docker volume create "$VOLUME"
   docker run --rm -v "$OLD_HOME":/from:ro -v "$VOLUME":/to docker.io/library/debian:trixie-slim cp -a /from/. /to/
   ```

4. Apply with the plan ID and the digest of the preview:

   ```sh
   aibox migrate apply --project . --plan-id PLAN_ID --digest DIGEST --yes
   ```

   After step 3, edit the home mount of `.devcontainer/devcontainer.json`: replace the source `aibox-home-${devcontainerId}` with the name of your volume.
5. Read the definition before you commit it. The credential patterns cannot find every credential: a secret in a value of another shape is copied as it is.
6. Start the new environment with `devcontainer up --workspace-folder .`. The migration needs a rebuild to take effect.
7. To switch a named environment, open its native definition `.devcontainer/environments/<name>/devcontainer.json`, for example with `devcontainer read-configuration --workspace-folder . --config .devcontainer/environments/<name>/devcontainer.json` and then `devcontainer up` with the same options. There is no `aibox env` command.
8. To export the files of a snapshot, read the private export manifest of the migration state directory. It lists each file with its digest; copy the files that you want with your own tools. A snapshot folder without settings and without files to export is not reported:

   ```sh
   cat "${XDG_STATE_HOME:-$HOME/.local/state}/aibox/migrations/PLAN_ID/private/export/NAME.json"
   ```

9. If a Compose volume of v0 is left over, list the volumes with `docker volume ls` and remove one volume by its exact name, never by a pattern:

   ```sh
   docker volume rm PROJECT_VOLUME
   ```

10. When you no longer need the rollback, remove the backups, `rolled-back/` and any old migration state directory, because they can hold private data:

    ```sh
    rm -r "${XDG_STATE_HOME:-$HOME/.local/state}/aibox/migrations/PLAN_ID"
    ```

## validation

- `apply` ends with `succeeded` and `activated`; the same apply again ends with `no_change` while no migrated file changed. After an edit, such as the one of step 4, it ends with `migration_conflict` and changes nothing.
- A preview of the migrated project reports no new change: run `aibox migrate preview --project . --format json`.
- Doctor reports the v0 files that stay in the project as `project.legacy-v0`. This is information; v1 does not read them.
- There is no `aibox env`, `aibox prune`, `aibox backup` or `aibox reset` command. Use the native commands of this guide.
- Do not run the `apply` command of v0 `aibox` after the migration: it overwrites the v1 definition.
- Over MCP, the operator context serves `migrate_preview` without a grant and `migrate_apply` and `migrate_rollback` with a policy grant. A decisions file is read only if the server was started with `--migration-decisions`.

## undo

Roll back with the plan ID and the digest of the apply:

```sh
aibox migrate rollback --project . --plan-id PLAN_ID --digest DIGEST --yes
```

The rollback restores each replaced file from its backup and deletes nothing: a file that the migration created, or that you edited since, is moved to `rolled-back/<time>/` in the migration state directory first. It removes no directory and no volume. It needs the v0 settings file or `.devcontainer/devcontainer.json` to lock the environment; if both are gone, put the v0 settings file back. Do not delete either while an apply or a rollback runs. A run that stops in the middle names in its result what it already changed.

After `migration_conflict` in a rollback, and after a damaged journal (`recovery_required`), restore by hand from `backup/` in the migration state directory of the plan, and then move the state directory of that plan away. A later preview starts again from your files. Copying from `backup/` overwrites what you edited since the migration, so save your edits elsewhere first. Files that the migration created stay; move them away, or the preview can report `destination_exists`.

Limits: the comparison of a file with its expected content and the rename are not one step, so a process that writes the file in that window can lose its edit, and a process that holds the file open can write into the replaced file. The rollback has the same window. The lock holds only against aibox operations on the same container engine; another engine endpoint is not excluded: a second run there can remove the temporary files of a running one and record it as `partial`, so run one migration of a project at a time. A hard link to a replaced file is broken: the other name keeps the old content, and the rollback restores the bytes but not the link. Close editors before you apply or roll back.

## related

- [Grant operator authority](authority.md)
- [Diagnose a workspace with doctor](doctor.md)
- [Run the environment lifecycle](lifecycle.md)
