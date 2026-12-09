"""Regression cases of verification round 1 (v109-verify-r1.md): each runs inside the journey that covers the requirement.

H  `<`, `>`, `&` heavy read_logs near the result limit (F1; OI-015, OI-174, OI-280; J-OI-24)
T  tailLines 1.0, 0 and -1 (F2; OI-014, OI-101; J-OI-12)
E  an `event` member holding the canary and ESC (F5; OI-108, OI-250; J-OI-12)
N  the canary as a method name, a tool name and a resource URI (F3; OI-250, OI-255; J-OI-23)
K  a secret-shaped knowledge ID (F4; OI-057, OI-250; J-OI-23)
L  CLI limits: over-long path, ID and argument, ESC characters (F9, F10, F25; OI-102, OI-250, OI-255, OI-280; J-OI-08)
"""

from __future__ import annotations

import json
import re
import time

from . import contract as C
from . import schema as OS
from .framework import Ctx
from .oi_common import cli_logs, init_session, is_invalid_input_reply, logs_args, mcp_call
from .rpc import RPCError, error_code, error_data_code

CANARY = C.CANARY
SECRET_ID = "sk-" + "a" * 24
EVENT = {"schemaVersion": "aibox.log-event/v1", "severity": "info", "event": "operation.started", "component": "usecase"}


def log_line(i: int, **over) -> str:
    d = dict(EVENT, timestamp=time.strftime("2026-01-01T%H:%M:%SZ", time.gmtime(i)), requestId=f"rg-{i}", sequence=i)
    d.update(over)
    return json.dumps(d, separators=(",", ":"))


def raw_call(s, rid: int, name: str, arguments_json: str) -> None:
    """tools/call with the arguments given as JSON text, so that a literal such as 1.0 is sent as is."""
    s.send_raw(f'{{"jsonrpc":"2.0","id":{rid},"method":"tools/call","params":{{"name":{json.dumps(name)},"arguments":{arguments_json}}}}}'.encode())


def walk_strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            yield from walk_strings(k)
            yield from walk_strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk_strings(v)


# -- H -----------------------------------------------------------------------------------
def html_heavy_read(ctx: Ctx) -> None:
    sb = ctx.sandbox("html")
    sb.write_aibox_log([log_line(i, fields={"note": "<>&" * 700}) for i in range(140)])
    s = init_session(ctx, sb, "local")
    rid = s.start_request("tools/call", {"name": "read_logs", "arguments": logs_args(sb, "html-1", "aibox", 1000)})
    reply = s.wait_reply(rid, 60)
    ctx.check(reply is not None and "result" in reply, "html: read_logs over a <>&-heavy log is answered with a result", reply)
    line = next((l for l in s.raw_lines if f'"id":{rid},'.encode() in l or f'"id":{rid}}}'.encode() in l), b"")
    ctx.check(s.max_outbound_bytes() <= 1048576, "html: no outgoing message is over 1 MiB (OI-280)", s.max_outbound_bytes())
    sc = ((reply or {}).get("result") or {}).get("structuredContent")
    content = ((reply or {}).get("result") or {}).get("content") or [{}]
    text = content[0].get("text")
    ctx.check(isinstance(sc, dict) and isinstance(text, str), "html: the result holds structuredContent and a text block", reply and list(reply.get("result", {})))
    if not (isinstance(sc, dict) and isinstance(text, str)):
        s.close()
        return
    again = json.dumps(sc, ensure_ascii=False, separators=(",", ":"))
    ctx.eq(text, again, "html: content[0].text is the compact serialization of structuredContent (OI-015)")
    # as received: the bytes of the structuredContent member on the wire, undecoded, equal the text
    wire = line.decode("utf-8", "replace")
    at = wire.find('"structuredContent":')
    wire_sc = None
    if at >= 0:
        try:
            _v, end = json.JSONDecoder().raw_decode(wire, at + len('"structuredContent":'))
            wire_sc = wire[at + len('"structuredContent":'):end]
        except ValueError:
            wire_sc = None
    ctx.check(wire_sc == text, "html: the structuredContent bytes as received equal the text byte for byte (no HTML escaping, R-RG1)",
              (len(wire_sc or ""), len(text), (wire_sc or "")[:60]))
    size = len(text.encode("utf-8"))
    ctx.check(150000 < size <= 262144, "html: the log is heavy enough to sit near the 262144-byte result limit", size)
    d = sc.get("data") or {}
    ctx.check(sc.get("outcome") == "succeeded" and d.get("entries"), "html: the read succeeds with entries", {k: sc.get(k) for k in ("outcome", "error")})
    ctx.eq(s.request("ping", None, 20).get("result"), {}, "html: the session lives")
    ctx.eq(s.stdout_violations(), [], "html: standard output holds only protocol messages")
    s.close()


# -- T -----------------------------------------------------------------------------------
def tail_lines_inputs(ctx: Ctx) -> None:
    for context in ("local", "operator"):
        sb = ctx.sandbox(f"tail-{context}", scenario="oi:logs-fixture")
        sb.use_policy("logs")
        sb.install_aibox_log()
        for lit, valid_ok in (("1.0", True), ("1e0", True), ("0", False), ("-1", False)):
            s = init_session(ctx, sb, context)         # one server per input: a crash by one must not hide the next
            rid = s.new_id()
            try:
                raw_call(s, rid, "read_logs", f'{{"requestId":"tl-{rid}","projectRoot":{json.dumps(sb.root)},"source":"aibox","tailLines":{lit}}}')
                reply = s.wait_reply(rid, 30)
            except RPCError:         # the server is gone: stdin closed
                reply = None
            label = f"{context}: tailLines {lit}"
            ctx.check(reply is not None, f"{label}: the call is answered", s.stderr[-200:])
            env = ((reply or {}).get("result") or {}).get("structuredContent") or {}
            refused = is_invalid_input_reply(reply) or (env.get("outcome") == "failed" and (env.get("error") or {}).get("code") == "invalid_input")
            if valid_ok:     # an integral number is a valid integer of the schema: accepted, or refused as invalid_input, never a crash
                ctx.check(refused or env.get("outcome") == "succeeded", f"{label}: succeeds or is refused invalid_input (R-RG2)", reply)
            else:
                ctx.check(refused, f"{label}: refused with -32602 invalid_input", reply)
            ctx.check(s.proc.poll() is None, f"{label}: the server stays alive")
            try:
                pong = s.request("ping", None, 20).get("result")
            except (RPCError, OSError):
                pong = "no answer"
            ctx.eq(pong, {}, f"{label}: the next request is answered")
            ctx.check(b"panic" not in s.stderr and b"goroutine" not in s.stderr, f"{label}: no panic trace on standard error", s.stderr[-200:])
            ctx.eq(s.close(20), 0, f"{label}: the server exits 0 at end of input")


# -- E -----------------------------------------------------------------------------------
def event_member_canary(ctx: Ctx) -> None:
    bad_event = "Evil \x1b[31m " + CANARY
    sb = ctx.sandbox("evcan")
    sb.write_aibox_log([log_line(1), log_line(2, event=bad_event), log_line(3, event=CANARY), log_line(4)])
    o = cli_logs(sb, source="aibox", tail=10, rid="evcan-c")
    s = init_session(ctx, sb, "local")
    resp, menv, _e = mcp_call(s, "read_logs", logs_args(sb, "evcan-m", "aibox", 10))
    s.close()
    for who, env, out in (("cli", o.env, (o.res.out + o.res.err).encode()), ("mcp", menv, s.stdout + s.stderr)):
        ctx.check(isinstance(env, dict) and env.get("outcome") == "succeeded", f"{who}: the read succeeds", env if not isinstance(env, dict) else env.get("error"))
        strings = list(walk_strings(env))
        ctx.check(not any(CANARY in x or "\x1b" in x for x in strings), f"{who}: no string of the result holds the canary or an ESC", [x[:60] for x in strings if CANARY in x or "\x1b" in x][:2])
        ctx.check(CANARY.encode() not in out and b"\x1b" not in out, f"{who}: the canary and ESC are in no output byte")
        errs = OS.errors("operation-result", env) if isinstance(env, dict) else ["no envelope"]
        ctx.check(not errs, f"{who}: the result is valid against the result schema (entry event matches its pattern)", errs[:3])
        for e in ((env or {}).get("data") or {}).get("entries", []):
            if "event" in e:
                ctx.check(re.fullmatch(r"[a-z][a-z0-9_.]*", e["event"]) is not None and len(e["event"]) <= 128, f"{who}: an entry event is a valid event name", e["event"][:40])
        ctx.check(len(((env or {}).get("data") or {}).get("entries", [])) >= 2, f"{who}: the sound entries are still returned")


# -- N and K -----------------------------------------------------------------------------
def _leak_checks(ctx: Ctx, s, sb, label: str, secret: str, log_name: str) -> None:
    import os
    blob = s.stdout + s.stderr
    p = os.path.join(sb.log_dir, log_name)
    if os.path.exists(p):
        blob += open(p, "rb").read()
    ctx.check(secret.encode() not in blob, f"{label}: the secret is in no reply, standard error or log file")
    ctx.eq(s.stdout_violations(), [], f"{label}: standard output holds only protocol messages")


def canary_as_names(ctx: Ctx) -> None:
    for context in ("knowledge", "local", "operator"):
        sb = ctx.sandbox(f"cn-{context}", scenario="lc:s04-up-running-no-change")
        sb.use_policy("logs")
        sb.log_flags = ["--log-file", "cn.log", "--log-level", "debug"]
        s = ctx.track(sb.session(context))
        # before initialize: a method name that is the canary
        r = s.request(f"foo/{CANARY}", {}, 20)
        ctx.check(r.get("error") is not None, f"{context}: a method named like the canary before initialize is an error", r)
        s.initialize()
        replies = [s.request(f"x/{CANARY}", {}, 20), s.request(CANARY, {}, 20)]
        replies.append(s.call_tool(CANARY, {}, 20))
        replies.append(s.call_tool("get_guide" + CANARY, {"topic": "start"}, 20))
        replies.append(s.request("resources/read", {"uri": CANARY}, 20))
        replies.append(s.request("resources/read", {"uri": f"aibox://guides/v1/{CANARY}"}, 20))
        ctx.check(all(x.get("error") is not None or (x.get("result") or {}).get("isError") for x in replies), f"{context}: each of them is refused", [str(x)[:90] for x in replies])
        ctx.eq(s.request("ping", None, 20).get("result"), {}, f"{context}: the session lives")
        s.close()
        _leak_checks(ctx, s, sb, f"{context} canary as method, tool name and URI", CANARY, "cn.log")


def secret_knowledge_ids(ctx: Ctx) -> None:
    for context in ("knowledge", "local"):
        sb = ctx.sandbox(f"sk-{context}")
        sb.log_flags = ["--log-file", "sk.log", "--log-level", "debug"]
        s = init_session(ctx, sb, context)
        replies = [s.call_tool("get_guide", {"topic": SECRET_ID}, 20), s.call_tool("get_template", {"template": SECRET_ID}, 20),
                   s.request("resources/read", {"uri": f"aibox://guides/v1/{SECRET_ID}"}, 20),
                   s.request("resources/read", {"uri": f"aibox://templates/v1/{SECRET_ID}"}, 20),
                   s.request("resources/read", {"uri": f"aibox://schemas/v1/{SECRET_ID}"}, 20)]
        for i, r in enumerate(replies):
            ctx.check(r is not None and (r.get("error") is not None or (r.get("result") or {}).get("isError") is True), f"{context}: unknown id {i} is refused", str(r)[:120])
        ctx.eq(s.request("ping", None, 20).get("result"), {}, f"{context}: the session lives")
        s.close()
        ctx.check(SECRET_ID.encode() not in b"".join(s.raw_lines), f"{context}: the secret-shaped id is in no reply")
        _leak_checks(ctx, s, sb, f"{context} secret-shaped knowledge id", SECRET_ID, "sk.log")


# -- L -----------------------------------------------------------------------------------
def cli_limits(ctx: Ctx, sb) -> None:
    long_path = "/" + "a" * 4999
    cases = [("a project path of 5000 characters", ["--project", long_path, "--source", "aibox"]),
             ("a request ID of 129 characters", ["--project", sb.root, "--source", "aibox", "--request-id", "r" * 129]),
             ("a --resource-id of 129 characters", ["--project", sb.root, "--source", "runtime", "--resource-id", "c" * 129, "--runtime-context", "fake", "--policy", sb.policy_path]),
             ("a malformed --expected-input-digest", ["--project", sb.root, "--source", "aibox", "--expected-input-digest", "not-a-digest"]),
             ("a --source of 10000 characters", ["--project", sb.root, "--source", "s" * 10000]),
             ("an ESC in --source", ["--project", sb.root, "--source", "x\x1b[31mred"]),
             ("an ESC in --since", ["--project", sb.root, "--source", "aibox", "--since", "x\x1b[31mred"]),
             ("an ESC and a canary in --resource-id", ["--project", sb.root, "--source", "runtime", "--resource-id", "\x1b" + CANARY, "--runtime-context", "fake", "--policy", sb.policy_path])]
    for label, extra in cases:
        argv = ["logs", "--context", "local" if "runtime" not in extra else "operator"] + extra
        if "--request-id" not in extra:
            argv += ["--request-id", "lim-" + str(abs(hash(label)) % 10**6)]
        argv += ["--format", "json", "--log-format", "jsonl"]
        r = sb.run(argv, timeout=60)
        out = r.out + r.err
        ctx.check(r.exit == 2, f"cli: {label} is refused with exit 2 (OI-013, OI-102)", (r.exit, r.out[:160], r.err[-160:]))
        ctx.check(not r.timed_out and len(r.out.encode()) < 20000, f"cli: {label}: the refusal is bounded", len(r.out))
        longest = max((len(l) for l in out.splitlines()), default=0)
        ctx.check(longest <= 4096 + 400, f"cli: {label}: no output line echoes the value whole (OI-255)", longest)
        ctx.check("\x1b" not in out, f"cli: {label}: no raw ESC character is written (OI-250)")
        ctx.check(CANARY not in out, f"cli: {label}: the canary is not echoed (OI-250)")
        env = None
        try:
            env = json.loads(r.out) if r.out.strip() else None
        except ValueError:
            env = None
        if isinstance(env, dict):
            msg = (env.get("error") or {}).get("message", "")
            ctx.check(len(msg) <= 4096, f"cli: {label}: error.message holds at most 4096 characters", len(msg))
            ctx.check((env.get("error") or {}).get("code") in ("invalid_input",), f"cli: {label}: the error code is invalid_input", env.get("error"))
