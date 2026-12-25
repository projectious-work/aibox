"""Contract checks of operator-interface@v1 (V1-09): schemas, fixtures, goldens, log windows, parity cases, traceability."""
import json, re, hashlib, os
from jsonschema import Draft202012Validator, FormatChecker
from spec_paths import frozen_path, OPERATOR_INTERFACE as root, ENVIRONMENT_LIFECYCLE as LC, ENVIRONMENT_LIFECYCLE_V4 as LC4, SETTINGS_AND_LOGGING as SL, REPO
import operator_interface_reader as oi_reader

def run(root=root, v2=False):
    ver = root.name if v2 else 'v1'  # v2 or v3; the V1-12 operator-interface@v3 is the minimal companion of terminal-workspace@v2
    load = lambda p: json.loads((p if hasattr(p, 'read_text') else root / p).read_text())
    text = lambda p: (root / p).read_text()
    iface = load("interfaces.json"); idx = load("fixtures/INDEX.json")
    sch = {p.name: load(p) for p in (root / "schemas").glob("*.schema.json")}
    assert set(sch) - ({"inspect-result.schema.json"} if ver in ("v6", "v7") else set()) == {"operation-result.schema.json", "guide-index.schema.json", "template-index.schema.json", "product-resource.schema.json", "store-source.schema.json", "knowledge-result.schema.json", "registry.schema.json", "parity-case.schema.json", "protocol-transcript.schema.json", "cli-case.schema.json", "host-evidence.schema.json", "oi-scenario.schema.json"}, sorted(sch)
    val = {}
    for n, s in sch.items():
        Draft202012Validator.check_schema(s)
        prefix = "docs/specs" if ver in ("v5", "v6", "v7") else "spec"  # v5 carries the layout of the standards v3 (V1-16 triage OI-S4); the frozen versions keep the former prefix
        assert s["$id"] == "https://github.com/projectious-work/aibox/blob/main/%s/operator-interface/%s/schemas/" % (prefix, ver) + n, n
        val[n] = Draft202012Validator(s, format_checker=FormatChecker())
    cnt = 0
    def ok(n, doc, valid=True, what=""):
        nonlocal cnt
        errs = [e.message for e in val[n].iter_errors(doc)]
        assert bool(errs) != valid, (n, what, valid, errs[:2])
        cnt += 1
    V = idx["valid"]
    for rel in V["results"]: ok("operation-result.schema.json", load(rel), True, rel)
    for rel in V["invalidResults"]: ok("operation-result.schema.json", load(rel), False, rel)
    for rel in V["registry"]: ok("registry.schema.json", load(rel), True, rel)
    for rel in V["knowledgeResults"]: ok("knowledge-result.schema.json", load(rel), True, rel)
    for rel in V["invalidKnowledgeResults"]: ok("knowledge-result.schema.json", load(rel), False, rel)
    for rel in V["transcripts"]: ok("protocol-transcript.schema.json", load(rel), True, rel)
    for rel in V["scenarios"]: ok("oi-scenario.schema.json", load(rel), True, rel)
    for rel in V["cliCases"]:
        for c in load(rel): ok("cli-case.schema.json", c, True, c["id"])
    for rel in V["parityCases"]:
        for c in load(rel): ok("parity-case.schema.json", c, True, c["id"])
    for rel in V["evidence"]: ok("host-evidence.schema.json", load(rel))
    for rel in V["invalidEvidence"]: ok("host-evidence.schema.json", load(rel), False, rel)
    ok("store-source.schema.json", load("fixtures/store/source.json"))
    ok("guide-index.schema.json", load("fixtures/store/golden/guide-index.json"))
    ok("template-index.schema.json", load("fixtures/store/golden/template-index.json"))
    ok("product-resource.schema.json", load("fixtures/knowledge/product.knowledge.json"))
    # negative checks that prove the schemas bite
    bad = load("fixtures/parity/cases.json")[0]; bad2 = dict(bad); bad2.pop("cli"); ok("parity-case.schema.json", bad2, False, "cli missing without adapterOnly")
    pr = load("fixtures/knowledge/product.knowledge.json"); pr["protocolVersions"] = ["2025-06-18", "2025-11-25", "2026-07-28"]; ok("product-resource.schema.json", pr, False, "three versions")
    # policy against the lifecycle schema
    lcpol = Draft202012Validator(load(LC / "schemas/operator-policy.schema.json"), format_checker=FormatChecker())
    assert not list(lcpol.iter_errors(load("fixtures/policy/operator-policy.logs.json")))
    # ---- results semantics
    for rel in V["results"]:
        r = load(rel)
        if r["operation"] == "read_logs" and "data" in r: assert r["data"]["returned"] == len(r["data"]["entries"]), rel
    # target / digest rule (readLogs.targetAndDigest)
    def res(n): return load(f"fixtures/results/{n}")
    assert "target" not in res("r11-logs-busy.json") and "inputDigest" not in res("r11-logs-busy.json")
    assert "inputDigest" not in res("r05-logs-runtime-not-authorized.json") and "resourceId" not in res("r05-logs-runtime-not-authorized.json")["target"]
    for n in ("r06-logs-runtime-input-changed.json", "r07-logs-runtime-identity-changed.json"):
        r = res(n); assert "inputDigest" in r and "resourceId" not in r["target"], n
    for n in ("r08-logs-cancelled.json", "r09-logs-timed-out.json", "r12-logs-child-failed.json", "r04-logs-runtime-succeeded.json"):
        assert "resourceId" in res(n)["target"], n
    if ver in ("v6", "v7"):
        for rel in V["inspectResults"]: ok("inspect-result.schema.json", load(rel), True, rel)
        for rel in V["invalidInspectResults"]: ok("inspect-result.schema.json", load(rel), False, rel)
        # the schema is that of harness-state@v2 with the entries of credential-transfer@v3, and nothing else differs
        got = load("schemas/inspect-result.schema.json"); want = load(REPO / "docs/specs/harness-state/v2/schemas/operation-result.schema.json")
        entries = load(REPO / "docs/specs/credential-transfer/v3/schemas/credential-delivery.schema.json")
        want["$id"], want["title"] = got["$id"], got["title"]
        want["$defs"]["inspect_workspace"]["properties"]["credentialDelivery"] = {k: v for k, v in entries.items() if k not in ("$schema", "$id", "title", "description")}
        assert got == want, "inspect-result differs from harness-state@v2 beyond the credentialDelivery entries"
        assert next(o for o in iface["operations"] if o["operation"] == "inspect_workspace")["schemaInForce"] == "schemas/inspect-result.schema.json of this version"
        for n in ("hook-refused", "hook-allowed"):
            assert not list(lcpol.iter_errors(load(f"fixtures/policy/operator-policy.{n}.json"))), n
        g = [load(f"fixtures/policy/operator-policy.{n}.json")["grants"][0] for n in ("hook-refused", "hook-allowed")]
        assert "allowHostHooks" not in g[0] and g[1] == dict(g[0], allowHostHooks=True), "the hook grants differ in allowHostHooks only"
    # ---- error codes: agreement with the schema, operation-core and environment-lifecycle
    codes = iface["errors"]["codes"]
    assert set(codes) == set(sch["operation-result.schema.json"]["properties"]["error"]["properties"]["code"]["enum"])
    oc = load(REPO / "docs/specs/operation-core/v1/interfaces.json")["errors"]["codes"]
    lcc = load(LC / "interfaces.json")["errors"]["codes"]
    diff = iface["errors"]["differsFromLifecycle"]
    ctr = iface["errors"]["origin"]
    covered = set(ctr) - {"others"} | set(ctr["others"])
    assert covered == set(codes), set(codes) ^ covered
    for c, d in codes.items():
        assert d["category"] == (oc.get(c) or lcc.get(c) or d)["category"], c
        if c in oc:
            assert (oc[c]["retryable"], oc[c]["nextAction"], oc[c]["exit"]) == (d["retryable"], d["nextAction"], d["exit"]), c
        if c in lcc:
            l = lcc[c]
            same = (l["retryable"] == d["retryable"] and l["nextAction"] == d["nextAction"] and set(d["outcomes"]) == set(l["outcomes"]) and l["exit"] == d["exit"])
            if c in diff: assert not same, ("listed as different but equal", c)
            else: assert same or c in oc, ("differs but not listed", c, l, d)
    assert set(diff) == {"busy", "child_failed", "internal_error", "operation_timeout", "operation_cancelled"}
    # allOf rules of the result schema carry retryable and nextAction per code
    rules = {}
    for r in sch["operation-result.schema.json"]["allOf"]:
        try: code = r["if"]["properties"]["error"]["properties"]["code"]["const"]
        except Exception: continue
        e = r["then"]["properties"]["error"]["properties"]; rules[code] = (e["category"]["const"], e["retryable"]["const"], e["nextAction"]["const"])
    for c, d in codes.items():
        if c in rules: assert rules[c] == (d["category"], d["retryable"], d["nextAction"]), c
    # ---- log windows are recomputed by the reference reader
    ev = Draft202012Validator(load(SL / "schemas/log-event.schema.json"), format_checker=FormatChecker())
    files = [text("fixtures/logs/aibox.log"), text("fixtures/logs/aibox.log.1")]
    exp = load("fixtures/logs/expected.json")
    for c in exp["cases"]:
        w = oi_reader.read_window(files, exp["currentRequestId"], c["tailLines"], c.get("since"), ev)
        got = [json.loads(e["line"])["requestId"] for e in w["entries"]]
        assert got == c["expectRequestIds"], (c["id"], got)
        assert w["truncated"] == c["truncated"] and w["skipped"] == c["skippedLines"], c["id"]
        assert (["lines"] if w["truncated"] else []) == c["truncatedBy"]
        if "expectCount" in c: assert len(got) == c["expectCount"], c["id"]
        assert "ghp_" not in "".join(e["text"] for e in w["entries"]), c["id"]
    # skipped lines by an independent count of the files
    allw = oi_reader.read_window(files, "NONE", 1000, None, ev)
    indep = 0
    for t in files:
        parts = t.split("\n"); last = parts.pop(); ls = parts + ([last] if last else [])
        for i, ln in enumerate(ls):
            unterminated = (i == len(ls) - 1 and last != "")
            try: o = json.loads(ln); good = not list(ev.iter_errors(o)) and not unterminated
            except Exception: good = False
            indep += 0 if good else 1
    assert indep == exp["cases"][0]["skippedLines"] == allw["skipped"], (indep, allw["skipped"])
    w7 = [e for e in oi_reader.read_window(files, exp["currentRequestId"], 100, None, ev)["entries"] if json.loads(e["line"])["requestId"] == exp["canary"]["requestId"]]
    assert len(w7) == 1 and exp["canary"]["mustContain"] in w7[0]["text"] and exp["canary"]["mustNotContain"] not in w7[0]["text"]
    assert "ghp_" in w7[0]["line"], "the fixture must hold the unredacted canary"
    cb = exp["cutBoundary"]
    cw = oi_reader.read_window([text(cb["files"][0])], cb["currentRequestId"], cb["tailLines"], None, ev)
    assert len(cw["entries"]) == cb["expectEntries"] and len(cw["entries"][0]["text"]) == cb["expectTextLength"] and cb["mustContain"] in cw["entries"][0]["text"] and cb["mustNotContain"] not in cw["entries"][0]["text"] and cw["skipped"] == cb["skippedLines"]
    naive = cw["entries"][0]["line"][:4096]
    assert "ghp_" in naive and not re.search(oi_reader.SHAPES[0], naive)
    # results r01 and r02 are derived from the same window
    for rn, tail in (("r01-logs-local-succeeded.json", 100), ("r02-logs-local-truncated.json", 5)):
        r = res(rn); w = oi_reader.read_window(files, "CURRENT", tail, None, ev)
        assert [e["text"] for e in r["data"]["entries"]] == [e["text"] for e in w["entries"]], rn
        assert r["data"]["truncated"] == w["truncated"] and r["data"]["skippedLines"] == w["skipped"], rn
    # ---- split canary through the runtime source (R3)
    sp = load("fixtures/scenarios/oi-logs-runtime-split.json")
    line = sp["logsCall"]["stdout"].rstrip("\n").split(" ", 1)[1]
    assert "\x1b[31m" in line and not re.search(oi_reader.SHAPES[0], oi_reader.redact(line)) and "ghp_" in line
    got = oi_reader.process_line(line)
    r15 = res("r15-logs-runtime-split-canary.json")
    assert r15["data"]["entries"][0]["text"] == got and len(got) == 4096 and "ghp_" not in got and "[redacted]" in got
    if ver in ("v6", "v7"):
        # v6: a secret that a format character (Cf) splits is redacted by the first step of entry.order
        sc = exp["formatSplit"]
        raw = text(sc["files"][0]).rstrip("\n")
        assert "\u200b" in raw and "ghp_" in oi_reader.process_line(raw), "without the first step the token stays"
        fw = oi_reader.read_window([text(sc["files"][0])], sc["currentRequestId"], sc["tailLines"], None, ev, format_step=True)
        assert len(fw["entries"]) == sc["expectEntries"] and sc["mustContain"] in fw["entries"][0]["text"] and sc["mustNotContain"] not in fw["entries"][0]["text"] and "\u200b" not in fw["entries"][0]["text"]
        for c in exp["cases"]:  # the new step changes no earlier window
            a = oi_reader.read_window(files, exp["currentRequestId"], c["tailLines"], c.get("since"), ev)
            b = oi_reader.read_window(files, exp["currentRequestId"], c["tailLines"], c.get("since"), ev, format_step=True)
            assert [e["text"] for e in a["entries"]] == [e["text"] for e in b["entries"]], c["id"]
    old = oi_reader.redact(oi_reader.controls(oi_reader.redact(line))[:4096])
    assert "ghp_" in oi_reader.controls(line)[:4096] and not re.search(oi_reader.SHAPES[0], oi_reader.controls(line)[:4096]), "the old order would leak a prefix"
    assert load("fixtures/scenarios/oi-logs-fixture.json")["settings"]["logging.level"] == "off"
    assert sp["logsCall"]["argv"][3] == "6"
    assert iface["readLogs"]["entry"]["order"].count("redact") >= 3
    pc = {c["id"][:3]: c for c in load("fixtures/parity/cases.json")}
    assert pc["p19"]["compareMessage"] is False
    for bad in ("approval.path", "approval.grantId", "startedAt", "finishedAt", "actors.initiator (cli"):
        assert bad not in iface["parity"]["record"], bad
    assert "docs/adr/0005-" in iface["cli"]["adr"] and "0004" not in json.dumps(iface) + text("requirements.md") + text("overview.md")  # standards-v3-paths: keep (frozen text names docs/adr/)
    assert iface["docs"]["examples"][1].endswith("--log-file demo.log --format json") and "/tmp/" not in json.dumps(iface["docs"]["examples"])
    assert "transport" in iface["protocol"]["messageLimit"] and "mcp.Transport" in iface["protocol"]["messageLimit"]["transport"]
    # ---- store: goldens regenerated from the sources by the stated rules
    def ordered(doc, schema, root_schema):
        if isinstance(doc, dict) and "properties" in schema:
            out = {k: ordered(doc[k], schema["properties"][k], root_schema) for k in schema["properties"] if k in doc}
            assert set(out) == set(doc), set(doc) ^ set(out); return out
        if isinstance(doc, list) and "items" in schema: return [ordered(x, schema["items"], root_schema) for x in doc]
        return doc
    ser = lambda o: json.dumps(o, indent=2, ensure_ascii=False) + "\n"
    src = load("fixtures/store/source.json"); store = root / "fixtures/store"
    def body_of(raw):
        t = raw.decode(); lines = t.split("\n"); assert lines[0] in ("---", "+++")
        end = next(i for i in range(1, len(lines)) if lines[i] == lines[0])
        rest = lines[end + 1:]
        while rest and rest[0].strip() == "": rest.pop(0)
        return "\n".join(rest)
    gi_text = text("fixtures/store/golden/guide-index.json"); gi = json.loads(gi_text)
    topics = []
    for g in sorted(src["guides"], key=lambda g: g["id"].encode()):
        raw = (store / g["source"]).read_bytes(); body = body_of(raw)
        heads = re.findall(r"^## (.+)$", body, re.M); assert heads == iface["store"]["guideSections"], (g["id"], heads)
        assert body.startswith("# ") and not body.startswith("\n")
        topics.append({"id": g["id"], "title": g["title"], "summary": g["summary"], "uri": f"aibox://guides/v1/{g['id']}", "appliesTo": g["appliesTo"], "sourcePath": g["source"], "sourceDigest": "sha256:" + hashlib.sha256(raw).hexdigest(), "bytes": len(body.encode()), "publicPath": g["publicPath"], "related": g["related"]})
        assert all(r in {x["id"] for x in src["guides"]} for r in g["related"])
        if g["id"] == "alpha": assert body == text("fixtures/store/golden/guide-alpha.md"), "guide body golden"
    gen_gi = {"schemaVersion": "aibox.guide-index/v1", "storeVersion": "v1", "product": {"name": "aibox", "version": "1.0.0-fixture"}, "topics": topics}
    assert ser(ordered(gen_gi, sch["guide-index.schema.json"], sch)) == gi_text, "guide-index golden bytes"
    assert len(gi_text.encode()) <= 16384
    tpl = []
    for t in src["templates"]:
        base = store / t["source"]; fl = []
        for p in sorted((p for p in base.rglob("*") if p.is_file()), key=lambda p: p.relative_to(base).as_posix().encode()):
            raw = p.read_bytes(); assert b"\0" not in raw
            fl.append({"path": p.relative_to(base).as_posix(), "bytes": len(raw), "sha256": "sha256:" + hashlib.sha256(raw).hexdigest()})
        sd = "sha256:" + hashlib.sha256(json.dumps([{"path": f["path"], "bytes": f["bytes"], "sha256": f["sha256"]} for f in fl], separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        tpl.append({"id": t["id"], "title": t["title"], "summary": t["summary"], "uri": f"aibox://templates/v1/{t['id']}", "appliesTo": t["appliesTo"], "sourcePath": t["source"], "sourceDigest": sd, "bytes": sum(f["bytes"] for f in fl), "files": fl, "relatedGuide": t["relatedGuide"]})
        assert t["relatedGuide"] in {x["id"] for x in src["guides"]}
    gen_ti = {"schemaVersion": "aibox.template-index/v1", "storeVersion": "v1", "product": {"name": "aibox", "version": "1.0.0-fixture"}, "templates": tpl}
    assert ser(ordered(gen_ti, sch["template-index.schema.json"], sch)) == text("fixtures/store/golden/template-index.json"), "template-index golden bytes"
    for sc in src["schemas"]:
        raw = (store / sc["source"]).read_bytes(); d = json.loads(raw); assert "$schema" in d and ser(d).encode() == raw
        meta = load("fixtures/store/golden/schema-sample.meta.json")
        assert meta == {"uri": f"aibox://schemas/v1/{sc['id']}", "mimeType": "application/schema+json", "bytes": len(raw), "sourceDigest": "sha256:" + hashlib.sha256(raw).hexdigest(), "productVersion": "1.0.0-fixture", "storeVersion": "v1"}
    if v2:
        golden = root / "fixtures/store/golden"
        want = {"guide-index.json", "template-index.json", "schema-list.json", "schema-sample.json", "schema-sample.meta.json"}
        for g in src["guides"]:
            want.add("guide-%s.md" % g["id"]); assert text("fixtures/store/golden/guide-%s.md" % g["id"]) == body_of((store / g["source"]).read_bytes()), g["id"]
        for t in src["templates"]:
            base = store / t["source"]
            for p in base.rglob("*"):
                if p.is_file():
                    rel = "template-%s/%s" % (t["id"], p.relative_to(base).as_posix()); want.add(rel)
                    assert (golden / rel).read_bytes() == p.read_bytes(), rel
        for sc in src["schemas"]: assert (golden / "schema-sample.json").read_bytes() == (store / sc["source"]).read_bytes()
        have = {p.relative_to(golden).as_posix() for p in golden.rglob("*") if p.is_file()}
        assert have == want, (have ^ want)
        assert [e["id"] for e in load("fixtures/store/golden/schema-list.json")] == sorted(s["id"] for s in src["schemas"])
    drift = load("fixtures/store/drift.json")
    assert {d["expectFailure"] for d in drift} == set(iface["store"]["driftReasons"])
    assert [d["expectFailure"] for d in drift if d["id"] < "d99"] and len({d["id"] for d in drift}) == len(drift)
    # shipped sets
    sh = iface["store"]["shipped"]
    if ver in ("v4", "v5", "v6", "v7"):
        gv = "v3" if ver in ("v5", "v6", "v7") else "v1"
        gc = load(REPO / ("docs/specs/guidance/%s/fixtures/catalog.golden.json" % gv))
        assert sh["guides"] == {g["id"]: g["source"] for g in gc["guides"]} and sh["templates"] == {t["id"]: t["source"] for t in gc["templates"]}, "store.shipped is the catalog of guidance@" + gv
        assert iface["store"]["guideSectionExempt"] == ["processkit"]
    else:
        assert set(sh["guides"]) == {"start", "operations", "authority", "lifecycle"} and set(sh["templates"]) == {"minimal", "curated"}
    assert all(p.startswith("docs-site/content/docs/guides/") for p in sh["guides"].values())
    for n, p in sh["schemas"].items():
        f = frozen_path(p); assert f.is_file(), p
        assert f.stat().st_size <= iface["resources"]["limits"]["schemaBytes"], p
    assert sh["schemas"]["read-logs-result"] == ("docs/specs" if ver in ("v5", "v6", "v7") else "spec") + "/operator-interface/%s/schemas/operation-result.schema.json" % ver  # standards-v3-paths: keep (frozen text)
    reserved = {x for k, v in iface["store"]["reserved"].items() if k != "V1-16 templates" for x in v}
    assert not (reserved & set(sh["guides"]))
    # ---- registries
    lcm = {t["name"]: t for t in load(LC / "interfaces.json")["mcp"]["tools"]}
    shipped_uris = {f"aibox://schemas/v1/{n}" for n in sh["schemas"]}
    for ctx in ("knowledge", "local", "operator"):
        g = load(f"fixtures/registry/{ctx}.json")
        names = [t["name"] for t in g["tools"]]
        assert names == iface["registry"][ctx]["tools"] == sorted(names), ctx
        assert not (set(names) & set(iface["registry"]["absent"])) and len(set(names)) == len(names)
        for t in g["tools"]:
            assert 20 < len(t["description"]) <= 1024 and "environment-lifecycle" not in t["description"], (ctx, t["name"])
            if t["name"] in lcm: assert {k: t["input"][k] for k in ("required", "optional")} == {k: lcm[t["name"]]["input"][k] for k in ("required", "optional")}, (ctx, t["name"])
        uris = [r["uri"] for r in g["resources"]]
        assert uris == sorted(uris) and shipped_uris <= set(uris) and len(set(uris)) == len(uris)
        assert [x["uriTemplate"] for x in g["resourceTemplates"]] == ["aibox://guides/v1/{topic}", "aibox://templates/v1/{template}", "aibox://schemas/v1/{name}"]
    if v2: assert {"inspect_operation", "refresh_workspace"} <= set(iface["registry"]["local"]["tools"]) and "refresh_workspace" not in iface["registry"]["operator"]["tools"] and "refresh_workspace" not in iface["registry"]["absent"] and "inspect_operation" in iface["registry"]["operator"]["tools"]
    else: assert "inspect_operation" not in iface["registry"]["local"]["tools"] and "inspect_operation" in iface["registry"]["operator"]["tools"]
    rl = {t["name"]: t for t in load("fixtures/registry/operator.json")["tools"]}["read_logs"]
    assert "resourceId" in rl["input"]["required"]
    # operations catalog against registries and CLI
    for o in iface["operations"]:
        for c in o["contexts"]: assert o["mcp"] in iface["registry"][c]["tools"], (o["operation"], c)
        for c in set(iface["registry"]) & {"knowledge", "local", "operator"}:
            if c not in o["contexts"]: assert o["mcp"] not in iface["registry"][c]["tools"], (o["operation"], c)
        assert o["useCase"]
    cmds = {c["name"]: c for c in iface["cli"]["commands"]}
    for o in iface["operations"]:
        c = cmds[o["cli"]]
        if "operations" in c:
            assert all(c["operations"][x] == o["operation"] for x in o["contexts"]) and set(o["contexts"]) <= set(c["contexts"]), o["operation"]
        else:
            assert c["operation"] == o["operation"] and c["contexts"] == o["contexts"], o["operation"]
    # ---- parity cases: coverage (no vacuous clause), scenario resolution
    cases = load("fixtures/parity/cases.json")
    assert len({c["id"] for c in cases}) == len(cases)
    by_op = {}
    for c in cases: by_op.setdefault(c["operation"], []).append(c)
    assert set(by_op) == {o["operation"] for o in iface["operations"]}
    for o in iface["operations"]:
        mine = by_op[o["operation"]]; outs = {c["expect"]["outcome"] for c in mine}
        if o["operation"] != "rebuild_environment" or ver in ("v6", "v7"): assert outs & {"succeeded", "no_change"}, o["operation"]
        assert outs & {"failed", "refused", "cancelled", "timed_out", "partial"}, o["operation"]
        if o["operation"] in ("start_environment", "read_logs"):
            assert "cancelled" in outs, o["operation"]
            assert "timed_out" in outs, o["operation"]
            assert {c["expect"]["exit"] for c in mine} >= {130, 124}, o["operation"]
    assert v2 or not any(c["operation"] == "inspect_operation" and c["context"] == "local" for c in cases)
    if v2: assert any(c["operation"] == "inspect_operation" and c["context"] == "local" for c in cases) and any(c["operation"] == "refresh_workspace" for c in cases)
    lcdir = (LC4 if ver in ("v6", "v7") else LC) / "fixtures/scenarios"  # v6 runs with the current environment-lifecycle@v4
    cmdname = {o["operation"]: o["cli"] for o in iface["operations"]}
    resolved = 0
    for c in cases:
        if c["expect"].get("result"): assert (root / c["expect"]["result"]).is_file()
        s = c.get("scenario", "none")
        if s.startswith("oi:"):
            sc = load(f"fixtures/scenarios/oi-{s[3:]}.json"); assert sc["id"] == "oi-" + s[3:]
            if sc["kind"] == "runtime-logs":
                tail = int(c["cli"]["argv"][c["cli"]["argv"].index("--tail") + 1]); assert sc["logsCall"]["argv"][sc["logsCall"]["argv"].index("--tail") + 1] == str(tail + 1), c["id"]
                assert (LC / f"fixtures/scenarios/{sc['base'][3:]}.json").is_file()
            else:
                for f in sc["files"]: assert (root / f).is_file(), f
        if s.startswith("tw:"):
            sc = load(REPO / ("docs/specs/terminal-workspace/v2" if ver in ("v3", "v4", "v5", "v6", "v7") else "docs/specs/terminal-workspace/v1") / "fixtures/scenarios" / f"{s[3:]}.json"); assert sc["id"] == "tw-" + s[3:], s
        assert s == "none" or s.split(":")[0] in ("oi", "lc", "tw"), ("unknown scenario prefix", c["id"], s)
        if s.startswith("lc:"):
            sc = load(lcdir / f"{s[3:]}.json")
            argv0 = (c.get("cli") or {}).get("argv", [None])[0]
            steps = [st for st in sc["steps"] if st["invoke"].get("argv", [None])[0] == argv0]
            if steps and c["operation"] not in ("read_logs", "inspect_operation") and not c.get("adapterOnly") and c["expect"].get("errorCode") not in ("not_authorized", "input_changed", "approval_expired"):
                matched = [st for st in steps if st["expect"]["outcome"] == c["expect"]["outcome"] and (st["expect"].get("errorCode") or None) == (c["expect"].get("errorCode") or None)]
                assert matched, (c["id"], s, [(st["expect"]["outcome"], st["expect"].get("errorCode")) for st in steps], c["expect"])
                resolved += 1
    assert resolved >= 11, resolved
    adapter_only = [c for c in cases if c.get("adapterOnly")]
    assert [c["id"] for c in adapter_only] == ["p20-up-expired-grant-mcp-only"] + (["p51-migrate-preview-other-root-mcp-only"] if ver in ("v5", "v6", "v7") else [])
    # ---- transcripts: claimed versions
    claimed = iface["protocol"]["claimed"]; assert claimed == ["2025-06-18", "2025-11-25"]
    for v in claimed:
        t = next(root.glob(f"fixtures/protocol/t0[12]-initialize-{v}.json")); d = load(t)
        assert d["steps"][1]["expect"]["result"]["protocolVersion"] == v
    for n in ("t03-initialize-2026-07-28", "t04-initialize-2025-03-26", "t05-initialize-2024-11-05", "t06-initialize-1999-01-01"):
        assert load(f"fixtures/protocol/{n}.json")["steps"][1]["expect"]["result"]["protocolVersion"] == "2025-11-25"
    for n in ("t01-initialize-2025-06-18", "t02-initialize-2025-11-25", "t03-initialize-2026-07-28", "t07-capabilities-exact"):
        c = load(f"fixtures/protocol/{n}.json")["steps"][1]["expect"]["result"]["capabilities"]; assert c == {"tools": {}, "resources": {}}, n
    for n in ("t31-discover-stateless", "t32-tools-list-stateless"):
        assert any(s.get("expect", {}).get("errorCode") == -32022 and s["expect"]["errorData"]["supported"] == ["2025-11-25", "2025-06-18"] for s in load(f"fixtures/protocol/{n}.json")["steps"]), n
    assert load("fixtures/protocol/t24-oversized-message.json")["steps"][4]["expect"]["id"] is None
    assert load("fixtures/knowledge/product.knowledge.json")["protocolVersions"] == claimed
    if v2:
        cbk = load("fixtures/logs/expected.json")["cutBoundary"]; assert cbk["expectTruncatedBy"] == ["line_length"]
        assert res("r15-logs-runtime-split-canary.json")["data"]["truncatedBy"] == ["line_length"]
    # ---- cli cases
    for c in load("fixtures/cli/grammar.json"):
        assert c["journeys"]
        if c["expect"].get("stdout") == "envelope": assert "--format" in c["argv"], c["id"]
    # ---- inventory
    onfs = sorted(str(p.relative_to(root)) for p in (root / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json")
    assert onfs == sorted(idx["files"]), set(onfs) ^ set(idx["files"])
    # ---- traceability
    reqs = text("requirements.md"); jr = text("journeys.md")
    ids = re.findall(r"^\| (OI-\d{3}) \|", reqs, re.M); assert len(ids) == len(set(ids))
    jids = set(re.findall(r"^### (J-OI-\d{2}):", jr, re.M))
    cov = {}
    for m in re.finditer(r"^\| (OI-\d{3}) \|.*\| ([^|]*) \|$", reqs, re.M):
        js = re.findall(r"J-OI-\d\d", m.group(2)); assert js, m.group(1)
        for j in js: cov.setdefault(j, set()).add(m.group(1))
    assert set(cov) == jids, set(cov) ^ jids
    for m in re.finditer(r"^### (J-OI-\d{2}):.*?^- \*\*Covers:\*\* (.*?)\.$", jr, re.M | re.S):
        assert set(re.findall(r"OI-\d{3}", m.group(2))) == cov[m.group(1)], m.group(1)
    assert set(re.findall(r"OI-\d{3}", jr)) <= set(ids)
    for e in iface["docs"]["examples"]:
        assert e in jr or e.split(" --policy")[0] in jr, e
    for k, f in iface["docs"]["responseExamples"].items(): assert (root / f).is_file(), f
    for c in ("knowledge", "local", "operator"): assert (root / iface["registry"][c]["fixture"]).is_file()
    for g in sh["guides"].values(): assert g in iface["docs"]["pages"], g
    if ver in ("v5", "v6", "v7"):
        # gap G1 and G2 of v0-migration@v1, F23 and the V1-16 triage items, checked against the frozen specifications they cite
        mg = load(REPO / "docs/specs/v0-migration/v1/interfaces.json")
        g1 = mg["gaps"][0]; assert g1["id"] == "G1" and mg["gaps"][1]["id"] == "G2"
        want = {"migrate_apply", "migrate_preview", "migrate_rollback"}
        assert want == set(mg["mcp"]["tools"]) and mg["mcp"]["contexts"] == ["operator"]
        assert want <= set(iface["registry"]["operator"]["tools"]) and not want & (set(iface["registry"]["local"]["tools"]) | set(iface["registry"]["knowledge"]["tools"])) and not want & set(iface["registry"]["absent"])
        assert iface["registry"]["operator"]["tools"] == sorted(iface["registry"]["operator"]["tools"]) and len(iface["registry"]["operator"]["tools"]) == 14
        for c in ("knowledge", "local"): assert want <= set(load(f"fixtures/registry/{c}.json")["absent"]), c
        assert not want & set(load("fixtures/registry/operator.json")["absent"])
        reg = {x["name"]: x for x in load("fixtures/registry/operator.json")["tools"]}
        for n, hints in mg["mcp"]["tools"].items():
            a = reg[n]["annotations"]
            assert all(a[k] is v for k, v in hints.items() if isinstance(v, bool)), n
        assert reg["migrate_preview"]["annotations"]["readOnlyHint"] and not reg["migrate_apply"]["annotations"]["readOnlyHint"] and reg["migrate_rollback"]["annotations"]["destructiveHint"]
        ops = {o["operation"]: o for o in iface["operations"]}
        assert all(ops[n]["contexts"] == ["operator"] and ops[n]["cli"] == "migrate " + n.split("_")[1] for n in want)
        assert [ops[n]["class"] for n in sorted(want)] == ["mutating, destructive", "read", "mutating, destructive"]
        assert not any(n in json.dumps(iface["notIncluded"]) for n in want) and "migrate" not in json.dumps(iface["notIncluded"]).replace("migration", "")
        cm = {c["name"]: c for c in iface["cli"]["commands"]}
        used = set()
        for k in ("migrate preview", "migrate apply", "migrate rollback"):
            used |= {f.split()[0] for f in cm[k]["flags"]} | set(cm[k]["selectors"])
        common = {f["flag"] for f in iface["cli"]["commonFlags"]}
        for f in mg["cli"]["flags"]: assert f in used | common, f
        assert not set(mg["cli"]["forbidden"]) & (used | common)
        assert "--migration-decisions ABSOLUTE_PATH (operator only)" in cm["mcp serve"]["flags"] and mg["mcp"]["processOption"] == "--migration-decisions PATH"
        assert "migration" not in iface["store"]["reserved"].get("V1-20", []) and "V1-20" not in iface["store"]["reserved"] and "migration" in sh["guides"] and len(sh["guides"]) == 15
        assert sh["schemas"]["check-result"] == "docs/specs/doctor/v3/schemas/check-result.schema.json" and "doctor@v1" not in json.dumps(iface)
        assert (REPO / "docs/specs/doctor/v3/schemas/check-result.schema.json").is_file()
        # F23: the reduced start is declared as a supersession, names only tools of the registries and keeps the registry unchanged
        sup = [d for d in iface["baseline"]["supersededDeclarations"] if d["by"] == "operator-interface@v5 OI-346"]
        assert len(sup) == 1 and "CFG-006" in sup[0]["frozen"] and "CFG-057" in sup[0]["frozen"]
        rs = iface["authorization"]["reducedStart"]
        assert rs["rule"] == "OI-346" and {"check_workspace (context local)", "check_environment (context operator)", "get_guide", "get_template"} <= set(rs["serves"])
        assert set(rs["stillFailsTheStart"]) >= {"CFG-054 (plain log format)", "no_home"}
        assert "OI-346" in reqs and "J-OI-38" in jr and "OI-347" in reqs
        assert "docs-site/content/docs/guides/migration.md" in iface["docs"]["pages"] and "guides/migration.md" in iface["docs"]["sections"]
        assert "check_workspace`, `inspect_operation` and `refresh_workspace`" in jr
    # words that must not survive the review
    allmd = reqs + jr + text("overview.md") + json.dumps(iface)
    assert "2026-07-28" not in json.dumps(iface["protocol"]["claimed"])
    import tomllib; meta = tomllib.loads(text("SPEC.toml")); assert (meta["decisions"] or ver in ("v5", "v6", "v7")) and meta["roadmap"] == ({"v3": ["V1-12"], "v4": ["V1-16"], "v5": ["V1-20"], "v6": ["V1-21"], "v7": ["V1-24"]}.get(ver) or (["V1-11"] if v2 else ["V1-09"])), "decisions recorded"
    fz = root / "FREEZE.sha256"
    if meta["status"] == "frozen":
        got = {}
        for ln in fz.read_text().splitlines():
            h, f = re.match(r"([0-9a-f]{64})  (.+)$", ln).groups(); got[f] = h
        files = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p.name != "FREEZE.sha256")
        assert sorted(got) == files and all(hashlib.sha256((root / f).read_bytes()).hexdigest() == h for f, h in got.items()), "FREEZE.sha256"
    else:
        assert meta["status"] == "draft" and not fz.exists()
    rm = (REPO / "roadmap.yaml").read_text()
    assert '"specs":["operator-interface@v1"]' in rm, "V1-09 keeps naming v1"
    if v2:
        prev = {"v7": "v6", "v6": "v5", "v5": "v4", "v4": "v3", "v3": "v2"}.get(ver, "v1")
        assert meta["supersedes"] == "operator-interface@" + prev and meta["version"] == int(ver[1:])
        v1root = REPO / "docs/specs/operator-interface" / prev
        names = lambda r: {str(p.relative_to(r)) for p in r.rglob("*") if p.is_file() and p.name != "FREEZE.sha256"}
        changed = {n for n in names(root) | names(v1root) if n != "CHANGES.md" and (not (root / n).exists() or not (v1root / n).exists() or (root / n).read_bytes() != (v1root / n).read_bytes())}
        listed = text("CHANGES.md")
        assert all(n in listed or n.rsplit("/", 1)[-1] in listed for n in changed), sorted(n for n in changed if n not in listed)
        assert "Test impact" in listed
    print(f"Operator-interface@{ver} contracts passed: {len(ids)} requirements, {len(jids)} journeys, {len(idx['files'])} fixture files, {cnt} schema checks, {resolved} scenario outcomes resolved, {len(exp['cases'])} log windows recomputed.")
