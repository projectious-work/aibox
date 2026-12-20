"""Shared plumbing of the V1-14 offline suite: contract access, process running, hashing, canonical
JSON, canaries, evidence and the journey framework (label and detail per check, like the V1-09 suite).

Nothing here depends on product code. Every journey input that does not exist is a failed check whose
detail starts with `missing input:`; it is never a pass and never a skip."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import schema as jschema

SUITE = Path(__file__).resolve().parent.parent
DEFAULT_REPO = SUITE.parent.parent.parent
SPEC_REL = "docs/specs/audio-bridge/v1"
SPEC_ID = "audio-bridge@v1"
MAX_DETAIL = 900
TIMEOUT = 120


class InfrastructureError(Exception):
    """The suite cannot run at all (exit 2): a bad invocation or an unusable work area."""


class MissingInput(Exception):
    """A journey input does not exist. The journey fails and names it."""

    def __init__(self, what: str, why: str = ""):
        super().__init__(f"missing input: {what}" + (f" ({why})" if why else ""))
        self.what, self.why = what, why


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

    @property
    def interfaces(self) -> dict:
        return self.json("interfaces.json")

    def schema(self, name: str) -> dict:
        return self.json(f"schemas/{name}.schema.json")

    def fixture(self, rel: str) -> Any:
        return self.json(f"fixtures/{rel}")

    def fixture_text(self, rel: str) -> str:
        return self.text(f"fixtures/{rel}")

    def scenario_ids(self, scope: str) -> list[str]:
        d = self.spec / "fixtures/diagnostics/scenarios"
        if not d.is_dir():
            raise MissingInput(f"{SPEC_REL}/fixtures/diagnostics/scenarios")
        return sorted(p.stem for p in d.glob(f"{scope[0]}[0-9][0-9]-*.json"))

    def scenario(self, sid: str) -> dict:
        return self.fixture(f"diagnostics/scenarios/{sid}.json")

    def expected(self, s: dict) -> Any:
        return self.fixture(s["expected"])

    def freeze_entries(self) -> list[tuple[str, str]]:
        out = []
        for line in self.text("FREEZE.sha256").splitlines():
            if line.strip():
                digest, name = line.split(None, 1)
                out.append((digest, name.strip().lstrip("*")))
        return out

    def freeze_problems(self) -> dict[str, list[str]]:
        missing, changed = [], []
        for digest, name in self.freeze_entries():
            p = self.spec / name
            if not p.is_file():
                missing.append(f"{SPEC_REL}/{name}")
            elif sha256_file(p) != digest:
                changed.append(f"{SPEC_REL}/{name}")
        return {"missing": missing, "changed": changed}

    def journeys_table(self) -> list[tuple[str, str, list[str]]]:
        """(id, kind, covered requirement ids) of every journey of journeys.md."""
        text = self.text("journeys.md")
        out = []
        for block in re.split(r"^### ", text, flags=re.M)[1:]:
            m = re.match(r"(J-AU-\d\d):", block)
            if not m:
                continue
            kind = re.search(r"\*\*Kind:\*\* (\w+)", block)
            cov = re.search(r"\*\*Covers:\*\* (.*)", block)
            out.append((m.group(1), kind.group(1) if kind else "?", re.findall(r"AU-\d{3}", cov.group(1)) if cov else []))
        return out


# --------------------------------------------------------------------------- hashing and json
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: os.PathLike | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def canon(value: Any) -> str:
    """Canonical JSON: sorted keys, no insignificant whitespace (INDEX.json `normalization`)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def cut(x: Any, n: int = MAX_DETAIL) -> str:
    s = x if isinstance(x, str) else json.dumps(x, default=str, sort_keys=True)
    return s if len(s) <= n else s[:n] + f"...[{len(s) - n} more]"


def json_diff(actual: Any, expected: Any, path: str = "$", limit: int = 8) -> list[str]:
    """Where two JSON values differ (for the detail of a failed equality)."""
    out: list[str] = []

    def walk(a, e, p):
        if len(out) >= limit:
            return
        if isinstance(a, dict) and isinstance(e, dict):
            for k in sorted(set(a) | set(e)):
                if k not in a:
                    out.append(f"{p}.{k}: missing (expected {cut(e[k], 80)})")
                elif k not in e:
                    out.append(f"{p}.{k}: unexpected ({cut(a[k], 80)})")
                else:
                    walk(a[k], e[k], f"{p}.{k}")
        elif isinstance(a, list) and isinstance(e, list) and len(a) == len(e):
            for i, (x, y) in enumerate(zip(a, e)):
                walk(x, y, f"{p}[{i}]")
        elif not jschema.equal(a, e):
            out.append(f"{p}: {cut(a, 100)} != expected {cut(e, 100)}")

    walk(actual, expected, path)
    return out


def schema_errors(instance: Any, schema: dict, limit: int = 8) -> list[str]:
    return jschema.validate(instance, schema)[:limit]


# --------------------------------------------------------------------------- canaries
CANARY_RE = re.compile(r"AIBOX-CANARY-[0-9a-f]{32}")


def new_canary() -> str:
    return "AIBOX-CANARY-" + secrets.token_hex(16)


def audio_marker() -> bytes:
    """The 32-byte audio canary marker of a run (interfaces.json `canary`).

    It is written after the samples of a fake `parec`. To leave the peak class of the scenario alone, every
    16-bit sample of the marker has a magnitude of at most 3 (R-A5); 16 samples of 7 values keep it unique."""
    out = bytearray()
    for _ in range(16):
        v = secrets.randbelow(7) - 3
        out += (v & 0xFFFF).to_bytes(2, "little")
    return bytes(out)


def bytes_forms(raw: bytes) -> dict[str, bytes]:
    """Raw, hex and the three base64 alignments of a byte string."""
    forms = {"raw": raw, "hex": raw.hex().encode(), "hex-upper": raw.hex().upper().encode()}
    for k in range(3):
        tail = raw[(3 - k) % 3:]
        tail = tail[:len(tail) // 3 * 3]
        if tail:
            forms[f"base64-{k}"] = base64.b64encode(tail)
    return forms


def scan_bytes(data: bytes, secrets_: list[bytes]) -> list[str]:
    found = []
    for i, s in enumerate(secrets_):
        for name, form in bytes_forms(s).items():
            if form and form in data:
                found.append(f"#{i}:{name}")
    return found


def scan_tree(root: Path, secrets_: list[bytes]) -> list[str]:
    hits = []
    for dp, _d, files in os.walk(root):
        for f in files:
            p = Path(dp) / f
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            hits += [f"{p.relative_to(root)}: {h}" for h in scan_bytes(data, secrets_)]
    return hits


def scanner_self_test() -> list[str]:
    """Plant each form in a buffer and require the scanner to find it, and not to find it in clean data."""
    marker = audio_marker()
    problems = []
    for name, form in bytes_forms(marker).items():
        if not scan_bytes(b"prefix-" + form + b"-suffix", [marker]):
            problems.append(f"{name} not found")
    if scan_bytes(b"nothing to see here", [marker]):
        problems.append("false positive on clean data")
    return problems


# --------------------------------------------------------------------------- processes
@dataclass
class Result:
    argv: list[str]
    cwd: str
    exit: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    elapsed: float = 0.0
    stderr_lines: list[tuple[float, bytes]] = field(default_factory=list)  # (wall time, line)

    @property
    def out(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def err(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.stdout.decode("utf-8"))

    def describe(self, limit: int = 600) -> dict:
        return {"argv": self.argv, "exit": self.exit, "timedOut": self.timed_out,
                "stdout": cut(self.out, limit), "stderr": cut(self.err, limit)}


def run(argv: list[str], *, env: dict[str, str], cwd: str | os.PathLike, stdin: bytes | None = None,
        timeout: float = TIMEOUT) -> Result:
    """Run a command with exactly `env` (nothing is inherited), a time limit and timestamps of stderr lines."""
    t0 = time.monotonic()
    proc = subprocess.Popen([str(a) for a in argv], env=env, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, start_new_session=True)
    err_lines: list[tuple[float, bytes]] = []
    out_buf: list[bytes] = []

    def pump_err():
        for line in iter(proc.stderr.readline, b""):
            err_lines.append((time.time(), line))

    def pump_out():
        for chunk in iter(lambda: proc.stdout.read(65536), b""):
            out_buf.append(chunk)

    te, to = threading.Thread(target=pump_err, daemon=True), threading.Thread(target=pump_out, daemon=True)
    te.start()
    to.start()
    if stdin is not None:
        try:
            proc.stdin.write(stdin)
            proc.stdin.close()
        except OSError:
            pass
    timed = False
    try:
        code: int | None = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        code, timed = None, True
    te.join(5)
    to.join(5)
    with contextlib.suppress(OSError):
        os.killpg(proc.pid, signal.SIGKILL)  # leave no child of the product behind
    return Result([str(a) for a in argv], str(cwd), code, b"".join(out_buf), b"".join(l for _t, l in err_lines), timed,
                  time.monotonic() - t0, err_lines)


def tree_digest(root: os.PathLike | str, *, content: bool = True) -> str:
    """A digest of a directory tree: relative path, type, mode, size, mtime and content."""
    h = hashlib.sha256()
    root = Path(root)
    if not root.exists():
        return "absent"
    for dp, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files + dirs):
            p = Path(dp) / name
            try:
                st = p.lstat()
            except OSError:
                continue
            kind = "l" if stat.S_ISLNK(st.st_mode) else "d" if stat.S_ISDIR(st.st_mode) else "f"
            h.update(f"{p.relative_to(root)}|{kind}|{st.st_mode:o}|{st.st_size}|{st.st_mtime_ns}\n".encode())
            if kind == "f" and content:
                with contextlib.suppress(OSError):
                    h.update(sha256_file(p).encode())
    return h.hexdigest()


def write(path: Path, data: str | bytes, mode: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    if mode is not None:
        os.chmod(path, mode)
    return path


def which(name: str, path: str | None = None) -> str | None:
    return shutil.which(name, path=path)


# --------------------------------------------------------------------------- what a run was given
@dataclass
class Tools:
    repo: Path
    work: Path
    aibox: str | None = None
    aibox_audio: str | None = None
    aibox_audio_test: str | None = None
    go: str | None = None
    hugo: str | None = None
    uv: str | None = None
    strace: str | None = None
    unshare: str | None = None
    contract: Contract | None = None
    marker: bytes = field(default_factory=audio_marker)
    decoy: str = field(default_factory=new_canary)
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.contract is None:
            self.contract = Contract(self.repo)


# --------------------------------------------------------------------------- the journey framework
@dataclass
class JourneyDef:
    jid: str
    fn: Callable
    docstring_reqs: list[str]


REGISTRY: dict[str, JourneyDef] = {}


def journey(jid: str):
    def deco(fn):
        REGISTRY[jid] = JourneyDef(jid, fn, sorted(set(re.findall(r"AU-\d{3}", fn.__doc__ or ""))))
        return fn
    return deco


class Ctx:
    """Per-journey state: checks with a label and a detail, temp dirs, notes."""

    def __init__(self, jid: str, tools: Tools):
        self.jid, self.tools = jid, tools
        self.checks: list[dict] = []
        self.notes: dict = {}
        self._dirs: list[Path] = []
        self._n = 0

    @property
    def c(self) -> Contract:
        return self.tools.contract

    # recording
    def check(self, cond, label: str, detail=None) -> bool:
        rec = {"label": label, "ok": bool(cond)}
        if not cond and detail is not None:
            rec["detail"] = cut(detail)
        self.checks.append(rec)
        return bool(cond)

    def eq(self, actual, expected, label: str) -> bool:
        return self.check(jschema.equal(actual, expected), label, {"actual": actual, "expected": expected})

    def missing(self, what: str, why: str = "") -> bool:
        return self.check(False, "an input of this journey exists", f"missing input: {what}" + (f" ({why})" if why else ""))

    def note(self, key: str, value) -> None:
        self.notes[key] = value

    # inputs
    def need(self, attr: str, flag: str, what: str) -> str:
        p = getattr(self.tools, attr)
        if not p:
            raise MissingInput(flag, f"{what}; the option was not given")
        if not (os.path.isfile(p) and os.access(p, os.X_OK)):
            raise MissingInput(flag, f"{p} is not an executable file")
        return p

    def aibox(self) -> str:
        return self.need("aibox", "--aibox", "the built v1 aibox executable")

    def audio(self) -> str:
        return self.need("aibox_audio", "--aibox-audio", "the shipped aibox-audio executable")

    def audio_test(self) -> str:
        return self.need("aibox_audio_test", "--aibox-audio-test", "the aibox-audio-test build (tag audiotest)")

    def tool(self, attr: str, name: str, why: str) -> str:
        p = getattr(self.tools, attr)
        if not p:
            raise MissingInput(name, why)
        return p

    # resources
    def tmp(self, label: str = "t") -> Path:
        self._n += 1
        d = Path(tempfile.mkdtemp(prefix=f"{self.jid.lower()}-{self._n}-{label}-", dir=self.tools.work))
        os.chmod(d, 0o755)
        self._dirs.append(d)
        return d

    def cleanup(self) -> None:
        for d in self._dirs:
            for dp, dns, fns in os.walk(d):  # a read-only tree must still be removable
                for n in dns + fns:
                    with contextlib.suppress(OSError):
                        if not os.path.islink(os.path.join(dp, n)):
                            os.chmod(os.path.join(dp, n), 0o700 if n in dns else 0o600)
            with contextlib.suppress(OSError):
                os.chmod(d, 0o700)
            shutil.rmtree(d, ignore_errors=True)


def run_journey(jd: JourneyDef, tools: Tools, covers: list[str]) -> dict:
    ctx = Ctx(jd.jid, tools)
    t0 = time.time()
    reason = None
    try:
        jd.fn(ctx)
    except MissingInput as exc:
        ctx.check(False, "an input of this journey exists", str(exc))
        reason = str(exc)
    except Exception:  # noqa: BLE001 - a crash of the journey is a failure of it, with the trace
        ctx.check(False, "the journey ran to its end", traceback.format_exc()[-1500:])
        reason = "journey code raised"
    finally:
        ctx.cleanup()
    failed = [c for c in ctx.checks if not c["ok"]]
    return {"journey": jd.jid, "covers": covers, "outcome": "passed" if ctx.checks and not failed else "failed",
            "checks": len(ctx.checks), "checksFailed": len(failed),
            "reason": reason or (None if ctx.checks else "no check ran"),
            "durationSeconds": round(time.time() - t0, 1), "failures": failed[:60], "notes": ctx.notes}


def dump(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n")
