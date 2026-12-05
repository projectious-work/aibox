"""Expectations shared by the offline journeys."""

from __future__ import annotations

import json
import re
from typing import Any

from .contract import CONTRACT
from .framework import T
from .proc import Result
from .schema import validate

BOOTSTRAP = re.compile(CONTRACT.sl_interfaces["output"]["bootstrapDiagnostic"])
REASON = re.compile(r"^aibox: invalid_input: ([a-z_]+): ")
VOLATILE_NAMES = {"requestId"}


def result_errors(doc: Any, schema: dict | None = None) -> list[str]:
    return validate(doc, schema or CONTRACT.result_schema)


def parse_json_doc(t: T, res: Result, what: str = "stdout", *, schema: dict | None = None) -> dict | None:
    """stdout is exactly one JSON document that validates against the result schema."""
    try:
        doc = json.loads(res.stdout.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        t.check(False, f"{what} is one JSON document ({type(exc).__name__})", result=res)
        return None
    if not isinstance(doc, dict):
        t.check(False, f"{what} is a JSON object", result=res)
        return None
    errs = result_errors(doc, schema)
    t.check(not errs, f"{what} validates against operation-result.schema.json of harness-state@v1 (in force, D17)",
            result=res, actual=errs[:10])
    return doc


def expect_success(t: T, res: Result, what: str = "result") -> dict | None:
    t.eq(res.exit, 0, f"{what}: exit code", result=res)
    doc = parse_json_doc(t, res, what)
    if doc is not None:
        t.eq(doc.get("outcome"), "succeeded", f"{what}: outcome", result=res)
    return doc


def delivery(doc: dict | None):
    if isinstance(doc, dict) and isinstance(doc.get("data"), dict):
        return doc["data"].get("credentialDelivery")
    return None


def without_observed_at(doc: dict | None):
    if not isinstance(doc, dict):
        return doc
    data = doc.get("data")
    if not isinstance(data, dict):
        return data
    return {k: v for k, v in data.items() if k != "observedAt"}


def rejection_reason(res: Result) -> str | None:
    """The rejection reason of a settings.rejected event (jsonl) or a bootstrap diagnostic."""
    for line in res.err.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("event") == "settings.rejected":
            reason = (ev.get("fields") or {}).get("reason")
            if isinstance(reason, str):
                return reason
    lines = res.err.rstrip("\n").split("\n") if res.err else []
    if lines and BOOTSTRAP.match(lines[-1]):
        m = REASON.match(lines[-1])
        return m.group(1) if m else None
    return None


def key_names(obj: Any) -> set[str]:
    """Every object key at any depth."""
    out: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            out |= key_names(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= key_names(v)
    return out
