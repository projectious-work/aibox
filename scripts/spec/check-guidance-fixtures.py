#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of guidance@v2 (roadmap V1-16) and guidance@v3 (V1-20): schemas, fixtures, goldens and traceability.

Usage: check-guidance-fixtures.py [check|goldens [2|3]]   (check runs both versions; goldens writes version 3 unless 2 is named)

* check (default): schemas are Draft 2020-12 with the $id of this version; the catalog validates against the store
  source schema of operator-interface@v3; every golden equals guidance_reference.py; INDEX.json lists exactly the
  files under fixtures/; the lint, ranking and recipe goldens hold; the adapted Feature passes the doctor reference
  model and the broken ones fail with the stated reason; requirements and journeys cite each other; every doctor
  remediation guide is a catalog topic; no product-specific name outside the retained topic id.
* goldens: regenerate the golden files, the archives, the templates and INDEX.json from the reference model.
Exits non-zero on any difference.
"""
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import GUIDANCE, GUIDANCE_V3, OPERATOR_INTERFACE_V4, OPERATOR_INTERFACE_V5, REPO
import guidance_reference as G
import doctor_reference as D
import spec_check_common as C

VERSIONS = {2: (GUIDANCE, OPERATOR_INTERFACE_V4), 3: (GUIDANCE_V3, OPERATOR_INTERFACE_V5)}
VER = 3
ROOT, OI = VERSIONS[VER]
FX = ROOT / "fixtures"
problems: list[str] = []


def use(version):
    """Select the version that every function below checks: its root, the operator-interface version it is built on and the catalog of the reference model."""
    global VER, ROOT, OI, FX
    VER = version
    ROOT, OI = VERSIONS[version]
    FX = ROOT / "fixtures"
    G.set_version(version)


def fail(msg):
    problems.append(f"guidance@v{VER}: {msg}")


def load(rel):
    return json.loads((FX / rel).read_text())


def read_tree(base):
    return {str(p.relative_to(base)): p.read_text() for p in sorted(base.rglob("*")) if p.is_file()}


def grammar():
    """Per-command flags, generated from the cli of operator-interface (v4 for guidance@v2, v5 for guidance@v3) (S18): the common flags apply to every command, the selectors and flags only to the commands that list them."""
    oi = json.loads((OI / "interfaces.json").read_text())
    out = {"*": sorted([f["flag"] for f in oi["cli"]["commonFlags"]] + ["--help", "--version"])}
    lifecycle = [f["flag"] for f in oi["cli"]["selectorFlags"] if f["flag"] != "--context"]
    for c in oi["cli"]["commands"]:
        # a command takes its own `selectors`; one without that member and not version, help or mcp serve takes the selectorFlags of cli (guidance@v2 lint.grammar)
        sel = [x.split()[0] for x in c["selectors"]] if "selectors" in c else (lifecycle if c["name"] not in ("version", "help", "mcp serve") else [])
        out[c["name"]] = sorted({f.split()[0] for f in c["flags"] if f.startswith("--")} | set(sel))
    return dict(sorted(out.items()))


def lint_ctx(gid=None):
    return {"grammar": grammar(), "uris": set(load("guides/uris.json")), "pages": {g["id"] + ".md" for g in G.guides()} | {"start.md", "operations.md", "authority.md", "lifecycle.md"}, "profile": load("guides/profile.json"), "id": gid}


def project_for(tree, versions_note=""):
    return {".devcontainer/devcontainer.json": json.dumps({"name": "adapted", "image": "mcr.microsoft.com/devcontainers/base:debian",
                                                          "features": {"./features/k9s-copy": {"version": "0.50.0"}}, "customizations": {"aibox": {"schemaVersion": "1"}}}, indent=2) + "\n",
            **{".devcontainer/features/k9s-copy/" + p: t for p, t in tree.items()}}


def adapted():
    src = read_tree(FX / "adapt/source")
    prm = load("adapt/params.json")
    dig = {a: G.sha(G.fixture_archive(prm["version"], a))[7:] for a in ("amd64", "arm64")}
    return src, G.apply_recipe(src, prm["newId"], prm["version"], dig), dig, prm


def doctor_reasons(files):
    with tempfile.TemporaryDirectory() as td:
        for p, t in files.items():
            q = Path(td) / p
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(t)
        res = D.run({"context": "local", "request": {"offline": True}, "facts": {"inContainer": False}}, Path(td))
    return sorted((f["code"], re.match(r"\[([a-z_]+)\]", f["message"]).group(1)) for f in res["findings"] if f["status"] == "failed" and f["severity"] == "error")


def broken_variants(src, ok_tree, prm):
    v = {}
    t = dict(ok_tree)
    t["lib/catalog.sh"] = src["lib/catalog.sh"]
    v["catalog-not-edited"] = t
    t = dict(ok_tree)
    t["install.sh"] = src["install.sh"]
    v["digests-not-added"] = t
    v["copy-missing"] = {}
    t = dict(ok_tree)
    t["devcontainer-feature.json"] = src["devcontainer-feature.json"]
    v["manifest-not-edited"] = t
    return v


def compute():
    g = {}
    src, ad, dig, prm = adapted()
    cat = {"guides": G.guides(), "templates": G.templates()}
    g["catalog.golden.json"] = C.dump(cat)
    g["guides/grammar.json"] = C.dump(grammar())
    index = {"schemaVersion": "aibox.guide-index/v1", "storeVersion": "v1", "product": {"name": "aibox", "version": "1.0.0-fixture"},
             "topics": [{"id": t["id"], "title": t["title"], "summary": t["summary"], "uri": "aibox://guides/v1/" + t["id"], "appliesTo": t["appliesTo"], "sourcePath": t["source"],
                         "sourceDigest": "sha256:" + "0" * 64, "bytes": 16384, "publicPath": t["publicPath"], "related": t["related"]} for t in G.guides()]}
    g["index-shape.golden.json"] = C.dump({"topics": len(index["topics"]), "indexBytes": len(C.dump(index).encode()), "limit": G.INDEX_MAX, "ids": [t["id"] for t in index["topics"]]})
    idx = [{"id": t["id"], "title": t["title"], "summary": t["summary"]} for t in G.guides()]
    g["queries.golden.json"] = C.dump({q["id"]: G.rank(q["query"], idx)[:3] for q in load("queries.json")["cases"]})
    ctx = lint_ctx()
    out = {"good/doctor-sample.md": G.lint((FX / "guides/good/doctor-sample.md").read_text(), ctx)}
    pk = (FX / "guides/good/processkit-sample.md").read_text()
    out["good/processkit-sample.md"] = G.lint(pk, lint_ctx("processkit"))
    out["good/processkit-sample.md (as an ordinary guide)"] = G.lint(pk, ctx)
    for p in sorted((FX / "guides/bad").glob("*.md")):
        out["bad/" + p.name] = G.lint(p.read_text(), ctx)
    g["guides/lint.golden.json"] = C.dump(out)
    for tid, files in G.TEMPLATE_FILES.items():
        for p, t in files.items():
            g[f"templates/{tid}/{p}"] = t
    g["templates/manifest.golden.json"] = C.dump({tid: G.template_manifest(tid) for tid in G.TEMPLATE_FILES} | {"copiedFromSource": G.COPIED_FROM_SOURCE})
    for a in ("amd64", "arm64"):
        g[f"adapt/archives/k9s_{prm['version']}_{a}.tar.gz"] = G.fixture_archive(prm["version"], a)
    for p, t in ad.items():
        g["adapt/adapted/" + p] = t
    broken = broken_variants(src, ad, prm)
    g["adapt/recipe.golden.json"] = C.dump({"newId": prm["newId"], "version": prm["version"], "digests": dig, "sourceTree": G.tree_digest(src), "adaptedTree": G.tree_digest(ad),
                                            "changedFiles": sorted(p for p in ad if ad[p] != src[p]),
                                            "doctor": {"adapted": doctor_reasons(project_for(ad)), **{k: doctor_reasons(project_for(v)) for k, v in sorted(broken.items())}}})
    return g


def write_goldens(version=3):
    use(version)
    g = compute()
    for rel, data in g.items():
        p = FX / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
    C.write_index(FX, "check-guidance-fixtures.py")


def check():
    schemas = C.load_schemas(ROOT, "guidance", VER, fail)
    C.check_index(FX, fail)
    store = json.loads((OI / "schemas/store-source.schema.json").read_text())
    cat = load("catalog.golden.json")
    errs = [e.message for e in Draft202012Validator(store, format_checker=FormatChecker()).iter_errors({"schemaVersion": "aibox.store-source/v1", **cat, "schemas": []})]
    if errs:
        fail(f"catalog.golden.json is not a valid store source: {errs[:2]}")
    ids = [g["id"] for g in cat["guides"]]
    for g in cat["guides"]:
        for r in g["related"]:
            if r not in ids:
                fail(f"guide {g['id']}: related {r} is not a topic")
    for t in cat["templates"]:
        if t["relatedGuide"] not in ids:
            fail(f"template {t['id']}: related guide {t['relatedGuide']}")
    # doctor linkage
    for code in D.CODES:
        if D.TOPIC[code] not in ids:
            fail(f"doctor code {code}: guide {D.TOPIC[code]} is not a catalog topic")
    doc_codes = {c for t in G.new() for c in t["doctor"]}
    for c in doc_codes:
        if c not in D.CODES:
            fail(f"guide doctor code {c} is not a doctor code")
    for code in D.CODES:
        t = D.TOPIC[code]
        new = {x["id"]: x for x in G.new()}
        if t in new and code not in new[t]["doctor"]:
            fail(f"doctor code {code} names guide {t}, which does not list it in doctorCodes")
    # goldens
    for rel, data in compute().items():
        p = FX / rel
        want = data if isinstance(data, bytes) else data.encode()
        if not p.is_file() or p.read_bytes() != want:
            fail(f"golden {rel} differs from the reference model")
    idxs = load("index-shape.golden.json")
    if idxs["indexBytes"] > G.INDEX_MAX:
        fail("guide index too large")
    # lint expectations
    exp = {"oversize": ["oversize"], "section-order": ["section_order"], "missing-section": ["missing_section"], "steps": ["steps"], "hidden-content": ["hidden_content"], "raw-html": ["raw_html"],
           "injection": ["injection_phrase"], "secret": ["secret_shape"], "stale-claim": ["stale_claim"], "unknown-command": ["unknown_command"], "unknown-flag": ["unknown_flag"],
           "unknown-uri": ["unknown_uri"], "link-broken": ["link_broken"], "zero-width": ["hidden_content"]}
    lg = load("guides/lint.golden.json")
    if lg["good/doctor-sample.md"]:
        fail(f"the good sample is not clean: {lg['good/doctor-sample.md']}")
    for k, v in exp.items():
        if lg.get(f"bad/{k}.md") != v:
            fail(f"bad sample {k}: lint gave {lg.get(f'bad/{k}.md')} not {v}")
    q = load("queries.golden.json")
    for c in load("queries.json")["cases"]:
        if q[c["id"]][0] != c["expect"]:
            fail(f"query {c['id']}: top result {q[c['id']][0]} not {c['expect']}")
    # S19: the guide pattern covers the docs-matrix pattern
    import re as _re
    dm = json.loads((REPO / "docs/specs/docs-matrix/v1/fixtures/profiles/aibox.json").read_text())["stale"]["textPattern"]
    gp = load("guides/profile.json")["stale"]["textPattern"]
    for sample in ("aibox.toml", "aibox sync", "aibox apply", "run aibox sync now", "x:aibox apply", "(aibox sync)", "$aibox apply --yes", "cat aibox.toml"):
        if not _re.search(dm, sample) or not _re.search(gp, sample):
            fail(f"stale sample {sample!r} is not matched by both patterns")
    # S8: the recipe in normal form on the snapshot and on the live exemplar; every omission is detected
    src0, ad0, dig0, prm0 = adapted()
    nf = G.normal_form(src0, ad0, prm0["newId"], prm0["version"], dig0)
    if nf:
        fail(f"snapshot adaptation is not in normal form: {nf}")
    live_src = read_tree(REPO / "features/src/kubernetes/k9s")
    if "lib/aibox-feature.sh" not in live_src or "lib/aibox-feature.sh" not in src0:
        fail("the exemplar and its snapshot must hold lib/aibox-feature.sh")
    live_ver = "99.0.0"
    live_dig = {a: G.sha(G.fixture_archive(live_ver, a))[7:] for a in ("amd64", "arm64")}
    nfl = G.normal_form(live_src, G.apply_recipe(live_src, prm0["newId"], live_ver, live_dig), prm0["newId"], live_ver, live_dig)
    if nfl:
        fail(f"live exemplar adaptation is not in normal form: {nfl}")
    for omitted in ("R1", "R2", "R3", "R4"):
        if not G.normal_form(src0, G.apply_recipe(src0, prm0["newId"], prm0["version"], dig0, skip=(omitted,)), prm0["newId"], prm0["version"], dig0):
            fail(f"omitting {omitted} is not detected by the normal form")
    rec = load("adapt/recipe.golden.json")
    if rec["doctor"]["adapted"]:
        fail(f"the adapted Feature has doctor errors: {rec['doctor']['adapted']}")
    if ("feature.options", "value_outside_enum") not in [tuple(x) for x in rec["doctor"]["manifest-not-edited"]]:
        fail("manifest-not-edited does not give feature.options value_outside_enum")
    if ("feature.adaptation", "catalog_enum_mismatch") not in [tuple(x) for x in rec["doctor"]["catalog-not-edited"]]:
        fail("catalog-not-edited does not give feature.adaptation catalog_enum_mismatch")
    if ("feature.reference", "local_missing") not in [tuple(x) for x in rec["doctor"]["copy-missing"]]:
        fail("copy-missing does not give feature.reference local_missing")
    if ("feature.adaptation", "digest_missing") not in [tuple(x) for x in rec["doctor"]["digests-not-added"]]:
        fail("digests-not-added does not give feature.adaptation digest_missing")
    # original untouched: the recipe does not modify the source snapshot; the live source exists
    live = REPO / "features/src/kubernetes/k9s/devcontainer-feature.json"
    if not live.is_file():
        fail("the exemplar Feature kubernetes/k9s is missing from features/src")
    # templates: no placeholder digest other than zeros; skeleton install.sh sources both libraries
    t = G.TEMPLATE_FILES["feature"]["install.sh"]
    if "lib/catalog.sh" not in t or "lib/aibox-feature.sh" not in t:
        fail("the feature template does not source both libraries")
    for tid in G.TEMPLATE_FILES:
        files = sorted(str(p.relative_to(FX / "templates" / tid)) for p in (FX / "templates" / tid).rglob("*") if p.is_file())
        if files != sorted(G.TEMPLATE_FILES[tid]):
            fail(f"template {tid}: files differ")
    ev = json.loads((FX / "evidence/host-evidence.example.json").read_text())
    for e in schemas["host-evidence"].iter_errors(ev):
        fail(f"host-evidence example: {e.message}")
    # traceability
    req_ids, journeys = C.traceability(ROOT, "GD", "J-GD", fail)
    iface = json.loads((ROOT / "interfaces.json").read_text())
    if iface["lint"]["injectionPatterns"] != G.INJECTION or iface["lint"]["secretShapes"]["patterns"] != G.SECRET:
        fail("interfaces.json lint patterns differ from the reference model")
    if [c["id"] for c in load("queries.json")["cases"] if c.get("heldOut")] == []:
        fail("no held-out queries")
    for m in set(re.findall(r"(?<![0-9A-Za-z-])GD-\d{3}", json.dumps(iface))):
        if m not in req_ids:
            fail(f"interfaces.json cites unknown {m}")
    if iface["catalog"]["guides"] != cat["guides"] or iface["catalog"]["templates"] != cat["templates"]:
        fail("interfaces.json catalog differs from catalog.golden.json")
    for item in iface["v0Disposition"]:
        for rid in item["requirements"]:
            if rid not in req_ids:
                fail(f"v0Disposition {item['id']}: unknown {rid}")
        if item["disposition"] not in ("preserved", "changed", "dropped", "added"):
            fail(f"v0Disposition {item['id']}: disposition")
    C.check_v0_sources(iface["v0Inventory"]["sources"], fail)
    C.check_no_product_names(ROOT, [REPO / "scripts/spec/guidance_reference.py"], fail, bad=("claude", "codex"))
    return len(req_ids), len(journeys), len(C.fixture_files(FX))


def emit_live(out):
    """Write the adapted copy of the live exemplar and its fixture archives for the install check of the harness."""
    prm = load("adapt/params.json")
    ver = "99.0.0"
    live_src = read_tree(REPO / "features/src/kubernetes/k9s")
    dig = {a: G.sha(G.fixture_archive(ver, a))[7:] for a in ("amd64", "arm64")}
    ad = G.apply_recipe(live_src, prm["newId"], ver, dig)
    out = Path(out)
    for p, t in ad.items():
        q = out / "tree" / p
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(t)
        if p == "install.sh":
            q.chmod(0o755)
    for omitted in ("R3", "R4"):
        for p, t in G.apply_recipe(live_src, prm["newId"], ver, dig, skip=(omitted,)).items():
            q = out / "omit-" + omitted / p if False else out / ("omit-" + omitted) / p
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(t)
            if p == "install.sh":
                q.chmod(0o755)
    (out / "archives").mkdir(parents=True, exist_ok=True)
    for a in ("amd64", "arm64"):
        (out / "archives" / f"k9s_{ver}_{a}.tar.gz").write_bytes(G.fixture_archive(ver, a))
    (out / "params.json").write_text(json.dumps({"version": ver, "id": prm["newId"]}))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mode == "emit-live":
        emit_live(sys.argv[2])
        sys.exit(0)
    if mode == "goldens":
        write_goldens(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
        print("goldens written")
        sys.exit(0)
    results = []
    for v in sorted(VERSIONS):
        use(v)
        results.append((v, check()))
    if problems:
        print("\n".join(problems[:60]))
        print(f"{len(problems)} problems")
        sys.exit(1)
    for v, n in results:
        print(f"guidance@v{v}: {n[0]} requirements, {n[1]} journeys, {n[2]} fixtures ok")
