"""Journey registry, check recording and evidence for the offline suite."""

from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

from . import contract as C
from .proc import InfrastructureError
from .sandbox import Sandbox

REGISTRY: dict[str, "JourneyDef"] = {}
MAX_DETAIL = 700


class Blocked(Exception):
    """The inputs a journey needs do not exist yet; the journey fails with this reason."""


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
        self.sandboxes: list[Sandbox] = []
        self.notes: dict = {}

    # -- recording -----------------------------------------------------------
    def check(self, cond: bool, label: str, detail=None) -> bool:
        rec = {"label": label, "ok": bool(cond)}
        if not cond and detail is not None:
            rec["detail"] = cut(detail)
        self.checks.append(rec)
        return bool(cond)

    def eq(self, actual, expected, label: str) -> bool:
        return self.check(actual == expected, label, {"actual": actual, "expected": expected})

    def sandbox(self, name: str = "j", **kw) -> Sandbox:
        sb = Sandbox(self.aibox, self.work, f"{self.jid.lower()}-{name}", keep=self.keep, **kw)
        self.sandboxes.append(sb)
        return sb

    def require_lifecycle(self, sb: Sandbox) -> None:
        """Fail the journey with a reason when the lifecycle commands do not exist yet."""
        cache = self.shared.setdefault("lifecycle", {})
        if "ok" not in cache:
            probe = sb.run(sb.cmd("status", rid="probe-1"))
            from .sandbox import Outcome
            o = Outcome(sb, probe)
            cache["ok"] = o.env is not None and o.env.get("schemaVersion") == "aibox.operation-result/v1"
            cache["why"] = (f"`aibox status` produced no result envelope: exit {probe.exit}, stdout "
                            f"{cut(probe.out, 160)!r}, stderr {cut(probe.err, 160)!r}")
            sb.reset_calls()
        if not cache["ok"]:
            self.check(False, "the lifecycle commands exist (inputs of this journey)", cache["why"])
            raise Blocked(cache["why"])

    def check_unexpected(self) -> None:
        """T-B2: an argument vector the fakes do not know fails the journey, whichever step made it."""
        for sb in self.sandboxes:
            u = sb.all_unexpected()
            if u:
                self.check(False, f"unexpected.log is empty in sandbox {os.path.basename(sb.base)}", u[:5])

    def cleanup(self) -> None:
        for sb in self.sandboxes:
            sb.cleanup()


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
