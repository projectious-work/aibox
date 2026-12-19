"""J-DM-07 (archive and preview-root trees) and J-DM-08 (cross-line preservation, migration, audit)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from . import model as M
from .core import journey


@journey("J-DM-07", ["DM-007", "DM-020", "DM-021", "DM-022", "DM-023", "DM-024", "DM-025", "DM-026", "DM-027", "DM-028", "DM-030", "DM-045", "DM-093"])
def j07(t):
    """J-DM-07 covers DM-007, DM-020 to DM-028, DM-030, DM-045, DM-093: `archive check` on every tree of the fixture."""
    c = t.c
    cases = c.json("archives/cases.json")["cases"]
    seen_rules: set[str] = set()
    for case in cases:
        with t.case(case["id"]):
            args = ["archive", "check", t.fx(case["dir"]), "--manifest", t.fx(case["manifest"]), "--profile", t.fx(case["profile"]),
                    "--role", case["role"], "--line", case["line"], "--base-url", case["baseURL"]]
            if case.get("version"):
                args += ["--version", case["version"]]
            if case.get("repo"):
                args += ["--repo", t.fx(case["repo"])]
            res = t.dm(args)
            if t.check(res.stdout.strip() != b"", "archive check answers", reqs="DM-007", result=res):
                exp = case["expected"]
                doc = res.json()
                t.eq({"verdict": doc.get("verdict"), "violations": doc.get("violations")}, exp, "verdict and violations equal the case", reqs=["DM-007", "DM-020", "DM-025", "DM-026", "DM-027", "DM-028"], result=res)
                t.eq(res.exit, 0 if exp["verdict"] == "pass" else 1, "exit 0 exactly for a pass", reqs="DM-007")
                seen_rules |= {v["rule"] for v in exp["violations"]}
    declared = set(c.interfaces["archive"]["violationRules"])
    t.eq(sorted(declared - seen_rules), [], "every archive rule of interfaces.json is exercised by a case", reqs="DM-007")
    # a tamper of a valid tree is found through the checker, not only through the fixture
    with t.case("tamper"):
        import shutil
        case = cases[0]
        cp = t.tmp("tamper") / "a"
        shutil.copytree(c.path(case["dir"]), cp)
        page = cp / "docs/getting-started/index.html"
        page.write_bytes(page.read_bytes() + b"\n<!-- edit -->\n")
        res = t.dm(["archive", "check", cp, "--manifest", t.fx(case["manifest"]), "--profile", t.fx(case["profile"]), "--role", "archive",
                    "--line", case["line"], "--version", case["version"], "--base-url", case["baseURL"], "--repo", t.fx(case["repo"])])
        t.check(res.stdout.strip() != b"" and res.exit == 1 and "tree_digest_mismatch" in [v["rule"] for v in res.json().get("violations", [])],
                "a one-line edit of a published page is tree_digest_mismatch", reqs=["DM-021", "DM-022"], result=res)


def apply_ops(listing: dict, ops: list[dict]) -> dict:
    out = dict(listing)
    for o in ops:
        if o["op"] == "delete":
            out.pop(o["path"], None)
        else:
            out[o["path"]] = o["value"] if "value" in o else o["sha256"]
    return out


def write_listing(t, files: dict, name: str) -> Path:
    p = t.tmp("listing") / name
    p.write_text(json.dumps(M.listing_doc(files), indent=1, sort_keys=True) + "\n")
    return p


def run_preserve(t, deploy: dict, before: dict, after: dict, bm: Path, am: Path, lines: str | None = None):
    args = ["preserve", "check", "--before-listing", write_listing(t, before, "before.json"), "--after-listing", write_listing(t, after, "after.json"),
            "--before-manifest", bm, "--after-manifest", am, "--line", deploy["line"]]
    if deploy.get("version"):
        args += ["--version", deploy["version"]]
    if deploy.get("migrate"):
        args.append("--migrate")
    if lines:  # SPEC DEFECT SD-3: a schema version 1 before-manifest needs the line config even without --migrate
        args += ["--lines", lines]
    return t.dm(args)


@journey("J-DM-08", ["DM-008", "DM-013", "DM-014", "DM-017", "DM-018", "DM-019", "DM-029", "DM-060", "DM-061", "DM-062", "DM-063", "DM-064", "DM-065", "DM-066", "DM-067", "DM-068", "DM-074", "DM-078", "DM-091", "DM-093"])
def j08(t):
    """J-DM-08 covers DM-008, DM-013, DM-014, DM-017 to DM-019, DM-029, DM-060 to DM-068, DM-074, DM-078, DM-091, DM-093: the guard in both directions, migration and audit."""
    c = t.c
    pc = c.json("preservation/cases.json")
    seen: set[str] = set()
    passed_lines: set[str] = set()
    members = [("cases", pc["base"]["listing"], pc["base"]["manifest"], pc["cases"], pc["base"]["lineConfig"]),
               ("generic", pc["generic"]["listing"], pc["generic"]["manifest"], pc["generic"]["cases"], None),
               ("migration", pc["migration"]["listing"], pc["migration"]["manifest"], pc["migration"]["cases"], pc["migration"]["lineConfig"])]
    for member, lst, man, cases, lcfg in members:
        base = c.json(lst)["files"]
        for case in cases:
            with t.case(f"{member}/{case['id']}"):
                after = apply_ops(base, case["ops"])
                am = t.fx(case["manifestAfter"]) if case.get("manifestAfter") else t.fx(man)
                res = run_preserve(t, case["deploy"], base, after, Path(t.fx(man)), Path(am), t.fx(lcfg) if lcfg and member == "migration" else None)
                exp = case["expected"]
                if t.check(res.stdout.strip() != b"", "preserve check prints a report", reqs="DM-065", result=res):
                    doc = res.json()
                    t.eq({"verdict": doc.get("verdict"), "violations": doc.get("violations")}, exp, "the report equals expected", reqs=["DM-060", "DM-061", "DM-062", "DM-063", "DM-066", "DM-067"], result=res)
                    viols = doc.get("violations", [])
                    t.eq(viols, sorted(viols, key=lambda v: (v["rule"], v["path"])), "violations are sorted by rule then path", reqs="DM-065")
                t.eq(res.exit, 0 if exp["verdict"] == "pass" else 1, "exit 1 exactly when the verdict is fail", reqs="DM-065", result=res)
                seen |= {v["rule"] for v in exp["violations"]}
                if exp["verdict"] == "pass" and member != "migration":
                    passed_lines.add(f"{member}:{case['deploy']['line']}")
    t.check({"cases:v0.x", "cases:v1.x", "generic:v2.x", "generic:v3.x"} <= passed_lines, "a passing deployment exists for each line, in both directions", reqs=["DM-064", "DM-093"], actual=sorted(passed_lines))
    declared = set(c.interfaces["preservation"]["rules"])
    t.eq(sorted(declared - seen), [], "every guard rule of interfaces.json is exercised by a case", reqs="DM-065")
    # site audit
    abase = c.json(pc["audit"]["listing"])["files"]
    for case in pc["audit"]["cases"]:
        with t.case(f"audit/{case['id']}"):
            lf = write_listing(t, apply_ops(abase, case["ops"]), "audit.json")
            res = t.dm(["site", "audit", "--listing", lf, "--manifest", t.fx(pc["audit"]["manifest"])])
            if t.check(res.stdout.strip() != b"", "site audit prints a report", reqs="DM-068", result=res):
                doc = res.json()
                t.eq({"verdict": doc.get("verdict"), "violations": doc.get("violations")}, case["expected"], "the audit report equals expected", reqs="DM-068", result=res)
            t.eq(res.exit, 0 if case["expected"]["verdict"] == "pass" else 1, "exit 1 exactly when the verdict is fail", reqs="DM-068")
    # fail closed: an internal error is never a pass
    base = c.json(pc["base"]["listing"])["files"]
    ok_case = next(x for x in pc["cases"] if x["id"] == "p-v1.x-add-release")
    after = apply_ops(base, ok_case["ops"])
    bm = Path(t.fx(pc["base"]["manifest"]))
    am_ok = c.json(ok_case["manifestAfter"])
    with t.case("fail closed"):
        junk = t.tmp("junk") / "after.json"
        junk.write_text("{not json")
        res = run_preserve(t, ok_case["deploy"], base, after, bm, junk)
        t.check(res.exit != 0, "an unreadable manifest never exits 0", reqs="DM-066", result=res)
        if res.exit == 1:
            t.check(res.stdout.strip() != b"" and res.json().get("verdict") == "fail", "and exit 1 comes with a fail report", reqs="DM-066", result=res)
        for sv in (7, 0, "2"):
            bad = copy.deepcopy(am_ok)
            bad["schemaVersion"] = sv
            p = t.tmp("sv") / "after.json"
            p.write_text(M.manifest_text(bad))
            res = run_preserve(t, ok_case["deploy"], base, after, bm, p)
            t.check(res.stdout.strip() != b"" and res.exit == 1 and res.json() == {"verdict": "fail", "violations": [{"path": "releases.json", "rule": "manifest_invalid"}]},
                    f"an unknown schemaVersion ({sv!r}) is only manifest_invalid", reqs="DM-066", result=res)
        gone = run_preserve(t, ok_case["deploy"], base, after, bm, Path(t.tmp("g") / "none.json"))
        t.check(gone.exit != 0, "a missing manifest file never exits 0", reqs="DM-066", result=gone)
    # the migration keeps v0 untouched and hides the old alpha: independent of the guard's golden
    with t.case("migration is never a pass when v0 is touched"):
        mbase = c.json(pc["migration"]["listing"])["files"]
        mc = next(x for x in pc["migration"]["cases"] if x["id"] == "m01-migrate")
        touched = apply_ops(mbase, mc["ops"] + [{"op": "delete", "path": next(p for p in mbase if p.startswith("v0.x/"))}])
        res = run_preserve(t, mc["deploy"], mbase, touched, Path(t.fx(pc["migration"]["manifest"])), Path(t.fx(mc["manifestAfter"])), t.fx(pc["migration"]["lineConfig"]))
        t.check(res.exit == 1 and "archive_removed" in [v["rule"] for v in res.json().get("violations", [])], "removing a v0 archive file during the migration is archive_removed", reqs=["DM-018", "DM-062"], result=res)
