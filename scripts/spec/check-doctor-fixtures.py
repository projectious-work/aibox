#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of doctor@v2 (roadmap V1-16): schemas, fixtures, goldens and traceability.

Usage: check-doctor-fixtures.py [check|goldens]

* check (default): schemas are Draft 2020-12 with the $id of this version; every case result validates against the
  closed check-result schema and, wrapped in an envelope, against the operation-core result schema; the invalid
  fixtures are rejected; every golden equals doctor_reference.py; the registry of interfaces.json and of the schema
  equals the reference registry; INDEX.json lists exactly the files under fixtures/; the reference model leaves
  every fixture project unchanged; remediation commands are registered commands; requirements and journeys cite each
  other; v0Disposition cites existing requirements and existing v0 files; no product-specific name appears.
* goldens: regenerate the schema code lists, the golden files and INDEX.json from the reference model.
Exits non-zero on any difference.
"""
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from spec_paths import OPERATOR_INTERFACE_V4, DOCTOR as ROOT, OPERATION_CORE, REPO, GUIDANCE
import doctor_reference as R
import spec_check_common as C

FX = ROOT / "fixtures"
problems: list[str] = []
D = "sha256:" + "0" * 64


def fail(msg):
    problems.append(msg)


def load(rel):
    return json.loads((FX / rel).read_text())


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def envelope(case, res):
    op = "check_workspace" if case["context"] == "local" else "check_environment"
    base = {"schemaVersion": "aibox.operation-result/v1", "operation": op, "requestId": "case-" + case["id"][:3],
            "actors": {"initiator": "cli", "executor": case["context"]}}
    tail = {"changedResources": [], "warnings": [], "evidence": []}
    if "error" in res:
        return {**base, "outcome": "failed", "target": {"scope": case["context"], "workspaceRoot": "/ROOT"}, "inputDigest": D, **tail,
                "error": {"code": "invalid_input", "category": "invalid_input", "message": "Unknown check: " + ", ".join(res["unknown"]) + ".", "retryable": False, "nextAction": "edit_configuration"}}
    return {**base, "outcome": "succeeded", "target": {"scope": case["context"], "workspaceRoot": "/ROOT"}, "inputDigest": D, **tail,
            "data": {"findings": res["findings"], "complete": res["complete"]}}


def results():
    out = {}
    for p in sorted((FX / "cases").glob("*.json")):
        c = json.loads(p.read_text())
        res = R.run(c, FX / c["project"])
        out[c["id"]] = (c, res)
    return out


EXIT_CASES = [
    ("x01-clean", [], True, False, 0), ("x02-failed-info", [("project.legacy-v0", "failed", "present")], True, False, 0),
    ("x03-failed-warning", [("feature.lock", "failed", "lock_missing")], True, False, 6),
    ("x04-error-class-2", [("project.definition", "failed", "missing")], True, False, 2),
    ("x05-settings-denied", [("settings.resolve", "failed", "unauthorized_source")], True, False, 3),
    ("x06-class-4", [("runtime.engine", "failed", "engine_unreachable")], True, False, 4),
    ("x07-precedence-3-over-2", [("project.definition", "failed", "missing"), ("settings.resolve", "failed", "unauthorized_source")], True, False, 3),
    ("x08-precedence-2-over-4", [("project.definition", "failed", "malformed"), ("runtime.engine", "failed", "engine_unreachable")], True, False, 2),
    ("x09-error-over-warning", [("feature.lock", "failed", "entry_missing"), ("runtime.endpoint", "failed", "fingerprint_changed")], True, False, 3),
    ("x10-incomplete-default", [("workspace.markers", "unavailable", "not_in_container")], False, False, 0),
    ("x11-incomplete-explicit", [("workspace.markers", "unavailable", "not_in_container")], False, True, 6),
    ("x12-complete-explicit", [("project.definition", "passed", "ok")], True, True, 0),
    ("x13-credential-unreadable", [("credential.source", "failed", "unreadable")], True, False, 6),
    ("x14-truncated-default", [("feature.lock", "unavailable", "truncated")], False, False, 0),
]


def exit_golden():
    out = {}
    for cid, spec, complete, explicit, _ in EXIT_CASES:
        fl = [R.finding(c, s, r) for c, s, r in spec]
        out[cid] = R.exit_class(fl, complete, explicit)
    return out


def invalid_findings():
    base = R.finding("feature.options", "failed", "value_outside_enum", "./features/x", "layer:project", ".devcontainer/devcontainer.json#features")
    bad = {}
    bad["unknown-code"] = {**base, "code": "feature.nonsense"}
    bad["wrong-severity"] = {**base, "severity": "warning"}
    bad["status-missing-value"] = {**base, "status": "missing"}
    bad["message-without-reason"] = {**base, "message": "An option is wrong."}
    bad["source-unknown-layer"] = {**base, "source": "layer:global"}
    bad["source-free-text"] = {**base, "source": "somewhere"}
    bad["remediation-without-guide"] = {**base, "remediation": "Fix the option."}
    bad["remediation-wrong-guide"] = {**base, "remediation": R.remediation("feature.lock")}
    bad["extra-member"] = {**base, "evidence": "value"}
    bad["passed-with-reason"] = {**base, "status": "passed"}
    bad["missing-observedAt"] = {k: v for k, v in base.items() if k != "observedAt"}
    return bad


def schema_text(registry):
    sev = {"$comment": "generated from doctor_reference.py; do not edit by hand"}
    codes = [r["code"] for r in registry]
    all_of = []
    for r in registry:
        all_of.append({"if": {"properties": {"code": {"const": r["code"]}}, "required": ["code"]},
                       "then": {"properties": {"severity": {"const": r["severity"]}, "remediation": {"const": r["remediation"]},
                                               "message": {"pattern": "^\\[(ok|%s)\\] " % "|".join(sorted(set(r["reasons"]) | set(R.GENERIC["skipped"]) | set(R.GENERIC["unavailable"]) | set(R.GENERIC["not_authorized"])))}}}})
    all_of.append({"if": {"properties": {"status": {"const": "passed"}}, "required": ["status"]}, "then": {"properties": {"message": {"pattern": "^\\[ok\\] The check found no problem\\.( Key: [^ ]+\\. Winner: [a-z_]+; shadowed: [a-z_, ]+\\.)?$"}}}})
    all_of.append({"if": {"properties": {"status": {"enum": ["failed", "skipped", "unavailable", "not_authorized"]}}, "required": ["status"]}, "then": {"properties": {"message": {"pattern": "^\\[[a-z_]+\\] "}}}})
    s = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "https://github.com/projectious-work/aibox/blob/main/docs/specs/doctor/v2/schemas/check-result.schema.json",
         "title": "doctor@v2 data of check_workspace and check_environment", "type": "object", "additionalProperties": False, "required": ["findings", "complete"],
         "properties": {"findings": {"type": "array", "maxItems": 765, "items": {"$ref": "#/$defs/finding"}}, "complete": {"type": "boolean"}},
         "$defs": {"finding": {"type": "object", "additionalProperties": False, "required": ["code", "severity", "status", "message", "source", "observedAt", "remediation"],
                               "properties": {"code": {"enum": codes}, "severity": {"enum": ["error", "warning", "info"]}, "status": {"enum": ["passed", "failed", "skipped", "unavailable", "not_authorized"]},
                                              "message": {"type": "string", "minLength": 1, "maxLength": 512},
                                              "source": {"type": "string", "pattern": "^(layer:(built_in|system|user|project|env_file|environment|invocation|native_override)|probe:(fs|lock|registry|marker|engine|records))$"},
                                              "path": {"type": "string", "minLength": 1, "maxLength": 512}, "observedAt": {"type": "string", "format": "date-time"},
                                              "remediation": {"type": "string", "pattern": "^.+ Read the guide aibox://guides/v1/[a-z][a-z0-9]*(-[a-z0-9]+)* for the steps\\.$", "maxLength": 512}},
                               "allOf": all_of}}}
    del sev
    return C.dump(s)


def compute():
    g = {}
    reg = R.registry()
    g["registry.golden.json"] = C.dump(reg)
    g["remediation.golden.json"] = C.dump({c: R.remediation(c) for c in R.CODES})
    rows = ["| Code | Severity | Context | Exit when failed | Guide |", "|---|---|---|---|---|"]
    for r in reg:
        rows.append("| `%s` | %s | %s | %s | `%s` |" % (r["code"], r["severity"], ", ".join(r["scopes"]), r["exit"] if r["exit"] else "6 (warning) or none (info)" if r["severity"] == "warning" else "none", r["guide"]))
    g["reference-table.golden.md"] = "\n".join(rows) + "\n"
    for cid, (c, res) in results().items():
        g[f"results/{cid}.golden.json"] = C.dump({"exit": res.get("exit", 2), "outcome": res.get("outcome", "failed"), **({"error": res["error"], "unknown": res["unknown"]} if "error" in res else {"data": {"findings": res["findings"], "complete": res["complete"]}})})
    g["exit/cases.golden.json"] = C.dump(exit_golden())
    for k, v in invalid_findings().items():
        g[f"invalid/finding-{k}.json"] = C.dump(v)
    return g


def write_goldens():
    (ROOT / "schemas/check-result.schema.json").write_text(schema_text(R.registry()))
    g = compute()
    for rel, text in g.items():
        p = FX / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (FX / "exit/cases.json").write_text(C.dump({"cases": [{"id": cid, "findings": [{"code": c, "status": s, "reason": r} for c, s, r in spec], "complete": comp, "explicit": ex, "expect": e} for cid, spec, comp, ex, e in EXIT_CASES]}))
    C.write_index(FX, "check-doctor-fixtures.py")


def check():
    schemas = C.load_schemas(ROOT, "doctor", 2, fail)
    C.check_index(FX, fail)
    if (ROOT / "schemas/check-result.schema.json").read_text() != schema_text(R.registry()):
        fail("check-result.schema.json differs from the reference registry")
    oc = json.loads((OPERATION_CORE / "schemas/operation-result.schema.json").read_text())
    ocv = Draft202012Validator(oc, format_checker=FormatChecker())
    # goldens
    for rel, text in compute().items():
        p = FX / rel
        if not p.is_file() or p.read_text() != text:
            fail(f"golden {rel} differs from the reference model")
    reg = json.loads((ROOT / "interfaces.json").read_text())
    if reg["registry"]["checks"] != R.registry():
        fail("interfaces.json registry.checks differs from the reference registry")
    for e in schemas["finding-registry"].iter_errors(reg["registry"]["checks"]):
        fail(f"registry.checks: {e.message}")
    for cid, (c, res) in results().items():
        case_errs = list(schemas["doctor-case"].iter_errors(json.loads((FX / "cases" / (cid + ".json")).read_text())))
        if case_errs:
            fail(f"case {cid} invalid: {case_errs[0].message}")
        env = envelope(c, res)
        errs = [e.message for e in ocv.iter_errors(env)]
        if errs:
            fail(f"{cid}: envelope invalid under operation-core: {errs[:2]}")
        if "data" in env:
            errs = [e.message for e in schemas["check-result"].iter_errors(env["data"])]
            if errs:
                fail(f"{cid}: data invalid under check-result: {errs[:2]}")
            # sorted, unique, determinism
            keys = [(R.CODES.index(f["code"]), f.get("path", ""), f["message"]) for f in env["data"]["findings"]]
            if keys != sorted(keys):
                fail(f"{cid}: findings are not in registry order")
            res2 = R.run(c, FX / c["project"])
            if res2 != res:
                fail(f"{cid}: not deterministic")
        before = tree_hash(FX / c["project"])
        R.run(c, FX / c["project"])
        if before != tree_hash(FX / c["project"]):
            fail(f"{cid}: the reference model changed the project")
    for p in sorted((FX / "invalid").glob("finding-*.json")):
        wrap = {"findings": [json.loads(p.read_text())], "complete": True}
        if not list(schemas["check-result"].iter_errors(wrap)):
            fail(f"{p.name}: accepted by check-result but listed invalid")
    # exit cases
    ec = load("exit/cases.json")["cases"]
    gold = load("exit/cases.golden.json")
    for c in ec:
        if gold[c["id"]] != c["expect"]:
            fail(f"exit case {c['id']}: got {gold[c['id']]} expected {c['expect']}")
    # evidence example
    ev = json.loads((FX / "evidence/host-evidence.example.json").read_text())
    if list(schemas["host-evidence"].iter_errors(ev)):
        fail("host-evidence example invalid")
    # registry rules
    for r in R.registry():
        if r["severity"] == "error" and r["exit"] not in (2, 3, 4, 5):
            fail(f"{r['code']}: error without an exit class")
        if r["severity"] != "error" and r["exit"] is not None and r["severity"] == "info":
            fail(f"{r['code']}: info with exit")
        for m in re.findall(r"`(aibox [^`]*)`", R.ACTION[r["code"]]):
            cmd = m.split()[1]
            if cmd not in json.loads((GUIDANCE / "fixtures/guides/grammar.json").read_text()):
                fail(f"{r['code']}: remediation names unregistered command {m}")
    # demo: the example equals the fixture project
    ex = REPO / "examples/doctor-fault"
    if ex.exists():
        a = {str(p.relative_to(ex)): p.read_bytes() for p in ex.rglob("*") if p.is_file()}
        b = {str(p.relative_to(FX / "projects/fault")): p.read_bytes() for p in (FX / "projects/fault").rglob("*") if p.is_file()}
        if a != b:
            fail("examples/doctor-fault differs from fixtures/projects/fault")
    # traceability
    req_ids, journeys = C.traceability(ROOT, "DR", "J-DR", fail)
    for m in set(re.findall(r"(?<![0-9A-Za-z-])DR-\d{3}", json.dumps(reg))):
        if m not in req_ids:
            fail(f"interfaces.json cites unknown {m}")
    for item in reg["v0Disposition"]:
        for rid in item["requirements"]:
            if rid not in req_ids:
                fail(f"v0Disposition {item['id']}: unknown {rid}")
        if item["disposition"] not in ("preserved", "changed", "dropped", "added"):
            fail(f"v0Disposition {item['id']}: disposition")
        if item["source"] not in reg["v0Inventory"]["sources"]:
            fail(f"v0Disposition {item['id']}: source not in v0Inventory")
    C.check_v0_counts(reg["v0Inventory"], fail)
    for tname, ctxname in (("check_workspace", "local"), ("check_environment", "operator")):
        golden = {t["name"]: t for t in json.loads((OPERATOR_INTERFACE_V4 / f"fixtures/registry/{ctxname}.json").read_text())["tools"]}[tname]
        if reg["mcp"]["tools"][tname]["description"] != golden["description"] or len(golden["description"]) > 300:
            fail(f"{tname}: description differs from the registry golden of operator-interface@v4")
        if sorted(golden["input"]["required"] + golden["input"]["optional"]) != sorted(set(golden["input"]["required"]) | set(golden["input"]["optional"])):
            fail(f"{tname}: input members")
    covered = {i["id"] for i in reg["v0Disposition"]}
    for it in reg["v0Inventory"]["checks"]:
        if it["id"] not in covered:
            fail(f"v0 check {it['id']} has no disposition")
    C.check_v0_sources(reg["v0Inventory"]["sources"], fail)
    C.check_no_product_names(ROOT, [REPO / "scripts/spec/doctor_reference.py"], fail)
    return len(req_ids), len(journeys), len(C.fixture_files(FX))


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
    print(f"doctor@v2: {n[0]} requirements, {n[1]} journeys, {n[2]} fixtures ok")
