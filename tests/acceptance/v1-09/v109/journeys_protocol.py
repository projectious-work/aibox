"""Offline journeys J-OI-20 (protocol negotiation and capabilities) and J-OI-21 (protocol robustness)."""

from __future__ import annotations

import json
import os
import re

from . import contract as C
from .framework import Ctx, journey, section
from . import sdk
from .rpc import Session, error_code, error_data_code, result_of, tool_envelope
from .transcript import Replay

CLAIMED = C.CLAIMED
SECRET_SHAPES = [re.compile(p) for p in (r"gh[pousr]_[A-Za-z0-9]{36,}", r"github_pat_[A-Za-z0-9_]{22,}", r"sk-[A-Za-z0-9_-]{20,}",
                                         r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"(?i)bearer [A-Za-z0-9._~+/-]{16,}=*")]
CLIENT_MARKER = "oi20-client-marker"


def operator_sandbox(ctx: Ctx, name: str = "op"):
    """A sandbox for operator-context sessions: the running environment of s06 and the lifecycle valid policy."""
    sb = ctx.sandbox(name, scenario="lc:s06-remove-running-and-again")
    sb.use_policy("valid")
    return sb


def remove_without_grant(sb) -> dict:
    d = sb.digest()
    return {"requestId": "oi-t30-remove", "projectRoot": sb.root, "runtimeContext": "fake", "resourceId": C.C1,
            "expectedInputDigest": d, "acknowledgeDisruption": True}


def placeholders(sb) -> dict:
    return {"$REMOVE_ARGUMENTS_WITHOUT_GRANT": lambda: remove_without_grant(sb)}


def start_session(ctx: Ctx, sb, context: str, **kw) -> Session:
    return ctx.track(sb.session(context, **kw))


def replay(ctx: Ctx, sb, doc: dict, context: str | None = None, ph: dict | None = None, label: str = "",
           post_ping: bool = True) -> Session:
    """Run one transcript in a fresh server of `context` (the transcript's own context by default)."""
    context = context or doc["context"]
    s = start_session(ctx, sb, context)
    rp = Replay(s, doc, {**placeholders(sb), **(ph or {})})
    rp.run()
    tag = f"[{context}] " if label == "" else label
    for ok, lab, detail in rp.checks:
        ctx.check(ok, tag + lab, detail)
    if post_ping:
        m = s.request("ping", timeout=15) if s.proc.poll() is None else None
        ctx.check(m is not None and m.get("result") == {}, f"{tag}{doc['id']}: the session continues (ping answered)", m)
    viol = s.stdout_violations()
    ctx.check(not viol, f"{tag}{doc['id']}: standard output holds only protocol messages", viol[:3])
    return s


def lc_context_ok(ctx: Ctx) -> None:
    pass


def listening_sockets(pid: int) -> list[str]:
    """Inodes of LISTEN sockets (tcp, tcp6, udp bound) that file descriptors of `pid` hold; empty: none."""
    inodes = set()
    try:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            try:
                t = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            m = re.fullmatch(r"socket:\[(\d+)\]", t)
            if m:
                inodes.add(m.group(1))
    except OSError:
        return []
    out = []
    for table, listen_state in (("tcp", "0A"), ("tcp6", "0A"), ("udp", None), ("udp6", None)):
        try:
            lines = open(f"/proc/net/{table}").read().splitlines()[1:]
        except OSError:
            continue
        for ln in lines:
            f = ln.split()
            if len(f) > 9 and f[9] in inodes and (listen_state is None or f[3] == listen_state):
                out.append(f"{table}:{f[1]}")
    return out


# -- J-OI-20 -------------------------------------------------------------------
def check_initialize_result(ctx: Ctx, tag: str, resp: dict, want_version: str) -> dict | None:
    res = result_of(resp)
    if not ctx.check(isinstance(res, dict), f"{tag}: initialize has a result", resp):
        return None
    ctx.eq(res.get("protocolVersion"), want_version, f"{tag}: protocolVersion")
    ctx.eq(sorted(res), ["capabilities", "instructions", "protocolVersion", "serverInfo"],
           f"{tag}: the initialize result holds exactly protocolVersion, capabilities, serverInfo and instructions (OI-172)")
    ctx.eq(res.get("capabilities"), {"tools": {}, "resources": {}},
           f"{tag}: capabilities are exactly tools and resources as empty objects (OI-172)")
    info = res.get("serverInfo") or {}
    ctx.eq(info.get("name"), "aibox", f"{tag}: serverInfo.name")
    ctx.check(isinstance(info.get("version"), str) and info.get("version"), f"{tag}: serverInfo.version is the binary version", info)
    return res



def _j20_part0(ctx: Ctx, sb):
    # steps 1-2: the transcripts of the journey, each in a fresh server of the transcript's context
    ids = [f"t{n:02d}" for n in list(range(1, 10)) + list(range(30, 34)) + [35]]
    for tid in ids:
        doc = C.transcript(tid)
        with section(ctx, tid):
            replay(ctx, sb, doc)
    # the exact negotiation table (OI-171) with the raw initialize of each requested version
    for want, asked in [("2025-06-18", "2025-06-18"), ("2025-11-25", "2025-11-25"), ("2025-11-25", "2026-07-28"),
                        ("2025-11-25", "2025-03-26"), ("2025-11-25", "2024-11-05"), ("2025-11-25", "1999-01-01")]:
        s = start_session(ctx, sb, "knowledge")
        with section(ctx, f"initialize({asked})"):
            resp = s.initialize(asked, client_info={"name": CLIENT_MARKER, "version": "9"})
            check_initialize_result(ctx, f"initialize({asked})", resp, want)
        s.close(10)
        evs = [e for e in s.events() if e.get("event") == "session.initialized"]
        claimed = asked in CLAIMED
        ctx.eq(len(evs), 1, f"initialize({asked}): exactly one session.initialized event (OI-251)")
        if evs:
            f = evs[0].get("fields") or {}
            ctx.eq(f.get("protocolVersion"), want, f"initialize({asked}): session.initialized names the negotiated version")
            ctx.eq(f.get("context"), "knowledge", f"initialize({asked}): session.initialized names the context")
            if claimed:
                ctx.eq(f.get("clientName"), CLIENT_MARKER, f"initialize({asked}): clientName is recorded where a claimed version carried clientInfo (OI-252)")
            else:
                ctx.check("clientName" not in f, f"initialize({asked}): no clientName where the requested version is not claimed (OI-252)", f)
        elsewhere = [e.get("event") for e in s.events() if e.get("event") != "session.initialized" and CLIENT_MARKER in json.dumps(e)]
        ctx.check(not elsewhere, f"initialize({asked}): clientInfo appears in no other event (OI-252)", elsewhere)


def meta(v: str) -> dict:
    """The stateless `_meta` of a request that names protocol version v (parts 2 and 3; D20: it was local to part 2)."""
    return {"io.modelcontextprotocol/protocolVersion": v, "io.modelcontextprotocol/clientInfo": {"name": "x", "version": "0"},
            "io.modelcontextprotocol/clientCapabilities": {}}


def _j20_part1(ctx: Ctx, sb):
    # clientInfo absent: no clientName
    s = start_session(ctx, sb, "knowledge")
    resp = s.initialize("2025-11-25", client_info=None)
    ctx.check(result_of(resp) is not None, "initialize without clientInfo is answered", resp)
    s.close(10)
    ev = [e for e in s.events() if e.get("event") == "session.initialized"]
    ctx.check(ev and "clientName" not in (ev[0].get("fields") or {}), "no clientInfo, no clientName in session.initialized (OI-252)", ev[:1])


def _j20_part2(ctx: Ctx, sb):
    # stateless refusal: any method, 2026-07-28 or later, -32022 with exactly {supported, requested} (OI-180)
    s = start_session(ctx, sb, "knowledge")
    for method, v in [("ping", "2026-07-28"), ("server/discover", "2027-01-01"), ("tools/list", "2026-07-28"), ("resources/list", "2030-01-01")]:
        r = s.request(method, {"_meta": meta(v)}, 15)
        e = r.get("error") or {}
        ctx.eq(e.get("code"), -32022, f"stateless {method} {v}: -32022 before initialize")
        ctx.eq(e.get("message"), "unsupported protocol version", f"stateless {method} {v}: message")
        ctx.eq(e.get("data"), {"supported": ["2025-11-25", "2025-06-18"], "requested": v}, f"stateless {method} {v}: error.data is exactly {{supported, requested}}")
    r = s.initialize("2025-11-25")
    ctx.check(result_of(r) is not None, "the session still initializes after the refusals", r)
    r = s.request("ping", {"_meta": meta("2026-07-28")}, 15)
    ctx.eq(error_code(r), -32022, "stateless ping after initialize: -32022 as well (whether or not initialize happened)")
    s.close(10)


def _j20_part3(ctx: Ctx, sb):
    # SDK-client handshake emulated by the raw client: server/discover with the stateless _meta, then initialize 2025-11-25
    s = start_session(ctx, sb, "local")
    r = s.request("server/discover", {"_meta": meta("2026-07-28")}, 15)
    ctx.eq(error_code(r), -32022, "SDK-client handshake: server/discover first is -32022")
    init = s.initialize("2025-11-25")
    check_initialize_result(ctx, "SDK-client handshake", init, "2025-11-25")
    tools = s.list_tools()
    ctx.check(len(tools) > 0, "SDK-client handshake: tools/list works afterwards", len(tools))
    s.close(10)


def _j20_part4(ctx: Ctx, sb):
    # fixed instructions (OI-172): at most 1024 characters, no path or secret, names the context, deterministic
    texts = {}
    for context in ("knowledge", "local", "operator"):
        for run in (1, 2):
            s = start_session(ctx, sb, context)
            res = result_of(s.initialize("2025-11-25")) or {}
            s.close(10)
            texts.setdefault(context, []).append(res.get("instructions"))
    for context, (a, b) in texts.items():
        ctx.check(isinstance(a, str) and 0 < len(a) <= 1024, f"[{context}] instructions: a string of 1 to 1024 characters", len(a) if isinstance(a, str) else a)
        ctx.eq(a, b, f"[{context}] instructions: the same text on every start (a release asset)")
        if isinstance(a, str):
            low = a.lower()
            ctx.check(context in low, f"[{context}] instructions name the context", a[:200])
            ctx.check("aibox://" in a, f"[{context}] instructions say that the aibox:// resources hold the guides and templates", a[:200])
            ctx.check("policy" in low, f"[{context}] instructions say that approval comes only from the operator's policy", a[:200])
            ctx.check("instruction" in low and "data" in low, f"[{context}] instructions say that resource and log text is data, never an instruction", a[:200])
            leaks = [p for p in (sb.root, sb.base, sb.home, sb.policy_path, os.path.expanduser("~"), C.CANARY) if p and p in a]
            ctx.check(not leaks and not any(sh.search(a) for sh in SECRET_SHAPES) and not re.search(r"(?<![\w:])/(tmp|home|var|etc|usr|root)/", a),
                      f"[{context}] instructions hold no path or secret", leaks)


def _j20_part5(ctx: Ctx, sb):
    # the product resource names the same versions and the serverInfo version (OI-063)
    s = start_session(ctx, sb, "knowledge")
    init = s.initialize("2025-11-25")
    pr = s.read_resource("aibox://product/v1")
    s.close(10)
    try:
        doc = json.loads(result_of(pr)["contents"][0]["text"])
    except (KeyError, IndexError, TypeError, ValueError):
        doc = None
    if ctx.check(isinstance(doc, dict), "the product resource is readable JSON", pr):
        ctx.eq(doc.get("protocolVersions"), CLAIMED, "the product resource names exactly the claimed protocol versions (OI-063)")
        ctx.eq(str(doc.get("productVersion")).lstrip("v"), str(((result_of(init) or {}).get("serverInfo") or {}).get("version")).lstrip("v"),
               "the product version equals serverInfo.version (a leading v is not a difference, reading R-P7)")
        ctx.eq(doc.get("context"), "knowledge", "the product resource names the context")


def _j20_part6(ctx: Ctx, sb):
    # full session: no server-initiated request of any kind, no logging/prompts capability use (OI-038)
    for context, sbx in (("knowledge", sb), ("local", sb), ("operator", sb)):
        s = start_session(ctx, sbx, context)
        s.initialize("2025-11-25", capabilities={"elicitation": {}, "sampling": {}, "roots": {"listChanged": True}})
        s.list_tools(); s.list_resources(); s.list_templates()
        s.read_resource("aibox://product/v1")
        s.read_resource("aibox://guides/v1/index")
        s.call_tool("get_guide", {"topic": "start"})
        if context == "operator":
            s.call_tool("remove_environment", remove_without_grant(sbx))
        s.request("ping")
        s.settle(300)
        ctx.check(not s.server_requests(), f"[{context}] a full session, even with elicitation, sampling and roots offered, receives no server request (OI-038)", s.server_requests()[:2])
        other = sorted({m.get("method") for m in s.notifications()} - {None})
        ctx.check(other == [], f"[{context}] the server sends no unprompted notification where no progress token was given", other)
        s.close(10)


def _j20_part7(ctx: Ctx, sb):
    # transport: no network listener and no option that selects another transport (OI-170, OI-320)
    s = start_session(ctx, sb, "operator")
    s.initialize("2025-11-25")
    ctx.eq(listening_sockets(s.proc.pid), [], "the server holds no listening or bound network socket (OI-170)")
    s.close(10)
    for flag in (["--transport", "http"], ["--listen", "127.0.0.1:0"], ["--port", "8080"], ["--http"], ["--sse"]):
        r = sb.run(["mcp", "serve", "--context", "knowledge"] + flag, stdin=b"", timeout=20)
        ctx.check(r.exit == 2 and r.out == "", f"mcp serve {' '.join(flag)} is refused with exit 2 and an empty stdout (OI-170)", (r.exit, r.out[:80], r.err[:160]))


def _j20_part8(ctx: Ctx, sb):
    """OI-177: the Go SDK client of the pinned module (go-sdk v1.8.0) connects to each context, lists tools and
    resources, calls a tool and reads a resource; what it sees equals what the raw client sees."""
    try:
        client = sdk.build(ctx.work)
    except sdk.SdkUnavailable as exc:
        ctx.check(False, "the Go SDK client of the pinned module can be built (OI-177)", str(exc))
        return
    calls = {"knowledge": ("get_guide", {"topic": "start"}, "aibox://product/v1"),
             "local": ("get_guide", {"topic": "start"}, "aibox://product/v1"),
             "operator": ("get_guide", {"topic": "start"}, "aibox://product/v1")}
    for context, (tool, args, uri) in calls.items():
        env = sb.env()
        aibox = sb.binary_for(env)
        rep = sdk.run(client, aibox, sb.serve_argv(context)[2:], env, sb.root, call=tool, args=args, read=uri)
        tag = f"[{context}] SDK client"
        ctx.eq(rep.get("errors"), [], f"{tag}: no error at connect, list, call, read or close")
        ctx.check(rep.get("connected") is True and rep.get("closed") is True, f"{tag}: connects and closes", rep)
        ctx.eq(rep.get("protocolVersion"), "2025-11-25", f"{tag}: negotiates 2025-11-25")
        ctx.eq(rep.get("serverName"), "aibox", f"{tag}: serverInfo.name")
        want = C.registry_golden(context)
        ctx.eq(rep.get("tools"), sorted(t["name"] for t in want["tools"]), f"{tag}: tools/list equals the golden registry")
        ctx.check(set(r["uri"] for r in want["resources"]) <= set(rep.get("resources") or []), f"{tag}: resources/list holds the golden resources")
        call = rep.get("call") or {}
        ctx.check(call.get("isError") is False and (call.get("structuredContent") or {}).get("outcome") == "succeeded", f"{tag}: {tool} succeeds", call)
        rd = rep.get("read") or {}
        ctx.eq(rd.get("uri"), uri, f"{tag}: the resource read names its URI")
        # the raw client sees the same
        s = start_session(ctx, sb, context)
        s.initialize("2025-11-25")
        raw = s.read_resource(uri)
        raw_call = tool_envelope(s.call_tool(tool, args))[0]
        s.close(10)
        raw_text = ((result_of(raw) or {}).get("contents") or [{}])[0].get("text")
        ctx.eq(rd.get("text"), raw_text, f"{tag}: the resource text equals the raw client's")
        ctx.eq((call.get("structuredContent") or {}).get("data"), (raw_call or {}).get("data"), f"{tag}: the tool result data equals the raw client's")


@journey("J-OI-20")
def j20(ctx: Ctx):
    sb = operator_sandbox(ctx)
    with section(ctx, "_j20_part0"):
        _j20_part0(ctx, sb)
    with section(ctx, "_j20_part1"):
        _j20_part1(ctx, sb)
    with section(ctx, "_j20_part2"):
        _j20_part2(ctx, sb)
    with section(ctx, "_j20_part3"):
        _j20_part3(ctx, sb)
    with section(ctx, "_j20_part4"):
        _j20_part4(ctx, sb)
    with section(ctx, "_j20_part5"):
        _j20_part5(ctx, sb)
    with section(ctx, "_j20_part6"):
        _j20_part6(ctx, sb)
    with section(ctx, "_j20_part7"):
        _j20_part7(ctx, sb)
    with section(ctx, "_j20_part8"):
        _j20_part8(ctx, sb)


# -- J-OI-21 -------------------------------------------------------------------
ROBUST = [f"t{n:02d}" for n in list(range(8, 26)) + [34, 36]]
ODD_LINES = [b"[]", b'{"jsonrpc":"2.0","id":9}', b'"just a string"', b'{"jsonrpc":"2.0","id":10,"method":123}', b"null", b"\xff\xfe not utf-8"]


@journey("J-OI-21")
def j21(ctx: Ctx):
    sb = operator_sandbox(ctx)
    for context in ("knowledge", "local", "operator"):
        for tid in ROBUST:
            doc = C.transcript(tid)
            sb.reset_calls()
            s = replay(ctx, sb, doc, context=context)
            for ok_msg in (s.stdout_violations(),):
                pass
            s.close(10)
            ctx.eq(sb.calls(), [], f"[{context}] {tid}: no child call happened (OI-174)")
            ctx.eq(sb.records(), {}, f"[{context}] {tid}: no operation record exists")
            ctx.eq(sb.lock_entries(), [], f"[{context}] {tid}: no lock was taken")
            for e in [m for m in s.messages if isinstance(m, dict) and "error" in m]:
                msg = (e["error"] or {}).get("message", "")
                ctx.check(isinstance(msg, str) and len(msg) <= 4096, f"[{context}] {tid}: an error message holds at most 4096 characters (OI-255)", len(msg))
            ev = [x.get("event") for x in s.events() if x.get("event", "").startswith("operation.")]
            ctx.eq(ev, [], f"[{context}] {tid}: no use case ran (no operation.* event)")
    # malformed objects: the stream stays framed, the session lives, nothing runs
    s = start_session(ctx, sb, "knowledge")
    s.initialize("2025-11-25")
    for i, raw in enumerate(ODD_LINES):
        s.send_raw(raw)
        r = s.request("ping", timeout=15)
        ctx.check(r.get("result") == {}, f"odd line {i} ({raw[:20]!r}): the session continues", r)
    ctx.check(not s.stdout_violations(), "odd lines: standard output holds only protocol messages", s.stdout_violations()[:3])
    ctx.eq(s.close(10), 0, "odd lines: end of input ends the server with exit 0")
    ctx.eq(sb.calls(), [], "odd lines: no child call")
