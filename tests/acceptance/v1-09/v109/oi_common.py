"""Helpers shared by the read_logs and the cancellation journeys (fork C)."""

from __future__ import annotations

import json
import os
import re
import sys
import time

from . import contract as C
from . import schema as OS
from .rpc import Session, error_code, error_data_code, tool_envelope

sys.path.insert(0, str(C.REPO / "scripts" / "spec"))
import operator_interface_reader as REF  # noqa: E402  (the reference reader of the validator)

import v108.schema as S8  # noqa: E402
from v108.sandbox import Live, Outcome, parse_events  # noqa: E402,F401

LOG_EVENT = S8.Validator(C.load(C.SL_SPEC / "schemas" / "log-event.schema.json"))


def log_event_errors(ev: dict) -> list[str]:
    return LOG_EVENT.errors(ev)


# -- envelopes ----------------------------------------------------------------
def compact(doc) -> str:
    """One compact serialization without HTML escaping (protocol.messageLimit.outbound)."""
    return json.dumps(doc, separators=(",", ":"), ensure_ascii=False)


def norm_for_fixture(env: dict, root: str) -> dict:
    """results.normalization as far as read_logs needs it: root, request ID, initiator, observedAt, digest."""
    d = json.loads(json.dumps(env or {}).replace(root, "/ROOT"))
    d.pop("requestId", None)
    if isinstance(d.get("actors"), dict):
        d["actors"].pop("initiator", None)
    if isinstance(d.get("data"), dict):
        d["data"].pop("observedAt", None)
    if "inputDigest" in d:
        d["inputDigest"] = C.ZERO_DIGEST
    return d


def fixture_norm(name: str) -> dict:
    d = json.loads(json.dumps(C.result_fixture(name)))
    d.pop("requestId", None)
    if isinstance(d.get("actors"), dict):
        d["actors"].pop("initiator", None)
    if isinstance(d.get("data"), dict):
        d["data"].pop("observedAt", None)
    return d


def env_of_reply(resp) -> dict | None:
    sc, _txt, _e = tool_envelope(resp)
    return sc


# -- calls ----------------------------------------------------------------------
def cli_logs(sb, *, source: str | None, context: str = "local", tail: int | None = 100, rid: str | None = None,
             since: str | None = None, resource_id: str | None = None, digest: str | None = None,
             policy: bool = False, runtime_context: bool = False, extra: list[str] | None = None,
             env: dict | None = None, project: str | None = None, timeout: float = 90, log_flags: bool = True):
    argv = ["logs", "--context", context]
    if source is not None:
        argv += ["--source", source]
    if tail is not None:
        argv += ["--tail", str(tail)]
    if since:
        argv += ["--since", since]
    if resource_id:
        argv += ["--resource-id", resource_id]
    if digest:
        argv += ["--expected-input-digest", digest]
    argv += ["--project", project or sb.root]
    if runtime_context:
        argv += ["--runtime-context", "fake"]
    if policy:
        argv += ["--policy", sb.policy_path]
    argv += ["--format", "json", "--log-format", "jsonl", "--request-id", rid or sb.rid("lg")]
    if log_flags:
        argv += list(sb.log_flags)
    argv += list(extra or [])
    return Outcome(sb, sb.run(argv, env=env, timeout=timeout))


def logs_args(sb, rid: str, source: str, tail: int, **kw) -> dict:
    a = {"requestId": rid, "projectRoot": sb.root, "source": source, "tailLines": tail}
    a.update({k: v for k, v in kw.items() if v is not None})
    return a


def runtime_args(sb, rid: str, tail: int = 5, resource_id: str = C.C1, **kw) -> dict:
    return logs_args(sb, rid, "runtime", tail, runtimeContext="fake", resourceId=resource_id, **kw)


def mcp_call(s: Session, tool: str, args: dict, timeout: float = 60):
    """(reply, envelope, isError)."""
    resp = s.call_tool(tool, args, timeout)
    sc, _t, is_err = tool_envelope(resp)
    return resp, sc, is_err


def is_invalid_input_reply(resp) -> bool:
    """MCP -32602 with data.code invalid_input (OI-014)."""
    return error_code(resp) == -32602 and error_data_code(resp) == "invalid_input"


def init_session(ctx, sb, context: str, **kw) -> Session:
    """Start and initialize a server. A server that does not initialize fails the journey's check and the
    session then answers every request with a synthetic error, so the rest of the journey still runs."""
    from .rpc import RPCError
    s = ctx.track(sb.session(context, **kw))
    try:
        r = s.initialize(timeout=20)
    except RPCError as exc:
        ctx.check(False, f"{context} server initializes", f"{exc}; exit {s.proc.poll()}; stderr {s.stderr[-300:]!r}")
        dead = {"jsonrpc": "2.0", "id": 0, "error": {"code": 0, "message": "the session is not initialized"}}
        s.request = lambda *a, **k: dead
        s.start_request = lambda *a, **k: 0
        s.wait_reply = lambda *a, **k: None
        return s
    ctx.check("result" in r, f"{context} server initializes", r)
    return s


def wait_for(pred, timeout: float = 20.0, step: float = 0.05) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return pred()


def fake_calls(sb, role: str, sub: str | None = None) -> list[dict]:
    return [c for c in sb.calls() if c["role"] == role and (sub is None or c["argv"][1:2] == [sub])]


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def surviving_children(sb) -> list[int]:
    return sorted({c["pid"] for c in sb.calls() if pid_alive(c["pid"])})


def grants_policy(sb, operation: str, digest: str, **grant) -> str:
    """The policy file with one grant for `operation` bound to digest (and requester agent-1)."""
    return sb.write_policy(sb.grants_doc({"id": f"g-{operation}", "operation": operation, "inputDigest": digest, **grant}))


def start_args(sb, rid: str, digest: str, **extra) -> dict:
    return {"requestId": rid, "projectRoot": sb.root, "runtimeContext": "fake", "expectedInputDigest": digest, **extra}


def up_called(sb) -> bool:
    return any(c["argv"][1:2] == ["up"] for c in fake_calls(sb, "devcontainer"))


def logs_called(sb) -> int:
    return len(fake_calls(sb, "docker", "logs"))


def record_of(sb, rid: str) -> dict | None:
    return sb.records().get(rid)


def events_named(events: list[dict], name: str) -> list[dict]:
    return [e for e in events if e.get("event") == name]


# -- cancellation helpers (journeys_cancel) ---------------------------------------
def up_argv(sb, rid: str, digest: str, *extra: str) -> list[str]:
    return ["up", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path,
            "--expected-input-digest", digest, "--format", "json", "--log-format", "jsonl", "--request-id", rid, *extra]


def logs_argv(sb, rid: str, *extra: str, tail: int = 5) -> list[str]:
    return ["logs", "--context", "operator", "--source", "runtime", "--tail", str(tail), "--resource-id", C.C1,
            "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json",
            "--log-format", "jsonl", "--request-id", rid, *extra]


def spawn_and_signal(sb, argv: list[str], sig: str, started, *, settle: float = 0.6, finish_timeout: float = 40.0):
    """Start aibox, wait until the fake child was called, send the signal; (Outcome, seconds from the signal to the exit)."""
    live = sb.spawn(argv)
    ok = wait_for(lambda: started(sb), 25)
    time.sleep(settle)
    t0 = time.monotonic()
    live.signal(sig)
    res = live.finish(timeout=finish_timeout)
    dt = time.monotonic() - t0
    return ok, Outcome(sb, res), dt


def kill_survivors(sb) -> list[int]:
    """Kill (and report) any fake process that is still alive."""
    import signal as _sig
    alive = surviving_children(sb)
    for pid in alive:
        try:
            os.kill(pid, _sig.SIGKILL)
        except OSError:
            pass
    return alive


def final_record(sb, rid: str, timeout: float = 30.0) -> dict | None:
    wait_for(lambda: (sb.records().get(rid) or {}).get("state") in ("partial", "cancelled", "timed_out", "succeeded", "failed"), timeout)
    return sb.records().get(rid)


def effect_view(sb) -> list:
    return sb.norm_calls()


def sections(ctx, *fns) -> None:
    """Run the sections of a journey; an exception in one fails a check and the next section still runs."""
    import traceback
    for fn in fns:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            from .framework import Blocked
            if isinstance(exc, Blocked):
                raise
            ctx.check(False, f"section {fn.__name__} ran to its end", traceback.format_exc()[-900:])
