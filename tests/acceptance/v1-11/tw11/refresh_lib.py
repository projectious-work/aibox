"""Helpers shared by the refresh, record-store and inspect journeys."""

from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path

from . import mcp, seams
from .core import T, canon, jeq, write
from .j_generation import aibox_def
from .sandbox import Home

GEN = re.compile(r"generated/[0-9a-f]{12}\b")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
NOW = 1_800_000_000


def iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def norm(value, h: Home | None, rid: str | None):
    """Normalise a result for comparison with a fixture: the project root, the request ID, the generation ID, the input
    digest and the message text (free text) are replaced by placeholders."""
    def walk(v, key=""):
        if isinstance(v, str):
            if h is not None:
                v = v.replace(str(h.project), "/ROOT")
            if rid:
                v = v.replace(rid, "<ID>")
            v = GEN.sub("generated/<GEN>", v)
            if DIGEST.match(v):
                return "<DIGEST>"
            return v
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            out = {}
            for k, x in v.items():
                out[k] = "<MESSAGE>" if k == "message" and isinstance(x, str) and key == "error" else walk(x, k)
            return out
        return v
    return walk(copy.deepcopy(value))


def fixture_result(t: T, name: str, *, restart: bool | None = None) -> dict:
    doc = copy.deepcopy(t.c.fixture(f"results/{name}.json"))
    if restart is not None and "data" in doc:
        doc["data"]["sessionRestartRequired"] = restart
    return doc


def compare_result(t: T, doc: dict | None, name: str, h: Home, rid: str, *, restart: bool | None = False, reqs=("TW-190",)) -> None:
    """The result equals fixtures/results/<name>.json after normalization. Members `changedFiles` (a subset check: the
    fixtures show two of the paths), `message` and (where `restart` is not None) `sessionRestartRequired` follow
    READINGS R-RESULT; the rest is compared exactly."""
    if doc is None:
        t.check(False, f"{name}: a JSON result", reqs=list(reqs))
        return
    want = norm(fixture_result(t, name, restart=restart), None, t.c.fixture(f"results/{name}.json")["requestId"])
    got = norm(doc, h, rid)
    want_files = (want.get("data") or {}).pop("changedFiles", None)
    got_files = (got.get("data") or {}).pop("changedFiles", None)
    want.pop("schemaVersion", None)
    # R-SORT (READINGS.md): the order is that of the real paths; after normalization '<GEN>' replaces the generation ID and
    # the order of the placeholders is not the order of the paths.
    raw_files = (doc.get("data") or {}).get("changedFiles") or []
    if want_files is not None:
        t.check(isinstance(got_files, list) and raw_files == sorted(raw_files) and all(f in got_files for f in want_files),
                f"{name}: changedFiles is sorted and holds the paths of the fixture", reqs=list(reqs), expected=want_files, actual=got_files)
        if got_files:
            t.check(all(not f.startswith("/") for f in got_files), f"{name}: changedFiles are relative to $XDG_CONFIG_HOME", reqs=list(reqs), actual=got_files)
    elif got.get("data"):
        t.eq((got.get("data") or {}).get("changedFiles"), [], f"{name}: changedFiles is empty", reqs=list(reqs))
    got.pop("schemaVersion", None)
    # R-NOSERVER (READINGS.md): TW-006 adds reload_skipped_no_server where no tmux server runs; the fixtures that do not
    # list it describe a run with a server, which these scenarios do not start, so the warning is set aside there.
    if "reload_skipped_no_server" not in (want.get("warnings") or []):
        got["warnings"] = [w for w in got.get("warnings", []) if w != "reload_skipped_no_server"]
    # R-EVIDENCE (READINGS.md, SD-06): refresh-reload-failed.json has `evidence: []` although the same journey requires the
    # failed record of TW-232, and refresh-partial.json names it; a result names the record it saved, so the evidence of
    # the failed reload is the record and the fixture is read without it.
    # R-EFFECTS (READINGS.md, SD-07): refresh-partial.json lists the effects that matter to a reader (select, restore, the
    # unknown restore); the record of TW-232 holds every step, so the fixture is read as a subsequence of the effects.
    for key in ("completedEffects", "unknownEffects"):
        if name == "refresh-partial" and key in want and key in got:
            # a subsequence: the effects of the fixture appear in the record in the order of the fixture
            it = iter(got[key])
            if all(any(e == w for w in it) for e in want[key]):
                got[key] = list(want[key])
    if name == "refresh-reload-failed" and got.get("evidence") == ["operation-record:<ID>"]:
        got["evidence"] = []
    t.eq(got, want, f"{name}: the result equals the fixture after normalization", reqs=list(reqs))
    t.eq(t.c.validate("local-operation-result", doc), [], f"{name}: valid against local-operation-result.schema.json", reqs=list(reqs))


def expected_exit(doc: dict | None) -> int | None:
    """OPC-020 to OPC-026."""
    if not doc:
        return None
    err = doc.get("error") or {}
    if doc.get("outcome") in ("succeeded", "no_change"):
        return 0
    if doc.get("outcome") == "timed_out" or err.get("code") == "operation_timeout":
        return 124
    if doc.get("outcome") == "cancelled" or err.get("code") == "operation_cancelled":
        return 130
    if err.get("code") in ("rebuild_required", "session_restart_required", "migration_conflict", "recovery_required"):
        return 6
    return {"invalid_input": 2, "denied": 3, "missing_dependency": 4, "incompatible": 4}.get(err.get("category"), 5)


def lock_path(h: Home, config: str | None = None) -> Path:
    root = os.path.realpath(h.project)
    cfg = os.path.realpath(config or str(h.project / ".devcontainer" / "devcontainer.json"))
    key = hashlib.sha256(root.encode() + b"\0" + cfg.encode() + b"\0" + b"local").hexdigest()
    return h.local_store / f".refresh-{key}.lock"


class HeldLock:
    """Holds the refresh lock of the home's project with both flock(2) and POSIX locks (the kind is not stated)."""

    def __init__(self, h: Home):
        self.path = lock_path(h)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)

    def __enter__(self):
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.lockf(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return self

    def __exit__(self, *a):
        try:
            fcntl.lockf(self.fd, fcntl.LOCK_UN)
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)


def input_digest(h: Home) -> str | None:
    r, rid = h.cli(["inspect"])
    try:
        return r.json().get("inputDigest")
    except ValueError:
        return None


def mcp_client(h: Home, context: str = "local", extra: list[str] | None = None) -> mcp.Client:
    return mcp.Client([h.exe("aibox"), "mcp", "serve", "--context", context, *(extra or [])], h.env(), str(h.project))


def mcp_refresh(h: Home, **args) -> dict | None:
    c = mcp_client(h)
    try:
        reply = c.call("refresh_workspace", {"requestId": h.rid("m"), "projectRoot": str(h.project), **args})
        return mcp.structured(reply) if "result" in reply else {"_protocolError": reply.get("error")}
    finally:
        c.close()


def records(h: Home) -> list[Path]:
    return sorted(p for p in h.local_store.glob("*.json")) if h.local_store.is_dir() else []


def read_record(h: Home, rid: str) -> dict | None:
    p = h.local_store / f"{rid}.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def standard_home(t: T, *, tmux: str = "fake", workspace: dict | None = None, name: str = "demo", **kw) -> Home:
    h = Home(t, tmux=tmux, **kw)
    h.definition(aibox_def(workspace, name=name))
    return h


def flat_calls(h: Home, start: int = 0, name: str = "tmux") -> list[str]:
    """The tmux commands of the fake in order, one string each; the lines of a script that was sent with `source-file`
    (R-FAKE-SCRIPT) follow the call, in order, and a `source-file` of a generation file stays a command of its own."""
    out: list[str] = []
    for c in h.calls(name)[start:]:
        if c.get("script") and "aibox-reload-" in " ".join(c["argv"]):
            out.extend(c["script"])
        else:
            out.append(" ".join(c["argv"]))
    return out
