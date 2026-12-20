"""The fakes of the journeys: tmux, devcontainer, harness binaries, and the per-executable wrapper.

All are generated as small Python scripts into the per-home bin directory so that the products find them through
PATH (the helpers honour no tmux-binary override, TW-004). Every fake records its calls as JSON lines in
`<bin>/calls.jsonl` (name, argv, cwd).
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

SHEBANG = f"#!{sys.executable or '/usr/bin/python3'}\n"
TMUXFMT_SRC = (Path(__file__).parent / "tmuxfmt.py").read_text()

WRAPPER = SHEBANG + r'''
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
name = os.path.basename(sys.argv[0])
real = open(os.path.join(here, "real-" + name)).read().strip()
argv = sys.argv[1:]
with open(os.path.join(here, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"name": name, "argv": argv, "cwd": os.getcwd(), "t": time.time(), "tmux": os.environ.get("TMUX")}) + "\n")
os.execv(real, [real] + argv)
'''

# A stateful fake tmux. State: <bin>/tmux-state.json. No server unless "server" is true.
FAKE_TMUX = SHEBANG + TMUXFMT_SRC.replace("expand(", "tmuxfmt_expand(") + r'''
import json, os, re, sys, time
here = os.path.dirname(os.path.abspath(__file__))
SP = os.path.join(here, "tmux-state.json")
argv = sys.argv[1:]
if not os.environ.get("FAKE_TMUX_SEGMENT"):
    with open(os.path.join(here, "calls.jsonl"), "a") as fh:
        rec = {"name": "tmux", "argv": argv, "cwd": os.getcwd(), "t": time.time()}
        # R-FAKE-SCRIPT: aibox sends the reset and load steps as one `source-file <temp file>`; the file is removed after
        # the call, so the fake keeps its lines for the journeys that check the order of the steps (TW-196, TW-201).
        if "source-file" in argv and argv.index("source-file") + 1 < len(argv):
            try:
                rec["script"] = open(argv[argv.index("source-file") + 1]).read().splitlines()
            except OSError:
                pass
        fh.write(json.dumps(rec) + "\n")
    # R-FAKE-SEMICOLON: a real tmux client splits its arguments into commands (cmd_parse_from_arguments): an argument that ends in ";"
    # ends the command (what stands before the ";" is still an argument), and `\;` at the end is a literal ";" of the argument.
    if any(a.endswith(";") for a in argv):
        k = 0
        while k < len(argv) and argv[k].startswith("-") and argv[k] != "-V":
            k += 2 if argv[k] in ("-S", "-f", "-L", "-c", "-T") else 1
        glob, rest, segs, cur = argv[:k], argv[k:], [], []
        for a in rest:
            if a.endswith(";"):
                a = a[:-1]
                if a.endswith("\\"):
                    cur.append(a[:-1] + ";")
                    continue
                if a:
                    cur.append(a)
                segs.append(cur); cur = []
            else:
                cur.append(a)
        segs.append(cur)
        # One forked child per command instead of one new interpreter: a real tmux runs the whole list in one call, and ten
        # interpreter starts can pass the time limit of a tmux call of the product (5 s) on a loaded machine.
        rc = 0
        for seg in segs:
            if not seg:
                continue
            pid = os.fork()
            if pid == 0:
                os.environ["FAKE_TMUX_SEGMENT"] = "1"
                argv = [*glob, *seg]
                break
            rc = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            if rc:
                sys.exit(rc)
        else:
            sys.exit(rc)
try:
    S = json.load(open(SP))
except (OSError, ValueError):
    S = {}
S.setdefault("server", False); S.setdefault("global", {}); S.setdefault("windows", {}); S.setdefault("panes", {})
S.setdefault("clients", []); S.setdefault("hooks", {}); S.setdefault("sessions", {}); S.setdefault("refreshed", [])
if S.get("sleep"): time.sleep(float(S["sleep"]))
def save():
    tmp = SP + ".tmp"; json.dump(S, open(tmp, "w")); os.replace(tmp, SP)
# global flags
i = 0
sock = None
while i < len(argv) and argv[i].startswith("-") and argv[i] not in ("-V",):
    if argv[i] in ("-S", "-f", "-L", "-c", "-T"):
        if argv[i] == "-S": sock = argv[i + 1]
        i += 2
    else:
        i += 1
if i < len(argv) and argv[i] == "-V" or "-V" in argv[:1]:
    print("tmux " + S.get("version", "3.5a")); sys.exit(0)
if i >= len(argv):
    sys.exit(0)
cmd, args = argv[i], argv[i + 1:]
def die(msg, rc=1):
    sys.stderr.write(msg + "\n"); sys.exit(rc)
def noserver():
    die("no server running on " + (sock or "default"))
def parse(args, valued):
    flags, rest, k = {}, [], 0
    while k < len(args):
        a = args[k]
        if a == "--": rest += args[k + 1:]; break
        if a.startswith("-") and len(a) > 1 and not a[1:].isdigit():
            j = 1
            while j < len(a):
                f = a[j]
                if f in valued:
                    v = a[j + 1:] or (args[k + 1] if k + 1 < len(args) else "")
                    if not a[j + 1:]: k += 1
                    flags[f] = v; break
                flags[f] = True; j += 1
        else:
            rest.append(a)
        k += 1
    return flags, rest
def target_pane(t):
    if t and t.startswith("%") and t in S["panes"]: return t
    cur = os.environ.get("TMUX_PANE")
    if not t and cur in S["panes"]: return cur
    if t and t in S["windows"]:
        for pid, p in S["panes"].items():
            if p["window"] == t: return pid
    if S["panes"] and not t: return sorted(S["panes"])[0]
    return None
def target_window(t):
    if t and t.startswith("@"): return t if t in S["windows"] else None
    p = target_pane(t)
    return S["panes"][p]["window"] if p else None
def lookup(name, pane):
    if pane:
        p = S["panes"].get(pane, {})
        if name in p.get("opts", {}): return p["opts"][name]
        w = S["windows"].get(p.get("window"), {})
        if name in w.get("opts", {}): return w["opts"][name]
    return S["global"].get(name)
def vars_of(pane):
    p = S["panes"].get(pane or "", {}); w = S["windows"].get(p.get("window", ""), {})
    simple = {"pane_id": pane or "", "window_id": p.get("window", ""), "session_name": S.get("session", "aibox"),
              "window_name": w.get("name", ""), "pane_current_path": p.get("path", ""), "pane_path": p.get("path", ""),
              "window_index": str(w.get("index", 1)), "pane_index": str(p.get("index", 1)),
              "pane_current_command": p.get("command", "bash"), "pane_pid": str(p.get("pid", ""))}
    def ctx(k):
        if k in simple: return simple[k]
        if k.startswith("@"): return lookup(k, pane) or ""
        return S["global"].get(k, "")
    return ctx
def reject_match(marker, text):
    import re as _re
    return bool(_re.search(marker[3:], text)) if marker.startswith("re:") else marker in text
def expand_fmt(fmt, pane):
    return tmuxfmt_expand(fmt, vars_of(pane))
if sock and "/aibox-validate-" in sock:
    # The private validation server of TW-195 is another server: it neither starts nor stops the one of the session.
    if cmd == "source-file":
        flags, rest = parse(args, "t")
        if S.get("reject_source") and rest and reject_match(S["reject_source"], open(rest[0]).read()):
            die("%s:1: unknown command: bogus" % rest[0])
    sys.exit(0)
if cmd in ("start-server", "kill-server") :
    S["server"] = cmd == "start-server"; save(); sys.exit(0)
if cmd == "has-session":
    if not S["server"]: noserver()
    flags, rest = parse(args, "t")
    sys.exit(0 if (flags.get("t") in S["sessions"] or (not S["sessions"] and S.get("session") == flags.get("t"))) else 1)
if cmd in ("list-sessions", "ls"):
    if not S["server"]: noserver()
    flags, rest = parse(args, "F")  # R-FAKE-LS: with -F tmux prints the format, not the default summary line
    if flags.get("F"):
        print(expand_fmt(flags["F"], None)); sys.exit(0)
    print(S.get("session", "aibox") + ": 1 windows"); sys.exit(0)
if cmd in ("show-options", "show-option", "show", "show-window-options", "showw", "show-hooks"):
    if not S["server"]: noserver()
    flags, rest = parse(args, "t")
    scope = "global"
    pane = target_pane(flags.get("t"))
    if flags.get("p"): src = S["panes"].get(pane or "", {}).get("opts", {})
    elif flags.get("w") or cmd.startswith("showw") or cmd == "show-window-options": src = S["windows"].get(target_window(flags.get("t")) or "", {}).get("opts", {})
    else: src = S["global"]
    if cmd == "show-hooks": src = S["hooks"]
    if rest:
        v = src.get(rest[0])
        if v is None:
            sys.exit(0 if flags.get("q") else 1)
        print(v if flags.get("v") else rest[0] + " " + json.dumps(v)); sys.exit(0)
    for k in sorted(src): print(k + " " + json.dumps(src[k]))
    sys.exit(0)
if cmd in ("set-option", "set", "set-window-option", "setw", "set-hook"):
    if not S["server"]: noserver()
    flags, rest = parse(args, "t")
    if not rest: die("usage")
    name, val = rest[0], (rest[1] if len(rest) > 1 else "")
    if cmd == "set-hook" or name.startswith("pane-died"):
        dst = S["hooks"]
    elif flags.get("p"):
        pane = target_pane(flags.get("t")); dst = S["panes"].setdefault(pane or "%0", {}).setdefault("opts", {})
    elif flags.get("w") or cmd in ("setw", "set-window-option"):
        w = target_window(flags.get("t")); dst = S["windows"].setdefault(w or "@0", {}).setdefault("opts", {})
    else:
        dst = S["global"]
    if flags.get("u"): dst.pop(name, None)
    elif flags.get("a"): dst[name] = dst.get(name, "") + val
    else: dst[name] = val
    save(); sys.exit(0)
if cmd == "if-shell":
    # `if-shell -F -t TARGET COND THEN [ELSE]`: the condition is a format; the branch is a tmux command string (R-FAKE-IFSHELL).
    if not S["server"]: noserver()
    flags, rest = parse(args, "t")
    if not flags.get("F") or len(rest) < 2: die("usage: if-shell -F")
    truthy = expand_fmt(rest[0], target_pane(flags.get("t"))) not in ("", "0")
    branch = rest[1] if truthy else (rest[2] if len(rest) > 2 else "")
    import shlex, subprocess
    toks = shlex.split(branch.replace(";", " ; "))
    segs, cur = [], []
    for tk in toks:
        if tk == ";": segs.append(cur); cur = []
        else: cur.append(tk)
    segs.append(cur)
    for seg in segs:
        if seg:
            r = subprocess.run([sys.argv[0], *(["-S", sock] if sock else []), *seg], env=dict(os.environ, FAKE_TMUX_SEGMENT="1"))
            if r.returncode: sys.exit(r.returncode)
    sys.exit(0)
if cmd == "display-message":
    if not S["server"]: noserver()
    flags, rest = parse(args, "tFc")
    pane = target_pane(flags.get("t"))
    print(expand_fmt(rest[0] if rest else "", pane)); sys.exit(0)
if cmd in ("list-panes", "list-windows", "list-clients"):
    if not S["server"]: noserver()
    flags, rest = parse(args, "tF")
    fmt = flags.get("F", "#{pane_id}")
    if cmd == "list-clients":
        for c in S["clients"]: print(fmt.replace("#{client_tty}", c["tty"]).replace("#{session_name}", c.get("session", "aibox")))
    elif cmd == "list-windows":
        for w in sorted(S["windows"]): print(fmt.replace("#{window_id}", w).replace("#{window_name}", S["windows"][w].get("name", "")))
    else:
        for pid in sorted(S["panes"]):
            p = S["panes"][pid]
            t = flags.get("t")
            if t and t.startswith("@") and p["window"] != t: continue
            print(expand_fmt(fmt, pid))
    sys.exit(0)
if cmd == "refresh-client":
    flags, rest = parse(args, "tCSA")
    S["refreshed"].append(flags.get("t", "")); save(); sys.exit(0)
if cmd == "source-file":
    if not S["server"]: noserver()
    flags, rest = parse(args, "t")
    if S.get("reject_source") and rest and reject_match(S["reject_source"], open(rest[0]).read()):
        die("%s:1: unknown command: bogus" % rest[0])
    sys.exit(0)
# everything else (new-session, attach, bind-key, ...) is recorded only
sys.exit(0)
'''

FAKE_DEVCONTAINER = SHEBANG + r'''
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"name": "devcontainer", "argv": sys.argv[1:], "cwd": os.getcwd(), "t": time.time()}) + "\n")
sys.exit(0)
'''

FAKE_HARNESS = SHEBANG + r'''
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
name = os.path.basename(sys.argv[0])
with open(os.path.join(here, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"name": name, "argv": sys.argv[1:], "cwd": os.getcwd(), "t": time.time()}) + "\n")
try:
    rc = int(open(os.path.join(here, "exit-" + name)).read().strip())
except (OSError, ValueError):
    rc = 0
sys.exit(rc)
'''


def install(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def calls(bin_dir: Path, name: str | None = None) -> list[dict]:
    p = bin_dir / "calls.jsonl"
    out = []
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                if name is None or rec["name"] == name:
                    out.append(rec)
    return out


class FakeTmux:
    """Test-side access to the fake tmux state file."""

    def __init__(self, bin_dir: Path):
        self.bin_dir = Path(bin_dir)
        self.state_path = self.bin_dir / "tmux-state.json"

    def load(self) -> dict:
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {}

    def save(self, state: dict) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        os.replace(tmp, self.state_path)

    def start_server(self, *, session="aibox", panes=("%1",), clients=(), path="/tmp", global_options=None,
                     windows=None, pane_paths=None) -> None:
        st = self.load()
        st["server"] = True
        st["session"] = session
        st["sessions"] = {session: True}
        st["global"] = dict(global_options or {})
        st["windows"] = windows or {"@1": {"name": "work", "index": 1, "opts": {}}}
        st["panes"] = {p: {"window": "@1", "index": i + 1, "path": (pane_paths or {}).get(p, path), "opts": {},
                           "command": "sleep", "pid": 1000 + i} for i, p in enumerate(panes)}
        st["clients"] = [{"tty": t, "session": session} for t in clients]
        st["hooks"] = {}
        self.save(st)

    def stop_server(self) -> None:
        st = self.load()
        st["server"] = False
        self.save(st)

    def window_opts(self, w="@1") -> dict:
        return dict(self.load().get("windows", {}).get(w, {}).get("opts", {}))

    def pane_opts(self, p="%1") -> dict:
        return dict(self.load().get("panes", {}).get(p, {}).get("opts", {}))

    def global_opts(self) -> dict:
        return dict(self.load().get("global", {}))

    def hooks(self) -> dict:
        return dict(self.load().get("hooks", {}))
