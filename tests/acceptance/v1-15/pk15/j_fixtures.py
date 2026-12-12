"""J-PK-01: schemas compile, goldens equal the reference model, documents validate, ledgers hold, gap G1 is stated."""

from __future__ import annotations

import json
import os
import re
import shutil

from . import fx
from . import schema as js
from .core import T, journey, run

SCRIPT = "scripts/spec/check-processkit-fixtures.py"
LEDGER_SCOPE = re.compile(r"^CFG:(processkit\.|context\.|process\.|skills\.|agents\.|ai\.agents\.|mcp\.gateway\.|ai\.mcp\.gateway\."
                          r"|local\.mcp\.gateway\.|container\.resource_thresholds\.processkit)")


def pretty(v) -> str:
    return json.dumps(v, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def requirement_rows(text: str) -> list[tuple[str, str, str, str]]:
    """(id, requirement, source, verified-by) of every live requirement row (the retired table is excluded)."""
    live = text.split("## Retired identifiers")[0]
    rows = []
    for ln in live.splitlines():
        m = re.match(r"^\| (PK-\d+) \| (.*?) \| (.*?) \| (.*?) \|$", ln)
        if m:
            rows.append(m.groups())
    return rows


def retired_ids(text: str) -> set[str]:
    """Identifiers of the first column of the retired table, with ranges expanded."""
    if "## Retired identifiers" not in text:
        return set()
    out: set[str] = set()
    for ln in text.split("## Retired identifiers")[1].splitlines():
        m = re.match(r"^\| (PK-\d+)(?: to (PK-\d+))? \|", ln)
        if not m:
            continue
        lo = int(m.group(1)[3:])
        hi = int(m.group(2)[3:]) if m.group(2) else lo
        out.update(f"PK-{n:03d}" for n in range(lo, hi + 1))
    return out


def journey_rows(text: str) -> dict[str, tuple[str, list[str]]]:
    """journey id -> (kind, the covered identifiers with ranges left as 'PK-a to PK-b' parts)."""
    out = {}
    for m in re.finditer(r"^\| (J-PK-\d+) \| (Offline|Host) \| ([^|]*) \|", text, re.M):
        out[m.group(1)] = (m.group(2), [p.strip() for p in m.group(3).split(",") if p.strip()])
    return out


def expand(parts: list[str], live: list[str]) -> set[str]:
    got: set[str] = set()
    for part in parts:
        m = re.match(r"(PK-\d+) to (PK-\d+)$", part)
        if m:
            if m.group(1) in live and m.group(2) in live:
                got.update(live[live.index(m.group(1)):live.index(m.group(2)) + 1])
            else:
                got.add(part)
        else:
            got.add(part)
    return got


def covered_by(key: str, prefixes: dict[str, str]) -> str:
    for a, b in prefixes.items():
        if key.startswith(a):
            return b + key[len(a):]
    return key


def section(md: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", md, re.M | re.S)
    return m.group(1) if m else ""


@journey("J-PK-01", ["PK-132", "PK-133", "PK-140", "PK-167", "PK-170", "PK-173"])
def j_pk_01(t: T) -> None:
    c = t.c
    iface = c.interfaces
    managed = c.managed_schema()
    # ---- (a) every schema compiles
    schemas = {"managed-entries (harness-state@v2)": managed}
    for p in sorted((c.spec / "schemas").glob("*.schema.json")):
        schemas[p.name] = json.loads(p.read_text())
    t.check(len(schemas) >= 3, "the specification has its own schemas and the frozen managed-entries schema", reqs="PK-140", actual=sorted(schemas))
    for name, s in schemas.items():
        with t.case(f"(a) {name}"):
            t.eq(js.compiles(s), [], "the schema compiles", reqs="PK-140")
    # ---- (b) documents, goldens
    idx = c.json("fixtures/INDEX.json")
    for rel in idx["valid"]:
        with t.case(f"(b) valid {rel}"):
            t.eq(js.validate(c.json(f"fixtures/{rel}"), managed)[:3], [], "the document validates against managed-entries.schema.json", reqs="PK-140")
    for rel in idx["invalid"]:
        with t.case(f"(b) invalid {rel}"):
            t.check(bool(js.validate(c.json(f"fixtures/{rel}"), managed)), "the frozen schema rejects the document", reqs="PK-140")
    listed = {p for k in ("valid", "invalid") for p in idx[k]}
    on_disk = {str(p.relative_to(c.spec / "fixtures")) for d in ("valid", "invalid") for p in (c.spec / "fixtures" / d).glob("*.json")}
    t.eq(sorted(listed ^ on_disk), [], "INDEX.json lists exactly the files of valid/ and invalid/", reqs="PK-140")
    t.check(len(idx["valid"]) == 2 and len(idx["invalid"]) == 7, "2 valid and 7 invalid documents", reqs="PK-140", actual=(len(idx["valid"]), len(idx["invalid"])))
    for name in ("managed-entries.json", "empty-entries.json"):
        t.eq(js.validate(fx.source_doc(c, name), managed)[:3], [], f"pkfix/{name} validates", reqs=["PK-140", "PK-170"])
    # goldens against the reference model
    H = fx.reference(c)
    cases = c.json("fixtures/merge/cases.json")
    merge_schema = c.own_schema("merge-case")
    for case in cases:
        with t.case(f"(b) merge golden {case['id']}"):
            t.eq(js.validate(case, merge_schema)[:3], [], "the golden validates against merge-case.schema.json", reqs="PK-140")
    for cid, steps, harnesses in fx.SCENARIOS:
        with t.case(f"(b) merge golden {cid}"):
            golden = next((x for x in cases if x["id"] == cid), None)
            if golden is None:
                t.missing(f"scenario {cid} in fixtures/merge/cases.json", reqs="PK-140")
                continue
            start, out = fx.run_scenario_model(c, H, steps, harnesses)
            regenerated = {"id": cid, "note": golden.get("note"), "treeBefore": fx.digests(start), "steps": []}
            for (op, files, rows), st in zip(out, steps):
                if rows is None:
                    regenerated["steps"].append({"op": "edit", "path": ".mcp.json", "note": "the user edits pkfix-beta"})
                else:
                    regenerated["steps"].append({"op": op, "source": "managed-entries.json" if op in ("register", "status") else "empty-entries.json",
                                                 "harnesses": harnesses, "files": rows, "treeAfter": fx.digests(files)})
            t.eq(json.loads(pretty(regenerated)), json.loads(pretty(golden)), "the golden equals the output of the reference model", reqs="PK-140")
    t.eq(sorted(x["id"] for x in cases), sorted(s[0] for s in fx.SCENARIOS), "the six scenarios of the specification", reqs="PK-140")
    # calls goldens against the script runs
    calls = c.json("fixtures/calls/cases.json")
    for g in calls:
        with t.case(f"(b) calls golden {g['id']}"):
            kw = {"args": g.get("args", []), "helper": g.get("helper", True), "stub_exit": g.get("stub_exit", 0), "runs": g.get("runs", 1)}
            got = fx.run_script(c, g["mode"], tmp_root=t.tmp("calls"), **kw)
            t.eq({"exit": got["exit"], "argv": got["argv"], "stderr": got["stderr"]}, {"exit": g["exit"], "argv": g["argv"], "stderr": g["stderr"]},
                 "the script run equals the golden (exit, argv, stderr)", reqs="PK-140")
            if "sameResultEveryRun" in g:
                t.eq(got["sameResultEveryRun"], g["sameResultEveryRun"], "every run gives the same result", reqs="PK-140")
    t.check(len(calls) == 11, "11 runs of pkfix-merge.sh", reqs="PK-140", actual=len(calls))
    # inspect goldens: the reference state of both definitions, equal
    ins = {x["id"]: x for x in c.json("fixtures/inspect/cases.json")}
    for cid, rel in (("with-content-feature", "project"), ("harness-only", "project-harness-only")):
        with t.case(f"(b) inspect golden {cid}"):
            doc = fx.load_jsonc(c.path(f"fixtures/{rel}/.devcontainer/devcontainer.json"))
            t.eq(ins.get(cid, {}).get("harnessState"), H.state(doc), "the golden harnessState equals the reference state of the definition", reqs="PK-140")
    t.eq(ins.get("with-content-feature", {}).get("harnessState"), ins.get("harness-only", {}).get("harnessState"), "the two goldens are equal", reqs=["PK-140", "PK-168"])
    # the specification's own checker, when it can run (it is a uv script with jsonschema)
    script = c.repo / SCRIPT
    if script.is_file() and shutil.which("uv"):
        res = run(["uv", "run", "--script", str(script), "check"], env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/nonexistent"),
                                                                      "LANG": "C", "UV_OFFLINE": os.environ.get("UV_OFFLINE", "")}, cwd=c.repo, timeout=300)
        if res.exit == 0:
            t.check(True, "check-processkit-fixtures.py check passes", reqs="PK-140")
        elif res.exit == 1 and res.out.strip():
            t.check(False, "check-processkit-fixtures.py check reports problems", reqs="PK-140", result=res)
        else:
            t.note(f"check-processkit-fixtures.py could not run here (exit {res.exit}); this suite's own implementation of its checks was used")
    elif script.is_file():
        t.note("uv is not available: check-processkit-fixtures.py was not run; this suite's own implementation of its checks was used")
    else:
        t.missing(SCRIPT, "the offline merge driver of the specification", reqs="PK-140")
    # ---- (c) ledgers
    req_text = c.text("requirements.md")
    jr_text = c.text("journeys.md")
    ov_text = c.text("overview.md")
    rows = requirement_rows(req_text)
    ids = [r[0] for r in rows]
    retired = retired_ids(req_text)
    t.eq(len(set(ids)), len(ids), "no requirement identifier occurs twice", reqs="PK-140")
    t.eq(sorted(retired & set(ids)), [], "no identifier is both live and retired", reqs="PK-140")
    gone = [f"PK-{n:03d}" for n in range(1, 150) if f"PK-{n:03d}" not in ids and f"PK-{n:03d}" not in retired]
    t.eq(gone, [], "every identifier PK-001 to PK-149 is live or retired", reqs="PK-140")
    jrows = journey_rows(jr_text)
    cited: dict[str, set[str]] = {}
    for rid, _req, _src, ver in rows:
        js_ = re.findall(r"J-PK-\d+", ver)
        t.check(bool(js_), f"{rid} cites a journey", reqs="PK-140")
        for j in js_:
            cited.setdefault(j, set()).add(rid)
    t.eq(sorted(set(cited) - set(jrows)), [], "every cited journey exists in journeys.md", reqs="PK-140")
    live = sorted(ids)
    for j, (_kind, parts) in jrows.items():
        with t.case(f"(c) {j}"):
            t.eq(sorted(expand(parts, live) ^ cited.get(j, set())), [], "the journey lists exactly the requirements that cite it", reqs="PK-140")
    t.eq(sorted(k for k, v in jrows.items() if v[0] == "Offline"), [f"J-PK-0{n}" for n in range(1, 6)], "five offline journeys", reqs="PK-170")
    t.eq(sorted(k for k, v in jrows.items() if v[0] == "Host"), ["J-PK-06", "J-PK-07"], "two host journeys", reqs="PK-141")
    req_cells = "\n".join(" ".join(r[1:]) for r in rows)
    jr_cover = " ".join(" ".join(v[1]) for v in jrows.values())
    for name, text in (("the requirement rows of requirements.md", req_cells), ("the Covers column of journeys.md", jr_cover), ("interfaces.json", json.dumps(iface))):
        stale = sorted({x for x in re.findall(r"PK-\d{3}", text) if x in retired})
        t.eq(stale, [], f"{name} cite no retired identifier", reqs="PK-140")
    stale_ov = sorted({x for x in re.findall(r"PK-\d{3}", ov_text) if x in retired})
    if stale_ov:
        t.note(f"SPEC DEFECT SD-1: overview.md (non-normative) cites the retired identifiers {stale_ov}; not a failure of the journey")
    cf = [r["id"] for r in iface["contract"]["rules"]]
    t.eq(cf, [f"CF-{n}" for n in range(1, 12)], "the contract has CF-1 to CF-11", reqs="PK-154")
    for rid in cf:
        t.check(rid in req_text, f"{rid} is cited by a requirement", reqs="PK-140")
    # v0 ledger rows of the scope
    led = c.json("ledger/v0-parity/configuration.json", base="repo")
    cov = iface["v0MappingCoverage"]["covered_by_prefix"]
    cfgs = {x for r in iface["v0Mapping"] for x in r.get("cfg", [])}
    uncovered, scope_rows = [], 0
    for r in led:
        rid = r["id"] if isinstance(r, dict) else r
        if LEDGER_SCOPE.match(rid):
            scope_rows += 1
            if covered_by(rid, cov) not in cfgs:
                uncovered.append(rid)
    t.check(scope_rows > 0, "the v0 ledger has rows in the processkit scope", reqs="PK-133", actual=scope_rows)
    t.eq(uncovered, [], "every ledger row of the scope is covered by a v0Mapping row", reqs="PK-133")
    for r in iface["v0Mapping"]:
        t.check(all(k in r for k in ("v0", "disposition", "v1", "why")) and r["disposition"] in ("moved", "kept", "dropped"),
                f"v0Mapping row is complete with a disposition of moved, kept or dropped: {r.get('v0', '')[:50]}", reqs=["PK-133", "PK-132"])
    # gap G1
    gaps = {g["id"]: g for g in iface["gaps"]}
    g1 = gaps.get("G1")
    if t.check(g1 is not None, "interfaces.json gaps has G1", reqs="PK-167"):
        t.check(g1["exists"] is False and g1["needsFrozenChange"] is True, "G1: the capability does not exist and needs a frozen change", reqs="PK-167")
        blob = json.dumps(g1)
        t.check("inspect" in blob and "harness-state@v3" in blob, "G1 says that inspect cannot list registered entries and that harness-state@v3 is needed", reqs="PK-167")
        t.check("D-OWN-3" in json.dumps(iface["ownerDecisions"]) and "CF-9" in blob, "G1 names the owner decision and the interim of CF-9", reqs="PK-167")
    gsec = section(ov_text, "Gaps")
    row = next((ln for ln in gsec.splitlines() if ln.startswith("| G1 ")), None)
    if t.check(row is not None, "overview.md Gaps has a G1 row", reqs="PK-167"):
        t.check("harness-state@v3" in row and "inspect" in row.lower() and "No" in row, "the G1 row says that inspect cannot show the entries and that harness-state@v3 is needed", reqs="PK-167", actual=row)
    # migration handoff
    h = iface["migrationHandoff"]
    t.check(h["owner"] == "V1-20" and "recommendation" in h["rule"] and "does not invent" in h["rule"] and "untouched" in h["rule"],
            "migrationHandoff names V1-20, a recommendation, no invented reference or digest and untouched v0 files", reqs=["PK-173", "PK-132"])
