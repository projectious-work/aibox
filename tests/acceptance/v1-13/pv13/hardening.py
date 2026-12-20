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
    p = subprocess.run([go, "build", "-trimpath", "-o", str(out), f"./cmd/{name}"], cwd=str(t.tools.repo), env=env, capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        raise MissingInput(f"release build of {name}", p.stderr[-300:])
    RELEASE[name] = str(out)
    return str(out)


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


HOOKS: dict[str, list] = {
    "J-PV-08": [git_safety],
    "J-PV-10": [tmux_edit],
    "J-PV-09": [yazi_hover],
}
