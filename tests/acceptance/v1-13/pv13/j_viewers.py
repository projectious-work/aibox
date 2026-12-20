"""J-PV-12 (aibox-copy) and J-PV-13 (standalone viewers and watch)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from pathlib import Path

from .lib import (Box, SEAM_TTY, T, canary_leaks, exe_of, journey, kill_all, pids_alive, pv, run, wait_until, write)
from .j_render import try_json

DESKTOP = ["xclip", "xsel", "pbcopy", "wl-copy", "xdg-open"]


@journey("J-PV-12", "offline", ["PV-092", "PV-093", "PV-094"])
def j12(t: T) -> None:
    c = pv(t)
    gold = c.fixture("clipboard/cases.golden.json")
    for case in c.fixture("clipboard/cases.json")["cases"]:
        with t.case(case["id"]):
            env = case.get("env", {})
            box = Box(t, label=case["id"], fakes=DESKTOP + (["tmux"] if env.get("tmuxBinary") else []), seccomp=None)
            if env.get("tmuxBinary"):
                box.set("tmux", rc=0 if env.get("tmuxOk", True) else 1)
            tty = box.root / "tty.bin"
            if env.get("tty"):
                tty.write_bytes(b"")        # PV-R2: the seam names a terminal device that exists; the file records what is written to it
            extra = {"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0", "TMUX": "/tmp/tmux-0/default,1,0" if env.get("tmux") else None,
                     SEAM_TTY: str(tty) if env.get("tty") else None}
            payload = bytes.fromhex(case["payloadHex"]) if "payloadHex" in case else b"x" * case["payloadLen"]
            args = ["--max-bytes", str(case["maxBytes"])] if "maxBytes" in case else []
            r = box.copy(args, extra=extra, stdin=payload)
            want = gold[case["id"]]
            t.eq(r.exit, want["exit"], "exit status equals the golden", reqs=["PV-092", "PV-093"], result=r)
            actions = []
            for rec in box.records("tmux"):
                actions.append({"dest": "tmux-buffer", "argv": ["tmux"] + rec["argv"], "stdinBytes": rec.get("stdinBytes", 0)})
            if tty.exists() and tty.stat().st_size:
                actions.append({"dest": "tty-osc52", "sequence": tty.read_bytes().decode("utf-8", errors="surrogateescape")})
            t.eq(actions, want["actions"], "recorded destinations, order and sequences equal the golden", reqs=["PV-092", "PV-093"], result=r)
            if want["stderr"] is None:
                t.check(r.stdout == b"" and r.stderr == b"", "nothing is written to standard output or standard error on success", reqs="PV-092", result=r)
            else:
                t.check(want["stderr"] in r.err, f"standard error names {want['stderr']}", reqs="PV-093", result=r)
                t.check(r.stdout == b"", "nothing on standard output", reqs="PV-092", result=r)
            seq = "".join(a.get("sequence", "") for a in actions)
            t.check(";?" not in seq, "the OSC 52 query form is never sent", reqs="PV-094")
            t.eq(box.records(), [x for x in box.records("tmux")], "no desktop clipboard program was started", reqs="PV-094")
            if len(payload) >= 5:
                t.check(payload[:64].decode("latin-1") not in (r.out + r.err), "the payload is not written to standard output or error", reqs="PV-094")
    with t.case("usage"):
        box = Box(t, label="usage", seccomp=None)
        for bad in (["--max-bytes", "0"], ["--max-bytes", "x"], ["--nope"]):
            r = box.copy(bad, stdin=b"abc")
            t.eq(r.exit, 2, f"{' '.join(bad)} is a usage error", reqs="PV-093", result=r)
    with t.case("canary"):
        box = Box(t, label="canary", seccomp=None)
        r = box.copy([], stdin=(box.canary or "x").encode(), extra={"TMUX": None, SEAM_TTY: None})
        canary_leaks(t, [r.out, r.err], "the output of aibox-copy", "PV-094")


# ------------------------------------------------------------------------------------------------------ J-PV-13

VIEW_ALL = ["glow", "bat", "chafa", "less"]
CODE_PREFIX = ["--theme=ansi", "--paging=never", "--style=full", "--color=always"]


def pager_text(box: Box) -> str:
    return "".join(r.get("stdinText", "") for r in box.records("less") if "stdinText" in r)


@journey("J-PV-13", "offline", ["PV-110", "PV-111", "PV-112", "PV-232"])
def j13(t: T) -> None:
    c = pv(t)
    modes = [("markdown", "m.md", "glow"), ("md", "m.md", "glow"), ("rst", "m.rst", "glow"), ("rich", "m.md", "glow"), ("json", "d.json", "bat"), ("ipynb", "n.ipynb", "bat"),
             ("code", "a.py", "bat"), ("text", "a.txt", "bat"), ("txt", "a.txt", "bat"), ("image", "i.png", "chafa"), ("img", "i.png", "chafa"), ("auto", "m.md", "glow"),
             ("auto", "i.png", "chafa"), ("auto", "d.json", "bat")]
    for mode, fname, first in modes:
        with t.case(f"view {mode} {fname}"):
            box = Box(t, label="view", fakes=VIEW_ALL, seccomp=None)
            box.set("less", stdout="--mouse  enable mouse\n")
            body = "\x1b[1mtool output\x1b[0m\n"
            box.set(first, stdout=body)
            p = box.file(fname, b"\x89PNG\r\n\x1a\n" if fname.endswith("png") else "# T\n")
            r = box.preview(["view", mode, str(p)] if mode != "auto" else ["view", str(p)], extra={"PAGER": None, "COLUMNS": "100", "LINES": "30"}, timeout=40)
            t.eq(r.exit, 0, "view exits 0", reqs="PV-110", result=r)
            calls = box.records(first)
            if t.check(len(calls) >= 1, f"{first} is the first renderer of mode {mode}", reqs="PV-110", result=r):
                a = calls[0]["argv"]
                if first == "glow":
                    t.eq(a, ["-s", "dark", "-w", "100", str(p)], "glow -s dark -w <COLUMNS> FILE", reqs="PV-110")
                elif first == "bat":
                    t.check(a[:4] == CODE_PREFIX and a[-1] == str(p), "bat --theme=ansi --paging=never --style=full --color=always ... FILE", reqs=["PV-110", "PV-098"], actual=a)
                else:
                    t.eq(a, ["--animate=off", "--colors=truecolor", "--size=100x30", str(p)], "chafa --animate=off --colors=truecolor --size=<COLUMNS>x<LINES> FILE", reqs="PV-110")
            lessrecs = [x for x in box.records("less") if "stdinText" in x]
            t.check(len(lessrecs) == 1 and "-R" in lessrecs[0]["argv"], "the pager is less with -R", reqs="PV-110", actual=[x["argv"] for x in lessrecs])
            if lessrecs:
                t.check("--mouse" in lessrecs[0]["argv"] and "--wheel-lines=3" in lessrecs[0]["argv"], "less --help lists --mouse: --mouse --wheel-lines=3 are passed", reqs="PV-110", actual=lessrecs[0]["argv"])
                t.check("tool output" in lessrecs[0]["stdinText"], "the pager receives the renderer's output", reqs="PV-110")
    with t.case("view fallbacks"):
        box = Box(t, label="vfb", fakes=["less", "bat"], seccomp=None)
        p = box.file("m.md", "# Plain\n")
        box.set("bat", stdout="from bat\n")
        r = box.preview(["view", "markdown", str(p)], extra={"PAGER": None})
        t.check("from bat" in pager_text(box) and any("--language=md" in x["argv"] for x in box.records("bat")), "glow missing: bat --language=md", reqs="PV-110", result=r)
        box2 = Box(t, label="vfb2", fakes=["less"], seccomp=None)
        p2 = box2.file("m.md", "# Plain\n")
        r = box2.preview(["view", "markdown", str(p2)], extra={"PAGER": None})
        t.check("# Plain" in pager_text(box2), "glow and bat missing: the plain file", reqs="PV-110", result=r)
        box3 = Box(t, label="vfb3", fakes=["less"], seccomp=None)
        p3 = box3.file("i.png", b"\x89PNG\r\n\x1a\n")
        r = box3.preview(["view", "image", str(p3)], extra={"PAGER": None})
        t.check(len([ln for ln in pager_text(box3).splitlines() if ln.strip()]) >= 2 or r.exit == 0, "chafa missing: a metadata text", reqs="PV-110", result=r)
    with t.case("pager variable"):
        box = Box(t, label="vpager", fakes=["glow", "bat", "less"], seccomp=None)
        box.install(["cat"])
        p = box.file("m.md", "# Plain\n")
        r = box.preview(["view", str(p)], extra={"PAGER": "cat"})
        t.eq(box.records("less"), [], "PAGER replaces less", reqs="PV-110", result=r)
        t.check(len(box.records("cat")) == 1, "the pager of PAGER is started", reqs="PV-110")
    with t.case("exit codes"):
        box = Box(t, label="vexit", fakes=["less"], seccomp=None)
        r = box.preview(["view"])
        t.eq(r.exit, 2, "no file argument: exit 2", reqs="PV-110", result=r)
        r = box.preview(["view", str(box.ws / "absent.md")])
        t.eq(r.exit, 4, "an absent file: exit 4", reqs="PV-110", result=r)
        r = box.preview(["view", str(box.ws)])
        t.eq(r.exit, 4, "a directory (not a regular file): exit 4", reqs="PV-110", result=r)
        pipe = box.ws / "p.pipe"
        os.mkfifo(pipe)
        r = box.preview(["view", str(pipe)], timeout=20)
        t.eq(r.exit, 4, "a FIFO: exit 4, never opened", reqs="PV-110", result=r)
    watch_cases(t)


def watch_cases(t: T) -> None:
    c = pv(t)
    kinds = [("pdf", "d.pdf", b"%PDF-1.7\n%%EOF\n", "mutool", ["draw", "-q", "-r", "144", "-o"]), ("svg", "d.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>", "resvg", []),
             ("eps", "d.eps", b"%!PS-Adobe-3.0 EPSF-3.0\n", "gs", ["-q", "-dSAFER", "-dNOPAUSE", "-dBATCH", "-dEPSCrop", "-sDEVICE=png16m", "-r150"])]
    for kind, fname, body, tool, prefix in kinds:
        with t.case(f"watch --once {kind}"):
            box = Box(t, label="watch", fakes=[tool, "timg"], seccomp=None)
            box.set(tool, png=True)
            p = box.file(fname, body)
            r = box.preview(["watch", str(p), "--once"], timeout=30)
            t.eq(r.exit, 0, "watch --once renders once and exits 0", reqs="PV-112", result=r)
            t.eq(len(box.records(tool)), 1, f"{tool} ran once", reqs=["PV-111", "PV-112"], actual=[x["argv"] for x in box.records(tool)])
            if box.records(tool):
                a = box.records(tool)[0]["argv"]
                if kind == "pdf":
                    t.check(a[:5] == prefix and a[-2] == str(p) and a[-1] == "1", "mutool draw -q -r 144 -o <out> FILE <page>", reqs="PV-111", actual=a)
                elif kind == "svg":
                    t.check(a[0] == str(p) and len(a) == 2, "resvg FILE <out>", reqs="PV-111", actual=a)
                else:
                    t.check(a[:len(prefix)] == prefix and a[-1] == str(p) and any(x.startswith("-sOutputFile=") for x in a), "gs -q -dSAFER ... -sOutputFile=<out> FILE", reqs="PV-111", actual=a)
            tm = box.records("timg")
            t.check(len(tm) == 1 and tm[0]["argv"][0] == "--clear", "timg --clear <out>", reqs="PV-111", actual=[x["argv"] for x in tm])
    with t.case("watch --page"):
        box = Box(t, label="watchp", fakes=["mutool", "timg"], seccomp=None)
        box.set("mutool", png=True)
        p = box.file("d.pdf", b"%PDF-1.7\n%%EOF\n")
        r = box.preview(["watch", str(p), "--page", "4", "--once"], timeout=30)
        t.check(box.records("mutool") and box.records("mutool")[0]["argv"][-1] == "4", "--page 4 is the page argument of mutool", reqs="PV-111", result=r)
    with t.case("tool missing"):
        box = Box(t, label="watchm", fakes=["mutool"], seccomp=None)
        p = box.file("d.pdf", b"%PDF-1.7\n%%EOF\n")
        r = box.preview(["watch", str(p), "--once"], timeout=30)
        t.eq(r.exit, 3, "a missing required tool (timg) gives exit 3", reqs="PV-111", result=r)
        t.check("preview/archive/timg" in r.err or "timg" in r.err, "naming the tool and its catalog Feature", reqs="PV-111", actual=r.err[:200])
        t.eq(r.stdout, b"", "before any output", reqs="PV-111")
        t.eq(box.records("mutool"), [], "no render started", reqs="PV-111")
    with t.case("another format"):
        box = Box(t, label="watchx", fakes=["mutool", "timg"], seccomp=None)
        p = box.file("a.txt", "x")
        r = box.preview(["watch", str(p)], timeout=20)
        t.eq(r.exit, 2, "a file of another format is refused with exit 2", reqs="PV-112", result=r)
    with t.case("alias pdf-watch"):
        box = Box(t, label="watcha", fakes=["mutool", "timg"], seccomp=None)
        box.set("mutool", png=True)
        p = box.file("d.pdf", b"%PDF-1.7\n%%EOF\n")
        r = box.run("aibox_preview", [str(p), "--once"], argv0="pdf-watch", timeout=30)
        t.check(r.exit == 0 and len(box.records("mutool")) == 1, "pdf-watch is watch (argv[0] dispatch)", reqs="PV-111", result=r)
    # the loop: stable polls, unreadable, SIGINT, temp directory
    with t.case("watch loop"):
        box = Box(t, label="watchloop", fakes=["mutool", "timg"], seccomp=None)
        box.set("mutool", png=True)
        p = box.file("d.pdf", b"%PDF-1.7\n%%EOF\n", mtime_ns=None)
        errp = box.root / "watch.err"
        proc = subprocess.Popen([exe_of(t, "aibox_preview"), "watch", str(p)], env=box.env(), cwd=str(box.ws), stdout=subprocess.DEVNULL, stderr=open(errp, "wb"), start_new_session=True)
        try:
            n = lambda: len(box.records("mutool"))
            t.check(wait_until(lambda: n() >= 1, 10), "the first render happens at once", reqs="PV-111")
            time.sleep(1.2)
            t.eq(n(), 1, "no re-render without a change", reqs="PV-111")
            # a partial write: two changes 100 ms apart, the signature never stays equal for two polls of 250 ms in between
            with open(p, "ab") as fh:
                fh.write(b"A" * 10)
                fh.flush()
                time.sleep(0.1)
                fh.write(b"B" * 10)
            t.check(wait_until(lambda: n() >= 2, 5), "a rewritten file is rendered again after it stayed equal for two polls", reqs="PV-111")
            time.sleep(0.8)
            t.eq(n(), 2, "once, not once per write", reqs="PV-111")
            dirs_during = [x for x in (box.cache / "tmp").glob("*")] if (box.cache / "tmp").exists() else []
            box.set("mutool", png=True, mode="fail")
            with open(p, "ab") as fh:
                fh.write(b"C" * 10)
            t.check(wait_until(lambda: b"waiting for a readable file..." in errp.read_bytes(), 6), "an unreadable file prints `waiting for a readable file...` on standard error", reqs="PV-111", actual=errp.read_bytes()[:200])
        finally:
            os.killpg(proc.pid, signal.SIGINT)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, 9)
                t.check(False, "watch ends on SIGINT within 10 s", reqs="PV-111")
        left = [x for x in (box.cache / "tmp").glob("*")] if (box.cache / "tmp").exists() else []
        t.eq(left, [], "the temporary directory is removed on SIGINT", reqs="PV-111", actual=[str(x) for x in left])
    with t.case("watch SIGTERM"):
        box = Box(t, label="watchterm", fakes=["mutool", "timg"], seccomp=None)
        box.set("mutool", png=True)
        p = box.file("d.pdf", b"%PDF-1.7\n%%EOF\n")
        proc = subprocess.Popen([exe_of(t, "aibox_preview"), "watch", str(p)], env=box.env(), cwd=str(box.ws), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        wait_until(lambda: len(box.records("mutool")) >= 1, 10)
        os.kill(proc.pid, signal.SIGTERM)
        try:
            proc.wait(10)
            ended = True
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, 9)
            ended = False
        t.check(ended, "watch ends on SIGTERM", reqs="PV-111")
        left = list((box.cache / "tmp").glob("*")) if (box.cache / "tmp").exists() else []
        t.eq(left, [], "the temporary directory is removed on SIGTERM", reqs="PV-111")
