#!/usr/bin/env python3
"""A mock `aibox` for the unit tests of the knowledge journeys: `mcp serve --context knowledge` over the
fixture store (with AIBOX_TEST_KNOWLEDGE_STORE) or a store shaped like the shipped one, and the generator
(`go run ./internal/knowledge/cmd/storegen`) built on the reference of v109/knowledge_ref.py.

MOCK_BREAK=<name> makes one behaviour wrong so a test can prove the journey notices it."""
import json, os, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import v109  # noqa
from v109 import contract as C, knowledge_ref as K

BREAK = os.environ.get("MOCK_BREAK", "")
PV = "1.0.0-fixture"


def build_store():
    fx = os.environ.get("AIBOX_TEST_KNOWLEDGE_STORE")
    if fx:
        root = Path(fx)
        src = json.loads((root / "source.json").read_text())
        return root, src, PV
    tmp = Path(tempfile.mkdtemp())
    K.copy_store(tmp)
    sh = C.INTERFACES["store"]["shipped"]
    src = {"guides": [], "templates": [], "schemas": []}
    for g in sh["guides"]:
        p = tmp / "docs-site/content/docs" / f"{g}.md"
        p.write_text(f"# {g.title()}\n\n" + "".join(f"## {s}\n\nx\n\n" for s in C.INTERFACES["store"]["guideSections"]))
        src["guides"].append({"id": g, "title": g.title(), "summary": "s", "appliesTo": ">=1.0.0-0 <2.0.0", "source": p.relative_to(tmp).as_posix(), "publicPath": f"/docs/{g}/", "related": []})
    for t in sh["templates"]:
        shutil_copy(tmp / "templates/src/gamma", tmp / "templates/src" / t)
        src["templates"].append({"id": t, "title": t.title(), "summary": "s", "appliesTo": ">=1.0.0-0 <2.0.0", "source": f"templates/src/{t}", "relatedGuide": "start"})
    for n, rel in sh["schemas"].items():
        p = tmp / "schemas" / f"{n}.json"
        p.write_bytes((C.REPO / rel).read_bytes())
        src["schemas"].append({"id": n, "title": n, "summary": "s", "appliesTo": ">=1.0.0-0 <2.0.0", "source": f"schemas/{n}.json"})
    return tmp, src, "1.0.0"


def shutil_copy(a, b):
    import shutil
    shutil.copytree(a, b)


def mime(path):
    return {".json": "application/json", ".md": "text/markdown", ".sh": "text/x-shellscript"}.get(os.path.splitext(path)[1], "text/plain")


def serve():
    rec = os.environ.get("AIBOX_TEST_FILE_ACCESS_LOG")
    if rec:
        open(rec, "w").write("r\t/proc/self/maps\n")
    root, src, pv = build_store()
    out = K.generate(root, src, pv)
    gi, ti = json.loads(out["guide-index.json"]), json.loads(out["template-index.json"])
    res = {}
    meta = lambda dig: {"productVersion": pv, "storeVersion": "v1", "sourceDigest": dig}
    prod = dict(C.load(C.FIX / "knowledge/product.knowledge.json")); prod["productVersion"] = pv
    res["aibox://product/v1"] = [{"uri": "aibox://product/v1", "mimeType": "application/json", "text": json.dumps(prod)}]
    res["aibox://guides/v1/index"] = [{"uri": "aibox://guides/v1/index", "mimeType": "application/json", "text": out["guide-index.json"].decode()}]
    res["aibox://templates/v1/index"] = [{"uri": "aibox://templates/v1/index", "mimeType": "application/json", "text": out["template-index.json"].decode()}]
    for t in gi["topics"]:
        res[t["uri"]] = [{"uri": t["uri"], "mimeType": "text/markdown", "text": out[f"guide-{t['id']}.md"].decode(), "_meta": meta(t["sourceDigest"])}]
    for t in ti["templates"]:
        res[t["uri"]] = [{"uri": f"{t['uri']}/{f['path']}", "mimeType": mime(f["path"]), "text": out[f"template-{t['id']}/{f['path']}"].decode(), "_meta": {"sha256": f["sha256"]}} for f in t["files"]]
        for f, e in zip(t["files"], res[t["uri"]]):
            res[e["uri"]] = [e]
    schemas = {}
    for s in src["schemas"]:
        m = json.loads(out[f"schema-{s['id']}.meta.json"])
        u = m["uri"]
        res[u] = [{"uri": u, "mimeType": "application/schema+json", "text": out[f"schema-{s['id']}.json"].decode(), "_meta": meta(m["sourceDigest"])}]
        schemas[s["id"]] = 1
    ids = {"guides": {t["id"] for t in gi["topics"]}, "templates": {t["id"] for t in ti["templates"]}, "schemas": set(schemas)}
    listed = sorted((u for u in res if u.count("/") and not u.endswith("/index") and len(u.split("/")) <= 5 and not (u.startswith("aibox://templates/v1/") and u.count("/") > 4)))
    lres = [{"uri": u, "name": u, "mimeType": res[u][0]["mimeType"] if len(res[u]) == 1 else "application/json"} for u in sorted(set(listed) | {"aibox://guides/v1/index", "aibox://templates/v1/index"})]
    if BREAK == "unsorted":
        lres.reverse()

    def err(rid, code, dcode, uri=""):
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": "x", "data": {"code": dcode, "uri": uri[:256]}}}

    def kres(kind, ok, data=None, code=None, msg=""):
        if ok:
            return {"schemaVersion": "aibox.knowledge-result/v1", "kind": kind, "outcome": "succeeded", "warnings": [], "data": data}
        return {"schemaVersion": "aibox.knowledge-result/v1", "kind": kind, "outcome": "failed", "warnings": [],
                "error": {"code": code, "category": "invalid_input", "message": msg, "retryable": False, "nextAction": "read_guide"}}

    import re
    for line in sys.stdin:
        m = json.loads(line)
        rid, meth, p = m.get("id"), m.get("method"), m.get("params") or {}
        if rid is None:
            continue
        def send(x): sys.stdout.write(json.dumps(x) + "\n"); sys.stdout.flush()
        if meth == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2025-11-25", "serverInfo": {"name": "aibox", "version": "1"}, "capabilities": {"tools": {}, "resources": {}}}})
        elif meth == "resources/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"resources": lres}})
        elif meth == "resources/templates/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"resourceTemplates": [
                {"uriTemplate": "aibox://guides/v1/{topic}", "name": "g", "mimeType": "text/markdown"},
                {"uriTemplate": "aibox://templates/v1/{template}", "name": "t", "mimeType": "application/json"},
                {"uriTemplate": "aibox://schemas/v1/{name}", "name": "s", "mimeType": "application/schema+json"}]}})
        elif meth == "resources/read":
            u = p["uri"]
            if u in res:
                c = res[u]
                if BREAK == "meta" and "_meta" in c[0]:
                    c = [{k: v for k, v in c[0].items() if k != "_meta"}]
                send({"jsonrpc": "2.0", "id": rid, "result": {"contents": c}})
                continue
            mm = re.fullmatch(r"aibox://(guides|templates|schemas)/(v\d+)/([a-z][a-z0-9]*(-[a-z0-9]+)*)", u)
            mt = re.fullmatch(r"aibox://(templates)/(v\d+)/([a-z][a-z0-9]*(-[a-z0-9]+)*)/(.+)", u)
            if mm and (mm[3] == "index" or len(mm[3]) > 64) or not (mm or mt) and u.startswith("aibox://") and u.split("/")[2] in ("guides", "templates", "schemas"):
                send(err(rid, -32602, "invalid_input", u)); continue
            if u.startswith("aibox://") and u.split("/")[2] not in ("guides", "templates", "schemas", "product"):
                send(err(rid, -32002, "invalid_input", u)); continue
            if not (mm or mt):
                send(err(rid, -32602, "invalid_input", u)); continue
            mm = mm or mt
            if mm[2] != "v1":
                send(err(rid, -32002, "unknown_version", u)); continue
            kind = {"guides": "unknown_topic", "templates": "unknown_template", "schemas": "unknown_schema"}[mm[1]]
            send(err(rid, -32002, kind, u))
        elif meth == "tools/call":
            n, a = p["name"], p.get("arguments", {})
            key = "topic" if n == "get_guide" else "template"
            if set(a) - {key, "version"} or key not in a or not re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", str(a[key])) or len(a[key]) > 64 or not re.fullmatch(r"v\d+", a.get("version", "v1")):
                send(err(rid, -32602, "invalid_input")); continue
            if n == "get_guide":
                if a.get("version", "v1") != "v1":
                    env = C.fixture("knowledge/get-guide-unknown-version.json")
                elif a["topic"] not in ids["guides"]:
                    env = C.fixture("knowledge/get-guide-unknown-topic.json")
                    if a["topic"] != "zeta":
                        env["error"]["message"] = env["error"]["message"].replace("zeta", a["topic"])
                else:
                    t = next(x for x in gi["topics"] if x["id"] == a["topic"])
                    env = kres("guide", True, {"topic": t["id"], "storeVersion": "v1", "productVersion": pv, "title": t["title"], "mimeType": "text/markdown",
                                                "text": out[f"guide-{t['id']}.md"].decode(), "sourceDigest": t["sourceDigest"], "related": t["related"]})
            else:
                if a.get("version", "v1") != "v1" or a["template"] not in ids["templates"]:
                    env = C.fixture("knowledge/get-template-unknown.json")
                else:
                    t = next(x for x in ti["templates"] if x["id"] == a["template"])
                    env = kres("template", True, {"template": t["id"], "storeVersion": "v1", "productVersion": pv, "title": t["title"],
                                                  "files": [{"path": f["path"], "mimeType": mime(f["path"]), "text": out[f"template-{t['id']}/{f['path']}"].decode(), "sha256": f["sha256"]} for f in t["files"]],
                                                  "sourceDigest": t["sourceDigest"], **({"relatedGuide": t["relatedGuide"]} if t.get("relatedGuide") else {})})
            if BREAK == "iserror":
                env["outcome"] = env["outcome"]
            send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": json.dumps(env)}], "structuredContent": env, "isError": env["outcome"] == "failed" and BREAK != "iserror"}})
        else:
            send(err(rid, -32601, "invalid_input"))


def storegen(argv):
    a = dict(zip(argv[::2], argv[1::2]))
    mode = "check" if "--check" in a else "generate"
    root = Path(a["--root"]); src = json.loads(Path(a["--source"]).read_text()); pv = a["--product-version"]
    r = K.first_reason(root, src, pv, Path(a["--check"]) if mode == "check" else None)
    if r:
        sys.stderr.write(f"storegen: failed: {r}\n"); return 1
    if mode == "generate":
        for n, d in K.generate(root, src, pv).items():
            p = Path(a["--out"]) / n; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(d)
        (Path(a["--out"]) / "schema-list.json").write_bytes(b"[]\n")      # the ninth file of the product's output (D28)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["mcp"]:
        serve()
    elif sys.argv[1:5] == ["run", "-tags", "aibox_testseams", "./internal/knowledge/cmd/storegen"]:
        sys.exit(storegen(sys.argv[5:]))
    else:
        sys.exit(2)
