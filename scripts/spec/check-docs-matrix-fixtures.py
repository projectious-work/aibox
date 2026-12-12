#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of docs-matrix@v1 (J-DM-01): schemas, fixtures, goldens and traceability.

Usage: check-docs-matrix-fixtures.py

* every schema is Draft 2020-12 with the $id of this version;
* every fixture of fixtures/INDEX.json validates (valid) or is rejected (invalid);
* every golden equals what docs_matrix_reference.py computes;
* every code of interfaces.json occurs in a fixture and every fixture code is listed;
* requirements and journeys cite each other with equal sets; every owner question is cited.
Exits non-zero on any difference.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import DOCS_MATRIX as ROOT
import docs_matrix_reference as R

problems: list[str] = []


def fail(msg):
    problems.append(msg)


def text(p):
    return (ROOT / p).read_text()


def load(p):
    return json.loads(text(p))


schemas = {}
for p in sorted((ROOT / "schemas").glob("*.schema.json")):
    s = json.loads(p.read_text())
    Draft202012Validator.check_schema(s)
    want = f"https://github.com/projectious-work/aibox/blob/main/spec/docs-matrix/v1/schemas/{p.name}"
    if s.get("$id") != want:
        fail(f"{p.name}: $id {s.get('$id')}")
    schemas[p.name.removesuffix(".schema.json")] = Draft202012Validator(s, format_checker=FormatChecker())

iface = load("interfaces.json")
index = load("fixtures/INDEX.json")
on_disk = sorted(str(p.relative_to(ROOT / "fixtures")) for p in (ROOT / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json")
if on_disk != sorted(index["files"]):
    fail(f"INDEX.json differs from disk: {sorted(set(on_disk) ^ set(index['files']))[:5]}")

for group in index["validate"]:
    v = schemas[group["schema"]]
    for f in group["valid"]:
        errs = [e.message for e in v.iter_errors(load("fixtures/" + f))]
        if errs:
            fail(f"{f}: not valid under {group['schema']}: {errs[:2]}")
    for f in group["invalid"]:
        if not list(v.iter_errors(load("fixtures/" + f))):
            fail(f"{f}: accepted by {group['schema']} but listed invalid")

seen = {"manifest": set(), "archive": set(), "preservation": set(), "match": set()}

# ---- versions
vc = load("fixtures/versions/cases.json")
for c in vc["cases"]:
    p = R.parse_version(c["version"])
    if (p is not None) != c["valid"]:
        fail(f"version {c['version']}: validity differs")
    if c["valid"] and (R.channel_of(c["version"]) != c["channel"] or f"v{p[0]}.x" != c["line"]):
        fail(f"version {c['version']}: channel or line differs")
if sorted(vc["ordering"]["input"], key=R.precedence, reverse=True) != vc["ordering"]["descending"]:
    fail("version ordering differs")
for c in vc["cases"]:
    if bool(re.fullmatch(iface["versions"]["pattern"], c["version"])) != c["valid"]:
        fail(f"versions.pattern disagrees on {c['version']}")

# ---- profiles
profiles = {}


def profile(p):
    if p not in profiles:
        profiles[p] = load("fixtures/" + p)
    return profiles[p]


# ---- manifests
valid_manifests = [f for g in index["validate"] if g["schema"] == "release-manifest" for f in g["valid"] if "/semantic/" not in f]
for f in valid_manifests:
    m = load("fixtures/" + f)
    if R.manifest_errors(m):
        fail(f"{f}: semantic errors {R.manifest_errors(m)}")
    if text("fixtures/" + f) != R.canonical_manifest_text(m):
        fail(f"{f}: not canonical")
for c in load("fixtures/manifests/semantic-cases.json")["cases"]:
    got = R.manifest_text_errors(text("fixtures/" + c["file"])) if c.get("textLevel") else R.manifest_errors(load("fixtures/" + c["file"]))
    if got != c["errors"]:
        fail(f"semantic case {c['id']}: {got} != {c['errors']}")
    seen["manifest"].update(c["errors"])
mig = R.migrate_legacy(load("fixtures/manifests/legacy-v1-shape.json"), load("fixtures/manifests/legacy-line-config.json"),
                       load("fixtures/preservation/legacy.listing.json")["files"])
if R.canonical_manifest_text(mig) != text("fixtures/manifests/legacy-v1-shape.migrated.json"):
    fail("legacy migration golden differs")

# ---- menus
for c in load("fixtures/menus/cases.json")["cases"]:
    m = load("fixtures/" + c["manifest"])
    prof = profile(c["profile"])
    model = R.menu_model(m, c["activeBaseURL"])
    if model != load("fixtures/" + c["model"]):
        fail(f"menu {c['id']}: model differs")
    html = R.render_menu_html(model, m["siteBase"] + "releases.json", prof)
    if html != text("fixtures/" + c["html"]):
        fail(f"menu {c['id']}: html differs")
    if R.extract_menu(html) != model:
        fail(f"menu {c['id']}: html does not round-trip")
    if len([i for g in model["groups"] for i in g["items"] if i["current"]]) > 1:
        fail(f"menu {c['id']}: more than one active item")
    hidden = {r["url"] for ln in m["lines"] for r in ln["hidden"]}
    if hidden & {i["href"] for g in model["groups"] for i in g["items"]}:
        fail(f"menu {c['id']}: a hidden entry is in the menu")

# ---- All releases page
for c in load("fixtures/releases/cases.json")["cases"]:
    if R.render_releases_page(load("fixtures/" + c["manifest"])) != text("fixtures/" + c["html"]):
        fail(f"releases page {c['id']} differs")

# ---- published scripts run by node against the manifests (the two blobs that gh-pages holds: 4bf9b8ef and e709a3fd)
lc = load("fixtures/legacy-client/cases.json")
node = shutil.which("node")
BLOBS = {"legacy-client/release-menu.docsy.js": "4bf9b8ef", "legacy-client/release-menu.lts-v0.js": "e709a3fd"}
for sc, blob in BLOBS.items():
    got = subprocess.run(["git", "hash-object", str(ROOT / "fixtures" / sc)], capture_output=True, text=True).stdout.strip()
    if not got.startswith(blob):
        fail(f"{sc}: is blob {got[:8]}, not the published {blob}")
if sorted(lc["scripts"]) != sorted(BLOBS):
    fail("legacy-client scripts differ from the two published blobs")
if not node:
    fail("node not found (needed for legacy-client)")
else:
    for sc in lc["scripts"]:
        for c in lc["cases"]:
            r = subprocess.run([node, str(ROOT / "fixtures/legacy-client/harness.mjs"), str(ROOT / "fixtures" / sc),
                                str(ROOT / "fixtures" / c["manifest"]), c["pageUrl"], c["currentBase"]], capture_output=True, text=True)
            try:
                got = json.loads(r.stdout)
            except ValueError:
                fail(f"legacy-client {c['id']} with {sc}: {r.stderr[:200]}")
                continue
            if got != c["expected"][sc]:
                fail(f"legacy-client {c['id']} with {sc}: list or labels differ")
            m = load("fixtures/" + c["manifest"])
            allowed = {ln["current"]["url"] for ln in m["lines"]} | {r_["url"] for ln in m["lines"] for r_ in ln["releases"]}
            hidden = {r_["url"] for ln in m["lines"] for r_ in ln["hidden"]}
            for e in got:
                if "href" in e and (e["href"] in hidden):
                    fail(f"legacy-client {c['id']} with {sc}: shows a hidden entry {e['href']}")
            shown_releases = [e for e in got if "href" in e and e["label"] != "" and not e["label"].startswith(("Current", "v1.x preview"))]
            if {r_["version"] for ln in m["lines"] for r_ in ln["releases"]} != {e["label"] for e in shown_releases}:
                fail(f"legacy-client {c['id']} with {sc}: rendered releases differ from releases[]")
            for e in got:
                if e.get("label", "").startswith("Current (") and not re.fullmatch(r"Current \((v\d+\.\d+\.\d+|preview)\)", e["label"]):
                    fail(f"legacy-client {c['id']} with {sc}: a prerelease or null labelled Current: {e['label']}")

# ---- navigation
for c in load("fixtures/navigation/cases.json")["cases"]:
    got = R.resolve_nav(c["targetUrl"], c["pageBase"], c["pagePath"], set(c["targetExistingPaths"]), c["javascript"])
    if got != c["expected"]:
        fail(f"navigation {c['id']}: {got}")

# ---- preservation, migration, audit
pc = load("fixtures/preservation/cases.json")


targets = set()


def check_target(c):
    t = c["targetRule"]
    rules = [v["rule"] for v in c["expected"]["violations"]]
    if t is None:
        if rules:
            fail(f"{c['id']}: no targetRule but violations {rules}")
    elif t not in rules:
        fail(f"{c['id']}: targetRule {t} not in {rules}")
    else:
        targets.add(t)


def run_cases(listing_path, manifest_path, cases, line_config=None):
    base = load("fixtures/" + listing_path)["files"]
    bm = load("fixtures/" + manifest_path)
    for c in cases:
        after = R.apply_ops(base, c["ops"])
        am = load("fixtures/" + c["manifestAfter"]) if c["manifestAfter"] else bm
        got = R.preservation(c["deploy"], base, after, bm, am, line_config)
        if got != c["expected"]:
            fail(f"preservation {c['id']}: {got}")
        seen["preservation"].update(v["rule"] for v in c["expected"]["violations"])
        check_target(c)


lcfg = load("fixtures/" + pc["base"]["lineConfig"])
run_cases(pc["base"]["listing"], pc["base"]["manifest"], pc["cases"], lcfg)
run_cases(pc["generic"]["listing"], pc["generic"]["manifest"], pc["generic"]["cases"])
run_cases(pc["migration"]["listing"], pc["migration"]["manifest"], pc["migration"]["cases"], load("fixtures/" + pc["migration"]["lineConfig"]))
abase = load("fixtures/" + pc["audit"]["listing"])["files"]
am_ = load("fixtures/" + pc["audit"]["manifest"])
for c in pc["audit"]["cases"]:
    got = R.audit(R.apply_ops(abase, c["ops"]), am_)
    if got != c["expected"]:
        fail(f"audit {c['id']}: {got}")
    seen["preservation"].update(v["rule"] for v in c["expected"]["violations"])
    check_target(c)
passing = {c["deploy"]["line"] for c in pc["cases"] if c["expected"]["verdict"] == "pass"}
if passing != {"v0.x", "v1.x"}:
    fail("preservation: both directions need a passing case")
kinds = {}
for c in pc["cases"]:
    kinds.setdefault(c["id"].split("-", 2)[2], set()).add(c["deploy"]["line"])
kinds.pop("withdrawn-republished", None)  # needs a line that has a withdrawn entry
if any(len(v) != 2 for v in kinds.values()):
    fail(f"preservation: a kind is not run in both directions: {[k for k, v in kinds.items() if len(v) != 2]}")
if {c["deploy"]["line"] for c in pc["generic"]["cases"]} != {"v2.x", "v3.x"}:
    fail("generic preservation must run for both lines")

if set(iface["preservation"]["rules"]) - targets:
    fail(f"rules that are the targetRule of no case: {sorted(set(iface['preservation']['rules']) - targets)}")

# ---- profiles name their line; the two aibox profiles differ in the line only
pa, pv0 = profile("profiles/aibox.json"), profile("profiles/aibox-v0.json")
if pa["line"] != "v1.x" or pv0["line"] != "v0.x" or {k: v for k, v in pa.items() if k != "line"} != {k: v for k, v in pv0.items() if k != "line"}:
    fail("profiles aibox.json and aibox-v0.json must differ in line only")
if profile("profiles/generic.json")["line"] not in {ln["line"] for ln in load("fixtures/manifests/m05-generic.json")["lines"]}:
    fail("generic profile names a line that is not in its manifest")

# ---- oracle shape check agrees with the schema for the valid manifests
for f in valid_manifests:
    if load("fixtures/" + f)["schemaVersion"] == 2 and not R.shape_ok(load("fixtures/" + f)):
        fail(f"{f}: shape_ok rejects a schema-valid manifest")

# ---- archives
for c in load("fixtures/archives/cases.json")["cases"]:
    m = load("fixtures/" + c["manifest"])
    repo = ROOT / "fixtures" / c["repo"] if c.get("repo") else None
    got = R.check_archive(ROOT / "fixtures" / c["dir"], m, c["baseURL"], c["role"], c["line"], c["version"], profile(c["profile"]), repo)
    rep = {"verdict": "fail" if got else "pass", "violations": got}
    if rep != c["expected"]:
        fail(f"archive {c['id']}: {got}")
    seen["archive"].update(v["rule"] for v in c["expected"]["violations"])

# ---- candidates (stand-in binaries answer on a shell; the checker itself never runs a binary)
cc = load("fixtures/candidates/cases.json")
for c in cc["cases"]:
    m = load("fixtures/" + c["manifest"])
    entry = [r for ln in m["lines"] for r, _ in R.entries(ln) if r["version"] == c["version"]][0]
    stamp = load("fixtures/" + c["archive"] + "/candidate.json")
    binp = ROOT / "fixtures" / c["binary"]
    got, unchecked = R.match_candidate(entry, stamp, R.sha256_hex(binp.read_bytes()), c["target"], c["versionOutput"])
    rep = {"verdict": "fail" if got else "pass", "rules": got, "unchecked": unchecked}
    if rep != c["expected"]:
        fail(f"candidate {c['id']}: {rep}")
    seen["match"].update(c["expected"]["rules"])
    if c["expected"]["verdict"] == "pass":
        r = subprocess.run(["sh", str(binp)] + cc["journey"]["command"][1:], capture_output=True, text=True)
        try:
            ok = r.returncode == 0 and isinstance(json.loads(r.stdout), dict)
        except ValueError:
            ok = False
        if not ok:
            fail(f"candidate {c['id']}: journey command failed")

# ---- identity of the stamped candidates
for rec in ("alpha-1", "beta-1"):
    r = load(f"fixtures/candidates/{rec}.record.json")
    cid = R.candidate_id(r["version"], r["sourceTree"], r["binaries"])
    m = load("fixtures/manifests/m03-matrix.json")
    ent = [e for ln in m["lines"] for e, _ in R.entries(ln) if e["version"] == r["version"]][0]
    if ent["candidate"]["candidateId"] != cid:
        fail(f"record {rec}: candidateId differs from the manifest")
    if R.candidate_id(r["version"], r["sourceTree"], r["binaries"]) != R.candidate_id(r["version"], r["sourceTree"], r["binaries"]) or \
       R.candidate_id(r["version"], "0" * 40, r["binaries"]) == cid:
        fail(f"record {rec}: identity not sensitive to the source tree")

# ---- code coverage
listed = {"manifest": set(iface["manifest"]["semanticErrors"]), "archive": set(iface["archive"]["violationRules"]),
          "preservation": set(iface["preservation"]["rules"]), "match": set(iface["candidate"]["matching"]["rules"])}
for k in listed:
    if listed[k] - seen[k]:
        fail(f"codes without a fixture ({k}): {sorted(listed[k] - seen[k])}")
    if seen[k] - listed[k]:
        fail(f"fixture codes not listed ({k}): {sorted(seen[k] - listed[k])}")
enum = set(schemas["preservation-case"].schema["properties"]["cases"]["items"]["$ref"] and
           schemas["preservation-case"].schema["$defs"]["case"]["properties"]["expected"]["properties"]["violations"]["items"]["properties"]["rule"]["enum"])
if enum != listed["preservation"]:
    fail("preservation rule enum of the schema differs from interfaces.json")

# ---- traceability
req = text("requirements.md")
jr = text("journeys.md")
rows = {m[1]: set(re.findall(r"J-DM-\d+", m[2])) for m in re.finditer(r"^\| (DM-\d+) \|.*\| ([^|]+) \|$", req, re.M)}
jcov = {}
for m in re.finditer(r"^### (J-DM-\d+):.*?\n- \*\*Kind:\*\* (\w+)\.\n- \*\*Covers:\*\* ([^\n]*)\.\n", jr, re.M | re.S):
    jcov[m[1]] = (m[2], set(re.findall(r"DM-\d+", m[3])))
if len(rows) != len(set(re.findall(r"^\| (DM-\d+) \|", req, re.M))):
    fail("duplicate requirement id")
for rid, js in rows.items():
    if not js:
        fail(f"{rid}: verified by no journey")
    for j in js:
        if j not in jcov:
            fail(f"{rid}: cites unknown {j}")
        elif rid not in jcov[j][1]:
            fail(f"{rid}: {j} does not cover it")
for j, (kind, cov) in jcov.items():
    for r in cov:
        if r not in rows or j not in rows[r]:
            fail(f"{j}: covers {r} which does not cite it")
    n = int(j.split("-")[-1])
    if (kind == "host") != (n >= 30):
        fail(f"{j}: kind {kind} differs from its number range")
for q in iface["ownerQuestions"]:
    if not re.search(rf"\(Q{q[1:]}\)", req):
        fail(f"owner question {q} has no (Qn) marker")
for ref in set(re.findall(r"J-DM-\d+", req + text("overview.md"))):
    if ref not in jcov:
        fail(f"unknown journey {ref}")
for rid in set(re.findall(r"(?<![A-Z]-)\bDM-\d{3}\b", jr + text("overview.md"))):
    if rid not in rows:
        fail(f"unknown requirement {rid}")
toml = text("SPEC.toml")
if 'status = "draft"' not in toml and 'status = "frozen"' not in toml:
    fail("SPEC.toml status")

print(f"requirements {len(rows)}, journeys {len(jcov)} ({sum(1 for k, _ in jcov.values() if k == 'offline')} offline), schemas {len(schemas)}, fixtures {len(index['files'])}")
if problems:
    print("\n".join(problems), file=sys.stderr)
    sys.exit(1)
print("docs-matrix fixtures: ok")
