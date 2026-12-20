"""Shared plumbing: contract access, process running, hashing and the journey framework."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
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
SPEC_REL = "docs/specs/processkit-integration/v1"
HS_REL = "docs/specs/harness-state/v2"
TIMEOUT = 120


class InfrastructureError(Exception):
    """The harness cannot run at all (exit 2): a bad invocation or unusable work area."""


class MissingInput(Exception):
    """A journey input does not exist. The journey fails and names it."""

    def __init__(self, what: str, why: str = ""):
        super().__init__(f"missing input: {what}" + (f" ({why})" if why else ""))
        self.what = what
        self.why = why


# --------------------------------------------------------------------------- contract

class Contract:
    """Read access to the frozen specification and the repository around it."""

    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.spec = self.repo / SPEC_REL
        self._cache: dict[str, Any] = {}

    def path(self, rel: str, *, base: str = "spec") -> Path:
        root = {"spec": self.spec, "repo": self.repo, "hs": self.repo / HS_REL}[base]
        p = root / rel
        if not p.exists():
            raise MissingInput(rel if base == "repo" else f"{SPEC_REL if base == 'spec' else HS_REL}/{rel}")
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

    @property
    def interfaces(self) -> dict:
        return self.json("interfaces.json")

    def own_schema(self, name: str) -> dict:
        return self.json(f"schemas/{name}.schema.json")

    def managed_schema(self) -> dict:
        return self.json("schemas/managed-entries.schema.json", base="hs")

    def freeze_problems(self, rel: str = SPEC_REL) -> dict[str, list[str]]:
        """Files that FREEZE.sha256 of a specification lists, split into missing and changed."""
        missing, changed = [], []
        freeze = self.repo / rel / "FREEZE.sha256"
        if not freeze.is_file():
            return {"missing": [f"{rel}/FREEZE.sha256"], "changed": []}
        for line in freeze.read_text().splitlines():
            if not line.strip():
                continue
            digest, name = line.split(None, 1)
            name = name.strip().lstrip("*")
            p = self.repo / rel / name
            if not p.is_file():
                missing.append(f"{rel}/{name}")
            elif sha256_file(p) != digest:
                changed.append(f"{rel}/{name}")
        return {"missing": missing, "changed": changed}


# --------------------------------------------------------------------------- hashing, files

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: os.PathLike | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_jsonc(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("//"))


def write(path: Path, data: str | bytes, mode: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    if mode is not None:
        os.chmod(path, mode)
    return path


def tree_files(root: Path) -> dict[str, bytes]:
    """relative path -> bytes of every regular file below root (symlinks are not followed)."""
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            p = Path(dirpath) / name
            if p.is_symlink() or not p.is_file():
                continue
            out[str(p.relative_to(root))] = p.read_bytes()
    return out


def tree_digests(root: Path) -> dict[str, str]:
    return {k: sha256_bytes(v) for k, v in sorted(tree_files(root).items())}


def file_state(path: Path) -> tuple | None:
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size, st.st_mode, sha256_file(path) if stat.S_ISREG(st.st_mode) else None)


# --------------------------------------------------------------------------- processes

@dataclass
class Result:
    argv: list[str]
    cwd: str
    exit: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    note: str = ""

    @property
    def out(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def err(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.stdout.decode("utf-8"))

    def describe(self, limit: int = 3000) -> dict:
        def cut(s: str) -> str:
            return s if len(s) <= limit else s[:limit] + f"... [{len(s) - limit} more characters]"
        return {"command": shlex.join(self.argv), "cwd": self.cwd, "exit": self.exit, "timedOut": self.timed_out,
                "stdout": cut(self.out), "stderr": cut(self.err), **({"note": self.note} if self.note else {})}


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


def base_env(home: str | os.PathLike, path: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {"PATH": path, "HOME": str(home), "LANG": "C"}
    env.update(extra or {})
    return env


# --------------------------------------------------------------------------- the journey framework

UNSET = object()


@dataclass
class Journey:
    id: str
    kind: str
    covers: list[str]
    func: Callable


REGISTRY: dict[str, Journey] = {}
ORDER = ["J-PK-01", "J-PK-02", "J-PK-03", "J-PK-04", "J-PK-05"]


def journey(jid: str, covers: list[str]):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError(f"duplicate journey {jid}")
        REGISTRY[jid] = Journey(jid, "offline", list(covers), func)
        return func
    return wrap


@dataclass
class Tools:
    """What the run was given. Paths are absolute."""
    repo: Path
    aibox: str | None
    aibox_harness: str | None
    work: Path
    go: str | None = None
    hugo: str | None = None
    node: str | None = None
    contract: Contract | None = None
    bin_dir: Path | None = None

    def __post_init__(self):
        if self.contract is None:
            self.contract = Contract(self.repo)

    @property
    def path_env(self) -> str:
        return "/usr/bin:/bin"


class T:
    """Per-journey state: soft checks with requirement IDs, notes and temp dirs."""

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
        finally:
            self._case.pop()

    @property
    def case_label(self) -> str:
        return " / ".join(self._case)

    def tmp(self, label: str = "") -> Path:
        self._n += 1
        d = Path(tempfile.mkdtemp(prefix=f"{self.jid.lower()}-{self._n}-{label}-", dir=self.tools.work))
        os.chmod(d, 0o755)
        self._dirs.append(d)
        return d

    def cleanup(self) -> None:
        for d in self._dirs:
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

    def eq(self, actual: Any, expected: Any, message: str, **kw) -> bool:
        return self.check(jschema.equal(actual, expected), message, expected=expected, actual=actual, **kw)

    def missing(self, what: str, why: str = "", reqs: str | list[str] = ()) -> bool:
        return self.check(False, f"missing input: {what}" + (f" ({why})" if why else ""), reqs=reqs)

    def note(self, text: str) -> None:
        self.notes.append({"case": self.case_label, "note": text})

    # running the product under test
    def env(self, home: str | os.PathLike, extra: dict[str, str] | None = None, path: str | None = None) -> dict[str, str]:
        return base_env(home, path or self.tools.path_env, extra)

    def aibox(self, args: list[str], *, home, cwd=None, extra_env=None, stdin=None, timeout: float = TIMEOUT) -> Result:
        if not self.tools.aibox:
            raise MissingInput("--aibox", "the aibox executable under test")
        return run([self.tools.aibox, *args], env=self.env(home, extra_env), cwd=cwd or home, stdin=stdin, timeout=timeout)

    def harness(self, args: list[str], *, home, cwd=None, extra_env=None, timeout: float = TIMEOUT) -> Result:
        if not self.tools.aibox_harness:
            raise MissingInput("--aibox-harness", "the aibox-harness executable under test")
        return run([self.tools.aibox_harness, *args], env=self.env(home, extra_env), cwd=cwd or home, timeout=timeout)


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
        "journey": j.id, "kind": j.kind, "covers": j.covers,
        "outcome": "passed" if not t.failures else "failed",
        "checksPassed": len(t.checks) - len(t.failures), "checksFailed": len(t.failures),
        "durationSeconds": round(time.monotonic() - start, 3),
        "checks": [{k: c[k] for k in ("n", "case", "check", "reqs", "ok")} for c in t.checks],
        "failures": t.failures,
    }
    if t.notes:
        rec["notes"] = t.notes
    if harness_error:
        rec["harnessError"] = True
    return rec


def norm(text: str) -> str:
    """Documentation text compared after removing backticks and asterisks and collapsing whitespace."""
    return re.sub(r"\s+", " ", text.replace("`", "").replace("*", "")).strip()
