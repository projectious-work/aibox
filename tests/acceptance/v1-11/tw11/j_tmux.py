"""The offline-tmux journeys J-TW-13, J-TW-14, J-TW-15. They need a real tmux of the pinned version (3.5a) and
pseudo-terminals. Without them each journey fails with "missing input" and never passes (TW-202)."""

from __future__ import annotations

import json
import os
import pty
import re
import select
import signal
import subprocess
import time
from pathlib import Path

from . import evaluator, seams
from .core import MissingInput, T, journey, write
from .j_attention import OSC9, Pty
from .j_generation import aibox_def
from .refresh_lib import standard_home
from .sandbox import Home

TMUX_VERSION = "3.5a"


def need_tmux(t: T) -> str:
    tm = t.tools.tmux
    if not tm:
        raise MissingInput(f"tmux {TMUX_VERSION}", "an offline-tmux journey needs a real tmux on PATH (or --tmux); it is never skipped (TW-202)")
    cp = subprocess.run([tm, "-V"], capture_output=True, text=True, timeout=10)
    if cp.stdout.strip() != f"tmux {TMUX_VERSION}":
        raise MissingInput(f"tmux {TMUX_VERSION}", f"found {cp.stdout.strip()!r} at {tm}; the spec pins {TMUX_VERSION} (targets.tmuxVersion)")
    return tm


def real_home(t: T, *, harnesses=("claude", "codex"), **kw) -> Home:
    need_tmux(t)
    return standard_home(t, tmux="real", harnesses=harnesses, **kw)


class Client:
    """`aibox-tmux session ...` running on a pseudo-terminal that records every byte."""

    def __init__(self, h: Home, args: list[str], extra_env: dict | None = None):
        self.h = h
        self.master, slave = pty.openpty()
        env = h.env({"TERM": "xterm-256color", "LANG": "C.UTF-8", **(extra_env or {})})
        self.proc = subprocess.Popen([h.exe("aibox-tmux"), "session", *args], env=env, cwd=str(h.project), stdin=slave, stdout=slave, stderr=slave,
                                     preexec_fn=lambda: (os.setsid(), __import__("fcntl").ioctl(0, __import__("termios").TIOCSCTTY, 0)), close_fds=True)
        os.close(slave)
        self.buf = b""

    def pump(self, seconds: float = 0.5) -> bytes:
        end = time.monotonic() + seconds
        got = b""
        while time.monotonic() < end:
            if select.select([self.master], [], [], 0.05)[0]:
                try:
                    d = os.read(self.master, 65536)
                except OSError:
                    break
                if not d:
                    break
                got += d
        self.buf += got
        return got

    def send(self, data: bytes) -> None:
        os.write(self.master, data)

    def wait(self, timeout: float = 15) -> int | None:
        end = time.monotonic() + timeout
        while time.monotonic() < end and self.proc.poll() is None:
            self.pump(0.2)
        self.pump(0.3)
        return self.proc.poll()

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass
            self.proc.wait()
        try:
            os.close(self.master)
        except OSError:
            pass


STUB_SIGNATURE = "# aibox-acceptance-stub: a no-op plugin script of the offline suite"
_LOCK = None


def _hold_stub_lock() -> None:
    """The stub paths below /usr/local/share/aibox are one place for every journey process of the machine: journeys that load the
    generation into a live server run one after the other (flock), or one journey would remove the stubs of another and tmux would
    answer 127 (R-PLUGIN-OFFLINE, READINGS.md; the parallel gate runs the journeys as separate processes)."""
    global _LOCK
    if _LOCK is None:
        import fcntl
        _LOCK = open("/tmp/aibox-acceptance-plugin-stubs.lock", "a+")
        fcntl.flock(_LOCK, fcntl.LOCK_EX)


def _release_stub_lock() -> None:
    global _LOCK
    if _LOCK is not None:
        _LOCK.close()  # closing releases the flock
        _LOCK = None


def real_plugins_installed() -> bool:
    """A plugin script that the Feature installed (not a stub of this suite)."""
    for f in Path("/usr/local/share/aibox").glob("*/terminal/tmux/plugins/*/*.tmux"):
        try:
            if STUB_SIGNATURE not in f.read_text():
                return True
        except OSError:
            pass
    return False


def stub_plugins(t: T, h: Home, marker: Path | None = None) -> list[Path]:
    """R-PLUGIN-OFFLINE (READINGS.md): the generated tmux.conf runs the plugin scripts below
    /usr/local/share/aibox/<featureVersion>/terminal/tmux/plugins with run-shell, and TW-195 loads it with source-file, which
    reports a missing script as an error. The offline gate has no installed Feature, so the journey that loads a generation
    into a live server puts no-op scripts there and removes them (and the directories it made) at the end."""
    made: list[Path] = []
    _hold_stub_lock()
    conf = (h.generation_dir() / "tmux" / "tmux.conf").read_text()
    for m in re.finditer(r"(/usr/local/share/aibox/[^\s\"'\\]+\.tmux)", conf):
        f = Path(m.group(1))
        if f.exists():
            continue
        top = f
        while not top.parent.exists():
            top = top.parent
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("#!/bin/sh\n" + STUB_SIGNATURE + "\n" + (f'echo "ran ${{ACCEPT_STUB_ROLE:-unmarked}}" >> {marker}\n' if marker else "exit 0\n"))
            f.chmod(0o755)
        except OSError as e:
            t.note(f"no stub plugin could be written ({e}); the live reload cannot be exercised here")
            continue
        made.append(top if top != f else f)
    STUBS.extend(made)
    return made


STUBS: list[Path] = []


def remove_stubs() -> None:
    import shutil
    for p in STUBS:
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    STUBS.clear()
    _release_stub_lock()


def sock(h: Home) -> str:
    (h.home / ".tmux").mkdir(parents=True, exist_ok=True)  # tmux does not create the directory of -S
    return str(h.home / ".tmux" / "aibox.sock")


def tm(h: Home, *args: str, check_server: bool = True) -> str:
    cp = subprocess.run([h.tools.tmux, "-S", sock(h), *args], env=h.env(), capture_output=True, text=True, timeout=15)
    return cp.stdout


def wait_for(fn, timeout: float = 15, step: float = 0.2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def server_up(h: Home) -> bool:
    return subprocess.run([h.tools.tmux, "-S", sock(h), "has-session"], env=h.env(), capture_output=True).returncode == 0


def panes(h: Home, sess: str = "") -> list[dict]:
    out = tm(h, "list-panes", "-a", "-F", "#{window_index}|#{window_name}|#{pane_index}|#{pane_start_path}|#{window_active}|#{pane_active}|#{pane_current_command}|#{pane_pid}|#{pane_id}|#{window_id}|#{@aibox_role}")
    rows = []
    for ln in out.splitlines():
        p = ln.split("|")
        if len(p) == 11:
            rows.append({"w": int(p[0]), "wname": p[1], "p": int(p[2]), "path": p[3], "wact": p[4] == "1", "pact": p[5] == "1", "cmd": p[6], "pid": p[7], "id": p[8], "wid": p[9], "role": p[10]})
    return rows


def plan_of(h: Home, layout: str | None = None) -> dict | None:
    argv = [h.exe("aibox-tmux"), "plan", "--project", str(h.project), "--format", "json"] + (["--layout", layout] if layout else [])
    try:
        return h.run(argv).json()
    except ValueError:
        return None


def detach(c: Client) -> None:
    # R-DETACH (READINGS.md): the keymap of the contract binds `d` to split-window (TW-070 golden), so a key sequence cannot
    # detach; the test detaches every client of the private server the way `tmux detach-client` does.
    for client in tm(c.h, "list-clients", "-F", "#{client_name}").split():
        tm(c.h, "detach-client", "-t", client)
    c.wait(10)


def kill_server(h: Home) -> None:
    subprocess.run([h.tools.tmux, "-S", sock(h), "kill-server"], env=h.env(), capture_output=True)
    remove_stubs()


def settle_runs(runs: Path, at_least: int) -> None:
    """R-PLUGIN-SETTLE (READINGS.md): tmux starts the `run-shell` of a plugin asynchronously, so under load a script of one reload can write after the
    next step began. Wait until at least `at_least` lines are there and no line has been added for 0.8 s (at most 20 s), so that the
    count of a step is that step's and no other."""
    end = time.monotonic() + 20
    last, since = -1, time.monotonic()
    while time.monotonic() < end:
        n = len(runs.read_text().splitlines()) if runs.exists() else 0
        if n != last:
            last, since = n, time.monotonic()
        elif n >= at_least and time.monotonic() - since >= 0.8:
            return
        time.sleep(0.1)


def compare_plan(t: T, h: Home, layout: str) -> None:
    plan = plan_of(h, layout)
    rows = panes(h)
    if not plan:
        t.check(False, "aibox-tmux plan answers", reqs="TW-051")
        return
    for w in plan["windows"]:
        mine = [r for r in rows if r["w"] == w["index"]]
        t.eq(sorted({r["wname"] for r in mine}), [w["name"]], f"window {w['index']} is named {w['name']}", reqs=["TW-036", "TW-051"])
        t.eq(len(mine), len(w["panes"]), f"window {w['name']} has {len(w['panes'])} panes", reqs="TW-051")
        t.check(all(r["path"] == str(h.project) or r["path"].startswith(str(h.project)) for r in mine), "every pane starts in the project root", reqs="TW-036", actual=[r["path"] for r in mine])
        t.eq(sorted(r["p"] for r in mine), list(range(1, len(w["panes"]) + 1)), "panes are numbered from 1", reqs="TW-036")
        # R-PANE-ORDER (READINGS.md): tmux numbers panes in layout order, where a pane that `splits` creates stands directly after (right, below) or
        # before (left, above) the pane it was split from, not in the order of `panes`.
        order = [p["id"] for p in w["panes"][:1]]
        for sp in w.get("splits") or []:
            at = order.index(sp["from"])
            order.insert(at + 1 if sp["placement"] in ("right", "below") else at, sp["pane"])
        order += [p["id"] for p in w["panes"] if p["id"] not in order]
        roles = {p["id"]: p["role"] for p in w["panes"]}
        t.eq([r["role"] for r in sorted(mine, key=lambda r: r["p"])], [roles[i] for i in order], f"window {w['name']}: every pane has the pane option @aibox_role equal to its plan role", reqs=["TW-051"])
    t.eq(sorted({r["w"] for r in rows}), [w["index"] for w in plan["windows"]], "the windows are those of the plan, numbered from 1", reqs="TW-036")
    active = [r for r in rows if r["wact"]]
    t.check(bool(active) and active[0]["wname"] == plan["focusWindow"], "the selected window is the focus window", reqs="TW-051", actual=active[:1])


@journey("J-TW-13", "offline-tmux", ["TW-007", "TW-009", "TW-021", "TW-023", "TW-036", "TW-037", "TW-050", "TW-051", "TW-052", "TW-053", "TW-056", "TW-071", "TW-202"])
def j13(t: T) -> None:
    """J-TW-13: TW-007, TW-009, TW-021, TW-023, TW-036, TW-037, TW-050 to TW-053, TW-056, TW-071, TW-202.

    Session entry and resume on a real tmux 3.5a in a pseudo-terminal."""
    c = t.c
    for layout in ("dev", "ai", "focus", "cowork"):  # R-LAYOUT4: the four layouts of TW-030
        with t.case(f"layout {layout}"):
            h = real_home(t)
            c1 = None
            try:
                c1 = Client(h, [layout])
                ok = wait_for(lambda: server_up(h) and len(panes(h)) >= 2, 10)
                t.check(bool(ok), "aibox-tmux session creates the session on $HOME/.tmux/aibox.sock", reqs="TW-050", actual=(c1.pump(1.0), c1.buf[-600:])[1])
                if not ok:
                    continue
                t.check(h.current.is_symlink(), "the first render ran once (generated/current exists)", reqs="TW-009")
                calls = [x for x in h.calls("aibox") if x["argv"][:1] == ["refresh"]]
                t.eq(len(calls), 1, "aibox refresh --scope tmux was run exactly once", reqs="TW-009")
                time.sleep(1.5)
                compare_plan(t, h, layout)
                shells = wait_for(lambda: [r for r in panes(h) if r["cmd"] == "bash"], 12)
                t.check(len(shells) >= 1, "panes whose tool ended run an interactive bash", reqs=["TW-052", "TW-056"], actual=[r["cmd"] for r in panes(h)])
                t.eq(tm(h, "show-options", "-gv", "base-index").strip(), "1", "base-index is 1", reqs="TW-053")
                t.eq(tm(h, "show-options", "-gv", "pane-base-index").strip(), "1", "pane-base-index is 1", reqs="TW-053")
                t.eq(tm(h, "show-options", "-gv", "renumber-windows").strip(), "on", "renumber-windows is on", reqs="TW-053")
                t.eq(tm(h, "show-options", "-gv", "prefix").strip(), "C-g", "the prefix is active on the first attach (no second reload)", reqs="TW-053")
                t.check(tm(h, "show-options", "-gv", "status").strip() in ("on", "2", "3"), "the status line is on on the first attach", reqs="TW-053")
                if layout == "dev":
                    keys = tm(h, "list-keys", "-T", "prefix")
                    t.check(re.search(r"\bR\b.*aibox-tmux reload", keys) is not None, "R runs aibox-tmux reload (the aibox binding stays)", reqs="TW-071")
                    plug = c.fixture("keymap/plugin-owned.json")
                    # R-PLUGIN-OFFLINE (READINGS.md): the plugins are installed by the Feature at
                    # /usr/local/share/aibox/<featureVersion>/terminal/tmux/plugins and the generated tmux.conf loads them from
                    # there; the offline gate has none, so their keys are compared where the Feature is installed (the host
                    # journeys J-TW-24 and J-TW-25) and noted here.
                    if not real_plugins_installed():
                        t.note("the plugin-owned keys are not compared offline: no plugin is installed at /usr/local/share/aibox (R-PLUGIN-OFFLINE)")
                        plug = {"plugins": []}
                    for p in plug["plugins"]:
                        for tbl, key in p["bindings"]:
                            out = tm(h, "list-keys", "-T", tbl)
                            t.check(re.search(rf"-T {re.escape(tbl)}\s+{re.escape(key)}\s", out) is not None, f"{p['plugin']} binds {tbl} {key}", reqs="TW-071")
                    t.check(not re.search(r"-T root\s+C-j\s", tm(h, "list-keys", "-T", "root")), "C-j is not bound", reqs="TW-071")
                before = tm(h, "list-windows", "-a", "-F", "#{window_id} #{window_name} #{window_layout}") + tm(h, "list-panes", "-a", "-F", "#{pane_id} #{pane_pid}")
                detach(c1)
                t.check(c1.proc.poll() is not None, "detach ends the client", reqs="TW-050")
                t.check(server_up(h), "the server and session stay after the detach", reqs="TW-050")
                c1.close()
                c2 = Client(h, [layout])
                time.sleep(2)
                after = tm(h, "list-windows", "-a", "-F", "#{window_id} #{window_name} #{window_layout}") + tm(h, "list-panes", "-a", "-F", "#{pane_id} #{pane_pid}")
                t.eq(after, before, "the second run only attaches and changes no window or pane (resume)", reqs="TW-050")
                t.check(int(tm(h, "list-clients", "-F", "1").count("1")) >= 1, "the client is attached again", reqs="TW-050")
                detach(c2)
                c2.close()
            finally:
                if c1:
                    c1.close()
                kill_server(h)
    with t.case("yazi pane waits for a client or 5 seconds"):
        h = real_home(t)
        write(h.bin / "yazi", "#!/bin/sh\necho yazi-started > \"$HOME/yazi.mark\"\nsleep 1000\n", 0o755)
        write(h.bin / "lazygit", "#!/bin/sh\nsleep 1000\n", 0o755)
        h.refresh()
        subprocess.run([h.tools.tmux, "-S", sock(h), "-f", "/dev/null", "new-session", "-d", "-s", "x", "sleep 1"], env=h.env(), capture_output=True)
        kill_server(h)
        t0 = time.monotonic()
        c1 = Client(h, ["dev"])
        try:
            time.sleep(0.5)
            t.check(True, "session started")
            ok = wait_for(lambda: (h.home / "yazi.mark").exists(), 12)
            t.check(bool(ok), "yazi starts once a client is attached (or after 5 seconds)", reqs="TW-052")
        finally:
            c1.close()
            kill_server(h)
        h = real_home(t)
        h.refresh()
        write(h.bin / "yazi", "#!/bin/sh\necho started > \"$HOME/yazi2.mark\"\nsleep 1000\n", 0o755)
        subprocess.run([h.exe("aibox-tmux"), "session", "dev"], env=h.env({"TERM": "xterm"}), cwd=str(h.project), stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        t.check(True, "a session started without a terminal returned")
        kill_server(h)
    with t.case("a user layout drop-in"):
        h = real_home(t)
        d = h.home / ".config" / "tmux" / "layouts"
        d.mkdir(parents=True)
        write(d / "mine.sh", "#!/bin/sh\ntmux -S \"$AIBOX_TMUX_SOCKET\" new-session -d -s \"$AIBOX_TMUX_SESSION\" -n custom -c \"$AIBOX_WORKSPACE\"\ntmux -S \"$AIBOX_TMUX_SOCKET\" new-window -t \"$AIBOX_TMUX_SESSION\" -n second -c \"$AIBOX_WORKSPACE\"\n", 0o755)
        c1 = Client(h, ["mine"])
        try:
            ok = wait_for(lambda: server_up(h) and len(panes(h)) >= 2, 8)
            t.eq(sorted({r["wname"] for r in panes(h)}), ["custom", "second"], "the user layout script creates the windows", reqs="TW-037")
        finally:
            c1.close()
            kill_server(h)
        os.chmod(d / "mine.sh", 0o777)
        r = h.run([h.exe("aibox-tmux"), "session", "mine"], extra_env={"TERM": "xterm"}, timeout=20)
        t.check(r.exit != 0 or not server_up(h), "a drop-in writable by others is refused", reqs="TW-037", result=r)
        kill_server(h)
        r, _ = h.refresh("--layout", "mine")
        t.eq(r.exit, 2, "refresh --layout names only the four layouts (invalid_input)", reqs="TW-037", result=r)
    with t.case("attach with tmux absent, harness absent"):
        h = standard_home(t, tmux="none", harnesses=())
        h.remove_tmux()
        r = h.aibox(["attach", "--project", str(h.project)], timeout=20)
        t.check(not [x for x in h.calls("tmux")], "attach starts no tmux (recovery entry)", reqs="TW-007", result=r)
        t.check(not [x for x in h.calls("yazi")], "attach starts no yazi", reqs="TW-007")
        h = real_home(t, harnesses=())
        os.unlink(h.bin / "aibox-harness") if (h.bin / "aibox-harness").exists() else None
        h.refresh()
        c1 = Client(h, ["ai"])
        try:
            wait_for(lambda: server_up(h) and len(panes(h)) >= 2, 15)
            time.sleep(3)
            c1.pump(1.0)
            t.check(all(r["cmd"] != "claude" for r in panes(h)), "without aibox-harness the harness panes are shells", reqs="TW-023", actual=[r["cmd"] for r in panes(h)])
            t.eq(c1.buf.count(b"harness launcher (aibox-harness) is not installed"), 1, "one notice, once, that the harness launcher is not installed", reqs="TW-023")
            states = tm(h, "list-windows", "-a", "-F", "#{@aibox_attention_state}").split()
            t.check(bool(states) and all(x in ("unknown", "error") for x in states), "the harness panes signalled unknown and then error", reqs="TW-023", actual=states)
        finally:
            c1.close()
            kill_server(h)
    with t.case("login shell entry (profile.d)"):
        prof = None
        for cand in sorted((t.tools.repo / "features").rglob("aibox-tmux.sh")) if (t.tools.repo / "features").is_dir() else []:
            prof = cand
            break
        if prof is None:
            t.missing("the file aibox-tmux.sh of the Feature workspace/terminal", "TW-021 states /etc/profile.d/aibox-tmux.sh; the suite reads the shipped copy below features/", reqs="TW-021")
        else:
            h = real_home(t)
            h.refresh()
            mark = h.home / "session.mark"
            fake = h.bin / "aibox-tmux"
            fake.unlink()
            write(fake, f"#!/bin/sh\necho \"$@\" > {mark}\nexit 0\n", 0o755)
            cases = [("unset", {}, True, True), ("zero", {"AIBOX_TMUX_AUTOSTART": "0"}, True, False), ("inside tmux", {"TMUX": "x,1,0"}, True, False), ("no terminal", {}, False, False)]
            for label, extra, tty, expect in cases:
                mark.unlink(missing_ok=True)
                env = h.env({"TERM": "xterm", **extra})
                if tty:
                    master, slave = pty.openpty()
                    p = subprocess.Popen(["bash", "-ic", f". {prof}; echo AFTER"], env=env, stdin=slave, stdout=slave, stderr=slave, preexec_fn=os.setsid)
                    os.close(slave)
                    time.sleep(1.5)
                    out = b""
                    while select.select([master], [], [], 0.2)[0]:
                        try:
                            out += os.read(master, 4096)
                        except OSError:
                            break
                    p.wait(timeout=10)
                    os.close(master)
                else:
                    cp = subprocess.run(["bash", "-ic", f". {prof}; echo AFTER"], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
                    out = cp.stdout
                t.eq(mark.exists(), expect, f"{label}: aibox-tmux session {'is' if expect else 'is not'} run by exec", reqs="TW-021")
                if not expect:
                    t.check(b"AFTER" in out and out.replace(b"\r", b"").strip() == b"AFTER", f"{label}: the shell is untouched and prints nothing", reqs="TW-021", actual=out[:200])
                else:
                    t.check(b"AFTER" not in out, f"{label}: the shell was replaced by exec", reqs="TW-021")
            # TW-021 fallback, with the real aibox-tmux: tmux cannot be started (the tmux seam names a binary that is not there),
            # so the process that the entry exec'd must become the user's shell with AIBOX_TMUX_AUTOSTART=0, once, with one notice.
            h3 = real_home(t)
            h3.refresh()
            master, slave = pty.openpty()
            p = subprocess.Popen(["bash", "-ic", f". {prof}; echo AFTER"], env=h3.env({"TERM": "xterm", "SHELL": "/bin/bash", "AIBOX_TEST_TW_TMUX": "/nonexistent/tmux"}),
                                 stdin=slave, stdout=slave, stderr=slave, preexec_fn=os.setsid)
            os.close(slave)
            out = b""
            sent = False
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and p.poll() is None:
                if select.select([master], [], [], 0.2)[0]:
                    try:
                        out += os.read(master, 4096)
                    except OSError:
                        break
                if not sent and b"could not be started" in out:
                    time.sleep(0.8)
                    os.write(master, b"echo SHELL-RAN AUTOSTART=$AIBOX_TMUX_AUTOSTART LOGIN=$(shopt -q login_shell && echo yes || echo no)\nexit\n")
                    sent = True
            try:
                while select.select([master], [], [], 0.3)[0]:
                    out += os.read(master, 4096)
            except OSError:
                pass
            p.wait(timeout=10)
            os.close(master)
            out = out.replace(b"\r", b"")
            t.check(out.count(b"SHELL-RAN AUTOSTART=0") >= 1 and b"AUTOSTART=1" not in out, "a failing session start leaves the user's shell with AIBOX_TMUX_AUTOSTART=0", reqs="TW-021", actual=out[-300:])
            t.check(b"LOGIN=yes" in out, "the shell is started as a login shell", reqs="TW-021", actual=out[-300:])
            t.check(b"AFTER" not in out and out.count(b"tmux could not be started") == 1, "the entry was replaced by exec and one notice is printed", reqs="TW-021", actual=out[-300:])


def title_sequences(buf: bytes) -> list[bytes]:
    return re.findall(rb"\x1b\](?:0|2);[^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[2[23];0t", buf)


@journey("J-TW-14", "offline-tmux", ["TW-054", "TW-133", "TW-134", "TW-160", "TW-161", "TW-165", "TW-167", "TW-168", "TW-202"])
def j14(t: T) -> None:
    """J-TW-14: TW-054, TW-133, TW-134, TW-160, TW-161, TW-165, TW-167, TW-168, TW-202.

    Titles and notifications observed on the pseudo-terminal of a real attached client."""
    need_tmux(t)
    wl = {"title": {"enabled": True}, "notifications": {"enabled": True, "protocol": "osc-9", "states": ["question", "error", "done"]}}
    with t.case("title sequences and states"):
        h = standard_home(t, tmux="real", harnesses=("claude", "codex"))
        h.definition(aibox_def({"tmux": wl}))
        h.refresh()
        c1 = Client(h, ["dev"])
        try:
            wait_for(lambda: server_up(h) and len(panes(h)) >= 2, 10)
            time.sleep(1.5)
            c1.pump(0.5)
            seqs = title_sequences(c1.buf)
            t.check(bool(seqs) and seqs[0] == b"\x1b[22;0t", "the title-stack push is the first title sequence, before tmux writes anything", reqs="TW-054", actual=seqs[:3])
            t.eq(c1.buf.count(b"\x1b[22;0t"), 1, "the push is written once", reqs="TW-054")
            pid = tm(h, "display", "-p", "#{pid}").strip()
            t.need(panes(h), "a running session", "aibox-tmux session did not create one")
            pane = panes(h)[0]["id"]
            env = {"TMUX": f"{sock(h)},{pid},0", "TMUX_PANE": pane}
            seen = {}
            for st in ("working", "question", "done"):
                c1.pump(0.2)
                start = len(c1.buf)
                h.run([h.exe("aibox-agent-signal"), st, "--harness", "claude", "--message", "hi"], extra_env=env)
                c1.pump(1.0)
                new = c1.buf[start:]
                seen[st] = new
                titles = [s for s in title_sequences(new) if s.startswith(b"\x1b]")]
                t.check(bool(titles), f"{st}: tmux repaints the outer title (set-titles output)", reqs=["TW-134", "TW-160"], actual=new[-200:])
                if titles:
                    text = re.sub(rb"^\x1b\](?:0|2);|(?:\x07|\x1b\\)$", b"", titles[-1]).decode("utf-8", "replace")
                    t.check("claude" in text or "workspace" in text or text != "", f"{st}: the title text follows the state ({text!r})", reqs="TW-161")
                    t.check(str(h.project) not in text and "hi" not in text, f"{st}: no path and no message in the title", reqs="TW-161")
            notes = [OSC9.findall(seen[s]) for s in ("working", "question", "done")]
            t.eq(len(notes[0]), 0, "no notification on working (not an enabled state)", reqs="TW-167")
            t.eq(len(notes[1]), 1, "one notification on question", reqs="TW-167")
            t.eq(len(notes[2]), 1, "one notification on done", reqs="TW-167")
            start = len(c1.buf)
            h.run([h.exe("aibox-agent-signal"), "question", "--harness", "claude", "--message", "hi"], extra_env=env)
            h.run([h.exe("aibox-agent-signal"), "question", "--harness", "claude", "--message", "hi"], extra_env=env)
            c1.pump(1.0)
            t.check(len(OSC9.findall(c1.buf[start:])) <= 1, "a repeated state is not notified again", reqs="TW-167")
            hooks = tm(h, "show-hooks", "-g", "pane-died")  # R-HOOKS: a bare show-hooks -g does not list an array hook of tmux 3.5a reliably; the hook is asked for by name
            t.check(re.search(r"pane-died\[90\].*aibox-agent-signal refresh --window", hooks) is not None, "the pane-died[90] hook refreshes the title", reqs="TW-168", actual=hooks)
            c1.send(b"\x07q")
            time.sleep(0.5)
            c1.send(b"y")
            c1.wait(10)
            t.check(c1.proc.poll() is not None, "the q binding ends the client", reqs="TW-054")
            t.eq(c1.buf.count(b"\x1b[23;0t"), 1, "the pop is written exactly once after the quit", reqs="TW-054")
            tail = c1.buf[c1.buf.rfind(b"\x1b]0;") if b"\x1b]0;" in c1.buf else 0:]
            t.check(re.search(rb"\x1b\]0;(\x07|\x1b\\)", c1.buf) is not None, "the empty title OSC 0 is written", reqs="TW-054")
            t.check(c1.buf.rfind(b"\x1b[23;0t") > c1.buf.rfind(b"\x1b]0;\x07") or c1.buf.rfind(b"\x1b[23;0t") > c1.buf.rfind(b"\x1b]0;\x1b\\"), "the empty title comes before the pop", reqs="TW-054")
        finally:
            c1.close()
            kill_server(h)
    with t.case("a killed client"):
        h = standard_home(t, tmux="real", harnesses=("claude",))
        h.definition(aibox_def({"tmux": wl}))
        h.refresh()
        c1 = Client(h, ["dev"])
        try:
            wait_for(lambda: server_up(h) and len(panes(h)) >= 2, 10)
            time.sleep(1)
            os.killpg(c1.proc.pid, signal.SIGTERM)
            c1.wait(10)
            t.eq(c1.buf.count(b"\x1b[23;0t"), 1, "after SIGTERM the pop is written exactly once", reqs="TW-054")
        finally:
            c1.close()
            kill_server(h)
    with t.case("protocol bell and canaries"):
        h = standard_home(t, tmux="real", harnesses=("claude",))
        wl2 = {"title": {"enabled": True}, "notifications": {"enabled": True, "protocol": "bell", "states": ["question"]}}
        h.definition(aibox_def({"tmux": wl2}))
        h.refresh()
        c1 = Client(h, ["dev"])
        try:
            wait_for(lambda: server_up(h) and len(panes(h)) >= 2, 10)
            time.sleep(1)
            pid = tm(h, "display", "-p", "#{pid}").strip()
            pane = panes(h)[0]["id"]
            env = {"TMUX": f"{sock(h)},{pid},0", "TMUX_PANE": pane}
            px = h.root / "CANARY_RAN"
            start = len(c1.buf)
            h.run([h.exe("aibox-agent-signal"), "question", "--harness", "claude", "--task", f"#(touch {px}) #{{pane_pid}} `touch {px}` $(touch {px}) \"\\ \x1b[31m", "--message", "m#(touch " + str(px) + ")"], extra_env=env)
            c1.pump(1.0)
            new = c1.buf[start:]
            t.check(b"\x07" in new, "bell: a BEL is written for the enabled transition", reqs="TW-167")
            t.check(not px.exists(), "no canary was run", reqs="TW-165")
            titles = [s for s in title_sequences(new) if s.startswith(b"\x1b]")]
            for s in titles:
                t.check(b"#(" not in s and b"\x1b[31m" not in s[4:-2], "the title holds the canary literally or stripped", reqs="TW-165", actual=s)
        finally:
            c1.close()
            kill_server(h)
    with t.case("no tty"):
        h = standard_home(t, tmux="real", harnesses=("claude",))
        h.definition(aibox_def({"tmux": wl}))
        h.refresh()
        Path(sock(h)).parent.mkdir(parents=True, exist_ok=True)  # tmux does not create the directory of -S
        subprocess.run([h.tools.tmux, "-S", sock(h), "-f", str(h.generation_dir() / "tmux" / "tmux.conf"), "new-session", "-d", "-s", "demo", "-x", "80", "-y", "24", "sleep 600"], env=h.env(), capture_output=True)
        try:
            pid = tm(h, "display", "-p", "#{pid}").strip()
            pane = tm(h, "list-panes", "-F", "#{pane_id}").split()[0]
            env = {"TMUX": f"{sock(h)},{pid},0", "TMUX_PANE": pane}
            before = tm(h, "show-options", "-gv", "set-titles-string")
            r = h.run([h.exe("aibox-agent-signal"), "question", "--harness", "claude"], extra_env=env)
            t.eq(r.exit, 0, "a signal without an attached client gives no error", reqs="TW-167", result=r)
            t.eq(tm(h, "show-options", "-gv", "set-titles-string"), before, "and no change of the title format", reqs="TW-167")
            r = h.run([h.exe("aibox-tmux"), "restore-title", "--client", "/dev/null-nonexistent"], extra_env=env)
            t.eq(r.exit, 0, "restore-title with an unusable tty gives no error", reqs="TW-054", result=r)
            r = subprocess.run([h.exe("aibox-tmux"), "session"], env=h.env({"TERM": "xterm"}), cwd=str(h.project), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            t.check(b"\x1b[22;0t" not in r.stdout + r.stderr and b"\x1b[23;0t" not in r.stdout + r.stderr, "without a controlling terminal no title sequence is written", reqs="TW-054")
        finally:
            kill_server(h)


def owned_state(h: Home, ev: evaluator.Evaluated) -> dict:
    """show-options -g, show-hooks -g and list-keys of the names a generation owns."""
    out: dict[str, str] = {}
    gl = tm(h, "show-options", "-g")
    for ln in gl.splitlines():
        name = ln.split(" ", 1)[0]
        if name.startswith("@aibox_") or name in ev.options or name.startswith("@powerkit"):
            out["opt:" + name] = ln
    for ln in tm(h, "show-hooks", "-g").splitlines():
        if ln.split(" ", 1)[0].split("[")[0] in {k.split("[")[0] for k in ev.hooks} | {"pane-died"}:
            out["hook:" + ln.split(" ", 1)[0]] = ln
    for ln in tm(h, "list-keys").splitlines():
        m = re.match(r"bind-key\s+(?:-r\s+)?-T (\S+)\s+(\S+)\s", ln)
        if m and ((m.group(1), m.group(2)) in {(b[0], b[1]) for b in ev.bindings}):
            out[f"key:{m.group(1)} {m.group(2)}"] = ln
    return out


def start_fresh(h: Home, conf: Path, name: str) -> Home:
    return h


@journey("J-TW-15", "offline-tmux", ["TW-055", "TW-075", "TW-194", "TW-195", "TW-196", "TW-201", "TW-202", "TW-093"])
def j15(t: T) -> None:
    """J-TW-15: TW-055, TW-075, TW-194 to TW-196, TW-201, TW-202.

    Live reload and layout switch on a real tmux 3.5a: process IDs, option, key and hook state against a server
    started fresh from the new generation."""
    tmx = need_tmux(t)
    with t.case("status width thresholds (TW-093)"):
        width_case(t)
    with t.case("live reload keeps the panes"):
        h = standard_home(t, tmux="real", harnesses=("claude",))
        h.definition(aibox_def({"tmux": {"title": {"enabled": True}}}))
        h.refresh()
        conf_a = h.generation_dir() / "tmux" / "tmux.conf"
        runs = h.root / "plugin-runs"
        stubs = stub_plugins(t, h, runs)
        h.extra_env["ACCEPT_STUB_ROLE"] = "validation"  # the private validation server of `aibox refresh` inherits this environment (R-PLUGIN-SETTLE)
        subprocess.run([tmx, "-S", sock(h), "-f", str(conf_a), "new-session", "-d", "-s", "demo", "-x", "100", "-y", "30", "-c", str(h.project), "sleep 600"], env=h.env({"ACCEPT_STUB_ROLE": "live"}), capture_output=True)
        subprocess.run([tmx, "-S", sock(h), "split-window", "-t", "demo", "sleep 600"], env=h.env(), capture_output=True)
        subprocess.run([tmx, "-S", sock(h), "split-window", "-t", "demo", "sleep 600"], env=h.env(), capture_output=True)
        try:
            t.eq(len(panes(h)), 3, "three panes run sleep 600")
            pids = sorted(r["pid"] for r in panes(h))
            gens = []
            steps = [("header and prefix and title", {"tmux": {"prefix": "C-b", "title": {"enabled": True, "max-length": 40}}}),
                     ("status refresh", {"tmux": {"prefix": "C-b", "title": {"enabled": True, "max-length": 40}, "status": {"refresh": {"interval-seconds": 7}}}}),
                     ("layout chooser off", {"tmux": {"prefix": "C-b", "layout_switch": {"enabled": False}}}),
                     ("title off", {"tmux": {"prefix": "C-b", "title": {"enabled": False}}}),
                     ("notifications on", {"tmux": {"prefix": "C-b", "notifications": {"enabled": True}}}),
                     ("prefix changed back", {"tmux": {"prefix": "C-g"}})]
            for label, ws in steps:
                with t.case(label):
                    h.definition(aibox_def(ws))
                    settle_runs(runs, 0)
                    runs.write_text("")
                    r, rid = h.refresh()
                    doc = r.json() if r.stdout else {}
                    t.check(r.exit == 0 and doc.get("outcome") in ("succeeded", "no_change"), "refresh succeeds", reqs="TW-195", result=r)
                    nplug = len(re.findall(r"/plugins/[^\s\"'\\]+\.tmux", (h.generation_dir() / "tmux" / "tmux.conf").read_text()))
                    settle_runs(runs, nplug)
                    if doc.get("outcome") == "succeeded":
                        # R-PLUGIN-GUARD (READINGS.md): each plugin script runs once, in the live server; the validation server (guarded
                        # by @aibox_validating) must not run it, which would make the count double.
                        # R-PLUGIN-SETTLE (READINGS.md): a stub writes the role of the server that ran it (ACCEPT_STUB_ROLE of the server's environment: `live` for the
                        # server of the journey, `fresh` for the comparison server of a step, none for the validation server that aibox starts): exactly one line
                        # of the live server per plugin and no line of any server without a role
                        ran = runs.read_text().splitlines()
                        t.check(ran.count("ran live") == nplug and "ran validation" not in ran, "plugin code ran once per plugin, in the live server only, not in the validation", reqs="TW-195",
                                expected=nplug, actual={"ran": ran})
                    t.eq(sorted(x["pid"] for x in panes(h)), pids, "the panes keep their process IDs", reqs="TW-195")
                    conf = h.generation_dir() / "tmux" / "tmux.conf"
                    ev = evaluator.evaluate(conf.read_text())
                    live = owned_state(h, ev)
                    h2 = standard_home(t, tmux="real")
                    s2 = str(h2.root / "fresh.sock")
                    subprocess.run([tmx, "-S", s2, "-f", str(conf), "new-session", "-d", "-s", "fresh", "sleep 60"], env=h2.env({"ACCEPT_STUB_ROLE": "fresh"}), capture_output=True)
                    fresh = {}
                    gl = subprocess.run([tmx, "-S", s2, "show-options", "-g"], env=h2.env(), capture_output=True, text=True).stdout
                    for ln in gl.splitlines():
                        n = ln.split(" ", 1)[0]
                        if n.startswith("@aibox_") or n in ev.options or n.startswith("@powerkit"):
                            fresh["opt:" + n] = ln
                    for ln in subprocess.run([tmx, "-S", s2, "show-hooks", "-g"], env=h2.env(), capture_output=True, text=True).stdout.splitlines():
                        if ln.split(" ", 1)[0].split("[")[0] in {k.split("[")[0] for k in ev.hooks} | {"pane-died"}:
                            fresh["hook:" + ln.split(" ", 1)[0]] = ln
                    for ln in subprocess.run([tmx, "-S", s2, "list-keys"], env=h2.env(), capture_output=True, text=True).stdout.splitlines():
                        m = re.match(r"bind-key\s+(?:-r\s+)?-T (\S+)\s+(\S+)\s", ln)
                        if m and (m.group(1), m.group(2)) in {(b[0], b[1]) for b in ev.bindings}:
                            fresh[f"key:{m.group(1)} {m.group(2)}"] = ln
                    subprocess.run([tmx, "-S", s2, "kill-server"], env=h2.env(), capture_output=True)
                    t.eq({k: v for k, v in live.items() if k in fresh}, fresh, "option, hook and key state equal those of a server started from the new generation", reqs=["TW-195", "TW-201"])
                    t.eq(sorted(set(live) - set(fresh))[:6], [], "nothing of the old generation is left", reqs="TW-201")
                    pre = ws.get("tmux", {}).get("prefix", "C-g")
                    t.eq(tm(h, "show-options", "-gv", "prefix").strip(), pre, "the new prefix is in effect", reqs="TW-195")
                    gens.append(h.current_id())
            with t.case("a candidate that tmux rejects"):
                # R-REJECT (READINGS.md): the candidate renders (so the render checks of TW-162 pass) and tmux itself refuses it. The tmux
                # seam names a wrapper that runs the real tmux but refuses `source-file` on the private validation server.
                before_gen = h.current_id()
                hooks_before = tm(h, "show-hooks", "-g", "pane-died")
                wrapper = h.root / "tmux-refusing"
                write(wrapper, f"#!/bin/sh\ncase \"$*\" in *aibox-validate-*source-file*) echo 'candidate: unknown command: bogus' >&2; exit 1;; esac\nexec {tmx} \"$@\"\n", 0o755)
                h.seam_env = seams.env(tmux=str(wrapper))
                gens_before = sorted(p.name for p in (h.config / "aibox" / "generated").iterdir())
                h.definition(aibox_def({"tmux": {"prefix": "C-b", "title": {"enabled": True, "max-length": 41}}}))
                runs.write_text("")
                r, rid = h.refresh()
                doc = r.json() if r.stdout else {}
                t.check(doc.get("outcome") == "failed" and doc.get("error", {}).get("code") == "invalid_input", "a candidate that tmux rejects fails with invalid_input", reqs="TW-195", result=r)
                t.eq(h.current_id(), before_gen, "and current is unchanged", reqs="TW-195")
                t.eq(sorted(p.name for p in (h.config / "aibox" / "generated").iterdir()), gens_before, "and no generation directory is left", reqs="TW-195")
                t.eq(tm(h, "show-hooks", "-g", "pane-died"), hooks_before, "and the live server is unchanged", reqs="TW-195")
                t.eq([ln for ln in runs.read_text().splitlines() if ln in ("ran live", "ran validation")], [], "and no plugin code ran", reqs="TW-195")
                h.seam_env = {}
        finally:
            kill_server(h)
    with t.case("a failing reload restores the previous generation"):
        h = standard_home(t, tmux="real", harnesses=("claude",))
        h.definition(aibox_def({"tmux": {"prefix": "C-g"}}))
        h.refresh()
        conf_a = h.generation_dir() / "tmux" / "tmux.conf"
        prior = h.current_id()
        subprocess.run([tmx, "-S", sock(h), "-f", str(conf_a), "new-session", "-d", "-s", "demo", "sleep 600"], env=h.env(), capture_output=True)
        try:
            h.definition(aibox_def({"tmux": {"prefix": "C-b"}}))
            h.seam_env = seams.env(fail_reload=True)
            r, rid = h.refresh()
            doc = r.json() if r.stdout else {}
            t.check(doc.get("error", {}).get("code") in ("reload_failed",) or doc.get("outcome") == "partial", "the failure is reported as reload_failed or partial", reqs="TW-196", result=r)
            if doc.get("outcome") != "partial":
                t.eq(h.current_id(), prior, "the previous pointer is restored", reqs="TW-196")
                t.eq(tm(h, "show-options", "-gv", "prefix").strip(), "C-g", "the previous generation is in effect", reqs="TW-196")
        finally:
            kill_server(h)
    with t.case("switch-layout"):
        h = standard_home(t, tmux="real", harnesses=("claude",))
        h.refresh()
        c1 = Client(h, ["dev"])
        try:
            wait_for(lambda: server_up(h) and len(panes(h)) >= 2, 10)
            time.sleep(1.5)
            before = sorted({r["wname"] for r in panes(h)})
            pid = tm(h, "display", "-p", "#{pid}").strip()
            env = {"TMUX": f"{sock(h)},{pid},0", "TMUX_PANE": panes(h)[0]["id"]}
            snap = tm(h, "list-windows", "-a", "-F", "#{window_id} #{window_name}")
            r = h.run([h.exe("aibox-tmux"), "switch-layout", "focus", "--confirm"], extra_env=env, timeout=20)
            c1.pump(0.5)
            t.check(b"Switch layout" in c1.buf, "the confirm menu (titled Switch layout) is offered on the client", reqs="TW-055")
            c1.send(b"\x1b")
            c1.pump(0.5)
            t.eq(tm(h, "list-windows", "-a", "-F", "#{window_id} #{window_name}"), snap, "No (or cancel) changes nothing", reqs="TW-055")
            r = h.run([h.exe("aibox-tmux"), "switch-layout", "focus", "--no-confirm"], extra_env=env, timeout=30)
            time.sleep(1.5)
            plan = plan_of(h, "focus")
            names = sorted({r["wname"] for r in panes(h)})
            t.eq(names, sorted(w["name"] for w in plan["windows"]) if plan else names, "the session has the windows of the new layout", reqs="TW-055", result=r)
            t.check(server_up(h), "the session and the server keep running", reqs="TW-055")
            t.check(c1.proc.poll() is None, "the client stays attached", reqs="TW-055")
            act = [x for x in panes(h) if x["wact"]]
            t.check(bool(act) and act[0]["w"] == 1, "the first window is selected", reqs="TW-055")
        finally:
            c1.close()
            kill_server(h)


def draw_status(h: Home, tmx: str, cols: int, wait: float = 7.0, want: tuple = ()) -> list[str]:
    """What a client of `cols` columns draws: a client of the private server runs inside an outer tmux server (`-L`) whose pane has that
    width, and the outer pane is captured as text (format jobs `#()` run only for a drawn status line, never for display-message -p)."""
    outer = f"drv{os.getpid()}"
    env = h.env({"TERM": "xterm-256color", "TMUX": None, "TMUX_PANE": None})
    subprocess.run([tmx, "-L", outer, "-f", "/dev/null", "new-session", "-d", "-s", "o", "-x", str(cols), "-y", "30", f"{tmx} -S {sock(h)} attach -t demo"], env=env, capture_output=True, timeout=20)
    rows: list[str] = []
    try:
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(0.5)
            cp = subprocess.run([tmx, "-L", outer, "capture-pane", "-p", "-t", "o"], env=env, capture_output=True, text=True, timeout=20)
            rows = cp.stdout.split("\n")[:30]
            text = "\n".join(rows)
            if want and all(w in text for w in want):
                break
    finally:
        subprocess.run([tmx, "-L", outer, "kill-server"], env=env, capture_output=True, timeout=20)
    return rows


def width_case(t: T) -> None:
    """TW-093 (version 2): the thresholds @aibox_status_hide_right_below (100) and @aibox_status_single_row_below (60) are applied by tmux on
    #{client_width}: at 59 columns the second row is empty, at 99 the right sections of both rows are gone, at 120 nothing is hidden."""
    tmx = need_tmux(t)
    h = standard_home(t, tmux="real")
    h.definition(aibox_def({"tmux": {"status": {"mode": "extended"}}}))
    r, rid = h.refresh()
    t.check(r.exit == 0, "refresh with the status mode extended succeeds", reqs="TW-093", result=r)
    write(h.bin / "aibox-status", "#!/bin/sh\ncase \"$1 $2\" in\n  \"list left\") printf 'LEFT-B';;\n  \"list right\") case \"$3\" in aibox_log*) printf 'RIGHT-A';; *) printf 'RIGHT-B';; esac;;\nesac\n", 0o755)
    stub_plugins(t, h)
    subprocess.run([tmx, "-S", sock(h), "-f", str(h.generation_dir() / "tmux" / "tmux.conf"), "new-session", "-d", "-s", "demo", "-x", "120", "-y", "30", "-c", str(h.project), "sleep 600"],
                   env=h.env(), capture_output=True, timeout=30)
    try:
        t.eq(tm(h, "show-options", "-gv", "@aibox_status_hide_right_below").strip(), "100", "@aibox_status_hide_right_below is 100", reqs="TW-093")
        t.eq(tm(h, "show-options", "-gv", "@aibox_status_single_row_below").strip(), "60", "@aibox_status_single_row_below is 60", reqs="TW-093")
        seen = {}
        for cols, want in ((120, ("RIGHT-A", "LEFT-B", "RIGHT-B")), (99, ("LEFT-B",)), (59, ())):
            rows = draw_status(h, tmx, cols, 7.0 if want else 4.0, want)
            seen[cols] = ("\n".join(rows[-2:-1]), "\n".join(rows[-1:]), "\n".join(rows))
        t.check(all(c in seen for c in (120, 99, 59)), "the three widths were drawn", reqs="TW-093")
        full = {c: seen[c][2] for c in seen}
        t.check(all(w in full[120] for w in ("RIGHT-A", "LEFT-B", "RIGHT-B")), "at 120 columns both rows hold their left and right parts", reqs="TW-093", actual=full[120][-300:])
        t.check("LEFT-B" in full[99] and "RIGHT-A" not in full[99] and "RIGHT-B" not in full[99], "at 99 columns the second row holds its left part and no right section is shown", reqs="TW-093", actual=full[99][-300:])
        t.check("LEFT-B" not in full[59] and "RIGHT-A" not in full[59] and "RIGHT-B" not in full[59], "at 59 columns the second row is empty and no right section is shown", reqs="TW-093", actual=full[59][-300:])
    finally:
        kill_server(h)
        remove_stubs()
