"""Offline journey J-OI-37 of operator-interface@v2: the local additions of V1-11.

Covers OI-330 (refresh_workspace and the local inspect_operation in the local context only), OI-331 (CLI commands
refresh and operation status --context local, g33, g34), OI-332 (the log source session), OI-333 (registry),
OI-334 (schema resource), OI-345 (operations catalog).

The scenarios `tw:refresh-workspace` and `tw:session-log` are those of terminal-workspace@v1
(fixtures/scenarios/*.json): a temporary home, a fake tmux with no server, the marker-root seam. The behaviour
journeys J-TW-16, J-TW-19, J-TW-20 and J-TW-21 of terminal-workspace@v1 are run by tests/acceptance/v1-11 on the same binary
and are not repeated here (READINGS R-V2-TW6).
"""

from __future__ import annotations

import json
import re

from . import contract as C
from . import schema as OS
from . import surface_lib as L
from . import parity_run as R
from .framework import Ctx, journey
from .journeys_parity import guarded, run_cases
from .journeys_surface import _grammar_case, listing, start
from .oi_common import mcp_call, norm_for_fixture, fixture_norm
from .rpc import error_code, error_data_code, result_of

from v108.sandbox import Outcome

GEN_RE = re.compile(r"generated/[0-9a-f]{12}")
# R-V2-TW2: members of the TW result fixtures that the scenario (a fake tmux with NO server) contradicts and for which the
# requirement text wins: TW-194 (sessionRestartRequired is true only where a session runs), TW-006 (reload_skipped_no_server),
# TW-232 (lastConfirmedStep is one of the record steps; selected where there was no server), the reload effect needs a server.
SERVER_ONLY_EFFECTS = {"tmux:reload"}


def tw_norm(sb, doc: dict, ids: dict[str, str] | None = None) -> dict:
    """Root, request IDs (`ids` maps actual to fixture), generation IDs, digests and observedAt normalized; the two
    members the parity rule ignores (request ID, initiator) removed."""
    text = json.dumps(doc).replace(sb.root, "/ROOT")
    for a, b in (ids or {}).items():
        text = text.replace(a, b)
    d = json.loads(GEN_RE.sub("generated/GEN", text))
    d.pop("requestId", None)
    if isinstance(d.get("actors"), dict):
        d["actors"].pop("initiator", None)
    if "inputDigest" in d:
        d["inputDigest"] = C.ZERO_DIGEST
    if isinstance(d.get("data"), dict):
        d["data"].pop("observedAt", None)
    return d


def fx_norm(fx: dict) -> dict:
    return tw_norm(type("S", (), {"root": "/ROOT"})(), fx)


def compare_refresh_succeeded(ctx: Ctx, sb, env: dict | None, rid: str, fx: dict, label: str, *, expect_changed_current: bool = True) -> None:
    if not ctx.check(isinstance(env, dict), f"{label}: a result was returned", env):
        return
    got, want = tw_norm(sb, env, {rid: fx["requestId"]}), fx_norm(fx)
    g_data, w_data = dict(got.get("data") or {}), dict(want.get("data") or {})
    changed, w_changed = g_data.pop("changedFiles", None), w_data.pop("changedFiles", None)
    restart = g_data.pop("sessionRestartRequired", None)
    w_data.pop("sessionRestartRequired", None)
    g_warn, w_warn = got.pop("warnings", None), want.pop("warnings", None)
    got["data"], want["data"] = g_data, w_data
    ctx.eq(got, want, f"{label}: the result equals {fx['operation']} fixture after normalization (members apart: R-V2-TW2)")
    ctx.eq(restart, False, f"{label}: sessionRestartRequired is false, no tmux server runs (TW-194; the fixture shows true)")
    codes = [w if isinstance(w, str) else (w or {}).get("code") for w in g_warn or []]
    ctx.check(set(codes) <= {"reload_skipped_no_server"},
              f"{label}: the only warning allowed is reload_skipped_no_server (TW-006; the fixture shows none)", g_warn)
    ctx.check(isinstance(changed, list) and changed == sorted(changed) and set(w_changed or []) <= set(changed),
              f"{label}: changedFiles is sorted and holds the fixture's paths (generation id normalized)", {"got": changed, "want": w_changed})


@journey("J-OI-37")
def j37(ctx: Ctx):
    out = run_cases(ctx, ["p33", "p34", "p35", "p36", "p37", "p38"])
    # the results are the fixtures of terminal-workspace@v1 that the cases name
    if "p33" in out:
        cli, mcp, sb = out["p33"]
        fx = C.tw_result("fixtures/results/refresh-succeeded.json")
        for who, side in (("cli", cli), ("mcp", mcp)):
            compare_refresh_succeeded(ctx, sb, side.env, side.rid, fx, f"p33 {who}")
        ctx.check(not sb.calls(), "p33: no devcontainer or docker call, no container is started or stopped (TW-272)", sb.calls()[:2])
    if "p34" in out:
        cli, mcp, sb = out["p34"]
        fx = C.tw_result("fixtures/results/refresh-input-changed.json")
        for who, side in (("cli", cli), ("mcp", mcp)):
            ctx.eq(tw_norm(sb, side.env or {}, {side.rid: fx["requestId"]}), fx_norm(fx), f"p34 {who}: the result equals refresh-input-changed.json after normalization")
        ctx.eq(sb.records(), {}, "p34: a refusal before the lock leaves no local record and writes nothing (TW-222)")
    if "p35" in out:
        cli, mcp, sb = out["p35"]
        fx = C.tw_result("fixtures/results/inspect-operation-succeeded.json")
        for who, side in (("cli", cli), ("mcp", mcp)):
            got = tw_norm(sb, side.env or {}, {"p35-prior": fx["data"]["operationId"], side.rid: fx["requestId"]})
            want = fx_norm(fx)
            g_d, w_d = got.get("data") or {}, want.get("data") or {}
            g_eff, w_eff = g_d.pop("completedEffects", None), w_d.pop("completedEffects", None)
            g_step, w_step = g_d.pop("lastConfirmedStep", None), w_d.pop("lastConfirmedStep", None)
            ctx.eq(got, want, f"p35 {who}: the result equals inspect-operation-succeeded.json after normalization (members apart: R-V2-TW2)")
            ctx.eq(g_step, "selected", f"p35 {who}: lastConfirmedStep is selected where no server ran (TW-232; the fixture shows inspected, not a record step)")
            keep = [e for e in (w_eff or []) if e.get("resource") not in SERVER_ONLY_EFFECTS]
            ctx.check(all(e in (g_eff or []) for e in keep), f"p35 {who}: the render and select effects of the record are reported verbatim (TW-226)", {"got": g_eff, "want": keep})
    if "p36" in out:
        cli, mcp, sb = out["p36"]
        fx = C.tw_result("fixtures/results/inspect-operation-unknown.json")
        for who, side in (("cli", cli), ("mcp", mcp)):
            ctx.eq(tw_norm(sb, side.env or {}, {side.rid: fx["requestId"]}), fx_norm(fx), f"p36 {who}: the result equals inspect-operation-unknown.json after normalization")
    if "p37" in out:
        cli, mcp, sb = out["p37"]
        r17 = fixture_norm("r17")
        for who, side in (("cli", cli), ("mcp", mcp)):
            ctx.eq(norm_for_fixture(side.env or {}, sb.root), r17, f"p37 {who}: the result equals r17 (and read-logs-session.json of terminal-workspace@v1) in shape")
        guarded(ctx, "schema resource", lambda: schema_check(ctx, sb, mcp.env if mcp else None))
    guarded(ctx, "the two stores", lambda: cross_store(ctx))
    guarded(ctx, "grammar and registry", lambda: grammar_and_registry(ctx))


def schema_check(ctx: Ctx, sb, env: dict | None) -> None:
    """OI-334: the advertised schema aibox://schemas/v1/read-logs-result accepts the `session` result (p37)."""
    s = ctx.track(sb.session("local"))
    try:
        s.initialize()
        reply = s.read_resource("aibox://schemas/v1/read-logs-result")
        contents = (result_of(reply) or {}).get("contents") or [{}]
        text = contents[0].get("text")
        ctx.check(isinstance(text, str), "the schema resource aibox://schemas/v1/read-logs-result is readable (OI-334)", reply)
        if isinstance(text, str):
            doc = json.loads(text)
            ctx.eq(doc.get("$id"), "https://github.com/projectious-work/aibox/blob/main/spec/operator-interface/v2/schemas/operation-result.schema.json",
                   "the advertised schema is the operation-result schema of operator-interface@v2")
            errs = OS.errors_against(doc, env) if env else ["no result"]
            ctx.check(not errs, "the advertised schema accepts the result of p37 (source session)", errs[:3])
            bad = json.loads(json.dumps(env or {}))
            (bad.get("data") or {})["source"] = "bogus"
            ctx.check(bool(OS.errors_against(doc, bad)), "the advertised schema rejects an unknown source (the enum is aibox, session, runtime)")
    finally:
        s.close(30)


def cross_store(ctx: Ctx) -> None:
    """TW-223, OI-036: the local and the operator record stores are separate in both directions."""
    sb = ctx.sandbox("xstore", project=R.TW_PROJECT, scenario="tw:refresh-workspace")
    sb.use_policy("valid")
    d0 = R.tw_digest(sb)
    o = Outcome(sb, sb.run(["refresh", "--scope", "tmux", "--project", sb.root, "--format", "json", "--request-id", "x-local",
                            "--expected-input-digest", d0]))
    ctx.check(o.outcome == "succeeded", "a refresh saves the record x-local in the local store", o.brief())
    # a record placed by hand in the operator store
    sb.seed_record(sb.make_record("start_environment", "x-operator-only", "succeeded", C.ZERO_DIGEST))
    o = Outcome(sb, sb.run(["operation", "status", "x-operator-only", "--context", "local", "--project", sb.root, "--format", "json",
                            "--request-id", "x-q1"]))
    ctx.check(o.exit == 2 and o.code == "unknown_operation", "local inspect_operation: an ID that exists only in the operator store is unknown_operation (TW-223)", o.brief())
    s = ctx.track(sb.session("local"))
    s.initialize()
    _r, env, is_err = mcp_call(s, "inspect_operation", {"requestId": "x-q2", "projectRoot": sb.root, "operationId": "x-operator-only"})
    ctx.check(is_err is True and (env or {}).get("error", {}).get("code") == "unknown_operation", "MCP local inspect_operation: the same (TW-223)", env)
    _r, env, is_err = mcp_call(s, "inspect_operation", {"requestId": "x-q3", "projectRoot": sb.root, "operationId": "x-local"})
    ctx.check(is_err is False and (env or {}).get("outcome") == "succeeded", "MCP local inspect_operation: the local record is found", env)
    s.close(30)
    # the reverse: the operator inspect_operation does not read the local store
    o = Outcome(sb, sb.run(["operation", "status", "x-local", "--context", "operator", "--project", sb.root, "--runtime-context", "fake",
                            "--policy", sb.policy_path, "--format", "json", "--request-id", "x-q4"]))
    ctx.check(o.code == "unknown_operation", "operator inspect_operation: an ID that exists only in the local store is unknown_operation (TW-223)", o.brief())
    ctx.check(set(sb.records()) == {"x-local"}, "the operator store holds no local record and the local store no operator record (separate directories)", sorted(sb.records()))


def grammar_and_registry(ctx: Ctx) -> None:
    sb = ctx.sandbox("tw-grammar", project=R.TW_PROJECT)       # no marker: outside a container (g27)
    sb.use_policy("valid")
    for gid in ("g03", "g10", "g27", "g31", "g33", "g34"):
        _grammar_case(ctx, sb, gid)
    # the theme scope is a usage_error on the CLI (TW-199) and refused in the MCP schema
    seen = {}
    for context in ("knowledge", "local", "operator"):
        s = start(ctx, sb, context)
        if s is None:
            continue
        tools, resources, templates = listing(s)
        names = {t["name"] for t in tools}
        seen[context] = names
        if context == "local":
            got = L.normalize_registry(context, tools, resources, templates)
            diff = L.registry_diff(got, L.golden_sorted(C.registry_golden("local")))
            ctx.check(not diff, "local: the normalized list equals fixtures/registry/local.json of operator-interface@v2 (six tools)", diff[:6])
            ctx.eq(sorted(names), sorted(C.INTERFACES["registry"]["local"]["tools"]), "local: the six tools of registry.local (OI-333)")
            reply = s.call_tool("refresh_workspace", {"requestId": "th-1", "projectRoot": sb.root, "scope": "theme", "expectedInputDigest": C.ZERO_DIGEST})
            ctx.check(error_code(reply) == -32602 and error_data_code(reply) == "invalid_input", "MCP refresh_workspace scope theme: -32602 invalid_input (TW-199, g33)", reply)
        s.close(15)
    ctx.check("refresh_workspace" in seen.get("local", set()) and not any("refresh_workspace" in v for k, v in seen.items() if k != "local"),
              "refresh_workspace is registered in the context local only (OI-330)", {k: sorted(v) for k, v in seen.items()})
    ctx.check("inspect_operation" in seen.get("local", set()) and "inspect_operation" in seen.get("operator", set()) and "inspect_operation" not in seen.get("knowledge", set()),
              "inspect_operation is registered in local and operator, not in knowledge (OI-330)")
