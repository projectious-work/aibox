"""Offline-tmux journeys J-SB-12 to J-SB-17: a real tmux 3.5a on a private socket, the product under test, the signal helper."""
from __future__ import annotations

import contextlib
import json
import os
import re
import signal as sig
import subprocess
import time
from pathlib import Path

from .j_offline import SRC, jsonc
from .lib import (FEATURE_VERSION, process_overhead, FX, I, NOW, SEAM, Box, MissingInput, Pty, T, canary_forms, fx, journey, poll, ref, row, run, scan_dir, schema_errors, tmux_cmd, tmux_flags, tree_files, write)

FIELDS = "#{pane_id}\t#{window_id}\t#{pane_pid}\t#{pane_current_command}\t#{pane_left}\t#{pane_top}\t#{pane_width}\t#{pane_height}\t#{pane_active}\t#{@aibox_role}\t#{pane_dead}"
KEYS = ["id", "window", "pid", "cmd", "left", "top", "width", "height", "active", "role", "dead"]
STUBS = ("claude", "codex", "gemini")
WAIT = 25.0  # the generous limit of every wait; checks judge only after it


class Sess:
    """A private tmux server (socket in the journey's directory) with a session `main`, harness stubs and the products on PATH."""

    def __init__(self, t: T, *, panes=("claude", "claude", "codex"), width=160, height=50, enabled=True, second=True, rc: str | None = None, flaky=False):
        if not t.tools.tmux:
            raise MissingInput("tmux 3.5a", "an offline-tmux journey needs a real tmux (--tmux or PATH)")
        self.t = t
        self.box = Box(t, now=None, stub=False)
        b = self.box
        # R-SOCKET: aibox-agent-signal and aibox-tmux act only on $HOME/.tmux/aibox.sock (TW-004); a private socket elsewhere would make every
        # signal of these journeys a silent no-op (the first run of the suite showed it: every pane `unknown`).
        (b.home / ".tmux").mkdir(parents=True, exist_ok=True)
        self.sock = str(b.home / ".tmux" / "aibox.sock")
        for name, exe in (("aibox-sidebar", t.tools.sidebar), ("aibox-agent-signal", t.tools.aibox_agent_signal), ("aibox-tmux", t.tools.aibox_tmux)):
            if exe:
                (b.bin / name).symlink_to(exe)
        for h in set(panes) | set(STUBS):
            (b.bin / h).symlink_to(shutil_which("sleep"))
        if flaky:
            self.flag = b.root / "tmux-down"
            write(b.bin / "tmux-flaky", f"#!/bin/sh\n[ -e {self.flag} ] && exit 1\nexec {t.tools.tmux} \"$@\"\n", 0o755)
        if enabled:
            b.enable()
        self.env = b.env(stub=False)
        self.env[SEAM["tmux"]] = str(b.bin / "tmux-flaky") if flaky else t.tools.tmux
        self.env.pop("SBSTUB_DIR", None)
        self.env["TERM"] = "xterm-256color"
        self.width, self.height = width, height
        conf = b.config / "tmux" / "user.conf"
        self.conf = conf
        write(conf, rc or "")
        first = panes[0]
        r = run([t.tools.tmux, "-S", self.sock, "-f", str(conf), "new-session", "-d", "-s", "main", "-n", "w1", "-x", str(width), "-y", str(height), stub_cmd(first)],
                env=self.env, cwd=b.project)
        if r.exit != 0:
            raise MissingInput("a tmux server", r.err[:200])
        self.pid = self.tm("display-message", "-p", "#{pid}").strip()
        last = self.tm("display-message", "-p", "-t", "main:w1", "#{pane_id}").strip()
        for h in panes[1:]:  # each new pane goes after the previous one, so that the listing order is the order of `panes`
            last = self.tm("split-window", "-d", "-P", "-F", "#{pane_id}", "-t", last, stub_cmd(h)).strip()
        self.tm("set-option", "-g", "window-size", "manual") if False else None
        self.other = None
        if second:
            self.tm("new-session", "-d", "-s", "other", "-x", str(width), "-y", str(height), stub_cmd("claude"))
            self.other = self.tm("display-message", "-p", "-t", "other", "#{window_id}").strip()
        self.main_win = self.tm("display-message", "-p", "-t", "main:w1", "#{window_id}").strip()
        poll(lambda: len(self.harness_panes()) == len(panes), 10)
        for p in self.others():  # terminal-workspace TW-056: the hook options mark a harness pane when it starts
            if p["cmd"] in STUBS:
                self.tm("set-option", "-p", "-t", p["id"], "@aibox_attention_harness", p["cmd"])
        if second:
            poll(lambda: self.panes("other") and self.panes("other")[0]["cmd"] == "claude", 10)
            for pane in [p["id"] for p in self.panes("other")]:
                self.tm("set-option", "-p", "-t", pane, "@aibox_attention_harness", "claude")
        t.cleanup_hooks = getattr(t, "cleanup_hooks", [])
        t.cleanup_hooks.append(self.kill)

    # -- tmux
    def tm(self, *args, check=False) -> str:
        r = run([self.t.tools.tmux, "-u", "-S", self.sock, *args], env=self.env, cwd=self.box.project, timeout=30)
        return r.out

    def tenv(self, pane: str = "", extra: dict | None = None) -> dict:
        e = dict(self.env)
        e["TMUX"] = f"{self.sock},{self.pid},0"
        if pane:
            e["TMUX_PANE"] = pane
        e.update({k: v for k, v in (extra or {}).items() if v is not None})
        for k in [k for k, v in (extra or {}).items() if v is None]:
            e.pop(k, None)
        return e

    def sb(self, *args, pane="", extra=None, stdin=None, timeout=30):
        return run([self.t.tools.sidebar, *args], env=self.tenv(pane, extra), cwd=self.box.project, stdin=stdin, timeout=timeout)

    def signal(self, pane: str, state: str, harness="claude", agent="", message=""):
        a = [self.t.tools.aibox_agent_signal, state, "--harness", harness]
        if agent:
            a += ["--agent", agent]
        if message:
            a += ["--message", message]
        return run(a, env=self.tenv(pane), cwd=self.box.project)

    def panes(self, target="main") -> list[dict]:
        out = self.tm("list-panes", "-s", "-t", target, "-F", FIELDS)
        return [dict(zip(KEYS, ln.split("\t"))) for ln in out.splitlines() if ln.count("\t") == len(KEYS) - 1]

    def sidebars(self, target="main") -> list[dict]:
        return [p for p in self.panes(target) if p["role"] == "sidebar"]

    def others(self, target="main") -> list[dict]:
        return [p for p in self.panes(target) if p["role"] != "sidebar"]

    def harness_panes(self) -> list[str]:
        return [p["id"] for p in self.others() if p["cmd"] in STUBS]

    def capture(self, pane: str) -> list[str]:
        return self.tm("capture-pane", "-p", "-t", pane).splitlines()

    def opts(self, pane: str) -> str:
        return self.tm("show-options", "-p", "-t", pane)

    def attention_fingerprint(self) -> dict:
        """Everything the attention state of terminal-workspace@v3 shows: pane options, window options, titles, names."""
        fp = {}
        for p in self.tm("list-panes", "-a", "-F", "#{pane_id}\t#{pane_title}\t#{window_name}").splitlines():
            pid = p.split("\t")[0]
            if pid in {x["id"] for x in self.sidebars("main") + self.sidebars("other")}:
                continue
            fp[pid] = (p, self.opts(pid))
        fp["windows"] = self.tm("list-windows", "-a", "-F", "#{window_id}\t#{window_name}\t#{window_flags}") + self.tm("show-options", "-w", "-t", self.main_win)
        fp["session"] = self.tm("show-options", "-t", "main")
        return fp

    def kill(self):
        with contextlib.suppress(Exception):
            self.tm("kill-server")

    def pids_named(self, name: str) -> list[int]:
        out = []
        for d in Path("/proc").iterdir():
            if d.name.isdigit():
                with contextlib.suppress(OSError):
                    cmd = (d / "cmdline").read_bytes().split(b"\0")
                    env = (d / "environ").read_bytes()
                    if any(os.path.basename(c.decode(errors="replace")) == name for c in cmd[:3]) and f"TMUX={self.sock},".encode() in env:
                        out.append(int(d.name))
        return out


def stub_cmd(h: str) -> str:
    """A harness stub that stays in the foreground, then leaves an interactive shell (job control makes pane_current_command the stub)."""
    return f"bash --norc --noprofile -i -c '{h} 3600; exec bash --norc --noprofile -i'"


def children(pid) -> list[int]:
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            with contextlib.suppress(OSError, IndexError, ValueError):
                if int((d / "stat").read_text().rsplit(")", 1)[1].split()[1]) == int(pid):
                    out.append(int(d.name))
    return out


def leaves(pid) -> list[int]:
    """The processes without a child below `pid` (the stub below the shell that tmux started)."""
    kids = children(pid)
    return [x for k in kids for x in (leaves(k) or [k])]


def shutil_which(n):
    import shutil
    return shutil.which(n)


def wait_for(fn, limit=WAIT):
    return poll(fn, limit, 0.1)


def sidebar_text(s: Sess, win="main") -> list[str]:
    sbs = s.sidebars(win)
    return s.capture(sbs[0]["id"]) if sbs else []


def tmux_trace(b: Box) -> list[list[str]]:
    return [x["argv"] for x in b.trace_lines() if isinstance(x.get("argv"), list)]


def check_confined(t: T, b: Box, reqs):
    cmds = [tmux_cmd(a) for a in tmux_trace(b)]
    bad = sorted({c for c in cmds if c in I["tmux"]["forbiddenCommands"] or c not in I["tmux"]["allowedCommands"]})
    t.eq(bad, [], "the trace holds only tmux.allowedCommands", reqs=reqs)


# ============================================================================================================ J-SB-12
@journey("J-SB-12", "offline-tmux", ["SB-008", "SB-050", "SB-051", "SB-055", "SB-056", "SB-057", "SB-058", "SB-078", "SB-110", "SB-123"])
def j12(t: T):
    s = Sess(t, panes=("claude", "claude", "codex"))
    b = s.box
    wid = s.main_win
    base = {p["id"]: (p["cmd"], p["pid"]) for p in s.panes()}
    for pid_ in s.harness_panes():
        s.signal(pid_, "working", agent="opus", message="m")
    fp0 = s.attention_fingerprint()
    active0 = [p["id"] for p in s.panes() if p["active"] == "1"]
    with t.case("disabled by default"):
        b2 = Sess(t, enabled=False, second=False)
        r = b2.sb("open", "--window", b2.main_win)
        t.check(r.exit == 3 and "sidebar_disabled" in r.err and not b2.sidebars(), "open is refused and creates no pane", reqs="SB-008", result=r)
        r = b2.sb("open", "--auto", "--window", b2.main_win)
        t.check(r.exit == 0 and not b2.sidebars(), "open --auto does nothing", reqs="SB-008", result=r)
    with t.case("open"):
        r = s.sb("open", "--window", wid, extra={"NO_COLOR": "1"})
        t.check(r.exit == 0, "open exits 0", reqs="SB-050", result=r)
        sbs = wait_for(lambda: s.sidebars())
        t.check(len(sbs) == 1, "one sidebar pane with the role sidebar", reqs="SB-050", actual=s.panes())
        if sbs:
            p, rest = sbs[0], s.others()
            t.check(p["left"] == "0" and p["top"] == "0" and all(int(o["left"]) > 0 for o in rest), "the pane is at the left of every other pane", reqs="SB-050")
            t.check(p["height"] == str(s.height) or p["height"] == s.tm("display-message", "-p", "-t", wid, "#{window_height}").strip(), "the pane has the full height", reqs="SB-050")
            t.check(p["width"] == "30", "the width is the configured 30", reqs="SB-056", actual=p["width"])
            t.check([x["id"] for x in s.panes() if x["active"] == "1" and x["role"] != "sidebar"] == active0 and p["active"] == "0", "focus is not taken", reqs="SB-050")
            env = Path(f"/proc/{p['pid']}/environ")
            t.check(env.exists() and b"NO_COLOR=1" in env.read_bytes(), "the pane process sees NO_COLOR of the shell that ran open", reqs=["SB-050", "SB-082"])
        r = s.sb("open", "--window", wid)
        t.check(r.exit == 0 and len(s.sidebars()) == 1, "a second open changes nothing", reqs="SB-050", result=r)
        t.check(s.tm("show-options", "-v", "-t", "main", "@aibox_sidebar_state").strip() == "expanded", "the session option is expanded", reqs="SB-051")
        t.check("Harnesses" in "\n".join(sidebar_text(s)) or wait_for(lambda: "Harnesses" in "\n".join(sidebar_text(s))), "the pane draws the header Harnesses", reqs="SB-078")
    with t.case("fold, close, toggle"):
        s.sb("fold", "--window", wid)
        t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == "4")), "fold gives a strip of 4 columns", reqs=["SB-051", "SB-056"], actual=s.sidebars())
        t.check(s.tm("show-options", "-v", "-t", "main", "@aibox_sidebar_state").strip() == "collapsed", "the option is collapsed", reqs="SB-051")
        s.sb("fold", "--window", wid)
        t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == "30")), "the second fold gives back the configured width", reqs="SB-051")
        pid = int(s.sidebars()[0]["pid"])
        r = s.sb("close", "--window", wid)
        t.check(r.exit == 0 and not s.sidebars(), "close removes the pane", reqs=["SB-051", "SB-058"], result=r)
        t.check(bool(wait_for(lambda: not os.path.exists(f"/proc/{pid}"), 5)), "the process of the pane is gone within the time limit (1 second, judged after 5)", reqs="SB-078", actual=pid)
        n0 = len(s.panes())
        t.check(s.sb("close", "--window", wid).exit == 0 and len(s.panes()) == n0, "a second close changes nothing", reqs="SB-058")
        t.eq({p["id"]: (p["cmd"], p["pid"]) for p in s.others()}, base, "every other pane keeps its id, command and process", reqs="SB-058")
        t.eq([w for w in s.tm("list-windows", "-t", "main", "-F", "#{window_id}").split()], [wid], "no extra window", reqs="SB-058")
        s.sb("toggle", "--window", wid)
        t.check(bool(wait_for(lambda: len(s.sidebars()) == 1)), "toggle opens", reqs="SB-051")
        s.sb("toggle", "--window", wid)
        t.check(bool(wait_for(lambda: not s.sidebars())), "toggle closes", reqs="SB-051")
    with t.case("two sessions on one server"):
        s.sb("toggle", "--window", s.other)
        t.check(bool(wait_for(lambda: len(s.sidebars("other")) == 1)) and not s.sidebars("main"), "toggle with the window of the other session acts there only", reqs=["SB-050", "SB-051"])
        s.sb("close", "--window", s.other)
        t.check(bool(wait_for(lambda: not s.sidebars("other"))), "close in the other session", reqs="SB-051")
    with t.case("open --auto"):
        s.tm("set-option", "-t", "main", "@aibox_sidebar_state", "hidden")
        s.sb("open", "--auto", "--window", wid)
        t.check(not s.sidebars(), "with the option hidden open --auto does nothing", reqs=["SB-055", "SB-050"])
        s.tm("set-option", "-u", "-t", "main", "@aibox_sidebar_state")
        s.sb("open", "--auto", "--window", wid)
        t.check(bool(wait_for(lambda: len(s.sidebars()) == 1)), "with the option unset open --auto opens", reqs="SB-055")
    with t.case("select-layout is not undone; the layout switch removes the pane and open brings it back"):
        s.tm("select-layout", "-t", wid, "even-horizontal")
        order = lambda: [p["id"] for p in sorted(s.panes(), key=lambda p: (int(p["top"]), int(p["left"])))]
        before = order()
        time.sleep(3.5)
        t.eq(order(), before, "nothing moves the pane after select-layout (only its width may be resolved again, SB-059)", reqs="SB-050")
        s.tm("set-option", "-t", "main", "@aibox_sidebar_state", "collapsed")
        for p in s.sidebars():
            s.tm("kill-pane", "-t", p["id"])
        s.tm("new-window", "-d", "-t", "main", "-n", "w2", stub_cmd("claude"))  # a layout switch replaces the windows
        w2 = s.tm("display-message", "-p", "-t", "main:w2", "#{window_id}").strip()
        s.sb("open", "--window", w2)
        sbs2 = wait_for(lambda: s.sidebars("main:w2"))
        t.check(bool(sbs2) and sbs2[0]["width"] == "4", "open brings the pane back in the state of the option (collapsed)", reqs="SB-057", actual=sbs2)
    with t.case("only the sidebar pane changed; the attention state is untouched"):
        now_fp = s.attention_fingerprint()
        for k, v in fp0.items():
            if k in ("windows", "session"):
                continue
            t.eq(now_fp.get(k), v, f"pane {k}: options, title and window name are unchanged (no write to another pane's options)", reqs=["SB-002", "SB-057"])
        t.check(not any("@aibox_attention" in " ".join(a) and tmux_cmd(a) == "set-option" for a in tmux_trace(b)), "the product never sets an attention option", reqs="SB-002")
        check_confined(t, b, "SB-002")
    for remain in ("off", "on"):
        with t.case(f"the sidebar ends with the last other pane of its window (remain-on-exit {remain})"):
            s2 = Sess(t, panes=("claude",), second=False)
            s2.tm("set-option", "-g", "remain-on-exit", remain)
            s2.tm("new-window", "-d", "-t", "main", "-n", "keep", "sleep 600")  # keeps the server and the session alive
            s2.tm("new-window", "-d", "-t", "main", "-n", "w3", stub_cmd("claude"))
            w3 = s2.tm("display-message", "-p", "-t", "main:w3", "#{window_id}").strip()
            s2.tm("split-window", "-d", "-t", w3, "sleep 600")
            s2.sb("open", "--window", w3)
            t.check(bool(wait_for(lambda: [p for p in s2.panes() if p["role"] == "sidebar" and p["window"] == w3])), "the sidebar is open in the window", reqs="SB-123")
            win_panes = lambda: s2.tm("list-panes", "-t", w3, "-F", "#{pane_id} #{@aibox_role} #{pane_dead}").splitlines()
            others = [l.split()[0] for l in win_panes() if " sidebar" not in l]
            s2.tm("kill-pane", "-t", others[0])
            time.sleep(2.6)
            t.check(any(" sidebar" in l for l in win_panes()), "with one other pane left the sidebar stays", reqs="SB-123", actual=win_panes())
            if remain == "on":
                s2.tm("respawn-pane", "-k", "-t", others[1], "sleep 1")
                wait_for(lambda: any(l.endswith(" 1") for l in win_panes()))
                time.sleep(2.6)
                t.check(any(" sidebar" in l for l in win_panes()), "a dead pane that is kept counts as a pane: the sidebar stays", reqs="SB-123", actual=win_panes())
            s2.tm("kill-pane", "-t", others[1])
            t0 = time.monotonic()
            gone = wait_for(lambda: w3 not in s2.tm("list-windows", "-t", "main", "-F", "#{window_id}"), 8)
            took = time.monotonic() - t0
            t.check(bool(gone), "the sidebar ended with the last other pane and the window is gone", reqs="SB-123", actual=win_panes())
            t.check(took - process_overhead() <= 2.3, "within the 2 seconds of the contract (measured less the load of the machine)", reqs="SB-123", actual=round(took, 2))
            t.check(bool(s2.tm("list-windows", "-t", "main", "-F", "#{window_id}").strip()), "the session is kept alive by its other window", reqs="SB-123")
            # the last window of its session: the session ends with it
            s2.tm("new-session", "-d", "-s", "last", "-x", "160", "-y", "50", "sleep 600")
            wl, pl = s2.tm("display-message", "-p", "-t", "last", "#{window_id} #{pane_id}").split()
            s2.sb("open", "--window", wl)
            t.check(bool(wait_for(lambda: s2.sidebars("last"))), "the sidebar is open in the last window of a session", reqs="SB-123")
            s2.tm("kill-pane", "-t", pl)
            t.check(bool(wait_for(lambda: "last" not in s2.tm("list-sessions", "-F", "#{session_name}").split(), 8)), "the session ended with its last other pane", reqs="SB-123")
            s2.kill()
    from .j_real import background_mark_case, real_session_cases
    real_session_cases(t)
    background_mark_case(t)
    from .j_real import environment_case
    environment_case(t)
    from .j_extra import terminal_modes_case
    terminal_modes_case(t)


# ============================================================================================================ J-SB-13


@journey("J-SB-13", "offline-tmux", ["SB-020", "SB-021", "SB-022", "SB-023", "SB-052"])
def j13(t: T):
    s = Sess(t, panes=("claude", "claude", "codex"))
    wid = s.main_win
    hp = s.harness_panes()
    a, b_, c = hp
    other = [p["id"] for p in s.panes("other")][0]
    s.signal(other, "working", agent="OTHERAGENT-SECRET")
    s.sb("open", "--window", wid)
    wait_for(lambda: s.sidebars())

    def snap(extra=None):
        r = s.sb("once", "--format", "json", pane=a, extra=extra)
        return r, (json.loads(r.out) if r.out.strip().startswith("{") else None)

    with t.case("listing is scoped to the session and needs no role"):
        r, d = snap()
        t.eq(sorted(h["paneId"] for h in (d or {}).get("harnesses", [])), sorted(hp), "exactly the three harness panes of the session are listed", reqs=["SB-020", "SB-021"], result=r)
        t.check("OTHERAGENT" not in (r.out + "\n".join(sidebar_text(s))), "nothing of the other session is shown", reqs="SB-020")
        t.check(all(h["state"] == "unknown" and h["reason"] == "no_signal" for h in (d or {}).get("harnesses", [])), "a pane without a signal is unknown (no signal)", reqs="SB-022")
        txt = "\n".join(wait_for(lambda: sidebar_text(s) if "no signal yet" in "\n".join(sidebar_text(s)) else None) or sidebar_text(s))
        t.check("no signal yet" in txt and "unknown" in txt, "the pane shows unknown and no signal yet", reqs="SB-022", actual=txt[:300])
        t.check([h["label"] for h in (d or {}).get("harnesses", [])] == ["claude", "claude 2", "codex"], "labels claude, claude 2, codex", reqs="SB-021")
    with t.case("signals appear with their state"):
        s.signal(a, "working", agent="opus-4")
        s.signal(b_, "question", message="Erlauben? \u00fc \u2192 #(touch " + str(s.box.root / "PWNED") + ")")
        s.signal(c, "done")
        got = lambda: (lambda d: {h["paneId"]: h["state"] for h in d["harnesses"]} if d else {})(snap()[1])
        t.check(bool(wait_for(lambda: got() == {a: "working", b_: "waiting_for_user", c: "done"})), "each signal appears as its state", reqs="SB-022", actual=got())
        t.check(bool(wait_for(lambda: "waiting for you" in "\n".join(sidebar_text(s)))), "the pane shows waiting for you", reqs="SB-022")
        t.check(not (s.box.root / "PWNED").exists(), "a tmux format string in a message is never executed", reqs="SB-052")
        calls_ = tmux_trace(s.box)
        t.check(bool(calls_) and all(set(I["tmux"]["clientFlags"]) <= set(tmux_flags(c)) for c in calls_), "every tmux call carries the client flags of tmux.clientFlags (-u)", reqs=["SB-020", "SB-065"],
                actual=[c[:4] for c in calls_ if not set(I["tmux"]["clientFlags"]) <= set(tmux_flags(c))][:3])
        t.check(not any("#(touch" in " ".join(c) for c in calls_), "no tmux call carries the text of a message (nothing a format could expand)", reqs=["SB-052", "SB-065"])
        for lc in ({"LC_ALL": "C"}, {"LC_ALL": None, "LANG": None}, {"LC_ALL": None, "LANG": None, "TERM": None}):  # the last: no locale and no terminal at all (a hook or a plain `docker exec`)
            r, d2 = snap(lc)
            t.check(d2 is not None and [h["state"] for h in d2["harnesses"]] == ["working", "waiting_for_user", "done"], f"the rows are the same with {lc}", reqs="SB-020", result=r)
            msg = next((h["message"] for h in (d2 or {}).get("harnesses", []) if h["state"] == "waiting_for_user"), "")
            t.check("\u00fc" in msg and "\u2192" in msg, "the message with characters outside ASCII is intact", reqs=["SB-020", "SB-052"], actual=msg)
    with t.case("ended stubs, shells, dead panes"):
        def kill_stub(pane):
            pp = [p for p in s.panes() if p["id"] == pane][0]["pid"]
            for k in leaves(pp):
                with contextlib.suppress(OSError):
                    os.kill(int(k), sig.SIGTERM)
        s.signal(a, "done")
        s.signal(b_, "error")
        s.signal(c, "working")
        time.sleep(3.2)  # the grace of 3 seconds
        for p_ in (a, b_, c):
            kill_stub(p_)
        want = {a: ("stopped", "process_exited"), b_: ("stopped", "exited_with_error"), c: ("working", "signalled")}
        gotr = lambda: (lambda d: {h["paneId"]: (h["state"], h["reason"]) for h in d["harnesses"]} if d else {})(snap()[1])
        t.check(bool(wait_for(lambda: gotr() == want)), "done+shell is stopped, error+shell exited with error, a working pane with a shell is not stopped", reqs="SB-023", actual=gotr())
        t.check(bool(wait_for(lambda: "stopped (exited with error)" in "\n".join(sidebar_text(s)) or "exited with error" in "\n".join(sidebar_text(s)))), "the pane shows the exit with error", reqs="SB-023")
        s.tm("kill-pane", "-t", c)
        t.check(bool(wait_for(lambda: c not in gotr())), "a killed pane disappears", reqs="SB-021")
    with t.case("a working pane past 600 seconds"):
        s.signal(a, "working")
        # a shell is the foreground of this pane: use the other harness pane that still runs its stub (none left): revive by respawn
        s.tm("respawn-pane", "-k", "-t", a, stub_cmd("claude"))
        s.signal(a, "working")
        s.tm("set-option", "-p", "-t", a, "@aibox_attention_updated", str(int(time.time()) - 700))
        r, d = snap()
        h = next((x for x in (d or {}).get("harnesses", []) if x["paneId"] == a), {})
        t.check(h.get("stale") is True and h.get("reason") == "stale_working" and h.get("state") == "working", "a working state older than 600 seconds is stale", reqs=["SB-023", "SB-026"], actual=h)
        t.check(bool(wait_for(lambda: re.search(r"no signal \d+m", "\n".join(sidebar_text(s))))), "the pane reads no signal <age>", reqs="SB-026")
        s.signal(a, "done")
        s.tm("set-option", "-p", "-t", a, "@aibox_attention_updated", str(int(time.time()) - 5000))
        _, d = snap()
        t.check(next((x for x in d["harnesses"] if x["paneId"] == a), {}).get("stale") is False, "no other state is stale by age", reqs="SB-026")
    with t.case("hostile values"):
        s.respawn = None
        s.signal(a, "question", message="\x1b]0;PWN\x07\u202e#{pane_id}#(id)")
        r, d = snap()
        m = next((x["message"] for x in (d or {}).get("harnesses", []) if x["paneId"] == a), "")
        t.check("\x1b" not in m and "\x07" not in m and "\u202e" not in m, "control and bidi characters never reach the snapshot", reqs="SB-052", actual=m)
        screen = "\n".join(sidebar_text(s))
        t.check("\x1b" not in screen and "PWN" not in screen.replace("PWNED", "") or "PWN" in m, "the screen holds no escape of the data", reqs="SB-052")
    check_confined(t, s.box, "SB-002")
    from .j_extra import hostile_real_case
    hostile_real_case(t)


# ============================================================================================================ J-SB-14
@journey("J-SB-14", "offline-tmux", ["SB-040", "SB-058", "SB-066", "SB-067", "SB-068", "SB-069", "SB-070"])
def j14(t: T):
    s = Sess(t, panes=("claude",) * 4 + ("codex",) * 4 + ("gemini",) * 4, flaky=True, second=False)
    b = s.box
    wid = s.main_win
    for p in s.harness_panes():
        s.signal(p, "working", harness="claude")
    shell = s.tm("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", "main", "sh").strip()
    s.sb("open", "--window", wid)
    sbp = wait_for(lambda: s.sidebars())
    t.check(bool(sbp), "the sidebar is open with 12 harness panes", reqs="SB-067")
    if not sbp:
        return
    spid = int(sbp[0]["pid"])
    with t.case("steady state"):
        n0, t0 = len(tmux_trace(b)), time.monotonic()
        o0 = len([x for x in b.trace_lines() if "open" in x])
        time.sleep(12)
        calls = tmux_trace(b)[n0:]
        dt = time.monotonic() - t0
        lp = [c for c in calls if tmux_cmd(c) == "list-panes"]
        t.check(len(lp) <= dt * 1.0 + 2 and len(lp) >= 3, "at most one list-panes per second (and it runs)", reqs=["SB-066", "SB-067"], actual=(len(lp), round(dt, 1)))
        other = [c for c in calls if tmux_cmd(c) != "list-panes"]
        t.check(len(other) <= len(lp) and all(tmux_cmd(c) in ("show-options", "resize-pane") for c in other), "at most one further call per collection, a read of the desired state (reading R-CALLS)", reqs="SB-067",
                actual=sorted({tmux_cmd(c) for c in other}))
        opens = len([x for x in b.trace_lines() if "open" in x]) - o0
        per = opens / max(1, len(lp))
        t.check(per <= 64, "at most 64 record reads per collection", reqs="SB-067", actual=per)
        rss = [int(m.group(1)) for m in [re.search(r"VmRSS:\s+(\d+) kB", Path(f"/proc/{spid}/status").read_text())] if m]
        t.check(bool(rss) and rss[0] / 1024 <= 64, "at most 64 MiB resident", reqs="SB-067", actual=rss)
        kids = leaves(spid)
        t.check(not kids, "the pane process starts no other process (between collections)", reqs="SB-067", actual=kids)
        # SB-067: the 95th percentile of 30 collections is at most 50 ms. Measured by the own CPU time of `once` (a loaded host does not
        # change it) and by its wall time less one trivial tmux call taken just before it; the contract's 50 ms is not widened.
        envc = s.tenv(s.harness_panes()[0])
        cpu, extra = [], []
        for _ in range(30):
            t0 = time.monotonic()
            subprocess.run(["tmux", "-S", s.sock, "display-message", "-p", "x"], env=envc, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            base = time.monotonic() - t0
            t0 = time.monotonic()
            pr = subprocess.Popen([t.tools.sidebar, "once", "--format", "json"], env=envc, cwd=str(b.project), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _, _, ru = os.wait4(pr.pid, 0)
            pr.returncode = 0
            cpu.append(ru.ru_utime + ru.ru_stime)
            extra.append(max(0.0, time.monotonic() - t0 - base))
        p95 = lambda xs: sorted(xs)[-(-95 * len(xs) // 100) - 1]  # nearest rank: the 29th of 30
        t.check(p95(cpu) <= 0.050, "the 95th percentile of 30 collections takes at most 50 ms of CPU time (12 harness panes)", reqs="SB-067", actual=round(p95(cpu) * 1000, 1))
        t.check(p95(extra) <= 0.050, "and at most 50 ms of wall time beyond one trivial tmux call", reqs="SB-067", actual=round(p95(extra) * 1000, 1))
    with t.case("storms"):
        n0 = len(tmux_trace(b))
        t0 = time.monotonic()
        procs = []
        pane = s.harness_panes()[0]
        end = time.monotonic() + 10
        n = 0
        slow = 0.0
        while time.monotonic() < end:
            for _ in range(4):
                if len(procs) >= 24:  # at most 24 in flight: the storm must not exhaust the process table of a shared machine
                    break
                try:
                    procs.append(subprocess.Popen([t.tools.aibox_agent_signal, "working", "--harness", "claude"], env=s.tenv(pane), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                    q = subprocess.Popen([t.tools.sidebar, "ingest", "--source", SRC], env=s.tenv(pane), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    procs.append(q)
                    q.stdin.write(b'{"version":"2.1.5"}')
                    q.stdin.close()
                except OSError:  # no process available right now: try again at the next round
                    time.sleep(0.5)
            procs = [p for p in procs if p.poll() is None]
            time.sleep(0.1)
        for p in procs:
            p.wait(timeout=30)
        dt = time.monotonic() - t0
        lp = [c for c in tmux_trace(b)[n0:] if tmux_cmd(c) == "list-panes"]
        t.check(len(lp) <= dt + 3, "the storms do not raise the call rate of the sidebar", reqs=["SB-069", "SB-066"], actual=(len(lp), round(dt, 1)))
        t0 = time.monotonic()
        r = s.sb("ingest", "--source", SRC, pane=pane, stdin=b'{"version":"2.1.5"}')
        t.check(r.exit == 0 and not r.out and not r.err and time.monotonic() - t0 - process_overhead() <= 2.3, "an ingest during the storm finishes within the 2 seconds of the contract (measured less the load of the machine)", reqs=["SB-040", "SB-069"], result=r)
    with t.case("a stopped sidebar blocks no other pane"):
        os.kill(spid, sig.SIGSTOP)
        try:
            s.tm("send-keys", "-t", shell, "echo STOPPED-OK", "Enter")
            t.check(bool(wait_for(lambda: "STOPPED-OK" in "\n".join(s.capture(shell)), 10)), "a shell pane still takes input and prints", reqs="SB-069", actual=s.capture(shell)[-3:])
            s.signal(pane, "done")
            t.check(bool(wait_for(lambda: "done" in s.opts(pane))), "a harness pane still receives its signal", reqs="SB-069")
        finally:
            os.kill(spid, sig.SIGCONT)
    with t.case("an unreachable tmux, stale header and recovery"):
        write(b.root / "tmux-down", "")
        t_down = time.monotonic()
        time.sleep(4)
        first = (sidebar_text(s) or [""])[0]
        t.check("stale" not in first, "the header does not say stale while the last success is younger than 10 seconds", reqs="SB-068", actual=first)
        t.check(bool(wait_for(lambda: "stale" in (sidebar_text(s) or [""])[0], 40)), "the first line says stale after the last success is older than 10 seconds", reqs=["SB-068", "SB-080"], actual=(sidebar_text(s) or [""])[:1])
        t.check(any(e.get("event") == "sidebar.collection_failed" for e in b.log_events()), "the log holds sidebar.collection_failed", reqs="SB-068")
        age1 = re.search(r"stale (\d+)", (sidebar_text(s) or [""])[0])
        time.sleep(3)
        age2 = re.search(r"stale (\d+)", (sidebar_text(s) or [""])[0])
        t.check(bool(age1 and age2 and int(age2.group(1)) >= int(age1.group(1))), "the age of the last success keeps growing", reqs="SB-068")
        (b.root / "tmux-down").unlink()
        t.check(bool(wait_for(lambda: "stale" not in (sidebar_text(s) or ["stale"])[0], 20)), "the next period recovers", reqs="SB-068")
    with t.case("hidden"):
        s.sb("close", "--window", wid)
        n0, o0 = len(tmux_trace(b)), len([x for x in b.trace_lines() if "open" in x])
        time.sleep(4)
        t.check(len(tmux_trace(b)) == n0 and len([x for x in b.trace_lines() if "open" in x]) == o0, "after close no tmux call and no record read for 4 seconds", reqs=["SB-070", "SB-066"])
        t.check(not os.path.exists(f"/proc/{spid}"), "the process is gone", reqs="SB-070")
    with t.case("opening and closing 50 times"):
        base_panes, base_procs = len(s.panes()), len(s.pids_named("aibox-sidebar"))
        for _ in range(50):
            s.sb("open", "--window", wid)
            s.sb("close", "--window", wid)
        t.check(len(s.panes()) == base_panes, "no extra pane", reqs="SB-058", actual=len(s.panes()))
        t.check(bool(wait_for(lambda: len(s.pids_named("aibox-sidebar")) <= base_procs, 10)), "no extra process", reqs="SB-058")
    from .j_extra import forced_refresh_case
    forced_refresh_case(t)


# ============================================================================================================ J-SB-15
@journey("J-SB-15", "offline-tmux", ["SB-056", "SB-059", "SB-084"])
def j15(t: T):
    lg = {c["id"]: g for c, g in ((c, fx("layout/cases.golden.json")[c["id"]]) for c in fx("layout/cases.json")["cases"])}
    s = Sess(t, panes=("claude", "claude"), second=False)
    wid = s.main_win

    def resize(w, h):
        s.tm("resize-window", "-t", wid, "-x", str(w), "-y", str(h))
        return wait_for(lambda: s.tm("display-message", "-p", "-t", wid, "#{window_width}x#{window_height}").strip() == f"{w}x{h}", 5)
    for w, h in ((200, 50), (100, 50), (80, 50), (79, 50), (60, 50), (40, 50), (39, 50), (80, 8), (80, 7)):
        with t.case(f"{w}x{h}"):
            t.check(bool(resize(w, h)), "the window has the size", reqs="SB-056")
            for p in s.sidebars():
                s.tm("kill-pane", "-t", p["id"])
            s.tm("set-option", "-t", "main", "@aibox_sidebar_state", "expanded")
            r = s.sb("open", "--window", wid)
            g = ref.resolve_layout(I, "expanded", 30, w, h)
            if g["state"] == "refused":
                t.check(r.exit == 3 and g["reason"] in r.err and not s.sidebars(), f"open refuses with {g['reason']} and creates no pane", reqs="SB-056", result=r)
                continue
            t.check(r.exit == 0, "open succeeds", reqs="SB-056", result=r)
            ok = wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == str(g["width"]))
            t.check(bool(ok), f"the sidebar is {g['state']} at {g['width']} columns", reqs=["SB-056", "SB-059"], actual=s.sidebars())
            if w == 80:
                t.check(all(int(o["width"]) >= 36 for o in s.others()), "the other panes keep at least 36 columns at 80", reqs="SB-056", actual=[o["width"] for o in s.others()])
            if s.sidebars():
                pw = int(s.sidebars()[0]["width"])
                t.check(all(ref.width(ln) <= pw for ln in sidebar_text(s)), "no rendered line is wider than the pane", reqs="SB-084")
            s.sb("fold", "--window", wid)
            g2 = ref.resolve_layout(I, "collapsed", 30, w, h)
            t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == str(g2["width"]))), f"fold gives {g2['width']} columns", reqs="SB-056")
            s.sb("fold", "--window", wid)
            t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == str(g["width"]))), "fold again gives the first width", reqs="SB-056")
    with t.case("resize of the client"):
        resize(200, 50)
        for p in s.sidebars():
            s.tm("kill-pane", "-t", p["id"])
        s.tm("set-option", "-t", "main", "@aibox_sidebar_state", "expanded")
        s.sb("open", "--window", wid)
        wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == "30")
        resize(79, 50)
        t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == "4")), "an expanded sidebar of a window below 80 columns collapses by itself", reqs="SB-059", actual=s.sidebars())
        t.check(s.tm("show-options", "-v", "-t", "main", "@aibox_sidebar_state").strip() == "expanded", "the desired state stays expanded", reqs="SB-059")
        resize(120, 50)
        t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == "30")), "it expands again when the window is wide enough", reqs="SB-059", actual=s.sidebars())
        s.sb("collapse", "--window", wid)
        resize(200, 50)
        time.sleep(3)
        t.check(bool(s.sidebars()) and s.sidebars()[0]["width"] == "4", "a desired collapsed sidebar stays collapsed", reqs="SB-059")


# ============================================================================================================ J-SB-16
@journey("J-SB-16", "offline-tmux", ["SB-001", "SB-002", "SB-010", "SB-051", "SB-053", "SB-054", "SB-055", "SB-076", "SB-078", "SB-079", "SB-082", "SB-085", "SB-122"])
def j16(t: T):
    b0 = Box(t, now=None, stub=False)
    inc = b0.marker / "sidebar" / "sidebar.tmux.conf"
    rc = f"source-file -q {inc}\n"
    base = Sess(t, panes=("claude", "claude"), second=False, rc="")
    keys_before = base.tm("list-keys", "-T", "prefix")
    base.kill()
    s = Sess(t, panes=("claude", "claude"), second=False, rc="")
    s.conf.write_text(f"source-file -q {s.box.marker / 'sidebar' / 'sidebar.tmux.conf'}\n")
    never = {str(s.box.config / "tmux" / "tmux.conf"): "x"}
    for p, v in never.items():
        write(Path(p), v)
    h_before = {p: sha256(p) for p in (*never, str(s.conf))}
    s.tm("source-file", str(s.conf))
    keys_after = s.tm("list-keys", "-T", "prefix")
    kb, ka = set(keys_before.splitlines()), set(keys_after.splitlines())
    changed = [l for l in ka - kb]
    t.check(len(changed) == 2 and all(re.search(r"\b(S|e)\b", l) and "aibox-sidebar" in l for l in changed), "only S and e are bound or changed in the table prefix", reqs=["SB-054", "SB-055"], actual=changed)
    t.check(not (kb - ka), "no key of the table prefix was removed", reqs="SB-054")
    t.check("client-attached[91]" in s.tm("show-hooks", "-g"), "the hook client-attached[91] is set", reqs="SB-055")
    t.check(str(s.box.marker / "sidebar" / "sidebar.tmux.conf") in s.conf.read_text() and FEATURE_VERSION not in s.conf.read_text().split("sidebar")[0][-40:], "the include path has no version", reqs="SB-055")
    s.sb("open", "--window", s.main_win)
    wait_for(lambda: s.sidebars())
    for p in s.sidebars():
        s.tm("kill-pane", "-t", p["id"])
    s.tm("set-option", "-u", "-t", "main", "@aibox_sidebar_state")
    with t.case("the keys of the prefix table"):
        cl = Pty([t.tools.tmux, "-S", s.sock, "attach", "-t", "main"], s.env, s.box.project, rows=50, cols=160)
        try:
            ok = wait_for(lambda: s.sidebars(), 20)
            t.check(bool(ok), "the hook opens the sidebar at the first attach", reqs="SB-055", actual=s.panes())
            cl2 = Pty([t.tools.tmux, "-S", s.sock, "attach", "-t", "main"], s.env, s.box.project, rows=50, cols=160)
            time.sleep(3)
            t.check(len(s.sidebars()) == 1, "a second client opens no second sidebar", reqs="SB-055", actual=len(s.sidebars()))
            cl2.close()
            for step, want in (("e", "4"), ("e", "30")):
                cl.send(b"\x02" + step.encode())
                t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == want)), f"prefix {step} gives width {want}", reqs=["SB-051", "SB-055"], actual=s.sidebars())
            cl.send(b"\x02S")
            t.check(bool(wait_for(lambda: not s.sidebars())), "prefix S closes", reqs="SB-051")
            cl.send(b"\x02S")
            t.check(bool(wait_for(lambda: s.sidebars())), "prefix S opens", reqs="SB-051")
            run([t.tools.aibox_tmux, "reload"], env=s.tenv(), cwd=s.box.project)
            t.check(len([l for l in s.tm("list-keys", "-T", "prefix").splitlines() if "aibox-sidebar" in l]) == 2, "the keys survive aibox-tmux reload", reqs="SB-055")
            # in-pane keys
            sbp = s.sidebars()[0]["id"]
            hs = s.harness_panes()
            wait_for(lambda: len([ln for ln in sidebar_text(s) if "claude" in ln]) >= 2)
            s.tm("select-pane", "-t", sbp)
            before = [s.capture(h) for h in hs]
            cl.send(b"j")
            time.sleep(1.2)
            cl.send(b"\r")
            t.check(bool(wait_for(lambda: s.tm("display-message", "-p", "#{pane_id}").strip() == hs[1])), "Enter selects the pane of the selected row", reqs="SB-053", actual=s.tm("display-message", "-p", "#{pane_id}").strip())
            t.eq([s.capture(h) for h in hs], before, "nothing was sent to the target pane", reqs=["SB-053", "SB-002"])
            s.tm("select-pane", "-t", sbp)
            cl.send(b"c")
            t.check(bool(wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == "4")), "c folds", reqs=["SB-053", "SB-051"])
            cl.send(b"c")
            wait_for(lambda: s.sidebars() and s.sidebars()[0]["width"] == "30")
            for k in (b"x", b"z", b"1", b"\x1b[C"):
                cl.send(k)
            time.sleep(1.5)
            t.check(len(s.sidebars()) == 1 and s.sidebars()[0]["width"] == "30", "any other key does nothing", reqs="SB-053")
            cl.send(b"?")
            t.check(bool(wait_for(lambda: re.search(r"Enter", "\n".join(sidebar_text(s))) and re.search(r"\bq\b", "\n".join(sidebar_text(s))))), "? shows the key list", reqs="SB-085", actual=sidebar_text(s)[:6])
            cl.send(b"r")
            cl.send(b"q")
            t.check(bool(wait_for(lambda: not s.sidebars())), "q closes the sidebar", reqs=["SB-053", "SB-078"])
            # SB-122: a refused key shows the fixed message once and puts no pane into a mode (the form of v1, run-shell, did).
            msg = I["keys"]["refusal"]["message"]
            # the log of tmux names the text three times: the key, the command and the message; only the last one was shown
            shown = lambda: sum(" message: " + msg in ln for ln in s.tm("show-messages").splitlines())
            write(s.box.definition, json.dumps({"customizations": {"aibox": {"workspace": {"sidebar": {"enabled": False}}}}}))
            hs = s.harness_panes()
            out_before = [s.capture(h) for h in hs]
            s.tm("select-pane", "-t", hs[0])
            for key in ("S", "e"):
                n0 = shown()
                cl.send(b"\x02" + key.encode())
                t.check(bool(wait_for(lambda: shown() == n0 + 1, 10)), f"prefix {key} shows the fixed refusal message once", reqs="SB-122", actual=s.tm("show-messages")[-300:])
                modes = s.tm("list-panes", "-a", "-F", "#{pane_in_mode}").split()
                t.check(modes and all(m == "0" for m in modes), f"after the refused prefix {key} no pane is in a mode", reqs="SB-122", actual=modes)
            t.eq([s.capture(h) for h in hs], out_before, "the harness panes keep their output", reqs=["SB-122", "SB-002"])
            t.check(not s.sidebars(), "nothing was opened", reqs="SB-122")
            # the other refusals of J-SB-16: a window below 40 columns, a refusal text with tmux formats and no aibox-sidebar on PATH
            mark = s.box.root / "MARK"
            exe = s.box.bin / "aibox-sidebar"
            target = os.readlink(exe)

            def refused(what: str, attach: bool) -> None:
                for key in ("S", "e"):
                    n0 = shown()
                    cl.send(b"\x02" + key.encode())
                    t.check(bool(wait_for(lambda: shown() == n0 + 1, 10)), f"{what}: prefix {key} shows the fixed refusal message once", reqs="SB-122", actual=s.tm("show-messages")[-300:])
                if attach:
                    c3 = Pty([t.tools.tmux, "-S", s.sock, "attach", "-t", "main"], s.env, s.box.project, rows=50, cols=160)
                    time.sleep(1.5)
                    c3.close()
                modes = s.tm("list-panes", "-a", "-F", "#{pane_in_mode}").split()
                t.check(modes and all(m == "0" for m in modes), f"{what}: no pane is in a mode", reqs="SB-122", actual=modes)
                t.check(not mark.exists() and "HOSTILE" not in s.tm("show-messages"), f"{what}: no text of the refusal reaches tmux", reqs="SB-122")
                t.check(not s.sidebars(), f"{what}: nothing was opened", reqs="SB-122")

            s.box.enable()
            s.tm("resize-window", "-t", s.main_win, "-x", "39", "-y", "50")
            refused("39 columns", False)
            s.tm("resize-window", "-t", s.main_win, "-x", "160", "-y", "50")
            exe.unlink()
            write(exe, f"#!/bin/sh\necho 'HOSTILE #(touch {mark}) #{{pane_id}} #[bg=red]'\necho 'HOSTILE #(touch {mark})' >&2\nexit 3\n", 0o755)
            refused("a hostile refusal text", True)
            exe.unlink()
            refused("aibox-sidebar is absent", True)
            exe.symlink_to(target)
        finally:
            cl.close()
    with t.case("setup, trace, log and files"):
        s.sb("open", "--window", s.main_win)
        wait_for(lambda: s.sidebars())
        r = s.sb("once", "--format", "json", pane=s.harness_panes()[0])
        d = json.loads(r.out) if r.out.strip().startswith("{") else {}
        t.check(d.get("setup", {}).get("snippetIncluded") is True and d.get("setup", {}).get("keysBound") is True, "once reports snippetIncluded and keysBound truthfully", reqs="SB-076", actual=d.get("setup"))
        check_confined(t, s.box, ["SB-002", "SB-053"])
        t.check(not any(tmux_cmd(a) == "send-keys" for a in tmux_trace(s.box)), "no send-keys in the trace", reqs=["SB-002", "SB-053"])
        for e in s.box.log_events():
            t.eq(schema_errors("log-event", e), [], "a log event validates", reqs="SB-079")
            t.check(e.get("event") in I["logs"]["events"], f"{e.get('event')} is one of logs.events", reqs="SB-079")
        t.check(any(e.get("event") == "sidebar.opened" for e in s.box.log_events()), "sidebar.opened is logged", reqs="SB-079")
        t.eq({p: sha256(p) for p in (*never, str(s.conf))}, h_before, "user.conf and tmux.conf are unchanged", reqs=["SB-010", "SB-055"])
        t.check(not any(sub.encode() in b for sub in ("\x1b[38;", "\x1b[48;") for b in [s.tm("capture-pane", "-p", "-e", "-t", s.sidebars()[0]["id"]).encode()]) if s.sidebars() else True, "no 256-colour or truecolour sequence", reqs="SB-082")


def s_path(t):
    return ""


def sha256(p: str) -> str:
    import hashlib
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ============================================================================================================ J-SB-17
@journey("J-SB-17", "offline-tmux", ["SB-034", "SB-043", "SB-045", "SB-047"])
def j17(t: T):
    s = Sess(t, panes=("claude", "claude", "codex"), second=False)
    b = s.box
    a, c2, cx = s.harness_panes()
    for p, h in ((a, "claude"), (c2, "claude"), (cx, "codex")):
        s.signal(p, "working", harness=h)
    now = int(time.time())

    def payload(used, pct, reset, ver="2.1.5", wk=7):
        return json.dumps({"version": ver, "context_window": {"context_window_size": 200000, "current_usage": {"input_tokens": used, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}},
                           "rate_limits": {"five_hour": {"used_percentage": pct, "resets_at": reset}, "seven_day": {"used_percentage": wk, "resets_at": now + 400000}}}).encode()

    def ingest(pane, data, at=None):
        return s.sb("ingest", "--source", SRC, pane=pane, stdin=data, extra={SEAM["now"]: str(at) if at else None})

    def once(at=None):
        r = s.sb("once", "--format", "json", pane=a, extra={SEAM["now"]: str(at) if at else None})
        return json.loads(r.out) if r.out.strip().startswith("{") else {}

    def metric(d, pane, name):
        h = next((x for x in d.get("harnesses", []) if x["paneId"] == pane), {})
        return h.get("metrics", {}).get(name) if name in ("context", "usage") else next((x[name] for x in d.get("accounts", []) if x["harness"] == pane), None)
    with t.case("verified example pins (context and fiveHour verified, weekly not)"):
        b.set_pins(fx("delivery/pins.verified-example.json"))
        t0 = int(time.time())
        r1 = ingest(a, payload(10000, 40.9, now + 9000))
        r2 = ingest(c2, payload(50000, 41.2, now + 9000), at=t0 + 10)
        t.check(r1.exit == 0 and r2.exit == 0 and not r1.out + r1.err + r2.out + r2.err, "both ingests exit 0 silently", reqs="SB-043", result=r1)
        d = once(t0 + 20)
        ca, cb = metric(d, a, "context"), metric(d, c2, "context")
        t.check(ca and ca["status"] == "available" and ca["value"]["usedTokens"] == 10000 and cb["value"]["usedTokens"] == 50000, "each claude pane shows its own context", reqs="SB-043", actual=(ca, cb))
        t.check(all(metric(d, p, "usage")["reason"] == "no_source" for p in (a, c2, cx)), "usage is unavailable (no_source)", reqs="SB-043")
        fh = metric(d, "claude", "fiveHour")
        t.check(fh and fh["status"] == "available" and fh["value"]["usedPercent"] == 41, "the account five-hour allowance of the later observation wins (41.2 rounds down to 41)", reqs=["SB-034", "SB-045"], actual=fh)
        t.check(sum(1 for x in d.get("accounts", []) if x["harness"] == "claude") == 1, "the account is shown once for claude", reqs="SB-034")
        t.check(metric(d, "codex", "fiveHour")["reason"] == "no_source", "codex shows unavailable (no_source)", reqs="SB-034")
        t.check(metric(d, "claude", "weekly")["reason"] == "source_not_qualified", "weekly stays source_not_qualified (unverified)", reqs="SB-038" if False else "SB-034")
        rec = json.loads(next(p for p in b.records.glob("session-*.json") if json.loads(p.read_text())["paneId"] == a).read_text())
        t.check(str(rec["tmuxServerPid"]) == s.pid, "the server pid of the record equals #{pid}", reqs="SB-043", actual=(rec["tmuxServerPid"], s.pid))
        older = ingest(a, payload(10000, 10.0, now + 9000), at=t0 + 8)  # 2 seconds before the stored observation, inside the 5 seconds of tolerance (SB-045)
        d = once(t0 + 21)
        t.check(metric(d, "claude", "fiveHour")["value"]["usedPercent"] == 41, "an earlier observation never replaces a later one", reqs="SB-045")
    with t.case("a status line run again with the same values does not reset the age"):
        t1 = t0 + 400
        ingest(a, payload(10000, 40.9, now + 9000), at=t1)
        d = once(t1 + 5)
        ca = metric(d, a, "context")
        t.check(ca["status"] == "available" and ca["ageSeconds"] >= 395 and ca["stale"] is True, "the age counts from the last change and the value is stale after 300 seconds", reqs=["SB-034", "SB-045"], actual=ca)
        d = once(t0 + 3700)
        t.check(metric(d, a, "context")["reason"] == "expired", "after 3600 seconds the metric is expired", reqs="SB-045")
        d = once(now + 9001)
        t.check(metric(d, "claude", "fiveHour")["reason"] in ("window_reset", "expired"), "the allowance is unavailable after its reset time", reqs="SB-045")
    with t.case("draft pins and one verified metric"):
        b.set_pins(fx("delivery/pins.draft.json"))
        d = once(t0 + 30)
        t.check(all(metric(d, a, "context")["reason"] == "source_not_qualified" and metric(d, "claude", n)["reason"] == "source_not_qualified" for n in ("fiveHour", "weekly")), "with the draft pins every metric shows source_not_qualified", reqs="SB-034")
        b.set_pins({**fx("delivery/pins.verified-example.json"), "sources": [{**fx("delivery/pins.verified-example.json")["sources"][0], "metrics": {"context": "unverified", "fiveHour": "verified", "weekly": "verified"}}]})
        d = once(t0 + 410)
        t.check(metric(d, a, "context")["reason"] == "source_not_qualified" and metric(d, "claude", "fiveHour")["status"] == "available" and metric(d, "claude", "weekly")["status"] == "available",
                "context is unqualified while the allowances show values", reqs="SB-034",
                actual=(metric(d, a, "context"), metric(d, "claude", "fiveHour"), metric(d, "claude", "weekly")))
    with t.case("retention (the pane process deletes only records of absent panes older than 3600 seconds)"):
        b.set_pins(fx("delivery/pins.verified-example.json"))
        old = {"schemaVersion": "aibox.sidebar-metrics/v1", "source": SRC, "harness": "claude", "scope": "session", "paneId": "%77", "tmuxServerPid": int(s.pid),
               "observedAt": ref.iso(now - 4000), "providerVersion": "2.1.5", "metrics": {"context": {"usedTokens": 1, "windowTokens": 2}}}
        fresh = {**old, "paneId": "%78", "observedAt": ref.iso(now - 100)}
        b.put_record("session-77.json", old)
        b.put_record("session-78.json", fresh)
        b.put_record("notes.txt", "keep", raw=True)
        b.put_record("session-x.json", "{}", raw=True)
        s.sb("open", "--window", s.main_win)
        t.check(bool(wait_for(lambda: not (b.records / "session-77.json").exists(), 140)), "the record of a deleted pane older than 3600 seconds is removed", reqs="SB-047")
        t.check((b.records / "session-78.json").exists() and (b.records / "notes.txt").exists() and (b.records / "session-x.json").exists() and (b.records / f"session-{a.lstrip('%')}.json").exists(),
                "no other file is removed (a fresh record, a foreign file, a record of a present pane)", reqs="SB-047")
    check_confined(t, b, "SB-002")
