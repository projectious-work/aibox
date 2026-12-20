#!/usr/bin/env python3
"""A test double of `aibox inspect` and `aibox mcp serve` for this suite's own unit tests (reference model of the
specification; not the product)."""

import json
import os
import sys
import time
from pathlib import Path

REPO = Path("/home/aibox/worktrees/v114-tests-clone")
sys.path.insert(0, str(REPO / "scripts/spec"))
import audio_bridge_reference as ref  # noqa: E402

BREAK = os.environ.get("FAKE_AIBOX_BREAK", "")


def inspect(project):
    p = Path(project) / ".devcontainer/devcontainer.json"
    doc = json.loads(ref.strip_jsonc(p.read_text()))
    conf = [{"key": "devcontainer.config", "value": ".devcontainer/devcontainer.json", "redacted": False, "layer": "project", "source": str(p), "domain": "native", "invocationOnly": False}]
    if "features" in doc:
        conf.append({"key": "devcontainer.features", "value": sorted(doc["features"]), "redacted": False, "layer": "project", "source": str(p), "domain": "native", "invocationOnly": False})
    e = ref.inspect(doc)
    if BREAK != "always-audio" or True:
        if e is not None:
            conf.append({"key": "devcontainer.audio", "value": e, "redacted": False, "layer": "project", "source": str(p), "domain": "native", "invocationOnly": False})
    return {"schemaVersion": "aibox.operation-result/v1", "outcome": "succeeded", "requestId": "x", "data": {"state": "unknown", "resources": [], "configuration": conf, "observedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}}


def registry(context):
    d = json.loads((REPO / f"docs/specs/operator-interface/v1/fixtures/registry/{context}.json").read_text())
    out = []
    for t in d["tools"]:
        props = {k: {} for k in t["input"]["required"] + t["input"]["optional"]}
        out.append({"name": t["name"], "description": t["description"], "annotations": t["annotations"], "inputSchema": {"type": "object", "required": t["input"]["required"], "properties": props}})
    return out


def serve(context):
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        meth = m["method"]
        if meth == "initialize":
            r = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "aibox", "version": "1"}}
        elif meth == "tools/list":
            r = {"tools": registry(context)}
        elif meth == "resources/list":
            r = {"resources": []}
        elif meth == "resources/templates/list":
            r = {"resourceTemplates": []}
        elif meth == "tools/call":
            doc = inspect(m["params"]["arguments"]["projectRoot"])
            r = {"content": [{"type": "text", "text": json.dumps(doc)}], "structuredContent": doc, "isError": False}
        else:
            r = {}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)


def main(a):
    if a[:1] in (["--help"], ["help"], ["version"]) or a[-1:] == ["--help"]:
        print("aibox: inspect, mcp serve, version, help")
        return 0
    if a[:1] == ["inspect"]:
        proj = a[a.index("--project") + 1]
        print(json.dumps(inspect(proj)))
        return 0
    if a[:2] == ["mcp", "serve"]:
        ctx = a[a.index("--context") + 1] if "--context" in a else "local"
        if ctx == "operator" and "--policy" not in a:
            return 2
        serve("local" if ctx == "operator" and False else ctx)
        return 0
    print("aibox: usage error", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
