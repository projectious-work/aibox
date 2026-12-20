#!/usr/bin/env bash
# aibox-git-safe — run git for display in a directory that is NOT trusted.
#
# Yazi (git signs, directory preview, status bar, `g s` / `g c`) runs git in
# whatever directory the cursor is on. git follows that directory's own
# configuration, and some keys of it name a program (filter.<name>.clean,
# .smudge, .process; core.fsmonitor; hooks). Opening or hovering a downloaded
# or cloned directory must never start one.
#
# Usage:  aibox-git-safe [-C dir] [-c key=value]... <subcommand> [args...]
#
#  1. The repository's own configuration (local and worktree scope, includes
#     resolved) is read WITHOUT running anything. If it contains a key that
#     names a program git could start for `status`, nothing is run: the
#     reason goes to stderr and the exit status is 3.
#     Not refused, because they are overridden below: core.fsmonitor,
#     core.hooksPath (husky and similar set it in many ordinary repositories).
#     Not refused, because they run nothing here: credential.helper, aliases,
#     core.editor, core.pager.
#     The standard Git LFS filter lines (what `git lfs install --local`
#     writes) are accepted; the usual LFS setup lives in the global
#     configuration, which stays trusted and is not looked at.
#  2. Otherwise git runs with fsmonitor and hooks off, no optional locks, no
#     pager, and, for `status`, submodules not entered (--ignore-submodules=dirty
#     keeps the "new commits" sign without opening the submodule).
#
# Exit status: 3 = refused (reason on stderr); otherwise git's own.

set -u

refuse() {
    printf 'aibox-git-safe: git status not shown: the repository configuration names a program (%s).\n' "$1" >&2
    printf 'aibox-git-safe: inspect it in a shell you trust (git config --local --list), then remove the key.\n' >&2
    exit 3
}

pre=()
while [ $# -ge 2 ]; do
    case "$1" in
        -c) pre+=("-c" "$2") ;;
        -C) cd -- "$2" 2>/dev/null || { printf 'aibox-git-safe: cannot enter %s\n' "$2" >&2; exit 1; } ;;
        *) break ;;
    esac
    shift 2
done
[ $# -ge 1 ] || { printf 'usage: aibox-git-safe [-c k=v]... <subcommand> [args...]\n' >&2; exit 2; }
sub="$1"
shift

safe_env=(GIT_OPTIONAL_LOCKS=0 GIT_TERMINAL_PROMPT=0 GIT_NO_LAZY_FETCH=1 GIT_PAGER=cat)
safe_cfg=(-c core.fsmonitor=false -c core.hooksPath=/dev/null -c status.submoduleSummary=false
    -c diff.external= -c protocol.ext.allow=never)

# Step 1: read the configuration. `git config --list` runs no program.
seen=0
while IFS= read -r -d '' scope && IFS= read -r -d '' entry; do
    seen=1
    case "$scope" in local | worktree) ;; *) continue ;; esac
    key="${entry%%$'\n'*}"
    value=""
    case "$entry" in *$'\n'*) value="${entry#*$'\n'}" ;; esac
    lower="${key,,}"
    case "$lower" in
        filter.*.clean)
            [ "$lower" = "filter.lfs.clean" ] && [ "$value" = "git-lfs clean -- %f" ] && continue
            refuse "$key"
            ;;
        filter.*.smudge)
            [ "$lower" = "filter.lfs.smudge" ] && [ "$value" = "git-lfs smudge -- %f" ] && continue
            refuse "$key"
            ;;
        filter.*.process)
            [ "$lower" = "filter.lfs.process" ] && [ "$value" = "git-lfs filter-process" ] && continue
            refuse "$key"
            ;;
        diff.external | diff.*.textconv | diff.*.command) refuse "$key" ;;
    esac
done < <(env "${safe_env[@]}" git "${safe_cfg[@]}" config --list -z --show-scope --includes 2>/dev/null)
if [ "$seen" = 0 ]; then
    # Unreadable configuration: fail closed, run nothing.
    printf 'aibox-git-safe: cannot read the git configuration here; git not run.\n' >&2
    exit 1
fi

# Step 2: run git, hardened.
extra=()
if [ "$sub" = "status" ]; then
    extra=(--ignore-submodules=dirty)
fi
exec env "${safe_env[@]}" git --no-pager --no-optional-locks "${safe_cfg[@]}" "${pre[@]}" "$sub" "${extra[@]}" "$@"
