---
title: "Diff and pull-request review"
description: "The opt-in Feature workspace/review: a read-only local diff, lazygit, an optional pull-request browser behind an acknowledgement, a web fallback and what aibox does and does not enforce."
weight: 66
---

# Diff and pull-request review

*Specification: `workspace-review@v3`; Feature `workspace/review` version 1.0.0.*

The opt-in Feature `workspace/review` gives the terminal workspace a way to **review changes without writing to a forge**. It installs the helper `aibox-review`, the pager `delta` and the pull-request browser `gh-dash`, adds one `include.path` value to `/etc/gitconfig` and one profile hook, and nothing else. Without the Feature nothing changes: no helper, no review directory, no include, no hook.

The example project [`examples/customized`](https://github.com/projectious-work/aibox/tree/main/examples/customized) selects the Feature together with `git-ui/lazygit` and `git-ui/gh`.

| Page | What it covers |
|---|---|
| [Local diff and status](local-diff.md) | `aibox-review diff`, `status`, `pr fetch`, `lazygit`, `render`, the tmux popup snippets, what a hostile repository can and cannot do |
| [Pull-request review](pr-review.md) | `aibox-review dash`, the acknowledgement, `doctor`, the qualification and the open premises |
| [Network writes](network-writes.md) | The boundary: what aibox enforces, what it only reports, what it does not enforce, and how `aibox-review classify` reads an invocation |
| [Web fallback](web-fallback.md) | `aibox-review web` prints the URL of a page of the forge; no browser opens in the container |
| [GitHub credentials](../../credentials/github.md) | Which recipe of the credential section gives `gh`, `git` and `gh-dash` a token or a key, and what each leaves behind |

## What works without a credential

Everything of the local review works offline and without a token: `aibox-review diff`, `diff --staged`, `diff --range`, `diff --merge-base`, `status`, `web`, `render`, `classify`, `doctor` and `lazygit`. Only `pr fetch` needs the network (one `git fetch`), and `dash` needs a credential that you delivered.

## Commands

```
aibox-review diff [--staged] [--range A B | --merge-base A B] [--side-by-side] [--stat] [--max-bytes N] [--format text|json] [-- PATH...]
aibox-review status [--format text|json]
aibox-review pr fetch NUMBER [--remote NAME]
aibox-review web (--repo | --branch NAME | --pr NUMBER | --compare BASE HEAD | --commit SHA) [--remote NAME] [--format text|json]
aibox-review dash [-- ARGS...]
aibox-review lazygit [-- ARGS...]
aibox-review render [--if-stale] [--format text|json]
aibox-review classify --tool NAME [--format text|json] -- ARGV...
aibox-review doctor [--format text|json]
aibox-review --version
```

Exit codes: `0` success, `1` failure (`fetch_failed`, `internal`), `2` usage error, `3` refused (`write_not_authorized`, `no_credential`, `target_not_owned`, `unsupported_host`, `unsupported_remote`, `invalid_input`, `repository_config_unsafe`), `4` not available (`tool_missing`, `not_a_repository`). With `--format json` an error is the object `aibox.review-error/v1` on standard output; otherwise the message goes to standard error. There is no `open` subcommand: `aibox-review` never opens a browser, calls `xdg-open`, reaches a runtime socket or sets `BROWSER`.

## Install the Feature

```json
"features": {
  "ghcr.io/projectious-work/aibox-features/workspace/review:1": { "sshAliases": "work=github.com" },
  "ghcr.io/projectious-work/aibox-features/git-ui/lazygit:1": {},
  "ghcr.io/devcontainers/features/github-cli@sha256:bd7ab48a832228f633239277552c30b353867fef2e5b037e064b4e64f0b843f2": { "version": "2.103.3" }
}
```

The last entry is `git-ui/gh` of the [tool catalog](../../tool-catalog.md): the GitHub CLI comes from its upstream Feature, so aibox publishes none of its own.

| Option | Values | Default |
|---|---|---|
| `version` | `1.0.0` | `1.0.0` |
| `sshAliases` | comma-separated `alias=host` pairs, at most 8; the alias matches `^[A-Za-z0-9._-]{1,64}$`, the host `^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$` | empty |

An invalid `sshAliases` fails the install with a message that names the option. There is no option for GitHub hosts: the list of hosts is the tmux option `@powerkit_plugin_forge_github_hosts`, the realization of `workspace.tmux.status.forge.github-hosts`; where it is absent, empty or unreadable the default is `github.com`, and `doctor` says so with the finding `github_hosts_default`. An alias whose host is outside the list is refused at use with `unsupported_host`.

The Feature installs `delta` and `gh-dash` at image build from the producers' release assets, after comparing the SHA-256 of each with the pinned value (`features/src/workspace/review/pins.json`). `gh-dash` is installed to `/usr/local/lib/aibox/review/gh-dash` and is not on `PATH`: `aibox-review dash` is the way to start it. `git`, `lazygit` and `gh` come from the base image and the Features `git-ui/lazygit` and `git-ui/gh`; where one is absent `doctor` reports it and only the task that needs it fails with `tool_missing`.

### Keys `workspace.review.enabled` and `workspace.review.githubTui`

The definition keys `customizations.aibox.workspace.review.enabled` and `githubTui` validate against the definition schema, but they are **inert in this version**: they change no behaviour of `aibox-review`. No frozen contract carries them into the container (gap G5), so `enabled: false` does not disable the surfaces and `githubTui: web` does not make `dash` refuse.

## Qualification

| Target | Status |
|---|---|
| `linux/amd64` with Docker | qualified on a disposable host after the release host run (journeys J-RV-18 to J-RV-20) |
| `linux/arm64` | offered, not qualified |
| macOS, Podman, Windows | untested |

The pins of `delta` 0.23.0 and `gh-dash` 4.27.0 are `verified` by a host run on `linux/amd64`, which compared the checksums for both architectures. The arm64 executables of both tools have not run on an arm64 host yet. The build refuses an unverified pin or a different artifact with `AIBOX_FEATURE_VERIFICATION_FAILED` before it installs a file.

## Premises and their status

These premises of the contract are **unverified** until the check of each has run on the pinned tools; U1, U2 and U10 are **observed** with lazygit 0.66.2 on linux/arm64 (2026-12-19, development integration run) and are re-checked by the host journey J-RV-19. Where another development observation exists it is noted, and it is not the check.

| Premise | Status | What it says |
|---|---|---|
| U1 | observed | lazygit 0.66.2 accepts `git.diffRenderers` with `command` and `colorArg` and `git.autoFetch`, and leaves the bytes of the generated file unchanged at its start (the names `git.pagers` and `pager` of the first version are renamed and rewritten by lazygit 0.66.2, which made the next `render` refuse the generation) |
| U2 | observed | `LG_CONFIG_FILE` accepts a comma-separated list and a later file overrides an earlier one (lazygit 0.66.2) |
| U3 | unverified | every tmux pane started by `aibox-tmux session` inherits `LG_CONFIG_FILE` from the login shell that started the server |
| U4 | unverified | git includes `~/` paths in `include.path` and ignores a missing file (observed with git 2.47.3: both held; the check names the host journey) |
| U5 | unverified | delta accepts `--features sbs`, `--paging=never`, `keep-plus-minus-markers` and the built-in syntax themes of the table (observed with delta 0.23.0: every name of the table is listed by `--list-syntax-themes`) |
| U6 | unverified | gh-dash runs as a plain binary with `--config`, reads the credential through `gh` or `GH_TOKEN` and needs no `gh` extension host (journey J-RV-19) |
| U7 | unverified | `refs/pull/<N>/head` is served by the GitHub host and by GitHub Enterprise Server (documented by the producer; the offline fixture uses a local bare repository with that ref) |
| U8 | unverified | delta with `--config FILE` reads no `[delta]` section of the repository (observed with delta 0.23.0: a `delta.file-style` of the repository had no effect; if this fails delta runs with `--no-gitconfig` and the flags passed explicitly) |
| U9 | unverified | lazygit loads `<repository>/.git/lazygit.yml` and a `.lazygit.yml` of the repository or of a parent directory after the files of `LG_CONFIG_FILE` |
| U10 | observed | lazygit 0.66.2 exits with status 1 and creates nothing when a file of the list of `LG_CONFIG_FILE` is missing, is a directory or is a dangling link; aibox therefore lists only files that exist when the shell or `aibox-review lazygit` starts |
| U11 | unverified | gh-dash with `--config` reads no repository `.gh-dash.yml` and ignores `GH_DASH_CONFIG` (journey J-RV-19) |
| U12 | unverified | `tmux -S $HOME/.tmux/aibox.sock show-options -gqv @powerkit_plugin_forge_github_hosts` prints the realized hosts as a space-separated list (journey J-RV-19) |

## Themes and native files

`aibox-review render` writes three files from the theme that `workspace/theme` recorded (a git configuration with the `[delta]` section, a lazygit file and a gh-dash file) into `$HOME/.config/aibox/review/<id>/` and selects the generation with the link `current`. Without `workspace/theme` the files are neutral: no colour literal, the terminal's own colours govern. A theme change reaches these files at the next login shell or at the next `aibox-review dash`, `lazygit` or `render`, not at `aibox refresh` itself.

| Tool | When a change applies | Native file | Rule |
|---|---|---|---|
| git and delta | the next git command | `~/.config/git/config`, `~/.gitconfig` | layered: the generated file has the lowest precedence, every setting of yours overrides it |
| lazygit | the next start of lazygit | `$XDG_CONFIG_HOME/lazygit/config.yml` | layered: `LG_CONFIG_FILE` lists the generated file first and the native file last, whether it exists or not |
| gh-dash | the next start of gh-dash | `$XDG_CONFIG_HOME/gh-dash/config.yml` | replaces: where the file exists the generated one is not used |

aibox never creates, modifies, deletes, changes the mode of or reads the content of a file that you own: `~/.config/git/config`, `~/.gitconfig`, the native lazygit and gh-dash files, `~/.config/gh`, `~/.netrc`, `~/.git-credentials` and the repository stay byte for byte equal across any number of `render`, `dash` and `lazygit` runs. `doctor` reports a native override with the finding `native_override_present`.

## Accessibility

lazygit and gh-dash are full-screen terminal interfaces. They do not support screen readers, and the keyboard is the only input. With a screen reader use the web fallback ([`aibox-review web`](web-fallback.md)) or the plain commands `aibox-review diff` and `git`. `aibox-review diff` prints text; where colour is off (`NO_COLOR` or no theme) an added and a deleted line stay distinguishable by their `+` and `-` markers.
