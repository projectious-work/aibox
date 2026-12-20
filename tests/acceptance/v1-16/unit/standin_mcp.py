"""MCP server and inspect of the stand-in (see standin.py): the knowledge store is built from the docs-site pages and template directories of cfg.repo."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

PRODUCT_VERSION = "1.0.0"


def sha(b):
    return "sha256:" + hashlib.sha256(b).hexdigest()


def body_of(raw: bytes) -> str:
    t = raw.decode()
    if t.startswith("---\n"):
        end = t.index("\n---\n", 4)
        t = t[end + 5:]
    return t.lstrip("\n")


def build_store(repo: Path):
    cat = json.loads((repo / "docs/specs/guidance/v1/fixtures/catalog.golden.json").read_text())
    oi = json.loads((repo / "docs/specs/operator-interface/v4/interfaces.json").read_text())
    guides, templates, schemas = {}, {}, {}
    for g in cat["guides"]:
        raw = (repo / g["source"]).read_bytes()
        b = body_of(raw)
        guides[g["id"]] = {**g, "body": b, "sourceDigest": sha(raw)}
    for t in cat["templates"]:
        root = repo / oi["store"]["shipped"]["templates"][t["id"]]
        files = []
        for p in sorted(x for x in root.rglob("*") if x.is_file()):
            files.append({"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size, "sha256": sha(p.read_bytes()), "text": p.read_text()})
        templates[t["id"]] = {**t, "files": files, "sourceDigest": sha(json.dumps([[f["path"], f["sha256"]] for f in files]).encode())}
    for n, rel in oi["store"]["shipped"]["schemas"].items():
        schemas[n] = (repo / ("docs/" + rel.replace("spec/", "specs/", 1) if rel.startswith("spec/") else rel)).read_bytes()  # the frozen file names the layout of its freeze
    return guides, templates, schemas


def mime(path):
    return {".json": "application/json", ".md": "text/markdown", ".sh": "text/x-shellscript"}.get(os.path.splitext(path)[1], "text/plain")


def jdump(x):
    return json.dumps(x, indent=2, ensure_ascii=False) + "\n"


class Store:
    def __init__(self, repo, context):
        self.repo, self.context = repo, context
        self.g, self.t, self.s = build_store(repo)
        self.meta = lambda d: {"productVersion": PRODUCT_VERSION, "storeVersion": "v1", "sourceDigest": d}

    def guide_index(self):
        return {"schemaVersion": "aibox.guide-index/v1", "storeVersion": "v1", "product": {"name": "aibox", "version": PRODUCT_VERSION},
                "topics": [{"id": i, "title": g["title"], "summary": g["summary"], "uri": f"aibox://guides/v1/{i}", "appliesTo": g["appliesTo"], "sourcePath": g["source"],
                            "sourceDigest": g["sourceDigest"], "bytes": len(g["body"].encode()), "publicPath": g["publicPath"], "related": g["related"]} for i, g in sorted(self.g.items())]}

    def template_index(self):
        return {"schemaVersion": "aibox.template-index/v1", "storeVersion": "v1", "product": {"name": "aibox", "version": PRODUCT_VERSION},
                "templates": [{"id": i, "title": t["title"], "summary": t["summary"], "uri": f"aibox://templates/v1/{i}", "appliesTo": t["appliesTo"], "sourcePath": t["source"],
                               "sourceDigest": t["sourceDigest"], "bytes": sum(f["bytes"] for f in t["files"]),
                               "files": [{"path": f["path"], "bytes": f["bytes"], "sha256": f["sha256"]} for f in t["files"]], "relatedGuide": t["relatedGuide"]} for i, t in sorted(self.t.items())]}

    def product(self):
        tools = ["get_guide", "get_template"] if self.context == "knowledge" else []
        return {"schemaVersion": "aibox.product/v1", "product": "aibox", "productVersion": PRODUCT_VERSION, "storeVersion": "v1", "context": self.context,
                "protocolVersions": ["2025-06-18", "2025-11-25"], "tools": tools, "resources": ["aibox://guides/v1/index", "aibox://product/v1", "aibox://templates/v1/index"],
                "site": "https://projectious-work.github.io/aibox/v1.x/", "repository": "https://github.com/projectious-work/aibox"}

    def listing(self):
        out = [("aibox://product/v1", "application/json", "product"), ("aibox://guides/v1/index", "application/json", "guide-index"), ("aibox://templates/v1/index", "application/json", "template-index")]
        out += [(f"aibox://guides/v1/{i}", "text/markdown", i) for i in self.g] + [(f"aibox://templates/v1/{i}", "application/json", i) for i in self.t]
        out += [(f"aibox://schemas/v1/{i}", "application/schema+json", i) for i in self.s]
        return [{"uri": u, "name": n, "mimeType": m} for u, m, n in sorted(out)]

    def read(self, uri):
        m = re.fullmatch(r"aibox://(product|guides|templates|schemas)/v(\d+)(?:/([a-z][a-z0-9-]*|index))?(?:/(.+))?", uri)
        if re.fullmatch(r"aibox://[a-z]+/v\d+/[a-z0-9-]+", uri) and uri.split("/")[2] not in ("product", "guides", "templates", "schemas"):
            raise Err(-32002, "invalid_input", uri)
        bad = re.search(r"\.\.|//.*//|%|[?#@]|/\.(/|$)|/$", uri[8:]) or len(uri) > 200 or (m and m.group(3) and len(m.group(3)) > 64)
        if not m or bad or uri != uri.lower() and m.group(1) != "templates" or (m.group(4) and m.group(1) != "templates"):
            raise Err(-32602, "invalid_input", uri)
        kind, ver, idv, sub = m.groups()
        if kind == "product":
            return [{"uri": uri, "mimeType": "application/json", "text": jdump(self.product()), "_meta": self.meta(sha(jdump(self.product()).encode()))}]
        if ver != "1":
            raise Err(-32002, "unknown_version", uri)
        if kind == "guides":
            if idv == "index":
                txt = jdump(self.guide_index())
                return [{"uri": uri, "mimeType": "application/json", "text": txt, "_meta": self.meta(sha(txt.encode()))}]
            g = self.g.get(idv)
            if not g:
                raise Err(-32002, "unknown_topic", uri)
            return [{"uri": uri, "mimeType": "text/markdown", "text": g["body"], "_meta": self.meta(g["sourceDigest"])}]
        if kind == "templates":
            if idv == "index":
                txt = jdump(self.template_index())
                return [{"uri": uri, "mimeType": "application/json", "text": txt, "_meta": self.meta(sha(txt.encode()))}]
            t = self.t.get(idv)
            if not t:
                raise Err(-32002, "unknown_template", uri)
            if sub:
                f = next((f for f in t["files"] if f["path"] == sub), None)
                if not f:
                    raise Err(-32002, "unknown_template", uri)
                return [{"uri": uri, "mimeType": mime(sub), "text": f["text"], "_meta": self.meta(f["sha256"])}]
            return [{"uri": f"{uri}/{f['path']}", "mimeType": mime(f["path"]), "text": f["text"], "_meta": self.meta(f["sha256"])} for f in t["files"]]
        if idv == "index" or idv not in self.s:
            raise Err(-32602 if idv == "index" else -32002, "invalid_input" if idv == "index" else "unknown_schema", uri)
        b = self.s[idv]
        return [{"uri": uri, "mimeType": "application/schema+json", "text": b.decode(), "_meta": self.meta(sha(b))}]


class Err(Exception):
    def __init__(self, code, data_code, uri):
        self.code, self.data_code, self.uri = code, data_code, uri


def inspect(argv, repo, digest_of):
    root = os.getcwd()
    for i, a in enumerate(argv):
        if a == "--project":
            root = argv[i + 1]
    cid = os.environ.get("DR16_CASE")
    cfg, findings = [], []
    if cid:
        f = json.loads((repo / "docs/specs/doctor/v1/fixtures/cases" / f"{cid}.json").read_text())["facts"]
        cfg = (f.get("settings") or {}).get("effectiveConfig", [])
        findings = [{"code": c} for c in f.get("harnessFindings", [])]
    env = {"schemaVersion": "aibox.operation-result/v1", "operation": "inspect_workspace", "requestId": "i1", "actors": {"initiator": "cli", "executor": "aibox"},
           "target": {"scope": "local", "workspaceRoot": root}, "inputDigest": digest_of(root), "outcome": "succeeded", "changedResources": [], "warnings": [], "evidence": [],
           "data": {"configuration": cfg, "harnessState": {"findings": findings}}}
    sys.stdout.write(json.dumps(env) + "\n")
    sys.exit(0)


def serve(argv, repo, do_doctor, parse, mut):
    ctx = "knowledge"
    pol = None
    for i, a in enumerate(argv):
        if a == "--context":
            ctx = argv[i + 1]
        if a == "--policy":
            pol = argv[i + 1]
    reg = json.loads((repo / f"docs/specs/operator-interface/v4/fixtures/registry/{ctx}.json").read_text())
    store = Store(repo, ctx)
    if "wrong_title" in mut:
        for g in store.g.values():
            g["title"] += "!"
    if "fm_in_body" in mut:
        for g in store.g.values():
            g["body"] = "---\ntitle: x\n---\n" + g["body"]
    if "bad_meta" in mut:
        store.meta = lambda d: {"productVersion": PRODUCT_VERSION, "storeVersion": "v1", "sourceDigest": "sha256:" + "0" * 64}
    if "sidebar_listed" in mut:
        store.g["sidebar"] = dict(store.g["start"], id="sidebar")
    tools = [{"name": t["name"], "description": t["description"], "annotations": t["annotations"], "inputSchema": {"type": "object"}} for t in reg["tools"]]
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "id" not in m:
            continue
        rid, meth, p = m["id"], m.get("method"), m.get("params") or {}

        def reply(res=None, err=None):
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, **({"result": res} if err is None else {"error": err})}) + "\n")
            sys.stdout.flush()
        if meth == "initialize":
            reply({"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}}, "serverInfo": {"name": "aibox", "version": PRODUCT_VERSION}})
        elif meth == "tools/list":
            reply({"tools": tools})
        elif meth == "resources/list":
            reply({"resources": store.listing()})
        elif meth == "resources/templates/list":
            reply({"resourceTemplates": [{"uriTemplate": "aibox://guides/v1/{topic}", "name": "guides", "mimeType": "text/markdown"},
                                         {"uriTemplate": "aibox://templates/v1/{template}", "name": "templates", "mimeType": "application/json"},
                                         {"uriTemplate": "aibox://schemas/v1/{name}", "name": "schemas", "mimeType": "application/schema+json"}]})
        elif meth == "resources/read":
            try:
                reply({"contents": store.read(p.get("uri", ""))})
            except Err as e:
                reply(err={"code": e.code, "message": "resource not found" if e.code == -32002 else "invalid uri", "data": {"code": e.data_code, "uri": e.uri[:256]}})
        elif meth == "tools/call":
            n, a = p.get("name"), p.get("arguments") or {}
            if n in ("get_guide", "get_template"):
                kind = "guide" if n == "get_guide" else "template"
                try:
                    if kind == "guide":
                        c = store.read(f"aibox://guides/v1/{a.get('topic')}")[0]
                        data = {"topic": a["topic"], "storeVersion": "v1", "productVersion": PRODUCT_VERSION, "title": store.g[a["topic"]]["title"], "mimeType": "text/markdown", "text": c["text"],
                                "sourceDigest": c["_meta"]["sourceDigest"], "related": store.g[a["topic"]]["related"]}
                    else:
                        t = store.t[a["template"]]
                        data = {"template": a["template"], "storeVersion": "v1", "productVersion": PRODUCT_VERSION, "title": t["title"],
                                "files": [{"path": f["path"], "mimeType": mime(f["path"]), "text": f["text"], "sha256": f["sha256"]} for f in t["files"]], "sourceDigest": t["sourceDigest"], "relatedGuide": t["relatedGuide"]}
                    res = {"schemaVersion": "aibox.knowledge-result/v1", "kind": kind, "outcome": "succeeded", "warnings": [], "data": data}
                    err = False
                except (Err, KeyError):
                    res = {"schemaVersion": "aibox.knowledge-result/v1", "kind": kind, "outcome": "failed", "warnings": [],
                           "error": {"code": "unknown_topic" if kind == "guide" else "unknown_template", "category": "not_found", "message": "unknown", "retryable": False, "nextAction": "read_guide"}}
                    err = True
                reply({"content": [{"type": "text", "text": json.dumps(res)}], "structuredContent": res, "isError": err})
            elif n in ("check_workspace", "check_environment"):
                argv2 = ["--context", "local" if n == "check_workspace" else "operator", "--project", a.get("projectRoot", ""), "--request-id", a.get("requestId", "m")]
                if not os.path.isabs(a.get("projectRoot", "x")) or set(a) - {"requestId", "projectRoot", "checks", "configPath", "expectedInputDigest", "offline", "runtimeContext"}:
                    code, env = 2, {"schemaVersion": "aibox.operation-result/v1", "operation": n, "requestId": a.get("requestId", "m"), "actors": {"initiator": "mcp", "executor": "aibox"}, "outcome": "failed",
                                    "changedResources": [], "warnings": [], "evidence": [], "error": {"code": "invalid_input", "category": "invalid_input", "message": "bad request", "retryable": False, "nextAction": "edit_configuration"}}
                else:
                    for c in a.get("checks") or []:
                        argv2 += ["--check", c]
                    if a.get("expectedInputDigest"):
                        argv2 += ["--expected-input-digest", a["expectedInputDigest"]]
                    if a.get("offline") is False:
                        argv2.append("--online")
                    if n == "check_environment":
                        argv2 += ["--runtime-context", a.get("runtimeContext", "fake"), "--policy", pol or ""]
                    code, env = do_doctor(argv2)
                    env["actors"] = {"initiator": "mcp", "executor": "aibox"}
                reply({"content": [{"type": "text", "text": json.dumps(env)}], "structuredContent": env, "isError": env["outcome"] != "succeeded" or ("iserror_failed" in mut and any(f["status"] == "failed" for f in (env.get("data") or {}).get("findings", [])))})
            else:
                reply(err={"code": -32602, "message": "unknown tool", "data": {"code": "invalid_input"}})
        else:
            reply(err={"code": -32601, "message": "method not found"})
