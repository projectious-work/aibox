"""Host harness core: command runner, isolation, docker recorder, artifacts and scan table.

Everything external goes through a Runner with a timeout, so unit tests can use a
fake. Nothing here prints or stores a canary: the scan table holds booleans and counts.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .canary import CanarySet
from .contract import CONTRACT
from .evidence import EvidenceWriter
from .scanner import ScanResult, Scanner

SAFE_SYSTEM_PATH = ["/usr/local/bin", "/usr/bin", "/bin"]
# Timeouts in seconds; every external command gets one of these or a smaller value.
T_QUICK, T_DOCKER, T_EXEC, T_UP, T_BUILD, T_SAVE = 30, 120, 180, 900, 1800, 900


@dataclass
class CmdResult:
    argv: list[str]
    exit: int | None
    stdout: bytes = b""
    stderr: bytes = b""
    timed_out: bool = False
    missing_tool: bool = False
    started: float = 0.0

    @property
    def ok(self) -> bool:
        return self.exit == 0 and not self.timed_out

    @property
    def out(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def err(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")

    def describe(self, scrub=lambda s: s) -> dict:
        import hashlib
        return {"command": scrub(" ".join(self.argv[:6])), "exit": self.exit, "timedOut": self.timed_out,
                "stdoutBytes": len(self.stdout), "stderrBytes": len(self.stderr),
                "stderrSha256": hashlib.sha256(self.stderr).hexdigest(), "missingTool": self.missing_tool}


class Runner(Protocol):
    def run(self, argv: list[str], env: dict[str, str], cwd: str | None, timeout: float,
            stdin: bytes | None = None) -> CmdResult: ...


class SubprocessRunner:
    """Runs a command with exactly `env`, in its own process group, killed at `timeout`."""

    def run(self, argv, env, cwd, timeout, stdin=None) -> CmdResult:
        if timeout is None or timeout <= 0:
            raise ValueError("every external command needs a positive timeout")
        started = time.time()
        try:
            proc = subprocess.Popen(argv, env=env, cwd=cwd,
                                    stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True,
                                    start_new_session=True)
        except FileNotFoundError:
            return CmdResult(list(argv), 127, b"", b"command not found", missing_tool=True, started=started)
        except OSError as exc:
            return CmdResult(list(argv), None, b"", type(exc).__name__.encode(), started=started)
        try:
            out, err = proc.communicate(stdin, timeout=timeout)
            return CmdResult(list(argv), proc.returncode, out, err, started=started)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            out, err = proc.communicate()
            return CmdResult(list(argv), None, out or b"", err or b"", timed_out=True, started=started)


# --- isolation (hostIsolation, CT-100) -----------------------------------------------

def never_inherited_patterns() -> list[str]:
    return CONTRACT.never_inherited


def is_never_inherited(name: str) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in never_inherited_patterns())


class HostEnv:
    """Builds the environment of a native command: an allowlist, nothing inherited."""

    ALLOWLIST = ("PATH", "HOME", "TMPDIR", "LANG")

    def __init__(self, home: str, tmpdir: str, shim_dir: str, path_extra: list[str] | None = None,
                 docker_host: str | None = None):
        self.home, self.tmpdir, self.shim_dir = home, tmpdir, shim_dir
        self.path_extra = list(path_extra or [])
        self.docker_host = docker_host

    def path(self, without: set[str] | None = None) -> str:
        """The PATH: the recorder shim first, then operator-named directories, then system
        directories. `without` removes directories that hold a named tool (J-CT-21)."""
        dirs = [self.shim_dir, *self.path_extra, *SAFE_SYSTEM_PATH]
        if without:
            dirs = [d for d in dirs if d == self.shim_dir or not any(
                os.path.exists(os.path.join(d, n)) for n in without)]
        return os.pathsep.join(dirs)

    def build(self, extra: dict[str, str] | None = None, *, without_tools: set[str] | None = None) -> dict[str, str]:
        env = {"PATH": self.path(without_tools), "HOME": self.home, "TMPDIR": self.tmpdir, "LANG": "C.UTF-8"}
        if self.docker_host:
            env["DOCKER_HOST"] = self.docker_host
        for name, value in (extra or {}).items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or not isinstance(value, str):
                raise ValueError(f"bad environment entry {name!r}")
            env[name] = value
        return env

    @staticmethod
    def inherited(env: dict[str, str], operator_env: dict[str, str]) -> list[str]:
        """Names in `env` whose value equals the operator's value of a never-inherited name."""
        return sorted(n for n, v in env.items() if is_never_inherited(n) and operator_env.get(n) == v)


class IsolatedRunner:
    """Wraps a runner so that every command runs as `env -i NAME=VALUE... command`."""

    def __init__(self, inner: Runner, parent_env: dict[str, str]):
        self.inner = inner
        self.parent_env = parent_env   # decoys live here, never in the command's environment

    def run(self, argv, env, cwd, timeout, stdin=None) -> CmdResult:
        wrapped = ["/usr/bin/env", "-i", *[f"{k}={v}" for k, v in env.items()], *argv]
        res = self.inner.run(wrapped, self.parent_env, cwd, timeout, stdin)
        res.argv = list(argv)
        return res


# --- the docker recorder (hostIsolation.dockerRecorder) -----------------------------------

SHIM_TEMPLATE = """#!{python} -I
import json, os, sys, time
with open({log!r}, "a") as fh:
    fh.write(json.dumps({{"t": time.time(), "argv": sys.argv[1:]}}) + "\\n")
os.execv({real!r}, [{real!r}] + sys.argv[1:])
"""
GLOBAL_VALUE_FLAGS = {"--context", "-c", "-H", "--host", "--config", "-l", "--log-level", "--tlscacert",
                      "--tlscert", "--tlskey"}


def install_shim(shim_dir: str, log_path: str, real_docker: str, python: str | None = None) -> str:
    os.makedirs(shim_dir, mode=0o700, exist_ok=True)
    path = os.path.join(shim_dir, "docker")
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o700), "w") as fh:
        fh.write(SHIM_TEMPLATE.format(python=python or sys.executable, log=log_path, real=real_docker))
    os.chmod(path, 0o700)
    open(log_path, "a").close()
    os.chmod(log_path, 0o600)
    return path


@dataclass
class Call:
    t: float
    argv: list[str]

    @property
    def sub(self) -> tuple[str, ...]:
        """('run',), ('exec',), ('buildx', 'build'), ... after the global flags."""
        args = list(self.argv)
        i = 0
        while i < len(args):
            a = args[i]
            if a in GLOBAL_VALUE_FLAGS:
                i += 2
            elif a.startswith("-"):
                i += 1
            else:
                break
        rest = args[i:]
        if rest and rest[0] in ("buildx", "builder", "image", "container", "volume", "compose") and len(rest) > 1:
            return (rest[0], rest[1])
        return (rest[0],) if rest else ()


def parse_recorder(text: str) -> list[Call]:
    calls = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            calls.append(Call(float(obj["t"]), [str(a) for a in obj["argv"]]))
        except (ValueError, KeyError, TypeError):
            continue
    return calls


def expected_calls_seen(calls: list[Call], expected: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    """Expected sub-commands (each a tuple; a tuple of alternatives is written as 'a|b') that
    the recorder did not log. An empty log with expectations is never a pass."""
    seen = {c.sub for c in calls} | {c.sub[:1] for c in calls}
    missing = []
    for want in expected:
        alts = [tuple(w.split()) for w in want]
        if not any(a in seen for a in alts):
            missing.append(want)
    return missing


# --- artifacts and the scan table ------------------------------------------------------------

class Artifacts:
    """Per-location captured data: files in the run directory, scanned later."""

    def __init__(self, root: str):
        self.root = root
        self.files: dict[str, list[str]] = {}
        self.unreadable: set[str] = set()
        self.counter = 0

    def add(self, location: str, data: bytes) -> str:
        d = os.path.join(self.root, location)
        os.makedirs(d, mode=0o700, exist_ok=True)
        self.counter += 1
        path = os.path.join(d, f"{self.counter:05d}")
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as fh:
            fh.write(data)
        self.files.setdefault(location, []).append(path)
        return path

    def add_path(self, location: str, path: str) -> None:
        """Register an existing file or directory for scanning in place."""
        self.files.setdefault(location, []).append(path)

    def mark_unreadable(self, location: str) -> None:
        self.unreadable.add(location)

    def drop(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


def scan_table(artifacts: Artifacts, scanner: Scanner, allowed: list[str], *, not_scanned_reason: dict[str, str] | None = None) -> dict:
    """Every location of interfaces.json scanLocations with its result.

    state is one of: clean, found, absent (nothing of this location exists or was
    captured), not_scanned (the contract marks it so), not_readable (the operator
    could not read it). `ok` is false when a location that is not allowed has a match."""
    never_allowed = {"runtime_inspect_labels", "evidence"}
    table: dict[str, dict] = {}
    for loc, info in CONTRACT.scan_locations.items():
        is_allowed = loc in allowed and loc not in never_allowed
        if not info["scanned"] or (not_scanned_reason and loc in not_scanned_reason):
            table[loc] = {"scanned": False, "allowed": is_allowed, "state": "not_scanned", "matches": 0,
                          "reason": (not_scanned_reason or {}).get(loc, "listed as not scanned by the contract")}
            continue
        if loc in artifacts.unreadable:
            table[loc] = {"scanned": False, "allowed": is_allowed, "state": "not_readable", "matches": 0}
            continue
        paths = artifacts.files.get(loc, [])
        if not paths:
            table[loc] = {"scanned": True, "allowed": is_allowed, "state": "absent", "matches": 0}
            continue
        res = ScanResult()
        for p in paths:
            res.merge(scanner.scan_tree(p) if os.path.isdir(p) else scanner.scan_file(p))
        state = "found" if res.found else ("clean" if not res.errors else "unreadable")
        table[loc] = {"scanned": True, "allowed": is_allowed, "state": state, "matches": res.matches,
                      "forms": sorted({k.split(":", 1)[1] for k in res.found}), "unreadable": len(res.errors),
                      "sources": len(paths)}
    return table


def violations(table: dict) -> list[str]:
    """Locations where a canary was found although the mode does not allow it, or that
    could not be read completely."""
    return sorted(loc for loc, r in table.items()
                  if (r["state"] == "found" and not r["allowed"]) or r["state"] == "unreadable")


def found_locations(table: dict) -> set[str]:
    return {loc for loc, r in table.items() if r["state"] == "found"}


# --- the run ----------------------------------------------------------------------------------

@dataclass
class Resource:
    kind: str       # container | image | volume
    ident: str      # an exact ID or name that carries the run ID


class HostRun:
    """Per-run state: directories, environment, recorder, runner and what must be cleaned."""

    def __init__(self, runner: Runner, canaries: CanarySet, writer: EvidenceWriter, real_docker: str,
                 devcontainer: list[str], *, base: str | None = None, path_extra: list[str] | None = None,
                 docker_host: str | None = None, run_id: str | None = None, python: str | None = None,
                 repo: Path | None = None, keep: bool = False):
        self.run_id = run_id or os.urandom(4).hex()
        self.runner = runner
        self.canaries, self.writer = canaries, writer
        self.scanner = Scanner(canaries)
        self.repo = repo or CONTRACT.repo
        self.keep = keep
        self.root = os.path.realpath(tempfile.mkdtemp(prefix=f"aibox-v107-{self.run_id}-", dir=base))
        self.home = self._dir("home")
        self.tmp = self._dir("tmp")
        self.rundir = self._dir("run")
        self.proj = self._dir("proj")
        self.secrets = self._dir("secrets")
        self.shim_dir = self._dir("shim")
        self.recorder_log = os.path.join(self.rundir, "docker-calls.jsonl")
        self.real_docker = real_docker
        self.shim = install_shim(self.shim_dir, self.recorder_log, real_docker, python)
        self.devcontainer = devcontainer
        self.hostenv = HostEnv(self.home, self.tmp, self.shim_dir, path_extra, docker_host)
        self.artifacts = Artifacts(os.path.join(self.rundir, "artifacts"))
        self.resources: list[Resource] = []
        self.evidence: dict[str, dict] = {}
        self.started = time.time()
        self.seq = 0
        self.kept: list[dict] = []            # containers left running for J-CT-20
        self.agents: dict = {}                # socket path -> Agent
        self.baseline_env_names: set[str] | None = None
        self.authorized_keys_paths: list[str] = []
        self.approver = None                  # callable(card_text) -> dict; set by the CLI
        self.decoy_env: dict[str, str] = {}
        self.call_mark = 0                    # recorder calls before the current journey (or variant)
        self.window_start = self.started      # files changed before this are not this journey's

    def mark_window(self) -> None:
        """Start a new collection window: argv and CLI cache of earlier journeys are not scanned again."""
        self.call_mark = len(self.recorder_calls())
        self.window_start = time.time() - 1.0

    def window_calls(self) -> list:
        return self.recorder_calls()[self.call_mark:]

    def expect_source(self, path: str) -> None:
        """A journey changed a kept host source on purpose (emptied, deleted): J-CT-20 compares
        against the state the journey intended, not the state at registration."""
        from .host_modes import file_state
        for item in self.kept:
            if path in item["sources"]:
                item["sources"][path] = file_state(path)

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def set_decoys(self, env: dict[str, str]) -> None:
        """Put decoys into the environment of the wrapper process (never of the command)."""
        self.decoy_env = dict(env)
        parent = getattr(self.runner, "parent_env", None)
        if isinstance(parent, dict):
            parent.update(env)

    def clear_decoys(self) -> None:
        parent = getattr(self.runner, "parent_env", None)
        if isinstance(parent, dict):
            for k in self.decoy_env:
                parent.pop(k, None)
        self.decoy_env = {}

    def keep_container(self, session, mode: str, sources: list[str]) -> None:
        """Leave the container running for J-CT-20; remember host sources as they are now."""
        from .host_modes import file_state
        self.kept.append({"mode": mode, "session": session,
                          "sources": {p: file_state(p) for p in sources}})

    def recipe_card(self, mode: str) -> str:
        """The review card of a recipe page, as text for the operator."""
        from . import docs
        page = self.repo / CONTRACT.modes[mode]["recipePath"]
        if not page.is_file():
            return ""
        sec = docs.parse(page.read_text()).section("review-card")
        return sec.text if sec else ""

    def approve(self, card: str) -> dict:
        """Ask the human operator to approve the card. The harness never approves on its own:
        without an approver, or when it refuses, the result is not approved."""
        import hashlib
        before = len(self.recorder_calls())
        if self.approver is None or not card.strip():
            return {"approved": False, "reason": "no approver or empty card", "cardSha256": hashlib.sha256(card.encode()).hexdigest()}
        out = dict(self.approver(card))
        out["cardSha256"] = hashlib.sha256(card.encode()).hexdigest()
        out["recordedBeforeDecrypt"] = True
        out["sequence"] = before
        return out

    def work_key_authorized(self, sock: str | None) -> bool:
        agent = self.agents.get(sock)
        if agent is None:
            return False
        body = agent.pub.split()[1] if len(agent.pub.split()) > 1 else agent.pub
        for p in self.authorized_keys_paths:
            try:
                if body in Path(p).read_text():
                    return True
            except OSError:
                continue
        return False

    def _dir(self, name: str) -> str:
        p = os.path.join(self.root, name)
        os.makedirs(p, mode=0o700)
        return p

    # naming: every disposable thing carries the run ID
    @property
    def id_label(self) -> str:
        return f"aibox-v107-run={self.run_id}"

    def image_tag(self, suffix: str) -> str:
        return f"aibox-v107-{self.run_id}-{suffix}"

    def next_dir(self, base: str, name: str) -> str:
        self.seq += 1
        p = os.path.join(base, f"{name}-{self.seq}")
        os.makedirs(p, mode=0o700)
        return p

    # --- commands ---------------------------------------------------------------------------
    def env(self, extra: dict[str, str] | None = None, **kw) -> dict[str, str]:
        return self.hostenv.build(extra, **kw)

    def sh(self, argv: list[str], env: dict[str, str], cwd: str | None = None, timeout: float = T_DOCKER,
           stdin: bytes | None = None, capture: str | None = "native_cli_output") -> CmdResult:
        """Run a command; its output is kept for the scan location `capture`."""
        res = self.runner.run(argv, env, cwd, timeout, stdin)
        if capture:
            self.artifacts.add(capture, res.stdout + b"\n" + res.stderr)
        return res

    def docker(self, args: list[str], env: dict[str, str] | None = None, timeout: float = T_DOCKER,
               capture: str | None = "native_cli_output", stdin: bytes | None = None) -> CmdResult:
        return self.sh([self.shim, *args], env or self.env(), None, timeout, stdin, capture)

    def dc(self, args: list[str], env: dict[str, str], cwd: str | None = None, timeout: float = T_UP,
           capture: str | None = "native_cli_output") -> CmdResult:
        return self.sh([*self.devcontainer, *args], env, cwd, timeout, None, capture)

    def recorder_calls(self) -> list[Call]:
        try:
            return parse_recorder(Path(self.recorder_log).read_text())
        except FileNotFoundError:
            return []

    # --- cleanup (exactly what this run created, by ID) -------------------------------------
    def register(self, kind: str, ident: str) -> None:
        if ident and Resource(kind, ident) not in self.resources:
            self.resources.append(Resource(kind, ident))

    def cleanup(self) -> dict:
        """Remove the registered containers, images and volumes, then the run directory."""
        report = {"containers": 0, "images": 0, "volumes": 0, "failed": 0}
        order = {"container": 0, "image": 1, "volume": 2}
        for r in sorted(self.resources, key=lambda r: order[r.kind]):
            args = {"container": ["rm", "-f", "-v", r.ident], "image": ["image", "rm", "-f", r.ident],
                    "volume": ["volume", "rm", "-f", r.ident]}[r.kind]
            res = self.docker(args, capture=None, timeout=T_DOCKER)
            if res.ok:
                report[r.kind + "s"] += 1
            else:
                report["failed"] += 1
        left = self.leftovers()
        report["leftovers"] = left
        self.artifacts.drop()
        if not self.keep:
            shutil.rmtree(self.root, ignore_errors=True)
        report["runDirectoryRemoved"] = not os.path.exists(self.root)
        return report

    def leftovers(self) -> dict:
        """Containers with the run's label, images and volumes with its name, still present."""
        out = {}
        res = self.docker(["ps", "-a", "-q", "--filter", f"label={self.id_label}"], capture=None)
        out["containers"] = len([x for x in res.out.split() if x]) if res.ok else None
        res = self.docker(["images", "-q", f"aibox-v107-{self.run_id}-*"], capture=None)
        out["images"] = len([x for x in res.out.split() if x]) if res.ok else None
        res = self.docker(["volume", "ls", "-q"], capture=None)
        names = {r.ident for r in self.resources if r.kind == "volume"}
        out["volumes"] = len([v for v in res.out.split() if v in names]) if res.ok else None
        return out
