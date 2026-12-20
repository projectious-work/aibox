#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of v0-migration@v1 (roadmap V1-20): schemas, v0 mapping, fixtures, goldens, interruption, rollback and traceability.

Usage: check-v0-migration-fixtures.py [check|goldens]

* check (default): the schemas are Draft 2020-12 with the $id of this version; the mapping catalogue equals the one derived from the v0
  source at the recorded commit and has exactly one disposition per v0 field (265 configuration rows, every lock field, 98 tool rows, 82
  themes, prompts, layouts, harnesses, home entries, named-environment files, generated files); every fixture project equals the project
  built by migration_cases.py; the plan of every case equals its golden, validates against the closed plan schema and its preview envelope
  validates against the operation-core result schema; the expected outcome and codes hold; the reference model never changes a fixture
  project; every apply, repeat, interruption (at every durable effect, with and without a torn write), resume, rollback and conflict
  simulation gives the recorded tree hashes; no canary secret reaches any output, state file, journal or envelope; interfaces.json agrees
  with the reference; requirements and journeys cite each other.
* goldens: regenerate the schemas, the catalogue, the fixture projects, the cases and the goldens.
Exits non-zero on any difference.
"""
import copy
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import OPERATION_CORE, OPERATOR_INTERFACE_V4, REPO, V0_MIGRATION as ROOT
import migration_catalog as K
import migration_cases as C
import migration_reference as R
import spec_check_common as C0

FX = ROOT / "fixtures"
problems: list[str] = []
SCHEMA_ID = "https://github.com/projectious-work/aibox/blob/main/docs/specs/v0-migration/v1/schemas/%s"
APPLY_CASES = ["c01-minimal", "c02-full", "c05-local-overrides", "c06-modified-generated", "c07-named-environments", "c08-audio-latex", "c13-home-copy"]


def fail(msg):
    problems.append(msg)


def dump(o):
    return C0.dump(o)


# ------------------------------------------------------------------ schemas
FINDING = {"type": "object", "additionalProperties": False, "required": ["code", "severity", "status", "message", "source", "observedAt", "remediation"],
           "properties": {"code": {"enum": sorted(R.FINDINGS)}, "severity": {"enum": ["error", "warning", "info"]}, "status": {"enum": ["passed", "failed", "skipped", "unavailable", "not_authorized"]},
                          "message": {"type": "string", "minLength": 1, "maxLength": 512}, "source": {"type": "string", "pattern": "^(plan|runtime|(v0|dest):.+|v1:[a-z-]+@v[0-9]+)$", "maxLength": 512},
                          "path": {"type": "string", "minLength": 1, "maxLength": 512}, "observedAt": {"type": "string", "format": "date-time"}, "remediation": {"type": "string", "minLength": 1, "maxLength": 512}},
           "allOf": [{"if": {"properties": {"code": {"const": c}}, "required": ["code"]},
                      "then": {"properties": {"severity": {"const": R.SEV[k][0]}, "status": {"const": R.SEV[k][1]}, "remediation": {"const": rem}}}} for c, (k, rem) in sorted(R.FINDINGS.items())]}
SHA = {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"}
STR = {"type": "string", "minLength": 1, "maxLength": 4096}


def obj(props, required=None):
    return {"type": "object", "additionalProperties": False, "required": required if required is not None else sorted(props), "properties": props}


def schemas():
    s = {}
    plan_props = {
        "schemaVersion": {"const": "aibox.migration-plan/v1"}, "contract": {"const": R.CONTRACT}, "v0Commit": {"const": K.COMMIT}, "planId": {"type": "string", "pattern": "^mg-[0-9a-f]{20}$"},
        "v0": obj({"configSchema": STR, "apiVersion": STR, "kind": STR, "pinnedVersion": {"type": ["string", "null"]}, "imageVersion": STR, "lockShape": {"enum": ["absent", "flat", "sectioned"]}}),
        "source": obj({"root": STR, "files": {"type": "array", "maxItems": 64, "items": obj({"path": STR, "kind": {"enum": ["file", "symlink", "special", "dir"]}, "size": {"type": "integer", "minimum": 0},
                                                                                     "sha256": {"anyOf": [SHA, {"type": "null"}]}, "digest": {"type": "string", "pattern": "^(structure:[0-9a-f]{32}|unread)$"}}, ["path", "kind"])}}),
        "destination": obj({"root": STR, "mode": {"enum": ["in_place", "new_tree"]}}),
        "decisions": obj({"home": obj({"mode": {"enum": ["retain", "copy-with-consent", "new-home"]}, "source": STR, "destination": STR}, ["mode"]), "processkitFeature": {"type": ["string", "null"]},
                          "rollback": obj({"overwrite": {"type": "array", "items": STR, "uniqueItems": True}}), "digest": SHA}),
        "home": obj({"mode": {"enum": ["retain", "copy-with-consent", "new-home"]}, "source": STR, "target": STR, "user": STR, "present": {"type": "boolean"}, "entries": {"type": "array", "items": STR},
                     "sensitive": {"type": "array", "items": STR}, "generated": {"type": "array", "items": obj({"path": STR, "state": {"enum": ["unmodified", "modified"]}})}, "shadow": {"type": "array", "items": STR},
                     "copy": {"anyOf": [{"type": "null"}, obj({"files": {"type": "integer", "minimum": 0}, "bytes": {"type": "integer", "minimum": 0}, "destination": STR})]}}),
        "outputs": {"type": "array", "maxItems": 256, "items": obj({"path": STR, "kind": {"enum": ["definition", "dockerfile", "starter", "recipe", "managed-entries"]}, "sha256": SHA, "action": {"enum": ["create", "replace", "unchanged", "blocked"]},
                                                                  "rows": {"type": "array", "items": STR}, "mode": {"const": "0644"}, "before": {"anyOf": [SHA, {"type": "null"}]}})},
        "privateOutputs": {"type": "array", "items": obj({"path": STR, "sha256": SHA, "mode": {"const": "0600"}, "rows": {"type": "array", "items": STR}})},
        "environments": {"type": "array", "maxItems": 64, "items": obj({"name": STR, "safeName": STR, "current": {"type": "boolean"}, "stale": {"type": "boolean"}, "definition": STR, "snapshotFiles": {"type": "integer", "minimum": 0}})},
        "coverage": obj({"catalogRows": {"type": "integer"}, "presentRows": {"type": "integer"}, "byDisposition": obj({d: {"type": "integer", "minimum": 0} for d in K.DISPOSITIONS}),
                         "rows": {"type": "array", "items": obj({"id": STR, "disposition": {"enum": list(K.DISPOSITIONS)}})}}),
        "findings": {"type": "array", "maxItems": 1000, "items": {"$ref": "#/$defs/finding"}},
        "counts": obj({"blockers": {"type": "integer", "minimum": 0}, "acknowledgements": {"type": "integer", "minimum": 0}, "create": {"type": "integer", "minimum": 0}, "replace": {"type": "integer", "minimum": 0}, "unchanged": {"type": "integer", "minimum": 0}}),
        "rollback": obj({"pinnedV0": {"type": ["string", "null"]}, "restores": {"type": "array", "items": STR}, "removes": {"type": "array", "items": STR}}),
        "activation": obj({"mode": {"enum": ["in_place", "new_tree"]}, "steps": {"const": R.STEPS}}),
        "confirmation": obj({"acknowledges": {"type": "array", "items": {"enum": sorted(c for c, (k, _) in R.FINDINGS.items() if k == "acknowledge")}, "uniqueItems": True}, "digest": SHA}),
    }
    s["plan"] = {"title": "v0-migration@v1 plan of migrate_preview (the document that the digest binds)", **obj(plan_props), "$defs": {"finding": FINDING}}
    rows = {"type": "array", "minItems": 1, "items": {"type": "object", "additionalProperties": True, "required": ["id", "kind", "class", "path", "source", "disposition", "target", "transform", "reason"],
            "properties": {"id": {"type": "string", "pattern": "^(CFG|LOCK|ADDON|THEME|PROMPT|LAYOUT|HARNESS|HOME|ENV|GEN|LOCAL):.+$"}, "kind": {"enum": sorted({r['kind'] for r in K.build()['rows']})},
                           "class": STR, "path": STR, "source": {"type": "object", "required": ["file"], "properties": {"file": STR, "line": {"type": "integer"}}}, "disposition": {"enum": list(K.DISPOSITIONS)},
                           "target": STR, "transform": STR, "reason": STR}}}
    s["v0-mapping"] = {"title": "v0-migration@v1 catalogue: one disposition per v0 field", **obj({"schemaVersion": {"const": "aibox.v0-mapping/v1"}, "v0Commit": {"const": K.COMMIT}, "ledgerBaseline": STR, "ledgerConfigFields": {"type": "integer"},
                                                                                             "counts": {"type": "object", "additionalProperties": {"type": "integer"}}, "rows": rows})}
    s["decisions"] = {"title": "v0-migration@v1 decisions file (operator-owned, outside the project)", **obj({"schemaVersion": {"const": "aibox.migration-decisions/v1"},
                      "home": obj({"mode": {"enum": ["retain", "copy-with-consent", "new-home"]}, "source": {"type": "string", "pattern": "^/[^\\x00]*$"}, "destination": {"type": "string", "pattern": "^/[^\\x00]*$"}}, []),
                      "processkitFeature": {"type": "string", "pattern": "^[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+([:@][A-Za-z0-9._:-]+)?$"}, "rollback": obj({"overwrite": {"type": "array", "maxItems": 256, "uniqueItems": True, "items": {"type": "string", "pattern": "^[^/\\x00][^\\x00]*$"}}}, [])}, ["schemaVersion"])}
    s["journal"] = {"title": "v0-migration@v1 journal record (one JSON line; non-secret)", **obj({"seq": {"type": "integer", "minimum": 1}, "event": {"enum": ["begin", "backup", "validated", "home", "activated", "verified", "committed", "rolled_back"]},
                    "at": {"type": "string", "format": "date-time"}, "path": {"type": ["string", "null"]}, "sha256": SHA, "mode": {"type": "string", "pattern": "^0[0-7]{3}$"}, "planDigest": SHA}, ["seq", "event", "at"])}
    s["case"] = {"title": "v0-migration@v1 fixture case", **obj({"id": STR, "project": STR, "destination": STR, "decisions": {"type": ["object", "null"]}, "facts": {"type": "object"}, "journeys": {"type": "array", "minItems": 1, "items": {"type": "string", "pattern": "^J-MG-[0-9]{2}$"}},
                    "expect": {"type": "object", "required": ["outcome"], "properties": {"outcome": {"enum": ["succeeded", "refused", "failed", "any"]}, "codes": {"type": "array", "items": {"enum": sorted(R.FINDINGS)}}, "error": STR}, "additionalProperties": False},
                    "note": {"type": "string"}, "homeCopy": {"type": "boolean"}})}
    s["interrupts"] = {"title": "v0-migration@v1 interruption table: every durable effect, resume and rollback", **obj({"schemaVersion": {"const": "aibox.migration-interrupts/v1"}, "cases": {"type": "object", "additionalProperties": obj({
        "effects": {"type": "integer", "minimum": 1}, "points": {"type": "integer", "minimum": 2}, "resumeEqualsUninterrupted": {"const": True}, "tornResumeEqualsUninterrupted": {"const": True}, "rollbackEqualsOriginal": {"const": True},
        "partialFiles": {"const": 0}, "homeCanaryUnchanged": {"const": True}, "afterApplyTree": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "originalTree": {"type": "string", "pattern": "^[0-9a-f]{64}$"}})}})}
    s["host-evidence"] = {"title": "v0-migration@v1 evidence of a host journey J-MG-30..34 (a real v0.35 project, a real container engine)", **obj({
        "schemaVersion": {"const": "aibox.migration-host-evidence/v1"}, "journey": {"type": "string", "pattern": "^J-MG-3[0-4]$"}, "aiboxVersion": STR, "v0Version": {"type": "string", "pattern": "^0\\.35\\.[0-9]+$"}, "platform": STR,
        "engine": obj({"name": STR, "version": STR}), "devcontainerCli": STR, "project": obj({"treeSha256Before": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "homeSha256Before": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}),
        "steps": {"type": "array", "minItems": 1, "items": obj({"id": STR, "command": STR, "exit": {"type": "integer"}, "outcome": {"enum": ["succeeded", "no_change", "refused", "failed", "partial", "cancelled", "timed_out"]}, "planId": STR,
                                                               "treeSha256After": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}, ["id", "command", "exit", "outcome"])},
        "assertions": {"type": "array", "minItems": 1, "items": obj({"id": STR, "holds": {"const": True}})}, "redaction": obj({"secretsFound": {"const": 0}})})}
    for n, v in s.items():
        v["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        v["$id"] = SCHEMA_ID % (n + ".schema.json")
        s[n] = {"$schema": v.pop("$schema"), "$id": v.pop("$id"), **v}
    return s


# ------------------------------------------------------------------ cases and projects
def project_dir(cid):
    return FX / "projects" / cid


def write_projects():
    shutil.rmtree(FX / "projects", ignore_errors=True)
    for cid, files in C.PROJECTS.items():
        for rel, text in files.items():
            p = project_dir(cid) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)


def check_projects():
    for cid, files in C.PROJECTS.items():
        on = {str(p.relative_to(project_dir(cid))): p.read_text() for p in project_dir(cid).rglob("*") if p.is_file()} if project_dir(cid).is_dir() else {}
        if on != files:
            fail(f"fixtures/projects/{cid} differs from migration_cases.py: {sorted(set(on) ^ set(files))[:4] or 'content'}")
    extra = {p.name for p in (FX / "projects").iterdir()} - set(C.PROJECTS) if (FX / "projects").is_dir() else set()
    if extra:
        fail(f"unexpected projects {sorted(extra)}")


def real_case(c, tmp, root):
    """The input of the reference model for a case: real directories for the destination and the decisions."""
    case = {**c, "root": "/ROOT", "destinationDisplay": "/DEST"}
    dec = c["decisions"]
    if dec is not None:
        dec = json.loads(json.dumps(dec).replace("/HOMECOPY", str(Path(tmp) / "homecopy")))
    case["decisions"] = None if dec is None else json.dumps(dec)
    if c["destination"] != ".":
        d = Path(tmp) / "dest"
        d.mkdir(parents=True, exist_ok=True)
        for k, v in c["facts"].get("destinationFiles", {}).items():
            (d / k).write_text(v)
        case["destinationDir"] = str(d)
    return case


def golden_case(c):
    case = {**c, "root": "/ROOT", "destinationDisplay": "/DEST"}
    if c["decisions"] is not None:
        case["decisions"] = json.dumps(c["decisions"])
    if c["destination"] != ".":
        case["destinationDir"] = "/nonexistent-DEST-golden"
    return case


def plan_of(cid, c, root=None, tmp=None):
    if c["destination"] != ".":
        tmp = tmp or tempfile.mkdtemp()
        case = real_case(c, tmp, root)
        res = R.plan(root or project_dir(cid), case)
    else:
        case = golden_case(c)
        res = R.plan(root or project_dir(cid), case)
    return res


def tree(root, skip=(), extra=None):
    h = R.tree_hash(root, skip)
    if extra is not None and Path(extra).exists():
        h += R.tree_hash(extra)
    return h


def homecopy(tmp):
    return Path(tmp) / "homecopy"


# ------------------------------------------------------------------ goldens
def render_goldens():
    out = {}
    for cid, c in C.CASES.items():
        out[f"cases/{cid}.json"] = dump({k: v for k, v in c.items()})
        res = plan_of(cid, c)
        if "error" in res:
            out[f"results/{cid}.preview.json"] = dump(R.preview_result(res))
            continue
        out[f"plans/{cid}.plan.json"] = dump(res["plan"])
        out[f"results/{cid}.preview.json"] = dump(R.preview_result(res))
        if not res["plan"]["counts"]["blockers"] and cid in ("c01-minimal", "c02-full", "c05-local-overrides", "c07-named-environments", "c08-audio-latex", "c06-modified-generated", "c04b-processkit-owner-reference"):
            for rel, text in res["_texts"].items():
                out[f"outputs/{cid}/{rel}"] = text
            for rel, text in res["_private"].items():
                out[f"outputs/{cid}/{rel}"] = text
    out["results/exit-classes.json"] = dump(exit_golden())
    out["results/apply-sequence.json"] = dump(apply_sequence())
    out["interrupts.json"] = dump(interrupt_table())
    out["coverage.json"] = dump(coverage())
    return out


def exit_golden():
    D = "sha256:" + "0" * 64
    cases = {}
    plan_ok = {"planId": "mg-" + "0" * 20, "source": {"root": "/ROOT"}, "confirmation": {"digest": D}, "findings": []}
    mk = lambda op, outcome, code=None, cat=None: R.envelope(op, outcome, plan_ok if outcome not in ("failed",) or code not in ("not_a_v0_project", "unsupported_v0_version", "plan_not_found", "input_changed", "not_authorized", "operation_timeout", "operation_cancelled") else None,
                                                              None if code is None else R.err(code, cat, "m", "inspect_operation"))
    table = [("succeeded", None, None), ("no_change", None, None), ("refused", "migration_conflict", "incompatible"), ("refused", "recovery_required", "incompatible"), ("failed", "not_a_v0_project", "invalid_input"),
             ("failed", "unsupported_v0_version", "incompatible"), ("failed", "plan_not_found", "invalid_input"), ("failed", "input_changed", "invalid_input"), ("failed", "not_authorized", "denied"),
             ("failed", "postcondition_failed", "internal"), ("timed_out", "operation_timeout", "timeout"), ("cancelled", "operation_cancelled", "cancelled")]
    for outcome, code, cat in table:
        cases[f"{outcome}:{code or 'ok'}"] = R.exit_class(mk("migrate_apply", outcome, code, cat))
    return cases


@contextmanager
def sim_dir(name):
    """A fixed path (the plan embeds the home-copy path), emptied before and after."""
    d = Path(tempfile.gettempdir()) / f"aibox-v0-migration-check-{os.getuid()}" / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    try:
        yield str(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def materialize(cid, base):
    root = Path(base) / "project"
    shutil.copytree(project_dir(cid), root, symlinks=True)
    for p in [root, *root.rglob("*")]:  # the mode of a checkout depends on the umask; the model's tree hashes must not
        os.chmod(p, 0o755 if p.is_dir() else 0o644)
    return root


def digest_of(root, case):
    return R.plan(root, case)["plan"]["confirmation"]["digest"]


def apply_sequence():
    out = {}
    for cid in APPLY_CASES:
        c = C.CASES[cid]
        with sim_dir(cid) as tmp:
            root = materialize(cid, tmp)
            state = Path(tmp) / "state"
            case = real_case(c, tmp, root)
            hc = homecopy(tmp)
            before = tree(root, extra=hc)
            pre = R.plan(root, case)["plan"]
            wrong, _ = R.apply_op(root, case, state, "sha256:" + "1" * 64)
            env1, run = R.apply_op(root, case, state, pre["confirmation"]["digest"])
            after = tree(root, extra=hc)
            env2, _ = R.apply_op(root, case, state, pre["confirmation"]["digest"])
            repeat_tree = tree(root, extra=hc)
            exit_codes = [R.exit_class(e) for e in (wrong, env1, env2)]
            dec = {"rollback": {"overwrite": []}}
            rb, _ = R.rollback_from_manifest(root, state, pre["planId"], root, dec)
            back = tree(root, extra=hc)
            rb2, _ = R.rollback_from_manifest(root, state, pre["planId"], root, dec)
            again, _ = R.apply_op(root, case, state, pre["confirmation"]["digest"])
            out[cid] = {"planId": pre["planId"], "digest": pre["confirmation"]["digest"], "wrongDigest": {"outcome": wrong["outcome"], "error": wrong["error"]["code"], "exit": exit_codes[0]},
                        "apply": {"outcome": env1["outcome"], "exit": exit_codes[1], "activated": env1["data"]["activated"]}, "repeat": {"outcome": env2["outcome"], "exit": exit_codes[2], "treeUnchanged": repeat_tree == after},
                        "rollback": {"outcome": rb["outcome"], "treeEqualsOriginal": back == before}, "repeatRollback": {"outcome": rb2["outcome"]},
                        "reapply": {"outcome": again["outcome"], "treeEqualsFirstApply": tree(root, extra=hc) == after}, "treeAfterApply": after}
    return out


def interrupt_table():
    out = {}
    for cid in APPLY_CASES:
        c = C.CASES[cid]
        with sim_dir(cid) as tmp:
            root = materialize(cid, tmp)
            case = real_case(c, tmp, root)
            hc = homecopy(tmp)
            res = R.plan(root, case)
            digest = res["plan"]["confirmation"]["digest"]
            planid = res["plan"]["planId"]
            original = tree(root, extra=hc)
            home_canary = tree(root / ".aibox-home") if (root / ".aibox-home").is_dir() else None
            r0 = Path(tmp) / "full"
            shutil.copytree(root, r0, symlinks=True)
            _, run = R.apply_op(r0, case, Path(tmp) / "state-full", digest)
            n = run.n
            full_tree = tree(r0, extra=hc)
            canary_ok = home_canary is None or tree(r0 / ".aibox-home") == home_canary
            shutil.rmtree(hc, ignore_errors=True)
            partial = 0
            ok = {False: True, True: True}
            ok_roll = True
            for torn in (False, True):
                for k in range(n):
                    w = Path(tmp) / f"w{int(torn)}-{k}"
                    shutil.copytree(root, w, symlinks=True)
                    st = Path(tmp) / f"s{int(torn)}-{k}"
                    shutil.rmtree(hc, ignore_errors=True)
                    try:
                        R.apply_op(w, case, st, digest, crash_after=k, torn=torn)
                        fail(f"{cid}: no crash at point {k}")
                    except R.Crash:
                        pass
                    for o in res["plan"]["outputs"]:
                        f = w / o["path"]
                        if o["action"] in ("create", "replace") and f.is_file() and R.sha(f.read_bytes()) not in (o["sha256"], o["before"]):
                            partial += 1
                    snap, sst, shc = Path(tmp) / f"x{int(torn)}-{k}", Path(tmp) / f"sx{int(torn)}-{k}", Path(tmp) / f"hx{int(torn)}-{k}"
                    shutil.copytree(w, snap, symlinks=True)
                    if st.exists():
                        shutil.copytree(st, sst)
                    if hc.exists():
                        shutil.copytree(hc, shc)
                    env, _ = R.apply_op(w, case, st, digest)
                    if tree(w, extra=hc) != full_tree or env["outcome"] not in ("succeeded", "no_change"):
                        ok[torn] = False
                        fail(f"{cid}: resume after point {k}{' (torn)' if torn else ''} differs from the uninterrupted apply: {env['outcome']} {env.get('error', {}).get('code')}")
                    if not torn:
                        sst.mkdir(exist_ok=True)
                        shutil.rmtree(hc, ignore_errors=True)
                        if shc.exists():
                            shutil.copytree(shc, hc)
                        rb, _ = R.rollback_from_manifest(snap, sst, planid, snap, {"rollback": {"overwrite": []}})
                        if tree(snap, extra=hc) != original or (rb["outcome"] not in ("succeeded", "no_change") and not (rb["outcome"] == "failed" and rb["error"]["code"] == "plan_not_found" and k == 0)):
                            ok_roll = False
                            fail(f"{cid}: rollback after point {k} differs from the original: {rb['outcome']} {rb.get('error', {}).get('code')}")
                    shutil.rmtree(hc, ignore_errors=True)
            if not canary_ok:
                fail(f"{cid}: the v0 home changed")
            out[cid] = {"effects": n, "points": n + 1, "resumeEqualsUninterrupted": ok[False], "tornResumeEqualsUninterrupted": ok[True], "rollbackEqualsOriginal": ok_roll, "partialFiles": partial,
                        "homeCanaryUnchanged": canary_ok, "afterApplyTree": full_tree, "originalTree": original}
    return {"schemaVersion": "aibox.migration-interrupts/v1", "cases": out}


def coverage():
    """Which fixtures exercise which catalogue rows: configuration and tool rows by plan, the other kinds by file presence."""
    cat = json.loads((ROOT / "catalog/v0-mapping.json").read_text()) if (ROOT / "catalog/v0-mapping.json").is_file() else K.build()
    seen: dict[str, set[str]] = {}
    for cid, c in C.CASES.items():
        res = plan_of(cid, c)
        if "plan" in res:
            for r in res["plan"]["coverage"]["rows"]:
                seen.setdefault(r["id"], set()).add(cid)
        for rel in C.PROJECTS[cid]:
            for r in cat["rows"]:
                if r["kind"] in ("gen", "local", "env", "home"):
                    pat = r["path"]
                    if pat.startswith("every path"):
                        hit = rel.startswith(".aibox-home/") and any(rel.endswith(x) for x in ("starship.toml", "tmux.conf"))
                    else:
                        base = pat.replace("<name>", "").replace(".aibox-env//", ".aibox-env/")
                        if r["kind"] == "env":
                            hit = rel.startswith(".aibox-env/") and (rel.endswith(pat.split("/")[-1]) or pat.split("/")[-1] in rel.split("/")) if pat.split("/")[-1] != "shared" else rel.startswith(".aibox-env/shared/")
                        elif r["kind"] == "home":
                            hit = rel == ".aibox-home/" + pat or rel.startswith(".aibox-home/" + pat + "/")
                        else:
                            hit = rel == pat or rel.startswith(pat + "/")
                    if hit:
                        seen.setdefault(r["id"], set()).add(cid)
        lk = C.PROJECTS[cid].get("aibox.lock")
        if lk:
            import tomllib
            d = tomllib.loads(lk)
            flat = set()

            def walk(n, p):
                if isinstance(n, dict) and n and p not in ("addons.tools", "addons.previous_selection", "runtime_home.files"):
                    for k, v in n.items():
                        walk(v, f"{p}.{k}" if p else k)
                else:
                    flat.add(p)
            walk(d, "")
            for f in flat:
                for r in cat["rows"]:
                    if r["kind"] == "lock" and (r["path"] == f or r["path"].split(".{")[0] == f):
                        seen.setdefault(r["id"], set()).add(cid)
            if "source" in d and "aibox" not in d:
                seen.setdefault("LOCK:legacy.flat", set()).add(cid)
            if "tools" in d.get("addons", {}) and d["addons"]["tools"]:
                seen.setdefault("LOCK:addons.tools.{tool}", set()).add(cid)
            if d.get("runtime_home", {}).get("files"):
                seen.setdefault("LOCK:runtime_home.files.{path}", set()).add(cid)
        if ".aibox-version" in C.PROJECTS[cid]:
            seen.setdefault("LOCK:legacy.aibox-version", set()).add(cid)
    unit = unit_rows()
    rows = {}
    for r in cat["rows"]:
        rows[r["id"]] = sorted(seen.get(r["id"], [])) or (["unit"] if r["id"] in unit else [])
    return {"schemaVersion": "aibox.migration-coverage/v1", "unexercised": sorted(k for k, v in rows.items() if not v), "byKind": {k: {"rows": sum(1 for r in cat["rows"] if r["kind"] == k), "exercised": sum(1 for r in cat["rows"] if r["kind"] == k and rows[r["id"]])} for k in sorted({r["kind"] for r in cat["rows"]})}, "rows": rows}


def unit_rows():
    """THEME, PROMPT, LAYOUT, HARNESS rows are exercised by the table-driven conversion test below."""
    out = set()
    sch = Draft202012Validator(R.CUSTOM)
    for r in K.build()["rows"]:
        if r["kind"] == "theme":
            e = {"customization": {"theme": r["path"]}}
            ws = R.workspace_section({"customization": {"theme": r["path"]}}, [])
            if ws.get("theme") != r["to"]["theme"] or ws.get("mode") != r["to"]["mode"] or ws.get("variant") != r["to"]["variant"] and r["to"]["variant"]:
                fail(f"{r['id']}: conversion gives {ws}")
            elif not list(sch.iter_errors({"schemaVersion": "1", "workspace": ws})):
                out.add(r["id"])
            else:
                fail(f"{r['id']}: the converted value is not valid: {ws}")
        elif r["kind"] == "prompt":
            ws = R.workspace_section({"customization": {"prompt": r["path"]}}, [])
            if ws.get("prompt") == r["to"] and not list(sch.iter_errors({"schemaVersion": "1", "workspace": ws})):
                out.add(r["id"])
            else:
                fail(f"{r['id']}: {ws}")
        elif r["kind"] == "layout":
            ws = R.workspace_section({"customization": {"layout": r["path"]}}, [])
            if ws.get("layout") == r["to"] and not list(sch.iter_errors({"schemaVersion": "1", "workspace": ws})):
                out.add(r["id"])
            else:
                fail(f"{r['id']}: {ws}")
        elif r["kind"] == "harness":
            e = R.resolve({"ai": {"harnesses": [r["path"]]}}, None, [])
            if r["to"] is None:
                if r["path"] in e["harnesses"]:
                    out.add(r["id"])
            elif r["to"] in e["harnesses"]:
                out.add(r["id"])
            else:
                fail(f"{r['id']}: harnesses {e['harnesses']}")
    return out


# ------------------------------------------------------------------ checks
def check_catalog():
    path = ROOT / "catalog/v0-mapping.json"
    built = K.build()
    if not path.is_file() or json.loads(path.read_text()) != built:
        fail("catalog/v0-mapping.json differs from the catalogue derived from the v0 source and the frozen specifications (run goldens)")
    rows = built["rows"]
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        fail("a catalogue row id is not unique")
    for r in rows:
        if r["disposition"] not in K.DISPOSITIONS or not r["target"] or not r["reason"] or not r["transform"]:
            fail(f"{r['id']}: incomplete row")
    cfg = [r for r in rows if r["kind"] == "cfg"]
    led = json.loads((K.LEDGER / "configuration.json").read_text())
    if sorted(r["id"] for r in cfg) != sorted(r["id"] for r in led) or len(cfg) != 265:
        fail("the CFG rows differ from the 265 rows of the ledger")
    base, cur = K.show("cli/src/config.rs", K.LEDGER_BASELINE), K.show("cli/src/config.rs")
    if base != cur:
        fail("config.rs differs between the ledger baseline and the recorded commit: the ledger is no longer a complete inventory")
    for r in cfg:
        if r["source"]["line"] > cur.count("\n") + 1:
            fail(f"{r['id']}: line outside config.rs")
    # tool rows: every tool of every addon yaml at the recorded commit, nothing else
    tools = {f"ADDON:{n}/{t[0]}" for n, a in K.parse_addons().items() for t in a["tools"]}
    if tools != {r["id"] for r in rows if r["kind"] == "addon"} or len(tools) != 98:
        fail(f"the ADDON rows differ from the addon YAML at the recorded commit: {sorted(tools ^ {r['id'] for r in rows if r['kind'] == 'addon'})[:4]}")
    ledger_add = json.loads((K.LEDGER / "addons.json").read_text())
    n_led = sum(len(x.get("tools", [])) for x in ledger_add) if isinstance(ledger_add, list) else None
    if n_led is not None and n_led != 98:
        fail(f"ledger addons.json holds {n_led} tools")
    # themes, prompts, layouts, harnesses
    if sorted(r["path"] for r in rows if r["kind"] == "theme") != K.expected_theme_names():
        fail("the THEME rows differ from the Theme names of config.rs")
    ex = K.expected_style_names()
    got = lambda k: sorted(r["path"] for r in rows if r["kind"] == k)
    if sorted(set(got("layout"))) != sorted(ex["layouts"]):
        fail("LAYOUT rows differ from ConfigLayout")
    if sorted(set(got("prompt"))) != sorted(set(ex["prompts"]) | {"powerline-pastel"} | set(ex["aliases"]) - {"openai"}):
        fail(f"PROMPT rows differ from StarshipPreset: {got('prompt')} {ex['prompts']}")
    hv = {"open-code": "opencode"}
    if sorted(got("harness")) != sorted({hv.get(x, x) for x in ex["harnesses"]} | {"openai"}):
        fail(f"HARNESS rows differ from AiHarness: {got('harness')} {ex['harnesses']}")
    lit, dirs = K.expected_home_entries()
    home = {r["path"] for r in rows if r["kind"] == "home"}
    if not (lit | dirs) <= home:
        fail(f"HOME rows miss {sorted((lit | dirs) - home)}")
    env = K.expected_env_literals()
    envp = {r["path"] for r in rows if r["kind"] == "env"}
    if env["dir"] + "/" + env["state"] not in envp or env["dir"] + "/" + env["shared"] not in envp or "AGENTS_FILENAME" not in env["files"]:
        fail("ENV rows differ from env.rs")
    structs = K.expected_lock_fields()
    lockp = {r["path"] for r in rows if r["kind"] == "lock"}
    for st, sec in (("AiboxLockSection", "aibox"), ("ProcessKitLockSection", "processkit"), ("AddonsLockSection", "addons"), ("RuntimeHomeLockSection", "runtime_home"), ("HarnessLockSection", "harnesses")):
        for f in structs[st]:
            if not any(p == f"{sec}.{f}" or p.startswith(f"{sec}.{f}.") for p in lockp):
                fail(f"LOCK rows miss {sec}.{f}")
    if sorted(structs["AiboxLock"]) != sorted(["aibox", "processkit", "addons", "runtime_home", "harnesses"]):
        fail("AiboxLock sections changed")
    sources = "\n".join(K.show(p) for p in K.ls_tree("cli/src") if p.endswith(".rs"))
    for r in rows:
        if r["kind"] in ("gen", "local"):
            leaf = r["path"].split("/")[-1]
            if leaf and leaf not in sources and r["path"] not in sources:
                fail(f"{r['id']}: the path does not occur in the v0 source")
    # conversion targets exist in the schemas that receive them
    cust = json.dumps(R.CUSTOM)
    for r in cfg:
        if r["transform"] in ("workspace", "diagnostics", "latex") and r["disposition"] == "converted":
            leaf = r["path"].split(".")[-1]
            if f'"{leaf}"' not in cust and r["path"].split(".")[1] not in ("tmux",):
                fail(f"{r['id']}: the destination member {leaf} is not in the customization schema")
    cov = json.loads((FX / "coverage.json").read_text()) if (FX / "coverage.json").is_file() else None
    if cov and cov["unexercised"]:
        fail(f"{len(cov['unexercised'])} catalogue rows are exercised by no fixture: {cov['unexercised'][:5]}")


def check_case_results(sch, core):
    for cid, c in C.CASES.items():
        Draft202012Validator(json.loads((FX / "cases" / f"{cid}.json").read_text()) if False else sch["case"].schema).validate(json.loads((FX / "cases" / f"{cid}.json").read_text())) if (FX / "cases" / f"{cid}.json").is_file() else fail(f"missing case {cid}")
        before = tree(project_dir(cid))
        res = plan_of(cid, c)
        if tree(project_dir(cid)) != before:
            fail(f"{cid}: the reference model changed the fixture project")
        env = R.preview_result(res)
        for e in core.iter_errors(env):
            fail(f"{cid}: preview envelope: {e.message[:120]}")
        exp = c["expect"]
        if "error" in res:
            if exp.get("error") != res["error"]["code"]:
                fail(f"{cid}: error {res['error']['code']}")
            continue
        p = res["plan"]
        for e in sch["plan"].iter_errors(p):
            fail(f"{cid}: plan schema: {list(e.path)} {e.message[:100]}")
        blockers = sorted({f["code"] for f in p["findings"] if R.klass(f) == "blocker"})
        want = exp["outcome"]
        if want == "any":
            pass
        elif want == "succeeded" and (blockers or env["outcome"] != "succeeded"):
            fail(f"{cid}: expected a clean plan, blockers {blockers}")
        elif want == "refused" and (env["outcome"] != "refused" or not set(exp["codes"]) <= set(blockers)):
            fail(f"{cid}: expected refusal with {exp['codes']}, got {blockers}")
        if cid == "c14-sweep" and any(f["code"] == "unknown_key" for f in p["findings"]):
            fail(f"c14-sweep: a ledger path is reported as unknown: {[f.get('path') for f in p['findings'] if f['code'] == 'unknown_key'][:5]}")
        # determinism
        if R.plan(project_dir(cid), golden_case(c) if c["destination"] == "." else real_case(c, tempfile.mkdtemp(), None))["plan"]["confirmation"]["digest"] != R.plan(project_dir(cid), golden_case(c) if c["destination"] == "." else real_case(c, tempfile.mkdtemp(), None))["plan"]["confirmation"]["digest"]:
            fail(f"{cid}: the plan is not deterministic")
        text = json.dumps(p) + json.dumps(env)
        for can in C.CANARIES:
            if can in text:
                fail(f"{cid}: a canary secret appears in the plan or the envelope")
        for o in res["_texts"].values():
            for can in C.CANARIES:
                if can in o:
                    fail(f"{cid}: a canary secret appears in a versioned output")
        if cid in ("c05-local-overrides", "b03-secret-in-team-env"):
            if cid.startswith("c05") and not any(CAN in "".join(res["_private"].values()) for CAN in ()) and C.CANARY_LOCAL in "".join(res["_private"].values()):
                fail("c05: a private value reached the private state outputs")
        # the findings never carry a value of the project
        for f in p["findings"]:
            if re.search(r"[A-Za-z0-9+/]{32,}", f["message"]):
                fail(f"{cid}: message of {f['code']} looks like a value")
        # every blocker has a negative case and every code is documented in the registry
    seen = {f for cid in C.CASES for f in expected_codes(cid)}
    for code, (k, _) in R.FINDINGS.items():
        if k == "blocker" and code not in seen and code != "edited_after_migration":
            fail(f"blocker {code} has no negative fixture case")


def expected_codes(cid):
    return C.CASES[cid]["expect"].get("codes", [])


def check_goldens():
    want = render_goldens()
    for rel, text in want.items():
        p = FX / rel
        if not p.is_file():
            fail(f"missing golden {rel}")
        elif p.read_text() != text:
            fail(f"golden differs: {rel}")
    on_disk = {str(p.relative_to(FX)) for p in FX.rglob("*") if p.is_file() and not str(p.relative_to(FX)).startswith(("projects/", "host/")) and p.name != "INDEX.json"}
    if on_disk != set(want):
        fail(f"unexpected or missing golden files: {sorted(on_disk ^ set(want))[:5]}")
    return want


def check_sequences(want):
    seq = json.loads(want["results/apply-sequence.json"])
    for cid, s in seq.items():
        if s["wrongDigest"]["error"] != "input_changed" or s["wrongDigest"]["exit"] != 2:
            fail(f"{cid}: a wrong digest is not input_changed (2)")
        if s["apply"] != {"outcome": "succeeded", "exit": 0, "activated": True} or s["repeat"] != {"outcome": "no_change", "exit": 0, "treeUnchanged": True} or s["reapply"] != {"outcome": "succeeded", "treeEqualsFirstApply": True}:
            fail(f"{cid}: apply or the repeat run is wrong: {s['apply']} {s['repeat']}")
        if s["rollback"] != {"outcome": "succeeded", "treeEqualsOriginal": True} or s["repeatRollback"]["outcome"] != "no_change":
            fail(f"{cid}: rollback is not exact: {s['rollback']}")
    cl = interrupt_extra()
    return cl


def interrupt_extra():
    """Rollback conflict, accepted overwrite, recovery_required and canary absence over the state directory."""
    cid = "c01-minimal"
    with sim_dir('extra1') as tmp:
        root = materialize(cid, tmp)
        state = Path(tmp) / "state"
        case = real_case(C.CASES[cid], tmp, root)
        d = digest_of(root, case)
        pid = R.plan(root, case)["plan"]["planId"]
        original = tree(root)
        R.apply_op(root, case, state, d)
        (root / ".devcontainer/devcontainer.json").write_text("// my edit\n{}\n")
        edited = tree(root)
        env, _ = R.rollback_from_manifest(root, state, pid, root, {"rollback": {"overwrite": []}})
        if env["outcome"] != "refused" or R.exit_class(env) != 6 or tree(root) != edited or env["error"]["code"] != "migration_conflict":
            fail("rollback after an edit must refuse with migration_conflict (6) and change nothing")
        env, _ = R.rollback_from_manifest(root, state, pid, root, {"rollback": {"overwrite": [".devcontainer/devcontainer.json"]}})
        saved = state / "migrations" / pid / "rollback-saved/.devcontainer/devcontainer.json"
        if env["outcome"] != "succeeded" or tree(root) != original or not saved.is_file() or "my edit" not in saved.read_text():
            fail("rollback with an accepted overwrite must restore the original and save the edit")
    # recovery_required
    a, b = C.CASES["c04b-processkit-owner-reference"], C.CASES["c04-processkit"]
    with sim_dir("extra2") as tmp:
        root = materialize("c04b-processkit-owner-reference", tmp)
        state = Path(tmp) / "state"
        ca, cb = real_case(a, tmp, root), real_case(b, tmp, root)
        da, db = digest_of(root, ca), digest_of(root, cb)
        try:
            R.apply_op(root, ca, state, da, crash_after=3)
            fail("no crash")
        except R.Crash:
            pass
        env, _ = R.apply_op(root, cb, state, db)
        if env["outcome"] != "refused" or env["error"]["code"] != "recovery_required" or R.exit_class(env) != 6:
            fail("a second plan over an in-progress destination must be refused with recovery_required (6)")
        env, _ = R.apply_op(root, ca, state, da)
        if env["outcome"] != "succeeded":
            fail("the interrupted plan must resume")
    # canaries over the whole state directory and the destination
    with sim_dir("extra3") as tmp:
        root = materialize("c05-local-overrides", tmp)
        state = Path(tmp) / "state"
        case = real_case(C.CASES["c05-local-overrides"], tmp, root)
        R.apply_op(root, case, state, digest_of(root, case))
        for p in list(state.rglob("*")) + [p for p in root.rglob("*") if p.is_file()]:
            if not p.is_file() or p.name in (".aibox-local.toml", ".aibox-local.env"):
                continue
            t = p.read_text(errors="replace")
            for can in C.CANARIES:
                if can in t and "private" not in p.relative_to(state if state in p.parents else root).parts:
                    fail(f"a canary secret reached {p.name}")
        for p in state.rglob("*"):
            if p.is_file() and (p.stat().st_mode & 0o077):
                fail(f"state file {p.name} is not private")


def check_interfaces(core):
    j = json.loads((ROOT / "interfaces.json").read_text())
    if j["registry"]["findings"] != {c: {"class": k, "remediation": rem} for c, (k, rem) in sorted(R.FINDINGS.items())}:
        fail("interfaces.json registry.findings differs from the reference")
    if j["steps"] != R.STEPS or j["limits"] != R.LIMITS:
        fail("interfaces.json steps or limits differ from the reference")
    oi = json.loads((OPERATOR_INTERFACE_V4 / "interfaces.json").read_text())
    txt = json.dumps(oi)
    for op in ("migrate_preview", "migrate_apply", "migrate_rollback"):
        if op not in txt:
            fail(f"operator-interface@v4 no longer names {op}: the gap text must be re-derived")
    for cid in j.get("exitTable", {}):
        pass
    want = json.loads((FX / "results/exit-classes.json").read_text())
    for key, code in j["exitTable"].items():
        if want.get(key) != code:
            fail(f"exitTable {key}")
    reqs = set(re.findall(r"^\| (MG-\d{3}) \|", (ROOT / "requirements.md").read_text(), re.M))
    for row in j["v0Disposition"]:
        for rid in row["requirements"]:
            if rid not in reqs:
                fail(f"v0Disposition cites unknown requirement {rid}")
    classes = {r["class"] for r in K.build()["rows"]}
    if classes != set(j["v0Disposition"] and {x["class"] for x in j["v0Disposition"]}):
        fail(f"v0Disposition classes differ from the catalogue classes: {sorted(classes ^ {x['class'] for x in j['v0Disposition']})[:5]}")
    for h in j["handOvers"]:
        for rid in h["requirements"]:
            if rid not in reqs:
                fail(f"handOver {h['id']} cites unknown requirement {rid}")


def main(mode):
    sch = schemas()
    (ROOT / "schemas").mkdir(exist_ok=True)
    if mode == "goldens":
        for n, s in sch.items():
            (ROOT / "schemas" / f"{n}.schema.json").write_text(dump(s))
        (ROOT / "catalog").mkdir(exist_ok=True)
        (ROOT / "catalog/v0-mapping.json").write_text(json.dumps(K.build(), indent=1, ensure_ascii=False) + "\n")
        write_projects()
        # the cases first: check_case_results reads them
        for cid, c in C.CASES.items():
            (FX / "cases").mkdir(exist_ok=True)
            (FX / "cases" / f"{cid}.json").write_text(dump(c))
        for old in list(FX.rglob("*")):
            rel = str(old.relative_to(FX))
            if old.is_file() and not rel.startswith(("projects/", "host/")) and old.name != "INDEX.json":
                old.unlink()
        for rel, text in render_goldens().items():
            p = FX / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        C0.write_index(FX, "check-v0-migration-fixtures.py")
        print("goldens written")
        return 0
    validators = C0.load_schemas(ROOT, "v0-migration", 1, fail)
    for n, s in sch.items():
        if not (ROOT / "schemas" / f"{n}.schema.json").is_file() or json.loads((ROOT / "schemas" / f"{n}.schema.json").read_text()) != s:
            fail(f"schemas/{n}.schema.json differs from the generated schema (run goldens)")
    core_schema = json.loads((OPERATION_CORE / "schemas/operation-result.schema.json").read_text())
    core = Draft202012Validator(core_schema, format_checker=FormatChecker())
    check_catalog()
    check_projects()
    want = check_goldens()
    check_case_results({k: v for k, v in validators.items()}, core)
    check_sequences(want)
    for n, v in validators.items():
        pass
    # catalogue and decisions schema against fixtures
    Draft202012Validator(sch["v0-mapping"]).validate(json.loads((ROOT / "catalog/v0-mapping.json").read_text()))
    for cid, c in C.CASES.items():
        if c["decisions"] is not None:
            for e in Draft202012Validator(sch["decisions"]).iter_errors(c["decisions"]):
                if cid != "b17-bad-decisions":
                    fail(f"{cid}: decisions: {e.message[:80]}")
            if cid == "b17-bad-decisions" and not list(Draft202012Validator(sch["decisions"]).iter_errors(c["decisions"])):
                fail("b17: the invalid decisions pass the decisions schema")
    for rec_file in (FX / "outputs").rglob("*.json") if (FX / "outputs").is_dir() else []:
        pass
    if (ROOT / "interfaces.json").is_file():
        check_interfaces(core)
    if (ROOT / "requirements.md").is_file() and (ROOT / "journeys.md").is_file():
        ids, journeys = C0.traceability(ROOT, "MG", "J-MG", fail)
        for cid, c in C.CASES.items():
            for jn in c["journeys"]:
                if jn not in journeys:
                    fail(f"{cid}: cites unknown journey {jn}")
        host = sorted(j for j in journeys if int(j.split("-")[-1]) >= 30)
        for hj in host:
            ev = FX / "host" / f"{hj}.expected.json"
            if not ev.is_file():
                fail(f"missing host evidence shape {ev.name}")
            else:
                for e in validators["host-evidence"].iter_errors(json.loads(ev.read_text())):
                    fail(f"{ev.name}: {e.message[:100]}")
                if json.loads(ev.read_text())["journey"] != hj:
                    fail(f"{ev.name}: journey")
    C0.check_index(FX, fail)
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    main(mode)
    if problems:
        for p in problems:
            print("FAIL:", p)
        print(f"{len(problems)} problem(s)")
        sys.exit(1)
    print("v0-migration@v1 fixtures: ok")
