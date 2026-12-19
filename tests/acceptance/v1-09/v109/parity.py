"""The parity rule of operator-interface@v3 (interfaces.json `parity`), implemented literally.

compare   outcome, error.{code,category,message,retryable,nextAction}, target (every member), inputDigest,
          data (every member, observedAt aside), changedResources, warnings, evidence, completedEffects,
          unknownEffects. error.message is not compared where the case says compareMessage false.
ignored   actors.initiator, requestId and the same text inside evidence, data.observedAt.
raw       nothing else is normalized: digests, roots, container IDs, paths and messages are byte-equal.
record    the members `parity.record` names may differ; every other member is equal.
isError   true iff the CLI exit code is not 0; structuredContent equals the envelope and content[0].text
          is the same envelope serialized as JSON.
"""

from __future__ import annotations

import copy
import json
import re

from . import contract as C

COMPARE_TOP = ("outcome", "target", "inputDigest", "changedResources", "warnings", "evidence",
               "completedEffects", "unknownEffects")
ERROR_MEMBERS = ("code", "category", "message", "retryable", "nextAction")
ABSENT = object()


def normalize_pair(env: dict | None, request_id: str) -> dict:
    """Remove exactly the members of `parity.ignored` from a copy of an envelope."""
    d = copy.deepcopy(env or {})
    d.pop("requestId", None)
    if isinstance(d.get("actors"), dict):
        d["actors"].pop("initiator", None)
    if isinstance(d.get("data"), dict):
        d["data"].pop("observedAt", None)
    if isinstance(d.get("evidence"), list):
        d["evidence"] = [e.replace(request_id, "<ID>") if isinstance(e, str) else e for e in d["evidence"]]
    _own_id_in_message(d.get("error"), request_id)
    return d


def _own_id_in_message(err, request_id: str) -> None:
    """operationId equals requestId (LC-106), so a message that names the operation record names the side's own ID;
    that difference is by construction (reading R-OPID)."""
    if isinstance(err, dict) and isinstance(err.get("message"), str):
        err["message"] = err["message"].replace(request_id, "<ID>")


def compare_envelopes(cli_env: dict | None, mcp_env: dict | None, cli_id: str, mcp_id: str,
                      compare_message: bool = True) -> list[str]:
    """Differences between the two envelopes in the members of `parity.compare`; empty when equal."""
    if cli_env is None or mcp_env is None:
        return [f"an envelope is missing (cli {cli_env is not None}, mcp {mcp_env is not None})"]
    a, b = normalize_pair(cli_env, cli_id), normalize_pair(mcp_env, mcp_id)
    out = []
    for k in COMPARE_TOP:
        if a.get(k, ABSENT) != b.get(k, ABSENT):
            out.append(f"{k}: cli {_s(a.get(k, ABSENT))} != mcp {_s(b.get(k, ABSENT))}")
    ea, eb = a.get("error"), b.get("error")
    if (ea is None) != (eb is None):
        out.append(f"error: cli {_s(ea)} != mcp {_s(eb)}")
    elif ea is not None:
        for k in ERROR_MEMBERS:
            if k == "message" and not compare_message:
                continue
            if ea.get(k, ABSENT) != eb.get(k, ABSENT):
                out.append(f"error.{k}: cli {_s(ea.get(k, ABSENT))} != mcp {_s(eb.get(k, ABSENT))}")
    if a.get("data", ABSENT) != b.get("data", ABSENT):
        out.append(f"data: cli {_s(a.get('data', ABSENT))} != mcp {_s(b.get('data', ABSENT))}")
    # the operation name and schema version are part of the same envelope
    for k in ("schemaVersion", "operation"):
        if a.get(k) != b.get(k):
            out.append(f"{k}: cli {a.get(k)!r} != mcp {b.get(k)!r}")
    return out


def _s(x) -> str:
    if x is ABSENT:
        return "<absent>"
    t = json.dumps(x, sort_keys=True, default=str)
    return t if len(t) <= 300 else t[:300] + "..."


def content_block_errors(result: dict | None) -> list[str]:
    """structuredContent equals the envelope and content[0].text is the same envelope serialized as JSON."""
    if not isinstance(result, dict):
        return ["the tool result is not an object"]
    sc, c = result.get("structuredContent"), result.get("content")
    if not isinstance(sc, dict):
        return ["structuredContent is missing"]
    if not (isinstance(c, list) and c and isinstance(c[0], dict) and c[0].get("type") == "text"):
        return ["content[0] is not a text block"]
    try:
        text = json.loads(c[0]["text"])
    except (ValueError, KeyError):
        return ["content[0].text is not JSON"]
    return [] if text == sc else ["content[0].text differs from structuredContent"]


def is_error_errors(result: dict | None, cli_exit: int | None) -> list[str]:
    """isError is true iff the CLI would exit with a code other than 0 for the same outcome."""
    if not isinstance(result, dict):
        return ["no tool result"]
    want = cli_exit not in (0, None)
    return [] if result.get("isError") is want or (not want and result.get("isError") in (False, None)) \
        else [f"isError {result.get('isError')!r}, the CLI exit {cli_exit} says {want}"]


# -- operation records --------------------------------------------------------
RECORD_ALLOWED = ("operationId", "grantId", "createdAt", "updatedAt")
RESULT_ALLOWED = ("requestId", "actors.initiator", "data.observedAt")


def normalize_record(rec: dict, request_id: str) -> dict:
    """Drop the members that `parity.record` allows to differ (the operation-record: evidence entry too)."""
    d = copy.deepcopy(rec)
    for k in RECORD_ALLOWED:
        d.pop(k, None)
    res = d.get("result")
    if isinstance(res, dict):
        res.pop("requestId", None)
        if isinstance(res.get("actors"), dict):
            res["actors"].pop("initiator", None)
        if isinstance(res.get("data"), dict):
            res["data"].pop("observedAt", None)
        if isinstance(res.get("evidence"), list):
            res["evidence"] = [e for e in res["evidence"] if not (isinstance(e, str) and e.startswith("operation-record:"))]
        _own_id_in_message(res.get("error"), request_id)
    return d


def record_errors(cli_rec: dict | None, mcp_rec: dict | None, cli_id: str, mcp_id: str, local: bool = False) -> list[str]:
    """Differences of two records beyond `parity.record`; also checks the allowed members are well formed."""
    if cli_rec is None or mcp_rec is None:
        return [f"a record is missing (cli {cli_rec is not None}, mcp {mcp_rec is not None})"]
    out = []
    a, b = normalize_record(cli_rec, cli_id), normalize_record(mcp_rec, mcp_id)
    for k in sorted(set(a) | set(b)):
        if a.get(k, ABSENT) != b.get(k, ABSENT):
            out.append(f"record.{k}: cli {_s(a.get(k, ABSENT))} != mcp {_s(b.get(k, ABSENT))}")
    for who, rec, rid in (("cli", cli_rec, cli_id), ("mcp", mcp_rec, mcp_id)):
        if rec.get("operationId") != rid:
            out.append(f"{who} record operationId {rec.get('operationId')!r} != request ID {rid!r} (LC-106)")
        for k in ("createdAt", "updatedAt"):
            if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", str(rec.get(k, ""))):
                out.append(f"{who} record {k} is not an RFC 3339 UTC time: {rec.get(k)!r}")
        if rec.get("createdAt", "") > rec.get("updatedAt", ""):
            out.append(f"{who} record createdAt is after updatedAt")
    # R-V2-GRANT (READINGS.md): the local record of terminal-workspace@v2 has no grantId (its schema closes the member).
    if not local and str(cli_rec.get("grantId", "")) != f"cli-{cli_id}":
        out.append(f"cli record grantId {cli_rec.get('grantId')!r} != cli-<requestId>")
    return out


# -- calls.log -----------------------------------------------------------------
def effect_view(sb, calls: list[dict]) -> list[dict]:
    """The comparison view of calls.log: argument vectors, working directories, environment variable names, in order."""
    return [{"argv": sb.norm_argv(c), "cwd": c["cwd"].replace(sb.root, "<ROOT>"), "env": c["env"]} for c in calls]


# -- case plumbing ---------------------------------------------------------------
def fill(obj, mapping: dict):
    """Replace every `<NAME>` placeholder of the mapping in strings, recursively (keys are kept)."""
    if isinstance(obj, str):
        for k, v in mapping.items():
            obj = obj.replace(k, v)
        return obj
    if isinstance(obj, list):
        return [fill(x, mapping) for x in obj]
    if isinstance(obj, dict):
        return {k: fill(v, mapping) for k, v in obj.items()}
    return obj


def placeholders_in(case: dict) -> set[str]:
    return set(re.findall(r"<[A-Z0-9_]+>", json.dumps(case)))


def coverage_errors(cases: list[dict]) -> list[str]:
    """`parity.coverage`: every operation has a succeeded or no_change case and a failed, refused, cancelled or
    timed_out case (rebuild_environment excepted); start_environment and read_logs also have a cancelled and a
    timed_out case."""
    ops = [o["operation"] for o in C.INTERFACES["operations"]]
    by: dict[str, set[str]] = {o: set() for o in ops}
    for c in cases:
        by.setdefault(c["operation"], set()).add(c["expect"]["outcome"])
    out = []
    for o in ops:
        got = by.get(o, set())
        if o != "rebuild_environment" and not (got & {"succeeded", "no_change"}):
            out.append(f"{o}: no succeeded or no_change case")
        if not (got & {"failed", "refused", "cancelled", "timed_out"}):
            out.append(f"{o}: no failed, refused, cancelled or timed_out case")
        if o in ("start_environment", "read_logs"):
            for want in ("cancelled", "timed_out"):
                if not any(c["operation"] == o and (c["expect"]["outcome"] == want or (want == "cancelled" and c["expect"]["outcome"] == "partial" and c["expect"].get("errorCode") == "operation_cancelled")) for c in cases):
                    out.append(f"{o}: no {want} case")
    return out
