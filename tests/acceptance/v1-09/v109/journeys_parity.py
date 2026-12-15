"""Offline journeys J-OI-09, J-OI-10, J-OI-11 and J-OI-22 of operator-interface@v2 (parity, refusals, the demo)."""

from __future__ import annotations

import json
import re

from . import contract as C
from . import parity as P
from . import parity_run as R
from .surface_lib import PLAIN_EVENT_RE
from .framework import Ctx, journey
from .rpc import tool_envelope, result_of
from .transcript import Replay

from v108.sandbox import Outcome

BOOTSTRAP = re.compile(C.SL_INTERFACES["output"]["bootstrapDiagnostic"])


def run_cases(ctx: Ctx, ids: list[str]) -> dict:
    out = {}
    for pid in ids:
        c = R.case(pid)
        try:
            cli, mcp, sb = R.run_pair(ctx, c, pid)
            R.check_all(ctx, c, cli, mcp, sb)
            out[pid] = (cli, mcp, sb)
        except Exception:  # noqa: BLE001 - one case that cannot run fails, the others still run
            import traceback
            ctx.check(False, f"{pid}: the case ran to its end", traceback.format_exc()[-900:])
    return out


def grammar(ctx: Ctx, sb, gid: str):
    """One case of fixtures/cli/grammar.json: exit code, stream use, reason or error code (OI-211, OI-215)."""
    g = next(x for x in C.grammar_cases() if x["id"].startswith(gid + "-"))
    ex = g["expect"]
    res = sb.run(g["argv"])
    ctx.eq(res.exit, ex["exit"], f"{gid}: exit code")
    out_lines = [x for x in res.out.splitlines() if x.strip()]
    err_lines = [x for x in res.err.splitlines() if x.strip()]
    if ex["stdout"] == "empty":
        ctx.check(res.out == "", f"{gid}: standard output is empty", res.out[:200])
    elif ex["stdout"] == "envelope":
        env = Outcome(sb, res).env
        ctx.check(env is not None, f"{gid}: standard output is one envelope", res.out[:200])
        if env is not None:
            ctx.eq(env.get("operation"), ex.get("operation"), f"{gid}: operation")
            ctx.eq((env.get("error") or {}).get("code"), ex.get("errorCode"), f"{gid}: error code")
    if ex["stderr"] == "bootstrap":
        last = err_lines[-1] if err_lines else ""
        ctx.check(bool(BOOTSTRAP.match(last)) and f": {ex['reason']}:" in last, f"{gid}: the last stderr line is a bootstrap diagnostic with reason {ex['reason']}", last)
    elif ex["stderr"] == "events":
        ev = []
        for line in err_lines:
            try:
                d = json.loads(line)
                if isinstance(d, dict) and "event" in d:
                    ev.append(d)
            except ValueError:
                if PLAIN_EVENT_RE.match(line):          # D9: a case that passes no --log-format may get plain event lines (reading S4)
                    ev.append({"event": "plain", "line": line})
        ctx.check(bool(ev), f"{gid}: standard error holds log events", err_lines[:2])
    return res


@journey("J-OI-09")
def j09(ctx: Ctx):
    run_cases(ctx, ["p01", "p02", "p03", "p04", "p06", "p10", "p11", "p12", "p31"])
    # the record of a CLI call is readable through MCP (p12): the MCP read names the operation and equals the CLI read
    c = R.case("p12")
    cli, mcp, sb = R.run_pair(ctx, c, "p12")
    blob = json.dumps(mcp.env) if mcp and mcp.env else ""
    ctx.check("p12-prior" in blob, "p12: the MCP inspect_operation result carries the operation ID that the CLI recorded", blob[:300])
    # operator-interface@v2 (C-1): the local registry golden lists inspect_operation too (over the local store, J-OI-37, p35, p36)
    ctx.check("inspect_operation" in [t["name"] for t in C.registry_golden("operator")["tools"]]
              and "inspect_operation" in [t["name"] for t in C.registry_golden("local")["tools"]]
              and "inspect_operation" not in [t["name"] for t in C.registry_golden("knowledge")["tools"]],
              "the local and the operator registry goldens list inspect_operation, the knowledge one does not (v2)")
    sb2 = ctx.sandbox("g31")
    grammar(ctx, sb2, "g31")        # v2: unknown_operation with an envelope, exit 2 (was usage_error)


@journey("J-OI-10")
def j10(ctx: Ctx):
    run_cases(ctx, ["p13", "p14", "p15", "p16", "p17", "p18", "p28", "p29"])
    errs = P.coverage_errors(C.parity_cases())
    ctx.check(not errs, "OI-016: the cases cover every operation as parity.coverage states", errs)
    for pid in ("p13", "p14", "p15", "p16", "p17", "p18", "p28"):
        ctx.check(R.case(pid)["expect"].get("recordEqual") is True, f"{pid}: the case compares the saved records")


@journey("J-OI-11")
def j11(ctx: Ctx):
    run_cases(ctx, ["p02", "p05", "p07", "p08", "p09", "p19", "p21", "p32", "p20", "p27"])
    # t22: a closed-schema violation is -32602 with invalid_input and no use case runs
    sb = ctx.sandbox("t22")
    s = ctx.track(sb.session("knowledge", policy=False))
    for ok, label, detail in Replay(s, C.transcript("t22")).run():
        ctx.check(ok, label, detail)
    s.close(30)
    ctx.check(not sb.calls() and not sb.records(), "t22: no child call and no record", (sb.calls()[:2], list(sb.records())))
    # a swapped container and a stale digest leave the container untouched: no mutating call in p09/p29/p21 (checked per case)
    for gid in ("g25", "g30"):
        grammar(ctx, ctx.sandbox(gid), gid)


def guarded(ctx: Ctx, label: str, fn):
    try:
        fn()
    except Exception:  # noqa: BLE001
        import traceback
        ctx.check(False, f"{label}: the phase ran to its end", traceback.format_exc()[-900:])


@journey("J-OI-22")
def j22(ctx: Ctx):
    guarded(ctx, "knowledge and local", lambda: j22_clients(ctx))
    guarded(ctx, "operator", lambda: j22_operator(ctx))


def j22_clients(ctx: Ctx):
    ex = C.INTERFACES["docs"]["examples"]
    sb = ctx.sandbox("demo", scenario="oi:logs-runtime")
    sb.use_policy("logs")
    # knowledge, then local: the documented commands
    for context in ("knowledge", "local"):
        ctx.check(f"aibox mcp serve --context {context}" in ex, f"docs.examples names `aibox mcp serve --context {context}`", ex)
        s = ctx.track(sb.session(context, policy=False))
        init = s.initialize()
        ctx.check("result" in init, f"{context}: initialize", init)
        tools = [t["name"] for t in s.list_tools()]
        want = [t["name"] for t in C.registry_golden(context)["tools"]]
        ctx.eq(tools, want, f"{context}: tools/list equals the golden")
        ctx.check(len(s.list_resources()) > 0, f"{context}: resources/list is not empty")
        guide = s.read_resource("aibox://guides/v1/start")
        contents = (result_of(guide) or {}).get("contents") or [{}]
        gg = s.call_tool("get_guide", {"topic": "start"})
        sc, _t, is_err = tool_envelope(gg)
        ctx.check(sc is not None and is_err is False, f"{context}: get_guide succeeds", gg)
        ctx.eq(((sc or {}).get("data") or {}).get("text"), contents[0].get("text"), f"{context}: the guide read equals get_guide (text)")
        if context == "local":
            rid = "demo-mcp"
            resp = s.call_tool("inspect_workspace", {"requestId": rid, "projectRoot": sb.root})
            env, _t, is_err = tool_envelope(resp)
            ctx.check(env is not None and is_err is False, "local: inspect_workspace succeeds with isError false", resp)
            cli = Outcome(sb, sb.run(["inspect", "--context", "local", "--project", sb.root, "--format", "json", "--request-id", "demo-cli"]))
            diff = P.compare_envelopes(cli.env, env, "demo-cli", rid)
            ctx.check(not diff, "local: the MCP and CLI results of inspect_workspace are equal apart from observedAt, request ID and initiator", diff[:5])
            errs = R.schema_errors(env)
            ctx.check(not errs, "local: the result validates against the schema in force", errs[:3])
        ctx.check(not s.stdout_violations(), f"{context}: standard output holds only protocol messages")
        s.close(30)


def j22_operator(ctx: Ctx):
    ex = C.INTERFACES["docs"]["examples"]
    sb = ctx.sandbox("demo-op", scenario="oi:logs-runtime")
    sb.use_policy("logs")
    ctx.check("aibox mcp serve --context operator --policy /etc/aibox/operator-policy.json" in ex, "docs.examples names the operator command")
    s = ctx.track(sb.session("operator"))
    s.initialize()
    tools = [t["name"] for t in s.list_tools()]
    ctx.eq(tools, [t["name"] for t in C.registry_golden("operator")["tools"]], "operator: tools/list equals the golden")
    reads = [("inspect_environment", {"requestId": "demo-m-env", "projectRoot": sb.root, "runtimeContext": "fake"},
              ["status", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--request-id", "demo-c-env"]),
             ("read_logs", {"requestId": "demo-m-log", "projectRoot": sb.root, "source": "runtime", "tailLines": 5, "runtimeContext": "fake", "resourceId": C.C1},
              ["logs", "--context", "operator", "--source", "runtime", "--tail", "5", "--resource-id", C.C1, "--project", sb.root,
               "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--request-id", "demo-c-log"])]
    for tool, args, cli_argv in reads:
        resp = s.call_tool(tool, args, timeout=60)
        env, _t, is_err = tool_envelope(resp)
        cli = Outcome(sb, sb.run(cli_argv + ["--log-format", "jsonl"]))
        ctx.check(env is not None and is_err is False, f"operator: {tool} succeeds", resp)
        diff = P.compare_envelopes(cli.env, env, cli_argv[-1], args["requestId"])
        ctx.check(not diff, f"operator: the {tool} result equals the CLI result", diff[:5])
    s.close(30)
