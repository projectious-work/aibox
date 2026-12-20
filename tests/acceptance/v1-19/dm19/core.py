"""Shared plumbing: contract access, process running, the checker driver, the
journey framework and the gate prerequisites."""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import schema as jschema
from .model import sha256_file

SUITE = Path(__file__).resolve().parent.parent
DEFAULT_REPO = SUITE.parent.parent.parent
SPEC_REL = "docs/specs/docs-matrix/v1"
TIMEOUT = 180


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
    """Read access to the frozen specification and its fixtures."""

    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.spec = self.repo / SPEC_REL
        self.fx = self.spec / "fixtures"
        self._cache: dict[str, Any] = {}

    def path(self, rel: str, *, base: str = "fixtures") -> Path:
        root = {"fixtures": self.fx, "spec": self.spec, "repo": self.repo}[base]
        p = root / rel
        if not p.exists():
            shown = {"fixtures": f"{SPEC_REL}/fixtures/", "spec": f"{SPEC_REL}/", "repo": ""}[base] + rel
            raise MissingInput(shown)
        return p

    def text(self, rel: str, *, base: str = "fixtures") -> str:
        return self.path(rel, base=base).read_text(encoding="utf-8")

    def json(self, rel: str, *, base: str = "fixtures") -> Any:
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
        return self.json("interfaces.json", base="spec")

    def schema(self, name: str) -> dict:
        return self.json(f"schemas/{name}.schema.json", base="spec")

    def freeze_problems(self) -> dict[str, list[str]]:
        missing, changed = [], []
        for line in self.text("FREEZE.sha256", base="spec").splitlines():
            if not line.strip():
                continue
            digest, name = line.split(None, 1)
            p = self.spec / name.strip().lstrip("*")
            if not p.is_file():
                missing.append(f"{SPEC_REL}/{name.strip()}")
            elif sha256_file(p) != digest:
                changed.append(f"{SPEC_REL}/{name.strip()}")
        return {"missing": missing, "changed": changed}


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
            return s if len(s) <= limit else s[:limit] + f"... [{len(s) - limit} more characters]"
        return {"command": shlex.join(self.argv), "cwd": self.cwd, "exit": self.exit,
                "timedOut": self.timed_out, "stdout": cut(self.out), "stderr": cut(self.err)}


def run(argv: list[str], *, env: dict[str, str], cwd: str | os.PathLike, stdin: bytes | None = None,
        timeout: float = TIMEOUT, on_start: Callable[[subprocess.Popen], None] | None = None) -> Result:
    """Run a command with exactly `env` (nothing is inherited) under a time limit."""
    try:
        proc = subprocess.Popen(argv, env=env, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                start_new_session=True)
    except OSError as exc:
        return Result(list(argv), str(cwd), 127, b"", f"cannot start: {exc}".encode())
    if on_start:
        on_start(proc)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
        timed = False
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, 9)
        out, err = proc.communicate()
        timed = True
    return Result(list(argv), str(cwd), None if timed else proc.returncode, out or b"", err or b"", timed)


# --------------------------------------------------------------------------- framework
@dataclass
class Journey:
    id: str
    kind: str
    covers: list[str]
    func: Callable


REGISTRY: dict[str, Journey] = {}
ORDER = [f"J-DM-{n:02d}" for n in range(1, 15)]
GATE_JOURNEYS = ("J-DM-10", "J-DM-11", "J-DM-12", "J-DM-13")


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
    docs_matrix: str | None
    aibox: str | None
    work: Path
    hugo: str | None = None
    node: str | None = None
    go: str | None = None
    npm: str | None = None
    lts0_commit: str | None = None
    gate_image_digest: str | None = None
    gate_mode: str = "gate"          # "gate" or "selftest" (this suite's own unit tests)
    contract: Contract | None = None
    cache: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.contract is None:
            self.contract = Contract(self.repo)

    @property
    def path_env(self) -> str:
        return os.environ.get("DM19_PATH", "/usr/local/bin:/usr/bin:/bin")


GATE_CACHE_VARS = {
    "hugo": ("HUGO_CACHEDIR",),
    "npm": ("NPM_CONFIG_CACHE", "npm_config_cache"),
    "go": ("GOMODCACHE",),
}


def _nonempty_dir(p: str | None) -> bool:
    return bool(p) and os.path.isdir(p) and any(True for _ in os.scandir(p))


def network_interfaces() -> list[str]:
    """Network interfaces other than loopback (the gate runs with --network none)."""
    base = "/sys/class/net"
    try:
        return sorted(n for n in os.listdir(base) if n != "lo")
    except OSError:
        return []


def gate_problems(tools: Tools) -> list[str]:
    """Why this run is not a gate run (gate.run, gate.prerequisites). Each entry becomes
    "missing input: ..." and a journey that needs the gate fails with them; it never passes."""
    probs: list[str] = []
    if tools.gate_mode == "selftest":
        return probs
    for name, exe in (("hugo", tools.hugo), ("go", tools.go), ("npm", tools.npm), ("node", tools.node),
                      ("jq", shutil.which("jq")), ("git", shutil.which("git"))):
        if not exe:
            probs.append(f"{name} in the gate image (not on PATH)")
    for label, names in GATE_CACHE_VARS.items():
        val = next((os.environ[n] for n in names if os.environ.get(n)), None)
        if label == "go" and not val and os.environ.get("GOPATH"):
            val = os.path.join(os.environ["GOPATH"], "pkg", "mod")
        if not _nonempty_dir(val):
            probs.append(f"primed {label} cache ({'/'.join(names)} must name a non-empty directory; run tools/docs-build/prime.sh online first)")
    if not (tools.repo / "tools/docs-build/prime.sh").is_file():
        probs.append("tools/docs-build/prime.sh in the repository (gate.prerequisites)")
    nets = network_interfaces()
    if nets:
        probs.append(f"--network none (the run has network interfaces {nets}; the gate image runs with podman run --network none)")
    if not tools.gate_image_digest:
        probs.append("--gate-image-digest (the digest of localhost/aibox-docs-build:go1.27.0, recorded as gateImageDigest)")
    if not tools.lts0_commit:
        probs.append("--lts0-commit (the recorded lts/v0 commit, the same in J-DM-10, J-DM-11 and J-DM-13)")
    return probs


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
              expected: Any = None, actual: Any = None) -> bool:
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
            fail["observed"] = result.describe()
        self.failures.append(fail)
        return False

    def eq(self, actual: Any, expected: Any, message: str, **kw) -> bool:
        return self.check(jschema.equal(actual, expected), message, expected=expected, actual=actual, **kw)

    def missing(self, what: str, why: str = "", reqs: str | list[str] = ()) -> bool:
        return self.check(False, f"missing input: {what}" + (f" ({why})" if why else ""), reqs=reqs)

    def note(self, text: str) -> None:
        self.notes.append({"case": self.case_label, "note": text})

    def need_gate(self) -> bool:
        """True when the gate prerequisites hold; otherwise records every missing input."""
        probs = gate_problems(self.tools)
        for p in probs:
            self.missing(p, reqs="DM-085")
        return not probs

    # ---- running the product
    def env(self, home: str | os.PathLike, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {"PATH": self.tools.path_env, "HOME": str(home), "LANG": "C"}
        env.update(extra or {})
        return env

    def dm(self, args: list[str], *, cwd=None, stdin: bytes | None = None, timeout: float = 120) -> Result:
        exe = self.tools.docs_matrix
        if not exe:
            raise MissingInput("--docs-matrix", "the scripts/docs-matrix executable under test")
        home = self.tools.cache.setdefault("home", tempfile.mkdtemp(prefix="dm-home-", dir=self.tools.work))
        return run([exe, *[str(a) for a in args]], env=self.env(home), cwd=cwd or self.tools.work, stdin=stdin, timeout=timeout)

    def fx(self, rel: str) -> str:
        return str(self.c.path(rel))

    def schema_errors(self, instance: Any, name: str, limit: int = 6) -> list[str]:
        return jschema.validate(instance, self.c.schema(name))[:limit]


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
    if not t.checks:
        rec["outcome"] = "failed"
        rec["failures"].append({"check": "the journey ran no check", "reqs": [], "case": ""})
        rec["checksFailed"] = 1
    if t.notes:
        rec["notes"] = t.notes
    if harness_error:
        rec["harnessError"] = True
    return rec
