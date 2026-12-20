"""Shared plumbing: contract access, process running, privilege drop, hashing,
canonical JSON, canaries and the journey framework."""

from __future__ import annotations

import base64
import contextlib
import gzip
import hashlib
import io
import json
import os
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
SPEC_REL = "docs/specs/harness-state/v2"
UNPRIV_UID = 65534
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
        root = self.spec if base == "spec" else self.repo
        p = root / rel
        if not p.exists():
            shown = rel if base == "spec" else rel
            raise MissingInput(shown if base != "spec" else f"{SPEC_REL}/{rel}")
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

    def schema(self, name: str) -> dict:
        return self.json(f"schemas/{name}.schema.json")

    def freeze_entries(self) -> list[tuple[str, str]]:
        out = []
        for line in self.text("FREEZE.sha256").splitlines():
            if line.strip():
                digest, name = line.split(None, 1)
                out.append((digest, name.strip().lstrip("*")))
        return out

    def freeze_problems(self) -> dict[str, list[str]]:
        """Files that FREEZE.sha256 lists, split into missing and changed."""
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


def jcs(value: Any) -> bytes:
    """RFC 8785 JSON Canonicalization Scheme for the value kinds the contract
    uses (objects, arrays, strings, integers, booleans, null)."""
    def enc(v: Any) -> str:
        if v is None:
            return "null"
        if v is True:
            return "true"
        if v is False:
            return "false"
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            if v != v or v in (float("inf"), float("-inf")):
                raise ValueError("non-finite number")
            if v.is_integer() and abs(v) < 1e21:
                return str(int(v))
            return repr(v)
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False)
        if isinstance(v, list):
            return "[" + ",".join(enc(x) for x in v) + "]"
        if isinstance(v, dict):
            keys = sorted(v, key=lambda k: k.encode("utf-16-be"))
            return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + enc(v[k]) for k in keys) + "}"
        raise TypeError(type(v))
    return enc(value).encode("utf-8")


def load_json_strict(text: str) -> Any:
    def no_dup(pairs):
        d = {}
        for k, v in pairs:
            if k in d:
                raise ValueError(f"duplicate key {k}")
            d[k] = v
        return d
    return json.loads(text, object_pairs_hook=no_dup)


def schema_errors(instance: Any, schema: dict, limit: int = 12) -> list[str]:
    return jschema.validate(instance, schema)[:limit]


# --------------------------------------------------------------------------- canaries

CANARY_RE = re.compile(r"AIBOX-CANARY-[0-9a-f]{32}")


def new_canary() -> str:
    return "AIBOX-CANARY-" + secrets.token_hex(16)


def canary_forms(canary: str) -> dict[str, bytes]:
    """The forms the scan looks for: raw, lowercase, hex and base64 at each of
    the three alignments (the part of the encoding that does not depend on the
    bytes around the canary)."""
    raw = canary.encode()
    forms = {"raw": raw, "lower": raw.lower(), "hex": raw.hex().encode()}
    for k in range(3):
        tail = raw[(3 - k) % 3:]
        tail = tail[:len(tail) // 3 * 3]
        forms[f"base64-offset-{k}"] = base64.b64encode(tail)
    return forms


def _decompress(data: bytes) -> list[bytes]:
    out = [data]
    if data[:2] == b"\x1f\x8b":
        with contextlib.suppress(Exception):
            out.append(gzip.decompress(data))
    if data[:4] == b"\x28\xb5\x2f\xfd":
        with contextlib.suppress(Exception):
            try:
                from compression import zstd  # Python 3.14+
                out.append(zstd.decompress(data))
            except ImportError:
                out.append(subprocess.run(["zstd", "-dc"], input=data, capture_output=True,
                                          timeout=60, check=True).stdout)
    return out


def scan_bytes(data: bytes, canaries: list[str]) -> list[str]:
    """Names of the canary forms found in `data` (raw, hex, base64, after decompression)."""
    found: list[str] = []
    views = _decompress(data)
    for canary in canaries:
        for name, form in canary_forms(canary).items():
            if any(form in v for v in views):
                found.append(f"{canary[-6:]}:{name}")
    return found


def scanner_self_test(canaries: list[str] | None = None) -> list[str]:
    """Plant every form in a plain buffer and a gzip stream (and zstd when
    available) and require the scanner to find each. Returns the problems."""
    canary = new_canary()
    problems = []
    for name, form in canary_forms(canary).items():
        planted = b"prefix-" + form + b"-suffix"
        if not scan_bytes(planted, [canary]):
            problems.append(f"plain {name} not found")
        if not scan_bytes(gzip.compress(planted), [canary]):
            problems.append(f"gzip {name} not found")
    # base64 of the canary embedded inside a larger base64 text at each alignment
    for off in range(3):
        blob = base64.b64encode(b"\0" * off + b"xx" + canary.encode() + b"yy").decode()
        if not scan_bytes(blob.encode(), [canary]):
            problems.append(f"embedded base64 alignment {off} not found")
    if scan_bytes(b"nothing to see here", [canary]):
        problems.append("false positive on clean data")
    return problems


def scan_tree(root: Path, canaries: list[str]) -> list[str]:
    hits = []
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            p = Path(dirpath) / f
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            for h in scan_bytes(data, canaries):
                hits.append(f"{p.relative_to(root)}: {h}")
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
    note: str = ""
    env_names: list[str] = field(default_factory=list)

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
        return {"command": shlex.join(self.argv), "cwd": self.cwd, "exit": self.exit,
                "timedOut": self.timed_out, "stdout": cut(self.out), "stderr": cut(self.err),
                **({"note": self.note} if self.note else {})}


def run(argv: list[str], *, env: dict[str, str], cwd: str | os.PathLike, stdin: bytes | None = None,
        timeout: float = TIMEOUT) -> Result:
    """Run a command with exactly `env` (nothing is inherited) under a time limit."""
    proc = subprocess.Popen(argv, env=env, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                            start_new_session=True)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
        timed = False
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, 9)
        out, err = proc.communicate()
        timed = True
    return Result(list(argv), str(cwd), None if timed else proc.returncode, out or b"", err or b"", timed,
                  env_names=sorted(env))


def base_env(home: str | os.PathLike, path: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """The journey environment: PATH, HOME, LANG and what the journey adds. No
    AIBOX_*, XDG_* or developer variable is inherited."""
    env = {"PATH": path, "HOME": str(home), "LANG": "C"}
    for k, v in (extra or {}).items():
        env[k] = v
    return env


class Privilege:
    """Runs commands as uid and gid 65534 through setpriv (HS-127).

    mode "setpriv": the runner must be root and setpriv must switch the uid;
    otherwise `ensure()` raises MissingInput and the journey fails.
    mode "self": only for the harness's own unit tests, which run as an
    ordinary user (who honours mode bits); it is refused when the runner is root.
    """

    def __init__(self, mode: str = "setpriv", setpriv: str | None = None):
        if mode not in ("setpriv", "self"):
            raise ValueError(mode)
        self.mode = mode
        self.setpriv = setpriv or shutil.which("setpriv")
        self._checked: str | None = None

    def ensure(self) -> None:
        if self._checked == "ok":
            return
        if self.mode == "self":
            if os.geteuid() == 0:
                raise MissingInput("an unprivileged runner", "mode self is refused for root: root ignores mode bits")
            self._checked = "ok"
            return
        if os.geteuid() != 0:
            raise MissingInput("root privileges for setpriv", f"the permission steps run as uid {UNPRIV_UID} through setpriv and the runner is uid {os.geteuid()}")
        if not self.setpriv:
            raise MissingInput("setpriv", "HS-127: the permission steps need util-linux setpriv")
        cp = subprocess.run(self.wrap(["id", "-u"]), capture_output=True, text=True, timeout=30,
                            env={"PATH": "/usr/bin:/bin"})
        if cp.returncode != 0 or cp.stdout.strip() != str(UNPRIV_UID):
            raise MissingInput("setpriv uid switch", f"setpriv could not switch to uid {UNPRIV_UID}: {cp.stderr.strip()[:200]}")
        self._checked = "ok"

    def wrap(self, argv: list[str]) -> list[str]:
        if self.mode == "self":
            return list(argv)
        return [self.setpriv or "setpriv", f"--reuid={UNPRIV_UID}", f"--regid={UNPRIV_UID}",
                "--clear-groups", *argv]

    def own(self, path: os.PathLike | str) -> None:
        """Give a directory the journey created to the unprivileged uid (recursively)."""
        if self.mode == "self":
            return
        for dirpath, dirs, files in os.walk(path):
            os.chown(dirpath, UNPRIV_UID, UNPRIV_UID)
            for name in files + dirs:
                with contextlib.suppress(OSError):
                    os.lchown(os.path.join(dirpath, name), UNPRIV_UID, UNPRIV_UID)

    def uid(self) -> int:
        return UNPRIV_UID if self.mode == "setpriv" else os.geteuid()


# --------------------------------------------------------------------------- files

def write(path: Path, data: str | bytes, mode: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)
    if mode is not None:
        os.chmod(path, mode)
    return path


def tree_digest(root: os.PathLike | str, *, content: bool = True) -> str:
    """A digest of a directory tree: relative path, type, mode, owner, size,
    modification time and (for readable regular files) content."""
    h = hashlib.sha256()
    root = Path(root)
    for dirpath, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files + dirs):
            p = Path(dirpath) / name
            try:
                st = p.lstat()
            except OSError:
                continue
            kind = "l" if stat.S_ISLNK(st.st_mode) else "d" if stat.S_ISDIR(st.st_mode) else "f"
            h.update(f"{p.relative_to(root)}|{kind}|{st.st_mode:o}|{st.st_uid}|{st.st_gid}|{st.st_size}|{st.st_mtime_ns}\n".encode())
            if kind == "f" and content:
                with contextlib.suppress(OSError):
                    h.update(sha256_file(p).encode())
    return h.hexdigest()


def file_state(path: Path) -> tuple | None:
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size, st.st_mode, st.st_uid, st.st_gid,
            sha256_file(path) if stat.S_ISREG(st.st_mode) else None,
            os.readlink(path) if stat.S_ISLNK(st.st_mode) else None)


def age(path: Path, when: int = 1000000000) -> None:
    """Give a file an old modification time so that a rewrite is visible."""
    os.utime(path, (when, when), follow_symlinks=False)


# --------------------------------------------------------------------------- the journey framework

UNSET = object()


@dataclass
class Journey:
    id: str
    kind: str
    covers: list[str]
    func: Callable


REGISTRY: dict[str, Journey] = {}
ORDER = ["J-HS-01", "J-HS-02", "J-HS-03", "J-HS-04", "J-HS-05", "J-HS-06", "J-HS-07", "J-HS-08", "J-HS-09"]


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
    harness_test: str | None
    work: Path
    go: str | None = None
    hugo: str | None = None
    node: str | None = None
    shipped: str | None = None  # prebuilt shipped aibox-harness (optional)
    priv: Privilege = field(default_factory=Privilege)
    contract: Contract | None = None
    bin_dir: Path | None = None
    canaries: list[str] = field(default_factory=list)
    shipped_cache: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.contract is None:
            self.contract = Contract(self.repo)

    @property
    def path_env(self) -> str:
        return "/usr/bin:/bin"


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

    # structure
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

    # checks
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

    # running products
    def env(self, home: str | os.PathLike, extra: dict[str, str] | None = None) -> dict[str, str]:
        return base_env(home, self.tools.path_env, extra)

    def aibox(self, args: list[str], *, home, cwd=None, extra_env=None, drop=False, stdin=None,
              timeout: float = TIMEOUT) -> Result:
        if not self.tools.aibox:
            raise MissingInput("--aibox", "the aibox executable under test")
        return self._run(self.tools.aibox, args, home, cwd, extra_env, drop, stdin, timeout)

    def harness(self, args: list[str], *, home, cwd=None, extra_env=None, drop=False, stdin=None,
                path: str | None = None, timeout: float = TIMEOUT) -> Result:
        if not self.tools.harness_test:
            raise MissingInput("--harness-test", "the aibox-harness-test executable")
        return self._run(self.tools.harness_test, args, home, cwd, extra_env, drop, stdin, timeout, path)

    def shipped(self, args: list[str], *, home, cwd=None, extra_env=None, drop=False,
                timeout: float = TIMEOUT) -> Result:
        return self._run(self.shipped_path(), args, home, cwd, extra_env, drop, None, timeout)

    def _run(self, exe, args, home, cwd, extra_env, drop, stdin, timeout, path=None) -> Result:
        env = self.env(home, extra_env)
        if path is not None:
            env["PATH"] = path
        argv = [exe, *args]
        if drop:
            self.tools.priv.ensure()
            argv = self.tools.priv.wrap(argv)
        return run(argv, env=env, cwd=cwd or home, stdin=stdin, timeout=timeout)

    def shipped_path(self) -> str:
        if self.tools.shipped:
            return self.tools.shipped
        cached = self.tools.shipped_cache.get("shipped")
        if cached:
            return cached
        from . import build
        p = build.build_shipped(self.tools, self.tmp("shipped"), self)
        self.tools.shipped_cache["shipped"] = p
        return p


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
