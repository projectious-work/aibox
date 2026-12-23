---
title: "v0.35.10 — apply keeps your comments; stop and remove leave other projects alone"
description: "aibox apply keeps the comments in aibox.toml, reads the model-provider table that it writes, and aibox no longer stops, removes or recreates containers of another project."
date: 2026-12-23
author: "projectious.work"
tags: [release]
---

v0.35.10 fixes defects of aibox around `aibox.toml` and around containers that
two projects share a name for.

## Fixed

- **Your comments stay in `aibox.toml`.** `aibox apply` and
  `aibox apply --standardize-config` keep every comment that you wrote, at its
  setting. A second run changes nothing.
- **The model-provider settings are read.** `aibox apply` writes the table as
  `[customization.tmux.status.model-providers]`, but read only
  `model_providers`, so changes to the written table had no effect. Both names
  are read now. If your file has both, they are read as one table, the values
  of `model_providers` win, and the next rewrite of the file leaves one table.
- **`aibox.toml` stays loadable when aibox adds skills.** With
  `[skills] include` or `disabled`, `aibox apply` and the skill commands wrote
  a second list under the other name, and the file no longer loaded. They now
  extend the list that you have.
- **Containers of another project are left alone.** Two project directories
  with the same `container.name` share container and Compose project names, so
  `aibox delete runtime`, `aibox down`, `aibox up` and others could stop,
  remove or recreate the containers of the other one. aibox now checks which
  directory each container belongs to, and refuses the whole command, naming
  the container and its directory, when one is not from this project or the
  directory cannot be determined.

## Upgrade

No change to your files is needed. If a command now refuses a container, choose
another `container.name` in `aibox.toml` and run `aibox apply`. If the container
is a leftover of the same project, for example from before you moved or renamed
its directory, remove it with `docker rm -f <name>` (or `podman rm -f <name>`).

[Full v0.35.10 release notes](https://github.com/projectious-work/aibox/releases/tag/v0.35.10)
