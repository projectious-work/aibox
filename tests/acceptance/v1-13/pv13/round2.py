"""Permanent tests of the verification round 2 (reviews/v113-verify-r2.md). Like hardening.py they run the RELEASE build of the product with
real processes; each case that shows a hazard has a control, and each mutant of round 2 (X2, X3, X4, X5, X8, X11, X14) is caught by one of them
(mutants/run_mutants.py, ids `R2-*`)."""

from __future__ import annotations

import json as _json
import os
import signal
import struct
import subprocess
import time
from pathlib import Path

from .hardening import (clean_env, dead_within, finish, git, in_namespace, jpeg_with_big_app1, need_namespace, popen, read_pid, release_bin, sh,
                        tex_box_release)
from .lib import T, wait_until


def git_round2(t: T, reqs=("PV-231", "PV-079", "PV-060")) -> None:
    exe = release_bin(t, "aibox-preview")
    need_namespace(t, t.tmp("ns"))
    base = t.tmp("g2").resolve()
    home = base / "home"
    (home / ".cache").mkdir(parents=True)
    repo = base / "repo"
    repo.mkdir()
    git(["init", "-q", "-b", "main", "."], repo, home)
    (repo / "a.txt").write_text("a\n")
    git(["add", "a.txt"], repo, home)
    git(["commit", "-q", "-m", "x"], repo, home)
    (repo / "a.txt").write_text("b\n")
    fakes = base / "fakes"
    fakes.mkdir()

    with t.case("X2: configuration in the environment of the caller never reaches git"):
        # the repository itself is clean (no program in its configuration); its .gitattributes selects a filter that only the CALLER's
        # environment defines, through GIT_CONFIG_COUNT or through GIT_CONFIG_GLOBAL (the `-c` of the helper overrides core.fsmonitor and
        # core.hooksPath, not a filter driver)
        fr = base / "frepo"
        fr.mkdir()
        git(["init", "-q", "-b", "main", "."], fr, home)
        (fr / ".gitattributes").write_text("f.txt filter=x\n")
        (fr / "f.txt").write_text("one\n")
        git(["add", "."], fr, home)
        git(["commit", "-q", "-m", "first"], fr, home)
        (fr / "f.txt").write_text("two\n")   # the same size: git must read the content, and run the filter, to see the change
        gcfg = base / "global.cfg"
        for label in ("GIT_CONFIG_COUNT", "GIT_CONFIG_GLOBAL"):
            marker = base / f"PWNED-{label}"
            marker.unlink(missing_ok=True)
            if label == "GIT_CONFIG_COUNT":
                inject = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "filter.x.clean", "GIT_CONFIG_VALUE_0": f"touch {marker}; cat"}
            else:
                gcfg.write_text(f"[filter \"x\"]\n\tclean = touch {marker}; cat\n")
                inject = {"GIT_CONFIG_GLOBAL": str(gcfg)}
            env = {**os.environ, **inject, "HOME": str(home)}
            subprocess.run(["git", "status", "--short"], cwd=fr, env=env, capture_output=True, timeout=60)
            t.check(marker.exists(), f"control ({label}): plain git runs the filter that the environment names", reqs=list(reqs), actual="marker absent: the attack does not work here")
            marker.unlink(missing_ok=True)
            rc, out, err, _ = finish(popen([exe, "git-status", "--short", "."], env=clean_env(home, inject), cwd=fr), 60)
            t.check(rc == 0 and b" M f.txt" in out, f"({label}) git-status shows the status", reqs=list(reqs), actual=(rc, out[:80], err[:200]))
            t.check(not marker.exists(), f"({label}) git-status started no program named by the environment of the caller", reqs=list(reqs), actual="marker exists")

    with t.case("X3: a git that does not end is stopped at the limit (5 s)"):
        pidf = base / "git.pid"
        sh(fakes / "git", f"echo $$ > {pidf}\nexec sleep 40\n")
        env = clean_env(home)
        p = popen(in_namespace([exe, "git-status", "--short", "."], fakes, env), env=env, cwd=repo)
        rc, out, err, secs = finish(p, 20)
        pid = read_pid(pidf, 1)
        t.check(pid is not None, "the fake git started", reqs=list(reqs), actual="no pid file: the test proves nothing")
        t.check(rc == 1 and 3 <= secs < 12, "git-status ends with 1 near the 5 s limit", reqs=list(reqs), actual=(rc, round(secs, 1), err[:200]))
        t.check(pid is not None and dead_within([pid], 3), "the git process is gone", reqs=list(reqs), actual=pid)

    with t.case("X4: what git prints is sanitized"):
        sh(fakes / "git", "printf ' M a\\033]0;title\\007b\\033[31mred\\033[0m\\302\\233x\\n'\n")
        env = clean_env(home)
        rc, out, err, _ = finish(popen(in_namespace([exe, "git-status", "--short", "."], fakes, env), env=env, cwd=repo), 30)
        t.check(rc == 0 and b"\x1b" not in out and b"\x07" not in out and b"\xc2\x9b" not in out, "no escape, bell or C1 byte reaches the terminal", reqs=list(reqs), actual=(rc, out[:120], err[:100]))
        rc, out, err, _ = finish(popen(in_namespace([exe, "git-status", "--short", "--color", "."], fakes, env), env=env, cwd=repo), 30)
        t.check(rc == 0 and b"\x1b]0;" not in out and b"\x07" not in out and b"\xc2\x9b" not in out and b"\x1b[31m" in out, "with --color only SGR passes", reqs=list(reqs), actual=(rc, out[:120]))

    with t.case("F8: repositories that people have show their status"):
        wt = base / "wt"
        git(["worktree", "add", "-q", str(wt), "-b", "other"], repo, home)
        (wt / "a.txt").write_text("changed\n")
        sub = base / "super"
        sub.mkdir()
        git(["init", "-q", "-b", "main", "."], sub, home)
        (sub / "f.txt").write_text("1\n")
        git(["add", "."], sub, home)
        git(["commit", "-q", "-m", "s"], sub, home)
        git(["-c", "protocol.file.allow=always", "submodule", "add", "-q", str(repo), "m"], sub, home)
        (sub / "m" / "a.txt").write_text("sub changed\n")
        sp = base / "sparse"
        git(["clone", "-q", str(repo), str(sp)], base, home)
        git(["sparse-checkout", "init", "--cone"], sp, home)
        for label, d in (("a linked worktree", wt), ("a submodule directory", sub / "m"), ("a sparse checkout", sp), ("the main checkout of a repository with a worktree", repo)):
            rc, out, err, _ = finish(popen([exe, "git-status", "--short", "."], env=clean_env(home), cwd=d), 60)
            t.check(rc == 0, f"{label}: the status is shown", reqs=list(reqs), actual=(rc, out[:80], err[:200]))


def preview_round2(t: T, reqs=("PV-033", "PV-041", "PV-234", "PV-112", "PV-060")) -> None:
    exe = release_bin(t, "aibox-preview")
    need_namespace(t, t.tmp("ns"))
    base = t.tmp("p2").resolve()
    home = base / "home"
    (home / ".cache").mkdir(parents=True)
    ws = base / "ws"
    ws.mkdir()
    fakes = base / "fakes"
    fakes.mkdir()
    tmpdir = home / ".cache" / "aibox" / "preview" / "tmp"

    def left(prefix: str) -> list[str]:
        return [d.name for d in tmpdir.glob(prefix + "*")] if tmpdir.exists() else []

    with t.case("X14: SIGHUP of a render stops the renderer and ends with 129"):
        (ws / "a.md").write_text("# t\n")
        for sig, code in ((signal.SIGHUP, 129), (signal.SIGINT, 130)):
            pf = base / "glow.pid"
            pf.unlink(missing_ok=True)
            sh(fakes / "glow", f"echo $$ > {pf}\nexec sleep 60\n")
            env = clean_env(home)
            p = popen(in_namespace([exe, "render", str(ws / "a.md"), "--format", "json"], fakes, env), env=env, cwd=ws)
            tool = read_pid(pf, 10)
            t.check(tool is not None, f"the renderer started ({sig.name})", reqs=list(reqs), actual="no pid file: the test proves nothing")
            p.send_signal(sig)
            rc, out, err, secs = finish(p, 15)
            t.check(rc == code and secs < 4, f"{sig.name} ends the render with {code}", reqs=list(reqs), actual=(rc, round(secs, 1), err[:200]))
            t.check(tool is not None and dead_within([tool], 3), f"the renderer is gone ({sig.name})", reqs=list(reqs), actual=tool)
            t.eq(left(""), [], f"no tmp/<renderId> stays ({sig.name})", reqs=list(reqs))

    with t.case("X5: a signal ends a watch that is inside a render (also SIGHUP)"):
        (ws / "w.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        sh(fakes / "timg", "exit 0\n")
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            mp = base / "mutool.pid"
            mp.unlink(missing_ok=True)
            sh(fakes / "mutool", f"echo $$ > {mp}\nexec sleep 60\n")
            env = clean_env(home)
            p = popen(in_namespace([exe, "watch", str(ws / "w.pdf")], fakes, env), env=env, cwd=ws)
            tool = read_pid(mp, 10)
            t.check(tool is not None, f"the renderer of the watch started ({sig.name})", reqs=list(reqs), actual="no pid file: the test proves nothing")
            p.send_signal(sig)
            rc, out, err, secs = finish(p, 30)
            t.check(rc == 0 and secs < 4, f"watch ends with 0 within 4 s ({sig.name})", reqs=list(reqs), actual=(rc, round(secs, 1), err[:200]))
            t.check(tool is not None and dead_within([tool], 3), f"the renderer is stopped ({sig.name})", reqs=list(reqs), actual=tool)
            t.eq(left("watch-"), [], f"tmp/watch-<pid> is removed ({sig.name})", reqs=list(reqs))

    with t.case("F3: view removes its directory and stops the renderer and the pager on a signal"):
        (ws / "v.md").write_text("# view\n")
        for sig, code in ((signal.SIGTERM, 143), (signal.SIGHUP, 129), (signal.SIGINT, 130)):
            gp = base / "glow.pid"
            gp.unlink(missing_ok=True)
            sh(fakes / "glow", f"echo $$ > {gp}\nexec sleep 60\n")
            env = clean_env(home)
            p = popen(in_namespace([exe, "view", str(ws / "v.md")], fakes, env), env=env, cwd=ws)
            tool = read_pid(gp, 10)
            t.check(tool is not None, f"the renderer of the view started ({sig.name})", reqs=list(reqs), actual="no pid file: the test proves nothing")
            time.sleep(0.3)
            t.check(bool(left("view-")), "control: the view has its directory while it renders", reqs=list(reqs), actual=left(""))
            p.send_signal(sig)
            rc, out, err, secs = finish(p, 20)
            t.check(rc == code and secs < 5, f"{sig.name} ends the view with {code}", reqs=list(reqs), actual=(rc, round(secs, 1), err[:200]))
            t.check(tool is not None and dead_within([tool], 3), f"the renderer is gone ({sig.name})", reqs=list(reqs), actual=tool)
            t.eq(left("view-"), [], f"tmp/view-<pid> is removed ({sig.name})", reqs=list(reqs))
        # the pager
        sh(fakes / "glow", "echo '# done'\n")
        pp = base / "pager.pid"
        pp.unlink(missing_ok=True)
        sh(fakes / "pg", f"echo $$ > {pp}\ncat >/dev/null\nexec sleep 60\n")
        env = clean_env(home, {"PAGER": "pg"})
        p = popen(in_namespace([exe, "view", str(ws / "v.md")], fakes, env), env=env, cwd=ws)
        pager = read_pid(pp, 10)
        t.check(pager is not None, "the pager of the view started", reqs=list(reqs), actual="no pid file: the test proves nothing")
        p.send_signal(signal.SIGTERM)
        rc, out, err, secs = finish(p, 20)
        t.check(rc == 143 and secs < 5, "SIGTERM ends a view that is in its pager with 143", reqs=list(reqs), actual=(rc, round(secs, 1)))
        t.check(pager is not None and dead_within([pager], 3), "the pager is stopped", reqs=list(reqs), actual=pager)
        t.eq(left("view-"), [], "tmp/view-<pid> is removed", reqs=list(reqs))



def pixel_round2(t: T, reqs=("PV-033", "PV-041", "PV-060")) -> None:
    exe = release_bin(t, "aibox-preview")
    need_namespace(t, t.tmp("ns"))
    base = t.tmp("px2").resolve()
    home = base / "home"
    (home / ".cache").mkdir(parents=True)
    ws = base / "ws"
    ws.mkdir()
    fakes = base / "fakes"
    fakes.mkdir()
    with t.case("X11: a small JPEG with a large EXIF block is displayed (its size is found beyond 4096 bytes)"):
        sh(fakes / "chafa", "cat >/dev/null 2>&1\necho rendered\n")
        sh(fakes / "timg", "exit 0\n")
        (ws / "exif.jpg").write_bytes(jpeg_with_big_app1(100, 100))
        env = clean_env(home)
        rc, out, err, _ = finish(popen(in_namespace([exe, "render", str(ws / "exif.jpg"), "--format", "json"], fakes, env), env=env, cwd=ws), 60)
        try:
            d = _json.loads(out)
        except ValueError:
            d = {}
        ids = [f.get("id") for f in d.get("findings", [])]
        t.check(d.get("status") == "rendered" and "pixel_limit" not in ids, "a 100 x 100 JPEG with a 60 kB APP1 block is rendered", reqs=list(reqs), actual=(rc, d.get("status"), ids, err[:100]))


    with t.case("F10: a watch whose directory was pruned renders again"):
        (ws / "p.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        calls = base / "timg.calls"
        calls.unlink(missing_ok=True)
        sh(fakes / "mutool", 'while [ $# -gt 0 ]; do [ "$1" = -o ] && { shift; o=$1; }; shift; done\nprintf PNG > "$o"\n')
        sh(fakes / "timg", f"echo drawn >> {calls}\n")
        env = clean_env(home)
        p = popen(in_namespace([exe, "watch", str(ws / "p.pdf")], fakes, env), env=env, cwd=ws)

        def drawn() -> int:
            return len(calls.read_text().split()) if calls.exists() else 0
        t.check(wait_until(lambda: drawn() >= 1, 15, 0.1), "the first render drew the frame", reqs=list(reqs), actual=drawn())
        for d in (tmpdir.glob("watch-*") if tmpdir.exists() else []):   # what a prune of another render does to an old directory
            subprocess.run(["rm", "-rf", str(d)])
        (ws / "p.pdf").write_bytes(b"%PDF-1.4\n% changed\n%%EOF\n")
        t.check(wait_until(lambda: drawn() >= 2, 15, 0.1), "after the directory was removed the changed file is rendered again", reqs=list(reqs), actual=drawn())
        p.send_signal(signal.SIGTERM)
        finish(p, 10)

    with t.case("F12: no control byte of an option or of an editor name reaches the terminal"):
        evil = "\x1b]52;c;QUFB\x07\x9b31m"
        env = clean_env(home, {"EDITOR": evil.replace(" ", "") + "nosuch-editor"})
        (ws / "e.txt").write_text("x\n")
        rc, out, err, _ = finish(popen([exe, "edit", str(ws / "e.txt")], env=env, cwd=ws), 30)
        t.check(rc == 1 and err.strip() != b"" and b"\x1b" not in err + out and b"\x07" not in err + out and b"\x9b" not in err + out and "\u009b".encode() not in err + out,
                "edit with an editor that does not exist: one clean line and exit 1", reqs=list(reqs), actual=(rc, err[:200]))


def tmux_round2(t: T, reqs=("PV-076", "PV-050", "PV-060")) -> None:
    """F9: a directory named like a tmux style opens in itself (real tmux with an attached client)."""
    import pty
    import shutil
    from .lib import MissingInput
    exe = release_bin(t, "aibox-preview")
    tmux = shutil.which("tmux")
    if not tmux:
        raise MissingInput("tmux", "the real tmux of the gate image")
    with t.case("F9: directories `#[fg=red]x` and `##[x` open in themselves"):
        w = t.tmp("f9").resolve()
        (w / "bin").mkdir()
        sh(w / "bin" / "vim", f'echo "$PWD" > {w}/vimcwd\nsleep 1\n')
        sock = f"pvf9{os.getpid()}"
        env = {"PATH": f"{w}/bin:/usr/bin:/bin", "HOME": str(w), "TERM": "xterm-256color", "EDITOR": "vim", "LANG": "C.UTF-8"}
        for name in ("#[fg=red]x", "##[x", "a#b"):
            d = w / name
            d.mkdir(parents=True)
            (d / "f.txt").write_text("x\n")
            (w / "vimcwd").unlink(missing_ok=True)
            pid, fd = pty.fork()
            if pid == 0:
                os.execvpe(tmux, [tmux, "-L", sock, "-f", "/dev/null", "new-session", "-x", "120", "-y", "30", "sh"], env)
            try:
                time.sleep(1.0)
                q = str(d).replace("'", "'\\''")
                subprocess.run([tmux, "-L", sock, "send-keys", "-t", "0", f"cd '{q}' && {exe} edit f.txt", "Enter"], env=env, capture_output=True)
                time.sleep(2.5)
            finally:
                subprocess.run([tmux, "-L", sock, "kill-server"], env=env, capture_output=True)
                try:
                    os.close(fd)
                    os.waitpid(pid, os.WNOHANG)
                except (OSError, ChildProcessError):
                    pass
            cwd = (w / "vimcwd").read_text().strip() if (w / "vimcwd").exists() else None
            t.eq(cwd, str(d), f"the popup opens in the directory {name!r}", reqs=list(reqs))


def server_round2(t: T, reqs=("PV-179", "PV-185", "PV-186", "PV-175", "PV-176")) -> None:
    """F13: <root>/preview that is a symbolic link out of the root is not followed (the manifest is not read through it)."""
    from .j_server import Srv, make_root, request
    from .lib import Box, pv
    doc = pv(t).fixture("server/cases.json")
    release = release_bin(t, "aibox-pdf-server")
    saved = t.tools.aibox_pdf_server
    t.tools.aibox_pdf_server = release
    try:
        box = Box(t, label="srvr2", seccomp=None)
        root = make_root(box, doc)
        name = doc["manifest"]["documents"][0]["name"]
        with t.case("F13: the directory <root>/preview is a link out of the root"):
            srv = Srv(t, root, label="srvr2a")
            try:
                r = request(srv.port, f"GET /documents/{name} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
                t.check(r["status"] == 200, "control: with a real directory the document is served", reqs=list(reqs), actual=r["status"])
            finally:
                srv.stop()
            outside = box.root / "outside-preview"
            (root / "preview").rename(outside)
            (root / "preview").symlink_to(outside)
            srv = Srv(t, root, label="srvr2b")
            try:
                r = request(srv.port, f"GET /documents/{name} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
                t.check(r["status"] != 200, "a manifest below a linked preview directory is not used", reqs=list(reqs), actual=r["status"])
            finally:
                srv.stop()
    finally:
        t.tools.aibox_pdf_server = saved


def tex_round2(t: T, reqs=("PV-124", "PV-127", "PV-236")) -> None:
    exe = release_bin(t, "aibox-tex")
    box, bin_, env = tex_box_release(t, "r2t")
    with t.case("F12: an unknown option with control bytes prints none"):
        for opt in ("--\x1b]52;c;QUFB\x07x", "--\x1b[31mred", "--\u009bq"):
            rc, out, err, _ = finish(popen([exe, "list", opt], env=env, cwd=box.ws), 30)
            t.check(rc == 2 and b"\x1b" not in err + out and b"\x07" not in err + out and "\u009b".encode() not in err + out and b"\x9b" not in err + out, f"unknown option {opt!r}: exit 2 and no raw control byte", reqs=list(reqs), actual=(rc, err[:200]))
    with t.case("X8: a stage PDF over the size bound is not published"):
        (box.ws / "a.tex").write_text("x\n")
        eng = ('for a in "$@"; do case "$a" in -outdir=*) o=${a#-outdir=};; esac; done\nmkdir -p "$o"\n'
               "printf '%%PDF-1.4\\n' > \"$o/a.pdf\"\ntruncate -s 600M \"$o/a.pdf\"\nprintf '\\n%%%%EOF\\n' >> \"$o/a.pdf\"\n")
        sh(bin_ / "latexmk", eng)
        rc, out, err, secs = finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 120)
        try:
            d = _json.loads(out)
        except ValueError:
            d = {}
        doc = (d.get("documents") or [{}])[0]
        pub = box.ws / ".latex-cache" / "a" / "a.pdf"
        t.check(rc == 1 and doc.get("status") == "failed" and not doc.get("published") and not pub.exists(), "a 600 MiB PDF is not published (the bound is 512 MiB)", reqs=list(reqs), actual=(rc, doc.get("status"), pub.exists(), err[:100]))
        # control: a small PDF of the same engine is published
        sh(bin_ / "latexmk", eng.replace("truncate -s 600M \"$o/a.pdf\"\n", ""))
        rc, out, err, _ = finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 60)
        t.check(rc == 0 and pub.exists(), "control: a small PDF of the same engine is published", reqs=list(reqs), actual=(rc, err[:100]))


HOOKS: dict[str, list] = {
    "J-PV-08": [git_round2],
    "J-PV-06": [preview_round2],
    "J-PV-10": [tmux_round2],
    "J-PV-05": [pixel_round2],
    "J-PV-18": [server_round2],
    "J-PV-15": [tex_round2],
}
