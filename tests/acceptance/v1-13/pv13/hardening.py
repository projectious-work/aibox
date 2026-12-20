"""Permanent tests of the verification round 1 (reviews/v113-verify-r1.md): every blocking and major finding runs here against the RELEASE
build of the product (no -tags pvtest; its seams are ignored) with real processes: real git, real tmux, real Yazi, real signals.

Where the finding needs a renderer that the gate image does not hold, the release `aibox-preview` runs in a private mount namespace
(`unshare -Urm`, tmpfs over /usr/local/bin) that holds a small shell program with the name of the renderer: the release build looks for
renderers on the fixed PATH only, so this is the one way to put a program there without writing to the gate image. Where the namespace
cannot be made the case fails with `missing input` (never a pass).

Each case that shows a hazard has a CONTROL: the same attack without the protection (plain git, plain tmux, a plain pipe wait) must show the
marker or the delay, otherwise the test does not prove anything and fails.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

from .lib import MissingInput, T, kill_all, pids_alive, wait_until, write

RELEASE: dict[str, str] = {}


def release_bin(t: T, name: str) -> str:
    """`go build` of ./cmd/<name> WITHOUT any build tag, once per process (the Go build cache makes the second one cheap)."""
    if name in RELEASE and os.path.exists(RELEASE[name]):
        return RELEASE[name]
    go = t.tools.go
    if not go:
        raise MissingInput("go", "the release build of the product needs the Go toolchain (gate image)")
    out = t.tmp("release") / name
    env = {**os.environ, "CGO_ENABLED": "0"}
    p = subprocess.run([go, "build", "-trimpath", "-o", str(out), f"./cmd/{name}"], cwd=release_src(t), env=env, capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        raise MissingInput(f"release build of {name}", p.stderr[-300:])
    RELEASE[name] = str(out)
    return str(out)


def release_src(t: T) -> str:
    """The sources of the release build: the tree under test, or (mutation runs, mutants/run_mutants.py) the mutated copy."""
    return os.environ.get("PV_V113_RELEASE_SRC") or str(t.tools.repo)


def has_no_seam(path: str) -> bool:
    return b"PV_TEST_" not in Path(path).read_bytes()


def clean_env(home: Path, extra: dict | None = None, path: str | None = None) -> dict[str, str]:
    e = {"PATH": path or "/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "XDG_CACHE_HOME": str(home / ".cache"), "XDG_CONFIG_HOME": str(home / ".config"),
         "LANG": "C.UTF-8", "TERM": "xterm-256color"}
    e.update(extra or {})
    return e


def sh(path: Path, body: str) -> Path:
    write(path, "#!/bin/sh\n" + body)
    os.chmod(path, 0o755)
    return path


def popen(argv, *, env, cwd, stdin=None, new_session=True) -> subprocess.Popen:
    return subprocess.Popen(argv, env=env, cwd=str(cwd), stdin=stdin or subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=new_session)


def finish(p: subprocess.Popen, limit: float):
    """(exit, stdout, stderr, seconds) or (None, ..) after the limit (the process group is killed)."""
    t0 = time.monotonic()
    try:
        out, err = p.communicate(timeout=limit)
        return p.returncode, out, err, time.monotonic() - t0
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            p.kill()
        out, err = p.communicate()
        return None, out, err, time.monotonic() - t0


NS_SCRIPT = 'mount -t tmpfs tmpfs /usr/local/bin && cp -p "$PV_FAKES"/* /usr/local/bin/ && exec "$@"'


def in_namespace(argv: list[str], fakes: Path, env: dict[str, str]) -> list[str]:
    """argv run where /usr/local/bin holds the programs of `fakes` (the release build's fixed PATH finds them there)."""
    env["PV_FAKES"] = str(fakes)
    return ["unshare", "-Urm", "sh", "-c", NS_SCRIPT, "sh", *argv]


def need_namespace(t: T, tmp: Path) -> None:
    probe = subprocess.run(["unshare", "-Urm", "sh", "-c", "mount -t tmpfs tmpfs /usr/local/bin && echo ok"], capture_output=True, text=True, timeout=30)
    if probe.stdout.strip() != "ok":
        raise MissingInput("unshare -Urm", "a private mount namespace is needed to put renderers on the fixed PATH of the release build: " + probe.stderr[-200:])


def alive(pid: int) -> bool:
    return bool(pids_alive([pid]))


def read_pid(path: Path, limit: float = 5.0) -> int | None:
    end = time.monotonic() + limit
    while time.monotonic() < end:
        try:
            s = path.read_text().strip()
            if s:
                return int(s)
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    return None


# ------------------------------------------------------------------------------------------------------ B1: git-status (PV-231)

def git(args: list[str], cwd: Path, home: Path, **kw):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "LANG": "C.UTF-8",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", *args], cwd=str(cwd), env=env, capture_output=True, text=True, timeout=60, **kw)


def hostile_repos(root: Path, home: Path) -> dict[str, tuple[Path, Path]]:
    """name -> (repo, marker). Each repository runs `touch <marker>` from its own .git/config when plain `git status` reads it."""
    out = {}
    for name in ("fsmonitor", "filter", "include", "filter-attr-in-info"):
        repo = root / name
        repo.mkdir(parents=True)
        marker = root / f"PWNED-{name}"
        git(["init", "-q", "."], repo, home)
        (repo / "f.txt").write_text("one\n")
        git(["add", "f.txt"], repo, home)
        git(["commit", "-q", "-m", "first"], repo, home)
        if name == "fsmonitor":
            git(["config", "core.fsmonitor", f"touch {marker}; false"], repo, home)
        elif name == "filter":
            (repo / ".gitattributes").write_text("f.txt filter=x\n")
            git(["config", "filter.x.clean", f"touch {marker}; cat"], repo, home)
            (repo / "f.txt").write_text("two\n")  # the same size as "one\n": git must read the content (and run the filter) to see the change
        elif name == "include":
            (repo / ".git" / "extra.cfg").write_text(f"[core]\n\tfsmonitor = touch {marker}; false\n")
            git(["config", "include.path", "extra.cfg"], repo, home)
        else:
            # the attribute file of the repository itself (.git/info/attributes) with a filter that the config defines
            (repo / ".git" / "info").mkdir(exist_ok=True)
            (repo / ".git" / "info" / "attributes").write_text("f.txt filter=y\n")
            git(["config", "filter.y.clean", f"touch {marker}; cat"], repo, home)
            (repo / "f.txt").write_text("two\n")
        out[name] = (repo, marker)
    return out


def git_safety(t: T, reqs=("PV-231", "PV-079", "PV-060")) -> None:
    """B1: `aibox-preview git-status` (the one reader that the plugins and the keys g s / g c use) runs no program that a repository names."""
    exe = release_bin(t, "aibox-preview")
    t.check(has_no_seam(exe), "the executable under test is the release build (no PV_TEST_ string)", reqs=list(reqs))
    with t.case("B1: a repository whose own configuration names a program"):
        root = t.tmp("b1")
        home = root / "home"
        home.mkdir()
        repos = hostile_repos(root / "repos", home)
        for name, (repo, marker) in repos.items():
            # CONTROL: plain git runs the program
            git(["status", "--short"], repo, home)
            t.check(marker.exists(), f"control ({name}): plain `git status` runs the program of the repository", reqs=list(reqs), actual="marker absent: the attack does not work here")
            marker.unlink(missing_ok=True)
            p = popen([exe, "git-status", "--short", "--with-branch", "--color", "--ignored", "--all-untracked", "."], env=clean_env(home), cwd=repo)
            rc, out, err, _ = finish(p, 60)
            t.check(not marker.exists(), f"({name}) git-status runs no program of the repository", reqs=list(reqs), actual=f"marker {marker.name} exists")
            if name == "fsmonitor":   # version 3: core.fsmonitor may stand in the configuration, the command line of the helper overrides it
                t.check(rc == 0 and b"?? " not in err and err == b"", "(fsmonitor) git-status shows the status and starts nothing (the override wins)", reqs=list(reqs), actual=(rc, out[:80], err[:200]))
            else:
                t.check(rc == 5 and out == b"" and err.rstrip().endswith(b")"), f"({name}) git-status refuses with exit 5, nothing on standard output and one line ending with the refusal id", reqs=list(reqs), actual=(rc, out[:80], err[:200]))
            # the same through render of the directory (the tree reads no git)
            p = popen([exe, "render", str(repo), "--format", "json"], env=clean_env(home), cwd=root)
            finish(p, 60)
            t.check(not marker.exists(), f"({name}) render of the directory runs no program of the repository", reqs=list(reqs))
    with t.case("B1: repositories that are safe"):
        root = t.tmp("b1ok")
        home = root / "home"
        home.mkdir()
        repo = root / "r"
        repo.mkdir()
        git(["init", "-q", "-b", "main", "."], repo, home)
        (repo / "a.txt").write_text("a\n")
        git(["add", "a.txt"], repo, home)
        git(["commit", "-q", "-m", "x"], repo, home)
        (repo / "b.txt").write_text("b\n")
        rc, out, err, _ = finish(popen([exe, "git-status", "--short", "--with-branch", "."], env=clean_env(home), cwd=repo), 60)
        t.check(rc == 0 and b"## main" in out and b"?? b.txt" in out, "a repository with no program in its configuration is read (branch and untracked file)", reqs=list(reqs), actual=(rc, out, err[:200]))
        rc, out, err, _ = finish(popen([exe, "git-status", "--short", "."], env=clean_env(home), cwd=root), 60)
        t.check(rc == 1 and out == b"", "a directory that is not in a repository gives exit 1 and prints nothing", reqs=list(reqs), actual=(rc, out, err[:200]))


# ------------------------------------------------------------------------------------------------------ B2: tmux formats in the popup directory (PV-076)

def tmux_edit(t: T, reqs=("PV-076", "PV-050", "PV-060")) -> None:
    """B2: a directory named `#(touch ...)` runs nothing when `aibox-preview edit` opens the popup; real tmux with an attached client."""
    import pty
    exe = release_bin(t, "aibox-preview")
    tmux = shutil.which("tmux")
    if not tmux:
        raise MissingInput("tmux", "the real tmux of the gate image")
    with t.case("B2: real tmux, directory named like a tmux format"):
        w = t.tmp("b2").resolve()
        (w / "bin").mkdir()
        d = w / f"#(touch {w}/PWNED)"
        d.mkdir(parents=True)
        (d / "f.txt").write_text("x\n")
        sh(w / "bin" / "vim", f'echo "$PWD" > {w}/vimcwd\nsleep 1\n')
        sock = f"pvb2{os.getpid()}"
        env = {"PATH": f"{w}/bin:/usr/bin:/bin", "HOME": str(w), "TERM": "xterm-256color", "EDITOR": "vim", "LANG": "C.UTF-8"}

        def with_client(send: str) -> None:
            pid, fd = pty.fork()
            if pid == 0:
                os.execvpe(tmux, [tmux, "-L", sock, "-f", "/dev/null", "new-session", "-x", "120", "-y", "30", "sh"], env)
            try:
                time.sleep(1.0)
                subprocess.run([tmux, "-L", sock, "send-keys", "-t", "0", send, "Enter"], env=env, capture_output=True)
                time.sleep(2.5)
            finally:
                subprocess.run([tmux, "-L", sock, "kill-server"], env=env, capture_output=True)
                try:
                    os.close(fd)
                except OSError:
                    pass
                try:
                    os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    pass

        quoted = str(d).replace("'", "'\\''")
        # CONTROL: the popup with the raw directory name
        with_client(f"tmux display-popup -E -d '{quoted}' true")
        t.check((w / "PWNED").exists(), "control: tmux expands a format in the -d value of display-popup", reqs=list(reqs), actual="no marker: the attack does not work here")
        (w / "PWNED").unlink(missing_ok=True)
        with_client(f"cd '{quoted}' && {exe} edit f.txt")
        t.check(not (w / "PWNED").exists(), "aibox-preview edit runs no command named by the directory", reqs=list(reqs))
        cwd = (w / "vimcwd").read_text().strip() if (w / "vimcwd").exists() else None
        t.eq(cwd, str(d), "the popup opens in the directory of the file (the name is not interpreted)", reqs=list(reqs))
        # a link: the popup opens in the directory of the real file and edits the real path (PV-076)
        (w / "vimcwd").unlink(missing_ok=True)
        sh(w / "bin" / "vim", f'echo "$PWD" > {w}/vimcwd\necho "$@" > {w}/vimargs\nsleep 1\n')
        real_dir = w / "real"
        real_dir.mkdir()
        (real_dir / "target.txt").write_text("x\n")
        link_dir = w / "links"
        link_dir.mkdir()
        (link_dir / "l.txt").symlink_to(real_dir / "target.txt")
        with_client(f"cd '{link_dir}' && {exe} edit l.txt")
        t.eq(((w / "vimcwd").read_text().strip() if (w / "vimcwd").exists() else None, (w / "vimargs").read_text().strip() if (w / "vimargs").exists() else None),
             (str(real_dir), str(real_dir / "target.txt")), "edit of a link opens the real directory and the real path", reqs=list(reqs))


# ------------------------------------------------------------------------------------------------------ B1 in real Yazi (PV-231, PV-032)

def yazi_hover(t: T, reqs=("PV-231", "PV-032", "PV-079", "PV-060")) -> None:
    """B1 as the review found it: the cursor moves onto a directory whose .git/config names a program, in the REAL Yazi of the pin with the
    configuration and plugins of the Feature and the release aibox-preview. The helper is wrapped by a script that logs its calls, so the case
    proves that the plugins reached the helper (and not that they were never run)."""
    from .j_vim_yazi import find_assets, tmux_screen
    exe = release_bin(t, "aibox-preview")
    yz, tm = shutil.which("yazi"), shutil.which("tmux")
    if not (yz and tm):
        raise MissingInput("yazi and tmux", "the real Yazi of the pin and tmux (gate image)")
    with t.case("B1: real Yazi, hover and keys on a hostile repository"):
        y = find_assets(t) / "yazi"
        work = t.tmp("b1y").resolve()
        cfg, state, bind, proj, home = work / "cfg", work / "state", work / "bin", work / "proj", work / "home"
        for d in (state, bind, proj, home):
            d.mkdir()
        shutil.copytree(y, cfg)
        log = work / "helper.log"
        sh(bind / "aibox-preview", f'echo "$@" >> {log}\nexec {exe} "$@"\n')
        repos = hostile_repos(proj / "r", home)
        sock = f"pvb1y{os.getpid()}"
        env = {"PATH": f"{bind}:/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "YAZI_CONFIG_HOME": str(cfg), "XDG_STATE_HOME": str(state),
               "XDG_CACHE_HOME": str(work / "cache"), "TERM": "xterm-256color", "LANG": "C.UTF-8"}

        def session(cwd: Path, keys: list[str]) -> str:
            subprocess.run([tm, "-L", sock, "kill-server"], capture_output=True)
            envs = " ".join(f"{k}={json.dumps(v)}" for k, v in env.items())
            subprocess.run([tm, "-L", sock, "-f", "/dev/null", "new-session", "-d", "-x", "140", "-y", "40", f"cd {cwd} && env {envs} {yz}"], check=True, capture_output=True)
            try:
                time.sleep(3.0)
                screen = tmux_screen(sock)
                for k in keys:
                    subprocess.run([tm, "-L", sock, "send-keys", k], capture_output=True)
                    time.sleep(1.5)
                    screen += "\n" + tmux_screen(sock)
                time.sleep(1.0)
            finally:
                subprocess.run([tm, "-L", sock, "kill-server"], capture_output=True)
            return screen

        # hover: the parent of the hostile repositories lists them as directories; the cursor visits each of them
        screen = session(proj / "r", ["j", "j", "j"])
        calls = log.read_text() if log.exists() else ""
        t.check("git-status" in calls, "the plugins reached the helper `aibox-preview git-status` while the cursor visited the directories", reqs=list(reqs), actual=calls[:300])
        for name, (repo, marker) in repos.items():
            t.check(not marker.exists(), f"hovering the directory {name} ran no program of its repository", reqs=list(reqs))
        # the keys g s and g c inside each hostile repository
        for name, (repo, marker) in repos.items():
            screen = session(repo, ["g", "s", "q", "g", "c", "q"])
            t.check(not marker.exists(), f"the keys g s and g c inside {name} ran no program of the repository", reqs=list(reqs))
        # control: the same repositories with plain git do run their program (so the markers above could have appeared)
        for name, (repo, marker) in repos.items():
            git(["status", "--short"], repo, home)
            t.check(marker.exists(), f"control ({name}): plain git runs the program of the repository", reqs=list(reqs))


# ------------------------------------------------------------------------------------------------------ B3, M4: descendants and parent death (PV-053, PV-125, PV-234)

def plain_wait_seconds(script: Path) -> float:
    """CONTROL: a plain pipe wait (what the product did before) holds as long as a descendant keeps the pipe."""
    t0 = time.monotonic()
    subprocess.run(["sh", str(script)], capture_output=True, timeout=120)
    return time.monotonic() - t0


def dead_within(pids: list[int], limit: float) -> bool:
    return wait_until(lambda: not pids_alive(pids), limit, 0.1)


def preview_descendants(t: T, reqs=("PV-053", "PV-033", "PV-234", "PV-125")) -> None:
    exe = release_bin(t, "aibox-preview")
    need_namespace(t, t.tmp("ns"))
    base = t.tmp("b3p").resolve()
    home = base / "home"
    (home / ".cache").mkdir(parents=True)
    ws = base / "ws"
    ws.mkdir()
    (ws / "a.md").write_text("# title\n")
    fakes = base / "fakes"
    fakes.mkdir()
    pf, cf = base / "tool.pid", base / "child.pid"

    def render_cmd(extra_env=None):
        env = clean_env(home, extra_env)
        return in_namespace([exe, "render", str(ws / "a.md"), "--format", "json"], fakes, env), env

    with t.case("B3: a renderer that exits and leaves a descendant in a new session that holds the pipes"):
        sh(fakes / "glow", f'echo $$ > {pf}\nsetsid sleep 8 &\necho $! > {cf}\necho "# rendered"\n')
        sh(base / "plain.sh", f'sh {fakes}/glow\n')
        ctrl = plain_wait_seconds(base / "plain.sh")
        t.check(ctrl >= 7, "control: a plain wait on the pipe lasts as long as the descendant (>= 7 s)", reqs=list(reqs), actual=round(ctrl, 1))
        cmd, env = render_cmd()
        t0 = time.monotonic()
        rc, out, err, secs = finish(popen(cmd, env=env, cwd=ws), 60)
        t.check(rc == 0 and secs < 5, "the render ends within 5 s although the descendant holds the pipes", reqs=list(reqs), actual=(rc, round(secs, 1), err[:200]))
        pid = read_pid(cf, 1)
        t.check(pid is not None and dead_within([pid], 3), "the descendant of the renderer does not survive the render", reqs=list(reqs), actual=pid)

    with t.case("B3: a renderer that hangs, with a descendant in a new session: the time limit holds"):
        sh(fakes / "glow", f'echo $$ > {pf}\nsetsid sleep 60 &\necho $! > {cf}\nexec sleep 60\n')
        for f in (pf, cf):
            f.unlink(missing_ok=True)
        cmd, env = render_cmd()
        rc, out, err, secs = finish(popen(cmd, env=env, cwd=ws), 60)
        t.check(rc is not None and secs < 16, "the render ends at its limit (10 s) and not when the descendant ends", reqs=list(reqs), actual=(rc, round(secs, 1)))
        pids = [p for p in (read_pid(pf, 1), read_pid(cf, 1)) if p]
        t.check(len(pids) == 2 and dead_within(pids, 3), "the renderer and its descendant are gone", reqs=list(reqs), actual=pids)

    with t.case("M4: SIGTERM and SIGKILL of the render"):
        for f in (pf, cf):
            f.unlink(missing_ok=True)
        cmd, env = render_cmd()
        p = popen(cmd, env=env, cwd=ws)
        tool, child = read_pid(pf), read_pid(cf)
        t.check(tool is not None and child is not None, "the renderer started", reqs=list(reqs))
        t0 = time.monotonic()
        p.send_signal(signal.SIGTERM)
        rc, out, err, secs = finish(p, 10)
        t.check(rc == 128 + 15 and secs < 3, "SIGTERM ends the render with 143 within 3 s", reqs=list(reqs), actual=(rc, round(secs, 1)))
        t.check(dead_within([x for x in (tool, child) if x], 3), "the renderer and its descendant die with it", reqs=list(reqs), actual=(tool, child))
        left = [d.name for d in (home / ".cache" / "aibox" / "preview" / "tmp").glob("*")] if (home / ".cache/aibox/preview/tmp").exists() else []
        t.eq(left, [], "no directory of the render stays below tmp/", reqs=list(reqs))
        for f in (pf, cf):
            f.unlink(missing_ok=True)
        cmd, env = render_cmd()
        p = popen(cmd, env=env, cwd=ws)
        tool, child = read_pid(pf), read_pid(cf)
        p.kill()
        finish(p, 10)
        t.check(tool is not None and dead_within([tool], 3), "SIGKILL of the render: the renderer (its child) dies with it (parent-death signal)", reqs=list(reqs), actual=tool)
        if child:
            kill_all([child])


def tex_box_release(t: T, label: str):
    """(box, env) of a project with one document `a`; the engine is a shell program on PATH (the release build searches PATH)."""
    from .lib import Box, tex_project
    box = Box(t, label=label, seccomp=None)
    tex_project(box, {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
    bin_ = box.root / "bin"
    bin_.mkdir(exist_ok=True)
    env = clean_env(box.home, {"PATH": f"{bin_}:/usr/bin:/bin"})
    sh(bin_ / "pdflatex", "exit 0\n")      # `have` finds the engine; latexmk (the program of each case) is the one that is run
    return box, bin_, env


def tex_descendants(t: T, reqs=("PV-125", "PV-053", "PV-124")) -> None:
    exe = release_bin(t, "aibox-tex")
    box, bin_, env = tex_box_release(t, "b3t")
    pf, cf = box.root / "eng.pid", box.root / "child.pid"
    with t.case("B3: an engine that exits and leaves a descendant that holds the pipes"):
        sh(bin_ / "latexmk", f'echo $$ > {pf}\nsetsid sleep 8 &\necho $! > {cf}\nexit 0\n')
        sh(box.root / "plain.sh", f'sh {bin_}/latexmk\n')
        ctrl = plain_wait_seconds(box.root / "plain.sh")
        t.check(ctrl >= 7, "control: a plain wait on the pipe lasts as long as the descendant (>= 7 s)", reqs=list(reqs), actual=round(ctrl, 1))
        cf.unlink(missing_ok=True)
        rc, out, err, secs = finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 60)
        t.check(rc is not None and secs < 5, "the build ends within 5 s although the descendant holds the pipes", reqs=list(reqs), actual=(rc, round(secs, 1)))
        pid = read_pid(cf, 1)
        t.check(pid is not None and dead_within([pid], 3), "the descendant of the engine does not survive the build", reqs=list(reqs), actual=pid)
    with t.case("B3: an engine that hangs with a descendant in a new session: --timeout 10 holds"):
        sh(bin_ / "latexmk", f'echo $$ > {pf}\nsetsid sleep 60 &\necho $! > {cf}\nexec sleep 60\n')
        for f in (pf, cf):
            f.unlink(missing_ok=True)
        rc, out, err, secs = finish(popen([exe, "build", "--project", str(box.ws), "--timeout", "10", "--format", "json"], env=env, cwd=box.ws), 60)
        t.check(rc is not None and secs < 20, "the build ends near its limit (10 s), not after the descendant", reqs=list(reqs), actual=(rc, round(secs, 1)))
        pids = [p for p in (read_pid(pf, 1), read_pid(cf, 1)) if p]
        t.check(len(pids) == 2 and dead_within(pids, 3), "the engine and its descendant are gone", reqs=list(reqs), actual=pids)
    with t.case("M4: SIGHUP and SIGTERM of the build stop the engine"):
        for sig, code in ((signal.SIGHUP, 129), (signal.SIGTERM, 143)):
            for f in (pf, cf):
                f.unlink(missing_ok=True)
            p = popen([exe, "build", "--project", str(box.ws), "--timeout", "600", "--format", "json"], env=env, cwd=box.ws)
            eng, child = read_pid(pf), read_pid(cf)
            t.check(eng is not None, f"the engine started ({sig.name})", reqs=list(reqs))
            p.send_signal(sig)
            rc, out, err, secs = finish(p, 15)
            t.check(rc == code and secs < 8, f"{sig.name} ends the build with {code}", reqs=list(reqs), actual=(rc, round(secs, 1)))
            t.check(dead_within([x for x in (eng, child) if x], 3), f"the engine and its descendant die with the build ({sig.name})", reqs=list(reqs), actual=(eng, child))


# ------------------------------------------------------------------------------------------------------ aibox-tex: M1, M2, M5, M6, M7, M8, m2

ENGINE = """#!/bin/sh
for a in "$@"; do case "$a" in -outdir=*) o=${a#-outdir=};; esac; done
mkdir -p "$o"
%s
"""
PDF = "printf '%%PDF-1.4\\n%%%%EOF\\n' > \"$o/a.pdf\"; echo 'Output written'"


def tex_edges(t: T, reqs=("PV-124", "PV-125", "PV-127", "PV-128", "PV-131", "PV-132", "PV-187", "PV-238")) -> None:
    import json as _json
    from .lib import Box, tex_project
    exe = release_bin(t, "aibox-tex")

    with t.case("M1: two watches started together on a fresh cache"):
        failed = []
        for n in range(6):
            box, bin_, env = tex_box_release(t, f"m1-{n}")
            sh(bin_ / "latexmk", ENGINE % PDF)
            ps = [popen([exe, "watch", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws) for _ in range(2)]
            time.sleep(2.0)
            codes = [p.poll() for p in ps]
            if any(c is not None for c in codes):
                failed.append((n, codes))
            for p in ps:
                if p.poll() is None:
                    p.send_signal(signal.SIGTERM)
                finish(p, 10)
        t.check(not failed, "both watches stay running in 6 of 6 starts on a fresh cache", reqs=list(reqs), actual=failed)

    with t.case("M2: two builds of one document at the same time"):
        box, bin_, env = tex_box_release(t, "m2")
        sh(bin_ / "latexmk", ENGINE % ("sleep 1.5; " + PDF))
        ps = [popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws) for _ in range(2)]
        res = [finish(p, 60) for p in ps]
        t.check(all(r[0] == 0 for r in res), "both builds end with exit 0 (one waits for the other's lock)", reqs=list(reqs), actual=[(r[0], r[2][:200]) for r in res])
        pdf = box.ws / ".latex-cache" / "a" / "a.pdf"
        t.check(pdf.exists() and pdf.read_bytes().startswith(b"%PDF-"), "the published PDF is a PDF", reqs=list(reqs))

    with t.case("M5: the engine leaves a FIFO where the PDF should be"):
        box, bin_, env = tex_box_release(t, "m5")
        sh(bin_ / "latexmk", ENGINE % 'rm -f "$o/a.pdf"; mkfifo "$o/a.pdf"; echo done')
        rc, out, err, secs = finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 30)
        t.check(rc is not None and rc != 0 and secs < 10, "the build fails at once and does not block on the FIFO", reqs=list(reqs), actual=(rc, round(secs, 1), out[:200]))
        pdf = box.ws / ".latex-cache" / "a" / "a.pdf"
        t.check(not pdf.exists() or stat.S_ISREG(pdf.lstat().st_mode), "no FIFO is published as the PDF", reqs=list(reqs))

    with t.case("M6: links in the cache point out of the project"):
        box, bin_, env = tex_box_release(t, "m6")
        sh(bin_ / "latexmk", ENGINE % PDF)
        victims = {}
        outside = box.root / "outside"
        outside.mkdir()
        for rel in (".latex-cache/logs/a.build.log", ".latex-cache/a/.a.pdf.tmp", ".latex-cache/state/a.json", ".latex-cache/preview/documents.json"):
            v = outside / rel.replace("/", "_")
            v.write_text("VICTIM\n")
            victims[rel] = v
            link = box.ws / rel
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(v)
        # CONTROL: a plain write through such a link changes the file that it points to
        probe = outside / "probe"
        probe.write_text("VICTIM\n")
        (outside / "probe-link").symlink_to(probe)
        with open(outside / "probe-link", "w") as fh:
            fh.write("changed\n")
        t.check(probe.read_text() == "changed\n", "control: a plain write through a link changes the file it points to", reqs=list(reqs))
        rc, out, err, secs = finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 60)
        t.check(all(v.read_text() == "VICTIM\n" for v in victims.values()), "no file outside the project is changed by the build", reqs=list(reqs), actual={k: v.read_text() for k, v in victims.items()})

    with t.case("A2, A18, A14: atomic publication, atomic state files, private directories"):
        box, bin_, env = tex_box_release(t, "a2")
        sh(bin_ / "latexmk", ENGINE % PDF)
        os.umask(0o022)
        finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 60)
        cache = box.ws / ".latex-cache"
        watched = [cache / "a" / "a.pdf", cache / "state" / "a.json", cache / "preview" / "documents.json", cache / "logs" / "a.build.log"]
        before = {p: p.stat().st_ino for p in watched}
        finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 60)
        after = {p: p.stat().st_ino for p in watched}
        t.check(all(before[p] != after[p] for p in watched), "the PDF, the state, the manifest and the log are replaced by rename, not rewritten in place", reqs=list(reqs), actual={p.name: (before[p], after[p]) for p in watched})
        modes = {d: stat.S_IMODE((cache / d).stat().st_mode) for d in ("logs", "state", "texmf-var", "texmf-config")}
        t.check(all(m == 0o700 for m in modes.values()), "logs, state, texmf-var and texmf-config are mode 0700", reqs=list(reqs), actual={k: oct(v) for k, v in modes.items()})

    with t.case("A3: an engine that exits 0 and leaves something that is not a PDF"):
        box, bin_, env = tex_box_release(t, "a3")
        sh(bin_ / "latexmk", ENGINE % PDF)
        finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 60)
        good = (box.ws / ".latex-cache/a/a.pdf").read_bytes()
        sh(bin_ / "latexmk", ENGINE % "echo 'not a pdf' > \"$o/a.pdf\"")
        rc, out, err, _ = finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 60)
        t.check((box.ws / ".latex-cache/a/a.pdf").read_bytes() == good, "the last good PDF stays published", reqs=list(reqs), actual=(box.ws / ".latex-cache/a/a.pdf").read_bytes()[:40])
        t.check(rc not in (None, 0), "the build does not report success", reqs=list(reqs), actual=(rc, out[:200]))

    with t.case("m3: an included file deleted while a build runs makes watch build once more"):
        box, bin_, env = tex_box_release(t, "m3")
        counter = box.root / "builds.count"
        sh(bin_ / "latexmk", ENGINE % (f'echo x >> {counter}; n=$(wc -l < {counter}); [ "$n" = 2 ] && sleep 3\n'
                                        'printf "PWD %s\\nINPUT a.tex\\nINPUT inc.tex\\n" "$PWD" > "$o/a.fls"\n' + PDF))
        write(box.ws / "inc.tex", "included\n")
        p = popen([exe, "watch", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws)

        def builds() -> int:
            try:
                return len(counter.read_text().splitlines())
            except OSError:
                return 0
        try:
            t.check(wait_until(lambda: builds() >= 1, 20), "the first build ran", reqs=list(reqs), actual=builds())
            time.sleep(1.5)
            os.utime(box.ws / "a.tex", None)
            (box.ws / "a.tex").write_text((box.ws / "a.tex").read_text() + "% changed\n")
            t.check(wait_until(lambda: builds() >= 2, 15), "a change of the source starts the second build", reqs=list(reqs), actual=builds())
            (box.ws / "inc.tex").unlink()
            t.check(wait_until(lambda: builds() >= 3, 15), "the deletion during that build makes a third build follow", reqs=list(reqs), actual=builds())
        finally:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
            finish(p, 10)

    with t.case("M7: clean --project X with AIBOX_WORKSPACE naming another project"):
        a, abin, aenv = tex_box_release(t, "m7a")
        b, bbin, benv = tex_box_release(t, "m7b")
        for bx, bb in ((a, abin), (b, bbin)):
            sh(bb / "latexmk", ENGINE % PDF)
        for bx, e in ((a, aenv), (b, benv)):
            finish(popen([exe, "build", "--project", str(bx.ws), "--format", "json"], env=e, cwd=bx.ws), 60)
        t.check((a.ws / ".latex-cache/a/a.pdf").exists() and (b.ws / ".latex-cache/a/a.pdf").exists(), "both projects hold a built PDF", reqs=list(reqs))
        env2 = dict(benv, AIBOX_WORKSPACE=str(a.ws))
        rc, out, err, _ = finish(popen([exe, "clean", "--all", "--deep", "--project", str(b.ws), "--format", "json"], env=env2, cwd=b.ws), 30)
        t.check(not (b.ws / ".latex-cache/a/a.pdf").exists() and (a.ws / ".latex-cache/a/a.pdf").exists(), "the project that --project names is cleaned and the other one is not", reqs=list(reqs), actual=(rc, out[:200], err[:200]))

    with t.case("M8: check with a Compose file that has no services, cannot be parsed or is missing"):
        shipped = t.tools.repo / "features/src/workspace/preview/share/compose/latex-preview.compose.json"
        variants = {"no-services": "name: x\n", "unparsable": "services: [\n  : :\n", "missing": None, "ok": _json.dumps({"services": {"latex-preview": _json.loads(shipped.read_text())}})}
        for label, body in variants.items():
            box = Box(t, label=f"m8-{label}", seccomp=None)
            tex_project(box, {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]}, extra_def={"dockerComposeFile": "compose.yaml", "service": "latex-preview"})
            if body is not None:
                write(box.ws / ".devcontainer" / "compose.yaml", body)
            env = clean_env(box.home)
            rc, out, err, _ = finish(popen([exe, "check", "--project", str(box.ws)], env=env, cwd=box.ws), 30)
            text = (out + err).decode("utf-8", "replace")
            t.check("panic" not in text and "goroutine" not in text and rc != 2, f"check ({label}) does not panic", reqs=list(reqs), actual=(rc, text[:300]))
            if label == "ok":
                t.check("loopback" in text, "check (ok) states the exposure", reqs=list(reqs), actual=text[:400])
            else:
                t.check("loopback, read-only" not in text and "preview_service_absent" in text or "not determined" in text, f"check ({label}) claims no safe exposure and names the finding", reqs=list(reqs), actual=text[:400])

    with t.case("M11: the name of a Compose file that a file system controls reaches the terminal sanitized"):
        evil = "c\x1b]0;PWNED\x07x.yaml"
        box = Box(t, label="m11-compose", seccomp=None)
        tex_project(box, {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]}, extra_def={"dockerComposeFile": evil, "service": "latex-preview"})
        write(box.ws / ".devcontainer" / evil, "name: x\n")
        rc, out, err, _ = finish(popen([exe, "check", "--project", str(box.ws)], env=clean_env(box.home), cwd=box.ws), 30)
        text = out + err
        t.check(b"compose file" in text and b"\x1b" not in text and b"\x07" not in text, "the finding names the file without a control byte (no escape, no bell)", reqs=list(reqs), actual=text[:300])

    with t.case("m2: a cache directory that cannot be created"):
        box, bin_, env = tex_box_release(t, "m2c")
        sh(bin_ / "latexmk", ENGINE % PDF)
        (box.ws / ".latex-cache").write_text("a file where the directory should be\n")
        rc, out, err, _ = finish(popen([exe, "build", "--project", str(box.ws), "--format", "json"], env=env, cwd=box.ws), 30)
        try:
            doc = _json.loads(out)
        except ValueError:
            doc = {}
        t.check(rc not in (None, 0) and "cache_unavailable" in [f.get("id") for f in doc.get("findings", [])], "the build names the finding cache_unavailable", reqs=list(reqs), actual=(rc, out[:300], err[:200]))


# ------------------------------------------------------------------------------------------------------ aibox-preview: M3, M10, M11, m1, m4, m7

def jpeg_with_big_app1(w: int, h: int, app1: int = 60000) -> bytes:
    import struct
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, h, w, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", app1 + 2) + b"E" * app1 + sof + b"\xff\xd9"


def preview_edges(t: T, reqs=("PV-033", "PV-041", "PV-056", "PV-059", "PV-111", "PV-233", "PV-035", "PV-060")) -> None:
    import json as _json
    import struct
    import threading
    exe = release_bin(t, "aibox-preview")
    need_namespace(t, t.tmp("ns"))
    base = t.tmp("pe").resolve()
    home = base / "home"
    (home / ".cache").mkdir(parents=True)
    ws = base / "ws"
    ws.mkdir()
    fakes = base / "fakes"
    fakes.mkdir()
    calls = base / "calls"

    def run_ns(args, env_extra=None, cwd=ws, limit=60, stdin=None):
        env = clean_env(home, env_extra)
        return finish(popen(in_namespace([exe, *args], fakes, env), env=env, cwd=cwd), limit)

    with t.case("M3: eight renders of one file at the same time"):
        dirs = ws.parent / "m3.dirs"
        dirs.unlink(missing_ok=True)
        sh(fakes / "glow", f'pwd >> {dirs}\nsleep 0.6\necho "# rendered"\n')
        (ws / "a.md").write_text("# hi\n")
        results = [None] * 8

        def one(i):
            results[i] = run_ns(["render", str(ws / "a.md"), "--format", "json"])
        th = [threading.Thread(target=one, args=(i,)) for i in range(8)]
        [x.start() for x in th]
        [x.join() for x in th]
        docs = []
        for r in results:
            try:
                docs.append(_json.loads(r[1]))
            except ValueError:
                docs.append({})
        bad = [(d.get("status"), d.get("findings")) for d in docs if d.get("status") != "rendered"]
        t.check(not bad, "all eight renders end `rendered` (each has its own tmp/<renderId>)", reqs=list(reqs), actual=bad[:3])
        seen = dirs.read_text().split() if dirs.exists() else []
        t.check(len(seen) == 8 and len(set(seen)) == 8, "the eight renderers ran in eight different directories", reqs=list(reqs), actual=seen[:8])

    with t.case("M10: images whose pixel size is over the bound or cannot be read"):
        sh(fakes / "chafa", f'echo called >> {calls}\ncat >/dev/null 2>&1\nexit 0\n')
        sh(fakes / "timg", f'echo called >> {calls}\nexit 0\n')
        png = lambda w, h: b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0) + b"\0\0\0\0" + b"\0" * 64
        files = {"huge.png": png(0xFFFFFFFF, 0xFFFFFFFF), "wide.png": png(0xFFFFFFFF, 3), "big.jpg": jpeg_with_big_app1(30000, 30000),
                 "plain.tif": b"II*\x00\x08\x00\x00\x00" + b"\0" * 64, "zero.png": png(0, 0)}
        for name, data in files.items():
            (ws / name).write_bytes(data)
        calls.unlink(missing_ok=True)
        for name in files:
            for mode in ("auto", "image"):   # `--mode text` hands the file to chafa inside the sandbox limits; the contract has no pixel check for that step
                rc, out, err, _ = run_ns(["render", str(ws / name), "--mode", mode, "--format", "json"])
                try:
                    d = _json.loads(out)
                except ValueError:
                    d = {}
                ids = [f.get("id") for f in d.get("findings", [])]
                t.check(d.get("status") in ("card", "fallback") and "pixel_limit" in ids, f"{name} ({mode}): over the bound or unknown size gives pixel_limit", reqs=list(reqs), actual=(rc, d.get("status"), ids, err[:100]))
        t.check(not calls.exists(), "no renderer was started for any of them", reqs=list(reqs), actual=calls.read_text() if calls.exists() else "")
        (ws / "ok.png").write_bytes(png(10, 10))
        rc, out, err, _ = run_ns(["render", str(ws / "ok.png"), "--format", "json"])
        t.check(_json.loads(out).get("status") == "rendered", "control: a 10 x 10 PNG is displayed", reqs=list(reqs), actual=out[:200])

    with t.case("M11: a file name with terminal control sequences"):
        evil = "x\x1b]52;c;QUFB\x07y\x9b31m.md"
        evil_b = os.fsencode(str(ws)) + b"/" + os.fsencode(evil).replace(b"\x9b", b"\x9b") if False else None
        p = ws / evil
        p.write_text("# t\n")
        d2 = ws / "dir"
        d2.mkdir()
        (d2 / evil).write_text("z\n")
        sh(fakes / "glow", 'echo "# rendered"\n')
        for fmt in ("text", "json"):
            rc, out, err, _ = run_ns(["render", str(p), "--format", fmt])
            raw = out + err
            t.check(b"\x1b" not in raw and b"\x07" not in raw and b"\x9b" not in raw, f"render --format {fmt}: no raw control byte reaches the terminal", reqs=list(reqs), actual=raw[:200])
        for args in (["tree", str(d2)], ["tree", str(p)], ["view", str(p)], ["render", str(d2), "--format", "text"]):
            rc, out, err, _ = run_ns(args)
            raw = out + err
            t.check(b"\x1b]52" not in raw and b"\x07" not in raw and b"\x9b" not in raw, f"`{args[0]}` prints no raw control byte of the name", reqs=list(reqs), actual=raw[:200])

    with t.case("m1: a cache root outside HOME, and HOME ending in a slash"):
        outside = base / "xdg"
        outside.mkdir()
        rc, out, err, _ = run_ns(["render", str(ws / "a.md"), "--format", "json"], {"XDG_CACHE_HOME": str(outside)})
        t.check((outside / "aibox" / "preview" / "e").exists(), "XDG_CACHE_HOME outside HOME is used", reqs=list(reqs), actual=(rc, err[:200]))
        h2 = base / "home2"
        h2.mkdir()
        env = clean_env(h2, {"HOME": str(h2) + "/", "XDG_CACHE_HOME": ""})
        env.pop("XDG_CACHE_HOME")
        rc, out, err, _ = finish(popen(in_namespace([exe, "render", str(ws / "a.md"), "--format", "json"], fakes, env), env=env, cwd=ws), 60)
        t.check((h2 / ".cache" / "aibox" / "preview" / "e").exists(), "a HOME that ends in `/` gives the cache below HOME", reqs=list(reqs), actual=(rc, err[:200]))

    with t.case("m7: view of a FIFO"):
        fifo = ws / "pipe.md"
        os.mkfifo(fifo)
        rc, out, err, secs = run_ns(["view", str(fifo)], limit=15)
        t.check(rc == 4 and secs < 5, "view of a FIFO ends at once with exit 4 (it is not opened)", reqs=list(reqs), actual=(rc, round(secs, 1), err[:100]))

    with t.case("M11: view prints no raw control byte on any of its paths"):
        osc = b"\x1b]52;c;QUFB\x07"
        (ws / "esc.txt").write_bytes(b"line one " + osc + b"\x1b[2J\x9b31m end\n")
        (ws / "esc.md").write_text("# t\n")
        (ws / ("n\x1b]52;c;QQ\x07.bin")).write_bytes(bytes(range(0, 255)) * 8)
        sh(fakes / "glow", "printf '\\033]52;c;QQ\\007\\033[31mred\\033[0m\\n'\n")
        (ws / ("i\x1b]52;c;QQ\x07.png")).write_bytes(png(10, 10))
        sh(fakes / "chafa", "exit 1\n")
        for fname, what, mode in (("esc.txt", "text head", []), ("esc.md", "renderer output", []), ("i\x1b]52;c;QQ\x07.png", "card of an image", ["image"])):
            rc, out, err, _ = run_ns(["view", *mode, str(ws / fname)])
            raw = out + err
            t.check(b"\x1b]" not in raw and b"\x07" not in raw and b"\x9b" not in raw and b"\x1b[2J" not in raw, f"view ({what}): no operating-system command, bell or cursor sequence reaches the terminal", reqs=list(reqs), actual=raw[:200])
            t.check(len(raw) > 0, f"view ({what}) printed something", reqs=list(reqs))

    with t.case("A10: a renderer that never stops writing is killed at the output cap"):
        sh(fakes / "glow", "exec yes 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'\n")
        t0 = time.monotonic()
        rc, out, err, secs = run_ns(["render", str(ws / "a.md"), "--format", "json"], limit=40)
        t.check(rc is not None and secs < 6, "the render ends within 6 s (not at the 10 s time limit)", reqs=list(reqs), actual=(rc, round(secs, 1)))
        try:
            ids = [f.get("id") for f in _json.loads(out).get("findings", [])]
        except ValueError:
            ids = []
        t.check("output_truncated" in ids or "tool_failed" in ids, "the result names the cap", reqs=list(reqs), actual=ids)

    with t.case("m8: a resource limit that cannot be set stops the renderer from starting"):
        setpriv, prlimit = shutil.which("setpriv"), shutil.which("prlimit")
        if not (setpriv and prlimit) or os.geteuid() != 0:
            raise MissingInput("setpriv, prlimit and root", "to run sandbox-exec as an unprivileged user whose hard limit on open files is below the limit that sandbox-exec sets")
        # an unprivileged user cannot raise a hard limit: RLIMIT_NOFILE 64 < the 256 that sandbox-exec wants to set
        argv = [setpriv, "--reuid=65534", "--regid=65534", "--clear-groups", prlimit, "--nofile=64:64", "--", exe, "sandbox-exec", "--no-filter", "--", "/bin/echo", "STARTED"]
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30, env={"PATH": "/usr/bin:/bin"})
        t.check(p.returncode == 125 and "STARTED" not in p.stdout, "sandbox-exec ends with 125 and the renderer does not start", reqs=list(reqs), actual=(p.returncode, p.stdout, p.stderr[:200]))
        ctl = subprocess.run([setpriv, "--reuid=65534", "--regid=65534", "--clear-groups", prlimit, "--nofile=1024:1024", "--", exe, "sandbox-exec", "--no-filter", "--", "/bin/echo", "STARTED"],
                             capture_output=True, text=True, timeout=30, env={"PATH": "/usr/bin:/bin"})
        t.check(ctl.returncode == 0 and "STARTED" in ctl.stdout, "control: with a hard limit that allows it the renderer starts", reqs=list(reqs), actual=(ctl.returncode, ctl.stdout, ctl.stderr[:200]))

    with t.case("m4: SIGTERM and SIGHUP of watch while a renderer runs"):
        # the renderer of a PDF is `mutool` (watchFormats); the test proves that it STARTED (its pid file) before it signals
        (ws / "w.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        sh(fakes / "timg", "exit 0\n")
        for sig in (signal.SIGTERM, signal.SIGHUP):
            mpid = base / "mutool.pid"
            mpid.unlink(missing_ok=True)
            sh(fakes / "mutool", f"echo $$ > {mpid}\nexec sleep 30\n")
            env = clean_env(home)
            p = popen(in_namespace([exe, "watch", str(ws / "w.pdf")], fakes, env), env=env, cwd=ws)
            tool = read_pid(mpid, 10)
            t.check(tool is not None, f"the renderer (mutool) of the watch started ({sig.name})", reqs=list(reqs), actual="no pid file: the watch never ran its renderer, the test proves nothing")
            p.send_signal(sig)
            rc, out, err, secs = finish(p, 30)
            t.check(rc == 0 and secs < 4, f"watch ends with 0 within 4 s of {sig.name} although the renderer runs", reqs=list(reqs), actual=(rc, round(secs, 1), err[:200]))
            t.check(tool is not None and dead_within([tool], 3), f"the renderer is stopped, not left to its time limit ({sig.name})", reqs=list(reqs), actual=tool)
            left = list((home / ".cache" / "aibox" / "preview" / "tmp").glob("watch-*")) if (home / ".cache/aibox/preview/tmp").exists() else []
            t.eq([x.name for x in left], [], f"the directory tmp/watch-<pid> is removed ({sig.name})", reqs=list(reqs))


# ------------------------------------------------------------------------------------------------------ aibox-pdf-server: M11, M12, m5

def server_edges(t: T, reqs=("PV-179", "PV-185", "PV-186", "PV-175", "PV-176")) -> None:
    import socket
    from .j_server import Srv, make_root, request
    from .lib import Box, pv
    doc = pv(t).fixture("server/cases.json")
    release = release_bin(t, "aibox-pdf-server")
    saved = t.tools.aibox_pdf_server
    t.tools.aibox_pdf_server = release
    try:
        box = Box(t, label="srvh", seccomp=None)
        root = make_root(box, doc)
        name = doc["manifest"]["documents"][0]["name"]
        with t.case("M11: the log of the server with a hostile method and path"):
            srv = Srv(t, root, label="srvh1")
            try:
                t.check(srv.up, "the release server starts", reqs=list(reqs))
                for raw in (b"G\x1b]52;c;QUFB\x07T /health HTTP/1.1\r\nHost: localhost\r\n\r\n",
                            b"GET /\x9b31m\x1b[2J\x07x HTTP/1.1\r\nHost: localhost\r\n\r\n",
                            b"GET /%1b%5d52%3bc HTTP/1.1\r\nHost: localhost\r\n\r\n"):
                    s = socket.create_connection(("127.0.0.1", srv.port), timeout=3)
                    s.sendall(raw)
                    s.settimeout(2)
                    try:
                        s.recv(4096)
                    except OSError:
                        pass
                    s.close()
                time.sleep(0.5)
            finally:
                srv.stop()
            log = srv.err.read_bytes()
            bad = [b for b in log if (b < 0x20 and b != 0x0A) or b == 0x7F or b == 0x9B]
            t.check(bool(log.strip()), "the server wrote log lines for the requests", reqs=list(reqs), actual=log[:200])
            t.check(not bad and b"\xc2\x9b" not in log, "no control byte (C0, DEL, 0x9b, C1) reaches the log", reqs=list(reqs), actual=log[:300])
        with t.case("m5: the Host value"):
            srv = Srv(t, root, label="srvh2")
            try:
                for host, want in (("localhost:8765", 200), ("[::1]:8765", 200), ("[::1].evil.example", 403), ("localhost:evil", 403), ("::1", 403), ("localhost:123456", 403)):
                    r = request(srv.port, f"GET /health HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
                    t.check(r["status"] == want, f"Host: {host} gives {want}", reqs=list(reqs), actual=r["status"])
            finally:
                srv.stop()
        with t.case("M12: documents.json that is a link out of the root, and a FIFO"):
            outside = box.root / "outside"
            outside.mkdir(exist_ok=True)
            man = root / "preview" / "documents.json"
            (outside / "documents.json").write_text(man.read_text())
            real = man.read_text()
            man.unlink()
            man.symlink_to(outside / "documents.json")
            srv = Srv(t, root, label="srvh3")
            try:
                r = request(srv.port, f"GET /documents/{name} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
                t.check(r["status"] != 200, "a manifest that is a symbolic link is not used", reqs=list(reqs), actual=r["status"])
            finally:
                srv.stop()
            man.unlink()
            os.mkfifo(man)
            srv = Srv(t, root, label="srvh4")
            t0 = time.monotonic()
            try:
                t.check(srv.up, "the server starts although the manifest is a FIFO", reqs=list(reqs))
                r = request(srv.port, b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n", limit=5)
                t.check(r["status"] == 200, "and answers", reqs=list(reqs), actual=r["status"])
            finally:
                rc = srv.stop(wait=8)
            t.check(time.monotonic() - t0 < 10 and rc is not None, "SIGTERM stops it within 8 s", reqs=list(reqs), actual=(rc, round(time.monotonic() - t0, 1)))
            man.unlink()
            man.write_text(real)
            srv = Srv(t, root, label="srvh5")
            try:
                r = request(srv.port, f"GET /documents/{name} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
                t.check(r["status"] == 200, "control: the same manifest as a regular file is used", reqs=list(reqs), actual=r["status"])
            finally:
                srv.stop()
    finally:
        t.tools.aibox_pdf_server = saved


# ------------------------------------------------------------------------------------------------------ A1: the sandbox thread (PV-054)

def sandbox_thread(t: T, reqs=("PV-054", "PV-051")) -> None:
    """no_new_privs and the seccomp filter belong to the OS thread that installs them and survive execve only from that thread: sandbox-exec
    keeps its goroutine on one thread from the prctl to the exec. The loss of that lock fails rarely and by chance, so besides 120 runs that
    must all show the filter, the source of the executable under test is read: runtime.LockOSThread() must come before the installation."""
    import re as _re
    exe = release_bin(t, "aibox-preview")
    src = (Path(release_src(t)) / "cmd" / "aibox-preview" / "main.go").read_text()
    m = _re.search(r"func sandboxExec\(.*?\n}\n", src, _re.S)
    body = m.group(0) if m else ""
    with t.case("A1: sandbox-exec"):
        lock, install = body.find("runtime.LockOSThread()"), body.find("InstallSocketFilter()")
        t.check(0 <= lock < install, "runtime.LockOSThread() comes before the filter is installed in sandboxExec", reqs=list(reqs), actual=(lock, install))
        probe = "import socket,sys\ntry:\n    socket.socket(socket.AF_INET, socket.SOCK_STREAM)\nexcept OSError:\n    sys.exit(0)\nsys.exit(7)\n"
        py = shutil.which("python3") or "/usr/bin/python3"
        bad = 0
        for _ in range(120):
            p = subprocess.run([exe, "sandbox-exec", "--", py, "-c", probe], capture_output=True, timeout=30, env={"PATH": "/usr/bin:/bin"})
            bad += p.returncode != 0
        t.check(bad == 0, "in 120 of 120 runs the renderer starts under the socket filter", reqs=list(reqs), actual=bad)


HOOKS: dict[str, list] = {
    "J-PV-08": [git_safety],
    "J-PV-10": [tmux_edit],
    "J-PV-09": [yazi_hover],
    "J-PV-06": [preview_descendants, sandbox_thread],
    "J-PV-18": [server_edges],
    "J-PV-05": [preview_edges],
    "J-PV-15": [tex_descendants, tex_edges],
}


# the permanent tests of round 2 (pv13/round2.py) hook into the same journeys
def _merge_round2() -> None:
    from . import round2
    for jid, hooks in round2.HOOKS.items():
        HOOKS.setdefault(jid, []).extend(hooks)


_merge_round2()
