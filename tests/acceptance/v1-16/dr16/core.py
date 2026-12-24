"""Journey registry, check recording, process running, tree snapshots, schema validation."""
from __future__ import annotations

import hashlib
import json
import os
import signal
import stat
import subprocess
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from . import contract as C

import v108.schema as S


class InfrastructureError(Exception):
    """The harness cannot run (exit 2)."""


class Missing(Exception):
    """An input the journey needs was not given: the journey fails with this message, never passes."""


@dataclass
class Tools:
    repo: Path
    work: Path
    aibox: str | None = None            # release build (no seam tags) or the build named by --aibox
    aibox_seams: str | None = None      # built with -tags drtest (seams AIBOX_TEST_DR_*)
    uv: str | None = None
    node: str | None = None
    go: str | None = None
    openssl: str | None = None
    strace: str | None = None
    hint: bool = False                  # self-test only: tell a stand-in product which case it is run for (env DR16_CASE)
    canaries: list = field(default_factory=list)
    jobs: int = 2
    timeout: float = 60


MAX_DETAIL = 700
REGISTRY: dict[str, "JourneyDef"] = {}


class JourneyDef:
    def __init__(self, jid, fn, kind="offline"):
        self.jid, self.fn, self.kind = jid, fn, kind
        self.covers: list[str] = []


def journey(jid: str):
    def deco(fn):
        REGISTRY[jid] = JourneyDef(jid, fn)
        return fn
    return deco


def cut(x, n=MAX_DETAIL) -> str:
    s = x if isinstance(x, str) else json.dumps(x, default=str)
    return s if len(s) <= n else s[:n] + f"...[{len(s) - n} more]"


class Ctx:
    def __init__(self, jid: str, tools: Tools):
        self.jid, self.t = jid, tools
        self.checks: list[dict] = []
        self.skipped: list[dict] = []
        self.notes: dict = {}
        self.cleanups: list = []

    def check(self, cond, label, detail=None) -> bool:
        rec = {"label": label, "ok": bool(cond)}
        if not cond and detail is not None:
            rec["detail"] = cut(detail)
        self.checks.append(rec)
        return bool(cond)

    def eq(self, actual, expected, label, extra=None) -> bool:
        return self.check(actual == expected, label, {"actual": actual, "expected": expected, "extra": extra})

    def skip(self, label, reason):
        """A check the contract names but this suite cannot make (READINGS.md): recorded, never counted as passed."""
        self.skipped.append({"label": label, "reason": reason})

    def need(self, value, what):
        if not value:
            self.check(False, f"missing input: {what}")
            raise Missing(what)
        return value

    def cleanup(self):
        for fn in reversed(self.cleanups):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass


def run_journey(jd: JourneyDef, tools: Tools) -> dict:
    ctx = Ctx(jd.jid, tools)
    t0, reason = time.time(), None
    try:
        jd.fn(ctx)
    except Missing as exc:
        reason = f"missing input: {exc}"
    except InfrastructureError:
        raise
    except Exception:  # noqa: BLE001 - a crash of the journey is a failure with the trace
        ctx.check(False, "the journey ran to its end", traceback.format_exc()[-650:])
        reason = "journey code raised"
    finally:
        ctx.cleanup()
    failed = [c for c in ctx.checks if not c["ok"]]
    return {"journey": jd.jid, "covers": jd.covers, "kind": jd.kind,
            "outcome": "passed" if ctx.checks and not failed else "failed",
            "checksPassed": len(ctx.checks) - len(failed), "checksFailed": len(failed), "reason": reason or (None if ctx.checks else "no check ran"),
            "durationSeconds": round(time.time() - t0, 1), "failures": failed[:40], "skipped": ctx.skipped, "notes": ctx.notes}


# ---- processes ---------------------------------------------------------------------------------------------------
@dataclass
class Res:
    argv: list
    exit: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool
    seconds: float

    @property
    def out(self): return self.stdout.decode("utf-8", "replace")
    @property
    def err(self): return self.stderr.decode("utf-8", "replace")


def run(argv, *, env, cwd, timeout=60, stdin=None, user=None) -> Res:
    """Run `argv` with exactly `env`; kill the whole process group at the timeout (a hang is a failed check, never a hang of the suite)."""
    t0 = time.monotonic()
    p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, close_fds=True)
    timed = False
    try:
        out, err = p.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed = True
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
    return Res(list(argv), None if timed else p.returncode, out or b"", err or b"", timed, round(time.monotonic() - t0, 3))


def parse_envelope(out: str):
    """The single envelope of --format json: exactly one line and one LF. Returns (doc | None, problem | None)."""
    if not out.endswith("\n") or out.count("\n") != 1:
        return None, f"stdout is not exactly one line ending in LF ({out.count(chr(10))} LF)"
    try:
        d = json.loads(out)
    except ValueError as exc:
        return None, f"stdout is not JSON: {exc}"
    return (d, None) if isinstance(d, dict) else (None, "stdout JSON is not an object")


# ---- tree snapshots ----------------------------------------------------------------------------------------------
def snapshot(root, exclude=()) -> dict:
    """path -> (type, mode, size, mtime_ns, sha256 | link target). FIFOs, sockets and devices are never opened."""
    out = {}
    root = str(root)
    if not os.path.lexists(root):
        return out
    for dp, dn, fn in os.walk(root, followlinks=False):
        dn.sort()
        for name in sorted(dn + fn):
            p = os.path.join(dp, name)
            rel = os.path.relpath(p, root)
            if any(rel == e or rel.startswith(e + os.sep) for e in exclude):
                continue
            try:
                st = os.lstat(p)
            except OSError as exc:
                out[rel] = ("error", str(exc))
                continue
            m = st.st_mode
            if stat.S_ISLNK(m):
                out[rel] = ("link", stat.S_IMODE(m), 0, st.st_mtime_ns, os.readlink(p))
            elif stat.S_ISDIR(m):
                out[rel] = ("dir", stat.S_IMODE(m), 0, st.st_mtime_ns, "")
            elif stat.S_ISREG(m):
                try:
                    h = hashlib.sha256(Path(p).read_bytes()).hexdigest() if st.st_size < (64 << 20) and (m & 0o444) else "unreadable"
                except OSError:
                    h = "unreadable"
                out[rel] = ("file", stat.S_IMODE(m), st.st_size, st.st_mtime_ns, h)
            else:
                out[rel] = ("special", stat.S_IMODE(m), 0, st.st_mtime_ns, "")
    return out


def snap_diff(a: dict, b: dict) -> list[str]:
    ch = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            ch.append(f"{k}: {a.get(k)} -> {b.get(k)}")
    return ch


# ---- schemas -----------------------------------------------------------------------------------------------------
_loaded = False


def _register():
    global _loaded
    if _loaded:
        return
    for d in (C.DOC, C.GUI, C.OI, C.LC, C.OC, C.REPO / "docs/specs/settings-and-logging/v1"):
        for p in sorted((d / "schemas").glob("*.json")) if (d / "schemas").exists() else []:
            try:
                doc = C.load(p)
            except ValueError:
                continue
            if isinstance(doc, dict) and "$id" in doc:
                S.REGISTRY.by_id.setdefault(doc["$id"], doc)
    _loaded = True


def schema_errors(schema_path, instance, pointer=None) -> list[str]:
    _register()
    doc = C.load(schema_path)
    if pointer:
        sub = doc
        for part in pointer.strip("/").split("/"):
            sub = sub[part]
        doc = {"$defs": doc.get("$defs", {}), "$id": doc.get("$id"), **sub}
    try:
        return S.Validator(doc).errors(instance)
    except S.UnsupportedKeyword as exc:
        return [f"validator limitation: {exc}"]


def check_result_errors(data) -> list[str]:
    return schema_errors(C.DOC / "schemas/check-result.schema.json", data)


def envelope_errors(env) -> list[str]:
    _register()
    if isinstance(env, dict) and env.get("operation") in ("read_logs", "invalid_request"):
        # operator-interface@v6 operation-result.schema.json supersedes the closed payload of read_logs in operation-core@v1 (its description, baseline.relation)
        return schema_errors(C.OI / "schemas/operation-result.schema.json", env)
    for p in (C.OC / "schemas").glob("operation-result*.json"):
        return schema_errors(p, env)
    return schema_errors(C.OI / "schemas/operation-result.schema.json", env)


# ---- the documentation site, built once for every journey that needs it (no concurrent builds in one tree) ---------------------------------
_SITE_LOCK = threading.Lock()
_SITE: dict = {}


def shared_site(ctx: "Ctx", repo: Path) -> tuple["Res", Path]:
    """Build the v1 site once for the whole run (J-DR-17, J-GD-10, J-OI-25): the journeys wait for one another and share the result.
    Two builds in one tree write the same intermediate directories."""
    with _SITE_LOCK:
        if "res" not in _SITE:
            dest = Path(ctx.t.work, "site-shared")
            _SITE["dest"] = dest
            _SITE["res"] = run(["bash", str(repo / "scripts/build-docs.sh"), "--destination", str(dest)], env={**os.environ, "DOCS_BUILD_OFFLINE": "1"},
                               cwd=str(repo), timeout=1200)
    return _SITE["res"], _SITE["dest"]
