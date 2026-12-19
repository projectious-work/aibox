#!/usr/bin/env python3
"""Premises U1, U2, U10 (workspace-review@v2) with the pinned lazygit 0.66.2 (binary verified against the publisher's checksums.txt
when the private image localhost/aibox-docs-build:v118 was built)."""
import os, pty, subprocess, sys, tempfile, time, select, re, pathlib, json, signal
LG = '/opt/lazygit/lazygit'
base = pathlib.Path(tempfile.mkdtemp(prefix='aibox-v118-prem-'))
home = base/'home'; repo = base/'repo'; home.mkdir(); repo.mkdir()
env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'TERM': 'xterm-256color', 'LANG': 'C.UTF-8', 'XDG_CONFIG_HOME': str(home/'.config'), 'XDG_STATE_HOME': str(home/'.local/state'),
       'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_AUTHOR_NAME': 'a', 'GIT_AUTHOR_EMAIL': 'a@b', 'GIT_COMMITTER_NAME': 'a', 'GIT_COMMITTER_EMAIL': 'a@b'}
subprocess.run(['git', '-C', str(repo), 'init', '-q', '-b', 'main'], check=True, env=env)
(repo/'a.txt').write_text('one\n'); subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True, env=env); subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'x'], check=True, env=env)
(repo/'a.txt').write_text('two\n')
ansi = re.compile(rb'\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b[=>]')

def session(lgfile, args=(), secs=3.0, keys=b'q'):
    e = dict(env); 
    if lgfile is not None: e['LG_CONFIG_FILE'] = lgfile
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(repo); os.execve(LG, [LG, *args], e)
    import fcntl, termios, struct
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 140, 0, 0))
    out = b''; t0 = time.time(); sent = False
    while time.time() - t0 < secs + 5:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try: d = os.read(fd, 65536)
            except OSError: break
            if not d: break
            out += d
        if not sent and time.time() - t0 > secs:
            os.write(fd, keys); sent = True
        try:
            w, st = os.waitpid(pid, os.WNOHANG)
            if w: return st, out
        except ChildProcessError: break
    try: os.kill(pid, signal.SIGKILL); os.waitpid(pid, 0)
    except Exception: pass
    return None, out
def text(b): return ansi.sub(b'', b).decode('utf-8', 'replace')
res = {}
ver = subprocess.run([LG, '--version'], capture_output=True, text=True).stdout.strip()
print('lazygit:', ver)
# --- U1: the keys exist in the default configuration of the pinned binary, and a generated file with them starts without a warning
cfg = subprocess.run([LG, '--config'], capture_output=True, text=True, env=env).stdout
keys = {'git.pagers': 'pagers:' in cfg, 'git.pagers[].pager': 'pager:' in cfg, 'git.pagers[].colorArg': 'colorArg' in cfg, 'git.autoFetch': 'autoFetch:' in cfg, 'update.method': 'method:' in cfg}
print('U1 keys in `lazygit --config`:', keys)
gen = base/'gen.yml'
gen.write_text('git:\n  autoFetch: false\n  pagers:\n    - pager: delta --paging=never\n      colorArg: always\nupdate:\n  method: never\n')
st, out = session(str(gen))
o = text(out)
bad = [l for l in o.splitlines() if re.search(r'error|unknown|not found|unmarshal|invalid|warning', l, re.I)]
print('U1 start with the generated-shape file: exit status', st, 'warnings:', bad[:3])
res['U1'] = all(keys.values()) and st == 0 and not bad
# --- U2: comma separated list, later file wins (showBottomLine is visible on the screen)
a, b = base/'a.yml', base/'b.yml'
a.write_text('gui:\n  showBottomLine: true\n'); b.write_text('gui:\n  showBottomLine: false\n')
def bottom(files):
    st, out = session(files, secs=3.0); t = text(out); return ('Keybindings' in t, st)
only_a = bottom(str(a)); ab = bottom(f'{a},{b}'); ba = bottom(f'{b},{a}')
print('U2 bottom line shown: a=%s a,b=%s b,a=%s' % (only_a, ab, ba))
res['U2'] = only_a[0] is True and ab[0] is False and ba[0] is True
# --- U10: a missing file in the list is tolerated and is not created
missing = home/'.config/lazygit/config.yml'
assert not missing.exists()
st, out = session(f'{gen},{missing}'); o = text(out)
bad = [l for l in o.splitlines() if re.search(r'error|no such file|cannot|unable', l, re.I)]
created = missing.exists()
print('U10 with a missing last file: exit status', st, 'messages:', bad[:3], 'file created:', created, 'config dir listing:', sorted(p.name for p in (home/'.config/lazygit').glob('*')) if (home/'.config/lazygit').exists() else 'no dir')
res['U10'] = st == 0 and not bad and not created
print(json.dumps(res))
