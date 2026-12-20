"""Shared plumbing: contract access, process running, hashing, canonical JSON, canaries, the journey framework.

Adapted from tests/acceptance/v1-10/hs10/core.py (same check, failure and evidence model).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import signal
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import schema as jschema

SUITE = Path(__file__).resolve().parent.parent
DEFAULT_REPO = SUITE.parent.parent.parent
SPEC_REL = "docs/specs/terminal-workspace/v3"
SPEC_ID = "terminal-workspace@v3"
TMUX_VERSION = "3.5a"
TIMEOUT = 60


class InfrastructureError(Exception):
    """The harness cannot run at all (exit 2): a bad invocation or unusable work area."""


class MissingInput(Exception):
    """A journey input does not exist. The journey fails and names it (never a pass)."""

    def __init__(self, what: str, why: str = ""):
        super().__init__(f"missing input: {what}" + (f" ({why})" if why else ""))
        self.what, self.why = what, why


# --------------------------------------------------------------------------- contract

def rebase_paths(node: Any) -> Any:
    """R-FILES-BASE (READINGS.md, SD-05): interfaces.json `files.base` (higher in the order of precedence than the fixtures) says
    that paths of results and records are relative to $XDG_CONFIG_HOME and carry the prefix `file:`. The fixtures show
    `aibox/generated/...` and `tmux/tmux.conf` without the prefix in `changedFiles` and `file:generated/...` in the effects; they
    are read in the form of `files.base`."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "changedFiles" and isinstance(v, list):
                out[k] = [f if f.startswith("file:") else "file:" + f for f in v]
            elif k == "resource" and isinstance(v, str) and v.startswith("file:generated/"):
                out[k] = "file:aibox/" + v[len("file:"):]
            else:
                out[k] = rebase_paths(v)
        return out
    if isinstance(node, list):
        return [rebase_paths(x) for x in node]
    return node


class Contract:
    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.spec = self.repo / SPEC_REL
        self._cache: dict[str, Any] = {}

    def path(self, rel: str, *, base: str = "spec") -> Path:
        p = (self.spec if base == "spec" else self.repo) / rel
        if not p.exists():
            raise MissingInput(f"{SPEC_REL}/{rel}" if base == "spec" else rel)
        return p

    def text(self, rel: str, *, base: str = "spec") -> str:
        return self.path(rel, base=base).read_text(encoding="utf-8")

    def json(self, rel: str, *, base: str = "spec") -> Any:
        key = f"{base}:{rel}"
        if key not in self._cache:
            p = self.path(rel, base=base)
            try:
                self._cache[key] = json.loads(p.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise MissingInput(str(p), f"not valid JSON: {exc}") from exc
        return self._cache[key]

    def fixture(self, rel: str) -> Any:
        doc = self.json(f"fixtures/{rel}")
        if rel.startswith(("results/", "store/")):
            doc = rebase_paths(doc)
        return doc

    @property
    def interfaces(self) -> dict:
        return self.json("interfaces.json")

    def schema(self, name: str) -> dict:
        return self.json(f"schemas/{name}.schema.json")

    def validate(self, name: str, instance: Any, limit: int = 8) -> list[str]:
        return jschema.validate(instance, self.schema(name), self.repo)[:limit]

    def freeze_entries(self) -> list[tuple[str, str]]:
        out = []
        for line in self.text("FREEZE.sha256").splitlines():
            if line.strip():
                digest, name = line.split(None, 1)
                out.append((digest, name.strip().lstrip("*")))
        return out

    def external(self, rel: str) -> Any:
        """A file of another frozen contract below docs/specs/ (operator-interface, settings-and-logging)."""
        p = self.repo / "docs/specs" / rel
        if not p.exists():
            raise MissingInput(f"docs/specs/{rel}")
        return json.loads(p.read_text(encoding="utf-8"))

    def validate_external(self, rel: str, instance: Any, limit: int = 8) -> list[str]:
        return jschema.validate(instance, self.external(rel), self.repo)[:limit]

    def freeze_problems(self) -> dict[str, list[str]]:
        missing, changed = [], []
        for digest, name in self.freeze_entries():
            p = self.spec / name
            if not p.is_file():
                missing.append(f"{SPEC_REL}/{name}")
            elif sha256_file(p) != digest:
                changed.append(f"{SPEC_REL}/{name}")
        return {"missing": missing, "changed": changed}


# --------------------------------------------------------------------------- hashing, json

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: os.PathLike | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def canon(value: Any) -> str:
    """Canonical JSON (sorted keys, no whitespace, non-ASCII kept) for comparisons."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def jeq(a: Any, b: Any) -> bool:
    return jschema.equal(a, b)


def subst(value: Any, mapping: dict[str, str]) -> Any:
    """Replace placeholders in every string (and key) of a JSON value."""
    if isinstance(value, str):
        for k, v in mapping.items():
            value = value.replace(k, v)
        return value
    if isinstance(value, list):
        return [subst(x, mapping) for x in value]
    if isinstance(value, dict):
        return {subst(k, mapping): subst(v, mapping) for k, v in value.items()}
    return value


# --------------------------------------------------------------------------- canaries

CANARY_RE = re.compile(r"AIBOX-CANARY-[0-9a-f]{32}")


def new_canary() -> str:
    return "AIBOX-CANARY-" + secrets.token_hex(16)


def canary_in(data: bytes, canaries: list[str]) -> list[str]:
    return [c for c in canaries if c.encode() in data or c.lower().encode() in data or c.encode().hex().encode() in data]


def scan_tree(root: Path, canaries: list[str]) -> list[str]:
    hits = []
    for dirpath, _d, files in os.walk(root):
        for f in files:
            p = Path(dirpath) / f
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            hits += [f"{p.relative_to(root)}: {h[-6:]}" for h in canary_in(data, canaries)]
    return hits


# --------------------------------------------------------------------------- processes

@dataclass
class Result:
    argv: list[str]
    cwd: str
    exit: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False

    @property
    def out(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def err(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.stdout.decode("utf-8"))

    def describe(self, limit: int = 2500) -> dict:
        def cut(s: str) -> str:
            return s if len(s) <= limit else s[: limit // 2] + f"... [{len(s) - limit} more characters] ..." + s[-(limit // 2):]
        return {"command": shlex.join(self.argv), "cwd": self.cwd, "exit": self.exit, "timedOut": self.timed_out,
                "stdout": cut(self.out), "stderr": cut(self.err)}


def run(argv: list[str], *, env: dict[str, str], cwd: str | os.PathLike, stdin: bytes | None = None,
        timeout: float = TIMEOUT) -> Result:
    """Run a command with exactly `env` (nothing is inherited) under a time limit."""
    proc = subprocess.Popen(argv, env=env, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, start_new_session=True)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
        timed = False
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, 9)
        out, err = proc.communicate()
        timed = True
    return Result(list(argv), str(cwd), None if timed else proc.returncode, out or b"", err or b"", timed)


# --------------------------------------------------------------------------- files

def write(path: Path, data: str | bytes, mode: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    if mode is not None:
        os.chmod(path, mode)
    return path


def tree_files(root: os.PathLike | str, *, content: bool = True) -> dict[str, tuple]:
    """relative path -> (kind, mode, size, sha256 or link target) for every entry below root (lstat; no follow)."""
    root = Path(root)
    out: dict[str, tuple] = {}
    for dirpath, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files + dirs):
            p = Path(dirpath) / name
            try:
                st = p.lstat()
            except OSError:
                continue
            rel = str(p.relative_to(root))
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("l", 0, 0, os.readlink(p))
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("d", stat.S_IMODE(st.st_mode), 0, "")
            elif not stat.S_ISREG(st.st_mode):  # a socket or a fifo: its mode is its state (opening it would block or fail)
                out[rel] = ("s", stat.S_IMODE(st.st_mode), 0, "")
            else:
                out[rel] = ("f", stat.S_IMODE(st.st_mode), st.st_size, sha256_file(p) if content else "")
    return out


def tree_digest(root: os.PathLike | str) -> str:
    return sha256_bytes(canon({k: list(v) for k, v in tree_files(root).items()}).encode())


# --------------------------------------------------------------------------- the journey framework

UNSET = object()


@dataclass
class Journey:
    id: str
    kind: str          # offline | offline-tmux
    covers: list[str]
    func: Callable


REGISTRY: dict[str, Journey] = {}


def journey(jid: str, kind: str, covers: list[str]):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError(f"duplicate journey {jid}")
        REGISTRY[jid] = Journey(jid, kind, list(covers), func)
        return func
    return wrap


@dataclass
class Tools:
    """What the run was given. Paths are absolute strings or None."""
    repo: Path
    work: Path
    aibox: str | None = None
    aibox_tmux: str | None = None
    aibox_agent_signal: str | None = None
    aibox_status: str | None = None
    aibox_harness: str | None = None
    aibox_release: str | None = None
    tmux: str | None = None          # the real tmux (from PATH or --tmux)
    uv: str | None = None
    hugo: str | None = None
    go: str | None = None
    git: str | None = None
    contract: Contract | None = None
    canaries: list[str] = field(default_factory=list)

    def __post_init__(self):
        if self.contract is None:
            self.contract = Contract(self.repo)


ABSENT: tuple = (FileNotFoundError, NotADirectoryError, IndexError, KeyError, StopIteration, json.JSONDecodeError)


def _absent_extra() -> None:
    global ABSENT
    from .mcp import McpError
    ABSENT = (*ABSENT, McpError)


class T:
    """Per-journey state: soft checks with requirement IDs, notes, temp dirs."""

    def __init__(self, tools: Tools, jid: str):
        self.tools, self.jid = tools, jid
        self.checks: list[dict] = []
        self.failures: list[dict] = []
        self.notes: list[dict] = []
        self._case: list[str] = []
        self._dirs: list[Path] = []
        self._n = 0

    @property
    def c(self) -> Contract:
        return self.tools.contract

    @contextlib.contextmanager
    def case(self, label: str):
        self._case.append(label)
        try:
            yield
        except ABSENT as exc:
            self.check(False, f"the case could not continue: {type(exc).__name__}: {str(exc)[:300]} (a file, a reply or a process of the product is absent)")
        finally:
            self._case.pop()

    @property
    def case_label(self) -> str:
        return " / ".join(self._case)

    def tmp(self, label: str = "") -> Path:
        self._n += 1
        d = Path(tempfile.mkdtemp(prefix=f"{self.jid[-2:]}-{self._n}-{label[:12]}-", dir=self.tools.work))
        os.chmod(d, 0o755)
        self._dirs.append(d)
        return d

    def cleanup(self) -> None:
        for d in self._dirs:
            stop_tmux_below(d)
            for dirpath, dirs, _f in os.walk(d):
                for x in dirs:
                    with contextlib.suppress(OSError):
                        os.chmod(os.path.join(dirpath, x), 0o755)
            shutil.rmtree(d, ignore_errors=True)

    def check(self, ok: bool, message: str, *, reqs: str | list[str] = (), result: Result | None = None,
              expected: Any = UNSET, actual: Any = UNSET) -> bool:
        reqs = [reqs] if isinstance(reqs, str) else list(reqs)
        rec = {"n": len(self.checks) + 1, "case": self.case_label, "check": message, "reqs": reqs, "ok": bool(ok)}
        self.checks.append(rec)
        if ok:
            return True
        fail = dict(rec)
        if expected is not UNSET:
            fail["expected"] = expected
        if actual is not UNSET:
            fail["actual"] = actual
        if result is not None:
            fail["observed"] = result.describe()
        self.failures.append(fail)
        return False

    def eq(self, got: Any, expected: Any, message: str, **kw) -> bool:
        kw.pop("actual", None)  # the compared value is the evidence; a caller's extra context is not needed
        return self.check(jschema.equal(got, expected), message, expected=expected, actual=got, **kw)

    def missing(self, what: str, why: str = "", reqs: str | list[str] = ()) -> bool:
        return self.check(False, f"missing input: {what}" + (f" ({why})" if why else ""), reqs=reqs)

    def note(self, text: str) -> None:
        self.notes.append({"case": self.case_label, "note": text})

    def need(self, value, what: str, why: str = ""):
        if not value:
            raise MissingInput(what, why)
        return value


def stop_tmux_below(root: str | os.PathLike) -> list[int]:
    """End every tmux process of this user whose arguments name a path below `root` (a server of a journey whose socket would
    otherwise outlive the removed directory, with the panes and helpers it runs). Returns the process ids that were signalled."""
    root = os.path.realpath(root) + os.sep
    hit = []
    for pid in (int(n) for n in os.listdir("/proc") if n.isdigit()):
        try:
            if os.stat(f"/proc/{pid}").st_uid != os.getuid():
                continue
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if argv and os.path.basename(argv[0]) == b"tmux" and any(os.fsdecode(a).startswith(root) for a in argv[1:]):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
                hit.append(pid)
    return hit


def run_journey(j: Journey, tools: Tools) -> dict:
    t = T(tools, j.id)
    start = time.monotonic()
    harness_error = None
    try:
        j.func(t)
    except MissingInput as exc:
        t.check(False, str(exc))
    except ABSENT as exc:
        t.check(False, f"the journey could not continue: {type(exc).__name__}: {str(exc)[:300]} (a file, a reply or a process of the product is absent)")
    except Exception:  # noqa: BLE001 - a harness defect is reported, never hidden
        harness_error = traceback.format_exc()
        t.check(False, "harness exception", actual=harness_error)
    finally:
        t.cleanup()
    rec = {"journey": j.id, "kind": j.kind, "covers": j.covers,
           "outcome": "passed" if not t.failures else "failed",
           "checksPassed": len(t.checks) - len(t.failures), "checksFailed": len(t.failures),
           "durationSeconds": round(time.monotonic() - start, 3),
           "checks": [{k: c[k] for k in ("n", "case", "check", "reqs", "ok")} for c in t.checks],
           "failures": t.failures}
    if t.notes:
        rec["notes"] = t.notes
    if harness_error:
        rec["harnessError"] = True
    return rec


_absent_extra()
