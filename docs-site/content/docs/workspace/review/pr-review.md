---
title: "Pull-request review"
description: "Browse pull requests with gh-dash behind a typed acknowledgement, read what aibox-review doctor reports, and what stays unverified until the host run."
weight: 20
---

# Pull-request review

*Specification: `workspace-review@v1`; Feature `workspace/review` version 1.0.0.*

The pull-request browser is **optional**. A workspace without a known credential, without `gh` or without gh-dash is reported as working for local diff review. Everything on [the local diff page](local-diff.md) and the [web fallback](web-fallback.md) work without any of them.

## `aibox-review dash`

`aibox-review dash [-- ARGS...]` starts `gh-dash` from `/usr/local/lib/aibox/review/gh-dash`. Before it starts, in this order:

1. The arguments after `--` are checked. `--debug` (it writes `debug.log` into the work tree) and every flag that names a configuration file are refused with `usage_error`.
2. gh-dash must be installed; otherwise `tool_missing` (exit 4).
3. A known credential category must be visible (see `aibox-review doctor`); otherwise `no_credential` (exit 3) with the next action `use_web_fallback`. The message names [the credential recipes](../../credentials/github.md).
4. Standard input and standard error must be a terminal; otherwise `write_not_authorized` with the reason `no_tty`.
5. The prompt is written on the terminal device and the answer is read from it, not from standard input:

```
aibox-review: gh-dash can approve, comment, merge and close pull requests with the credential in this workspace.
Credential kinds visible: <comma-separated categories>.
Forge host: <host or unknown>.
aibox cannot see or restrict what gh-dash does after this acknowledgement, cannot verify the scope of the token and cannot tell who typed the answer.
Type "yes" to start gh-dash, anything else to cancel:
```

Only the three characters `yes` followed by a line end start gh-dash. Any other answer or the end of input is refused with `write_not_authorized` (reasons `answer_not_yes`, `eof`) and the next action `use_web_fallback`. The acknowledgement is valid for this launch only: nothing is stored, and no flag, option, environment variable or file skips the prompt in a release build.

gh-dash then starts as `gh-dash --config CONFIG ARGS...` with your environment minus `BROWSER` and `GH_DASH_CONFIG`, plus `GH_PAGER=delta` where delta is installed and `GH_NO_UPDATE_NOTIFIER=1`. `CONFIG` is your native `$XDG_CONFIG_HOME/gh-dash/config.yml` where it exists, else the generated `gh-dash.yml`. The exit code of `aibox-review dash` is the exit code of gh-dash. Every acknowledgement and every refusal is recorded in `$XDG_STATE_HOME/aibox/logs/review.log` as `review.dash_acknowledged` or `review.dash_refused`, with categories and a reason and without any credential value.

**What this is, and is not.** The acknowledgement is a speed bump. It tells you that gh-dash can write with the credential in the workspace. It is not an authorization: whoever types `yes` on a terminal in the workspace, a person or a program that runs as your container user, starts gh-dash, and that user can also start gh-dash directly or change any file that aibox generates. See [network writes](network-writes.md) for the three tiers.

Before starting, gh-dash reads the credential through `gh` or `GH_TOKEN`, and a gh-dash configuration of the repository may be read in addition (premise U11 is unverified).

## `aibox-review doctor`

`aibox-review doctor [--format text|json]` is read-only and offline, finishes within 5 seconds, starts no tool other than the `--version` probes and writes only the log event `review.doctor`. It always exits 0.

The JSON form is `aibox.review-status/v1`: the tools `git`, `delta`, `lazygit`, `gh`, `gh-dash` (status, version, expected version, source), `localDiff` (`ready` where git is present, and the pager), `prReview` (`optional` always true; `ready` where gh-dash and gh are present and a known credential category is visible), the theme (`source`: `selection` or `neutral`, the id and `stale`), `lazygitConfigApplied`, the native overrides, the boundary with the three lists of statement ids, the credential categories, `networkWritePossible`, `scopeVerified` and the `fallback` (`method`, `available` and the reason). The text form prints the tools, the pager, the credential categories, every statement of the boundary and the exact fallback command `aibox-review web --pr NUMBER`, or the reason that it is not available.

| Finding | Meaning |
|---|---|
| `git_absent`, `delta_absent`, `lazygit_absent`, `gh_absent`, `gh_dash_absent` | the tool is not installed; the task that needs it fails with `tool_missing` |
| `tool_version_mismatch` | the installed version differs from the pinned or catalog version |
| `credential_visible` | a known credential category is visible (names only) |
| `remote_url_has_credentials` | a configured remote URL carries userinfo; the URL is never printed |
| `native_override_present` | a file that you own overrides a generated one |
| `render_stale`, `render_missing` | the generation is out of date or absent; `aibox-review render` fixes it |
| `not_a_repository`, `remote_unsupported` | the fallback is not available for the current directory |
| `lazygit_config_not_applied` | `LG_CONFIG_FILE` in the environment of `doctor` does not list the generated file |
| `include_path_mismatch` | `/etc/gitconfig` includes the generated file of another `HOME` |
| `theme_unknown` | the recorded theme id is not in the catalog; the neutral files apply |
| `vim_absent` | `vimdiff` is the generated diff and merge tool and vim is not installed |
| `github_hosts_default` | the host list could not be read from tmux; `github.com` applies |

`doctor` never prints the value of a token, the content of `hosts.yml`, `.netrc`, `.git-credentials` or a key, the path of a credential file or the value of a remote URL. A report without a category means that no known category was found, not that no write is possible.

## What is verified, and what is not

The Feature builds only with verified pins; the packaged pins of `delta` 0.23.0 and `gh-dash` 4.27.0 carry the checksums that were compared with the producers' release assets during development and stay `unverified` until the release host run of journey J-RV-19, which also runs the qualification of gh-dash with a canary token and no network (it must start, stay alive for 3 seconds and quit on `q` within 5 seconds, and write no canary into any file). Premises U1 to U12 are listed with their status on the [overview](_index.md#premises-and-their-status).
