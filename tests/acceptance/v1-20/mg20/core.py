"""Shared plumbing: contract access, process running, the journey framework (states runnable, pending, host)
and the per-journey check recorder. Standard library only; nothing here depends on the Python version beyond 3.9."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import schema as jschema

SUITE = Path(__file__).resolve().parent.parent
DEFAULT_REPO = SUITE.parent.parent.parent
SPEC_REL = "docs/specs/v0-migration/v1"
TIMEOUT = 120
SPEC_ID = "v0-migration@v1"


class InfrastructureError(Exception):
    """The harness cannot run at all (exit 2)."""


class MissingInput(Exception):
    """A journey input does not exist. The journey fails and names it; it never passes."""

    def __init__(self, what: str, why: str = ""):
        super().__init__("missing input: %s" % what + (" (%s)" % why if why else ""))
        self.what, self.why = what, why


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- contract
class Contract:
    """Read access to the frozen specification, its fixtures and (for the generated projects) its case module."""

    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.spec = self.repo / SPEC_REL
        self.fx = self.spec / "fixtures"
        self._cache: dict[str, Any] = {}
        self._cases = None

    def path(self, rel: str, base: str = "fixtures") -> Path:
        root = {"fixtures": self.fx, "spec": self.spec, "repo": self.repo}[base]
        p = root / rel
        if not p.exists():
            raise MissingInput(("" if base == "repo" else SPEC_REL + ("/fixtures/" if base == "fixtures" else "/")) + rel)
        return p

    def text(self, rel: str, base: str = "fixtures") -> str:
        return self.path(rel, base).read_text(encoding="utf-8")

    def bytes(self, rel: str, base: str = "fixtures") -> bytes:
        return self.path(rel, base).read_bytes()

    def json(self, rel: str, base: str = "fixtures") -> Any:
        key = "%s:%s" % (base, rel)
        if key not in self._cache:
            p = self.path(rel, base)
            try:
                self._cache[key] = json.loads(p.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise MissingInput(str(p), "not valid JSON: %s" % exc) from exc
        return self._cache[key]

    @property
    def interfaces(self) -> dict:
        return self.json("interfaces.json", "spec")

    def schema(self, name: str) -> dict:
        return self.json("schemas/%s.schema.json" % name, "spec")

    def foreign_schema(self, rel: str) -> dict:
        return self.json("docs/specs/" + rel, "repo")

    def freeze_problems(self) -> dict:
        missing, changed = [], []
        for line in self.text("FREEZE.sha256", "spec").splitlines():
            if not line.strip():
                continue
            digest, name = line.split(None, 1)
            p = self.spec / name.strip().lstrip("*")
            if not p.is_file():
                missing.append(name.strip())
            elif sha256_file(p) != digest:
                changed.append(name.strip())
        return {"missing": missing, "changed": changed}

    def cases_module(self):
        """scripts/spec/migration_cases.py generates the fixture projects (MG-143); the suite uses it only to write them."""
        if self._cases is None:
            d = self.repo / "scripts" / "spec"
            if not (d / "migration_cases.py").is_file():
                raise MissingInput("scripts/spec/migration_cases.py", "the generator of the fixture projects (MG-143)")
            sys.dont_write_bytecode = True
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            try:
                import migration_cases  # noqa: PLC0415
            except Exception as exc:  # noqa: BLE001
                raise MissingInput("scripts/spec/migration_cases.py", "does not import: %s" % exc) from exc
            self._cases = migration_cases
        return self._cases


# --------------------------------------------------------------------------- processes
@dataclass
class Result:
    argv: list
    cwd: str
    exit: Any
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    signal: Any = None

    @property
    def out(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def err(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")

    def describe(self, limit: int = 2500) -> dict:
        def cut(s: str) -> str:
            return s if len(s) <= limit else s[:limit] + "... [%d more characters]" % (len(s) - limit)
        return {"command": shlex.join([str(a) for a in self.argv]), "cwd": self.cwd, "exit": self.exit,
                "timedOut": self.timed_out, "stdout": cut(self.out), "stderr": cut(self.err)}


def run(argv: list, env: dict, cwd, timeout: float = TIMEOUT) -> Result:
    """Run a command with exactly `env` (nothing inherited) under a time limit; a killed process group on timeout."""
    argv = [str(a) for a in argv]
    try:
        proc = subprocess.Popen(argv, env=env, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return Result(argv, str(cwd), 127, b"", ("cannot start: %s" % exc).encode())
    try:
        out, err = proc.communicate(timeout=timeout)
        timed = False
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, 9)
        out, err = proc.communicate()
        timed = True
    code = proc.returncode
    sig = -code if (not timed and code is not None and code < 0) else None
    return Result(argv, str(cwd), None if timed else code, out or b"", err or b"", timed, sig)


# --------------------------------------------------------------------------- framework
@dataclass
class Journey:
    id: str
    kind: str                  # offline | pending | host
    covers: list
    func: Any
    title: str = ""
    waits: str = ""            # pending: what it waits for


REGISTRY: dict = {}


def journey(jid: str, covers: list, title: str = "", kind: str = "offline", waits: str = ""):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError("duplicate journey %s" % jid)
        REGISTRY[jid] = Journey(jid, kind, list(covers), func, title, waits)
        return func
    return wrap


@dataclass
class Tools:
    """What the run was given. Paths are absolute."""
    repo: Path
    aibox: Any             # normal binary (no test seams)
    mgtest: Any            # binary built with -tags mgtest
    work: Path
    stride: int = 1        # sweep every Nth crash point (1 = every durable effect)
    sweep_cases: Any = None  # restrict the interruption sweep to these cases
    run_pending: bool = False
    contract: Any = None
    cache: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.contract is None:
            self.contract = Contract(self.repo)


class T:
    """Per-journey state: soft checks with requirement IDs, notes, readings, temp dirs."""

    def __init__(self, tools: Tools, jid: str):
        self.tools, self.jid = tools, jid
        self.checks: list = []
        self.failures: list = []
        self.notes: list = []
        self.readings: set = set()
        self._case: list = []
        self._dirs: list = []
        self._n = 0
        self.boxes: list = []

    @property
    def c(self) -> Contract:
        return self.tools.contract

    @contextlib.contextmanager
    def case(self, label: str):
        self._case.append(label)
        try:
            yield
        finally:
            self._case.pop()

    @property
    def case_label(self) -> str:
        return " / ".join(self._case)

    def tmp(self, label: str = "") -> Path:
        self._n += 1
        safe = "".join(ch if ch.isalnum() else "-" for ch in label)[:24]
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="%s-%d-%s-" % (self.jid.lower(), self._n, safe), dir=self.tools.work)))
        os.chmod(d, 0o755)
        self._dirs.append(d)
        return d

    def cleanup(self) -> None:
        for d in self._dirs:
            shutil.rmtree(d, ignore_errors=True)

    def check(self, ok: bool, message: str, reqs=(), result: Any = None, expected: Any = None, actual: Any = None) -> bool:
        reqs = [reqs] if isinstance(reqs, str) else list(reqs)
        rec = {"n": len(self.checks) + 1, "case": self.case_label, "check": message, "reqs": reqs, "ok": bool(ok)}
        self.checks.append(rec)
        if ok:
            return True
        fail = dict(rec)
        if expected is not None:
            fail["expected"] = expected
        if actual is not None:
            fail["actual"] = actual
        if result is not None:
            r = result.res if hasattr(result, "res") else result
            fail["observed"] = r.describe()
        self.failures.append(fail)
        return False

    def eq(self, actual: Any, expected: Any, message: str, **kw) -> bool:
        return self.check(jschema.equal(actual, expected), message, expected=expected, actual=actual, **kw)

    def missing(self, what: str, why: str = "", reqs=()) -> bool:
        return self.check(False, "missing input: %s" % what + (" (%s)" % why if why else ""), reqs=reqs)

    def note(self, text: str) -> None:
        self.notes.append({"case": self.case_label, "note": text})

    def reading(self, rid: str) -> None:
        """Record that this journey relies on a reading of an ambiguous requirement (READINGS.md)."""
        self.readings.add(rid)

    def need_mgtest(self, reqs=()) -> bool:
        if not self.tools.mgtest:
            self.missing("--aibox-mgtest (a binary built with the tag mgtest: the seams of MG-141)", reqs=reqs)
            return False
        return True

    def need_aibox(self, reqs=()) -> bool:
        if not self.tools.aibox:
            self.missing("--aibox (the aibox binary under test)", reqs=reqs)
            return False
        return True

    def schema_errors(self, instance: Any, schema: dict, limit: int = 6) -> list:
        return jschema.validate(instance, schema)[:limit]


def run_journey(j: Journey, tools: Tools) -> dict:
    t = T(tools, j.id)
    start = time.monotonic()
    harness_error = None
    try:
        j.func(t)
    except MissingInput as exc:
        t.check(False, str(exc))
    except Exception:  # noqa: BLE001 - a harness defect is reported, never hidden
        harness_error = traceback.format_exc()
        t.check(False, "harness exception", actual=harness_error)
    finally:
        t.cleanup()
    rec = {
        "journey": j.id, "kind": j.kind, "title": j.title, "covers": j.covers,
        "outcome": "passed" if not t.failures else "failed",
        "checksPassed": len(t.checks) - len(t.failures), "checksFailed": len(t.failures),
        "durationSeconds": round(time.monotonic() - start, 3),
        "readings": sorted(t.readings),
        "checks": [{k: c[k] for k in ("n", "case", "check", "reqs", "ok")} for c in t.checks],
        "failures": t.failures,
    }
    if not t.checks:
        rec["outcome"] = "failed"
        rec["failures"].append({"check": "the journey ran no check", "reqs": [], "case": ""})
        rec["checksFailed"] = 1
    if t.notes:
        rec["notes"] = t.notes
    if harness_error:
        rec["harnessError"] = True
    return rec
