"""MCP over standard input and output (newline-delimited JSON-RPC) for the V1-16 journeys, on the client of the V1-08 suite."""
from __future__ import annotations

import json

from v108.mcp import MCPSession, structured, MCPError  # noqa: F401


def start(ctx, box, context, *, seams=True, env=None, extra=()):
    exe = (ctx.t.aibox_seams if seams else ctx.t.aibox) or ctx.t.aibox
    argv = box.prefix() + [exe, "mcp", "serve", "--context", context]
    if context == "operator":
        argv += ["--policy", box.policy_path]
    argv += list(extra)
    e = dict(env or box.env())
    if not seams:
        e = {k: v for k, v in e.items() if not k.startswith('AIBOX_TEST_')}
    s = MCPSession(argv, e, box.root)
    s.initialize()
    ctx.cleanups.append(lambda: s.kill())
    return s


def list_registry(ctx, box, context):
    s = start(ctx, box, context, seams=False)
    tools = s.request("tools/list", {})
    res = s.request("resources/list", {})
    tpl = s.request("resources/templates/list", {})
    s.close()
    return {"tools": {t["name"]: t for t in (tools.get("result") or {}).get("tools", [])},
            "resources": (res.get("result") or {}).get("resources", []), "templates": (tpl.get("result") or {}).get("resourceTemplates", [])}


def call(s, name, args, timeout=60):
    r = s.call_tool(name, args, timeout)
    res = r.get("result") or {}
    # MCP CallToolResult: isError is optional and absent means false
    return {"isError": res.get("isError") is True, "structured": structured(r), "raw": r, "content": res.get("content")}


def read(s, uri):
    r = s.request("resources/read", {"uri": uri})
    return r
