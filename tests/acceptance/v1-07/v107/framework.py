"""Journey registry, soft checks and evidence records of the offline runner."""

from __future__ import annotations

import contextlib
import json
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .canary import CanarySet
from .evidence import EvidenceWriter
from .proc import InfrastructureError, Result
from .sandbox import LocalSandbox

UNSET = object()


@dataclass
class Journey:
    id: str
    covers: list[str]
    func: Callable


REGISTRY: dict[str, Journey] = {}


def journey(jid: str, covers: list[str]):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError(f"duplicate journey {jid}")
        REGISTRY[jid] = Journey(jid, list(covers), func)
        return func
    return wrap


@dataclass
class RunContext:
    aibox: str
    work: str
    canaries: CanarySet
    writer: EvidenceWriter
    repo: Path
    keep: bool = False
    site: str | None = None          # a prebuilt Hugo site; None = build it
    hugo_timeout: int = 900


@dataclass
class T:
    ctx: RunContext
    jid: str
    failures: list[dict] = field(default_factory=list)
    passed: int = 0
    _case: list[str] = field(default_factory=list)
    _sandboxes: list = field(default_factory=list)
    observations: list[dict] = field(default_factory=list)

    def local(self, label: str = "") -> LocalSandbox:
        sb = LocalSandbox(self.ctx.work, self.ctx.aibox, f"{self.jid}-{label}", self.ctx.repo)
        self._sandboxes.append(sb)
        return sb

    def cleanup(self) -> None:
        if self.ctx.keep:
            return
        for sb in self._sandboxes:
            try:
                sb.cleanup()
            except Exception:  # noqa: BLE001 - cleanup must not mask results
                pass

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

    def _safe(self, value: Any) -> Any:
        """Failure details are scrubbed of every canary form before they are kept."""
        if isinstance(value, str):
            return self.ctx.writer.scrub(value)
        if isinstance(value, dict):
            return {self._safe(k) if isinstance(k, str) else k: self._safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._safe(v) for v in value]
        if isinstance(value, bytes):
            return self.ctx.writer.scrub(value.decode("utf-8", errors="replace"))
        return value

    def check(self, ok: bool, message: str, *, result: Result | None = None,
              expected: Any = UNSET, actual: Any = UNSET) -> bool:
        if ok:
            self.passed += 1
            return True
        rec: dict[str, Any] = {"case": self.case_label, "check": message}
        if expected is not UNSET:
            rec["expected"] = self._safe(expected)
        if actual is not UNSET:
            rec["actual"] = self._safe(actual)
        if result is not None:
            rec["observed"] = result.describe(self.ctx.writer.scrub)
        self.failures.append(rec)
        return False

    def eq(self, actual: Any, expected: Any, message: str, *, result: Result | None = None) -> bool:
        return self.check(strict_equal(actual, expected), message, result=result,
                          expected=expected, actual=actual)

    def missing(self, what: str) -> bool:
        """An input of the journey does not exist (yet): the journey fails, never skips."""
        self.failures.append({"case": self.case_label, "check": f"input missing: {what}",
                              "inputMissing": True})
        return False

    def require_file(self, path: Path, what: str | None = None) -> bool:
        if path.is_file():
            self.passed += 1
            return True
        return self.missing(what or str(path.relative_to(self.ctx.repo)))

    def require_dir(self, path: Path, what: str | None = None) -> bool:
        if path.is_dir():
            self.passed += 1
            return True
        return self.missing(what or str(path.relative_to(self.ctx.repo)))

    def note(self, text: str) -> None:
        self.observations.append({"case": self.case_label, "note": self.ctx.writer.scrub(text)})


def strict_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def run_journey(j: Journey, ctx: RunContext) -> dict:
    t = T(ctx, j.id)
    start = time.monotonic()
    harness_error = False
    try:
        j.func(t)
    except InfrastructureError:
        t.cleanup()
        raise
    except Exception:  # noqa: BLE001 - a harness defect is reported, not hidden
        harness_error = True
        t.failures.append({"case": t.case_label, "check": "harness exception",
                           "actual": t._safe(traceback.format_exc())})
    finally:
        t.cleanup()
    record = {
        "journey": j.id, "covers": j.covers,
        "outcome": "passed" if not t.failures else "failed",
        "checksPassed": t.passed, "checksFailed": len(t.failures),
        "inputsMissing": sum(1 for f in t.failures if f.get("inputMissing")),
        "durationSeconds": round(time.monotonic() - start, 3),
        "failures": t.failures,
    }
    if t.observations:
        record["notes"] = t.observations
    if harness_error:
        record["harnessError"] = True
    return record


def dump(writer: EvidenceWriter, path, obj) -> None:
    writer.write_json(path, obj)
