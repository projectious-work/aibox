"""J-PV-06 (sandbox of renderers) and J-PV-07 (write confinement and cache)."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from .j_render import PNG_OUT, build_case, set_behaviors, try_json
from .lib import (Box, SEAM_CONNECT_LOG, SEAM_SECCOMP, T, canary_leaks, exe_of, hexb, journey, kill_all, pids_alive, pv, run, tex_project, tree_changes,
                  tree_files, wait_until, write)

HOSTILE_ENV = {"http_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "x", "ALL_PROXY": "socks5://127.0.0.1:9",
                "DISPLAY": ":99", "WAYLAND_DISPLAY": "wayland-99", "SSH_AUTH_SOCK": "/tmp/agent.sock", "XDG_RUNTIME_DIR": "/run/user/0",
                "AIBOX_TOKEN": "x", "GH_TOKEN": "x", "GITHUB_TOKEN": "x", "ANTHROPIC_API_KEY": "x", "OPENAI_API_KEY": "x", "AWS_SECRET_ACCESS_KEY": "x"}
SET_VARS = {"PATH", "LANG", "LC_ALL", "HOME", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "GIT_OPTIONAL_LOCKS"}


def one_per_format(c) -> list[dict]:
    """One render case per format of the matrix (the first case of render-cases.json with a tool of that format)."""
    seen, out = set(), []
    gold = c.fixture("matrix/render-cases.golden.json")
    for case in c.fixture("matrix/render-cases.json")["cases"]:
        g = gold[case["id"]]
        if g["status"] in ("rendered", "fallback") and g["tool"] and g["format"] not in seen and not case.get("outcomes") and "mode" not in case:
            seen.add(g["format"])
            out.append(case)
    return out


FILTER_PROG = r'''
import ctypes, os, signal, sys
NR = {"x86_64": {"socket": 41, "socketpair": 53, "openat": 257, "execve": 59, "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427},
      "aarch64": {"socket": 198, "socketpair": 199, "openat": 56, "execve": 221, "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427}}
DOM = {"AF_UNIX": 1, "AF_INET": 2, "AF_INET6": 10, "AF_NETLINK": 16, "AF_PACKET": 17, "None": 0}
arch, name, domain, x32 = sys.argv[1:5]
libc = ctypes.CDLL(None, use_errno=True)
pid = os.fork()
if pid == 0:
    n = NR[arch][name] | (0x40000000 if x32 == "1" else 0)
    if name == "socket":
        r = libc.syscall(n, DOM[domain], 1, 0)
    elif name == "socketpair":
        sv = (ctypes.c_int * 2)()
        r = libc.syscall(n, DOM[domain], 1, 0, sv)
    elif name == "openat":
        r = libc.syscall(n, -100, b"/dev/null", 0)
    elif name == "execve":
        argv = (ctypes.c_char_p * 2)(b"/bin/true", None)
        env = (ctypes.c_char_p * 1)(None)
        r = libc.syscall(n, b"/bin/true", argv, env)
    else:
        r = libc.syscall(n, 0, 0, 0, 0, 0)
    os._exit(0 if r >= 0 else min(ctypes.get_errno(), 120))
_, st = os.waitpid(pid, 0)
if os.WIFSIGNALED(st):
    print("KILL" if os.WTERMSIG(st) in (signal.SIGSYS, signal.SIGKILL) else "SIG%d" % os.WTERMSIG(st))
else:
    print("EPERM" if os.WEXITSTATUS(st) == 1 else "ALLOW")
'''


def _status(field: str) -> str | None:
    for ln in Path("/proc/self/status").read_text().splitlines():
        if ln.startswith(field + ":"):
            return ln.split(":", 1)[1].strip()
    return None


def baseline_filters() -> int:
    """Filters the harness inherits (the gate image runs in a container with its own seccomp profile)."""
    v = _status("Seccomp_filters")
    return int(v) if v is not None else (1 if _status("Seccomp") == "2" else 0)


def filters_of(rec: dict) -> int | None:
    v = rec.get("seccompFilters")
    if v is not None:
        return int(v)
    return 1 if rec.get("seccomp") == "2" else 0


def run_filter_case(box: Box, t: T, arch: str, nr: str, domain, x32: bool, sandboxed: bool) -> str | None:
    prog = box.root / "filter_prog.py"
    prog.write_text(FILTER_PROG)
    cmd = [sys.executable, str(prog), arch, nr, str(domain), "1" if x32 else "0"]
    if sandboxed:
        r = box.preview(["sandbox-exec", "--", *cmd], timeout=30)
    else:
        r = run(cmd, env=box.env(), cwd=box.ws, timeout=30)
    return r.out.strip() or None


def filter_journey_part(t: T) -> None:
    c = pv(t)
    host = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine(), platform.machine())
    gold = c.fixture("sandbox/filter-cases.golden.json")
    box = Box(t, label="filter", seccomp="ok")
    skipped = []
    for case in c.fixture("sandbox/filter-cases.json")["cases"]:
        with t.case("filter " + case["id"]):
            if case["arch"] != host or case["arch"] not in ("x86_64", "aarch64") or (case["x32"] and host != "x86_64"):
                skipped.append(case["id"])
                continue
            got = run_filter_case(box, t, case["arch"], case["nr"], case["domain"], case["x32"], True)
            t.eq(got, gold[case["id"]], "the decision of the filter equals the golden", reqs="PV-054", actual=got)
    if skipped:
        t.note(f"filter cases not executable on {host} (another architecture, or the x32 ABI, or a 32-bit ABI; the host journey J-PV-33 covers them): {skipped}")
    with t.case("control: the same call without the filter"):
        got = run_filter_case(box, t, host, "socket", "AF_INET", False, False)
        t.check(got == "ALLOW", "(harness control) an AF_INET socket outside the filter is not refused, so the cases above can fail", reqs="PV-054", actual=got)


@journey("J-PV-06", "offline", ["PV-009", "PV-049", "PV-050", "PV-051", "PV-052", "PV-053", "PV-054", "PV-062", "PV-125", "PV-234"])
def j06(t: T) -> None:
    c = pv(t)
    sb = c.interfaces["sandbox"]
    mach = platform.machine()
    for case in one_per_format(c):
        with t.case("environment of " + case["id"]):
            box = Box(t, label=case["id"], seccomp="ok")
            box.extra.update(HOSTILE_ENV)
            p = build_case(box, case)
            set_behaviors(box, case)
            r = box.preview(["render", str(p), "--format", "json"], timeout=40)
            recs = box.records()
            if not t.check(recs, "a renderer ran", reqs="PV-050", result=r):
                continue
            rec = recs[0]
            cache = str(box.cache)
            env = rec["env"]
            t.eq(sorted(env), sorted(SET_VARS), "the renderer environment holds exactly the variables of sandbox.environment.set", reqs="PV-051", actual=sorted(env))
            # PV-R15: the seam PV_TEST_PATH is "a fake PATH root" (interfaces executables.testSeams); the test build uses it as the renderer
            # PATH, so under the seam the renderer PATH is that root. The release value is the one of sandbox.environment.set (unit-tested).
            t.eq(env.get("PATH"), str(box.fake), "PATH is the seam root PV_TEST_PATH (PV-R15)", reqs="PV-051")
            t.eq((env.get("LANG"), env.get("LC_ALL"), env.get("GIT_OPTIONAL_LOCKS")), ("C.UTF-8", "C.UTF-8", "0"), "LANG, LC_ALL, GIT_OPTIONAL_LOCKS", reqs="PV-051")
            t.eq(env.get("HOME"), cache + "/home", "HOME is <cacheRoot>/home", reqs="PV-051")
            t.eq((env.get("XDG_CACHE_HOME"), env.get("XDG_CONFIG_HOME")), (cache + "/home/.cache", cache + "/home/.config"), "XDG variables below the cache home", reqs="PV-051")
            t.check(re.fullmatch(re.escape(cache) + r"/tmp/[^/]+", env.get("TMPDIR", "")) is not None, "TMPDIR is <cacheRoot>/tmp/<renderId>", reqs="PV-051", actual=env.get("TMPDIR"))
            t.eq(rec["cwd"], env.get("TMPDIR"), "the working directory is the render's tmp directory below the cache", reqs=["PV-051", "PV-052"])
            t.eq(rec["stdin"], "/dev/null", "standard input is /dev/null", reqs="PV-051")
            t.check(rec["sid"] != os.getsid(0) and rec["pgid"] != os.getpgid(0), "the renderer has its own session and process group", reqs="PV-051", actual=(rec["sid"], rec["pgid"]))
            lim = rec["limits"]
            fmt_timeout = next(f for f in c.interfaces["formats"] if f["id"] == c.fixture("matrix/render-cases.golden.json")[case["id"]]["format"])["bounds"]["timeoutSeconds"]
            t.eq(lim, {"RLIMIT_AS": 2147483648, "RLIMIT_CPU": fmt_timeout, "RLIMIT_FSIZE": 67108864, "RLIMIT_NOFILE": 256, "RLIMIT_CORE": 0},
                 "the limits of sandbox.rlimits (CPU is the timeout of the format)", reqs="PV-052")
            t.check(not any(x in ("sh", "bash", "dash", "zsh", "busybox") for x in rec["anc"][:1]), "no shell stands between aibox-preview and the renderer", reqs="PV-050", actual=rec["anc"])
            t.eq(rec["nonewprivs"], "1", "the renderer runs with no-new-privileges (sandbox-exec)", reqs="PV-054", actual=rec["nonewprivs"])
            t.eq(filters_of(rec), baseline_filters() + 1, "the renderer holds one more seccomp filter than the harness itself (sandbox-exec)", reqs="PV-054", actual=(filters_of(rec), baseline_filters()))
            for a in rec["argv"]:
                if a.endswith(os.path.basename(str(p))):
                    t.check(a.startswith("/"), "the file argument is an absolute path", reqs="PV-050", actual=a)
            canary_leaks(t, [r.out, r.err], "output and diagnostics", "PV-062")
    # the filter and its failure
    with t.case("network attempts under the filter"):
        box = Box(t, label="net", fakes=["glow"], seccomp="ok")
        p = box.file("m.md", "# x\n")
        box.set("glow", mode="net", stdout="ok\n")
        r = box.preview(["render", str(p), "--format", "json"], timeout=40)
        res = try_json(r) or {}
        rec = (box.records("glow") or [{}])[0]
        t.eq(rec.get("inet"), 1, "socket(AF_INET) inside a renderer fails with EPERM", reqs="PV-054", result=r)
        t.eq(rec.get("unix"), 0, "socket(AF_UNIX) inside a renderer succeeds", reqs="PV-054")
        t.eq(rec.get("io_uring"), 1, "io_uring_setup fails with EPERM", reqs="PV-054")
        if mach == "x86_64":
            t.eq(rec.get("x32"), 1, "an x32-ABI socket call fails with EPERM", reqs="PV-054")
        else:
            t.note(f"x32 attempt not issued on {mach}: it exists on x86-64 only; the host journey J-PV-33 covers it")
        t.check("sandbox_network_filter_unavailable" not in [f["id"] for f in res.get("findings", [])], "no filter finding where the filter is installed", reqs="PV-054")
        t.check(res.get("status") in ("rendered", "fallback"), "the render still works", reqs="PV-054")
    with t.case("filter unavailable (PV_TEST_SECCOMP=fail)"):
        box = Box(t, label="nofilter", fakes=["glow"], seccomp="fail")
        p = box.file("m.md", "# x\n")
        box.set("glow", stdout="ok\n")
        r = box.preview(["render", str(p), "--format", "json"], timeout=40)
        res = try_json(r) or {}
        t.check(r.exit == 0 and res.get("status") in ("rendered", "fallback"), "the render still succeeds", reqs="PV-054", result=r)
        t.eq([f["id"] for f in res.get("findings", [])].count("sandbox_network_filter_unavailable"), 1, "the result carries sandbox_network_filter_unavailable", reqs="PV-054", result=r)
        rec = (box.records("glow") or [{}])[0]
        t.eq(filters_of(rec), baseline_filters(), "no filter is installed on the renderer (the same count of filters as the harness itself)", reqs="PV-054", actual=(filters_of(rec), baseline_filters()))
        r = box.preview(["check", "--format", "json"])
        doc = try_json(r) or {}
        t.eq([f["id"] for f in doc.get("findings", [])].count("sandbox_network_filter_unavailable"), 1, "check reports the finding exactly once", reqs=["PV-049", "PV-054"], result=r)
        t.eq((doc.get("sandbox") or {}).get("networkFilter"), False, "check says networkFilter false", reqs="PV-049")
        box2 = Box(t, label="withfilter", seccomp="ok")
        doc2 = try_json(box2.preview(["check", "--format", "json"])) or {}
        t.eq((doc2.get("sandbox") or {}).get("networkFilter"), True, "check says networkFilter true where the filter installs", reqs="PV-049")
        t.check("sandbox_network_filter_unavailable" not in [f["id"] for f in doc2.get("findings", [])], "and has no finding", reqs="PV-049")
    # timeouts: the process group, SIGTERM ignored
    for mode, label in (("fork", "a renderer that sleeps and forks"), ("ignore_term", "a renderer that ignores SIGTERM")):
        with t.case(label):
            box = Box(t, label="to-" + mode, fakes=["pdftoppm"])
            p = box.file("p.pdf", b"%PDF-1.7\n")
            box.set("pdftoppm", mode=mode)
            t0 = time.monotonic()
            r = box.preview(["render", str(p), "--format", "json"], timeout=45)
            dt = time.monotonic() - t0
            res = try_json(r) or {}
            t.check("timeout" in [f["id"] for f in res.get("findings", [])], "timeout is reported", reqs="PV-053", result=r)
            t.check(9 <= dt <= 14, "the renderer is stopped at the timeout of the format (10 s) plus the kill delay", reqs="PV-053", actual=round(dt, 1))
            pids = [x["pid"] for x in box.records()] + [x["child"] for x in box.records(fn=".children.jsonl")]
            t.check(wait_until(lambda: not pids_alive(pids), 2), "the renderer and its child are gone one second after the kill", reqs="PV-053", actual=pids_alive(pids))
            kill_all(pids_alive(pids))
            t.check(res.get("status") in ("fallback", "card"), "the chain continues after the timeout", reqs="PV-053")
    # hostile names
    names = ["-rf", "a b", "a;b", "n\nl", "d" * 150 + "/" + "f" * 150 + ".md"]
    for n in names:
        with t.case("name " + repr(n[:20])):
            box = Box(t, label="name", fakes=["glow"])
            p = box.file(n if "/" in n or n.endswith(".md") else n + ".md", "# " + (box.canary or "") + "\n")
            box.set("glow", stdout="ok\n")
            r = box.preview(["render", str(p), "--format", "json"])
            recs = box.records("glow")
            t.check(len(recs) == 1 and recs[0]["argv"][-1] == str(p), "the hostile name is passed as one absolute argument", reqs="PV-050", actual=[x["argv"][-1] for x in recs], result=r)
            canary_leaks(t, [r.err], "diagnostics", "PV-062")
    filter_journey_part(t)
    # no sockets of aibox itself: strace and the connect log
    st = t.tools.strace
    if not st:
        t.missing("strace", "the gate image carries strace; pass --strace or put it on PATH", "PV-009")
    else:
        box = Box(t, label="strace", fakes=["glow", "tmux"], seccomp="ok")
        p = box.file("m.md", "# x\n")
        box.set("glow", stdout="ok\n")
        tex_project(box, {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        log = box.root / "connect.log"
        cmds = [("aibox_preview", ["render", str(p)], None), ("aibox_preview", ["check", "--format", "json"], None), ("aibox_tex", ["list", "--format", "json"], None),
                ("aibox_tex", ["check", "--format", "json"], None), ("aibox_copy", [], b"hello")]
        for key, args, stdin in cmds:
            with t.case(f"strace {key} {' '.join(args[:1])}"):
                out = box.root / f"strace-{key}-{args[0] if args else 'x'}.txt"
                env = box.env({SEAM_CONNECT_LOG: str(log), "TMUX": None})
                r = run([st, "-f", "-qq", "-e", "trace=socket,connect,socketpair", "-o", str(out), exe_of(t, key), *args], env=env, cwd=box.ws, stdin=stdin, timeout=60)
                body = out.read_text() if out.exists() else None
                if not t.check(body is not None, "strace ran and wrote its trace", reqs="PV-009", result=r):
                    continue
                bad = [ln for ln in body.splitlines() if re.search(r"socket(pair)?\((AF_(?!UNIX|LOCAL)\w+|\d+)", ln) and "AF_UNIX" not in ln and "AF_LOCAL" not in ln and "= -1" not in ln]
                conn = [ln for ln in body.splitlines() if ln.lstrip().split(" ", 1)[-1].startswith("connect(") and "AF_UNIX" not in ln and "sa_family=AF_UNIX" not in ln]
                t.eq(bad, [], "no socket call of a family other than AF_UNIX", reqs="PV-009", result=r)
                t.eq(conn, [], "no connect to a network address", reqs="PV-009")
        if log.exists():
            body = log.read_text()
            t.check(not re.search(r"AF_INET|AF_INET6|AF_NETLINK|AF_PACKET|connect", body, re.I) or "AF_UNIX" in body and not re.search(r"AF_INET|AF_INET6|AF_NETLINK|AF_PACKET", body),
                    "the connect log of the executables holds no network socket and no connect", reqs="PV-009", actual=body[:300])


# ------------------------------------------------------------------------------------------------------ J-PV-07

def snapshot(*roots: Path) -> dict:
    out = {}
    for r in roots:
        for k, v in tree_files(r).items():
            out[f"{r.name}/{k}"] = v
    return out


@journey("J-PV-07", "offline", ["PV-055", "PV-056", "PV-057", "PV-127", "PV-233"])
def j07(t: T) -> None:
    c = pv(t)
    box = Box(t, label="confine", fakes=["glow", "bat", "chafa", "resvg", "rsvg-convert", "gs", "pdftoppm", "mutool", "pdftotext", "ffmpeg", "ffprobe", "7z", "csvlook", "in2csv", "sqlite3", "less"])
    for tl in ("resvg", "rsvg-convert", "gs", "pdftoppm", "mutool", "ffmpeg"):
        box.set(tl, png=True)
    outside = box.root / "outside"
    outside.mkdir()
    write(outside / "keep.txt", "x")
    cases = one_format_cases(c)
    paths = []
    for case in cases:
        paths.append((case, build_case(box, case, installed=[])))
    box.cache.parent.mkdir(parents=True, exist_ok=True)
    before = snapshot(box.ws, box.home, outside)
    # every format, view, tree, cache prune
    for case, p in paths:
        with t.case("render " + case["id"]):
            r = box.preview(render_args(case, p), timeout=45)
            t.check(r.exit == 0, "render succeeds", reqs="PV-055", result=r)
    with t.case("view, tree, cache prune"):
        for args in (["view", str(box.ws / "readme.md")], ["tree", str(box.ws)], ["cache", "prune"], ["cache", "status"]):
            box.preview(args, extra={"PAGER": "cat"}, timeout=40)
    after = snapshot(box.ws, box.home, outside)
    changed = tree_changes(before, after)
    cache_rel = f"{box.home.name}/{box.cache.relative_to(box.home)}"
    stray = [k for k in changed if not (k == cache_rel or k.startswith(cache_rel + "/") or any(cache_rel.startswith(k + "/") for _ in [0]))]
    t.eq(stray, [], "the only paths that changed are below the cache root (and its parents were created)", reqs="PV-055", actual=stray[:10])
    # modes and names
    ents = box.cache / "e"
    if t.check(ents.is_dir(), "the cache holds entries below <root>/e", reqs="PV-056"):
        t.eq(stat.S_IMODE(box.cache.stat().st_mode), 0o700, "the cache root has mode 0700", reqs="PV-056")
        t.eq(stat.S_IMODE(ents.stat().st_mode), 0o700, "the entries directory has mode 0700", reqs="PV-056")
        for f in sorted(ents.iterdir()):
            t.check(re.fullmatch(r"[0-9a-f]{32}\.[a-z0-9]+", f.name) is not None, f"entry {f.name} is named by the key formula", reqs="PV-056")
            t.eq(stat.S_IMODE(f.lstat().st_mode), 0o600, f"entry {f.name} has mode 0600", reqs="PV-056")
        t.check(not [f for f in ents.iterdir() if "tmp" in f.name or f.name.startswith(".")], "no temporary name remains in the cache", reqs="PV-056")
    tmpd = box.cache / "tmp"
    t.check(not tmpd.exists() or not list(tmpd.iterdir()), "the temporary render directories are deleted at the end of a render", reqs="PV-057")
    # aibox-tex confinement
    with t.case("aibox-tex build"):
        tb = Box(t, label="texconf", fakes=["latexmk", "pdflatex"])
        tex_project(tb, {"engine": "pdflatex", "documents": [{"name": "a", "source": "doc/a.tex"}, {"name": "b", "source": "b.tex"}]})
        outside2 = tb.root / "outside"
        write(outside2 / "k", "x")
        b0 = snapshot(tb.ws, tb.home, outside2)
        r = tb.tex(["build", "--project", str(tb.ws)], timeout=90)
        a0 = snapshot(tb.ws, tb.home, outside2)
        ch = tree_changes(b0, a0)
        bad = [k for k in ch if not k.startswith(f"{tb.ws.name}/.latex-cache")]
        t.check(r.exit == 0, "the build succeeds", reqs="PV-127", result=r)
        t.eq(bad, [], "aibox-tex wrote nothing outside <cache_dir>", reqs=["PV-127", "PV-055"], actual=bad[:10])
    # symbolic link root, foreign owner
    for kind in ("symlink", "foreign owner"):
        with t.case("cache root: " + kind):
            b = Box(t, label="root-" + kind.split()[0], fakes=["glow", "resvg", "pdftoppm"])
            b.set("resvg", png=True)
            b.set("pdftoppm", png=True)
            elsewhere = b.root / "elsewhere"
            elsewhere.mkdir()
            b.cache.parent.mkdir(parents=True, exist_ok=True)
            if kind == "symlink":
                b.cache.symlink_to(elsewhere)
            else:
                b.cache.mkdir()
                if os.geteuid() == 0:
                    os.chown(b.cache, 65534, 65534)
                else:
                    t.note("not root: the foreign owner case cannot be built here")
                    continue
            md = b.file("m.md", "# x\n")
            sv = b.file("d.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>")
            r1 = b.preview(["render", str(md), "--format", "json"], timeout=30)
            r2 = b.preview(["render", str(sv), "--format", "json"], timeout=30)
            pf = b.file("d.pdf", b"%PDF-1.7\n")
            r3 = b.preview(["render", str(pf), "--format", "json"], timeout=30)
            j1, j2, j3 = try_json(r1) or {}, try_json(r2) or {}, try_json(r3) or {}
            t.check("cache_unavailable" in [f["id"] for f in j1.get("findings", [])], "cache_unavailable is reported for a text render", reqs="PV-056", result=r1)
            t.check(j1.get("status") in ("rendered", "fallback") and (j1.get("output") or {}).get("kind") == "text", "a text render still works without a cache", reqs="PV-056", result=r1)
            # PV-R16: "image kinds as the card" is read on the chain: an image renderer needs the cache (cache_unavailable: "image output is
            # unavailable"); the render then continues with the rest of the chain, which for svg is the text head (a text kind) and for a PDF with
            # no text tool is the card.
            t.check((j2.get("output") or {}).get("kind") in ("text", "card"), "an svg render yields no image output without a cache", reqs="PV-056", result=r2)
            t.eq((j3.get("status"), (j3.get("output") or {}).get("kind")), ("card", "card"), "an image render (a PDF with only the image renderer installed) is the card", reqs="PV-056", result=r3)
            t.eq(sorted(os.listdir(elsewhere)), [], "nothing was written through the link", reqs="PV-056")
            if kind == "foreign owner":
                t.eq(sorted(os.listdir(b.cache)), [], "nothing was written to the foreign directory", reqs="PV-056")
            t.eq(b.records("resvg") + b.records("pdftoppm"), [], "no image renderer was started without a cache", reqs="PV-056")
    # pruning and clear
    with t.case("prune and clear"):
        b = Box(t, label="prune", fakes=["glow"])
        e = b.cache / "e"
        os.makedirs(e, mode=0o700)
        os.chmod(b.cache, 0o700)
        now = 1_700_000_000
        for i in range(2100):
            f = e / f"{i:032x}.txt"
            f.write_bytes(b"x")
            os.chmod(f, 0o600)
            os.utime(f, (now + i, now + i))
        for i in range(3):
            f = e / f"{'f' * 31}{i}.png"
            with open(f, "wb") as fh:
                fh.truncate(120 * 1024 * 1024)
            os.chmod(f, 0o600)
            os.utime(f, (now + 5000 + i, now + 5000 + i))
        sentinel = b.cache.parent / "other.txt"
        write(sentinel, "keep")
        home_keep = b.home / "keep.txt"
        write(home_keep, "keep")
        md = b.file("m.md", "# x\n")
        b.preview(["render", str(md), "--format", "json"], timeout=30)
        names = sorted(f.name for f in e.iterdir())
        total = sum(f.stat().st_size for f in e.iterdir())
        t.check(len(names) <= 2000, "the cache is pruned to at most 2000 entries", reqs="PV-057", actual=len(names))
        t.check(total <= 268435456, "and to at most 268435456 bytes", reqs="PV-057", actual=total)
        t.check(f"{'f' * 31}2.png" in names, "the most recently modified entries are kept", reqs="PV-057")
        t.check(f"{0:032x}.txt" not in names, "the least recently modified entries are deleted first", reqs="PV-057")
        r = b.preview(["cache", "clear"])
        t.check(r.exit == 0 and not any(b.cache.iterdir()) if b.cache.exists() else r.exit == 0, "cache clear deletes everything below the root", reqs="PV-057", result=r)
        t.check(sentinel.exists() and home_keep.exists() and md.exists(), "and nothing else", reqs="PV-057")
    with t.case("old temporary render directories"):
        b = Box(t, label="oldtmp", fakes=["glow"])
        old = b.cache / "tmp" / "oldrender"
        os.makedirs(old, mode=0o700)
        os.chmod(b.cache, 0o700)
        os.utime(old, (time.time() - 7200, time.time() - 7200))
        md = b.file("m.md", "# x\n")
        b.preview(["render", str(md), "--format", "json"], timeout=30)
        t.check(not old.exists(), "a temporary render directory older than one hour is deleted at the start of a render", reqs="PV-057")


def render_args(case, p):
    from .j_render import render_args as ra
    return ra(case, p)


def one_format_cases(c) -> list[dict]:
    cases = one_per_format(c)
    cases.append({"id": "readme", "path": "/w/readme.md", "headHex": "232048656c6c6f", "installed": []})
    return cases
