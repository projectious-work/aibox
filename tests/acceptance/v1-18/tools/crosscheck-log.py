#!/usr/bin/env python3
"""Task 5a: run every command that writes review.log with the rvtest build in a private world, then validate each line against
docs/specs/workspace-review/v2/schemas/log-event.schema.json with jsonschema + referencing, the settings-and-logging schema resolved."""
import json, os, subprocess, sys, tempfile, pathlib
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from jsonschema import Draft202012Validator
REPO = pathlib.Path(sys.argv[1]); BIN = sys.argv[2]
spec = REPO/'docs/specs'
reg = Registry()
for p in [spec/'workspace-review/v2/schemas/log-event.schema.json', spec/'settings-and-logging/v1/schemas/log-event.schema.json']:
    d = json.load(open(p)); reg = reg.with_resource(d['$id'], Resource.from_contents(d, default_specification=DRAFT202012))
schema = json.load(open(spec/'workspace-review/v2/schemas/log-event.schema.json'))
V = Draft202012Validator(schema, registry=reg)
base = pathlib.Path(tempfile.mkdtemp(prefix='aibox-v118-log-'))
home, root, work = base/'home', base/'root', base/'work'
for d in (home, root/'usr/bin', root/'usr/local/lib/aibox/review', root/'usr/local/bin', work): d.mkdir(parents=True)
(root/'usr/bin/git').symlink_to('/usr/bin/git')
gd = root/'usr/local/lib/aibox/review/gh-dash'; gd.write_text('#!/bin/sh\nexit 0\n'); gd.chmod(0o755)
canary = 'AIBOX-CANARY-' + 'x'*24
def g(*a, cwd=work): return subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, env={'PATH':'/usr/bin:/bin','HOME':str(home),'GIT_CONFIG_GLOBAL':'/dev/null','GIT_AUTHOR_NAME':'a','GIT_AUTHOR_EMAIL':'a@b','GIT_COMMITTER_NAME':'a','GIT_COMMITTER_EMAIL':'a@b'}, check=True)
remote = base/'remote.git'; subprocess.run(['git','init','-q','--bare',str(remote)],check=True)
g('init','-q','-b','main'); (work/'a.txt').write_text('one\n'); g('add','a.txt'); g('commit','-qm','x'); g('remote','add','origin',str(remote)); g('push','-q','origin','main'); g('push','-q','origin','main:refs/pull/1/head'); g('remote','add','gh','git@github.com:o/r.git')
(work/'a.txt').write_text('two\n')
env = {'HOME': str(home), 'XDG_CONFIG_HOME': str(home/'.config'), 'XDG_STATE_HOME': str(home/'.local/state'), 'LANG': 'C', 'AIBOX_TEST_RV_ROOT': str(root), 'GH_TOKEN': canary}
def run(*a, extra=None, inp=None):
    e = dict(env, **(extra or {}))
    return subprocess.run([BIN, *a], cwd=work, env=e, capture_output=True, text=True, input=inp)
ans = base/'ans'
runs = [('render',), ('diff','--format','json'), ('web','--repo','--remote','gh'), ('doctor','--format','json'), ('pr','fetch','1')]
for a in runs: print(a, run(*a).returncode)
for word in ('yes\n', 'no\n'):
    ans.write_text(word); print('dash', word.strip(), run('dash', extra={'AIBOX_TEST_RV_ANSWER_FILE': str(ans)}).returncode)
logs = list((home/'.local/state/aibox/logs').glob('*.log'))
assert logs, 'no review.log written'
lines = [json.loads(l) for p in logs for l in p.read_text().splitlines() if l.strip()]
seen = set(); bad = 0
for ev in lines:
    errs = sorted(V.iter_errors(ev), key=lambda e: list(e.path))
    seen.add(ev['event'])
    if errs:
        bad += 1; print('INVALID', json.dumps(ev)[:200], [e.message[:100] for e in errs[:3]])
raw = ''.join(p.read_text() for p in logs)
print(f"lines={len(lines)} events={sorted(seen)} invalid={bad} canaryInLog={canary in raw} logMode={oct(logs[0].stat().st_mode & 0o777)}")
# the resolution is real: a base-schema violation must be rejected
broken = dict(lines[0]); broken.pop('sequence')
assert list(V.iter_errors(broken)), 'the base schema was not applied'
broken = dict(lines[0], timestamp='yesterday'); assert list(V.iter_errors(broken))
broken = dict(lines[0], extra=1); assert list(V.iter_errors(broken))
print('base schema applied: missing sequence, bad timestamp and an extra member are rejected')
sys.exit(1 if bad or canary in raw else 0)
