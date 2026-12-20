"""J-RV-01: contract coherence. The frozen files are unchanged; the contract checks of the repository pass; every schema, fixture and
invalid fixture behaves; every requirement cites existing journeys and every journey is cited; the v0 inventory is complete."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .lib import SPEC_REL, T, journey, rc, run, sha256_file


def sh(t: T, argv: list[str], timeout: int = 600):
    return run(argv, env={"PATH": "/usr/local/bin:/usr/local/go/bin:/usr/bin:/bin", "HOME": str(t.tmp("home")), "LC_ALL": "C.UTF-8", "UV_CACHE_DIR": str(t.tmp("uvcache"))},
               cwd=t.tools.repo, timeout=timeout)


INVALID = {  # directory of invalid fixtures -> (schema, how to read the instance)
    "delivery/invalid": ("pins", None),
    "evidence/invalid": ("host-evidence", None),
    "render/invalid": ("generation-manifest", None),
    "web/invalid": ("web-result", None),
}


@journey("J-RV-01", "offline", ["RV-001", "RV-008", "RV-110", "RV-111", "RV-120", "RV-124"])
def j01(t: T) -> None:
    c = rc(t)
    repo = t.tools.repo
    with t.case("frozen files"):
        probs = c.freeze_problems()
        t.eq(probs, {"missing": [], "changed": []}, "every file of FREEZE.sha256 exists and is unchanged", reqs="RV-124")
        listed = {name for _, name in c.freeze_entries()}
        on_disk = {p.relative_to(c.spec).as_posix() for p in c.spec.rglob("*") if p.is_file() and p.name != "FREEZE.sha256"}
        t.eq(sorted(on_disk - listed), [], "every file of the specification is listed in FREEZE.sha256", reqs="RV-124")
    for name, argv in (("validate-contracts", [t.tools.uv or "uv", "run", "--script", "scripts/spec/validate-contracts.py"]),
                       ("check-specs", ["python3", ".standards/standards.py", "check-specs", "--base", "origin/main"])):
        with t.case(name):
            if argv[0] == "uv" and not t.tools.uv:
                t.missing("uv", f"{name} runs with uv", reqs="RV-124")
                continue
            r = sh(t, argv)
            if name == "check-specs":
                if r.exit != 0 and re.search(r"unknown revision|bad revision|ambiguous argument|not a valid (ref|object)|Needed a single revision", r.out + r.err):
                    t.missing("origin/main", "check-specs --base origin/main needs the remote branch main in this checkout", reqs="RV-124")
                    continue
                mine = [ln for ln in (r.out + r.err).splitlines() if ln.startswith("error:") and "docs/specs/workspace-review/" in ln]
                t.check(not mine, "check-specs reports no error under docs/specs/workspace-review/ (errors of other specifications are not counted)", reqs="RV-124", result=r, actual=mine[:5])
            else:
                t.check(r.exit == 0, "validate-contracts exits 0 with the checks of workspace_review_checks.py registered", reqs="RV-124", result=r)
    with t.case("schemas"):
        for p in sorted((c.spec / "schemas").glob("*.json")):
            d = json.loads(p.read_text())
            t.eq(d.get("$schema"), "https://json-schema.org/draft/2020-12/schema", f"{p.name} is Draft 2020-12", reqs="RV-124")
            t.eq(d.get("$id"), f"https://github.com/projectious-work/aibox/blob/main/{SPEC_REL.replace("docs/specs/", "spec/", 1)}/schemas/{p.name}", f"{p.name} has its $id", reqs="RV-124")
    with t.case("fixtures validate and invalid fixtures are rejected"):
        fx = c.fixture
        t.eq(c.validate("pins", fx("delivery/pins.draft.json")), [], "pins.draft.json validates", reqs="RV-003")
        for e in fx("errors/valid.json")["errors"]:
            t.eq(c.validate("review-error", e), [], f"error {e['error']} validates", reqs="RV-022")
        t.check(bool(c.validate("review-error", fx("errors/invalid-credential-in-message.json"))), "a credential in an error message is rejected", reqs="RV-053")
        t.eq(c.validate("host-evidence", fx("evidence/host-evidence.example.json")), [], "the host evidence example validates", reqs="RV-122")
        for ev in fx("logs/valid.json")["events"]:
            t.eq(c.validate("log-event", ev), [], f"log event {ev['event']} validates", reqs="RV-052")
        # RV-R24 (SD-6): the schema of a review event refers to the schema of settings-and-logging; a violation of that base alone must be
        # rejected, so the reference is resolved and applied by this validator (crosscheck-log.py repeats it with jsonschema).
        sample = fx("logs/valid.json")["events"][0]
        for label, bad in (("without sequence", {k: v for k, v in sample.items() if k != "sequence"}), ("with a timestamp that is not UTC", {**sample, "timestamp": "yesterday"}),
                           ("with the severity fatal", {**sample, "severity": "fatal"}), ("with a member that the base schema does not know", {**sample, "extra": 1}),
                           ("with the component of another tool", {**sample, "component": "aibox"})):
            t.check(bool(c.validate("log-event", bad)), f"a log event {label} is rejected (the base schema of settings-and-logging is resolved)", reqs="RV-052")
        for item in fx("logs/invalid.json")["events"]:
            t.check(bool(c.validate("log-event", item["event"])), f"log event case {item['id']} is rejected", reqs="RV-052")
        t.eq(c.validate("web-result", fx("web/result.example.json")), [], "the web result example validates", reqs="RV-062")
        for sub, (schema, _) in INVALID.items():
            for p in sorted((c.spec / "fixtures" / sub).glob("*.json")):
                doc = json.loads(p.read_text())
                t.check(bool(c.validate(schema, doc)), f"{sub}/{p.name} is rejected by {schema}", reqs="RV-124")
        for p in sorted((c.spec / "fixtures" / "render").glob("r0*/manifest.json")):
            t.eq(c.validate("generation-manifest", json.loads(p.read_text())), [], f"{p.parent.name}/manifest.json validates", reqs="RV-080")
        for case in fx("doctor/cases.json")["cases"]:
            t.eq(c.validate("review-status", case["expect"]), [], f"doctor case {case['id']} validates", reqs="RV-090")
        for case in fx("diff/cases.json")["diff"]:
            doc = {"schemaVersion": "aibox.review-diff/v1", "selector": case["selector"], "pager": "none", "truncated": False, **case["expect"]}
            t.eq(c.validate("diff-summary", doc), [], f"diff case {case['id']} validates", reqs="RV-017")
        for case in fx("diff/cases.json")["status"]:
            t.eq(c.validate("repo-status", {"schemaVersion": "aibox.review-repo-status/v1", **case["expect"]}), [], f"status case {case['id']} validates", reqs="RV-016")
    with t.case("fixtures equal INDEX.json"):
        files = set(c.fixture("INDEX.json")["files"])
        on_disk = {p.relative_to(c.spec / "fixtures").as_posix() for p in (c.spec / "fixtures").rglob("*") if p.is_file()}
        t.eq(sorted(on_disk ^ (files | {"INDEX.json"})), [], "the files under fixtures/ equal INDEX.json", reqs="RV-124")
    with t.case("requirements, journeys, boundary ids"):
        reqs_md, jr = c.text("requirements.md"), c.text("journeys.md")
        req_ids = set(re.findall(r"^\| (RV-\d{3}) \|", reqs_md, re.M))
        j_ids = set(re.findall(r"^### (J-RV-\d{2}):", jr, re.M))
        t.check(len(req_ids) > 80 and len(j_ids) == 20, "the contract holds the requirements and 20 journeys", reqs="RV-124", actual=(len(req_ids), len(j_ids)))
        cited = set(re.findall(r"J-RV-\d{2}", reqs_md))
        t.eq(sorted(cited - j_ids), [], "every journey cited by a requirement exists", reqs="RV-124")
        t.eq(sorted(j_ids - cited), [], "every journey is cited by a requirement", reqs="RV-124")
        covered = set()
        for m in re.finditer(r"\*\*Covers:\*\* ([^\n]+)", jr):
            covered |= set(re.findall(r"RV-\d{3}", m.group(1)))
        t.eq(sorted(req_ids - covered), [], "every requirement is covered by a journey", reqs="RV-124")
        enums = c.schema("review-status")
        text = json.dumps(enums)
        for sid in (s["id"] for s in c.interfaces["boundary"]["statements"]):
            t.check(f'"{sid}"' in text, f"the boundary statement {sid} is an enum value of review-status.schema.json", reqs="RV-046")
        t.eq(len(c.interfaces["boundary"]["statements"]), 17, "seventeen statements: four enforced, six reported, seven not enforced", reqs="RV-046")
        t.eq({k: len(v) for k, v in c.doctor_ids.items()}, {"enforced": 4, "reported": 6, "notEnforced": 7}, "the kinds of the statements", reqs="RV-046")
    with t.case("v0 inventory"):
        inv = c.interfaces["v0Mapping"]
        req_ids = set(re.findall(r"^\| (RV-\d{3}) \|", c.text("requirements.md"), re.M))
        for row in inv["inventory"]:
            t.check(row.get("disposition") in ("preserved", "changed", "dropped", "new") and row.get("reason"), f"row {row['id']} has a disposition and a reason", reqs="RV-110")
            t.check(set(row.get("requirements", [])) <= req_ids, f"row {row['id']} cites existing requirements", reqs=["RV-110", "RV-111"])
        ref_ = inv["commit"]    # the recorded commit; the branch inv["ref"] moves with every v0 fix
        if subprocess.run(["git", "rev-parse", "--verify", f"{ref_}^{{commit}}"], cwd=repo, capture_output=True).returncode == 0:
            for s in inv["sources"]:
                got = subprocess.run(["git", "rev-parse", f"{ref_}:{s['path']}"], cwd=repo, capture_output=True, text=True).stdout.strip()
                t.eq(got, s["blob"], f"{s['path']}: the blob equals git rev-parse", reqs="RV-110")
        else:
            t.note(f"{ref_} does not resolve in this checkout: the blob identifiers were not compared (RV-110 compares them only where it resolves)")
        t.check(all(s.get("blob") for s in inv["sources"]), "every source has its git blob identifier", reqs="RV-110")
    with t.case("the contract checks exist"):
        for script in ("scripts/spec/workspace_review_checks.py",):
            t.check((repo / script).is_file(), f"{script} exists", reqs="RV-124")
