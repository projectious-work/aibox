---
title: "GitHub"
description: "How to give gh, git and gh-dash a GitHub credential with the recipes of this section, what aibox-review sees of it, and why a read-only token or no token is the safe choice."
weight: 60
---

# GitHub

*Specification: `workspace-review@v3`; Feature `workspace/review` version 1.0.0.*

`gh`, `git` over HTTPS or SSH, `lazygit` and `gh-dash` use whatever credential **you** delivered. aibox delivers nothing and adds no path for one; this page maps the [recipes of this section](_index.md) to GitHub and says what [`aibox-review doctor`](../workspace/review/pr-review.md#aibox-review-doctor) reports.

**A credential in the workspace is a write capability.** Any process that runs as the container user can use it: you, `gh`, `lazygit`, `gh-dash`, a git hook and an agent. aibox does not intercept, confirm or block the writes of these tools; see [network writes](../workspace/review/network-writes.md).

## Choose the scope first

Deliver a **fine-grained token with read-only repository and pull-request permissions**, or **no token** when no write is wanted. aibox cannot read the scope of a token, so it reports the scope as not verified. The scope that GitHub enforces on the token is the only barrier beyond its absence.

## The recipes for GitHub

| Recipe | GitHub use | What to know |
|---|---|---|
| [no-secret](no-secret.md) | no credential; `aibox-review diff`, `status`, `web` and `lazygit` (local actions) work | `pr fetch` of a private repository and `dash` do not work; this is the default |
| [persistent-home](persistent-home.md) | run `gh auth login` inside the container; the login is stored in the home volume | `gh auth login` cannot open a browser in the container (no `BROWSER`); use the device code flow and open the URL on the host. The stored token stays in the named volume (`stored_in_volume`) and in each backup of it |
| [file-bind](file-bind.md) | a read-only bind of a prepared `GH_CONFIG_DIR` file set (`hosts.yml`) | `gh` must be able to refresh the file, so a read-only bind limits `gh`; `aibox-review doctor` reports the category `gh_hosts_file` |
| [agent-socket](agent-socket.md) | SSH `git push` and `git fetch` through a forwarded agent | the key files of persistent-home and file-bind are the category `ssh_key_file`; the agent socket is `ssh_agent_socket` |
| [env-var](env-var.md) | `GH_TOKEN` through `remoteEnv` with `${localEnv:GH_TOKEN}` | the variable is visible to every process of the container user and in `docker inspect`; `aibox-review doctor` reports the name `GH_TOKEN` and never the value; through aibox the reference is empty, see [env-var](env-var.md) |
| [sops-age](sops-age.md) | a decrypted file delivered as in file-bind | the decrypted file is as sensitive as the token |

## `gh auth setup-git`

`git fetch` and `git push` over HTTPS use a git credential helper. To let git use the login of `gh`, **you** run `gh auth setup-git` inside the container; it writes `credential.helper` into your own `~/.gitconfig`. aibox does not run it and writes no credential key: the generated git configuration sets no push, credential, remote or URL-rewrite key. `aibox-review doctor` then reports the category `git_credential_helper` with the kind `gh`. `aibox-review pr fetch` passes `GH_TOKEN`, `GH_CONFIG_DIR` and `GH_HOST` to its git child so that `!gh auth git-credential` works with the env-var and file-bind recipes, and refuses a repository whose local configuration sets a credential helper of its own.

## What aibox sees

`aibox-review doctor` reports **categories**: `env_token_variable`, `gh_hosts_file`, `ssh_agent_socket`, `ssh_key_file`, `git_credential_helper`, `askpass`, `netrc_file`, `git_credentials_file` and `remote_url_userinfo`. It finds a file by its name and a variable by its name, never reads the content of `hosts.yml`, `.netrc`, `.git-credentials` or a key, and never prints a value, a path of a credential file or a host name taken from one. `networkWritePossible` is `yes` where a category is visible and `unknown` otherwise; it is never `no`, because a Dev Container client can forward a credential helper or an SSH agent, or copy the git configuration, without any recipe of aibox.

A remote URL with a token in it (`https://user:TOKEN@github.com/...`) is a credential in the repository configuration. `doctor` reports `remote_url_has_credentials`, `aibox-review web` prints the URL without it, and git refuses it for `pr fetch` (`transfer.credentialsInUrl=die`). Replace it with a clean URL and a recipe above.

## Cleanup and revocation

The cleanup, rotation and revocation of each recipe are on its own page. Removing a container does not revoke a token: revoke it at GitHub.
