#!/usr/bin/env python3
"""A fake aibox for J-DM-05: `inspect` and `mcp serve --context local` with inspect_workspace.
usage: fake_aibox.py MUTATIONS COMMAND... (mutation `mcp_differs`: the MCP data differs from the CLI data)"""
import json
import os
import sys

MUT = set(filter(None, sys.argv[1].split(","))) if sys.argv[1] != "-" else set()
args = sys.argv[2:]


def result(request_id, root, via):
    data = {"project": os.path.basename(root), "files": ["aibox.toml"], "observedAt": f"2026-12-12T00:00:0{1 if via == 'cli' else 2}Z"}
    if via == "mcp" and "mcp_differs" in MUT:
        data["files"] = ["aibox.toml", "extra"]
    return {"outcome": "succeeded", "requestId": request_id, "actors": {"initiator": via}, "target": {"context": "local"},
            "inputDigest": "sha256:" + "0" * 64, "data": data, "changedResources": [], "warnings": [],
            "evidence": [f"request:{request_id}"], "completedEffects": [], "unknownEffects": []}


if args[:1] == ["inspect"]:
    proj = args[args.index("--project") + 1]
    if not os.path.isdir(proj):
        print(json.dumps({"outcome": "failed"}))
        sys.exit(1)
    print(json.dumps(result("cli-req-1", os.path.realpath(proj), "cli")))
elif args[:2] == ["mcp", "serve"]:
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        if msg["method"] == "initialize":
            out = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}
        elif msg["method"] == "tools/call":
            a = msg["params"]["arguments"]
            doc = result(a["requestId"], a["projectRoot"], "mcp")
            out = {"content": [{"type": "text", "text": json.dumps(doc)}], "structuredContent": doc, "isError": False}
        else:
            out = {}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": out}) + "\n")
        sys.stdout.flush()
elif args[:1] == ["version"]:
    print("v1.1.0-alpha.1")
else:
    sys.exit(2)
