"""The offline-tmux journeys J-TH-21, J-TH-22 and J-TH-23 (a real tmux 3.5a on a private socket; never skipped)."""

from __future__ import annotations

import json
import os
import pty
import re
import select
import shutil
import subprocess
import time
from pathlib import Path

from tw11.core import T, write
from tw11.j_tmux import kill_server, need_tmux, remove_stubs, sock, stub_plugins, tm, wait_for

from .lib import BIN_DIR, V111, ThemeHome, journey, th
from .j_status import parse_menu


class SetupFailed(FileNotFoundError):
    """A setup step of the product failed (the refresh): the case records a failed check, never a harness exception."""


def real_theme_home(t: T, inp: dict, **kw) -> ThemeHome:
    need_tmux(t)
    h = ThemeHome(t, tmux="real", **kw)
    h.write_marker(config_path=str(h.project / ".devcontainer" / "devcontainer.json"))
    h.apply_input(inp)
    r, doc, _ = h.refresh_json("--scope", "tmux")
    if r.exit != 0:
        raise SetupFailed(f"the refresh failed: exit {r.exit}: {r.err[:300]}")
    return h


class Attached:
    """A tmux client on a pseudo-terminal that records every byte (the chooser key is pressed through it)."""

    def __init__(self, h: ThemeHome, name: str = "c1", cols: int = 120, rows: int = 40):
        import fcntl, struct, termios
        self.h = h
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        env = h.env({"TERM": "xterm-256color", "LANG": "C.UTF-8"})
        self.proc = subprocess.Popen([h.tools.tmux, "-S", sock(h), "attach", "-t", session_of(h)], env=env,
                                     stdin=slave, stdout=slave, stderr=slave, close_fds=True,
                                     preexec_fn=lambda: (os.setsid(), fcntl.ioctl(0, termios.TIOCSCTTY, 0)))
        os.close(slave)
        self.buf = b""

    def pump(self, sec: float = 0.6) -> str:
        end = time.monotonic() + sec
        got = b""
        while time.monotonic() < end:
            if select.select([self.master], [], [], 0.05)[0]:
                try:
                    d = os.read(self.master, 65536)
                except OSError:
                    break
                got += d
        self.buf += got
        return got.decode("utf-8", "replace")

    def send(self, data: bytes, wait: float = 0.8) -> str:
        os.write(self.master, data)
        return self.pump(wait)

    def close(self) -> None:
        try:
            os.write(self.master, prefix_of(self.h) + b"d")
        except OSError:
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        os.close(self.master)


def prefix_of(h: ThemeHome) -> bytes:
    """The prefix key of the running server as the byte a terminal sends (TW-070: `workspace.tmux.prefix`, default C-g; C-b is unbound)."""
    val = tm(h, "show-options", "-gv", "prefix").strip()
    m = re.fullmatch(r"C-([A-Za-z])", val)
    return bytes([ord(m.group(1).lower()) & 0x1F]) if m else b"\x07"


def session_of(h: ThemeHome) -> str:
    """The session name of the plan of the generation (TW-035): the running session of the journeys is the one aibox refreshes, so that
    `sessionRestartRequired` compares the plan with the session it names (TW-194) and a theme change alone never asks for a restart."""
    for p in sorted((h.generation_dir() / "tmux").glob("plan.*.json")):
        name = json.loads(p.read_text()).get("session")
        if name:
            return name
    return "t"


def start_server(t: T, h: ThemeHome, windows: int = 1, server_env: dict | None = None, cwd: str | None = None) -> None:
    stub_plugins(t, h)
    gen = h.generation_dir() / "tmux" / "tmux.conf"
    session = session_of(h)
    r = subprocess.run([h.tools.tmux, "-S", sock(h), "-f", str(gen), "new-session", "-d", "-s", session, "-x", "120", "-y", "40", "sleep 3600"], env=h.env({BIN_DIR: str(h.theme_bin)} if server_env is None else server_env), cwd=cwd, capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise SetupFailed(f"tmux did not start: {r.stderr[:300]}")
    for i in range(windows - 1):
        subprocess.run([h.tools.tmux, "-S", sock(h), "new-window", "-t", session, "sleep 3600"], env=h.env(), capture_output=True, timeout=10)


def effective(h: ThemeHome) -> dict[str, str]:
    out = {}
    for ln in tm(h, "show-options", "-g").splitlines():
        k, _, v = ln.partition(" ")
        out[k] = v
    return out


@journey("J-TH-21", "offline-tmux", ["TH-032", "TH-090", "TH-120", "TH-121"])
def j21(t: T) -> None:
    c = th(t)
    tmx = need_tmux(t)
    for case in sorted(p for p in (c.spec / "fixtures" / "render").iterdir() if p.is_dir())[:10]:
        inp = json.loads((case / "input.json").read_text())
        if (inp.get("themeSwitch") or {}).get("enabled") is False:
            pass
        with t.case(case.name):
            try:
                h = real_theme_home(t, inp)
            except SetupFailed as e:
                t.check(False, "the refresh succeeds", reqs="TH-032", actual=str(e))
                continue
            try:
                start_server(t, h)
                gen = h.generation_dir()
                pal = (case / "files" / "tmux" / "palette.conf").read_text()
                errs = tm(h, "source-file", str(gen / "tmux" / "tmux.conf"))
                t.eq(errs.strip(), "", "source-file of tmux.conf reports no error", reqs=["TH-032", "TH-121"])
                for m in re.finditer(r'^set -g (\S+) "(.*)"$', pal, re.M):
                    t.eq(tm(h, "show-options", "-gv", m.group(1)).strip(), m.group(2).replace("\\#", "#"), f"{m.group(1)} has the golden value", reqs=["TH-032", "TH-120"])
                t.eq(tm(h, "show-options", "-gv", "@powerkit_custom_theme_path").strip(), str(gen / "tmux" / "powerkit-theme.sh"), "#{d:current_file} expands in @powerkit_custom_theme_path (U3)", reqs="TH-120")
                menu_file = case / "files" / "theme" / "chooser.tmux"
                t.eq(tm(h, "source-file", "-n", str(gen / "theme" / "chooser.tmux")).strip(), "", "chooser.tmux parses", reqs="TH-090")
                if t.tools.__dict__.get("powerkit"):
                    sf = tm(h, "display-message", "-p", "#{E:status-format[0]}")
                    first = re.findall(r"#[0-9A-Fa-f]{6}", json.loads((gen / "theme" / "selection.json").read_text()) and (gen / "tmux" / "palette.conf").read_text())
                    t.check(bool(sf), "PowerKit's status line renders on the fresh server (U5)", reqs="TH-120", actual=sf[:200])
                else:
                    t.note("premise U5 (PowerKit reads the custom theme path on a fresh server) needs the pinned PowerKit: pass --powerkit DIR; the host journey J-TH-31 covers it")
                sh = gen / "tmux" / "powerkit-theme.sh"
                cp = subprocess.run(["bash", "-c", f"set -e; . {sh}; declare -p -A THEME_COLORS >/dev/null 2>&1 || declare -p | grep -q ."], capture_output=True, text=True, timeout=20)
                t.eq(cp.returncode, 0, "powerkit-theme.sh defines its arrays in bash without error", reqs="TH-120", actual=cp.stderr[:200])
                if (inp.get("themeSwitch") or {}).get("enabled") is not False:
                    cl = Attached(h)
                    try:
                        cl.pump(1.0)
                        key = (inp.get("themeSwitch") or {}).get("prefix-key", "T")
                        shown = cl.send(prefix_of(h) + key.encode(), 1.5)
                        items = [lb for lb, k, cmd in parse_menu(menu_file.read_text()) if lb and "theme" not in cmd.lower() or lb]
                        labels = [lb for lb, _k, _c in parse_menu(menu_file.read_text()) if lb][:3]
                        t.check(all(re.sub(r"#\[[^\]]*\]", "", lb)[:8] in shown for lb in labels), "the menu shows the configured entries on the client that pressed the key", reqs="TH-090", actual=shown[-300:])
                        cl.send(b"q", 0.5)
                    finally:
                        cl.close()
            finally:
                kill_server(h)
                remove_stubs()


@journey("J-TH-22", "offline-tmux", ["TH-063", "TH-066", "TH-067", "TH-120"])
def j22(t: T) -> None:
    c = th(t)
    tmx = need_tmux(t)
    try:
        h = real_theme_home(t, {"theme": "nord", "mode": "dark", "signals": {"italic": True}})
    except SetupFailed as e:
        t.check(False, "the refresh with the Feature succeeds", reqs="TH-063", actual=str(e))
        return
    try:
        start_server(t, h, windows=2)
        tm(h, "set-option", "-g", "@user_opt", "mine")
        tm(h, "source-file", str(h.generation_dir() / "tmux" / "tmux.conf"))
        t.check((h.generation_dir() / "tmux" / "palette.conf").is_file(), "the first generation holds palette.conf", reqs="TH-063")
        nord = effective(h)
        t.eq(tm(h, "show-options", "-gv", "@powerkit_theme").strip(), "custom", "the palette of the first generation is loaded", reqs="TH-063")
        before_panes = tm(h, "list-panes", "-a", "-F", "#{window_id} #{pane_id} #{pane_pid}")
        t.eq(len(before_panes.splitlines()), 2, "two windows with one pane each", reqs="TH-066")
        h.apply_input({"theme": "dracula", "mode": "dark", "signals": {"italic": True}})
        r, doc, _ = h.refresh_json("--scope", "tmux")
        t.check(r.exit == 0, "the refresh succeeds against the running server", reqs="TH-063", result=r)
        t.eq(((doc or {}).get("data") or {}).get("sessionRestartRequired"), False, "sessionRestartRequired is false", reqs="TH-066")
        t.eq(tm(h, "list-panes", "-a", "-F", "#{window_id} #{pane_id} #{pane_pid}"), before_panes, "no pane, window or process was killed, created or restarted", reqs=["TH-066", "TH-067"])
        live = effective(h)
        t.check(live.get("status-style") != nord.get("status-style"), "the colours of the running server changed with the theme", reqs="TH-063", actual=(nord.get("status-style"), live.get("status-style")))
        h2 = real_theme_home(t, {"theme": "dracula", "mode": "dark", "signals": {"italic": True}})
        try:
            subprocess.run([tmx, "-S", sock(h2), "-f", str(h2.generation_dir() / "tmux" / "tmux.conf"), "new-session", "-d", "-s", session_of(h2), "sleep 600"], env=h2.env(), capture_output=True, timeout=20)
            fresh = effective(h2)
        finally:  # the stub plugins stay for the server of h that is still running: kill-server only (kill_server would remove them)
            subprocess.run([tmx, "-S", sock(h2), "kill-server"], env=h2.env(), capture_output=True)
        keys = [k for k in fresh if k.startswith(("@powerkit", "status-style", "message-style", "mode-style", "popup-", "menu-", "pane-", "window-"))]
        # #{d:current_file} is the directory of the file that tmux sourced: the refresh sources generated/current/tmux/tmux.conf, the fresh server
        # the generation by its ID; both name the generation's file, so the path is compared resolved and without the home and the generation ID (the two sandboxes differ in both; READINGS TH-R25).
        resolve = lambda o: {k: (re.sub(r".*/generated/[^/]+/", "<GENERATED>/", os.path.realpath(v)) if k == "@powerkit_custom_theme_path" else v) for k, v in o.items()}
        t.eq(resolve({k: live.get(k) for k in keys}), resolve({k: fresh[k] for k in keys}), "the live options equal a server started from the new generation", reqs=["TH-063", "TH-120"])
        t.eq(tm(h, "show-environment", "-g", "AIBOX_THEME_ID").strip(), "AIBOX_THEME_ID=dracula", "AIBOX_THEME_ID is the new id", reqs="TH-063")
        # the Feature removed
        h.definition(__import__("tw11.j_generation", fromlist=["aibox_def"]).aibox_def(None))
        r, doc, _ = h.refresh_json("--scope", "tmux")
        t.check(r.exit == 0, "the refresh without the Feature succeeds", reqs="TH-063", result=r,
                actual=None if r.exit == 0 else tm(h, "source-file", str(h.generation_dir() / "tmux" / "tmux.conf")))
        t.eq(tm(h, "list-panes", "-a", "-F", "#{window_id} #{pane_id} #{pane_pid}"), before_panes, "still no pane was touched", reqs=["TH-066", "TH-067"])
        left = [k for k in effective(h) if k.startswith("@powerkit_custom_theme_path")]
        t.eq(tm(h, "show-options", "-gv", "@powerkit_theme").strip(), "", "@powerkit_theme of the previous palette is gone", reqs="TH-063")
        t.eq(left, [], "@powerkit_custom_theme_path of the previous palette is gone", reqs="TH-063")
        t.check(effective(h).get("status-style") != live.get("status-style"), "the status colours returned to the defaults", reqs="TH-063")
        t.check("AIBOX_THEME_ID" not in tm(h, "show-environment", "-g").replace("-AIBOX_THEME_ID", ""), "AIBOX_THEME_ID is gone", reqs="TH-063")
        t.check(re.search(r"aibox-theme menu", tm(h, "list-keys", "-T", "prefix")) is None, "no chooser key remains", reqs="TH-063")
        t.eq(tm(h, "show-options", "-gv", "@user_opt").strip(), "mine", "a user option outside the palette is untouched", reqs="TH-063")
    finally:
        kill_server(h)
        remove_stubs()


MCP_PROBE = """import json, os, sys
sys.path.insert(0, {v111!r})
from tw11.mcp import Client, structured
c = Client([{aibox!r}, "mcp", "serve", "--context", "local"], dict(os.environ), {project!r})
try:
    reply = c.call("inspect_workspace", {{"requestId": "pane-mcp", "projectRoot": {project!r}}})
    doc = structured(reply) or {{}}
    print(json.dumps({{"outcome": doc.get("outcome"), "error": doc.get("error"), "reply": None if doc else reply}}))
finally:
    c.close()
"""

# The steps of one pane round. The environment is not cleaned: it is the one the themed workspace gives the pane (the global
# environment of the server holds AIBOX_THEME_ID) and, in the round that sources env.sh first, the one that env.sh adds.
PANE_ROUND = """round_fn() {{
round=$1
out={out}/$round
mkdir -p "$out"
run() {{ name=$1; shift; "$@" > "$out/$name.out" 2> "$out/$name.err"; echo $? > "$out/$name.rc"; }}
env | grep '^AIBOX_' | sort > "$out/env.txt"
run refresh aibox refresh --project {project} --format json --request-id "pane-$round"
run inspect aibox inspect --context local --project {project} --format json
run mcp {python} {probe}
# AIBOX_TEST_TH_BIN_DIR is the test seam of aibox-theme (the directory of the aibox and tmux it runs); the shim there removes the seam
# name again before it starts the real aibox, which does not know that name (thtest build, READINGS TH-R1).
run choose env AIBOX_TEST_TH_BIN_DIR={shim} aibox-theme choose --theme "$2"
tmux -S {sock} show-environment -g AIBOX_THEME_ID > "$out/themeid.txt" 2>&1
}}
"""


def shim_bin(h: ThemeHome) -> Path:
    d = h.root / "shimbin"
    d.mkdir(exist_ok=True)
    write(d / "aibox", f'#!/bin/sh\nunset AIBOX_TEST_TH_BIN_DIR\nexec {h.bin}/aibox "$@"\n', 0o755)
    (d / "tmux").unlink(missing_ok=True)
    (d / "tmux").symlink_to(h.tools.tmux)
    return d


def run_pane(h: ThemeHome, rounds: list[tuple[str, str, bool]], timeout: float = 150) -> Path:
    """One window of the running server runs `rounds` ((label, theme to choose, source env.sh first)); wait until it is done."""
    import sys
    out = h.root / "pane-out"
    out.mkdir(exist_ok=True)
    probe = h.root / "mcp_probe.py"
    write(probe, MCP_PROBE.format(v111=str(V111), aibox=str(h.bin / "aibox"), project=str(h.project)), 0o644)
    body = ["#!/bin/bash", f"cd {h.project}", PANE_ROUND.format(out=out, project=h.project, python=sys.executable, probe=probe, shim=shim_bin(h), sock=sock(h))]
    for label, theme, source in rounds:
        if source:
            body.append('. "$HOME/.config/aibox/generated/current/theme/env.sh"')
        body.append(f"round_fn {label} {theme}")
    body.append(f"touch {out}/done")
    script = h.root / "pane.sh"
    write(script, "\n".join(body) + "\n", 0o755)
    r = subprocess.run([h.tools.tmux, "-S", sock(h), "new-window", "-t", session_of(h), f"bash {script}"], env=h.env(), capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise SetupFailed(f"the pane did not start: {r.stderr[:200]}")
    wait_for(lambda: (out / "done").exists(), timeout=timeout)
    return out


def pane_read(out: Path, rnd: str, name: str) -> str:
    p = out / rnd / name
    return p.read_text(errors="replace") if p.exists() else "<missing>"


def themed_pane_checks(t: T, out: Path, rnd: str, theme: str, *, sourced: bool) -> None:
    reqs = ["TH-032", "TH-036", "TH-091", "TH-062", "TH-068", "CFG-040", "CFG-045"]
    env = pane_read(out, rnd, "env.txt")
    t.check("AIBOX_THEME_ID=" in env, f"[{rnd}] the pane environment holds AIBOX_THEME_ID (the case is not vacuous)", reqs=reqs, actual=env[:300])
    if sourced:
        for name in ("AIBOX_FZF_BASE", "AIBOX_THEME_LNAV", "AIBOX_THEME_LAST_"):
            t.check(name in env, f"[{rnd}] sourcing env.sh put {name} in the environment", reqs=reqs, actual=env[:400])
    for name in ("refresh", "inspect", "mcp", "choose"):
        t.eq(pane_read(out, rnd, f"{name}.rc").strip(), "0", f"[{rnd}] the real `aibox {name}` exits 0 in the themed environment", reqs=reqs,
             actual=(pane_read(out, rnd, f"{name}.err")[-400:], pane_read(out, rnd, f"{name}.out")[-300:]))
    try:
        mcp = json.loads(pane_read(out, rnd, "mcp.out"))
    except ValueError:
        mcp = {}
    t.eq(mcp.get("outcome"), "succeeded", f"[{rnd}] inspect_workspace through `mcp serve` succeeds", reqs=reqs, actual=pane_read(out, rnd, "mcp.out")[:400])
    t.eq(pane_read(out, rnd, "themeid.txt").strip(), f"AIBOX_THEME_ID={theme}", f"[{rnd}] `aibox-theme choose --theme {theme}` applied the choice to the running server", reqs=reqs)


def copy_named(h: ThemeHome, name: str) -> Path:
    dst = h.bin / name
    shutil.copy2(shutil.which("sleep") or "/bin/sleep", dst)
    return dst


@journey("J-TH-23", "offline-tmux", ["TH-073", "TH-090", "TH-091", "TH-092", "TH-120"])
def j23(t: T) -> None:
    c = th(t)
    tmx = need_tmux(t)
    inp = {"theme": "gruvbox", "mode": "dark", "signals": {"italic": True}}
    with t.case("the key runs the golden command under run-shell -b"):
        h = real_theme_home(t, inp)
        log = h.root / "theme-calls.log"
        write(h.bin / "aibox-theme", f"#!/bin/sh\necho \"$@\" >> {log}\nexit 0\n", 0o755)
        try:
            start_server(t, h)
            tm(h, "source-file", str(h.generation_dir() / "tmux" / "tmux.conf"))
            keys = tm(h, "list-keys", "-T", "prefix")
            t.check(re.search(r"\bT\s+run-shell -b \"aibox-theme menu --client '#\{client_name\}'\"", keys) is not None, "the chooser key is bound with run-shell -b and --client", reqs=["TH-090", "TH-073"], actual=keys[-300:])
            cl, cl2 = Attached(h), Attached(h)
            try:
                cl.pump(1.0); cl2.pump(0.5)
                cl.send(prefix_of(h) + b"T", 1.5)
                t.check(log.exists() and "menu --client" in log.read_text(), "the fake aibox-theme received `menu --client <name>`", reqs=["TH-090", "TH-091"], actual=log.read_text() if log.exists() else None)
                names = tm(h, "list-clients", "-F", "#{client_name}").split()
                t.check(len(names) == 2 and any(n in log.read_text() for n in names), "the client name is one of the two attached clients", reqs="TH-090")
            finally:
                cl.close(); cl2.close()
            t.check(not any("send-keys" in a for a in [json.dumps(x["argv"]) for x in h.calls("tmux")]), "no send-keys was issued", reqs="TH-073")
        finally:
            kill_server(h)
            remove_stubs()
    with t.case("the real menu appears on the pressing client only"):
        h = real_theme_home(t, inp)
        try:
            start_server(t, h)
            tm(h, "source-file", str(h.generation_dir() / "tmux" / "tmux.conf"))
            a, b = Attached(h), Attached(h)
            try:
                a.pump(1.0); b.pump(0.5)
                got_a = a.send(prefix_of(h) + b"T", 2.0)
                got_b = b.pump(0.5)
                labels = [re.sub(r"#\[[^\]]*\]", "", lb) for lb, _k, _c in parse_menu((h.generation_dir() / "theme" / "chooser.tmux").read_text()) if lb][:2]
                t.check(all(lb[:6] in got_a for lb in labels), "the menu is drawn on the client that pressed the key (U6)", reqs=["TH-090", "TH-120"], actual=got_a[-200:])
                t.check(not any(lb[:6] in got_b for lb in labels), "the other client shows no menu", reqs=["TH-090"], actual=got_b[-200:])
                a.send(b"q", 0.4)
            finally:
                a.close(); b.close()
        finally:
            kill_server(h)
            remove_stubs()
    with t.case("a themed pane runs the real aibox (refresh, inspect, mcp serve) and aibox-theme choose, before and after sourcing env.sh"):
        h = None
        try:
            h = real_theme_home(t, {"theme": "nord", "mode": "dark", "signals": {"italic": True}})
            start_server(t, h, server_env={}, cwd=str(h.project))
            tm(h, "source-file", str(h.generation_dir() / "tmux" / "tmux.conf"))
            t.eq(tm(h, "show-environment", "-g", "AIBOX_THEME_ID").strip(), "AIBOX_THEME_ID=nord", "the server holds AIBOX_THEME_ID=nord before the pane starts", reqs="TH-032")
            out = run_pane(h, [("plain", "dracula", False), ("sourced", "gruvbox-dark", True)])
            t.check((out / "done").exists(), "the pane finished", reqs="TH-091")
            themed_pane_checks(t, out, "plain", "dracula", sourced=False)
            themed_pane_checks(t, out, "sourced", "gruvbox-dark", sourced=True)
            t.check(h.choice_path.exists() and "gruvbox" in h.choice_path.read_text(), "the choice file holds the last choice", reqs="TH-091")
        except SetupFailed as e:
            t.check(False, "the setup of the themed pane succeeds", reqs="TH-032", actual=str(e))
        finally:
            if h is not None:
                kill_server(h)
            remove_stubs()
    with t.case("picking a theme in the real menu applies it with the real aibox (the item runs aibox-theme choose under run-shell -b)"):
        h = None
        try:
            h = real_theme_home(t, {"theme": "nord", "mode": "dark", "signals": {"italic": True}})
            start_server(t, h, server_env=h.env({BIN_DIR: str(shim_bin(h))}), cwd=str(h.project))
            tm(h, "source-file", str(h.generation_dir() / "tmux" / "tmux.conf"))
            items = parse_menu((h.generation_dir() / "theme" / "chooser.tmux").read_text())
            key = next((k for _lb, k, cmd in items if "choose --theme dracula" in cmd), None)
            if not t.check(bool(key), "the menu has an item for dracula with a shortcut key", reqs="TH-090", actual=[i[:2] for i in items][:8]):
                raise SetupFailed("no menu item for dracula")
            cl = Attached(h)
            try:
                cl.pump(1.0)
                cl.send(prefix_of(h) + b"T", 1.5)
                cl.send(key.encode(), 1.0)
                wait_for(lambda: tm(h, "show-environment", "-g", "AIBOX_THEME_ID").strip() == "AIBOX_THEME_ID=dracula", timeout=60)
            finally:
                cl.close()
            t.eq(tm(h, "show-environment", "-g", "AIBOX_THEME_ID").strip(), "AIBOX_THEME_ID=dracula", "the chosen theme is live in the running server", reqs=["TH-091", "TH-036", "CFG-045"])
            t.check(h.choice_path.exists() and "dracula" in h.choice_path.read_text(), "the choice file names dracula", reqs="TH-091")
        except SetupFailed as e:
            t.check(False, "the setup of the menu case succeeds", reqs="TH-090", actual=str(e))
        finally:
            if h is not None:
                kill_server(h)
            remove_stubs()
    for confirm, answer, expect_respawn in (("true", b"n", False), ("true", b"y", True), ("false", None, True)):
        with t.case(f"restart-tools --confirm {confirm} answered {answer}"):
            h = real_theme_home(t, inp)
            try:
                for n in ("yazi", "lnav", "lazygit", "harness-tool"):
                    copy_named(h, n)
                start_server(t, h)
                T_ = h.tools.tmux
                def run_t(*a):
                    return subprocess.run([T_, "-S", sock(h), *a], env=h.env(), capture_output=True, text=True, timeout=15).stdout.strip()
                files = run_t("new-window", "-P", "-F", "#{pane_id}", "-t", session_of(h), "yazi 3600")
                run_t("set-option", "-p", "-t", files, "@aibox_role", "files")
                lnav = run_t("new-window", "-P", "-F", "#{pane_id}", "-t", session_of(h), "lnav 3600")
                harness = run_t("new-window", "-P", "-F", "#{pane_id}", "-t", session_of(h), "yazi 3600")
                run_t("set-option", "-p", "-t", harness, "@aibox_role", "harness")
                shell = run_t("new-window", "-P", "-F", "#{pane_id}", "-t", session_of(h), "bash --norc")
                run_t("send-keys", "-t", shell, "yazi 3600", "Enter")
                lazy = run_t("new-window", "-P", "-F", "#{pane_id}", "-t", session_of(h), "lazygit 3600")
                caller = run_t("new-window", "-P", "-F", "#{pane_id}", "-t", session_of(h), "sleep 3600")
                time.sleep(0.8)
                if not Path("/proc", run_t("display-message", "-p", "-t", lnav, "#{pane_pid}"), "comm").is_file():
                    # TH-092 reads the process name of #{pane_pid} from /proc: a sandbox whose /proc is not that of its pid namespace cannot run this case
                    t.missing("a /proc that shows the pids tmux reports", "run this journey on a host or in a container with its own /proc", reqs="TH-092")
                    continue
                pids = {n: run_t("display-message", "-p", "-t", p, "#{pane_pid}") for n, p in (("files", files), ("lnav", lnav), ("harness", harness), ("shell", shell), ("lazygit", lazy), ("caller", caller))}
                cl = Attached(h)
                try:
                    cl.pump(1.0)
                    proc = subprocess.Popen([h.exe("aibox-theme"), "restart-tools", "--confirm", confirm], env=h.env({"TMUX_PANE": None, BIN_DIR: str(h.theme_bin)}), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    if answer:
                        time.sleep(1.5)
                        cl.pump(0.5)
                        cl.send(answer, 0.8)
                    try:
                        out, err = proc.communicate(timeout=20)
                    except subprocess.TimeoutExpired:
                        proc.kill(); out, err = proc.communicate()
                        t.check(False, "restart-tools finishes", reqs="TH-092", actual=cl.buf[-300:].decode("utf-8", "replace"))
                    time.sleep(1.0)
                finally:
                    cl.close()
                now = {n: run_t("display-message", "-p", "-t", p, "#{pane_pid}") for n, p in (("files", files), ("lnav", lnav), ("harness", harness), ("shell", shell), ("lazygit", lazy), ("caller", caller))}
                for n in ("files", "lnav"):
                    t.check((now[n] != pids[n]) == expect_respawn, f"the {n} pane is {'respawned' if expect_respawn else 'left alone'}", reqs=["TH-092", "TH-091"],
                         actual=(run_t("list-panes", "-a", "-F", "#{pane_id} role=#{@aibox_role} cur=#{pane_current_command} start=#{pane_start_command} pid=#{pane_pid} dead=#{pane_dead}"), out, err))
                for n in ("harness", "shell", "lazygit", "caller"):
                    t.eq(now[n], pids[n], f"the {n} pane is never respawned", reqs=["TH-092", "TH-073"])
                t.eq([x["argv"] for x in h.calls("tmux") if "send-keys" in x["argv"]], [], "the product issued no send-keys", reqs="TH-073")
            finally:
                kill_server(h)
                remove_stubs()
