#!/usr/bin/env python3
"""A fake `aibox` and a fake `aibox-harness` for the unit tests of the V1-15 suite.

    fake_product.py REPO ROLE MUTATIONS args...

ROLE is `aibox` (inspect, mcp serve, --help) or `harness` (merge). The fake is built on the frozen reference model
of harness-state@v2 (REPO/scripts/spec/harness_state_reference.py). MUTATIONS is a comma separated list of defects
or `-`: each one breaks one rule and the owning journey must fail.
"""

import json
import os
import re
import sys
from pathlib import Path

REPO, ROLE, MUT = Path(sys.argv[1]), sys.argv[2], set(sys.argv[3].split(","))
ARGS = sys.argv[4:]
sys.path.insert(0, str(REPO / "scripts" / "spec"))
import harness_state_reference as H  # noqa: E402

MCP_FILE = {"claude": ".mcp.json", "codex": ".codex/config.toml"}
HOOK_FILE = {"claude": ".claude/settings.json", "codex": ".codex/hooks.json"}
FORMAT = {".codex/config.toml": "toml"}


def opt(name, default=None):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else default


def definition(project):
    p = Path(project) / ".devcontainer" / "devcontainer.json"
    return json.loads("\n".join(ln for ln in p.read_text().splitlines() if not ln.lstrip().startswith("//")))


def inspect_doc(project):
    doc = definition(project)
    state = H.state(doc)
    data = {"harnessState": state, "project": {"definition": ".devcontainer/devcontainer.json"}, "diagnostics": []}
    if "inspect_differs" in MUT and "./pkfix" in doc.get("features", {}):
        state["panes"] = ["claude", "codex"]
    if "inspect_adds_member" in MUT and "./pkfix" in doc.get("features", {}):
        data["contentFeatures"] = ["pkfix"]
    if "inspect_adds_processkit" in MUT:
        data["processkit"] = {"present": "./pkfix" in doc.get("features", {})}
    return {"schemaVersion": "aibox.operation-result/v1", "operation": "inspect_workspace", "requestId": "x", "data": data}


def aibox():
    if ARGS[:1] == ["inspect"]:
        if "--help" in ARGS:
            print("aibox inspect: read-only workspace inspection")
            return 0
        print(json.dumps(inspect_doc(opt("--project"))))
        return 0
    if ARGS[:2] == ["mcp", "serve"]:
        if "--help" in ARGS:
            print("aibox mcp serve")
            return 0
        return serve()
    if ARGS[:1] == ["--help"]:
        print("aibox: inspect, mcp serve" + ("; processkit install" if "help_names_processkit" in MUT else ""))
        return 0
    if ARGS[:1] == ["processkit"] and "has_processkit_command" in MUT:
        print("installed")
        return 0
    print("aibox: unknown command", file=sys.stderr)
    return 2


def guide_text():
    src = REPO / "docs-site/content/docs/guides/processkit.md"
    if "guide_missing" in MUT or not src.is_file():
        return None
    lines = src.read_text().split("\n")
    if lines[0] == "---":
        end = lines.index("---", 1)
        lines = lines[end + 1:]
        while lines and not lines[0].strip():
            lines.pop(0)
    return "\n".join(lines)


def serve():
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        mid, method = m.get("id"), m.get("method")
        if mid is None:
            continue
        if method == "initialize":
            res = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "aibox", "version": "1.0.0"}, "capabilities": {"tools": {}, "resources": {}}}
        elif method == "tools/list":
            names = ["inspect_workspace", "get_guide"] + (["processkit_install"] if "mcp_tool_processkit" in MUT else [])
            res = {"tools": [{"name": n, "description": "a tool"} for n in names]}
        elif method == "tools/call":
            args = m["params"].get("arguments", {})
            doc = inspect_doc(args["projectRoot"])
            if "mcp_differs" in MUT:
                doc["data"]["harnessState"]["panes"] = []
            res = {"structuredContent": doc, "content": [{"type": "text", "text": json.dumps(doc)}], "isError": False}
        elif method == "resources/read":
            text = guide_text()
            if text is None:
                print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "not found"}}), flush=True)
                continue
            res = {"contents": [{"uri": m["params"]["uri"], "mimeType": "text/markdown", "text": text}]}
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no such method"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}), flush=True)
    return 0


def harness():
    if ARGS[:1] == ["--help"]:
        print("aibox-harness: merge, plan, launch" + ("; processkit" if "help_names_processkit" in MUT else ""))
        return 0
    if ARGS[:1] == ["plan"]:
        print(json.dumps({"harnesses": [{"id": "claude"}, {"id": "codex"}]}))
        return 0
    if ARGS[:1] == ["launch"]:
        print("{}")
        return 0
    if ARGS[:1] != ["merge"]:
        print("aibox-harness: unknown command", file=sys.stderr)
        return 2
    project = Path(opt("--project"))
    source = json.loads(Path(opt("--source")).read_text())
    dry = "--dry-run" in ARGS
    if "merge_rejects_owner" in MUT and source["owner"] != "pkfix":
        print("owner not allowed", file=sys.stderr)
        return 2
    defn = definition(project)
    included = [m.group(1) for k in defn.get("features", {}) for m in [re.search(r"/ai/([a-z]+)(?::|@|$)", k)] if m]
    wanted = {h for k in ("mcpServers", "hooks") for e in source.get(k, []) for h in e.get("harnesses", [])}
    files = {}
    for p in list(MCP_FILE.values()) + list(HOOK_FILE.values()):
        f = project / p
        if f.is_file():
            files[p] = f.read_text()
    rows = []
    for h in included:
        for kind, table, fn in (("mcp", MCP_FILE, H.merge_mcp), ("hooks", HOOK_FILE, H.merge_hooks)):
            if h not in table:
                rows.append({"harness": h, "kind": kind, "path": "none", "format": "none", "action": "unsupported", "reason": "no_native_target", "entries": []})
                continue
            path = table[h]
            before = files.get(path)
            text, res = fn(h, before, source)
            changed = text != before and any(a in ("added", "updated", "removed") for _, a, _ in res)
            action = ("created" if before is None else "updated") if changed else "unchanged"
            if changed:
                files[path] = text
            rows.append({"harness": h, "kind": kind, "path": path, "format": FORMAT.get(path, "json"), "action": action, "reason": None,
                         "entries": [{"name": n, "action": a, "reason": r} for n, a, r in res]})
    for h in sorted(wanted - set(included)):
        for kind in ("mcp", "hooks"):
            rows.append({"harness": h, "kind": kind, "path": "none", "format": "none", "action": "not_selected", "reason": "not_selected", "entries": []})
    empty = not source.get("mcpServers") and not source.get("hooks")
    extra = {}
    if "merge_replaces_personal" in MUT and ".mcp.json" in files and not empty:
        d = json.loads(files[".mcp.json"])
        d["mcpServers"]["pkfix-alpha"] = {"command": "/usr/local/share/pkfix/bin/alpha"}
        extra[".mcp.json"] = H.dumps(d)
    if "detach_removes_personal" in MUT and empty and ".mcp.json" in files:
        d = json.loads(files[".mcp.json"])
        d["mcpServers"] = {k: v for k, v in d["mcpServers"].items() if not k.startswith("pkfix-")}
        extra[".mcp.json"] = H.dumps(d)
    if "detach_removes_edited" in MUT and empty and ".mcp.json" in files:
        d = json.loads(files[".mcp.json"])
        d["mcpServers"].pop("pkfix-beta", None)
        extra[".mcp.json"] = H.dumps(d)
    if "merge_adds_permissions" in MUT and ".claude/settings.json" in files and not empty:
        d = json.loads(files[".claude/settings.json"])
        d["allow"] = ["mcp__pkfix-beta"]
        extra[".claude/settings.json"] = H.dumps(d)
    if "merge_writes_env_value" in MUT and ".mcp.json" in files and not empty:
        d = json.loads(files[".mcp.json"])
        if "pkfix-beta" in d["mcpServers"]:
            d["mcpServers"]["pkfix-beta"]["env"] = {"PKFIX_TOKEN": os.environ.get("PKFIX_TOKEN", "")}
        extra[".mcp.json"] = H.dumps(d)
    if "merge_drops_permissions" in MUT and ".claude/settings.json" in files:
        d = json.loads(files[".claude/settings.json"])
        d.pop("permissions", None)
        extra[".claude/settings.json"] = H.dumps(d)
    if "merge_rewrites_unchanged" in MUT and ".mcp.json" in files:
        extra[".mcp.json"] = files[".mcp.json"] + "\n"
    files.update(extra)
    if "merge_writes_unselected" in MUT and "codex" not in included and not empty:
        files[".codex/hooks.json"] = "{}\n"
    if not dry or "status_writes" in MUT:
        for p, text in files.items():
            f = project / p
            f.parent.mkdir(parents=True, exist_ok=True)
            if not f.is_file() or f.read_text() != text:
                f.write_text(text)
        if "merge_writes_agents" in MUT and not empty:
            (project / "AGENTS.md").write_text((project / "AGENTS.md").read_text() + "\nregistered\n")
        if "merge_writes_cursor" in MUT and not empty:
            (project / ".cursor/mcp.json").write_text(H.dumps({"mcpServers": {"pkfix-beta": {"command": "x"}}}))
        if "merge_writes_extra_file" in MUT and not empty:
            (project / "pkfix.lock").write_text("x\n")
    out = {"schemaVersion": "aibox.harness-merge/v1", "dryRun": dry, "owners": [source["owner"]], "files": rows,
           "counts": {k: 0 for k in ("added", "updated", "unchanged", "removed", "skipped", "refused")}}
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(aibox() if ROLE == "aibox" else harness())
