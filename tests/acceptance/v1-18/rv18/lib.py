"""Shared plumbing of the V1-18 suite. The framework of V1-11 (`tw11`: contract access, journey runner, process runner, schema
validator, tree hashing) and the canary scanner of V1-07 (`v107`) are imported, not copied. This module adds the contract of
workspace-review@v3, the registry, the test root with its fake programs, the product runner, a pseudo-terminal runner, the
repository builder (the builder of the specification's own tooling, `build_repo`, which the contract names as one valid builder),
the check of what a child process was given (RV-025), and the readers of the log and of the generated files."""

from __future__ import annotations

import contextlib

import importlib.util
import json
import os
import pty
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUITE = Path(__file__).resolve().parent.parent
REPO = SUITE.parent.parent.parent
for _d in (SUITE.parent / "v1-11", SUITE.parent / "v1-07"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from tw11 import schema as jschema  # noqa: E402
from tw11.core import (ABSENT, Contract, InfrastructureError, Journey, MissingInput, Result, T, Tools, canon, jeq, run,  # noqa: E402,F401
                       run_journey, sha256_bytes, sha256_file, subst, tree_files, write)
from v107.canary import CanarySet  # noqa: E402
from v107.scanner import Scanner  # noqa: E402

from .fakes import Fakes  # noqa: E402

SPEC_REL = "docs/specs/workspace-review/v3"
SPEC_ID = "workspace-review@v3"
TW_REL = "docs/specs/terminal-workspace/v3"      # READINGS RV-R1: the contract says v2; v3 only adds background-work attention
BUILD_TAG = "rvtest"
SEAM_ROOT = "AIBOX_TEST_RV_ROOT"
SEAM_ANSWER = "AIBOX_TEST_RV_ANSWER_FILE"
TOOL_PATH = ["/usr/local/bin", "/usr/bin", "/bin"]
TIMEOUT = 60


class ReviewContract(Contract):
    def __init__(self, repo: Path):
        super().__init__(repo)
        self.spec = self.repo / SPEC_REL

    def path(self, rel: str, *, base: str = "spec") -> Path:
        p = (self.spec if base == "spec" else self.repo) / rel
        if not p.exists():
            raise MissingInput(f"{SPEC_REL}/{rel}" if base == "spec" else rel)
        return p

    def tw(self, rel: str) -> Any:
        p = self.repo / TW_REL / rel
        if not p.exists():
            raise MissingInput(f"{TW_REL}/{rel}")
        return json.loads(p.read_text())

    def ext(self, rel: str) -> Any:
        p = self.repo / "docs/specs" / rel
        if not p.exists():
            raise MissingInput(f"docs/specs/{rel}")
        return json.loads(p.read_text())

    @property
    def doctor_ids(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {"enforced": [], "reported": [], "notEnforced": []}
        for s in self.interfaces["boundary"]["statements"]:
            out[s["kind"]].append(s["id"])
        return out


REGISTRY: dict[str, Journey] = {}


def journey(jid: str, kind: str, covers: list[str]):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError(f"duplicate journey {jid}")
        REGISTRY[jid] = Journey(jid, kind, list(covers), func)
        return func
    return wrap


@dataclass
class RvTools(Tools):
    aibox_review: str | None = None            # built with the tag rvtest
    aibox_review_release: str | None = None    # built without it
    node: str | None = None
    ref: Any = None                            # the module of the reference model (builders only)
    real_git: str = "/usr/bin/git"
    jobs: int = 1

    def __post_init__(self):
        super().__post_init__()
        self.contract = ReviewContract(self.repo)
        if self.ref is None:
            self.ref = load_reference(self.repo)


def load_reference(repo: Path):
    p = Path(repo) / "scripts" / "spec" / "workspace_review_reference.py"
    if not p.exists():
        raise MissingInput("scripts/spec/workspace_review_reference.py")
    spec = importlib.util.spec_from_file_location("workspace_review_reference", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules["workspace_review_reference"] = m
    spec.loader.exec_module(m)
    return m


def rc(t: T) -> ReviewContract:
    return t.tools.contract


# ----------------------------------------------------------------------------------------- canaries

def new_canaries(n: int = 1) -> CanarySet:
    cs = CanarySet()
    for i in range(n):
        cs.new_string(f"c{i}")
    return cs


def scan_paths(cs: CanarySet, paths: list[Path]) -> list[str]:
    """Labels (never values) of every canary form found in the named files and trees, compressed layers included."""
    sc = Scanner(cs)
    hits: list[str] = []
    for p in paths:
        if p.is_dir():
            res = sc.scan_tree(str(p))
        elif p.is_file():
            res = sc.scan_file(str(p))
        else:
            continue
        if not res.clean:
            hits.append(f"{p.name}: {res.summary()}")
    return hits


def scan_text(cs: CanarySet, *chunks: str | bytes) -> bool:
    return any(cs.contains(c) for c in chunks)


# ----------------------------------------------------------------------------------------- the child-environment rule (RV-025)

BASE_ENV = ["PATH", "HOME", "XDG_CONFIG_HOME", "LANG", "LC_ALL", "TERM", "NO_COLOR", "GIT_TERMINAL_PROMPT", "GIT_OPTIONAL_LOCKS"]
PASSED_REQUIRED = ["HOME", "XDG_CONFIG_HOME", "LANG", "LC_ALL", "TERM", "NO_COLOR"]     # passed unchanged where the caller set them
FETCH_ONLY = ["SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR", "GH_HOST",
              "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO"]
NOT_PASSED = ["GIT_SSH_COMMAND", "GIT_ASKPASS", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_GLOBAL",
              "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_DIR", "GIT_WORK_TREE", "GIT_EXEC_PATH", "GIT_TRACE", "GIT_TRACE_CURL", "GIT_TRACE_PACKET",
              "GIT_PAGER", "GIT_EXTERNAL_DIFF", "DELTA_PAGER", "DELTA_FEATURES", "LESS", "LESSOPEN", "LESSCLOSE", "PAGER", "BAT_PAGER", "BAT_THEME", "TMUX",
              "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_SEQUENCE_EDITOR", "GIT_EDITOR", "GIT_PROXY_COMMAND", "SSH_ASKPASS", "EDITOR", "VISUAL"]


def env_problems(child: dict[str, str], caller: dict[str, str], root: Path, kind: str, *, fetch: bool = False, argv: list[str] | None = None) -> list[str]:
    """What is wrong with the environment a child was given. kind: git | delta | less | tmux. Allowlist (RV-025): nothing else."""
    allowed = set(BASE_ENV)
    if kind in ("delta", "less"):
        allowed.add("COLORTERM")
    if kind == "git":
        allowed.update(("GIT_NO_LAZY_FETCH", "GIT_NO_REPLACE_OBJECTS"))
    diff = kind == "git" and argv is not None and "diff" in argv
    if diff:
        allowed.add("GIT_INDEX_FILE")
    if kind == "git" and fetch:
        allowed |= set(FETCH_ONLY)
    out = [f"{k} is passed but not allowed for a {kind} child" for k in sorted(child) if k not in allowed]
    if diff and not child.get("GIT_INDEX_FILE", "").startswith("/tmp/aibox-review-index-"):
        out.append("a git diff child does not read a private copy of the index")
    for k in PASSED_REQUIRED:
        if k in caller and child.get(k) != caller[k]:
            out.append(f"{k} is not passed unchanged")
    if kind in ("delta", "less") and "COLORTERM" in caller and child.get("COLORTERM") != caller["COLORTERM"]:
        out.append("COLORTERM is not passed unchanged")
    if fetch and kind == "git":
        for k in FETCH_ONLY:
            if k in caller and child.get(k) != caller[k]:
                out.append(f"{k} is not passed unchanged to the pr fetch child")
    if "PATH" not in child:
        out.append("PATH is absent")
    else:
        want = ":".join(str(root) + p for p in TOOL_PATH)
        if child["PATH"] != want:
            out.append(f"PATH is {child['PATH']!r}, not the tool search path {want!r}")
    if kind == "git" and child.get("GIT_TERMINAL_PROMPT") != "0":
        out.append("GIT_TERMINAL_PROMPT is not 0")
    if kind == "git":
        # RV-025, B1: GIT_NO_LAZY_FETCH=1 for every git child except the git fetch of pr fetch (the one that carries --refmap=)
        is_fetch = argv is not None and "fetch" in argv and "--refmap=" in argv
        if is_fetch and "GIT_NO_LAZY_FETCH" in child:
            out.append("the git fetch of pr fetch carries GIT_NO_LAZY_FETCH")
        if not is_fetch and child.get("GIT_NO_LAZY_FETCH") != "1":
            out.append("a git child lacks GIT_NO_LAZY_FETCH=1")
        if child.get("GIT_NO_REPLACE_OBJECTS") != "1":
            out.append("a git child lacks GIT_NO_REPLACE_OBJECTS=1")
    return out


# ----------------------------------------------------------------------------------------- the pseudo-terminal runner

def run_pty(argv: list[str], *, env: dict[str, str], cwd: str | Path, script: list[tuple[bytes | None, bytes]] | None = None,
            timeout: float = 30.0, send_after: float = 0.0) -> Result:
    """Run argv with a controlling pseudo-terminal as stdin, stdout and stderr. `script` is a list of (expect, send): wait until the
    transcript holds `expect` (None: wait for output to settle for 0.3 s), then write `send`. Every wait has a limit; a run that
    passes the timeout is killed and `timed_out` is set. The transcript is the stdout of the result."""
    pid, fd = pty.fork()
    if pid == 0:                      # child: the pty is the controlling terminal
        try:
            os.chdir(str(cwd))
            os.execve(argv[0], argv, env)
        finally:
            os._exit(127)
    buf = b""
    deadline = time.monotonic() + timeout
    timed_out = False
    exit_code: int | None = None

    def pump(until: bytes | None, settle: float = 0.3) -> bool:
        nonlocal buf, exit_code
        last = time.monotonic()
        while time.monotonic() < deadline:
            r, _, _ = select.select([fd], [], [], 0.1)
            if r:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    chunk = b""
                if not chunk:
                    return until is None
                buf += chunk
                last = time.monotonic()
            if until is not None and until in buf:
                return True
            if until is None and time.monotonic() - last > settle:
                return True
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                exit_code = os.waitstatus_to_exitcode(status)
                # drain what is left
                try:
                    while select.select([fd], [], [], 0.05)[0]:
                        chunk = os.read(fd, 65536)
                        if not chunk:
                            break
                        buf += chunk
                except OSError:
                    pass
                return until is None or until in buf
        return False

    ok = True
    for expect, send in script or []:
        if exit_code is not None:
            break
        if not pump(expect):
            ok = False
            break
        if send_after:
            time.sleep(send_after)
        try:
            os.write(fd, send)
        except OSError:
            break
    if ok and exit_code is None:
        while exit_code is None and time.monotonic() < deadline:
            r, _, _ = select.select([fd], [], [], 0.1)
            if r:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    chunk = b""
                if chunk:
                    buf += chunk
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                exit_code = os.waitstatus_to_exitcode(status)
    if exit_code is None:
        timed_out = True
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
    try:
        os.close(fd)
    except OSError:
        pass
    return Result(list(argv), str(cwd), None if timed_out else exit_code, buf.replace(b"\r\n", b"\n"), b"", timed_out)


# ----------------------------------------------------------------------------------------- the test root and the product runner

class Rv:
    """One isolated world for a case: a home H, a test root R (the seam root) with fake programs, a record directory, a repository
    area and a marker directory. `run` starts aibox-review with an environment that holds only what the case sets (no PATH of the
    host: the product must use its own tool search path, RV-007)."""

    def __init__(self, t: T, *, delta: bool = False, less: bool = True, gh: bool = True, gh_dash: bool = True, lazygit: bool = True,
                 tmux: bool = True, vim: bool = True, git_real: bool = True, release: bool = False, label: str = "rv"):
        self.t = t
        self.tools: RvTools = t.tools
        self.base = t.tmp(label)
        self.home = self.base / "home"
        self.config = self.home / ".config"
        self.state = self.home / ".local" / "state"
        self.root = self.base / "root"
        self.rec = self.base / "record"
        self.markers = self.base / "markers"
        self.work = self.base / "work"
        for d in (self.home, self.config, self.state, self.root, self.rec, self.markers, self.work):
            d.mkdir(parents=True, exist_ok=True)
        self.fakes = Fakes(self.root, self.rec)
        self.default_exe = self.tools.aibox_review_release if release else self.tools.aibox_review
        for rel in ("usr/bin", "usr/local/bin", "bin", "usr/local/lib/aibox/review", "usr/local/share/aibox/review", "etc"):
            (self.root / rel).mkdir(parents=True, exist_ok=True)
        if git_real:
            self.fakes.install("usr/bin/git", "git", exec=self.tools.real_git)
        if less:
            self.fakes.install("usr/bin/less", "less", read_stdin=True, version="less 668")
        if delta:
            self.fakes.install("usr/local/bin/delta", "delta", read_stdin=True, version="delta 0.20.1")
        if gh:
            self.fakes.install("usr/bin/gh", "gh", version="gh version 2.103.3")
        if gh_dash:
            self.fakes.install("usr/local/lib/aibox/review/gh-dash", "gh-dash", version="gh-dash 4.0.0")
        if lazygit:
            self.fakes.install("usr/local/bin/lazygit", "lazygit", version="lazygit version=0.66.2")
        if tmux:
            self.fakes.install("usr/bin/tmux", "tmux", tmux_hosts="")
        if vim:
            self.fakes.install("usr/bin/vim", "vim", version="VIM 9.1")
        self.write_marker()
        self.env_extra: dict[str, str | None] = {}

    # -- the installed state (marker, pins, system gitconfig)
    def write_marker(self, ssh_aliases: str = "", **members) -> None:
        marker = {"featureVersion": "1.0.0", "sshAliases": ssh_aliases, "deltaPinned": False, "ghDashPinned": False}
        marker.update(members)
        write(self.root / "usr/local/share/aibox/review/feature.json", json.dumps(marker, indent=2) + "\n")
        pins = {"schemaVersion": "aibox.review-pins/v1", "items": []}
        if not (self.root / "usr/local/share/aibox/review/pins.json").exists():
            write(self.root / "usr/local/share/aibox/review/pins.json", json.dumps(pins) + "\n")

    def system_gitconfig(self, include: str = "~/.config/aibox/review/current/gitconfig") -> None:
        write(self.root / "etc/gitconfig", f"[include]\n\tpath = {include}\n")

    # -- the environment of the product
    def env(self, extra: dict[str, str | None] | None = None, *, seam: bool = True) -> dict[str, str]:
        e = {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.config), "XDG_STATE_HOME": str(self.state), "LANG": "C.UTF-8",
             "TERM": "xterm-256color", "PATH": "/rv-test-must-not-use-this-path"}
        if seam:
            e[SEAM_ROOT] = str(self.root)
        for k, v in {**self.env_extra, **(extra or {})}.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return e

    def run(self, args: list[str], *, cwd: Path | str | None = None, env: dict[str, str | None] | None = None, stdin: bytes | None = None,
            exe: str | None = None, timeout: float = TIMEOUT, seam: bool = True) -> Result:
        exe = exe or self.default_exe
        if not exe:
            raise MissingInput("--aibox-review (the helper executable under test)")
        return run([exe, *args], env=self.env(env, seam=seam), cwd=cwd or self.work, stdin=stdin, timeout=timeout)

    def pty(self, args: list[str], *, cwd: Path | str | None = None, env: dict[str, str | None] | None = None,
            script: list[tuple[bytes | None, bytes]] | None = None, exe: str | None = None, timeout: float = 30.0) -> Result:
        exe = exe or self.default_exe
        if not exe:
            raise MissingInput("--aibox-review (the helper executable under test)")
        return run_pty([exe, *args], env=self.env(env), cwd=cwd or self.work, script=script, timeout=timeout)

    # -- repositories
    def repo(self, name: str, *, marker_vectors: bool = False, dest: str | None = None) -> Path:
        """Build the entry `name` of fixtures/diff/repos.json. <MARKER> becomes a distinct path below the marker directory of this
        world, one per operation, so that a file there names the vector that started a program (RV-012)."""
        spec = json.loads(json.dumps(self.t.c.fixture("diff/repos.json")["repos"][name]))
        n = 0
        for op in spec["ops"]:
            blob = json.dumps(op)
            if "<MARKER>" in blob:
                n += 1
                key = re.sub(r"[^A-Za-z0-9]+", "_", op.get("key") or op.get("path") or "op")
                op.update(json.loads(blob.replace("<MARKER>", str(self.markers / f"{n:02d}_{key}").replace("\\", "\\\\"))))
        dest_dir = self.work / (dest or name)
        self.tools.ref.build_repo(dest_dir, spec)
        for m in self.markers.iterdir():     # the builder's own git must not count
            m.unlink()
        return dest_dir

    def marker_files(self) -> list[str]:
        return sorted(p.name for p in self.markers.iterdir())

    # -- the record
    def calls(self, name: str | None = None) -> list[dict]:
        return self.fakes.calls(name)

    def started(self, *names: str, probes: bool = False) -> list[str]:
        return self.fakes.started(*names, probes=probes)

    def log_events(self) -> list[dict]:
        p = self.state / "aibox" / "logs" / "review.log"
        if not p.exists():
            return []
        return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]

    def log_path(self) -> Path:
        return self.state / "aibox" / "logs" / "review.log"

    def review_dir(self) -> Path:
        return self.config / "aibox" / "review"

    def current(self) -> Path:
        return self.review_dir() / "current"

    def write_selection(self, doc: dict | None = None, *, theme_id: str = "gruvbox-dark", family: str = "gruvbox", mode: str = "dark",
                        emphasis: str = "standard", no_color: bool = False, raw: str | None = None) -> Path:
        p = self.config / "aibox" / "generated" / "current" / "theme" / "selection.json"
        if raw is not None:
            write(p, raw)
            return p
        rec = {"schemaVersion": "aibox.theme-selection/v1", "id": theme_id, "family": family, "mode": mode, "effectiveMode": mode,
               "modeSource": "configured", "variant": None, "variantApplied": False, "from": "settings", "prompt": "default",
               "promptFontClass": "ascii", "emphasis": emphasis, "emphasisRaised": False, "emphasisOverrides": {},
               "signals": {"colorfgbg": None, "noColor": no_color, "italic": None}}
        rec.update(doc or {})
        write(p, json.dumps(rec, indent=2) + "\n")
        return p

    def hash_tree(self, *paths: Path) -> dict[str, Any]:
        """(kind, mode, size, sha) of every entry below the paths, plus owner (RV-083)."""
        out: dict[str, Any] = {}
        for base in paths:
            if not base.exists() and not base.is_symlink():
                out[str(base)] = None
                continue
            if base.is_dir() and not base.is_symlink():
                for rel, v in tree_files(base).items():
                    out[f"{base}/{rel}"] = list(v) + [os.lstat(base / rel).st_uid]
            else:
                st = os.lstat(base)
                out[str(base)] = ["f", st.st_mode & 0o7777, st.st_size, sha256_file(base) if base.is_file() else "", st.st_uid]
        return out

    def native_files(self, content: str = "native: AIBOX-NATIVE\n") -> dict[str, Path]:
        paths = {"gitconfig": self.home / ".config" / "git" / "config", "lazygit": self.config / "lazygit" / "config.yml",
                 "gh-dash": self.config / "gh-dash" / "config.yml"}
        for p in paths.values():
            write(p, content if p.suffix != "" and p.name != "config" else "[user]\n\tname = Native\n")
        return paths

    def child_env_problems(self, name: str, kind: str, caller_env: dict[str, str] | None = None, *, fetch: bool = False) -> list[str]:
        out: list[str] = []
        for c in self.calls(name):
            if "--version" in c["argv"]:
                continue
            out += env_problems(c["env"], caller_env if caller_env is not None else self.env(), self.root, kind, fetch=fetch, argv=c["argv"])
        return out

    def no_fakes(self, *names: str, reqs: str = "RV-120") -> bool:
        """RV-120: a fake gh or gh-dash started where the journey does not expect it fails the journey."""
        names = names or ("gh", "gh-dash")
        s = self.started(*names)
        return self.t.check(not s, f"the fake {'/'.join(names)} was not started (it was: {s})", reqs=reqs)


# ----------------------------------------------------------------------------------------- small helpers

def error_object(res: Result) -> dict | None:
    """The review error object of a JSON-form failure (stdout), or None."""
    try:
        d = json.loads(res.out)
    except ValueError:
        return None
    return d if isinstance(d, dict) and d.get("schemaVersion") == "aibox.review-error/v1" else None


def expect_error(t: T, res: Result, code: str, exit_code: int, reqs: str | list[str], *, label: str = "", next_action: str | None = None,
                 json_form: bool = True) -> bool:
    """A refusal: exit code, and (json form) the error object valid against review-error.schema.json."""
    ok = t.eq(res.exit, exit_code, f"{label}exit status is {exit_code} ({code})", reqs=reqs, result=res)
    if json_form:
        obj = error_object(res)
        if t.check(obj is not None, f"{label}stdout holds the error object", reqs=reqs, result=res):
            t.check(not t.c.validate("review-error", obj), f"{label}the error object is valid against review-error.schema.json", reqs=reqs,
                    actual=t.c.validate("review-error", obj))
            t.eq(obj.get("error"), code, f"{label}the error code is {code}", reqs=reqs)
            exp_next = next_action or t.c.interfaces["errors"]["codes"][code]["nextAction"]
            t.eq(obj.get("nextAction"), exp_next, f"{label}nextAction is {exp_next}", reqs=reqs)
        else:
            ok = False
    return ok


def json_out(t: T, res: Result, reqs, label: str = ""):
    try:
        return json.loads(res.out)
    except ValueError:
        t.check(False, f"{label}stdout is JSON", reqs=reqs, result=res)
        return None


def which(name: str) -> str | None:
    return shutil.which(name)


@contextlib.contextmanager
def system_file_installed(src: Path, dest: str):
    """RV-R23: the release binary has no seam, so it looks for gh-dash only at its real path. The one proof that needs a file there
    (the release binary refuses without a terminal and asks the terminal, not the answer file, RV-123) copies a fake program to the
    real path for the duration of the case and removes it, and every directory it created, afterwards. It runs only where the harness
    may write the path (the gate image runs as root in a throw-away container) and never over a file that exists. A lock serialises
    the journeys that depend on the path being empty or full (J-RV-09, J-RV-15). Raises MissingInput where the path cannot be used."""
    import fcntl
    lock = open("/var/tmp/aibox-rv-system.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    made_dirs: list[str] = []
    placed = False
    try:
        if os.path.lexists(dest):
            raise MissingInput(dest, "the path exists: the harness will not replace a file of the machine")
        parent = Path(dest).parent
        missing = [p for p in [parent, *parent.parents] if not p.exists()]
        try:
            for d in reversed(missing):
                d.mkdir()
                made_dirs.append(str(d))
            shutil.copy2(src, dest)
            placed = True
        except OSError as exc:
            raise MissingInput(dest, f"the harness cannot write it ({exc.__class__.__name__}); run the suite in the gate image") from exc
        yield
    finally:
        if placed:
            try:
                os.unlink(dest)
            except OSError:
                pass
        for d in reversed(made_dirs):
            try:
                os.rmdir(d)
            except OSError:
                pass
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


@contextlib.contextmanager
def system_paths_exclusive():
    """Hold the lock of system_file_installed while a check needs the real path to be empty."""
    import fcntl
    lock = open("/var/tmp/aibox-rv-system.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        yield
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
