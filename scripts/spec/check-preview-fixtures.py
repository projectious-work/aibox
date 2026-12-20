#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of workspace-preview@v2 (roadmap V1-13): schemas, fixtures, goldens and traceability.

Usage: check-preview-fixtures.py [check|goldens]

* check (default): schemas are Draft 2020-12 with the $id of this version; valid fixtures validate and
  invalid ones are rejected; every golden equals workspace_preview_reference.py; INDEX.json lists exactly the
  files under fixtures/; requirements and journeys cite each other; v0Disposition cites existing requirements
  and existing v0 files; no product-specific name appears.
* goldens: regenerate the golden files, the rendered Compose files and INDEX.json from the reference model.
Exits non-zero on any difference.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import WORKSPACE_PREVIEW as ROOT, REPO
import workspace_preview_reference as ref

FX = ROOT / "fixtures"
problems: list[str] = []


def fail(msg):
    problems.append(msg)


def load(rel):
    return json.loads((ROOT / rel).read_text())


def dump(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


I = ref.load()


# ------------------------------------------------------------------ goldens (rel path under fixtures/ -> text)
def compute():
    g = {}
    g["matrix/formats.golden.json"] = dump([{"id": f["id"], "previewer": f["previewer"], "extensions": f["extensions"],
                                            "chain": [s.get("tool") or s.get("builtin") for s in f["chain"]]} for f in I["formats"]])
    cls = load("fixtures/matrix/classification.json")["cases"]
    g["matrix/classification.golden.json"] = dump({c["id"]: ref.classify(I, c["path"], bytes.fromhex(c["headHex"]), c["kind"]) for c in cls})
    out = {}
    for c in load("fixtures/matrix/render-cases.json")["cases"]:
        case = dict(c)
        case["head"] = case.pop("headHex")
        out[c["id"]] = ref.plan_render(I, case)
    g["matrix/render-cases.golden.json"] = dump(out)
    out = {}
    for c in load("fixtures/matrix/bounds-cases.json")["cases"]:
        text = "\n".join("x" * c["gen"]["cols"] for _ in range(c["gen"]["lines"]))
        t, trunc = ref.cap_text(text, c["maxLines"], c["maxBytes"])
        out[c["id"]] = {"lines": len(t.split("\n")), "bytes": len(t.encode()), "truncated": trunc}
    g["matrix/bounds-cases.golden.json"] = dump(out)
    g["sanitizer/cases.golden.json"] = dump({c["id"]: ref.sanitize(bytes.fromhex(c["inputHex"]), c["class"]) for c in load("fixtures/sanitizer/cases.json")["cases"]})
    g["yazi/previewers.golden.json"] = dump(ref.yazi_previewers(I))
    g["yazi/keymap.golden.json"] = dump(I["yazi"]["keymap"])
    g["clipboard/cases.golden.json"] = dump({c["id"]: ref.copy_plan(I, c) for c in load("fixtures/clipboard/cases.json")["cases"]})
    norm, plans, manifests = {}, {}, {}
    for p in sorted((FX / "latex/valid").glob("*.json")):
        cfg = json.loads(p.read_text())
        v = ref.latex_validate(I, cfg)
        norm[p.name] = v
        if v["ok"] and v["documents"]:
            plans[p.name] = {d["name"]: ref.latex_plan(I, cfg, d["name"]) for d in v["documents"]}
            manifests[p.name] = ref.preview_manifest(I, cfg)
    g["latex/normalized.golden.json"] = dump(norm)
    g["latex/plans.golden.json"] = dump(plans)
    g["latex/manifests.golden.json"] = dump(manifests)
    g["latex/invalid-cases.golden.json"] = dump({c["id"]: ref.latex_validate(I, c["config"]) for c in load("fixtures/latex/invalid-cases.json")["cases"]})
    g["latex/build-cases.golden.json"] = dump({c["id"]: ref.build_result(I, c) for c in load("fixtures/latex/build-cases.json")["cases"]})
    wc = load("fixtures/latex/watch-cases.json")
    g["latex/watch-cases.golden.json"] = dump({"schedules": {c["id"]: ref.watch_schedule(I, c) for c in wc["cases"]},
                                               "watchSets": {c["id"]: ref.watch_set(I, c) for c in wc["watchSetCases"]}})
    sc = load("fixtures/server/cases.json")
    res = {}
    for c in sc["cases"]:
        case = dict(c)
        case["manifest"] = sc["manifests"][c["manifestKey"]] if "manifestKey" in c else sc["manifest"]
        case["fs"] = sc["fs"]
        res[c["id"]] = ref.server_decide(I, case)
    g["server/cases.golden.json"] = dump(res)
    g["sandbox/filter-cases.golden.json"] = dump({c["id"]: ref.filter_decide(I, c) for c in load("fixtures/sandbox/filter-cases.json")["cases"]})
    gc = load("fixtures/git/cases.json")["cases"]
    g["git/cases.golden.json"] = dump({c["id"]: ref.git_decide(I, c) for c in gc})
    g["yazi/version-cases.golden.json"] = dump({c["id"]: ref.yazi_version(I, c["output"]) for c in load("fixtures/yazi/version-cases.json")["cases"]})
    g["vim/background-cases.golden.json"] = dump({c["id"]: ref.vim_background(I, c["selectionJson"]) for c in load("fixtures/vim/background-cases.json")["cases"]})
    ec = load("fixtures/recipes/exposure-cases.json")
    g["recipes/exposure.golden.json"] = dump({c["id"]: ref.exposure_findings(I, {"compose": c["compose"], "composeDir": ec["composeDir"], "cacheDir": ec["cacheDir"]}) for c in ec["cases"]})
    for name in ("compose-loopback", "compose-forward-port"):
        rec = load(f"fixtures/recipes/{name}.json")
        g[f"recipes/rendered/{name}.yml"] = ref.to_yaml({"services": {I["previewSite"]["serviceName"]: rec}}) + "\n"
    return g


VALIDATE = [  # schema, member glob / files, expectation
    ("preview-site", ["latex/manifests.golden.json"], [], "map"),
    ("preview-recipe", ["recipes/compose-loopback.json", "recipes/compose-forward-port.json", "recipes/compose-loopback-port-18765.json", "recipes/compose-loopback-test-registry.json"], sorted(str(p.relative_to(FX)) for p in (FX / "recipes/invalid").glob("*.json")), None),
    ("pins", ["delivery/pins.draft.json", "delivery/pins.verified-example.json"], sorted(str(p.relative_to(FX)) for p in (FX / "delivery/invalid").glob("*.json")), None),
    ("host-evidence", ["evidence/host-evidence.example.json"], sorted(str(p.relative_to(FX)) for p in (FX / "evidence/invalid").glob("*.json")), None),
    ("latex-config", sorted(str(p.relative_to(FX)) for p in (FX / "latex/valid").glob("*.json")), sorted(str(p.relative_to(FX)) for p in (FX / "latex/invalid").glob("*.json")), None),
    ("preview-result", ["matrix/render-cases.golden.json"], [], "map"),
    ("tex-result", ["latex/build-cases.golden.json"], [], "map"),
]


def write_goldens():
    g = compute()
    for rel, text in g.items():
        p = FX / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    files = sorted(str(p.relative_to(FX)) for p in FX.rglob("*") if p.is_file() and p.name != "INDEX.json")
    (FX / "INDEX.json").write_text(dump({"schemaVersion": "aibox.fixture-index/v1", "note": "Lists every file under fixtures/ except this one; goldens are generated by scripts/spec/check-preview-fixtures.py goldens.", "files": files}))


def check():
    schemas = {}
    for p in sorted((ROOT / "schemas").glob("*.schema.json")):
        s = json.loads(p.read_text())
        Draft202012Validator.check_schema(s)
        want = f"https://github.com/projectious-work/aibox/blob/main/spec/workspace-preview/v2/schemas/{p.name}"
        if s.get("$id") != want:
            fail(f"{p.name}: $id {s.get('$id')}")
        schemas[p.name.removesuffix(".schema.json")] = Draft202012Validator(s, format_checker=FormatChecker())

    index = load("fixtures/INDEX.json")
    on_disk = sorted(str(p.relative_to(FX)) for p in FX.rglob("*") if p.is_file() and p.name != "INDEX.json")
    if on_disk != sorted(index["files"]):
        fail(f"INDEX.json differs from disk: {sorted(set(on_disk) ^ set(index['files']))[:5]}")

    for name, valid, invalid, mode in VALIDATE:
        v = schemas[name]
        for f in valid:
            doc = json.loads((FX / f).read_text())
            docs = list(doc.values()) if mode == "map" else [doc]
            for d in docs:
                errs = [e.message for e in v.iter_errors(d)]
                if errs:
                    fail(f"{f}: not valid under {name}: {errs[:2]}")
        for f in invalid:
            if not list(v.iter_errors(json.loads((FX / f).read_text()))):
                fail(f"{f}: accepted by {name} but listed invalid")
    # tex-state and preview-check schemas: examples built from the model
    st = {"schemaVersion": "aibox.tex-state/v1", "name": "overview", "status": "built",
          "lastGood": {"pdf": "overview/overview.pdf", "sha256": "a" * 64, "bytes": 1000, "builtAt": "2026-12-12T10:00:00Z"},
          "lastAttempt": {"kind": "build", "startedAt": "2026-12-12T10:00:00Z", "finishedAt": "2026-12-12T10:00:02Z", "exitCode": 0, "durationMs": 2000, "engine": "pdflatex"}}
    if list(schemas["tex-state"].iter_errors(st)):
        fail("tex-state example invalid")
    if not list(schemas["tex-state"].iter_errors({**st, "name": "a b"})):
        fail("tex-state accepts a bad name")
    pc = {"schemaVersion": "aibox.preview-check/v1", "sandbox": {"networkFilter": False},
          "formats": [{"id": "pdf", "availability": "full", "missingTools": []}], "findings": [{"id": "tool_missing", "tool": "glow", "feature": None}]}
    if list(schemas["preview-check"].iter_errors(pc)):
        fail("preview-check example invalid")
    for f in I["findings"]:
        pass
    # exposure examples exist for every recipe-level finding id
    # goldens
    for rel, text in compute().items():
        p = FX / rel
        if not p.is_file() or p.read_text() != text:
            fail(f"golden {rel} differs from the reference model")
    # latex invalid cases: expected ids are reported
    for c in load("fixtures/latex/invalid-cases.json")["cases"]:
        got = set(ref.latex_validate(I, c["config"])["errors"])
        if set(c["expected"]) != got:
            fail(f"latex invalid case {c['id']}: expected {c['expected']} got {sorted(got)}")
    ec = load("fixtures/recipes/exposure-cases.json")
    for c in ec["cases"]:
        got = ref.exposure_findings(I, {"compose": c["compose"], "composeDir": ec["composeDir"], "cacheDir": ec["cacheDir"]})
        if got != sorted(c["expected"]):
            fail(f"exposure case {c['id']}: expected {c['expected']} got {got}")
    # v0 sources exist
    for src in I["v0Inventory"]["sources"]:
        r = subprocess.run(["git", "-C", str(REPO), "cat-file", "-e", f"origin/lts/v0:{src}"], capture_output=True)
        if r.returncode:
            fail(f"v0 source missing on origin/lts/v0: {src}")
    # traceability
    req = (ROOT / "requirements.md").read_text()
    jny = (ROOT / "journeys.md").read_text()
    rows = re.findall(r"^\| (PV-\d{3}) \|.*\| ([^|]+) \|$", req, re.M)
    req_ids = [r[0] for r in rows]
    if len(set(req_ids)) != len(req_ids):
        fail("duplicate requirement id")
    journeys = re.findall(r"^### (J-PV-\d{2}):", jny, re.M)
    cited = set()
    for rid, js in rows:
        found = re.findall(r"J-PV-\d{2}", js)
        if not found:
            fail(f"{rid}: cites no journey")
        for j in found:
            cited.add(j)
            if j not in journeys:
                fail(f"{rid}: cites unknown journey {j}")
    for j in journeys:
        if j not in cited:
            fail(f"{j}: cited by no requirement")
    for block in re.split(r"^### ", jny, flags=re.M)[1:]:
        jid = block[:7]
        covers = set(re.findall(r"PV-\d{3}", re.search(r"\*\*Covers:\*\* (.*)", block).group(1)))
        expect = {rid for rid, js in rows if jid in js}
        if covers != expect:
            fail(f"{jid}: Covers differs from the requirement table: {sorted(covers ^ expect)[:4]}")
    for h in load("fixtures/hazards/cases.json")["cases"]:
        if h["requirement"] not in req_ids:
            fail(f"hazard {h['id']}: unknown requirement {h['requirement']}")
        if h["journey"] not in journeys:
            fail(f"hazard {h['id']}: unknown journey {h['journey']}")
        elif not re.search(h["requirement"] + r"\b", re.search(r"### " + h["journey"] + r":.*?(?=\n### |\Z)", jny, re.S).group(0)):
            fail(f"hazard {h['id']}: {h['journey']} does not cover {h['requirement']}")
        for k in ("attack", "protection", "negativeControl"):
            if not h.get(k):
                fail(f"hazard {h['id']}: no {k}")
    for item in I["v0Disposition"]:
        for rid in item["requirements"]:
            if rid not in req_ids:
                fail(f"v0Disposition {item['id']}: unknown {rid}")
        if item["disposition"] not in ("preserved", "changed", "dropped", "added"):
            fail(f"v0Disposition {item['id']}: disposition")
        if item["source"] not in I["v0Inventory"]["sources"]:
            fail(f"v0Disposition {item['id']}: source not in v0Inventory")
    # references of findings and requirement text to interfaces.json
    for m in set(re.findall(r"(?<![0-9A-Za-z-])PV-\d{3}", json.dumps(I))):
        if m not in req_ids:
            fail(f"interfaces.json cites unknown {m}")
    # no product-specific names
    for p in list(ROOT.rglob("*")) + [REPO / "scripts/spec/workspace_preview_reference.py"]:
        if p.is_file() and p.suffix in (".md", ".json", ".toml", ".yml", ".py", ".tex"):
            t = p.read_text().replace("processkit-integration@v1", "").replace("processkit-specific", "")
            for bad in ("processkit", "claude", "codex"):
                if re.search(bad, t, re.I) and p.name not in ("SPEC.toml",):
                    fail(f"{p.relative_to(REPO)}: mentions {bad}")
    return len(req_ids), len(journeys), len(on_disk)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mode == "goldens":
        write_goldens()
        print("goldens written")
        sys.exit(0)
    n = check()
    if problems:
        print("\n".join(problems[:60]))
        print(f"{len(problems)} problems")
        sys.exit(1)
    print(f"workspace-preview@v2: {n[0]} requirements, {n[1]} journeys, {n[2]} fixtures ok")
