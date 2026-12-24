# v0.35.10 — apply keeps your comments; stop and remove leave other projects alone

> aibox apply keeps the comments and settings in aibox.toml, the model-provider settings take effect, and aibox no longer stops or removes containers of another project.


v0.35.10 fixes defects of aibox around `aibox.toml`, and around containers that
share a name or a Compose project with those of your project.

## Fixed

- **Your comments stay in `aibox.toml`.** `aibox apply` and
  `aibox apply --standardize-config` keep every comment that you wrote, at its
  setting, and the headings that aibox writes look as in a new file. A second
  run changes nothing.
- **Your settings stay.** A rewrite of `aibox.toml` dropped some settings
  without a word: `user = "root"` of the container, `[skills] exclude`, the
  tmux `layout`, `layout_switch`, `theme_switch` and status `elements`,
  `[apply]`, and several options of the model providers. They are kept now.
  `schema_version` under `[processkit.context]` is also used when `[context]`
  has other settings.
- **The model-provider settings now take effect.** `aibox apply` wrote the table
  `[customization.tmux.status.model-providers]`, but aibox did not read it.
- **`aibox.toml` stays loadable when aibox adds skills.** With
  `[skills] include` or `disabled`, `aibox apply` and the skill commands wrote
  a second list under the other name, and the file no longer loaded. They now
  extend the list that you have.
- **Containers of other projects are left alone.** `aibox down`,
  `aibox delete runtime` and other commands could stop or remove containers that
  are not of your project: those of another directory with the same
  `container.name`, those of other projects in a Compose project that several
  share, or your own Compose stack in the project folder. aibox now acts only on
  containers made from the Compose files of the project you are in: those in
  `.devcontainer`, or the one that `[container.paths] docker_compose` names. It
  skips all others. If the container with your `container.name` is not one of
  them, the command is refused and names the container. `aibox up` is also
  refused when a container of another project holds the same service in the same
  Compose project. The guard also covers the session restart of
  `aibox set theme.name … --restart-session`.

## Upgrade

**Look at your model-provider settings.** What you, or aibox, wrote under
`[customization.tmux.status.model-providers]` counts from now on. With
`enabled = true` the status line shows the provider segments, which ask the
providers' status pages over the network. A value that aibox cannot use is
ignored with a warning that names it, and the next rewrite of the file writes
the default in its place. If you added a `model_providers` table because the
other one had no effect, both are read as one: your values in `model_providers`
win, and those that only the other table has now count too.

**Check `user` in `[container]`.** If you had set `user = "root"` and a rewrite
dropped it, your container has run as `aibox`. Set it again if you want `root`.

**A refused command** means the container belongs elsewhere. Choose another
`container.name` in `aibox.toml` and run `aibox apply`. This also applies to a
second Git worktree of a project that uses the same name, and to running aibox
inside a dev container, where the recorded folders are those of your computer.
If the folder of a project was moved or renamed, remove its old container
yourself with the command that the message shows.

[Full v0.35.10 release notes](https://github.com/projectious-work/aibox/releases/tag/v0.35.10)


---
Source: https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-10/index.md
