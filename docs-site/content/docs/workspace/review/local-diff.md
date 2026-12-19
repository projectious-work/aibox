---
title: "Local diff and status"
description: "Review changes with aibox-review diff, status, pr fetch and lazygit: offline, read-only, with a git that starts no program of the repository, and the tmux popup keys you can add yourself."
weight: 10
---

# Local diff and status

*Specification: `workspace-review@v2`; Feature `workspace/review` version 1.0.0.*

These tasks work offline and without a credential. `aibox-review` runs git itself, with arguments and an environment it chooses, and prints the result. It never runs a shell, a git alias or a program that the repository configures.

## The tasks

| Task | Command | Runs |
|---|---|---|
| Unstaged changes | `aibox-review diff` | `git diff` |
| Staged changes | `aibox-review diff --staged` | `git diff --cached` |
| Two commits | `aibox-review diff --range v1 v2` | `git diff v1 v2` |
| Changes since the common ancestor | `aibox-review diff --merge-base main feature/x` | `git diff main...feature/x` |
| Repository state and conflicts | `aibox-review status` | `git status --porcelain=v1 -z` and the marker files of the git directory |
| Pull request that exists on the remote | `aibox-review pr fetch 7`, then `aibox-review diff --merge-base main refs/aibox/review/pr/7` | one `git fetch` (a network read), then a local diff |
| Interactive staging and history | `aibox-review lazygit` | lazygit, with the generated configuration |
| Native web page | `aibox-review web --pr 7` | none; see the [web fallback](web-fallback.md) |

### `diff`

`aibox-review diff` selects the changes with one of `--staged`, `--range A B` or `--merge-base A B` (at most one), or none for the unstaged changes of the work tree. `-- PATH...` limits the paths. `--stat` prints the summary only; `--format json` prints the summary as `aibox.review-diff/v1` (files with path, old path, status, mode change, binary flag, additions and deletions, and the totals).

The output goes to the pager where standard output is a terminal: `delta` where it is installed (with the generated configuration, `--side-by-side` adds the feature `sbs`), else `less -FRX`, else standard output. Where standard output is a pipe the git output passes unchanged. Output over `--max-bytes` (default 5242880, from 1024 to 268435456) is not shown: the pager receives the summary and the notice `diff_truncated`, the exit code is 0 and `truncated` is true in JSON.

A ref must not begin with `-`, must contain no control character, space, `~^:?*[\` or `..` (the three dots of `--merge-base` are written by aibox), and must resolve with `git rev-parse --verify --end-of-options REF^{commit}`; otherwise the exit code is 3 with `invalid_input`. Paths come after `--`. File names print with control characters and invalid UTF-8 escaped as `\xNN`, so a name cannot move the cursor of your terminal.

### `status`

`aibox-review status` prints the operation in progress (`merge`, `rebase`, `cherry-pick`, `revert`, `bisect` or `none`), the counts of staged, unstaged and untracked files and each conflicted path.

### `pr fetch`

`aibox-review pr fetch NUMBER [--remote NAME]` runs exactly one `git fetch --no-tags --no-recurse-submodules --no-write-fetch-head --no-auto-maintenance --no-write-commit-graph --no-prune --no-prune-tags --refmap= -- REMOTE +refs/pull/NUMBER/head:refs/aibox/review/pr/NUMBER` against the remote named by `--remote` or `origin`. It writes one ref of the repository and nothing else, and it is a network read: it sends the credential your git helper gives, as a `git fetch` does. It refuses with `repository_config_unsafe` (exit 3) before it starts git where the **local or worktree configuration of the repository** sets a key that starts a program or redirects the credential: `core.sshCommand`, `core.gitProxy`, `core.askPass`, `core.alternateRefsCommand`, a non-empty `credential.*.helper`, `remote.*.uploadpack`, `remote.*.vcs`, `protocol.allow` and `protocol.*.allow`, and the settings by which the credential could be received or weakened: `http.sslVerify` with a false-like value, `http.sslCAInfo`, `http.sslCAPath`, `http.sslCert`, `http.sslKey`, `http.sslBackend`, `http.sslVersion`, `http.sslCipherList`, `http.curloptResolve`, `http.proxy`, `http.proxyAuthMethod`, `http.proxySSLVerify`, `remote.*.proxy`, `credential.username`, `credential.useHttpPath`, `http.delegation`, `http.proactiveAuth`, `http.emptyAuth` and the `http.<url>.` forms of these. The error names the keys (up to 380 characters, then ` and N more`) and never the values. The same settings in your own global or system configuration stand. `pr fetch` also refuses a remote whose effective URL is `http://` with a host that is not loopback (`unsupported_remote`, exit 3), and refuses with `unsafe_ref_path` (exit 3) a repository where the target ref `refs/aibox/review/pr/NUMBER` is a symbolic ref, or where the ref, its lock, its reflog or a parent directory, `packed-refs`, `shallow` or the object directories are symbolic links that leave the git directory. The fetch runs with its own identity (`aibox-review`), so no name or email of the repository reaches a reflog. A remote URL with userinfo is refused by git itself (`transfer.credentialsInUrl=die`). The number is an integer from 1 to 999999999 without a sign or a leading zero.

### `lazygit`

`aibox-review lazygit [-- ARGS...]` renders the generation where it is stale, then starts lazygit with `LG_CONFIG_FILE` listing the generated file and your native file (`$XDG_CONFIG_HOME/lazygit/config.yml`), each only where it is a regular file or a link to one when the command starts; where neither is, the variable stays unset and a `LG_CONFIG_FILE` of your own is kept. The login shell does the same: its profile hook renders first and lists the files that exist then, because lazygit 0.66.2 exits with status 1 for a listed file that is missing, a directory or a dangling link. The environment of the caller is passed unchanged, because lazygit pushes, pulls and starts your commit editor with your credentials. The tmux window `lazygit` and the key `g` come from the terminal workspace.

### `render`

`aibox-review render [--if-stale]` writes the generation described in [the overview](_index.md#themes-and-native-files). `--format json` prints `{schemaVersion: "aibox.review-render/v1", generationId, changed, themeSource}`; the text form prints one line. Equal inputs give equal bytes and an equal id in every run. The previous generation stays; older ones are removed file by file and never recursively. A target that is not a regular file or not owned by you is refused with `target_not_owned` before any change.

## What a hostile repository can do

A repository that you did not write can carry configuration, hooks and files. `aibox-review diff`, `status` and `web` start git with a fixed prefix that turns off the usual ways to run a program:

```
git --no-pager --no-optional-locks -c core.fsmonitor=false -c core.hooksPath=/dev/null \
    -c diff.external= -c core.pager=cat -c core.quotepath=off -c protocol.ext.allow=never
```

and the flags `--no-ext-diff --no-textconv --submodule=short --ignore-submodules=dirty -M`, with `-c core.splitIndex=false` and `GIT_NO_REPLACE_OBJECTS=1`. The child gets an allowlisted environment (`PATH`, `HOME`, `XDG_CONFIG_HOME`, `LANG`, `LC_ALL`, `TERM`, `NO_COLOR`, `GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0`, `GIT_NO_LAZY_FETCH=1`, `GIT_NO_REPLACE_OBJECTS=1`), never `GIT_SSH_COMMAND`, `GIT_ASKPASS`, `GIT_CONFIG_*`, `GIT_DIR`, `GIT_WORK_TREE`, `GIT_EXEC_PATH`, `GIT_TRACE*`, `PAGER`, `LESSOPEN` or `DELTA_*`. The tests build repositories with configured hooks, `core.fsmonitor`, `core.sshCommand`, a credential helper, an external diff program, a textconv driver, an include of a file and a ref or a path that looks like an option, and find that none of them starts a program.

**Known limits.** aibox does not neutralize these, and says so:

- **Filter drivers** (`filter.<name>.clean`, `smudge`, `process`) of the repository configuration run when git compares a work-tree file. Where the local or worktree configuration defines one, `diff` and `status` print the notice `repository_filter_driver` that names the drivers.
- **Submodules are not inspected.** `diff` and `status` pass `--ignore-submodules=dirty`, so no program of a submodule runs, and a submodule whose work tree holds uncommitted or untracked changes is not marked `-dirty`. Only a changed commit is shown.
- **Replace refs.** A replace ref of the repository is ignored (`GIT_NO_REPLACE_OBJECTS=1`): the diff shows the objects as the commits name them.
- **Partial clones.** In a partial clone `aibox-review diff` never fetches a missing object (`GIT_NO_LAZY_FETCH=1`): it fails with `objects_missing` (exit 4), and the message names the `git diff` command with which you fetch the objects yourself; repeat `aibox-review diff` afterwards.
- **Hooks.** A git hook of the repository (commit, checkout) can run any program when you commit or check out with git; aibox classifies arguments, not hooks.
- **lazygit configuration of the repository.** lazygit loads `<repository>/.git/lazygit.yml` and a `.lazygit.yml` of the repository or of a parent directory (premise U9 is observed); such a file can add custom commands, turn the background fetch on or name a program that runs as soon as lazygit opens, without a key press, and aibox cannot prevent it. `aibox-review lazygit` prints the notice `repository_lazygit_config` where the repository holds such a file; open lazygit only in a repository that you trust.
- **Settings that weaken the credential.** `pr fetch` refuses a repository that sets a certificate, proxy, resolver, credential or similar setting by which the credential of the user could be received or weakened, and an http remote; the same settings in your own global configuration stand. Where a repository sets one, remove it from the repository or fetch with git yourself.
- **A native lazygit file created later.** A native lazygit file that is created after the login shell started is not in `LG_CONFIG_FILE` of that shell and of the tmux panes started from it, so a plain `lazygit` there does not read it. It applies from the next login shell or through `aibox-review lazygit`, which lists it where it exists when it starts.
- **A native lazygit file deleted later.** If you delete a listed native lazygit file while the shell runs, a plain `lazygit` of that shell exits with status 1 until the next login shell; `aibox-review lazygit` starts, because it lists only files that exist.
- **The generated lazygit configuration** turns off the background fetch and the update check; a lazygit started without it, or a native or repository lazygit configuration, can turn them on.

## Keys: tmux popups of your own

aibox binds no key of its own for the review tools. The existing keys stay: `g` selects the window `lazygit` and `s` the shell window. If you want popups, add these lines to your own tmux snippet (a user-owned file; aibox neither writes nor reads it):

```tmux
bind-key V display-popup -E -w 90% -h 90% -d "#{pane_current_path}" "aibox-review diff"
bind-key W display-popup -E -w 70% -h 60% -d "#{pane_current_path}" "aibox-review status"
bind-key B display-popup -E -w 95% -h 95% -d "#{pane_current_path}" "aibox-review dash"
```

The keys `V`, `W` and `B` are absent from the keymap of the terminal workspace (default, variants, plugin-owned and theme), from the layout chooser key and from the default prefix table of tmux. If you changed `workspace.tmux.prefix` or `workspace.tmux.layout_switch.prefix-key`, check them against your own choice.

### Collisions with check steps

Two keys of the terminal workspace can reach lazygit and gh-dash differently from what you expect. Both are **unverified**; the check names the step that settles it.

| Collision | Effect | Check step | Mitigation |
|---|---|---|---|
| `C-h`, `C-k`, `C-l`, `C-Down`, `C-\` are root keys of tmux (`vim-tmux-navigator`) | in a pane that does not run vim or nvim these keys select a pane and do not reach lazygit or gh-dash | in a tmux 3.5a pane running lazygit with the managed `tmux.conf`, send `C-l` and observe whether the focus moves (journey J-RV-19) | use the prefix navigation keys (`prefix h j k l`) in these panes; aibox rebinds nothing |
| the prefix `C-g` (default) | `C-g` is consumed by tmux and reaches the tool only through `prefix C-g` | inspect the keybinding lists of the pinned lazygit (`lazygit --config`) and gh-dash for `C-g` | the prefix is a setting of yours (`workspace.tmux.prefix`) |
