# workspace-preview@v3: changes from v2

Version 3 corrects `workspace-preview@v2` (frozen 2026-12-20) after the independent verification round 2 of V1-13 (2026-12-20, `reviews/v113-verify-r2.md`, findings F1 to F19, and the open points of `dev-notes/V1-13-previews-latex.md`). It supersedes v2 in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; no ID is retired and none is new (PV-237 keeps its ID and changes its content, see C-1). The wire formats (`aibox.preview-*/v1`, `aibox.tex-*/v1`) do not change. The changes are decisions of the integration owner under the owner's delegated approval of 2026-12-04; they are not answers of the owner, who may veto them. `workspace-preview@v3` is a draft: it has no `FREEZE.sha256` and basis `architecture@v1`, which is a draft too; the integration owner freezes it after architecture@v1. It follows the layout of the specification standard: `kind = "feature"`, the free-text decisions are in `overview.md` (Decisions), and `requirements.md` has the section `## Security and data`.

## Changes

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | F7: this contract has no Yazi version rule of its own. The observed Yazi version is the one of terminal-workspace@v3 TW-290 (the first token `<digits>.<digits>.<digits>` of `yazi --version`); PV-237 keeps its ID and says so; `yaziVersion` is a pointer with two known limits (`26.9.1-nightly` counts as `26.9.1`; a version-shaped token before the version line is read); the clause that `aibox-preview check` compares `yaziPin` is removed (it was never implemented and contradicted `executables.testSeamNotes`); the fixtures `fixtures/yazi/version-cases.json` and its golden are deleted (the cases are those of terminal-workspace@v3 `fixtures/refresh/yazi-version-cases.json`); the reference function `yazi_version` is deleted. | PV-074, PV-237 changed | J-PV-23 |
| C-2 | F8: ordinary repositories work. `gitSafety.configAllowlist` gains `families` (24 sections with exceptions) and 34 keys that cannot name a program that `git status` runs (`pull.*`, `fetch.*`, `push.*`, `branch.*`, `remote.*` except `uploadpack`, `receivepack`, `vcs`, `proxy`, `proxyauthmethod`, `lfs.*` except commands and custom transfer, `user.*`, `gc.*` except `recentObjectsHook`, `commit.gpgsign`, `tag.gpgsign`, `rerere.*`, `index.*`, `status.*`, `color.*`, `extensions.*`, sparse checkout keys and others, each with its reason); `core.fsmonitor` and `core.hooksPath` are allowed because the `-c` override of `argvPrefix` wins for the call (proved by the marker test); `core.worktree` is allowed because `--work-tree` overrides it. Filter, include, diff, textconv, credential, alias, url, pager, merge and every unlisted key stay refused. A `.git` link file of a linked worktree or a submodule directory is resolved by `lstat` component by component (`gitdir:`, `commondir`, the back pointer `gitdir`), the owner of every directory and file is checked, the configuration of the common directory and `config.worktree` pass the same allowlist, and git starts with `--git-dir`, `--work-tree` and `GIT_COMMON_DIR`; anything that does not resolve stays refused (`gitdir_link`). `config.worktree` is no longer refused as such. | PV-231 changed | J-PV-08, J-PV-09, J-PV-31 |
| C-3 | F19: the configuration parser reads what git reads: a key on the line of a section header, quoted values, continued values, comments, and the escapes of git; where git reports a syntax error the file is `config_unreadable`. | PV-231 | J-PV-08 |
| C-4 | F1, F16: the cleanup never signals a process that existed before the command started its first child nor a descendant of one, and identifies a process by its id and start time; where `/proc` does not belong to the own PID namespace nothing is scanned (the process group and the wait of the subreaper only), and the documentation says so. F3: the subreaper and the signal handling hold for `view` and `watch` too. | PV-234 changed | J-PV-06, J-PV-15, J-PV-35 |
| C-5 | F15: the wait for the lock of a document counts against `--timeout` (status `timeout`, finding `timeout`, exit 1); a wait of more than 2 seconds writes one line; `clean` takes the same lock (waits at most 30 seconds). New member `latex.lock`. | PV-236 changed | J-PV-15 |
| C-6 | Text corrections of open points of the development note: the baseline names the latest frozen versions (`terminal-workspace@v3`, `operator-interface@v4`, `settings-and-logging@v2`); `gitSafety.prefixRelation` says that `argvPrefix` extends the prefix of workspace-review@v2 and uses `--ignore-submodules=all` instead of `dirty`; `gitSafety.knownLimits` states the difference to workspace-review@v2 about filter drivers; PV-041 states that the chafa text mode has no pixel check of its own; the sidecar Containerfile is `share/image/Containerfile` of the Feature source; tectonic has no catalog Feature (G4); the sidecar digest is the digest of the OCI image index; `vim` lists the architecture of the run that compared it. | PV-041 changed | J-PV-36 |

## Files

Outside this directory: `scripts/spec/workspace_preview_reference.py` (`parse_git_config`, `git_decide`; `yazi_version` is deleted), `scripts/spec/check-preview-fixtures.py` (the version goldens are gone), `scripts/spec/spec_paths.py` (`WORKSPACE_PREVIEW` is version 3, `WORKSPACE_PREVIEW_V2` and `WORKSPACE_PREVIEW_V1` kept) and `roadmap.yaml` (`specs` of V1-13).

| File | Change |
|---|---|
| `SPEC.toml` | version, predecessor, kind, basis, status draft, decisions moved to `overview.md` |
| `overview.md` | version, baseline, approval, the section Decisions |
| `requirements.md` | the section Security and data (new); PV-041, PV-074, PV-231, PV-234, PV-236, PV-237 changed; the references to `workspace-preview@v3`, `terminal-workspace@v3`, `operator-interface@v4`, `settings-and-logging@v2` |
| `interfaces.json` | `catalogVersion`, `precedence`, `baseline`, `gaps` (G1, G4, G5), `terminalWorkspaceV2`, `yaziVersion`, `sandbox.processes`, `latex.lock`, `latex.clean`, `latex.build`, `executables.exit.aibox-tex`, `previewSite.image`, `feature.pinsRule`, `gitSafety` (decision, discovery, ownership, configAllowlist, `gitDirOptions`, environment, refusals, knownLimits, `prefixRelation`) |
| `journeys.md` | J-PV-06, J-PV-08, J-PV-15, J-PV-23, J-PV-36 |
| `fixtures/INDEX.json` | the file list |
| `fixtures/git/cases.json`, `fixtures/git/cases.golden.json` | 72 cases (33 of version 2, seven of them changed: five with another outcome, two with another refused key; 39 new); `files`, `foreign`, `gitDir`, `commonDir` |
| `fixtures/yazi/version-cases.json`, `fixtures/yazi/version-cases.golden.json` | deleted |
| `schemas/host-evidence.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/latex-config.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/pins.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/preview-check.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/preview-recipe.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/preview-result.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/preview-site.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/tex-result.schema.json` | `$id` and title name version 3; no member changes |
| `schemas/tex-state.schema.json` | `$id` and title name version 3; no member changes |
| `fixtures/project/.devcontainer/devcontainer.json` | the comment names version 3 |
| `fixtures/yazi/harness/yazi-stub.lua` | the comment names version 3 |
| every other file | copied from v2 |
