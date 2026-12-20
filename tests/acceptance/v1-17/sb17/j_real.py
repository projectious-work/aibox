"""Real-session cases of J-SB-12 to J-SB-17 (closes the open work of READINGS.md): the session is made by the real `aibox-tmux session LAYOUT` on
a pseudo-terminal, as V1-11 does (tw11.j_tmux.Client), the signals by the real `aibox-agent-signal`, the layouts by the real plan and
`aibox-tmux switch-layout`. The sidebar journeys of the plain-tmux builder stay; these cases add the real layouts, the real marks of
terminal-workspace@v3 and the owner's request of terminal-workspace@v3 (the dot stays while background work runs, goes away afterwards)."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from tw11 import j_tmux as twj
from tw11.j_generation import aibox_def
from tw11.sandbox import Home

from .j_tmux import Sess, tmux_trace, wait_for
from .lib import SEAM, FEATURE_VERSION, MissingInput, T, run, write


class RootedHome(Home):
    """The tw11 Home laid over the directories of a Box (same layout: root/home, root/marker, root/project, root/bin, root/sysbin)."""

    def __init__(self, t: T, box):
        self.t, self.tools, self.root, self.home, self.config, self.state = t, t.tools, box.root, box.home, box.config, box.state
        self.bin, self.sysbin, self.marker_root, self.project = box.bin, box.sysbin, box.marker, box.project
        self._n, self.seam_env, self.extra_env, self.tmux_on_path, self.version = 0, {}, {}, True, None
        self.install_products()
        from tw11 import fakes
        self.fake_tmux = fakes.FakeTmux(self.bin)
        self.use_real_tmux()
        self.tmux_kind = "real"
        self.write_marker(config_path=str(box.definition))


HARNESS_NAMES = ("claude", "codex", "gemini")


class RealSess(Sess):
    """`aibox-tmux session LAYOUT` on $HOME/.tmux/aibox.sock with long-running harness stubs, the products on PATH and the sidebar enabled."""

    def __init__(self, t: T, layout: str, *, enabled: bool = True):
        from .lib import Box
        if not t.tools.tmux:
            raise MissingInput("tmux 3.5a", "an offline-tmux journey needs a real tmux (--tmux or PATH)")
        for need, flag in ((t.tools.aibox, "--aibox"), (t.tools.aibox_tmux, "--aibox-tmux"), (t.tools.aibox_agent_signal, "--aibox-agent-signal")):
            if not need:
                raise MissingInput(flag, "the real session needs the product")
        self.t, self.layout = t, layout
        b = self.box = Box(t, now=None, stub=False)
        self.h = h = RootedHome(t, b)
        (b.bin / "aibox-sidebar").symlink_to(t.tools.sidebar)
        import shutil as _sh
        for n in HARNESS_NAMES:  # a harness is a program named after it that keeps running (a link to sleep), started by the user in the pane
            (b.bin / n).symlink_to(_sh.which("sleep"))
        d = aibox_def(None, harnesses=("claude", "codex"))
        if enabled:
            d["customizations"]["aibox"]["workspace"] = {"sidebar": {"enabled": True}}
        h.definition(d)
        # R-SEAM-ENV: aibox refuses an AIBOX_TEST_ name that is not one of its own seams (CFG-045), so the sidebar seams are not in the environment of
        # the session client; they are set in the global environment of the tmux server once it runs, where only the panes created later (the
        # sidebar pane, run-shell) inherit them.
        seams = {SEAM["marker"]: str(b.marker), SEAM["trace"]: str(b.trace), SEAM["tmux"]: t.tools.tmux}
        self.env = {**b.env(stub=False), **{k: v for k, v in h.env().items() if k.startswith("AIBOX_TEST_TW")}}
        self.env["TERM"] = "xterm-256color"
        self.sock = twj.sock(h)
        self.client = twj.Client(h, [layout], {})
        ok = twj.wait_for(lambda: twj.server_up(h) and len(twj.panes(h)) >= 2, 20)
        if not ok:
            self.client.pump(1.0)
            raise MissingInput("a real session", f"aibox-tmux session {layout} did not start: exit {self.client.proc.poll()} {self.client.buf[-400:]!r} calls={h.calls()[-3:]}")
        time.sleep(2)
        self.pid = self.tm("display-message", "-p", "#{pid}").strip()
        self.name = self.tm("list-sessions", "-F", "#{session_name}").split()[0]
        for k, v in seams.items():
            self.tm("set-environment", "-g", k, v)
        # R-STUB-JOBCONTROL: the harness panes of the plan hold an interactive shell (the plan records `unknown` and execs bash); the user starts the
        # harness there. A program started by that shell has its own process group, so pane_current_command shows it.
        for line in self.tm("list-panes", "-s", "-t", self.name, "-F", "#{pane_id}\t#{@aibox_attention_harness}\t#{@aibox_role}").splitlines():
            pane, harness, role = (line.split("\t") + ["", ""])[:3]
            if role == "harness" and harness in HARNESS_NAMES:
                self.tm("send-keys", "-t", pane, f"{harness} 3600", "Enter")
        time.sleep(1.5)
        self.width, self.height, self.other, self.main_win = 80, 24, None, self.window_ids()[0]
        t.cleanup_hooks = getattr(t, "cleanup_hooks", [])
        t.cleanup_hooks.append(self.kill)

    # the plain Sess names its session "main"; here it is the name of the plan
    def panes(self, target=None):
        return super().panes(target or self.name)

    def sidebars(self, target=None):
        return super().sidebars(target or self.name)

    def others(self, target=None):
        return super().others(target or self.name)

    def window_ids(self) -> list[str]:
        return self.tm("list-windows", "-t", self.name, "-F", "#{window_id}").split()

    def attention_fingerprint(self) -> dict:
        fp = {}
        sb = {x["id"] for x in self.sidebars()}
        for p in self.tm("list-panes", "-a", "-F", "#{pane_id}\t#{pane_title}\t#{window_name}").splitlines():
            pid = p.split("\t")[0]
            if pid not in sb:
                fp[pid] = (p, self.opts(pid))
        fp["windows"] = self.tm("list-windows", "-a", "-F", "#{window_id}\t#{window_name}\t#{window_flags}")
        return fp

    def harness_pane_ids(self) -> list[str]:
        return [p["id"] for p in self.others() if p["cmd"] in ("claude", "codex", "gemini")]

    def kill(self):
        try:
            self.client.close()
        except Exception:
            pass
        twj.kill_server(self.h)


def real_session_cases(t: T) -> None:
    """The four layouts, one sidebar per window, the layout switch, and the owner's mark request, in real sessions."""
    for layout in ("dev", "ai", "focus", "cowork"):
        with t.case(f"real session, layout {layout}"):
            s = RealSess(t, layout)
            wins = s.window_ids()
            t.check(len(wins) >= 1, "the real plan made windows", reqs="SB-057", actual=wins)
            base = {p["id"]: (p["cmd"], p["pid"]) for p in s.others()}
            marks = s.harness_pane_ids()
            t.check(bool(marks), "the plan runs the harness stub in a pane (pane_current_command shows it)", reqs="SB-021", actual=[(p["id"], p["cmd"], p["role"]) for p in s.others()])
            for pane in marks:
                s.signal(pane, "working", harness="claude" if base[pane][0] == "claude" else base[pane][0], agent="opus", message="m")
            fp0 = s.attention_fingerprint()
            for w in wins:
                r = s.sb("open", "--window", w)
                t.check(r.exit == 0, f"open in window {w}", reqs="SB-050", result=r)
            sbs = wait_for(lambda: len(s.sidebars()) == len(wins) and s.sidebars())
            t.check(bool(sbs) and len(s.sidebars()) == len(wins), "one sidebar pane per window", reqs=["SB-050", "SB-057"], actual=[(p["id"], p["role"]) for p in s.panes()])
            for p in s.sidebars():
                same = [o for o in s.others() if o["id"] and s.tm("display-message", "-p", "-t", o["id"], "#{window_id}").strip() == s.tm("display-message", "-p", "-t", p["id"], "#{window_id}").strip()]
                t.check(all(int(o["left"]) > 0 for o in same) and p["left"] == "0" and p["top"] == "0", "the sidebar is at the left of every other pane of its window, from the top", reqs="SB-050")
            t.check(bool(wait_for(lambda: any("Harnesses" in "\n".join(s.capture(p["id"])) for p in s.sidebars()))), "the pane draws the header", reqs="SB-078")
            if marks:
                got = wait_for(lambda: any(re.search(r"working|opus", "\n".join(s.capture(p["id"]))) for p in s.sidebars()))
                t.check(bool(got), "a real aibox-agent-signal working shows in the sidebar", reqs=["SB-022"], actual=[s.capture(p["id"])[:6] for p in s.sidebars()][:1])
            time.sleep(3.2)
            t.eq({p["id"]: (p["cmd"], p["pid"]) for p in s.others()}, base, "no other pane changed id, command or process", reqs="SB-058")
            now_fp = s.attention_fingerprint()
            t.eq(now_fp, fp0, "every other pane keeps its attention options, title and window name; window flags unchanged", reqs=["SB-002", "SB-057"])
            for w in wins:
                s.sb("close", "--window", w)
            t.check(bool(wait_for(lambda: not s.sidebars())), "close removes every sidebar", reqs="SB-058")
            t.eq({p["id"]: (p["cmd"], p["pid"]) for p in s.others()}, base, "close left every other pane alone", reqs="SB-058")
            t.eq(s.attention_fingerprint(), fp0, "close left the marks and titles alone", reqs="SB-002")
            if layout == "dev":
                s.sb("open", "--window", wins[0])
                wait_for(lambda: s.sidebars())
                s.tm("set-option", "-t", s.name, "@aibox_sidebar_state", "expanded")
                old_sidebars = {p["id"] for p in s.sidebars()}
                others = [l for l in ("ai", "focus", "cowork")]
                r = run([t.tools.aibox_tmux, "switch-layout", "ai", "--no-confirm"], env={**s.h.env(), **s.env, "TMUX": f"{s.sock},{s.pid},0"}, cwd=s.box.project, timeout=40)
                t.check(r.exit == 0, "aibox-tmux switch-layout ai succeeds", reqs="SB-057", result=r)
                time.sleep(2)
                live = set(s.tm("list-panes", "-a", "-F", "#{pane_id}").split())
                t.check(bool(old_sidebars) and not (old_sidebars & live), "after the switch none of the old sidebar panes is alive (the windows were replaced; pane ids are never reused)", reqs="SB-057", actual=sorted(old_sidebars & live))
                nw = s.window_ids()
                ro = s.sb("open", "--auto", "--window", nw[0])
                t.check(ro.exit == 0, "open --auto after the switch exits 0", reqs="SB-055", result=ro)
                t.check(bool(wait_for(lambda: len(s.sidebars()) == 1)), "open --auto brings exactly one sidebar back, in the window of the first harness pane", reqs=["SB-055", "SB-057"], actual=[(p["id"], p["role"]) for p in s.panes()])
                alive = [p for p in s.sidebars()]
                t.check(len(alive) == 1, "one sidebar after the switch (the processes of the old panes are gone)", reqs="SB-057")


def background_mark_case(t: T) -> None:
    """terminal-workspace@v3 TW-300: the dot stays while background work runs and goes away afterwards; the sidebar changes neither."""
    with t.case("real session: the sidebar leaves the attention mark and tab title alone while background work runs"):
        s = RealSess(t, "ai")
        marks = s.harness_pane_ids()
        if not marks:
            t.check(False, "a harness pane exists", reqs="SB-002")
            return
        pane = marks[0]
        bg = json.dumps({"background_tasks": [{"type": "shell", "status": "running"}]}).encode()
        r = run([t.tools.aibox_agent_signal, "done", "--harness", "claude", "--hook-input"], env=s.tenv(pane), cwd=s.box.project, stdin=bg)
        opt = lambda n: s.tm("show-options", "-pqv", "-t", pane, n).strip()
        state0 = opt("@aibox_attention_state")
        t.check(state0 == "working", "a done hook with a running background task keeps the pane working", reqs="SB-002", actual=state0)
        fp0 = s.attention_fingerprint()
        win = s.tm("display-message", "-p", "-t", pane, "#{window_id}").strip()
        s.sb("open", "--window", win)
        wait_for(lambda: s.sidebars())
        for _ in range(3):
            s.sb("fold", "--window", win)
            time.sleep(1.3)
        t.eq(s.attention_fingerprint(), fp0, "while the sidebar is open, folded and refreshing nothing about the dot or the titles changed", reqs=["SB-002"])
        t.eq(opt("@aibox_attention_state"), "working", "the pane is still working (the dot stays)", reqs="SB-002")
        s.sb("close", "--window", win)
        run([t.tools.aibox_agent_signal, "done", "--harness", "claude", "--hook-input"], env=s.tenv(pane), cwd=s.box.project, stdin=b"{}")
        t.check(opt("@aibox_attention_state") in ("done", ""), "the real done without background work ends the mark; the sidebar did not hold it", reqs="SB-002", actual=opt("@aibox_attention_state"))


def environment_case(t: T) -> None:
    """CFG-045 (settings-and-logging): the environment that the sidebar creates holds no AIBOX_ name that aibox does not know, so `aibox` runs in it."""
    with t.case("the environment of the sidebar pane and `aibox` in it"):
        s = RealSess(t, "dev")
        win = s.window_ids()[0]
        r = s.sb("open", "--window", win, extra={"NO_COLOR": "x;"})
        t.check(r.exit == 0, "open with a NO_COLOR that ends in ; succeeds (tmux reads a trailing ; as the end of the command)", reqs=["SB-050", "SB-052"], result=r)
        sbp = wait_for(lambda: s.sidebars())
        t.check(bool(sbp), "the sidebar pane exists", reqs="SB-050")
        if not sbp:
            return
        env_of = lambda pid: dict(kv.split("=", 1) for kv in Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace").split("\0") if "=" in kv)
        mine = env_of(sbp[0]["pid"])
        other = env_of(next(p["pid"] for p in s.others()))
        t.eq(mine.get("NO_COLOR"), "x;", "the pane process has the NO_COLOR of the shell that ran open, with its final ;", reqs=["SB-050", "SB-082"])
        added = sorted(k for k in mine if k.startswith("AIBOX_") and not k.startswith("AIBOX_TEST_SB_") and k not in other)  # the seams were set in the server after the other panes began
        t.eq(added, [], "the sidebar adds no AIBOX_ name to the environment of its pane", reqs="SB-002")
        genv = {k: v for k, v in mine.items() if not k.startswith("AIBOX_TEST_SB_")}
        rr = run([s.h.exe("aibox"), "refresh", "--project", str(s.box.project), "--format", "json"], env=genv, cwd=s.box.project, timeout=60)
        t.check("unknown_environment_name" not in rr.out + rr.err, "aibox refresh in the environment of the sidebar pane rejects no environment name", reqs="SB-002", result=rr)
        t.check(rr.exit == 0, "aibox refresh in that environment succeeds", reqs="SB-002", result=rr)
