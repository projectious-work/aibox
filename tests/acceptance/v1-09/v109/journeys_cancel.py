"""Offline journeys J-OI-15 to J-OI-19 and J-OI-24 of operator-interface@v1: cancellation, shutdown, time limits,
progress notifications, limits and concurrency."""

from __future__ import annotations

import copy

import json
import os
import time

from . import contract as C
from . import parity as P
from . import schema as OS
from .framework import Ctx, journey
from .oi_common import (sections, Outcome, cli_logs, compact, events_named, fake_calls, final_record, fixture_norm,
                        grants_policy, init_session, is_invalid_input_reply, kill_survivors, log_event_errors, logs_argv,
                        logs_called, mcp_call, norm_for_fixture, runtime_args, spawn_and_signal, start_args,
                        surviving_children, up_argv, up_called, wait_for)
from . import regress
from .rpc import is_reply
from .transcript import Replay, oversize_line

FINAL = ("partial", "cancelled", "timed_out")


def grants_sandbox(ctx: Ctx, name: str, scenario: str, operation: str = "start_environment"):
    """A sandbox on a lifecycle scenario whose policy grants `operation` for the current input digest."""
    sb = ctx.sandbox(name, scenario=scenario)
    d = sb.digest()
    grants_policy(sb, operation, d)
    return sb, d


def logs_sandbox(ctx: Ctx, name: str, scenario: str = "oi:logs-runtime-hang"):
    sb = ctx.sandbox(name, scenario=scenario)
    sb.use_policy("logs")
    return sb


def check_no_survivors(ctx: Ctx, sb, label: str) -> None:
    alive = kill_survivors(sb)
    ctx.check(not alive, f"{label}: no child process survives", alive)


def check_sigterm_to_group(ctx: Ctx, sb, label: str, aibox_pid: int | None = None) -> None:
    sig = sb.signals()
    ctx.check(any(s["sig"] == "SIGTERM" for s in sig), f"{label}: the child received SIGTERM", sig)
    # the child has its own process group (the signal goes to the group, not to aibox's)
    ctx.check(all(s["pgid"] != aibox_pid for s in sig) if aibox_pid else bool(sig), f"{label}: the child is in its own process group", sig)


def cli_cancel_run(ctx: Ctx, sb, argv, sig, started, label):
    live_ok, o, dt = spawn_and_signal(sb, argv, sig, started)
    ctx.check(live_ok, f"{label}: the child was started before the signal")
    return o, dt


def rec_state(sb, rid):
    r = sb.records().get(rid) or {}
    return r


# ============================================================================ J-OI-15
@journey("J-OI-15")
def j15(ctx: Ctx):
    def _s1():
        # --- p22: SIGINT during up after the effect: partial
        sb, d = grants_sandbox(ctx, "p22", "lc:s11-cancel-during-up")
        o, dt = cli_cancel_run(ctx, sb, up_argv(sb, "p22-cli", d), "SIGINT", up_called, "p22")
        ctx.check(o.env is not None, "p22: standard output is one envelope", o.res.out[:200])
        ctx.eq((o.exit, o.outcome, o.code), (130, "partial", "operation_cancelled"), "p22: exit 130, partial, operation_cancelled")
        ctx.check(((o.env or {}).get("completedEffects") or (o.env or {}).get("unknownEffects")), "p22: an effect or an uncertainty is listed", o.brief())
        check_sigterm_to_group(ctx, sb, "p22")
        ctx.check(events_named(o.events, "operation.cancelled"), "p22: operation.cancelled on standard error", [e.get("event") for e in o.events])
        r = rec_state(sb, "p22-cli")
        ctx.eq(r.get("state"), "partial", "p22: the record is saved and partial")
        check_no_survivors(ctx, sb, "p22")
    def _s2():
        # --- p23: SIGTERM before any effect: cancelled
        sb, d = grants_sandbox(ctx, "p23", "lc:s13-cancel-before-effect")
        o, dt = cli_cancel_run(ctx, sb, up_argv(sb, "p23-cli", d), "SIGTERM", up_called, "p23")
        ctx.eq((o.exit, o.outcome, o.code), (130, "cancelled", "operation_cancelled"), "p23: exit 130, cancelled, operation_cancelled")
        r = rec_state(sb, "p23-cli")
        ctx.check(r.get("state") == "cancelled" and not r.get("completedEffects") and not r.get("unknownEffects"), "p23: the record is cancelled with empty effect lists", r.get("state"))
        check_sigterm_to_group(ctx, sb, "p23")
        check_no_survivors(ctx, sb, "p23")
    def _s3():
        # --- SIGKILL after 5 seconds where the child ignores SIGTERM
        sb, d = grants_sandbox(ctx, "kill", "lc:s13-cancel-before-effect")
        sb.set_extra(upOverride={"ignoreSigterm": True})
        o, dt = cli_cancel_run(ctx, sb, up_argv(sb, "kill-cli", d), "SIGTERM", up_called, "ignored SIGTERM")
        ctx.check(4.0 <= dt <= 18.0, "the child that ignores SIGTERM is killed after about 5 seconds and the result follows within 5 + 10 + 2 s", dt)
        ctx.eq(o.exit, 130, "ignored SIGTERM: exit 130")
        ctx.check(any(s["sig"] == "SIGTERM" for s in sb.signals()), "ignored SIGTERM: the child received SIGTERM first")
        check_no_survivors(ctx, sb, "ignored SIGTERM")
        ctx.check((sb.records().get("kill-cli") or {}).get("state") in ("cancelled", "partial"), "ignored SIGTERM: the record is saved")
    def _s4():
        # --- p25: a read cancelled before the runtime answers
        sb = logs_sandbox(ctx, "p25")
        o, dt = cli_cancel_run(ctx, sb, logs_argv(sb, "p25-cli"), "SIGINT", lambda s: logs_called(s) >= 1, "p25")
        ctx.eq((o.exit, o.outcome, o.code), (130, "cancelled", "operation_cancelled"), "p25: exit 130, cancelled (never partial), operation_cancelled")
        ctx.eq(norm_for_fixture(o.env or {}, sb.root), fixture_norm("r08"), "p25: the result equals r08")
        ctx.check(not sb.records() and not sb.lock_entries(), "p25: a read leaves no record and no lock", (list(sb.records()), sb.lock_entries()))
        check_sigterm_to_group(ctx, sb, "p25")
        check_no_survivors(ctx, sb, "p25")
        ctx.check(events_named(o.events, "operation.cancelled"), "p25: operation.cancelled on standard error")
    def _s5():
        # --- a read child that ignores SIGTERM
        sb = logs_sandbox(ctx, "p25k")
        sb.logs_call(5, hang=True, ignore_sigterm=True)
        o, dt = cli_cancel_run(ctx, sb, logs_argv(sb, "p25k-cli"), "SIGTERM", lambda s: logs_called(s) >= 1, "p25 ignored SIGTERM")
        ctx.check(4.0 <= dt <= 18.0 and o.exit == 130 and o.outcome == "cancelled", "p25: SIGKILL follows after 5 s, cancelled, exit 130", (dt, o.brief()))
        check_no_survivors(ctx, sb, "p25 ignored SIGTERM")
        ctx.notes["untested"] = "cancelling `inspect` (OI-140) needs a project read that blocks; no fake can make it block, so only logs is cancelled"


    sections(ctx, _s1, _s2, _s3, _s4, _s5)
# ============================================================================ J-OI-16
def mcp_cancel_run(ctx: Ctx, sb, tool: str, args: dict, started, label: str, *, wait_reply: float = 25.0):
    s = init_session(ctx, sb, "operator")
    rid = s.start_request("tools/call", {"name": tool, "arguments": args})
    ctx.check(wait_for(lambda: started(sb), 25), f"{label}: the child was started before the cancellation")
    time.sleep(0.6)
    s.notify("notifications/cancelled", {"requestId": rid, "reason": "test"})
    reply = s.wait_reply(rid, wait_reply)
    ping = s.request("ping", None, 20)
    ctx.eq(ping.get("result"), {}, f"{label}: the session continues after the cancellation (ping)")
    return s, rid, reply


@journey("J-OI-16")
def j16(ctx: Ctx):
    def _s0():
        cases = [("p22", "lc:s11-cancel-during-up", "SIGINT", "partial", "operation_cancelled"),
                 ("p23", "lc:s13-cancel-before-effect", "SIGTERM", "cancelled", "operation_cancelled")]
        for cid, scenario, sig, outcome, code in cases:
            # one sandbox for both sides (same root, config, policy and digest), state reset between them (D15)
            sb, d = grants_sandbox(ctx, cid, scenario)
            o, _dt = cli_cancel_run(ctx, sb, up_argv(sb, cid + "-cli", d), sig, up_called, f"{cid} cli")
            cli_rec = final_record(sb, cid + "-cli")
            cli_calls = sb.norm_calls()
            sb.reset_calls()
            sb.reset_state()
            a = start_args(sb, cid + "-mcp", d)
            s, rid, reply = mcp_cancel_run(ctx, sb, "start_environment", a, up_called, f"{cid} mcp")
            if reply is not None:
                ctx.check("result" in reply and reply["result"].get("isError") is True, f"{cid} mcp: a reply that arrives is a tool result with isError true", reply)
                menv = (reply.get("result") or {}).get("structuredContent")
                ctx.eq(P.compare_envelopes(o.env, menv, cid + "-cli", cid + "-mcp"), [], f"{cid} mcp: the reply is the envelope that the CLI printed")
            rec = final_record(sb, cid + "-mcp")
            ctx.eq((rec or {}).get("state"), outcome, f"{cid} mcp: the record is {outcome}")
            ctx.eq(P.record_errors(cli_rec, rec, cid + "-cli", cid + "-mcp"), [], f"{cid}: the MCP record equals the CLI record in every member that parity.record does not name")
            ctx.eq(sb.norm_calls(), cli_calls, f"{cid}: the child argument vectors equal those of the CLI run")
            ctx.check(any(x["sig"] == "SIGTERM" for x in sb.signals()), f"{cid} mcp: the child received SIGTERM", sb.signals())
            # inspect_operation over MCP and over the CLI
            resp, ienv, _e = mcp_call(s, "inspect_operation", {"requestId": cid + "-i1", "projectRoot": sb.root, "operationId": cid + "-mcp"})
            ctx.check(ienv and ienv.get("outcome") == "succeeded" and (ienv.get("data") or {}).get("state") == outcome, f"{cid}: inspect_operation over MCP returns the {outcome} record", ienv)
            oc = Outcome(sb, sb.run(sb.cmd("operation status", cid + "-mcp", rid=cid + "-i2")))
            ctx.check(oc.outcome == "succeeded" and oc.data.get("state") == outcome, f"{cid}: `operation status` over the CLI reads the record that MCP wrote", oc.brief())
            s.close()
            ev = [e.get("event") for e in s.events()]
            ctx.check("request.cancel_received" in ev, f"{cid} mcp: request.cancel_received is emitted", ev)
            ctx.check("operation.cancelled" in ev, f"{cid} mcp: operation.cancelled is emitted", ev)
            ctx.check(all(not log_event_errors(e) for e in s.events()), f"{cid} mcp: every event is valid against the log-event schema")
            check_no_survivors(ctx, sb, f"{cid} mcp")
            ctx.eq(s.stdout_violations(), [], f"{cid} mcp: standard output holds only protocol messages")

    def _s1():
        # --- p25: a hanging read through MCP
        sb = logs_sandbox(ctx, "p25")
        o, _dt = cli_cancel_run(ctx, sb, logs_argv(sb, "p25-cli"), "SIGINT", lambda x: logs_called(x) >= 1, "p25 cli")
        sb.reset_calls()
        sb.reset_state()          # one sandbox for both sides (D15)
        s, rid, reply = mcp_cancel_run(ctx, sb, "read_logs", runtime_args(sb, "p25-mcp"), lambda x: logs_called(x) >= 1, "p25 mcp")
        if reply is not None:
            menv = (reply.get("result") or {}).get("structuredContent")
            ctx.eq(P.compare_envelopes(o.env, menv, "p25-cli", "p25-mcp"), [], "p25 mcp: the reply is the envelope that the CLI printed (r08)")
        ctx.check(wait_for(lambda: any(x["sig"] == "SIGTERM" for x in sb.signals()), 10), "p25 mcp: the child received SIGTERM", sb.signals())
        ctx.check(not sb.records() and not sb.lock_entries(), "p25 mcp: no record and no lock")
        s.close()
        ev = [e.get("event") for e in s.events()]
        ctx.check("request.cancel_received" in ev and "operation.cancelled" in ev, "p25 mcp: request.cancel_received and operation.cancelled", ev)
        check_no_survivors(ctx, sb, "p25 mcp")

    def _s2():
        # --- transcripts t26, t27 (knowledge) and t28 (operator, hanging read)
        for tid in ("t26", "t27"):
            doc = C.transcript(tid)
            sbk = ctx.sandbox(tid)
            s = ctx.track(sbk.session("knowledge"))
            for ok, label, detail in Replay(s, doc).run():
                ctx.check(ok, label, detail)
            s.close()
        doc = C.transcript("t28")
        sb = logs_sandbox(ctx, "t28")
        s = ctx.track(sb.session("operator"))
        for ok, label, detail in Replay(s, doc, {"$HANGING_READ_LOGS": lambda: runtime_args(sb, "t28-read", 5)}).run():
            ctx.check(ok, label, detail)
        # D16: a cancellation that arrives before the child starts is allowed (OI-111): then no child started and none remains
        t_cancel = time.monotonic()
        ctx.check(wait_for(lambda: any(x["sig"] == "SIGTERM" for x in sb.signals()) or (time.monotonic() - t_cancel >= 3 and logs_called(sb) == 0), 15),
                  "t28: the hanging child was terminated, or none was started before the cancellation", sb.signals())
        ctx.check(not sb.records(), "t28: no record for a cancelled read")
        s.close()
        ctx.check("request.cancel_received" in [e.get("event") for e in s.events()], "t28: request.cancel_received is emitted")
        check_no_survivors(ctx, sb, "t28")


    def _s3():
        # --- a numeric request ID of 1234567 is cancelled (verification F7; OI-141, OI-143)
        sb = logs_sandbox(ctx, "num")
        s = init_session(ctx, sb, "operator")
        s.send({"jsonrpc": "2.0", "id": 1234567, "method": "tools/call", "params": {"name": "read_logs", "arguments": runtime_args(sb, "num-1")}})
        ctx.check(wait_for(lambda: logs_called(sb) >= 1, 25), "numeric id: the child was started before the cancellation")
        time.sleep(0.6)
        s.notify("notifications/cancelled", {"requestId": 1234567, "reason": "test"})
        ctx.check(wait_for(lambda: any(x["sig"] == "SIGTERM" for x in sb.signals()), 10), "numeric id: the call is cancelled (the child received SIGTERM)", sb.signals())
        ctx.eq(s.request("ping", None, 20).get("result"), {}, "numeric id: the session continues")
        t0 = time.monotonic()
        code = s.close(30)
        # the client reads standard error only at close (rpc.Session.close), so the log is checked after it
        ctx.check("request.cancel_received" in [e.get("event") for e in s.events()], "numeric id: request.cancel_received is logged", [e.get("event") for e in s.events()])
        ctx.eq(code, 0, "numeric id: the server exits 0 at end of input")
        ctx.check(time.monotonic() - t0 <= 10, "numeric id: shutdown does not wait for the cancelled call (no stale in-flight entry)", time.monotonic() - t0)
        check_no_survivors(ctx, sb, "numeric id")

    sections(ctx, _s0, _s1, _s2, _s3)
# ============================================================================ J-OI-17
@journey("J-OI-17")
def j17(ctx: Ctx):
    runs = [("a stdin", "lc:s11-cancel-during-up", "stdin", 0, "stdin_closed", "partial"),
            ("b SIGTERM", "lc:s11-cancel-during-up", "SIGTERM", 130, "SIGTERM", "partial"),
            ("c SIGINT", "lc:s11-cancel-during-up", "SIGINT", 130, "SIGINT", "partial"),
            ("d stdin before any effect", "lc:s13-cancel-before-effect", "stdin", 0, "stdin_closed", "cancelled")]
    for label, scenario, how, want_exit, trigger, state in runs:
        sb, d = grants_sandbox(ctx, label[0], scenario)
        s = init_session(ctx, sb, "operator")
        rid = s.start_request("tools/call", {"name": "start_environment", "arguments": start_args(sb, "sd-" + label[0], d)})
        ctx.check(wait_for(lambda: up_called(sb), 25), f"{label}: the hanging fake up was called")
        time.sleep(0.6)
        t0 = time.monotonic()
        if how == "stdin":
            s.close_stdin()
        else:
            s.signal(how)
        code = s.wait_exit(40)
        dt = time.monotonic() - t0
        ctx.eq(code, want_exit, f"{label}: exit code {want_exit}")
        ctx.check(dt <= 19.0, f"{label}: the server exits within 5 + 10 + 2 seconds", dt)
        ev = s.events()
        names = [e.get("event") for e in ev]
        ctx.check("process.shutdown" in names and "process.finished" in names, f"{label}: process.shutdown and process.finished are emitted", names)
        sd = [e for e in ev if e.get("event") == "process.shutdown"]
        if sd:
            f = sd[0].get("fields") or {}
            ctx.eq(f.get("trigger"), trigger, f"{label}: process.shutdown trigger")
            ctx.check(str(f.get("inFlight")) in ("1", "1.0"), f"{label}: process.shutdown inFlight is 1", f)
        ctx.check(names.index("process.shutdown") < names.index("process.finished") if "process.shutdown" in names and "process.finished" in names else False,
                  f"{label}: process.shutdown comes before process.finished")
        ctx.check("operation.cancelled" in names, f"{label}: the call was cancelled as in J-OI-16 (operation.cancelled)", names)
        check_no_survivors(ctx, sb, label)
        recs = {}
        for f in (os.listdir(sb.ops) if os.path.isdir(sb.ops) else []):
            try:
                with open(os.path.join(sb.ops, f)) as fh:
                    recs[f] = json.load(fh)
            except ValueError:
                recs[f] = None
        ctx.check(recs and all(v is not None for v in recs.values()), f"{label}: no half-written record (every file parses)", sorted(recs))
        rec = sb.records().get("sd-" + label[0]) or {}
        ctx.eq(rec.get("state"), state, f"{label}: the record is {state} as the effect says")
        oc = Outcome(sb, sb.run(sb.cmd("operation status", "sd-" + label[0], rid="sd-st-" + label[0])))
        ctx.check(oc.outcome == "succeeded" and oc.data.get("state") == state, f"{label}: the CLI reads the record afterwards", oc.brief())
        ctx.eq(s.stdout_violations(), [], f"{label}: standard output holds only protocol messages")
        # a reply may or may not arrive; a late reply must be the envelope of the cancelled call
        _i, reply = s.find_reply(rid)
        if reply is not None:
            ctx.check(((reply.get("result") or {}).get("structuredContent") or {}).get("outcome") == state, f"{label}: a reply that arrived carries the same outcome", reply)


# ============================================================================ J-OI-18
def timed_cli(sb, argv):
    t0 = time.monotonic()
    o = Outcome(sb, sb.run(argv, timeout=90))
    return o, time.monotonic() - t0


@journey("J-OI-18")
def j18(ctx: Ctx):
    def _s1():
        # --- p24: a mutating call with no effect
        sb, d = grants_sandbox(ctx, "p24", "lc:s14-timeout-before-effect")
        o, dt = timed_cli(sb, up_argv(sb, "p24-cli", d, "--timeout", "1"))
        ctx.eq((o.exit, o.outcome, o.code), (124, "timed_out", "operation_timeout"), "p24: --timeout 1: exit 124, timed_out, operation_timeout")
        ctx.check(dt < 25, "p24: the limit ends the call (not the fake's own end)", dt)
        ctx.eq((sb.records().get("p24-cli") or {}).get("state"), "timed_out", "p24: the record is timed_out")
        check_no_survivors(ctx, sb, "p24")
    def _s2():
        # --- the cancel case of s11: an effect, so partial
        sb, d = grants_sandbox(ctx, "s11", "lc:s11-cancel-during-up")
        o, dt = timed_cli(sb, up_argv(sb, "s11-cli", d, "--timeout", "1"))
        ctx.check(o.outcome == "partial" and o.code == "operation_timeout" and ((o.env or {}).get("completedEffects") or (o.env or {}).get("unknownEffects")),
                  "s11: a timeout after an effect is partial with completedEffects or unknownEffects (OI-145)", o.brief())
        ctx.eq(o.exit, 124, "s11: exit 124")
        ctx.eq((sb.records().get("s11-cli") or {}).get("state"), "partial", "s11: the record is partial")
        check_no_survivors(ctx, sb, "s11")
    def _s3():
        # --- p26: a read exceeds its limit
        sb = logs_sandbox(ctx, "p26")
        o, dt = timed_cli(sb, logs_argv(sb, "p26-cli", "--timeout", "1"))
        ctx.eq((o.exit, o.outcome, o.code), (124, "timed_out", "operation_timeout"), "p26: a read is timed_out, exit 124, never partial")
        ctx.eq(norm_for_fixture(o.env or {}, sb.root), fixture_norm("r09"), "p26: the result equals r09")
        ctx.check(not sb.records() and not sb.lock_entries(), "p26: no record, no lock")
        check_sigterm_to_group(ctx, sb, "p26")
        check_no_survivors(ctx, sb, "p26")

    def _s4():
        # --- the same through MCP with a server started with execution.timeoutSeconds 1 (the --timeout flag, R-TO1)
        sb, d = grants_sandbox(ctx, "m14", "lc:s14-timeout-before-effect")
        s = init_session(ctx, sb, "operator", extra=["--timeout", "1"])
        resp, env, is_err = mcp_call(s, "start_environment", start_args(sb, "m14-mcp", d), 60)
        ctx.check("result" in resp and is_err is True, "mcp p24: a normal tool result with isError true (not a protocol error)", resp)
        ctx.check((env or {}).get("outcome") == "timed_out" and ((env or {}).get("error") or {}).get("code") == "operation_timeout", "mcp p24: timed_out, operation_timeout", env)
        s.close()
        check_no_survivors(ctx, sb, "mcp p24")
        sb, d = grants_sandbox(ctx, "m11", "lc:s11-cancel-during-up")
        s = init_session(ctx, sb, "operator", extra=["--timeout", "1"])
        resp, env, is_err = mcp_call(s, "start_environment", start_args(sb, "m11-mcp", d), 60)
        ctx.check(is_err is True and (env or {}).get("outcome") == "partial" and ((env or {}).get("completedEffects") or (env or {}).get("unknownEffects")), "mcp s11: partial with effect lists, isError true", env)
        s.close()
        check_no_survivors(ctx, sb, "mcp s11")
        sb = logs_sandbox(ctx, "m26")
        s = init_session(ctx, sb, "operator", extra=["--timeout", "1"])
        resp, env, is_err = mcp_call(s, "read_logs", runtime_args(sb, "m26-mcp"), 60)
        ctx.check(is_err is True and (env or {}).get("outcome") == "timed_out" and (env or {}).get("outcome") != "partial", "mcp p26: a read is timed_out and never partial", env)
        ctx.eq(norm_for_fixture(env or {}, sb.root), fixture_norm("r09"), "mcp p26: the result equals r09")
        s.close()
        check_no_survivors(ctx, sb, "mcp p26")

    def _s5():
        # --- a limit member in a tool input is a protocol error; nothing runs
        sb, d = grants_sandbox(ctx, "lim", "lc:s03-up-create")
        s = init_session(ctx, sb, "operator")
        for member in ("timeoutSeconds", "timeout", "deadline"):
            resp = s.call_tool("start_environment", start_args(sb, "lim-" + member, d, **{member: 1}))
            ctx.check(is_invalid_input_reply(resp), f"a tool input with {member}: -32602 with data.code invalid_input", resp)
        ctx.check(not sb.calls() or not [c for c in sb.calls() if c["role"] == "devcontainer" and c["argv"][1:2] in (["up"], ["build"])], "no use case ran for them")
        s.close()

    def _s6():
        # --- the default limit of a read is 30 seconds (black box; the mutating default of 3600 s cannot be waited for)
        sb = logs_sandbox(ctx, "dflt")
        o, dt = timed_cli(sb, logs_argv(sb, "dflt-cli"))
        ctx.check(o.outcome == "timed_out" and 27.0 <= dt <= 45.0, "the default time limit of a read is 30 seconds", (o.brief(), dt))
        ctx.notes["untested"] = "the 3600 second default of mutating operations cannot be observed in a gate run; settings-and-logging@v1 execution.classDefaults carries it (component test of the product)"
        check_no_survivors(ctx, sb, "default limit")


    def _s7():
        # --- a read that waits in the queue and ends at the limit: the same message as r09 (verification F6; OI-113)
        sb = logs_sandbox(ctx, "qt")
        s = init_session(ctx, sb, "operator", extra=["--timeout", "1"])
        ids = [s.start_request("tools/call", {"name": "read_logs", "arguments": runtime_args(sb, f"qt-{i}")}) for i in range(6)]
        replies = [s.wait_reply(i, 45) for i in ids]
        # G1/G2 (targetAndDigest, readLogs.sequence: admission -> validation -> authorization -> input digest -> discovery ->
        # child): a read ends in one of three shapes, by how far it got before the limit. Discovered (its child started):
        # r09 in full. Admitted late, before discovery: target without resourceId, with inputDigest. Still waiting in the
        # read queue: neither target nor inputDigest. Which of the last two a queued read reaches depends on timing.
        started = logs_called(sb)
        r09 = fixture_norm("r09")
        r09_pre = copy.deepcopy(r09)
        r09_pre["target"].pop("resourceId", None)
        r09_waiting = {k: v for k, v in r09.items() if k not in ("target", "inputDigest")}
        ctx.eq(started, 4, "queue: four reads started a child (the limiter admits 4)")
        envs = [(((resp or {}).get("result") or {}).get("structuredContent") or {}) for resp in replies]
        for n, resp in enumerate(replies):
            ctx.check(resp is not None and (resp.get("result") or {}).get("isError") is True and envs[n].get("outcome") == "timed_out", f"queue read {n}: timed_out with isError true", resp)
        discovered = [e for e in envs if "resourceId" in (e.get("target") or {})]
        ctx.eq(len(discovered), started, "queue: exactly the reads whose child started carry a target with resourceId")
        for n, e in enumerate(envs):
            got = norm_for_fixture(e, sb.root)
            if "resourceId" in (e.get("target") or {}):
                ctx.eq(got, r09, f"queue read {n} (discovered): the result equals r09 in full")
            elif "target" in e:
                ctx.check("inputDigest" in e, f"queue read {n} (admitted before discovery): inputDigest is present with the target", e)
                ctx.eq(got, r09_pre, f"queue read {n} (admitted before discovery): r09 with a target without resourceId, message included")
            else:
                ctx.check("inputDigest" not in e, f"queue read {n} (waiting): no inputDigest without a target (targetAndDigest)", e.get("inputDigest"))
                ctx.eq(got, r09_waiting, f"queue read {n} (waiting): r09 without target and inputDigest, message included")
        s.close()
        check_no_survivors(ctx, sb, "queue timeout")
        ctx.notes["untested"] = ctx.notes.get("untested", "") + " The r08/r09 messages on the aibox-source timeout and cancel paths: no fake can delay or block a log file scan, so only the runtime and queue paths are exercised (R-RG3)."

    sections(ctx, _s1, _s2, _s3, _s4, _s5, _s6, _s7)
# ============================================================================ J-OI-19
def progress_of(s, start: int = 0) -> list[dict]:
    return [m.get("params") or {} for m in s.notifications("notifications/progress", start)]


def check_progress(ctx: Ctx, params: list[dict], k: int, token, label: str) -> None:
    ctx.eq([p.get("progress") for p in params], list(range(1, len(params) + 1)), f"{label}: progress rises by 1 from 1")
    ctx.check(all(isinstance(p.get("progress"), int) and not isinstance(p.get("progress"), bool) for p in params), f"{label}: progress is an integer")
    ctx.check(all("total" not in p for p in params), f"{label}: no total")
    ctx.check(all(p.get("progressToken") == token for p in params), f"{label}: every notification carries the progressToken", params[:1])
    ctx.eq([p.get("message") for p in params], ["validated", "authorized"] + ["executing"] * k + ["inspected"], f"{label}: messages validated, authorized, executing x k, inspected")
    ctx.eq(len(params), 3 + k, f"{label}: 3 + k notifications")


@journey("J-OI-19")
def j19(ctx: Ctx):
    # t29 (replay) on a mutating call
    sb, d = grants_sandbox(ctx, "t29", "lc:s03-up-create")
    s = ctx.track(sb.session("operator", requester="agent-1"))
    for ok, label, detail in Replay(s, C.transcript("t29"), {"$START_ARGUMENTS": lambda: start_args(sb, "t29-up", d)}).run():
        ctx.check(ok, label, detail)
    s.close()
    # with a token
    sb, d = grants_sandbox(ctx, "tok", "lc:s03-up-create")
    s = init_session(ctx, sb, "operator")
    resp = s.call_tool("start_environment", start_args(sb, "tok-1", d), meta={"progressToken": "tok-A"})
    n_at_reply = s.count()
    env_a = (resp.get("result") or {}).get("structuredContent")
    ctx.check(env_a and env_a.get("outcome") == "succeeded", "with a token: the mutating call succeeds", resp)
    k = len(sb.mutating())
    ctx.check(k >= 1, "with a token: the run made at least one native effect (k >= 1)", sb.mutating())
    params = progress_of(s)
    check_progress(ctx, params, k, "tok-A", "with a token")
    idx = [i for i, m in enumerate(s.messages) if m.get("method") == "notifications/progress"]
    rep_i = s.find_reply(resp["id"])[0]
    ctx.check(all(i < rep_i for i in idx), "with a token: every notification comes before the result", (idx, rep_i))
    s.settle(500)
    ctx.eq(len(progress_of(s)), len(params), "with a token: none after the result")
    s.close()
    # without a token, state reset: same result
    sb.reset_calls()
    sb.reset_state()
    s = init_session(ctx, sb, "operator")
    resp = s.call_tool("start_environment", start_args(sb, "tok-2", d))
    env_b = (resp.get("result") or {}).get("structuredContent")
    s.settle(300)
    ctx.eq(len(progress_of(s)), 0, "without a token: none")
    ctx.eq(P.compare_envelopes(env_a, env_b, "tok-1", "tok-2"), [], "the result is the same with and without a token")
    s.close()
    # a refusal before the step validated sends none; a read sends none; a resource read sends none
    sb2 = ctx.sandbox("ref", scenario="lc:s03-up-create")
    sb2.use_policy("valid")
    s = init_session(ctx, sb2, "operator")
    resp = s.call_tool("start_environment", start_args(sb2, "ref-1", sb2.digest()), meta={"progressToken": "tok-R"})
    ctx.check(((resp.get("result") or {}).get("structuredContent") or {}).get("error", {}).get("code") == "not_authorized", "a call without a grant is not_authorized", resp)
    s.settle(300)
    ctx.eq(len(progress_of(s)), 0, "a call refused before the step validated sends none (no record: OI-042)")
    resp = s.call_tool("inspect_environment", {"requestId": "rd-1", "projectRoot": sb2.root, "runtimeContext": "fake"}, meta={"progressToken": "tok-S"})
    ctx.check("result" in resp, "a read with a token is answered", resp)
    resp = s.request("resources/read", {"uri": "aibox://product/v1", "_meta": {"progressToken": "tok-T"}})
    ctx.check("result" in resp, "a resource read with a token is answered", resp)
    s.settle(300)
    ctx.eq(len(progress_of(s)), 0, "a read and a resource read send none")
    s.close()
    sb3 = logs_sandbox(ctx, "rl", scenario="oi:logs-runtime")
    s = init_session(ctx, sb3, "operator")
    resp = s.call_tool("read_logs", runtime_args(sb3, "rl-1"), meta={"progressToken": "tok-U"})
    ctx.check(((resp.get("result") or {}).get("structuredContent") or {}).get("outcome") == "succeeded", "read_logs with a token succeeds", resp)
    s.settle(300)
    ctx.eq(len(progress_of(s)), 0, "read_logs with a token sends none")
    s.close()


# ============================================================================ J-OI-24
def oversize_reply_checks(ctx: Ctx, tid: str, context: str) -> None:
    sb = ctx.sandbox(f"{tid}-{context}")
    if context == "operator":
        sb.use_policy("valid")
    s = ctx.track(sb.session(context))
    for ok, label, detail in Replay(s, C.transcript(tid)).run():
        ctx.check(ok, f"{context}: {label}", detail)
    ctx.check(s.max_outbound_bytes() <= 1048576, f"{context} {tid}: no outgoing message over 1 MiB")
    ctx.check(not sb.calls() and not sb.records(), f"{context} {tid}: no child call and no record for the excess", sb.calls()[:1])
    ctx.check(s.proc.poll() is None, f"{context} {tid}: the server lives")
    s.close()


@journey("J-OI-24")
def j24(ctx: Ctx):
    def _s0():
        for tid in ("t24", "t36"):
            for context in ("knowledge", "local"):
                oversize_reply_checks(ctx, tid, context)
    def _s1():
        # --- exactly 1 MiB is within the bound (R-LM1)
        sb = ctx.sandbox("exact")
        s = init_session(ctx, sb, "knowledge")
        try:
            s.send_raw(oversize_line(2, id_last=False, size=1048576))
        except Exception as exc:  # noqa: BLE001
            ctx.check(False, "a message of exactly 1048576 bytes can be written to the server (it is alive)", str(exc))
        r = s.wait_reply(2, 20)
        ctx.check(r is not None, "a message of exactly 1048576 bytes is read, not discarded (a reply with id 2)", [m for m in s.messages[-2:]])
        ctx.check(not any(m.get("id") is None and "error" in m for m in s.messages), "no id-null error for it", s.messages[-1:])
        ctx.eq(s.request("ping", None, 20).get("result"), {}, "the session lives")
        s.close()

    def _s2():
        # --- a path of 4097 characters and an identifier of 129 characters
        sb = ctx.sandbox("lim", scenario="lc:s04-up-running-no-change")
        sb.use_policy("logs")
        sb.install_aibox_log()
        s = init_session(ctx, sb, "operator")
        long_path = "/" + "a" * 4096
        long_id = "r" * 129
        cases = [("path 4097", {"requestId": "lim-p", "projectRoot": long_path, "runtimeContext": "fake"}),
                 ("identifier 129", {"requestId": long_id, "projectRoot": sb.root, "runtimeContext": "fake"})]
        for label, args in cases:
            resp = s.call_tool("inspect_environment", args)
            env = (resp.get("result") or {}).get("structuredContent") or {}
            ok = is_invalid_input_reply(resp) or (env.get("error") or {}).get("code") == "invalid_input"
            ctx.check(ok, f"{label}: invalid_input", resp)
        ctx.check(not sb.calls(), "path and identifier excess: no child call before the refusal", sb.calls()[:1])
        ctx.eq(s.request("ping", None, 20).get("result"), {}, "the session lives after the excess")
        s.close()
        sbl = ctx.sandbox("limcli")
        o = Outcome(sbl, sbl.run(["inspect", "--context", "local", "--project", long_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lim-c"]))
        ctx.check(o.exit == 2 and o.code == "invalid_input", "cli: a project path of 4097 characters is invalid_input, exit 2", o.brief())
        o = Outcome(sbl, sbl.run(["inspect", "--context", "local", "--project", sbl.root, "--format", "json", "--log-format", "jsonl", "--request-id", long_id]))
        ctx.check(o.exit == 2 and "invalid_input" in (o.res.out + o.res.err), "cli: a request ID of 129 characters is invalid_input, exit 2", o.brief())

    def _s3():
        # --- 40 reads at once against a fake runtime that waits: 4 run, 32 wait, 4 are busy
        sb = logs_sandbox(ctx, "conc")
        s = init_session(ctx, sb, "operator")
        ids = [s.start_request("tools/call", {"name": "read_logs", "arguments": runtime_args(sb, f"cc-{i}")}) for i in range(40)]
        ctx.check(wait_for(lambda: logs_called(sb) >= 4, 30), "four reads reach the runtime", logs_called(sb))
        ctx.check(wait_for(lambda: sum(1 for m in list(s.messages) if is_reply(m) and m.get("id") in ids) >= 4, 15), "the reads beyond 4 + 32 are answered at once", sum(1 for m in s.messages if is_reply(m) and m.get("id") in ids))
        s.settle(1500)
        replies = [m for m in list(s.messages) if is_reply(m) and m.get("id") in ids]
        ctx.eq(logs_called(sb), 4, "at most 4 reads run at once (four logs calls, the others wait)")
        ctx.eq(len(replies), 4, "40 - 4 running - 32 waiting = 4 busy replies while the rest wait")
        busy_ok = True
        for m in replies:
            env = (m.get("result") or {}).get("structuredContent") or {}
            want = fixture_norm("r11")
            got = {k: v for k, v in env.items() if k not in ("requestId", "actors")}
            want = {k: v for k, v in want.items() if k not in ("requestId", "actors")}
            if got != want or (m.get("result") or {}).get("isError", False) is not True:
                busy_ok = False
                ctx.check(False, "a busy reply equals r11 with isError true", m)
                break
        ctx.check(busy_ok, "the four busy replies equal r11 (refused, busy, retryable, retry_read) with isError true")
        t0 = time.monotonic()
        s.close_stdin()
        code = s.wait_exit(40)
        ctx.eq(code, 0, "the server shuts down on end of input with the waiting reads in flight")
        ctx.check(time.monotonic() - t0 <= 19, "within 5 + 10 + 2 seconds")
        check_no_survivors(ctx, sb, "40 reads")
        ctx.check(s.max_outbound_bytes() <= 1048576, "no outgoing message over 1 MiB")

    def _s4():
        # --- mutations on one environment are serialized: two start calls never run the effect twice
        sb, d = grants_sandbox(ctx, "twice", "lc:s03-up-create")
        s = init_session(ctx, sb, "operator")
        a = s.start_request("tools/call", {"name": "start_environment", "arguments": start_args(sb, "tw-1", d)})
        b = s.start_request("tools/call", {"name": "start_environment", "arguments": start_args(sb, "tw-2", d)})
        ra, rb = s.wait_reply(a, 60), s.wait_reply(b, 60)
        ctx.check(ra is not None and rb is not None, "both concurrent start calls are answered", (ra, rb))
        ups = [c for c in fake_calls(sb, "devcontainer") if c["argv"][1:2] == ["up"]]
        ctx.check(len(ups) <= 1, "the devcontainer up effect ran at most once on one environment", len(ups))
        outcomes = sorted(((r.get("result") or {}).get("structuredContent") or {}).get("outcome", "?") for r in (ra, rb) if r)
        ctx.check("succeeded" in outcomes and "failed" not in outcomes, "one call succeeded and the other did not fail", outcomes)
        s.close()

    def _s5():
        # --- a <>&-heavy log read near the result limit (verification F1; OI-015, OI-174, OI-280)
        regress.html_heavy_read(ctx)

    sections(ctx, _s0, _s1, _s2, _s3, _s4, _s5)
