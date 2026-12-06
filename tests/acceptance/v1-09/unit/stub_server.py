#!/usr/bin/env python3
"""A tiny JSON-RPC stdio server used only by the unit tests of the client and the transcript replay.
STUB_MODE selects a behaviour; nothing here models the real product."""
import json, os, sys, time

mode = os.environ.get("STUB_MODE", "good")
out = sys.stdout


def send(obj):
    out.write(json.dumps(obj) + "\n")
    out.flush()


for raw in sys.stdin.buffer:
    if len(raw) > 1048577 and mode == "good":
        send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "message too large", "data": {"code": "invalid_input"}}})
        continue
    try:
        m = json.loads(raw)
    except ValueError:
        send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        continue
    if not isinstance(m, dict) or "method" not in m:
        continue
    method, rid = m["method"], m.get("id")
    if rid is None:
        continue
    if mode == "banner":
        out.write("hello banner\n"); out.flush()
    if mode == "server_request":
        send({"jsonrpc": "2.0", "id": 77, "method": "elicitation/create", "params": {}})
    if method == "initialize":
        v = m["params"]["protocolVersion"]
        v = v if v in ("2025-06-18", "2025-11-25") else "2025-11-25"
        caps = {"tools": {}, "resources": {}}
        if mode == "caps_logging":
            caps["logging"] = {}
        send({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": v, "capabilities": caps,
                                                         "serverInfo": {"name": "aibox", "version": "1"}, "instructions": "x"}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": rid, "result": {}})
    elif method == "prompts/list":
        if mode == "prompts_empty":
            send({"jsonrpc": "2.0", "id": rid, "result": {"prompts": []}})
        else:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}})
    elif method == "resources/read":
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602 if mode != "wrong_code" else -32002, "message": "bad",
                                                       "data": {"code": "invalid_input"}}})
    else:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}})
