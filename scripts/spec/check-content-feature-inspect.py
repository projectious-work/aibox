#!/usr/bin/env python3
"""Check that a content Feature in the definition does not change inspect (PK-002, PK-152, PK-168, J-PK-02 c).

Usage: check-content-feature-inspect.py <aibox-binary>

Runs the real `aibox inspect` and `inspect_workspace` (over `aibox mcp serve --context local`) for
the two fixture projects of processkit-integration@v1 and checks that data.harnessState equals the
golden of fixtures/inspect/cases.json for both, that the member sets of data are equal, and that
the CLI and MCP results agree.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIX = REPO / "docs/specs/processkit-integration/v1/fixtures"
binary = sys.argv[1]
problems = []
env = {"PATH": os.environ["PATH"], "HOME": tempfile.mkdtemp()}


def cli(project):
    out = subprocess.run([binary, "inspect", "--context", "local", "--project", str(FIX / project), "--format", "json"],
                         capture_output=True, text=True, env=env, check=True).stdout
    return json.loads(out)


def mcp(project):
    proc = subprocess.Popen([binary, "mcp", "serve", "--context", "local"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)

    def send(message, expect=None):
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
        while expect is not None:
            reply = json.loads(proc.stdout.readline())
            if reply.get("id") == expect:
                return reply

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pk-check", "version": "0"}}}, 1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        reply = send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "inspect_workspace", "arguments": {"requestId": "pk-" + project, "projectRoot": str(FIX / project)}}}, 2)
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)
    result = reply["result"]
    if result.get("isError"):
        raise SystemExit(f"inspect_workspace failed for {project}: {result}")
    return result["structuredContent"]


cases = {c["id"]: c for c in json.loads((FIX / "inspect/cases.json").read_text())}
golden = {"project": cases["with-content-feature"], "project-harness-only": cases["harness-only"]}
results = {}
for project in ("project", "project-harness-only"):
    results[project] = {"cli": cli(project), "mcp": mcp(project)}
    for channel, doc in results[project].items():
        if doc["data"]["harnessState"] != golden[project]["harnessState"]:
            problems.append(f"{project} ({channel}): data.harnessState differs from the golden")
        if golden[project]["dataMembersAdded"] != []:
            problems.append(f"{project}: the golden adds data members")
    if sorted(results[project]["cli"]["data"]) != sorted(results[project]["mcp"]["data"]):
        problems.append(f"{project}: the member sets of data differ between CLI and MCP")
    if results[project]["cli"]["data"]["harnessState"] != results[project]["mcp"]["data"]["harnessState"]:
        problems.append(f"{project}: CLI and MCP harnessState differ")
a, b = results["project"], results["project-harness-only"]
for channel in ("cli", "mcp"):
    if a[channel]["data"]["harnessState"] != b[channel]["data"]["harnessState"]:
        problems.append(f"{channel}: the two projects give different data.harnessState")
    if sorted(a[channel]["data"]) != sorted(b[channel]["data"]):
        problems.append(f"{channel}: the two projects give different members of data")
if problems:
    print("\n".join(problems), file=sys.stderr)
    sys.exit(1)
print("content Feature inspect check: 2 projects x CLI and MCP equal the golden")
