"""Journey registry, check recording and evidence for the offline suite (the V1-08 model)."""

from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

from . import contract as C
from .proc import InfrastructureError
from .rpc import SeamUnavailable

REGISTRY: dict[str, "JourneyDef"] = {}
MAX_DETAIL = 700


class Blocked(Exception):
    """An input the journey needs does not exist (a seam, a file, a tool); the journey fails with this reason."""


class JourneyDef:
    def __init__(self, jid: str, fn, covers: list[str]):
        self.jid, self.fn, self.covers = jid, fn, covers


def journey(jid: str):
    def deco(fn):
        REGISTRY[jid] = JourneyDef(jid, fn, C.journey_requirements().get(jid, []))
        return fn
    return deco


def cut(x, n: int = MAX_DETAIL) -> str:
    s = x if isinstance(x, str) else json.dumps(x, default=str)
    return s if len(s) <= n else s[:n] + f"...[{len(s) - n} more]"


class Ctx:
    def __init__(self, jid: str, aibox: str, work: str, keep: bool = False, shared: dict | None = None):
        self.jid, self.aibox, self.work, self.keep = jid, aibox, work, keep
        self.shared = shared if shared is not None else {}
        self.checks: list[dict] = []
        self.sandboxes: list = []
        self.sessions: list = []
        self.notes: dict = {}

    # -- recording -----------------------------------------------------------
    def check(self, cond, label: str, detail=None) -> bool:
        rec = {"label": label, "ok": bool(cond)}
        if not cond and detail is not None:
            rec["detail"] = cut(detail)
        self.checks.append(rec)
        return bool(cond)

    def eq(self, actual, expected, label: str) -> bool:
        return self.check(actual == expected, label, {"actual": actual, "expected": expected})

    def blocked(self, why: str):
        """A check that fails because an input of the journey is missing, then stops the journey."""
        self.check(False, "an input of this journey exists", why)
        raise Blocked(why)

    # -- resources -----------------------------------------------------------
    def sandbox(self, name: str = "j", **kw):
        from .sandbox import Sandbox109
        sb = Sandbox109(self.aibox, self.work, f"{self.jid.lower()}-{name}", keep=self.keep,
                        aibox_seams=self.shared.get("aiboxSeams"), usage=self.notes.setdefault("binaryUse", {}), **kw)
        self.sandboxes.append(sb)
        return sb

    def track(self, session):
        """Register a Session so the journey closes it, whatever happens."""
        self.sessions.append(session)
        return session

    def check_unexpected(self) -> None:
        """T-B2: an argument vector the fakes do not know fails the journey, whichever step made it."""
        for sb in self.sandboxes:
            u = sb.all_unexpected()
            if u:
                self.check(False, f"unexpected.log is empty in sandbox {os.path.basename(sb.base)}", u[:5])

    def cleanup(self) -> None:
        for s in self.sessions:
            try:
                s.kill()
            except Exception:  # noqa: BLE001
                pass
        for sb in self.sandboxes:
            sb.cleanup()


class section:
    """`with section(ctx, "label"):` records a failed check instead of aborting the journey when the
    protocol exchange inside fails (a dead server, a missing reply, a broken pipe)."""

    def __init__(self, ctx: "Ctx", label: str):
        self.ctx, self.label = ctx, label

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        from .rpc import RPCError
        if et is not None and issubclass(et, (RPCError, BrokenPipeError, ConnectionError, TimeoutError)):
            self.ctx.check(False, f"{self.label}: the exchange completed", str(ev))
            return True
        return False


def run_journey(jd: JourneyDef, aibox: str, work: str, keep: bool, shared: dict) -> dict:
    ctx = Ctx(jd.jid, aibox, work, keep, shared)
    t0 = time.time()
    reason = None
    try:
        jd.fn(ctx)
    except Blocked as exc:
        reason = f"blocked: {cut(str(exc), 300)}"
    except InfrastructureError:
        raise
    except SeamUnavailable as exc:
        ctx.check(False, "the test seam this journey needs is available (--aibox-seams)", str(exc))
        reason = "seam binary missing"
    except Exception:  # noqa: BLE001 - a crash of the journey is a failure of it, with the trace
        ctx.check(False, "the journey ran to its end", traceback.format_exc()[-1500:])
        reason = "journey code raised"
    finally:
        try:
            ctx.check_unexpected()
        finally:
            ctx.cleanup()
    failed = [c for c in ctx.checks if not c["ok"]]
    return {"journey": jd.jid, "covers": jd.covers, "outcome": "passed" if ctx.checks and not failed else "failed",
            "checks": len(ctx.checks), "checksFailed": len(failed),
            "reason": reason or (None if ctx.checks else "no check ran"),
            "durationSeconds": round(time.time() - t0, 1), "failures": failed[:40],
            "notes": ctx.notes}


def dump(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
