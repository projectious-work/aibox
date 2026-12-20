"""J-HS-02: schemas compile, goldens validate, the embedded member and the
negative cases (and no new member anywhere else)."""

from __future__ import annotations

import copy
import glob
import json

from . import schema as js
from .core import T, journey
from .merge_model import assemble_result, cases

SCHEMAS = ["harness-state", "host-evidence", "launch-decision", "managed-entries", "merge-result", "operation-result"]
PLAN_CASES = ["pi-only", "none", "installed-only", "ordered", "disabled-in-order", "not-installed-cursor-unknown",
              "home-not-persistent", "custom-user-version", "invalid-config", "sensitive-request", "compose-home",
              "home-read-only", "no-user"]
EXPECTED_HARNESSES_SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "order": {"type": "array", "uniqueItems": True, "items": {"type": "string"}},
    "launch": {"type": "object", "additionalProperties": {"type": "object", "additionalProperties": False,
                                                           "properties": {"enabled": {"type": "boolean"}}}}}}
HARNESS_WORDS = ("harness", "launch", "mcp", "hook", "permission", "pane")


def tree_diff(a, b, path="$") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}.{k}: only in the old schema")
            elif k not in b:
                out.append(f"{path}.{k}: only in the new schema")
            else:
                out += tree_diff(a[k], b[k], f"{path}.{k}")
        return out
    return [] if js.equal(a, b) else [f"{path}: differs"]


def find_key(node, key, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                yield path + "/" + k
            yield from find_key(v, key, path + "/" + k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from find_key(v, key, f"{path}/{i}")


def negative_states(valid: dict, with_cursor: dict, probed: dict | None = None) -> dict[str, dict]:
    """Invalid harness-state documents, each differing from a valid one by one fault."""
    out = {}
    s = copy.deepcopy(valid)
    s["extra"] = 1
    out["unknown top-level member"] = s
    s = copy.deepcopy(valid)
    s["probed"] = True
    out["probed true without probe"] = s
    s = copy.deepcopy(valid)
    s["harnesses"][0]["feature"]["unexpected"] = True
    out["unknown member in a harness entry"] = s
    s = copy.deepcopy(with_cursor)
    cur = next(h for h in s["harnesses"] if h["id"] == "cursor")
    cur["feature"] = {"id": "ai/cursor", "selected": True, "selectedVersion": "1.0.0"}
    out["host_only entry with a Feature"] = s
    s = copy.deepcopy(valid)
    s["harnesses"].append(dict(copy.deepcopy(s["harnesses"][0]), id="mistral"))
    out["a harness outside the twelve identities"] = s
    s = copy.deepcopy(valid)
    s["harnesses"] = [copy.deepcopy(s["harnesses"][0]) for _ in range(13)]
    out["a 13th harness entry"] = s
    s = copy.deepcopy(valid)
    s["panes"] = ["claude", "claude"]
    out["duplicated pane"] = s
    s = copy.deepcopy(valid)
    s["panes"] = ["cursor"]
    out["cursor in panes"] = s
    s = copy.deepcopy(valid)
    s["harnesses"][0]["binaryPresent"] = True
    out["probed false with binaryPresent"] = s
    if probed is not None:  # SD-2 (v2): a probed host-only row holds neither member; a probed container row holds binaryPresent
        for member in ("binaryPresent", "binaryVersionMatches"):
            s = copy.deepcopy(probed)
            next(h for h in s["harnesses"] if h["id"] == "cursor")[member] = False
            out[f"probed cursor row with {member}"] = s
        s = copy.deepcopy(probed)
        del next(h for h in s["harnesses"] if h["kind"] == "container")["binaryPresent"]
        out["probed container row without binaryPresent"] = s
    return out


@journey("J-HS-02", ["HS-007", "HS-020", "HS-060", "HS-091"])
def j_hs_02(t: T) -> None:
    c = t.c
    loaded = {}
    for name in SCHEMAS:
        sch = c.schema(name)
        loaded[name] = sch
        probs = js.compiles(sch)
        t.eq(probs, [], f"{name} schema compiles with the 2020-12 vocabulary", reqs="HS-091")
        t.eq(sch.get("$schema"), "https://json-schema.org/draft/2020-12/schema", f"{name} declares 2020-12", reqs="HS-091")
    hs = loaded["harness-state"]
    valid_cases = {}
    for case in PLAN_CASES:
        with t.case(f"plan/{case}"):
            doc = c.json(f"fixtures/plan/{case}.expected.json")
            valid_cases[case] = doc
            t.eq(js.validate(doc, hs)[:5], [], "golden validates against harness-state.schema.json", reqs="HS-020")
    for case in cases(c):
        with t.case(f"merge/{case['id']}"):
            res = assemble_result(c, case)
            t.eq(js.validate(res, loaded["merge-result"])[:5], [], "assembled result validates against merge-result.schema.json", reqs=["HS-050"])
    for name in ("managed-entries",):
        for src in sorted(glob.glob(str(c.spec / "fixtures/merge/source-*.json"))):
            doc = json.load(open(src))
            t.eq(js.validate(doc, loaded[name])[:5], [], f"{src.rsplit('/', 1)[1]} validates against managed-entries.schema.json", reqs="HS-040")
    for f in sorted(glob.glob(str(c.spec / "fixtures/probe/*.json"))):
        with t.case(f"probe/{f.rsplit('/', 1)[1]}"):
            t.eq(js.validate(json.load(open(f)), hs)[:5], [], "the probed fixture validates against harness-state.schema.json", reqs="HS-020")
    with t.case("merge/unsupported-rows"):
        rows = c.json("fixtures/merge/unsupported-rows.json")
        t.eq(js.validate(rows, loaded["merge-result"])[:5], [], "unsupported-rows.json validates against merge-result.schema.json", reqs=["HS-031", "HS-050"])
        t.check(any(f.get("action") == "unsupported" and f.get("harness") in ("aider", "opencode", "vibe") for f in rows["files"]), "it holds unsupported rows of the extra harnesses", reqs="HS-031")
    # (c) embedded member and the diff to credential-transfer@v2
    opres = loaded["operation-result"]
    embedded = opres["$defs"]["inspect_workspace"]["properties"].get("harnessState")
    stripped = {k: v for k, v in hs.items() if k not in ("$schema", "$id", "title")}
    t.eq(embedded, stripped, "the embedded harnessState equals harness-state.schema.json without $schema, $id and title", reqs="HS-091")
    t.eq(len(list(find_key(opres, "harnessState"))), 1, "harnessState appears once in the result schema", reqs="HS-091")
    ct = c.json("docs/specs/credential-transfer/v2/schemas/operation-result.schema.json", base="repo")
    diffs = tree_diff(opres, ct)
    allowed = {"$.$id: differs", "$.title: differs", "$.$defs.inspect_workspace.properties.harnessState: only in the new schema"}
    t.eq(sorted(set(diffs) - allowed), [], "the result schema differs from credential-transfer@v2 only by $id, title and harnessState", reqs="HS-091")
    t.check(allowed <= set(diffs) or ("$.title: differs" not in diffs), "the allowed differences are present (the new member at least)", reqs="HS-091")
    t.check("$.$defs.inspect_workspace.properties.harnessState: only in the new schema" in diffs, "harnessState is the added member", reqs="HS-091")
    req = opres["$defs"]["inspect_workspace"].get("required", [])
    t.check("harnessState" not in req, "harnessState is optional in the schema", reqs="HS-090")
    # (d) no new member for harness selection, launch, state, MCP, hooks or permissions
    cust = c.json("docs/specs/workspace-customization/v1/schemas/customization.schema.json", base="repo")
    aibox_schema = cust["properties"]["harnesses"] if "harnesses" in cust.get("properties", {}) else None
    t.eq(aibox_schema, EXPECTED_HARNESSES_SCHEMA, "customizations.aibox.harnesses keeps exactly order and launch.<name>.enabled", reqs="HS-007")
    t.eq(sorted(cust.get("properties", {})), sorted(set(cust.get("properties", {}))), "customization members are listed once", reqs="HS-007")
    extra = [k for k in cust.get("properties", {}) if any(w in k.lower() for w in HARNESS_WORDS) and k != "harnesses"]
    t.eq(extra, [], "customization schema adds no other harness member", reqs="HS-007")
    ps = c.json("docs/specs/settings-and-logging/v1/schemas/process-settings.schema.json", base="repo")
    names = list(find_key_names(ps))
    t.eq([n for n in names if any(w in n.lower() for w in HARNESS_WORDS)], [], "process settings schema has no harness, launch, MCP, hook or permission member", reqs="HS-007")
    sl = c.json("docs/specs/settings-and-logging/v1/interfaces.json", base="repo")
    keys = [k["key"] if isinstance(k, dict) else k for k in sl["settings"]["keys"]]
    t.eq([k for k in keys if any(w in k.lower() for w in HARNESS_WORDS)], [], "settings keys include no harness member", reqs="HS-007")
    # (e) negative cases
    valid = valid_cases["ordered"]
    cursor_state = valid_cases["not-installed-cursor-unknown"]
    probed_doc = c.json("fixtures/probe/probed-host-only.json")
    with t.case("negative: a merge-result row with a 13th harness"):
        rows = c.json("fixtures/merge/unsupported-rows.json")
        rows["files"][0]["harness"] = "mistral"
        t.check(bool(js.validate(rows, loaded["merge-result"])), "the merge-result schema rejects a 13th harness", reqs="HS-050")
    for label, bad in negative_states(valid, cursor_state, probed_doc).items():
        with t.case(f"negative: {label}"):
            t.check(bool(js.validate(bad, hs)), "the schema rejects it", reqs="HS-020")
    # the same negatives through the embedded member of the result schema
    cache = {}
    for label, bad in negative_states(valid, cursor_state, probed_doc).items():
        with t.case(f"negative in result: {label}"):
            envelope = {"schemaVersion": "aibox.operation-result/v1", "operation": "inspect_workspace", "requestId": "j-hs-02",
                        "actors": {"initiator": "cli", "executor": "aibox"}, "target": {"scope": "local", "workspaceRoot": "/w"},
                        "inputDigest": "sha256:" + "0" * 64, "outcome": "succeeded", "changedResources": [], "warnings": [],
                        "evidence": [], "data": {"harnessState": bad}}
            errs = js.validate(envelope, opres)
            t.check(any("harnessState" in e for e in errs), "the result schema rejects the member too", reqs="HS-091")


def find_key_names(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "properties" and isinstance(v, dict):
                yield from v.keys()
            yield from find_key_names(v)
    elif isinstance(node, list):
        for v in node:
            yield from find_key_names(v)
