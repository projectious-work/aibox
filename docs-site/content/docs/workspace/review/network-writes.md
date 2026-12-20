---
title: "Network writes"
description: "What aibox enforces, what it only reports and what it does not enforce about writes to a forge from the review tools; the three tiers of authorization and the classification of git and gh invocations."
weight: 40
---

# Network writes

*Specification: `workspace-review@v2`; Feature `workspace/review` version 1.0.0.*

The review tools can change state on a forge: `git push`, `gh pr merge`, the push of lazygit and the actions of gh-dash all write with **any credential that you delivered**. aibox does not add a way to write, does not hide one and does not stand between you and these tools. This page says exactly what it does.

## The boundary

Every statement below is the text of the contract, in its order and verbatim. `aibox-review doctor` prints the same statements, and its JSON form carries their ids in three lists. A statement is **enforced** where aibox itself makes it true, **reported** where `doctor` tells you what it can see, and **notEnforced** where aibox does not and cannot prevent something.

<!-- review-statements:begin -->
1. **enforced** (`aibox_adds_no_write_operation`): aibox adds no command, MCP tool, helper subcommand, hook, wrapper, alias or configuration key that performs a network write.
2. **enforced** (`no_token_in_aibox_files`): aibox writes no token, password or credential value into any file it generates, any log or any output; it reads no credential file and no token value, and reads the values of credential helpers and remote URLs only in memory, to derive a category and a host, and never prints or stores them.
3. **enforced** (`dash_launch_requires_acknowledgement`): aibox-review starts gh-dash only after the word yes has been typed on a terminal for that launch alone; aibox cannot tell whether a person or a program in the workspace typed it.
4. **enforced** (`no_aibox_push_policy`): The generated git configuration sets no push, credential, remote or URL-rewrite key.
5. **reported** (`credential_visibility`): aibox-review doctor reports which known kinds of credential are visible in the workspace, by category and never by value; a report without a category means that no known category was found, not that no write is possible.
6. **reported** (`client_forwarding`): A Dev Container client can forward a host credential helper or an SSH agent, or copy the git configuration, without any recipe of aibox; doctor reports what it can see of them as categories.
7. **reported** (`scope_unknown`): aibox cannot read the scope of a token, so it reports the scope as not verified.
8. **reported** (`remote_url_credentials`): aibox-review doctor reports a remote URL that carries userinfo, and never prints it.
9. **reported** (`dash_acknowledgement_log`): Every acknowledgement or refusal of a gh-dash launch is recorded in the review log without any credential value.
10. **reported** (`lazygit_background_fetch_off`): The generated lazygit configuration turns off the background fetch and the update check; a lazygit started without it, or a native or repository lazygit configuration, can turn them on.
11. **notEnforced** (`native_tools_write_directly`): git push, gh pr create, gh pr comment, gh pr review, gh pr merge and the push of lazygit write to the forge with any credential that the user delivered; aibox does not intercept, confirm or block them.
12. **notEnforced** (`dash_acts_after_acknowledgement`): After the acknowledgement gh-dash can approve, comment, merge or close with the credential; aibox cannot see or restrict what it does.
13. **notEnforced** (`terminal_confirmation_not_identity`): Typing yes on a terminal does not identify a person: a program that runs as the container user can type it into a terminal or start gh-dash directly.
14. **notEnforced** (`same_user_bypass`): Every guard of aibox inside the container runs as the container user and can be bypassed by that user, by running the tool directly or by changing a configuration file.
15. **notEnforced** (`agent_in_container`): An agent that runs in the workspace has the same ability as the user wherever a credential is visible.
16. **notEnforced** (`classification_describes_argv`): The class that aibox-review classify prints describes the arguments only; it does not see hooks, aliases, extensions or repository configuration, and nothing blocks an invocation whatever its class.
17. **notEnforced** (`forge_side_scope_only`): The only barrier beyond the absence of a credential is the scope that the forge itself enforces on the token; deliver a token with read-only scope, or none, when no write is wanted.
<!-- review-statements:end -->

## The three tiers

| Tier | Name | Who | How | Enforced by |
|---|---|---|---|---|
| 1 | delivery of a credential | the human on the host | a recipe of credential-transfer, or a Dev Container client that forwards what it holds; aibox adds no path | the engine and the host, not aibox; this tier is the explicit authorization of network writes |
| 2 | acknowledgement at the launch of gh-dash | whoever types `yes` on a terminal in the workspace: a person or a program of the container user | `aibox-review dash` and its prompt | `aibox-review`, until the user bypasses it; a speed bump, not an authorization |
| 3 | a write by a native tool | the user or an agent | the confirmation of that tool, if it has one | the tool and the forge, not aibox |

Without a delivered credential there is no tier 1 and nothing can write; `aibox-review doctor` then shows no credential category and `networkWritePossible` `unknown`. Deliver a fine-grained token with read-only scope, or none, when no write is wanted: see [GitHub credentials](../../credentials/github.md).

## Classification of an invocation

`aibox-review classify --tool NAME [--format text|json] -- ARGV...` reads the arguments of one invocation and prints a class and a reason, for example `network_write git_push`. It never runs the tool. The tools are `git`, `gh`, `gh-dash`, `lazygit` and `delta`; any other tool is `unclassified`.

<!-- review-classes:begin -->
| Class | Meaning |
|---|---|
| `local` | no network connection |
| `network_read` | reads from a remote, writes nothing there (the local repository or refs may change) |
| `network_write` | changes state on the remote or the forge |
| `mixed` | an interactive tool that offers local, read and write actions; the tool confirms them itself |
| `unclassified` | unknown; every report treats it as a possible network write |
<!-- review-classes:end -->

| Tool | Reading |
|---|---|
| `git` | global options with a value (`-C`, `-c`, `--git-dir`, `--work-tree`, ...) are skipped with their value. `push` and `send-pack` are `network_write` (a push is `network_read` only where the last of `--dry-run`, `-n` and `--no-dry-run` is a dry-run flag). `fetch`, `pull`, `clone`, `ls-remote`, `remote update`, `remote show`, `submodule update` and `archive --remote` are `network_read`. `submodule foreach`, `rebase --exec`, `bisect run` and `difftool` or `mergetool` with `--extcmd` run another command and are `unclassified`, like an unknown subcommand or an alias |
| `gh` | only the core groups (`pr`, `issue`, `repo`, `release`, `gist`, `run`, `workflow`, `label`, `secret`, `variable`, `cache`, `ruleset`, `project`, `codespace`, `org`, `ssh-key`, `gpg-key`, `attestation`) use the verb tables; any other group, an alias or an extension, is `unclassified`. `auth login` and `auth refresh` are `network_write`, `auth status` is `network_read`, `pr checkout` is `network_read`. `gh api` is `network_read` for GET and HEAD without fields and `network_write` for another method, for fields or input, and for a GraphQL `mutation` |
| `gh-dash`, `lazygit` | `mixed` (the tool offers local, read and write actions and confirms them itself), `local` only where every argument is `--help`, `-h`, `--version` or `-v` (lazygit also `--config`, `-c` and `--print-config-dir`) |
| `delta` | `local` |

**The class describes the arguments only.** It does not see hooks, aliases, extensions, shell functions or the configuration of the repository, and nothing blocks an invocation whatever its class.

## Limits to know

- A git hook of the repository runs any program when you commit or check out; a filter driver runs when git compares a file; lazygit can load a configuration of the repository that adds commands. See [local diff](local-diff.md#what-a-hostile-repository-can-do).
- `gh --web` and `gh auth login` cannot open a browser in the container; use [`aibox-review web`](web-fallback.md).
- Every guard of aibox inside the container runs as the container user and can be bypassed by that user: by running the tool directly, or by changing a file.
- An agent that runs in the workspace has the same ability as you wherever a credential is visible.
- `aibox-review`'s log `review.log` is not readable through the log tools of the operator interface in this version.
