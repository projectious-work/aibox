#!/usr/bin/env python3
"""Mutants of the workspace-review@v2 changes. Scratch copy only (never the worktree). Runs inside the gate image."""
import json, os, shutil, subprocess, sys, pathlib
SRC = pathlib.Path('/home/aibox/worktrees/v118-phase')
S = pathlib.Path('/home/aibox/worktrees/ev/v118p-scratch')
OUT = pathlib.Path('/home/aibox/worktrees/ev/v118p-mut')
HOOK = 'features/src/workspace/review/profile.d/aibox-review.sh'
def sub(old, new):
    return lambda t: (t.replace(old, new, 1) if old in t else (_ for _ in ()).throw(AssertionError(old)))
def reorder_hook(t):
    a = t.index('      if [ -z "${LG_CONFIG_FILE-}" ]; then'); b = t.index('      if command -v timeout')
    c = t.index('    fi\n    ;;')
    render = t[b:a]; exp = t[a:c]
    return t[:b] + exp + render + t[c:]
M = [
 ('M1-old-key-names', 'internal/review/render.go', sub('ladd("  diffRenderers:", "    - command: delta --paging=never"', 'ladd("  pagers:", "    - pager: delta --paging=never"')),
 ('M2-hook-always-lists-native', HOOK, sub('if [ -f "$_aibox_f" ]; then', 'if true; then')),
 ('M3-hook-exports-before-render', HOOK, reorder_hook),
 ('M4a-hook-lists-a-directory', HOOK, sub('if [ -f "$_aibox_f" ]; then', 'if [ -e "$_aibox_f" ]; then')),
 ('M4b-lazygit-lists-a-directory', 'cmd/aibox-review/dash.go', sub('err == nil && fi.Mode().IsRegular()', 'err == nil && (fi.Mode().IsRegular() || fi.IsDir())')),
 ('M2b-lazygit-always-lists-native', 'cmd/aibox-review/dash.go', sub('err == nil && fi.Mode().IsRegular()', 'true || (err == nil && fi.Mode().IsRegular())')),
 ('M5-hook-fails-with-render', HOOK, sub("timeout -k 0.5 2 aibox-review render --if-stale </dev/null >/dev/null 2>&1 || :", "timeout 2 aibox-review render --if-stale </dev/null >/dev/null 2>&1 || return 1")),
]
only = sys.argv[1:]
res = []
for ident, f, fn in M:
    if only and ident not in only: continue
    shutil.rmtree(S, ignore_errors=True)
    shutil.copytree(SRC, S, ignore=shutil.ignore_patterns('.git', 'node_modules'), symlinks=True)
    p = S / f
    p.write_text(fn(p.read_text()))
    ev = OUT / ident; shutil.rmtree(ev, ignore_errors=True); ev.mkdir(parents=True)
    env = dict(os.environ, ACCEPTANCE_FROZEN_BASE='6ee29690', GOFLAGS='-buildvcs=false')
    def sh(cmd, t=900):
        return subprocess.run(['bash', '-c', cmd], cwd=S, capture_output=True, text=True, env=env, timeout=t)
    out = {}
    out['gotest'] = sh('go test ./cmd/aibox-review ./internal/review/... 2>&1 | tail -3; go test -tags rvtest ./cmd/aibox-review ./internal/review/... 2>&1 | grep -c "^FAIL\\|^--- FAIL"').stdout.strip().splitlines()[-1]
    out['node'] = sh("node --test features/test/review.test.mjs 2>&1 | grep -E '^ℹ (pass|fail)'").stdout.split()
    b = sh(f'CGO_ENABLED=0 go build -trimpath -tags rvtest -o {ev}/rv ./cmd/aibox-review && CGO_ENABLED=0 go build -trimpath -o {ev}/rel ./cmd/aibox-review && '
           f'tests/acceptance/v1-18/run.sh --aibox-review {ev}/rv --aibox-review-release {ev}/rel --repo $PWD --evidence {ev}/out --jobs 2 --journey J-RV-13 --journey J-RV-14 >/dev/null 2>&1; echo $?')
    out['suite_exit'] = b.stdout.strip().splitlines()[-1]
    failed = []
    for j in sorted((ev / 'out' / 'journeys').glob('J-RV-*.json')):
        d = json.load(open(j))
        for x in d.get('failures', []): failed.append(f"{d['journey']} / {x['case']} / {x['check']}"[:170])
    out['suite_failed_checks'] = len(failed); out['first'] = failed[:3]
    res.append({'id': ident, **out}); print(json.dumps(res[-1], ensure_ascii=False), flush=True)
    shutil.rmtree(S, ignore_errors=True)
