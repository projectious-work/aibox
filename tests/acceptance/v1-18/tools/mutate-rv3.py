#!/usr/bin/env python3
"""Mutants of the protections added in verification round 1 (workspace-review@v2, hazards.py). Each mutant is made in a scratch copy
(never the worktree), built as a RELEASE and an rvtest binary, and the journeys that hold its hazard case run. A mutant is CAUGHT when a
check fails (or the run does not finish). Usage: mutate-rv3.py [id ...]. Runs inside the gate image (gorun-v118.sh)."""
import json, os, shutil, subprocess, sys, pathlib

SRC = pathlib.Path(os.environ.get('MUT_SRC', '/home/aibox/worktrees/v118-phase'))
S = pathlib.Path('/home/aibox/worktrees/ev/v118p-scratch3')
OUT = pathlib.Path('/home/aibox/worktrees/ev/v118p-mut3')
HOOK = 'features/src/workspace/review/profile.d/aibox-review.sh'
GITX, REPO, DASH, MAIN, PR, RENDER, DENY = ('internal/review/gitx/gitx.go', 'internal/review/gitx/repo.go', 'cmd/aibox-review/dash.go', 'cmd/aibox-review/main.go',
                                             'cmd/aibox-review/pr.go', 'cmd/aibox-review/render.go', 'internal/review/denylist.go')


def sub(old, new):
    def f(t):
        if old not in t:
            raise AssertionError('mutation target not found: ' + old)
        return t.replace(old, new, 1)
    return f


# (id, finding, file, mutation, journeys)
M = [
    ('B1-lazy-env-off', 'B1', GITX, sub('env = append(env, "GIT_NO_LAZY_FETCH=1")', '_ = env'), ['J-RV-04']),
    ('B1-lazy-error-not-mapped', 'B1', REPO, sub('`lazy fetching disabled|from promisor remote`', '`never matches this: zzz`'), ['J-RV-04']),
    ('B2-submodule-short-off', 'B2', GITX, sub('"--submodule=short", ', ''), ['J-RV-04']),
    ('B3-config-bound-ignored', 'B3', REPO, sub('if err == nil && res.Truncated {\n\t\treturn res, review.NewError("bound_exceeded"', 'if false {\n\t\treturn res, review.NewError("bound_exceeded"'), ['J-RV-03', 'J-RV-04']),
    ('X6-config-bound-4KiB', 'X6', REPO, sub('ConfigBound  = 8 << 20', 'ConfigBound  = 4 << 10'), ['J-RV-04']),
    ('X4-worktree-scope-ignored', 'X4', DENY, sub('e.Scope != "local" && e.Scope != "worktree"', 'e.Scope != "local"'), ['J-RV-04']),
    ('X2-no-kill-at-bound', 'X2', GITX, sub('\t\tbuf.Truncate(int(limit))\n\t\tkillGroup(syscall.SIGKILL)\n', '\t\tbuf.Truncate(int(limit))\n'), ['J-RV-03']),
    ('B4-no-auto-maintenance-off', 'B4', GITX, sub('"--no-auto-maintenance",', ''), ['J-RV-06']),
    ('B5-refmap-off', 'B5', GITX, sub(', "--refmap="}', '}'), ['J-RV-06']),
    ('m2-bundle-uri-off', 'm2', GITX, sub('"-c", "transfer.bundleURI=false", "-c", "fetch.bundleURI=",', ''), ['J-RV-06']),
    ('m2-no-prune-off', 'm2', GITX, sub('"--no-write-commit-graph", "--no-prune", "--no-prune-tags"', '"--no-write-commit-graph"'), ['J-RV-06']),
    ('m2-cookies-not-denied', 'm2', DENY, sub('last == "cookiefile" || last == "savecookies"', 'false'), ['J-RV-06']),
    ('M4-summary-bound-ignored', 'M4', REPO, sub('SummaryBound = 64 << 20', 'SummaryBound = 1 << 40'), ['J-RV-03']),
    ('M5-signals-not-handled', 'M5', MAIN, sub('return context.WithTimeout(p.sig.context(), 10*time.Minute)', 'return context.WithTimeout(context.Background(), 10*time.Minute)'), ['J-RV-06']),
    ('M5-sigint-kills-with-pager', 'M5', 'cmd/aibox-review/diff.go', sub('p.sig.setForeground(cmd.Process)', '// no foreground'), ['J-RV-02']),
    ('m1-dash-attached-config', 'm1', DASH, sub('return strings.HasPrefix(a, "-c") && !strings.HasPrefix(a, "--") || strings.HasPrefix(a, "-d") && !strings.HasPrefix(a, "--")', 'return false'), ['J-RV-09']),
    ('m3-home-not-checked', 'm3', MAIN, sub('args[0] != "classify" && !filepath.IsAbs(p.home())', 'false'), ['J-RV-05']),
    ('m7-fifo-blocks', 'm7', RENDER, sub('os.O_RDONLY|syscall.O_NONBLOCK', 'os.O_RDONLY'), ['J-RV-10']),
    ('m6-no-internal-error', 'm6', MAIN, sub('e = review.NewError("internal_error", err.Error())', 'e = review.NewError("invalid_input", err.Error())'), ['J-RV-03']),
    ('M1-lazygit-list-kept', 'M1', DASH, sub('if f == generated {\n\t\t\t\t\tset = false', 'if f == generated {\n\t\t\t\t\tset = true'), ['J-RV-14']),
    ('m4-hook-no-kill', 'm4', HOOK, sub('timeout -k 0.5 2 aibox-review', 'timeout 2 aibox-review'), ['J-RV-14']),
    # verification round 2 (m8 and the protections of workspace-review@v2 round 2)
    ('m8-prefetch-reads-lazy', 'm8', GITX, sub('if kind == Git || kind == Fetch {\n\t\tenv = append(env, "GIT_NO_LAZY_FETCH=1")', 'if kind == Git {\n\t\tenv = append(env, "GIT_NO_LAZY_FETCH=1")'), ['J-RV-06']),
    ('m8-sigterm-not-passed-to-pager', 'm8', 'cmd/aibox-review/signals.go', sub('\t\tif fg != nil {\n\t\t\t_ = fg.Signal(sg)\n', '\t\tif fg != nil {\n'), ['J-RV-06', 'J-RV-02']),
    ('B1-symref-check-off', 'B1', PR, sub('if perr := r.CheckFetchPaths(ctx, number); perr != nil {', 'if perr := error(nil); perr != nil {'), ['J-RV-06']),
    ('B1-symref-not-asked', 'B1', 'internal/review/gitx/pathcheck.go', sub('"symbolic-ref", "-q", "--", ref)', '"rev-parse", "-q", "--verify", "HEAD")'), ['J-RV-06']),
    ('B2-lenient-links-allowed', 'B2', 'internal/review/gitx/pathcheck.go', sub('if err := lenientCheck(realRoot, common, c.rel, c.dir); err != nil {', 'if err := lenientCheck(realRoot, common, c.rel, c.dir); err != nil && c.rel == "" {'), ['J-RV-06']),
    ('B2-strict-walk-off', 'B2', 'internal/review/gitx/pathcheck.go', sub('if err := strictWalk(common, filepath.FromSlash(rel)); err != nil {', 'if err := strictWalk(common, filepath.FromSlash(rel)); err != nil && rel == "" {'), ['J-RV-06']),
    ('B2-no-identity', 'B2', GITX, sub('"-c", "user.name=aibox-review", "-c", "user.email=aibox-review@localhost",', ''), ['J-RV-06']),
    ('M5-http-remote-allowed', 'M5', PR, sub('if gitx.IsCleartextURL(eff) {', 'if gitx.IsCleartextURL(eff) && eff == "" {'), ['J-RV-06']),
    ('M5-sslverify-not-denied', 'M5', DENY, sub('return !e.NoValue && FalseLike(e.Value)', 'return false'), ['J-RV-06']),
    ('M5-curloptresolve-not-denied', 'M5', DENY, sub('"curloptresolve", ', ''), ['J-RV-06']),
    ('M2-setpgid-not-setsid', 'M2', GITX, sub('Setsid: true', 'Setpgid: true'), ['J-RV-06']),
    ('M4-submodule-dirty-off', 'M4', GITX, sub('"--ignore-submodules=dirty", ', ''), ['J-RV-04']),
    ('m2-split-index-on', 'm2', GITX, sub(', "-c", "core.splitIndex=false"', ''), ['J-RV-04']),
    ('m6-replace-refs-honoured', 'm6', GITX, sub('env = append(env, "GIT_NO_REPLACE_OBJECTS=1")', '_ = env'), ['J-RV-04']),
    ('m5-ignored-signal-handled', 'm5', 'cmd/aibox-review/signals.go', sub('if !signal.Ignored(sg) {', 'if true {'), ['J-RV-06']),
    ('m3-lazygit-notice-off', 'm3', DASH, sub('if f := p.repositoryLazygitFile(); f != "" {', 'if f := ""; f != "" {'), ['J-RV-14']),
]
only = sys.argv[1:]
res = []
for ident, finding, f, fn, journeys in M:
    if only and ident not in only:
        continue
    shutil.rmtree(S, ignore_errors=True)
    shutil.copytree(SRC, S, ignore=shutil.ignore_patterns('.git', 'node_modules'), symlinks=True)
    p = S / f
    p.write_text(fn(p.read_text()))
    ev = OUT / ident
    shutil.rmtree(ev, ignore_errors=True)
    ev.mkdir(parents=True)
    (ev / 'work').mkdir()
    env = dict(os.environ, ACCEPTANCE_FROZEN_BASE='6ee29690', GOFLAGS='-buildvcs=false')

    def sh(cmd, t=1500):
        try:
            return subprocess.run(['bash', '-c', cmd], cwd=S, capture_output=True, text=True, env=env, timeout=t)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 124, '124\n', '')

    args = ' '.join(f'--journey {j}' for j in journeys)
    b = sh(f'CGO_ENABLED=0 go build -trimpath -tags rvtest -o {ev}/rv ./cmd/aibox-review && CGO_ENABLED=0 go build -trimpath -o {ev}/rel ./cmd/aibox-review && '
           f'tests/acceptance/v1-18/run.sh --aibox-review {ev}/rv --aibox-review-release {ev}/rel --repo $PWD --evidence {ev}/out --work-dir {ev}/work --jobs 2 {args} >/dev/null 2>&1; echo $?')
    code = b.stdout.strip().splitlines()[-1] if b.stdout.strip() else '?'
    built = sh(f'test -x {ev}/rv && test -x {ev}/rel && echo yes').stdout.strip() == 'yes'
    if not built:      # a mutant that does not compile proves nothing
        res.append({'id': ident, 'finding': finding, 'caught': False, 'build_error': True})
        print(json.dumps(res[-1]), flush=True)
        shutil.rmtree(S, ignore_errors=True)
        continue
    failed = []
    for j in sorted((ev / 'out' / 'journeys').glob('J-RV-*.json')) if (ev / 'out' / 'journeys').exists() else []:
        d = json.load(open(j))
        for x in d.get('failures', []):
            failed.append(f"{d['journey']} / {x['case']} / {x['check']}"[:170])
    # the Go unit tests as a second net (they are not what the finding is proven by)
    gt = sh('go test ./cmd/aibox-review ./internal/review/... 2>&1 | grep -c "^FAIL\\|^--- FAIL"').stdout.strip().splitlines()[-1:]
    caught = code != '0' or bool(failed)
    res.append({'id': ident, 'finding': finding, 'caught': caught, 'suite_exit': code, 'failed_checks': len(failed), 'first': failed[:2], 'go_test_failures': gt})
    print(json.dumps(res[-1], ensure_ascii=False), flush=True)
    shutil.rmtree(S, ignore_errors=True)
print('SURVIVORS:', [r['id'] for r in res if not r['caught']])
