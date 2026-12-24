# Workspace review: overview

Not normative. `requirements.md`, `interfaces.json`, `journeys.md`, the schemas and the fixtures are the contract. This version is **frozen** for roadmap phase V1-18, "Add local diff and PR review". It supersedes `workspace-review@v1` (frozen 2026-12-15) in full, as a complete copy with the changes of the section "What version 2 changes"; the integration owner freezes it.

## What this version is

`workspace-review@v3` gives a v1 Dev Container the review half of the v0 workspace back, and one new optional piece:

- **Local diff and review, offline.** `aibox-review diff`, `status` and `pr fetch` look at unstaged and staged changes, two commits, the changes since a common ancestor, binary and large diffs and conflicts. They read only the local repository (and, for `pr fetch`, make one read-only fetch), need no token and open no network connection otherwise. Git is the engine; delta is the pager; lazygit is the interactive tool behind the existing key `g`.
- **A qualified, optional gh-dash workflow.** `aibox-review dash` starts gh-dash, a terminal pull-request browser, after a typed acknowledgement that names what gh-dash can do with the credential present (a program of the container user can type it too). gh-dash is pinned, installed outside `PATH`, and offered but not qualified on arm64.
- **A stated network-write boundary.** The contract says, per tier and in seventeen fixed statements (four enforced, six reported, seven not enforced), what aibox enforces, what it only reports and what it cannot do at all.
- **A native-web fallback.** `aibox-review web` prints the URL of the pull-request page, the compare page, the branch or the commit for the configured GitHub host; nothing opens a browser.
- **Theme-matched colours.** lazygit, delta and gh-dash get colours from the theme selection of workspace-theme@v1, which owner question Q4 of V1-12 assigned to this phase.

## The network-write boundary in plain words

Inside a container a process of the same user can do whatever the credentials in the container let it do. aibox cannot stop `git push` or `gh pr merge` there, and a guard that it adds (a hook, a wrapper) is bypassed by running the binary directly. So the contract does not pretend. It has three tiers:

1. **Delivery of a credential** is the real gate and the explicit authorization of network writes. With the recipes of aibox none is delivered by default (credential-transfer@v2 `no-secret`); a Dev Container client can forward a host credential helper or an SSH agent on its own, which `doctor` reports as categories. A human delivers a credential on the host, ideally a token with read-only scope or none at all. aibox adds no delivery path.
2. **Launch of gh-dash** is the one place where aibox itself can ask. gh-dash can approve, comment and merge with the credential and has its own API calls that nothing outside it can intercept, so aibox refuses to start it without an acknowledgement typed on the terminal for that launch (never stored, no flag to skip it), and refuses when no known credential category is visible, naming the web fallback. The acknowledgement is a speed bump, not an authorization: an agent in the workspace can type it, start gh-dash directly or drive the pane.
3. **A write by a native tool** (`git push`, `gh pr ...`, the push key of lazygit) is the tool's own business and its own confirmation. aibox does not intercept, confirm or block it. It does report, in `aibox-review doctor`, which known kinds of credential are visible (names only, never values) and that the token scope is unknown; a report with no category says `unknown`, never that no write is possible.

What aibox adds is therefore small and checkable: no write operation of its own, no token in any file, log or output (canary scans), no push or credential setting in the generated git configuration, lazygit's background fetch and update check turned off in the generated file (reported, not enforced: a native or repository file can turn them on), a closed list of repository keys that refuse `pr fetch`, and an invocation classifier (`aibox-review classify`) that describes arguments, not hooks or aliases.

## How it is built

- **Data first.** A reference model (`scripts/spec/workspace_review_reference.py`) computes the goldens: classification of 166 invocations, remote and URL parsing, credential categories, the doctor report, the three rendered configuration files for seven theme inputs, diff and status summaries and the repository denylist built with real git from deterministic repositories. A tests track compares an implementation with them without reading code. The checker `scripts/spec/workspace_review_checks.py` runs in `validate-contracts.py`.
- **One opt-in Feature, no change to others.** `workspace/review` installs `aibox-review` (a build of the aibox executable), a pinned delta and a pinned gh-dash, a one-line include in `/etc/gitconfig` and a login-shell hook. lazygit and gh come from `git-ui/lazygit` and `git-ui/gh` of tool-catalog@v1; `workspace/terminal` and `workspace/theme` are untouched (Q9, Q12).
- **No user file is written.** The generated git configuration is *included* from the system file, so every user or repository setting wins. lazygit gets a list `LG_CONFIG_FILE` (generated first, the user's file last; each file only where it exists when the shell starts, because lazygit 0.66.2 fails on a missing listed file). gh-dash has no layering, so a user's own file replaces the generated one.
- **No tmux key.** terminal-workspace has no extension point for another Feature's keys, and its keymap is exact and frozen. V1-18 adds none; the existing key `g` opens lazygit, and the documentation gives tmux snippets (keys `V`, `W`, `B`) that were checked against the keymaps for collisions (Q7).
- **Theme through a record, not through the refresh.** `aibox-review render` reads only `theme/selection.json` of the current generation and embeds the catalog. A theme change reaches the review files at the next login shell or at the next `render`, `lazygit` or `dash` (gap G6), not at `aibox refresh`.

## Findings from v0 that shaped the contract

- v0 installed delta in the base image and set it as git pager only in the **seeded** configuration; the image's own `gitconfig` used `less -FRX`. The two files also disagreed on `pull.rebase`. The inventory keeps the review subset and drops the workflow defaults.
- v0's `integrations.github.credential_helper = auto` turned the token of `gh` into the HTTPS push credential for every repository. That is a network-write enabler by default; V1 drops it and documents the native step.
- lazygit's default `autoFetch` is on, a background network read. The generated configuration turns it off.
- v0 wrote the user-owned `~/.config/git/config`; V1 must not.
- v0 has no gh-dash and no PR workflow of its own; its PowerKit `github` and `forge` segments are read-only network calls through `gh` and stay with terminal-workspace. The processkit PR roles are third-party content and are not carried over.
- The v0 `xdg-open` shim is dropped: V1-13 Q14 (2026-12-13) removed it because no phase owns it. There is no `BROWSER` variable and no `aibox-review open`; `aibox-review web` prints the URL.
- A repository's own configuration can start programs during a fetch (`core.sshCommand`, a `!` credential helper, `remote.<name>.uploadpack`, an include of these). `pr fetch` therefore refuses a closed list of such keys (Q13), starts delta with its own `--config`, and passes git an allowlisted environment.

## Owner decisions

Answered by the owner on 2026-12-15. The full text is in `/home/aibox/worktrees/reviews/v118-owner-questions.md`.

| Question | Topic | Answer | Requirements |
|---|---|---|---|
| Q1 | is gh-dash shipped | A: optional, pinned, behind the typed acknowledgement | RV-003, RV-043, RV-044 |
| Q2 | default diff pager | A: delta where installed, `less -FRX` otherwise | RV-013, RV-020, RV-081 |
| Q3 | pull-request writes | A: credential delivery is the explicit authorization; aibox adds no write capability and does not block native tools | RV-041, RV-042, RV-043 |
| Q4 | native web fallback | A: print the URL; no browser call | RV-060 to RV-065 |
| Q5 | v0 git defaults | A: keep the review subset, drop workflow defaults | RV-047, RV-081 |
| Q6 | GitHub credential helper | A: not configured by aibox | RV-056 |
| Q7 | tmux keys and popups | A: no new binding; documented user snippets | RV-030 to RV-033 |
| Q9 | packaging | A: one Feature installs delta and gh-dash | RV-002, RV-003 |
| Q12 | theme coupling | A: own renderer reading the selection record | RV-070 |
| Q13 | repository configuration during `pr fetch` | A: refuse on the closed key list with `repository_config_unsafe` | RV-023 |
| Q14 | the frozen `workspace.review` keys | B: valid and inert, with gap G5 | RV-009 |

Decided by the specification, without an owner question (`interfaces.json` `ownerQuestions.decidedBySpec`): D1 built-in delta syntax themes (was Q8), D2 lazygit background fetch and update check off, reported (was Q10), D3 amd64 qualified and arm64 offered (was Q11), D4 GitHub hosts from `workspace.tmux.status.forge.github-hosts`, D5 no `BROWSER` and no `aibox-review open`, D6 `GIT_SSH_COMMAND` is not passed to git.

## What version 2 changes

Version 2 is decided by the integration owner under the owner's delegated approval; none of it is an answer of the owner. `CHANGES.md` lists the files and ids. The cause is the integration run of V1-18 against the real tools on 2026-12-19 (`dev-notes/V1-18-diff-review.md`, spec defects SD-9 to SD-13):

- **SD-12, the key names of lazygit.** lazygit 0.66.2 renamed `git.pagers` to `git.diffRenderers` and `pager` to `command`, and at its start it rewrites a file that holds the old names. The generated `lazygit.yml` of version 1 was therefore changed by the first start of lazygit, and the next `aibox-review render` refused it as `target_not_owned`. Version 2 writes the new names (RV-049, `render.allowedKeys.lazygit`, six goldens and their manifests, the reference and the checks) and states that a start of the pinned lazygit leaves the bytes equal and that `render` does not refuse afterwards (RV-125).
- **SD-13, the list `LG_CONFIG_FILE`.** lazygit 0.66.2 exits 1 when any listed file is missing, so the hook of version 1, which always listed the native path, made a plain `lazygit` fail in a workspace without a native file. Version 2 lists a file only where it exists when the hook runs (or when `aibox-review lazygit` starts) and states the limit: a native file created later applies from the next login shell or through `aibox-review lazygit` (RV-126, RV-087, RV-078, RV-055, RV-090, the docs list, J-RV-14, J-RV-19). `doctor` keeps its definition of `lazygitConfigApplied` (the generated file is listed) and does not compare the list with the native file.
- **SD-9, SD-10, SD-11, corrected sentences, no behaviour change.** RV-091 now allows doctor's read-only git reads that `credentials.detection` already needed (`doctor.gitReads`). RV-018 no longer says "no index refresh": git rewrites the stat data of a stat-dirty index even with `--no-optional-locks`; entries, modes, object ids and content stay equal (J-RV-05 proves both cases). RV-013 and `tasks.gitInvocation.colorFlag` say that the content child has `--color=always` on a terminal only and that the summary children carry it always, git writing no colour in `--raw` and `--numstat`.
- **Verification round 1 (2026-12-19), decided by the integration owner under the owner's delegated approval, not an answer of the owner.** The independent verification of V1-18 (`reviews/v118-verify-r1.md`) found that `diff` and `pr fetch` could run programs that the repository names and that `pr fetch` could overwrite a user branch. Because `workspace-review@v2` is not merged and not tagged, the corrections are made in version 2 and no version 3 exists. B1: `GIT_NO_LAZY_FETCH=1` for every git child except the fetch of `pr fetch`; a missing object of a partial clone is the error `objects_missing`, a submodule that is itself a partial clone included. B2: `--submodule=short` in the diff flags; a filter driver of a submodule can still run where git inspects its work tree, so the notice and the known limits say so. B3 and M4: a bounded read other than the content of the diff is an error (`bound_exceeded`), and `pr fetch` refuses where its configuration read is cut. B4, B5, m2: `--no-auto-maintenance`, `--refmap=`, `--no-prune`, `--no-prune-tags`, `--no-write-commit-graph` and the bundle-URI and followRemoteHEAD keys in the argv, so `pr fetch` writes exactly one ref; `tasks.prFetch.otherSettings` settles every further key by argv or denylist (the cookie-file keys are on the denylist). M3: the classifier reads unique abbreviations of long options, bundled `gh api` options and the three remote forms, and `clone -c` is `unclassified`. M5, m5: SIGINT, SIGTERM and SIGHUP end the child groups, and the pager is not orphaned. M1: `aibox-review lazygit` rebuilds the list. m1, m3, m4, m6, m7: refused `-c`/`-d` arguments, a refused empty or relative `HOME`, `timeout -k 0.5 2`, the error `internal_error`, a regular `selection.json`. Pins: a candidate copy of the Feature is qualified in a throwaway loopback registry; the packaged pins stay `unverified` until the integration owner sets them. New requirements RV-127 to RV-129; new fixture `fixtures/diff/hazards.json` with one case, a negative control and an expectation for every attack.
- **Verification round 2 (2026-12-19), decided by the integration owner under the owner's delegated approval, not an answer of the owner.** The last independent round (`reviews/v118-verify-r2.md`) closed the five blockers of round 1 and found two new ways for `pr fetch` to write outside its one ref (a symbolic target ref, B1; a symbolic link in the ref or reflog path whose reflog line carries `user.name`, B2), a host verifier that failed on a correct product (M1), a hang of 120 seconds where ssh asks on the terminal (M2), forms that the classifier rated below their effect (M3), a filter driver of a nested submodule or of a gitlink without `.gitmodules` (M4) and settings that let a repository receive the credential of the user (M5). Version 2 is corrected in place again (C-18 to C-24, RV-130, RV-131): refusals before the fetch (`unsafe_ref_path`, `unsupported_remote` for an http remote, the larger denylist), the identity on the command line, `--ignore-submodules=dirty`, `-c core.splitIndex=false`, `GIT_NO_REPLACE_OBJECTS=1`, git children without a controlling terminal, the classifier and its option review, the signal rule for ignored signals and for lazygit and gh-dash, pins qualified per architecture, the notice for `.git/lazygit.yml` (premise U9 observed), the command that `objects_missing` names, and the host journeys. The wire formats are unchanged except the new error code `unsafe_ref_path` in `schemas/review-error.schema.json`.
- **Premises.** U1, U2 and U10 are recorded with the observed result (`interfaces.json` `premises`). U9 is unchanged because it was not observed.
- **Searched and found no further statement made wrong** by these facts, except the sentences changed above and the list in this overview, the `v0Mapping` row L03 (`git.pagers`), the J-RV-14 and J-RV-19 steps and the docs list. The wire formats (`aibox.review-*/v1`, manifest, error, log event) are unchanged; the manifests of the six changed goldens differ in `generationId` and the SHA-256 of `lazygit.yml` only.

## Proof against the real lazygit

Observed on 2026-12-19 on linux/arm64 with the private image `localhost/aibox-docs-build:v118` (lazygit 0.66.2 from the publisher's release archive, tmux 3.5a, git 2.47.3) and delta **0.20.1** from the host (`/usr/local/bin/delta`, mounted read-only; the pinned delta 0.23.0 was not available in the image, so the delta rendering was observed with 0.20.1). Throwaway homes and repositories under `/tmp` inside the container, removed afterwards. Command (from the root of the working copy; `proof.sh` and `limit.sh` are below):

```
G=spec/workspace-review
podman run --rm -v $PWD/proof.sh:/proof.sh:ro -v $PWD/$G/v2/fixtures/render:/g:ro -v $PWD/$G/v1/fixtures/render:/g1:ro -v $PWD/out:/out \
  -v /usr/local/bin/delta:/usr/local/bin/delta:ro localhost/aibox-docs-build:v118 sh /proof.sh with-delta
podman run --rm ...same, without the delta mount...                                     localhost/aibox-docs-build:v118 sh /proof.sh without-delta
podman run --rm -v $PWD/limit.sh:/limit.sh:ro -v $PWD/$G/v2/fixtures/render:/g:ro localhost/aibox-docs-build:v118 sh /limit.sh
```

Result of the 28 starts (7 goldens x delta on PATH or not x native file absent or present; each start in a tmux pane of 160x45, first-run popup dismissed, then `q`):

| Golden (`fixtures/render/<case>/lazygit.yml`) | SHA-256 before = after = manifest | delta on PATH: diff pane | no delta on PATH: diff pane | exit, started, messages |
|---|---|---|---|---|
| `r01-gruvbox-dark` | `46f3a2631b5cc42781dc3e046bfd798b95137448e90440a95e13f918a2a1d3f0` (equal in all 4 runs) | delta rendering | "delta --paging=never: delta: not found" | 0, yes, 0 |
| `r02-github-light` | `326ce095db013bd77462d30706b6697743dc1256eec225bac3407283253c65a9` (equal in all 4 runs) | delta rendering | "delta --paging=never: delta: not found" | 0, yes, 0 |
| `r03-andromeeda-base16` | `95ba31d05a770d4789e9a025d2d5277d21e4c45ee034ec799560b8d946eae332` (equal in all 4 runs) | delta rendering | "delta --paging=never: delta: not found" | 0, yes, 0 |
| `r04-neutral` | `541f35b429746d40622d7aee2f0a9a1ed3232a7aa7456577f1be3d39c7202144` (equal in all 4 runs) | delta rendering | "delta --paging=never: delta: not found" | 0, yes, 0 |
| `r05-gruvbox-nocolor` | `541f35b429746d40622d7aee2f0a9a1ed3232a7aa7456577f1be3d39c7202144` (equal in all 4 runs) | delta rendering | "delta --paging=never: delta: not found" | 0, yes, 0 |
| `r06-gruvbox-nodelta` | `99f0463d37cf68e19cff04057848c963f2b9d3dc86c910f67a96e2ad255c6cbf` (equal in all 4 runs) | git diff, plain | git diff, plain | 0, yes, 0 |
| `r07-emphasis-none` | `85a5d5e96162beb90fb49aa3a5bb356fab736520e87d9963b93d5319ddc4c230` (equal in all 4 runs) | delta rendering | "delta --paging=never: delta: not found" | 0, yes, 0 |

In all 28 runs lazygit exited with status 0, showed the Status, Files and diff panes, printed none of "renamed", "migrat", "unknown", "invalid" or "error" on the screen, and left the SHA-256 of the generated file equal to the one before the start and to the one of the manifest (the value that `render` compares, RV-084); so a following `render` does not refuse. The native file (`gui.nerdFontsVersion: ""`) kept its SHA-256 where it was present. With delta on PATH the diff pane of every golden that lists delta shows delta's hunk box (`1: │`) and no `@@` line; with the r06 golden (no entry) it shows git's own diff (`@@`, `+`, `-`) whether delta is on PATH or not. Without delta on PATH and a golden that lists it, lazygit starts, leaves the file alone and shows `delta --paging=never: 1: delta: not found` in the diff pane: the case cannot arise from the generator, which lists delta only where it is present. The screens are not part of the contract; the check is the SHA-256, the exit status and the marker lines above.

Negative controls and the list (output of the same runs, delta mounted; the "without delta" run gave the same lines):

```
N1 v1 golden r01: rc=0 before=299e45bc5d14e421 after=46f3a2631b5cc427 changed=YES
4,5c4,5
<   pagers:
<     - pager: delta --paging=never
---
>   diffRenderers:
>     - command: delta --paging=never
N2 missing native listed (old hook): rc=1
2026/12/19 20:31:31 stat /tmp/aibox-rv2.X/home-n2/.config/lazygit/config.yml: no such file or directory
N3 only a missing file: rc=1
2026/12/19 20:31:36 stat /tmp/aibox-rv2.X/home-n3/none.yml: no such file or directory
N4 a directory in the list: rc=1
2026/12/19 20:31:41 read /tmp/aibox-rv2.X/home-n4/d: is a directory
N5 a dangling link: rc=1
2026/12/19 20:31:46 stat /tmp/aibox-rv2.X/home-n5/l.yml: no such file or directory
```

N1 is the version 1 golden of r01 (`git.pagers`): lazygit 0.66.2 rewrote exactly those two lines, and the result is byte-equal to the version 2 golden (SHA-256 `46f3a2631b5c...`), so the new golden is what lazygit itself writes. N2 to N5 show why only existing files may be listed.

`limit.sh` (U2 and the limit of the hook, lazygit 0.66.2):

```
generated only, no native file:                 bottom line lines=1
native created later, shell list unchanged:     bottom line lines=1   (1 = native not applied)
list made at shell start with native present:   bottom line lines=0   (0 = native applied, later file wins)
```

`proof.sh`:

```sh
#!/bin/sh
# Runs inside localhost/aibox-docs-build:v118 (lazygit 0.66.2, tmux 3.5a). /g = the golden directory (read only), /out = results.
# usage: proof.sh LABEL          (delta is on PATH only where the caller mounted it at /usr/local/bin/delta)
LABEL=$1; LG=/opt/lazygit/lazygit
T=$(mktemp -d /tmp/aibox-rv2.XXXXXX)
git init -q -b main "$T/repo"; cd "$T/repo"
printf 'one\ntwo\nthree\n' > a.txt; git add a.txt; git -c user.name=a -c user.email=a@b commit -qm base; printf 'one\nTWO\nthree\nfour\n' > a.txt
cd /
run() { # run NAME LGFILE-LIST [GOLDEN-GITCONFIG] : start lazygit in tmux, dismiss the first-run popup, capture, quit
  name=$1; list=$2; gc=$3; rm -f "$T/rc"
  tmux -L "$name" new-session -d -x 160 -y 45 -c "$T/repo" \
    "env HOME=$T/home-$name XDG_CONFIG_HOME=$T/home-$name/.config XDG_STATE_HOME=$T/home-$name/.local/state TERM=xterm-256color LANG=C.UTF-8 GIT_CONFIG_GLOBAL=${gc:-/dev/null} GIT_CONFIG_SYSTEM=/dev/null ${list:+LG_CONFIG_FILE=$list} sh -c '$LG 2>$T/err-$name; echo \$? > $T/rc'"
  sleep 3; tmux -L "$name" send-keys Escape 2>/dev/null; sleep 1
  tmux -L "$name" capture-pane -p > "$T/cap-$name.txt" 2>/dev/null
  tmux -L "$name" capture-pane -p -e > "$T/cape-$name.txt" 2>/dev/null
  tmux -L "$name" send-keys q 2>/dev/null; sleep 1
  tmux -L "$name" kill-server 2>/dev/null
  RC=$(cat "$T/rc" 2>/dev/null || echo "alive-then-killed")
}
sha() { sha256sum "$1" | cut -c1-16; }
echo "== $LABEL: delta on PATH: $(command -v delta >/dev/null && delta --version || echo no)"
for c in r01-gruvbox-dark r02-github-light r03-andromeeda-base16 r04-neutral r05-gruvbox-nocolor r06-gruvbox-nodelta r07-emphasis-none; do
  for nat in absent present; do
    n=$c-$nat; H=$T/home-$n; G=$H/.config/aibox/review/current; mkdir -p "$G" "$H/.config/lazygit"
    cp /g/$c/lazygit.yml /g/$c/gitconfig /g/$c/manifest.json "$G/"
    list=$G/lazygit.yml
    if [ $nat = present ]; then printf 'gui:\n  nerdFontsVersion: ""\n' > "$H/.config/lazygit/config.yml"; list=$list,$H/.config/lazygit/config.yml; nb=$(sha "$H/.config/lazygit/config.yml"); fi
    before=$(sha256sum "$G/lazygit.yml" | cut -d' ' -f1)
    manifest=$(python3 -c "import json,sys;print([f['sha256'] for f in json.load(open('$G/manifest.json'))['files'] if f['path']=='lazygit.yml'][0])")
    run "$n" "$list" "$G/gitconfig"
    after=$(sha256sum "$G/lazygit.yml" | cut -d' ' -f1)
    started=no; grep -q 'Unstaged changes' "$T/cap-$n.txt" && grep -q 'Files' "$T/cap-$n.txt" && started=yes
    msg=$(grep -i -c 'renamed\|migrat\|unknown\|invalid\|error' "$T/cap-$n.txt")
    dl=git-plain; grep -Eq '[0-9]+: +│' "$T/cap-$n.txt" && dl=delta; grep -q 'delta: not found' "$T/cap-$n.txt" && dl=delta-missing
    nat_ok=-; [ $nat = present ] && { [ "$nb" = "$(sha "$H/.config/lazygit/config.yml")" ] && nat_ok=same || nat_ok=CHANGED; }
    printf '%-26s native=%-7s rc=%-4s started=%-3s msgs=%s diff-pane=%-13s lazygit.yml before=%s after=%s equal=%s =manifest:%s native-bytes:%s\n' "$c" $nat "$RC" $started "$msg" $dl "$(echo $before|cut -c1-12)" "$(echo $after|cut -c1-12)" "$([ $before = $after ] && echo yes || echo NO)" "$([ $after = $manifest ] && echo yes || echo NO)" $nat_ok
    cp "$T/cap-$n.txt" /out/$LABEL-$n.txt; cp "$T/cape-$n.txt" /out/$LABEL-$n.ansi
  done
done
echo "== negative controls"
# N1: the v1 golden (git.pagers) of lazygit 0.66.2
n=n1; H=$T/home-$n; G=$H/c; mkdir -p "$G"; cp /g1/r01-gruvbox-dark/lazygit.yml "$G/"; b=$(sha "$G/lazygit.yml")
run $n "$G/lazygit.yml"; echo "N1 v1 golden r01: rc=$RC before=$b after=$(sha "$G/lazygit.yml") changed=$([ $b = $(sha "$G/lazygit.yml") ] && echo no || echo YES)"; diff /g1/r01-gruvbox-dark/lazygit.yml "$G/lazygit.yml" | head -6; grep -i 'renamed\|migrat' "$T/cap-$n.txt" | head -2; cp "$T/cap-$n.txt" /out/$LABEL-N1.txt
# N2: a missing native file in the list
n=n2; H=$T/home-$n; G=$H/c; mkdir -p "$G"; cp /g/r01-gruvbox-dark/lazygit.yml "$G/"
run $n "$G/lazygit.yml,$H/.config/lazygit/config.yml"; echo "N2 missing native listed (old hook): rc=$RC"; head -2 "$T/err-$n"; ls "$H/.config/lazygit" 2>&1 | head -2
# N3: missing generated file alone, N4: directory, N5: dangling link
n=n3; H=$T/home-$n; mkdir -p "$H"; run $n "$H/none.yml"; echo "N3 only a missing file: rc=$RC"; head -2 "$T/err-$n"
n=n4; H=$T/home-$n; mkdir -p "$H/d"; run $n "$H/d"; echo "N4 a directory in the list: rc=$RC"; head -2 "$T/err-$n"
n=n5; H=$T/home-$n; mkdir -p "$H"; ln -s "$H/gone" "$H/l.yml"; run $n "$H/l.yml"; echo "N5 a dangling link: rc=$RC"; head -2 "$T/err-$n"
rm -rf "$T"
```

`limit.sh`:

```sh
#!/bin/sh
# U2 and the limit of the hook: a native file that exists at the start of the shell is listed and wins; one created later is not read by a lazygit started with the old list.
T=$(mktemp -d /tmp/aibox-rv2l.XXXXXX); git init -q -b main $T/repo; cd $T/repo; echo a > a.txt
H=$T/h; G=$H/.config/aibox/review/current; N=$H/.config/lazygit/config.yml; mkdir -p $G $H/.config/lazygit; cp /g/r04-neutral/lazygit.yml $G/
go() { tmux -L $1 new-session -d -x 160 -y 40 -c $T/repo "env HOME=$H XDG_CONFIG_HOME=$H/.config TERM=xterm-256color LG_CONFIG_FILE=$2 /opt/lazygit/lazygit"; sleep 3; tmux -L $1 send-keys Escape; sleep 1
  tmux -L $1 capture-pane -p | grep -c 'Keybindings'; tmux -L $1 send-keys q; sleep 1; tmux -L $1 kill-server 2>/dev/null; }
printf 'gui:\n  showBottomLine: false\n' > $N.later; 
echo "generated only, no native file:                 bottom line lines=$(go a $G/lazygit.yml)"
cp $N.later $N
echo "native created later, shell list unchanged:     bottom line lines=$(go b $G/lazygit.yml)   (1 = native not applied)"
echo "list made at shell start with native present:   bottom line lines=$(go c $G/lazygit.yml,$N)   (0 = native applied, later file wins)"
rm -rf $T
```

What was not observed: the Go program (`aibox-review render`, the hook and `doctor` are not built here, so "`render` does not refuse" is shown through the manifest comparison it makes, not by running it); linux/amd64; the pinned delta 0.23.0.

## Known gaps and unverified premises

- `interfaces.json` `gaps` G1 to G6 record what the frozen specifications cannot carry (no delta or gh-dash row in tool-catalog, no extension point for keys in terminal-workspace, closed up and inspect results, closed log sources, no path that carries `workspace.review` into the container, the theme refresh path and the closed consumer list of workspace-theme).
- `premises` U1 to U12 (U1, U2 and U10 are `observed` with lazygit 0.66.2 on linux/arm64 on 2026-12-19, see the section "Proof"; the rest are `unverified`) (lazygit keys and `LG_CONFIG_FILE` semantics, pane inheritance of the variable, git `include.path` with `~`, delta features, theme names and `--config`, gh-dash as a plain binary and its configuration precedence, `refs/pull/N/head`, a repository `.lazygit.yml`, a missing listed lazygit file, the tmux option that carries the hosts) with a check step; the pins of delta and gh-dash are `unverified` and null. The v0 behaviour was read from `origin/lts/v0` sources, not run.
- The contract was written without network access, so no producer page was read for delta, lazygit or gh-dash.
- `check-specs` reports errors of other specifications at the base of this branch; none is under this directory, and their number is not part of the contract.

## Approval

- Version 2 was frozen 2026-12-19 for V1-18 on the small-change path under the owner's delegated approval (2026-12-04). The changes are decisions of the integration owner, not answers of the owner; the owner may veto them. The integration owner reviewed the draft and corrected RV-126. Version 2 was not yet merged when the two independent verification rounds of V1-18 (sage, 2026-12-19 and 2026-12-20) judged it together with the code, so their findings were corrected in place. Round 2: ready after fixes; there was no third round, the integration owner read the last corrections and attacked `pr fetch` of the release build with own hostile repositories on 2026-12-20. The contract checks passed.
- Version 1 was frozen 2026-12-15 for V1-18 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `23ecbbe4`. Owner answers of 2026-12-15 are recorded in SPEC.toml `decisions`. Owner answers of 2026-12-15 (Q14 B); credential delivery is the explicit authorization for network writes.
