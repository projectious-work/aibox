"""Contract checks of terminal-workspace@v1 to @v3 (V1-11, V1-12): schemas, fixtures, goldens against the reference model, traceability, draft state."""
import json, re, tempfile
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from spec_paths import REPO, OPERATION_CORE, OPERATOR_INTERFACE_V2, OPERATOR_INTERFACE_V3, HARNESS_STATE

ROOT_V1 = REPO / "docs/specs/terminal-workspace/v1"
ROOT_V2 = REPO / "docs/specs/terminal-workspace/v2"
ROOT_V3 = REPO / "docs/specs/terminal-workspace/v3"


def run(root=ROOT_V1):
    ver = root.name
    OPERATOR_INTERFACE = OPERATOR_INTERFACE_V3 if ver != "v1" else OPERATOR_INTERFACE_V2
    BASE = f"https://github.com/projectious-work/aibox/blob/main/spec/terminal-workspace/{ver}/schemas/"
    load = lambda p: json.loads((p if isinstance(p, Path) else root / p).read_text())
    iface = load("interfaces.json"); idx = load("fixtures/INDEX.json")
    sch = {p.name: load(p) for p in (root / "schemas").glob("*.schema.json")}
    expected = {"session-plan", "keymap", "generation-manifest", "local-operation-record", "local-operation-result", "local-tombstone", "pins", "title-case", "attention-case", "host-evidence"} | ({"terminal-signals", "feature-marker", "preview-marker"} if ver != "v1" else set()) | ({"hook-input-case"} if ver == "v3" else set())
    assert set(sch) == {n + ".schema.json" for n in expected}, sorted(sch)
    resources = []
    for d in (OPERATION_CORE / "schemas", OPERATOR_INTERFACE / "schemas", HARNESS_STATE / "schemas", root / "schemas"):
        for p in d.glob("*.schema.json"):
            s = json.loads(p.read_text()); resources.append((s["$id"], Resource.from_contents(s)))
    reg = Registry().with_resources(resources)
    val = {}
    for n, s in sch.items():
        Draft202012Validator.check_schema(s)
        assert s["$id"] == BASE + n, n
        val[n] = Draft202012Validator(s, format_checker=FormatChecker(), registry=reg)
    cnt = 0

    def ok(validator, doc, valid, what):
        nonlocal cnt
        errs = [e.message for e in validator.iter_errors(doc)]
        assert bool(errs) != valid, (what, valid, errs[:2])
        cnt += 1
    V = idx["valid"]
    assert set(idx["files"]) == {str(p.relative_to(root)) for p in (root / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json"}
    for rel in V["results"]: ok(val["local-operation-result.schema.json"], load(rel), True, rel)
    for rel in V["invalidResults"]: ok(val["local-operation-result.schema.json"], load(rel), False, rel)
    for rel in V["records"]: ok(val["local-operation-record.schema.json"], load(rel), True, rel)
    for rel in V["invalidRecords"]: ok(val["local-operation-record.schema.json"], load(rel), False, rel)
    for rel in V["tombstones"]: ok(val["local-tombstone.schema.json"], load(rel), True, rel)
    for rel in V["invalidTombstones"]: ok(val["local-tombstone.schema.json"], load(rel), False, rel)
    for rel in V["manifests"]: ok(val["generation-manifest.schema.json"], load(rel), True, rel)
    for rel in V["invalidManifests"]: ok(val["generation-manifest.schema.json"], load(rel), False, rel)
    for rel in V["planCases"]:
        for c in load(rel): ok(val["session-plan.schema.json"], c["expected"], True, c["id"])
    for rel in V["keymaps"]: ok(val["keymap.schema.json"], load(rel), True, rel)
    for c in load("fixtures/keymap/variants.json"): ok(val["keymap.schema.json"], c["bindings"], True, c["id"])
    for rel in V["scenarios"]:
        sc = load(rel); assert sc["id"] == "tw-" + Path(rel).stem and sc["kind"] in ("refresh", "session-log"), rel
        for st in sc.get("steps", []): assert (root / st["result"]).is_file(), st["result"]
        if sc["kind"] == "session-log":
            assert sc["lines"] == [e["text"] for e in load(sc["result"])["data"]["entries"]], rel
    for rel in V.get("signals", []): ok(val["terminal-signals.schema.json"], load(rel), True, rel)
    for rel in V.get("invalidSignals", []): ok(val["terminal-signals.schema.json"], load(rel), False, rel)
    for rel in V.get("previewMarkers", []): ok(val["preview-marker.schema.json"], load(rel), True, rel)
    for rel in V.get("invalidPreviewMarkers", []): ok(val["preview-marker.schema.json"], load(rel), False, rel)
    for rel in V.get("markers", []): ok(val["feature-marker.schema.json"], load(rel), True, rel)
    for rel in V.get("invalidMarkers", []): ok(val["feature-marker.schema.json"], load(rel), False, rel)
    for rel in V["pins"]: ok(val["pins.schema.json"], load(rel), True, rel)
    for rel in V["invalidPins"]: ok(val["pins.schema.json"], load(rel), False, rel)
    for rel in V["evidence"]: ok(val["host-evidence.schema.json"], load(rel), True, rel)
    for rel in V["invalidEvidence"]: ok(val["host-evidence.schema.json"], load(rel), False, rel)
    for c in load("fixtures/title/cases.json"): ok(val["title-case.schema.json"], c, True, c["id"])
    for c in load("fixtures/attention/cases.json"): ok(val["attention-case.schema.json"], c, True, c["id"])
    if ver == "v3":
        bw = iface["attention"]["backgroundWork"]; import terminal_workspace_reference as RM
        assert tuple(bw["types"]) == RM.BACKGROUND_TYPES and bw["paneOption"] == "@aibox_attention_background" and "background" in iface["attention"]["paneOptions"]
        for c in load(bw["golden"]): ok(val["hook-input-case.schema.json"], c, True, c["id"])
    oireg = Draft202012Validator(load(OPERATOR_INTERFACE / "schemas/registry.schema.json"), format_checker=FormatChecker())
    reg_local = json.loads((OPERATOR_INTERFACE / "fixtures/registry/local.json").read_text()); ok(oireg, reg_local, True, "oi v2 local registry")
    assert [t["name"] for t in reg_local["tools"]] == sorted(iface["registry"]["tools"])
    assert not {"refresh_workspace"} & set(reg_local["absent"])
    hsme = Draft202012Validator(load(HARNESS_STATE / "schemas/managed-entries.schema.json"), format_checker=FormatChecker())
    for rel in V["managedEntries"]:
        doc = load(rel); ok(hsme, doc, True, rel)
        events = {(h["harnesses"][0], h["event"]) for h in doc["hooks"]}
        wired = {(h, e) for h, v in iface["attention"]["integrations"].items() if "events" in v for e in v["events"]}
        assert events == wired, events ^ wired
    # hook gap computed from harness-state@v2, not written by hand
    hs = load(HARNESS_STATE / "interfaces.json")["hooks"]["supported"]
    gap = {h: sorted(set(iface["attention"]["integrations"][h]["events"]) - set(hs[h]["events"])) for h in ("claude", "codex", "gemini", "cursor")}
    assert iface["attention"]["hookWiring"]["unsupportedByHarnessState"] == gap, gap
    for h in ("claude", "codex", "gemini", "cursor"):
        expect = "native" if not gap[h] else "partial"
        assert iface["attention"]["integrations"][h]["level"] == expect, (h, expect)
    # chooser entries equal the L binding of the keymap golden
    km = load("fixtures/keymap/default.json")
    menu = next(b["command"] for b in km if b["table"] == "prefix" and b["key"] == "L")
    for e in iface["layouts"]["chooser"]["entries"]:
        assert '"%s" %s ' % (e["label"], e["key"]) in menu, e
    # helper subcommands used in goldens are in the synopses
    verbs = {"aibox-tmux": set(iface["executables"]["subcommands"]["aibox-tmux"]), "aibox-agent-signal": {"refresh", "watch-codex-question"} | set(iface["attention"]["states"]) | {"clear"}, "aibox-status": {"list", "--once", "--plugin-json"}}
    blob = json.dumps(km) + json.dumps(load("fixtures/render/option-cases.json"))
    for tool, vs in verbs.items():
        for m in re.finditer(re.escape(tool) + r" (--?[a-z-]+|[a-z-]+)", blob):
            assert m.group(1) in vs, (tool, m.group(1))
    # fields.map covers every schema leaf
    wc = load(REPO / "docs/specs/workspace-customization/v1/schemas/customization.schema.json")
    def find(n):
        if isinstance(n, dict):
            if "tmux" in n.get("properties", {}): return n["properties"]["tmux"]
            for v in n.values():
                r = find(v)
                if r: return r
        elif isinstance(n, list):
            for v in n:
                r = find(v)
                if r: return r
    def leaves(n, p):
        if "properties" in n:
            for k, v in n["properties"].items(): yield from leaves(v, p + "." + k)
        elif n.get("type") == "array" and isinstance(n.get("items"), dict) and "properties" in n["items"]:
            for k, v in n["items"]["properties"].items(): yield from leaves(v, p + "[]." + k)
        else: yield p
    assert {"workspace." + p for p in leaves(find(wc), "tmux")} == {r["path"] for r in iface["fields"]["map"]}
    # error codes of the interface equal the rules of the result schema
    rules = {}
    for r in sch["local-operation-result.schema.json"]["allOf"]:
        pass
    for r in sch["local-operation-result.schema.json"]["allOf"][3:] if False else sch["local-operation-result.schema.json"]["allOf"]:
        c = r.get("if", {}).get("properties", {}).get("error", {}).get("properties", {}).get("code", {}).get("const")
        if c:
            e = r["then"]["properties"]["error"]["properties"]
            rules[c] = {"category": e["category"]["const"], "retryable": e["retryable"]["const"], "nextAction": e["nextAction"]["const"]}
    for c, d in iface["errors"]["codes"].items():
        assert rules[c] == {k: d[k] for k in ("category", "retryable", "nextAction")}, c
    # local-store separation and draft state
    spec = (root / "SPEC.toml").read_text()
    assert ('status = "draft"' in spec or 'status = "frozen"' in spec) and 'slug = "terminal-workspace"' in spec
    fz = root / "FREEZE.sha256"
    if 'status = "frozen"' in spec:
        import hashlib
        got = dict(reversed(ln.split("  ", 1)) for ln in fz.read_text().splitlines())
        files = sorted(str(x.relative_to(root)) for x in root.rglob("*") if x.is_file() and x.name != "FREEZE.sha256")
        assert sorted(got) == files and all(hashlib.sha256((root / f).read_bytes()).hexdigest() == h for f, h in got.items()), "FREEZE.sha256"
    else:
        assert not fz.exists()
    # goldens equal the reference model
    import terminal_workspace_reference as R, terminal_workspace_cases as C
    with tempfile.TemporaryDirectory() as t:
        old = R.ROOT; R.ROOT = Path(t); R.NARROW_CONDITIONALS = ver != "v1"; R.BACKGROUND_WORK = ver == "v3"
        try: C.write_all(R)
        finally: R.ROOT = old; R.NARROW_CONDITIONALS = False; R.BACKGROUND_WORK = False
        for p in Path(t).rglob("*"):
            if p.is_file():
                rel = p.relative_to(t)
                assert (root / rel).read_text() == p.read_text(), ("golden differs from the reference model", str(rel))
                cnt += 1
    rc = load("fixtures/store/retention-case.json")
    for c in rc["cases"]:
        assert len(c["expectedDeleted"]) <= rc["cap"] and set(c["expectedTombstones"]) <= set(c["expectedDeleted"]), c["id"]
        assert not any(f["name"] in c["expectedDeleted"] for f in c["files"] if f["kind"] == "stray"), c["id"]
    rl = load("fixtures/render/reload-cases.json")[0]["expectedCommands"]
    assert rl[-1].startswith("source-file ") and "set-hook -gu pane-died[90]" in rl and "unbind-key -a -T aibox_layouts" in rl
    inv = iface["v0Mapping"]["inventory"]
    assert inv and all(i["disposition"] in {"preserved", "changed", "dropped"} and i["reason"] for i in inv)
    # traceability
    reqs = (root / "requirements.md").read_text(); jr = (root / "journeys.md").read_text()
    ids = re.findall(r"^\| (TW-\d{3}) \|", reqs, re.M); assert len(ids) == len(set(ids))
    jids = set(re.findall(r"^### (J-TW-\d{2}):", jr, re.M)); cov = {j: set() for j in jids}
    for m in re.finditer(r"^\| (TW-\d{3}) \|.*\| ([^|]*) \|$", reqs, re.M):
        js = re.findall(r"J-TW-\d\d", m.group(2)); assert js, m.group(1)
        for j in js:
            assert j in jids, (m.group(1), j); cov[j].add(m.group(1))
    for m in re.finditer(r"^### (J-TW-\d{2}):.*?^- \*\*Covers:\*\* (.*?)\.$", jr, re.M | re.S):
        assert set(re.findall(r"TW-\d{3}", m.group(2))) == cov[m.group(1)], m.group(1)
    assert all(cov.values()), [j for j, v in cov.items() if not v]
    assert set(re.findall(r"TW-\d{3}", jr)) <= set(ids)
    kinds = re.findall(r"^- \*\*Kind:\*\* (\S+)\.$", jr, re.M)
    print(f"Terminal-workspace@{ver} contracts passed: {len(ids)} requirements, {len(jids)} journeys ({kinds.count('offline')} offline, {kinds.count('offline-tmux')} offline-tmux, {kinds.count('host')} host), {len(sch)} schemas, {cnt} fixture checks.")
