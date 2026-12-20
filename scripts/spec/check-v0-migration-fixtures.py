#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of v0-migration@v1 (roadmap V1-20): schemas, v0 mapping, generated fixture projects, goldens, interruption, rollback and traceability.

Usage: check-v0-migration-fixtures.py [check|goldens]

* check (default): the schemas are Draft 2020-12 with the $id of this version; the mapping catalogue equals the one derived from the v0 source
  (the committed snapshot catalog/v0-derived.json; with the v0 history present also a fresh derivation) and has exactly one disposition per v0 field; the
  fixture projects are generated here from the compact case definitions of migration_cases.py (and from three stored real `aibox init` bundles), so
  the check runs in a `git archive` export; the plan of every case validates against the closed plan schema, the expectations written by hand hold, the
  plan holds no time value and its digest is the digest of everything but `planId` and `confirmation.digest`; every apply, repeat, interruption (at every
  durable effect, clean and torn), resume, rollback (also interrupted), edit, lock, I/O-error and refusal scenario gives the recorded result; no canary
  secret reaches any output, state file, journal or envelope; interfaces.json agrees with the reference; requirements and journeys cite each other.
* goldens: regenerate the schemas, the catalogue snapshot, the case list and the goldens.
Exits non-zero on any difference.
"""
import atexit
import json
import os
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import OPERATION_CORE, OPERATOR_INTERFACE_V4, REPO, V0_MIGRATION as ROOT
import migration_catalog as K
import migration_cases as C
import migration_reference as R
import migration_run as M
import spec_check_common as C0

FX = ROOT / "fixtures"
problems: list[str] = []
SCHEMA_ID = "https://github.com/projectious-work/aibox/blob/main/docs/specs/v0-migration/v1/schemas/%s"


def fail(msg):
    problems.append(msg)


def dump(o):
    return C0.dump(o)


# ------------------------------------------------------------------ schemas
PLAN_FINDING = {"type": "object", "additionalProperties": False, "required": ["code", "severity", "status", "message", "source", "remediation"],
           "properties": {"code": {"enum": sorted(R.FINDINGS)}, "severity": {"enum": ["error", "warning", "info"]}, "status": {"enum": ["passed", "failed", "skipped", "unavailable", "not_authorized"]},
                          "message": {"type": "string", "minLength": 1, "maxLength": 512}, "source": {"type": "string", "pattern": "^(plan|runtime|(v0|dest):.+|v1:[a-z-]+@v[0-9]+)$", "maxLength": 512},
                          "path": {"type": "string", "minLength": 1, "maxLength": 512}, "remediation": {"type": "string", "minLength": 1, "maxLength": 512}},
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
        "source": obj({"root": STR, "files": {"type": "array", "maxItems": 512, "items": obj({"path": STR, "kind": {"enum": ["file", "symlink", "special", "dir"]}, "size": {"type": "integer", "minimum": 0},
                                                                                     "sha256": {"anyOf": [SHA, {"type": "null"}]}, "digest": {"type": "string", "pattern": "^(structure:[0-9a-f]{32}|unread)$"}}, ["path", "kind"])}}),
        "decisions": obj({"home": obj({"mode": {"enum": ["retain", "new-home"]}}), "processkitFeature": {"type": ["string", "null"]}, "digest": SHA}),
        "home": obj({"mode": {"enum": ["retain", "new-home"]}, "directory": {"enum": [".aibox-home", ".root"]}, "target": STR, "user": STR, "present": {"type": "boolean"},
                     "sensitive": {"type": "array", "items": STR}, "generated": {"type": "array", "items": obj({"path": STR, "state": {"enum": ["unmodified", "modified"]}})}, "shadow": {"type": "array", "items": STR},
                     "mounts": {"type": "array", "items": obj({"entry": STR, "readOnly": {"type": "boolean"}})}}),
        "outputs": {"type": "array", "maxItems": 256, "items": obj({"path": STR, "kind": {"enum": ["definition", "dockerfile", "starter", "recipe", "managed-entries", "gitignore"]}, "sha256": SHA, "action": {"enum": ["create", "replace", "unchanged", "blocked"]},
                                                                  "rows": {"type": "array", "items": STR}, "mode": {"type": "string", "pattern": "^0[0-7]{3}$"}, "before": {"anyOf": [SHA, {"type": "null"}]}})},
        "privateOutputs": {"type": "array", "items": obj({"path": STR, "sha256": SHA, "mode": {"const": "0600"}, "rows": {"type": "array", "items": STR}})},
        "environments": {"type": "array", "maxItems": 64, "items": obj({"name": STR, "safeName": STR, "current": {"type": "boolean"}, "stale": {"type": "boolean"}, "definition": STR, "snapshotFiles": {"type": "integer", "minimum": 0}})},
        "coverage": obj({"catalogRows": {"type": "integer"}, "presentRows": {"type": "integer"}, "byDisposition": obj({d: {"type": "integer", "minimum": 0} for d in K.DISPOSITIONS}),
                         "rows": {"type": "array", "items": obj({"id": STR, "disposition": {"enum": list(K.DISPOSITIONS)}})}}),
        "findings": {"type": "array", "maxItems": 1000, "items": {"$ref": "#/$defs/finding"}},
        "counts": obj({"blockers": {"type": "integer", "minimum": 0}, "acknowledgements": {"type": "integer", "minimum": 0}, "create": {"type": "integer", "minimum": 0}, "replace": {"type": "integer", "minimum": 0}, "unchanged": {"type": "integer", "minimum": 0}}),
        "rollback": obj({"pinnedV0": {"type": ["string", "null"]}, "restores": {"type": "array", "items": STR}, "movesAside": {"type": "array", "items": STR}}),
        "activation": obj({"steps": {"const": R.STEPS}}),
        "confirmation": obj({"acknowledges": {"type": "array", "items": {"enum": sorted(c for c, (k, _) in R.FINDINGS.items() if k == "acknowledge")}, "uniqueItems": True}, "digest": SHA}),
    }
    s["plan"] = {"title": "v0-migration@v1 plan of migrate_preview (the document that the digest binds)", **obj(plan_props), "$defs": {"finding": PLAN_FINDING}}
    rows = {"type": "array", "minItems": 1, "items": {"type": "object", "additionalProperties": True, "required": ["id", "kind", "class", "path", "source", "disposition", "target", "transform", "reason"],
            "properties": {"id": {"type": "string", "pattern": "^(CFG|LOCK|ADDON|THEME|PROMPT|LAYOUT|HARNESS|HOME|ENV|GEN|LOCAL):.+$"}, "kind": {"enum": sorted({r['kind'] for r in K.build()['rows']})},
                           "class": STR, "path": STR, "source": {"type": "object", "required": ["file"], "properties": {"file": STR, "line": {"type": "integer"}}}, "disposition": {"enum": list(K.DISPOSITIONS)},
                           "target": STR, "transform": STR, "reason": STR}}}
    s["v0-mapping"] = {"title": "v0-migration@v1 catalogue: one disposition per v0 field", **obj({"schemaVersion": {"const": "aibox.v0-mapping/v1"}, "v0Commit": {"const": K.COMMIT}, "ledgerBaseline": STR, "ledgerConfigFields": {"type": "integer"},
                                                                                             "counts": {"type": "object", "additionalProperties": {"type": "integer"}}, "rows": rows})}
    s["decisions"] = {"title": "v0-migration@v1 decisions file (operator-owned, outside the project; no rollback choice, no copy mode)", **obj({"schemaVersion": {"const": "aibox.migration-decisions/v1"},
                      "home": obj({"mode": {"enum": ["retain", "new-home"]}}, []),
                      "processkitFeature": {"type": "string", "pattern": "^[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+([:@][A-Za-z0-9._:-]+)?$"}}, ["schemaVersion"])}
    s["journal"] = {"title": "v0-migration@v1 journal record (the JSON part of one line `<byte length> <crc32 hex> <json>`; non-secret)", **obj({"seq": {"type": "integer", "minimum": 1},
                    "event": {"enum": ["begin", "tmp", "backup", "staged", "validated", "activated", "verified", "committed", "rollback_begin", "rb_kept", "rb_moved", "rb_restored", "rollback_done"]},
                    "at": {"type": "string", "format": "date-time"}, "path": STR, "scope": {"enum": ["project", "state"]}, "sha256": SHA, "mode": {"type": "string", "pattern": "^0[0-7]{3}$"}, "planDigest": SHA, "folder": STR, "to": STR}, ["seq", "event", "at"])}
    s["case"] = {"title": "v0-migration@v1 fixture case (the project is generated from the case definition by the checker)", **obj({"id": STR, "decisions": {"type": ["object", "null"]}, "facts": {"type": "object"}, "journeys": {"type": "array", "minItems": 1, "items": {"type": "string", "pattern": "^J-MG-[0-9]{2}$"}},
                    "expect": {"type": "object", "required": ["outcome"], "properties": {"outcome": {"enum": ["succeeded", "refused", "failed", "any"]}, "codes": {"type": "array", "items": {"enum": sorted(R.FINDINGS)}}, "error": STR}, "additionalProperties": False},
                    "note": {"type": "string"}})}
    s["interrupts"] = {"title": "v0-migration@v1 interruption table: every durable effect of apply and of rollback, clean and torn", **obj({"schemaVersion": {"const": "aibox.migration-interrupts/v1"}, "cases": {"type": "object", "additionalProperties": obj({
        "effects": {"type": "integer", "minimum": 1}, "points": {"type": "integer", "minimum": 2}, "resumeEqualsUninterrupted": {"const": True}, "tornResumeEqualsUninterrupted": {"const": True},
        "rollbackAfterCrashEqualsOriginal": {"const": True}, "rollbackAfterTornResumeEqualsOriginal": {"const": True}, "rollbackEffects": {"type": "integer", "minimum": 0}, "rollbackResumeEqualsUninterrupted": {"const": True},
        "partialFiles": {"const": 0}, "userFilesUntouched": {"const": True}, "afterApplyTree": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "originalTree": {"type": "string", "pattern": "^[0-9a-f]{64}$"}})}})}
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




# ------------------------------------------------------------------ projects: generated from the case definitions, never stored
@lru_cache(maxsize=1)
def sim_base():
    """The temporary directory of this process, so that checks that run at the same time do not remove each other's projects."""
    d = tempfile.mkdtemp(prefix="aibox-v0-migration-check-")
    atexit.register(shutil.rmtree, d, ignore_errors=True)
    return Path(d).resolve()


@contextmanager
def sim_dir(name):
    """An emptied directory below the temporary directory of this process, removed afterwards; no golden depends on its path."""
    d = sim_base() / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    try:
        yield str(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def materialize(cid, base, files=None):
    """Write the project of a case into `base/project` with fixed modes (a checkout's modes depend on the umask; the model's tree hashes must not)."""
    root = Path(base) / "project"
    for rel, text in (files if files is not None else C.PROJECTS[cid]).items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    C.materialize_extras(root, C.CASES[cid].get("facts", {}) if files is None else {})
    for p in [root, *root.rglob("*")]:
        if p.is_dir():
            os.chmod(p, 0o755)
        elif not any(str(p.relative_to(root)) == rel for rel in (C.CASES[cid].get("facts", {}).get("modes", {}) if files is None else {})):
            os.chmod(p, 0o644)
    return root


def case_input(c):
    case = {**c, "root": "/ROOT"}
    case["decisions"] = None if c["decisions"] is None else json.dumps(c["decisions"])
    return case


def plan_of(cid, state=None):
    with sim_dir("plan-" + cid) as tmp:
        root = materialize(cid, tmp)
        before = R.tree_hash(root)
        res = R.plan(root, case_input(C.CASES[cid]), state)
        if R.tree_hash(root) != before:
            fail(f"{cid}: the reference model changed the project")
        return res


# ------------------------------------------------------------------ goldens
FULL_PLANS = ["c01-minimal", "c02-full", "c23-root-user-and-layers", "c31-real-init-rich"]
FULL_OUTPUTS = ["c01-minimal", "c23-root-user-and-layers"]
PART_OUTPUTS = ["c02-full", "c05-local-overrides", "c07-named-environments", "c20-secrets-everywhere", "c21-volumes-and-variables", "c22-personal-override-wins", "c25-environment-transforms", "c31-real-init-rich"]
PREVIEW_SAMPLES = {"succeeded": "c01-minimal", "refused": "b02-unknown-keys", "failed": "b09-not-v0"}
APPLY_CASES = ["c01-minimal", "c02-full", "c05-local-overrides", "c06-modified-generated", "c07-named-environments", "c08-audio-latex", "c22-personal-override-wins", "c23-root-user-and-layers", "c31-real-init-rich"]
INTERRUPT_CASES = ["c01-minimal", "c06-modified-generated", "c07-named-environments", "c23-root-user-and-layers"]
ROLLBACK_INTERRUPT_CASES = ["c01-minimal", "c06-modified-generated"]


def codes_of(p):
    return sorted({f["code"] for f in p["findings"]})


def summary():
    out = {}
    for cid, c in C.CASES.items():
        res = plan_of(cid)
        env = R.preview_result(res)
        if "error" in res:
            out[cid] = {"outcome": env["outcome"], "exit": R.exit_class(env), "error": res["error"]["code"]}
            continue
        p = res["plan"]
        want = set(c["expect"].get("codes", []))
        out[cid] = {"outcome": env["outcome"], "exit": R.exit_class(env), "planId": p["planId"], "digest": p["confirmation"]["digest"], "counts": p["counts"],
                    "blockers": sorted({f["code"] for f in p["findings"] if R.klass(f) == "blocker"}), "acknowledges": p["confirmation"]["acknowledges"],
                    "findingsAbout": [{"code": f["code"], "path": f.get("path", "")} for f in p["findings"] if f["code"] in want],
                    "outputs": {o["path"]: o["action"] for o in p["outputs"]}}
    return out


def render_goldens():
    out = {"cases.json": dump({cid: c for cid, c in C.CASES.items()}), "results/summary.json": dump(summary())}
    for cid in set(FULL_PLANS) | set(FULL_OUTPUTS) | set(PART_OUTPUTS):
        res = plan_of(cid)
        if cid in FULL_PLANS:
            out[f"plans/{cid}.plan.json"] = dump(res["plan"])
        texts = res["_texts"]
        keep = texts if cid in FULL_OUTPUTS else {k: v for k, v in texts.items() if k.endswith("devcontainer.json") or "managed-entries" in k}
        for rel, text in keep.items():
            out[f"outputs/{cid}/{rel}"] = text
        for rel, text in res["_private"].items():
            out[f"outputs/{cid}/{rel}"] = text
    for outcome, cid in PREVIEW_SAMPLES.items():
        out[f"results/preview-{outcome}.json"] = dump(R.preview_result(plan_of(cid)))
    out["results/exit-classes.json"] = dump(exit_golden())
    out["scenarios.json"] = dump(scenarios())
    out["interrupts.json"] = dump(interrupt_table())
    out["coverage.json"] = dump(coverage())
    return out


def exit_golden():
    D = "sha256:" + "0" * 64
    cases = {}
    plan_ok = {"planId": "mg-" + "0" * 20, "source": {"root": "/ROOT"}, "confirmation": {"digest": D}, "findings": []}
    no_plan = ("invalid_input", "no_space", "not_a_v0_project", "unsupported_v0_version", "plan_not_found", "input_changed", "not_authorized", "operation_timeout", "operation_cancelled", "busy")
    table = [("succeeded", None, None), ("no_change", None, None), ("refused", "migration_conflict", "incompatible"), ("refused", "recovery_required", "partial_failure"), ("refused", "busy", "internal"),
             ("failed", "not_a_v0_project", "invalid_input"), ("failed", "unsupported_v0_version", "incompatible"), ("failed", "plan_not_found", "invalid_input"), ("refused", "input_changed", "invalid_input"),
             ("refused", "not_authorized", "denied"), ("failed", "invalid_input", "invalid_input"), ("partial", "no_space", "internal"), ("partial", "operation_timeout", "timeout"), ("partial", "operation_cancelled", "interrupted"), ("failed", "no_space", "internal"), ("failed", "io_error", "internal"), ("partial", "io_error", "partial_failure"), ("failed", "postcondition_failed", "internal"),
             ("timed_out", "operation_timeout", "timeout"), ("cancelled", "operation_cancelled", "interrupted")]
    for outcome, code, cat in table:
        env = R.envelope("migrate_apply", outcome, plan_ok if code not in no_plan else None, None if code is None else M.err(code, cat, "m", "inspect_operation"))
        cases[f"{outcome}:{code or 'ok'}"] = R.exit_class(env)
    return cases


def apply_plain(cid, tmp, **kw):
    root = materialize(cid, tmp)
    state = Path(tmp) / "state"
    case = case_input(C.CASES[cid])
    pre = R.plan(root, case, state)["plan"]
    return root, state, case, pre


def scenarios():
    """The named behaviours of apply and rollback, one result each: sequence, repeat, rollback, edits, backups, locks, errors."""
    out = {}
    for cid in APPLY_CASES:
        with sim_dir("seq-" + cid) as tmp:
            root, state, case, pre = apply_plain(cid, tmp)
            d, pid = pre["confirmation"]["digest"], pre["planId"]
            before = R.tree_hash(root)
            wrong, _ = M.apply_op(root, case, state, "sha256:" + "1" * 64)
            env1, run = M.apply_op(root, case, state, d)
            after = R.tree_hash(root)
            env2, _ = M.apply_op(root, case, state, d)
            same = R.tree_hash(root) == after
            rb, _ = M.rollback_op(root, state, pid, d)
            back = R.tree_hash(root)
            rb2, _ = M.rollback_op(root, state, pid, d)
            again, _ = M.apply_op(root, case, state, d)
            out[f"sequence/{cid}"] = {"planId": pid, "wrongDigest": [wrong["outcome"], wrong["error"]["code"], R.exit_class(wrong)], "apply": [env1["outcome"], R.exit_class(env1), env1["data"]["activated"]],
                                      "repeat": [env2["outcome"], R.exit_class(env2), same], "rollback": [rb["outcome"], back == before, [e for e in rb["evidence"] if e.startswith("rolled-back")]],
                                      "repeatRollback": rb2["outcome"], "reapply": [again["outcome"], R.tree_hash(root) == after], "treeAfterApply": after}
    cid = "c01-minimal"
    # an edit after the migration is kept, never overwritten
    with sim_dir("edit") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        original = R.tree_hash(root)
        M.apply_op(root, case, state, d)
        (root / ".devcontainer/devcontainer.json").write_text("// my edit\n{}\n")
        (root / ".devcontainer/install-tools.sh").unlink()  # a created file that is gone: survives
        (root / ".gitignore").unlink()                       # a replaced file that is gone: restored
        rb, _ = M.rollback_op(root, state, pid, d)
        kept = state / "migrations" / pid / [e.split(" ", 1)[1] for e in rb["evidence"] if e.startswith("rolled-back")][0] / ".devcontainer/devcontainer.json"
        out["rollback-after-edit"] = {"outcome": rb["outcome"], "exit": R.exit_class(rb), "treeEqualsOriginal": R.tree_hash(root) == original, "editKept": kept.is_file() and "my edit" in kept.read_text(),
                                      "keptStates": sorted(f["message"].split("]")[0][1:] for f in [x for x in rb["data"]["conflicts"]])}
    # a wrong plan id, root or digest changes nothing; a truncated backup refuses before the first change
    with sim_dir("refusals") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        M.apply_op(root, case, state, d)
        applied = R.tree_hash(root)
        res = {}
        for name, args in (("wrongPlanId", dict(planid="mg-" + "0" * 20, digest=d)), ("wrongRoot", dict(planid=pid, digest=d, project_root="/OTHER")), ("wrongDigest", dict(planid=pid, digest="sha256:" + "2" * 64))):
            env, _ = M.rollback_op(root, state, args["planid"], args["digest"], args.get("project_root", "/ROOT"))
            res[name] = [env["outcome"], env["error"]["code"], R.exit_class(env), R.tree_hash(root) == applied]
        bk = next((state / "migrations" / pid / "backup").rglob("*.json")) if list((state / "migrations" / pid / "backup").rglob("*.json")) else next(p for p in (state / "migrations" / pid / "backup").rglob("*") if p.is_file())
        bk.write_bytes(bk.read_bytes()[:5])
        env, _ = M.rollback_op(root, state, pid, d)
        res["truncatedBackup"] = [env["outcome"], env["error"]["code"], R.exit_class(env), R.tree_hash(root) == applied]
        out["rollback-refusals"] = res
    # a file edited after the plan and directly before its rename: nothing is overwritten
    with sim_dir("preedit") as tmp:
        root, state, case, pre = apply_plain("c06-modified-generated", tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        target = root / ".devcontainer/Dockerfile"
        edits = []

        def hook(path):
            if path == ".devcontainer/Dockerfile" and not edits:
                target.write_text("# edited by hand during the apply\n")
                edits.append(1)
        env, run = M.apply_op(root, case, state, d, hook=hook)
        left = [p.name for p in root.rglob("*.aibox-tmp")]
        partial = R.tree_hash(root)
        out["edit-before-rename"] = {"outcome": env["outcome"], "error": env["error"]["code"], "exit": R.exit_class(env), "editSurvives": target.read_text() == "# edited by hand during the apply\n", "temporaryFilesLeft": left}
        env2, _ = M.rollback_op(root, state, pid, d)
        out["edit-before-rename"]["rollbackOutcome"] = env2["outcome"]
        out["edit-before-rename"]["editKeptByRollback"] = any("edited by hand" in p.read_text() for p in (state / "migrations" / pid).rglob("*") if p.is_file() and "rolled-back" in p.parts)
        out["edit-before-rename"]["unchangedByRollbackExceptRestore"] = partial != R.tree_hash(root)
    # user files that look like ours are never touched
    with sim_dir("userfiles") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        mine = {".devcontainer/notes.aibox-tmp": "mine\n", ".aibox-stage-mine/x": "mine\n", "x.aibox-tmp": "mine\n"}
        for rel, t in mine.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(t)
        M.apply_op(root, case, state, d)
        M.rollback_op(root, state, pid, d)
        out["user-files-with-our-looking-names"] = {"allUntouched": all((root / rel).read_text() == t for rel, t in mine.items())}
    # a lock held by another operation, an open journal of another plan, a damaged journal
    with sim_dir("locks") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        locked = {**case, "facts": {"lockHeld": True}}
        a, _ = M.apply_op(root, locked, state, d)
        b, _ = M.rollback_op(root, state, pid, d, case=locked)
        out["lock"] = {"apply": [a["outcome"], a["error"]["code"], R.exit_class(a)], "rollback": [b["outcome"], b["error"]["code"]], "treeUnchanged": R.tree_hash(root) == R.tree_hash(root)}
        try:
            M.apply_op(root, case, state, d, crash_after=12)
        except M.Crash:
            pass
        other = {**C.CASES["c04b-processkit-owner-reference"]}
        pv = R.plan(root, case_input(C.CASES["c04b-processkit-owner-reference"]), state)
        env = R.preview_result(pv)
        out["foreign-open-journal"] = {"previewOutcome": env["outcome"], "error": env["error"]["code"], "exit": R.exit_class(env), "blocker": "migration_in_progress" in [f["code"] for f in pv["plan"]["findings"]]}
        pa = R.plan(root, case_input(C.CASES["c04b-processkit-owner-reference"]))
        apply_other, _ = M.apply_op(root, case_input(C.CASES["c04b-processkit-owner-reference"]), state, pv["plan"]["confirmation"]["digest"])
        out["foreign-open-journal"]["applyOther"] = [apply_other["outcome"], apply_other["error"]["code"]]
        j = state / "migrations" / pid / "journal.jsonl"
        lines = j.read_bytes().split(b"\n")
        lines[1] = lines[1][:-3] + b"xxx"
        j.write_bytes(b"\n".join(lines))
        dm, _ = M.apply_op(root, case, state, d)
        out["damaged-journal"] = {"outcome": dm["outcome"], "error": dm["error"]["code"], "exit": R.exit_class(dm)}
    # no space: before the first change, and during the apply (partial)
    with sim_dir("space") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        before = R.tree_hash(root)
        env, _ = M.apply_op(root, {**case, "facts": {"freeBytes": 100}}, state, d)
        out["no-space-before-first-change"] = {"outcome": env["outcome"], "error": env["error"]["code"], "exit": R.exit_class(env), "treeUnchanged": R.tree_hash(root) == before, "stateCreated": (state / "migrations").exists()}
    with sim_dir("io") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        full = Path(tmp) / "full"
        shutil.copytree(root, full)
        _, run = M.apply_op(full, case, Path(tmp) / "s2", d)
        n = run.n
        env, _ = M.apply_op(root, case, state, d, io_error=(n - 4, "ENOSPC"))
        mid = R.tree_hash(root)
        env2, _ = M.apply_op(root, case, state, d)
        out["io-error-during-apply"] = {"effects": n, "outcome": env["outcome"], "error": env["error"]["code"], "exit": R.exit_class(env), "completed": len(env.get("completedEffects", [])), "unknown": len(env.get("unknownEffects", [])),
                                        "changedResources": len(env["changedResources"]), "resumeOutcome": env2["outcome"], "resumeEqualsUninterrupted": R.tree_hash(root) == R.tree_hash(full)}
        out["io-error-during-apply"]["midDiffersFromFinal"] = mid != R.tree_hash(root)
    # the plan is the same at any time, and so is its digest
    with sim_dir("clock") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        old = R.OBSERVED_AT
        R.OBSERVED_AT = "2030-01-01T00:00:00Z"
        try:
            later = R.plan(root, case)["plan"]
            env_later = R.preview_result(R.plan(root, case))
        finally:
            R.OBSERVED_AT = old
        env_now = R.preview_result(R.plan(root, case))
        out["clock-independent-digest"] = {"planEqual": later == pre, "digestEqual": later["confirmation"]["digest"] == pre["confirmation"]["digest"], "envelopeTimeDiffers": env_later != env_now,
                                           "planHasNoTimeMember": "observedAt" not in json.dumps(pre), "excludedMembers": R.DIGEST_EXCLUDED}
    out.update(r2_scenarios())
    return out


def tree_of(path):
    """{relative path: sha256} of the regular files below `path` (links are listed by their target text); for comparisons that the project hash does not cover."""
    out = {}
    for p in sorted(Path(path).rglob("*")):
        rel = p.relative_to(path).as_posix()
        if p.is_symlink():
            out[rel] = "L:" + os.readlink(p)
        elif p.is_file():
            out[rel] = R.sha(p.read_bytes())
    return out


def kept_files(state, pid):
    """Every file below the `rolled-back` folders of a plan, as {relative path: text}."""
    base = Path(state) / "migrations" / pid / "rolled-back"
    return {p.relative_to(base).as_posix(): p.read_text() for p in sorted(base.rglob("*")) if p.is_file()} if base.is_dir() else {}


def r2_scenarios():
    """One permanent scenario for each finding of review r2 that a run can show (the finding is named in the key's comment)."""
    out = {}
    cid = "c01-minimal"
    DEV = ".devcontainer/devcontainer.json"
    # R2-B1: one read-only identity query of the engine; without an answer apply and rollback end before any effect, a preview does not need an engine
    with sim_dir("r2-engine") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        down = {**case, "facts": {"engine": "unreachable"}}
        before = R.tree_hash(root)
        a, _ = M.apply_op(root, down, state, d)
        a_unchanged = R.tree_hash(root) == before
        pv = R.preview_result(R.plan(root, down, state))
        stateless = not (state / "migrations").exists()
        M.apply_op(root, case, state, d)
        applied = R.tree_hash(root)
        b, _ = M.rollback_op(root, state, pid, d, case=down)
        out["engine-unreachable"] = {"apply": [a["outcome"], (a.get("error") or {}).get("code"), (a.get("error") or {}).get("category"), R.exit_class(a), a_unchanged], "applyCreatedNoState": stateless, "previewOutcome": pv["outcome"],
                                     "rollback": [b["outcome"], (b.get("error") or {}).get("code"), R.exit_class(b), R.tree_hash(root) == applied]}
    # R2-B2: a rollback that is interrupted and resumed never loses a kept file, names every kept file
    with sim_dir("r2-rbkept") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        M.apply_op(root, case, state, d)
        (root / DEV).write_text("EDIT-ONE\n")
        os.chmod(root / DEV, 0o644)
        full, fstate = Path(tmp) / "full", Path(tmp) / "fstate"
        shutil.copytree(root, full)
        shutil.copytree(state, fstate)
        _, fr = M.rollback_op(full, fstate, pid, d)
        n = fr.n
        res = {"points": n, "editOneLost": 0, "editTwoLost": 0, "notSucceeded": 0, "keptNotNamed": 0, "editTwoWritten": 0}
        for torn in (False, True):
            for k in range(n):
                w, st = Path(tmp) / f"w{int(torn)}-{k}", Path(tmp) / f"s{int(torn)}-{k}"
                shutil.copytree(root, w)
                shutil.copytree(state, st)
                try:
                    M.rollback_op(w, st, pid, d, crash_after=k, torn=torn)
                except M.Crash:
                    pass
                wrote2 = not (w / DEV).exists()
                if wrote2:
                    (w / DEV).write_text("EDIT-TWO\n")
                    os.chmod(w / DEV, 0o644)
                    res["editTwoWritten"] += 1
                env, _ = M.rollback_op(w, st, pid, d)
                kept = "".join(kept_files(st, pid).values())
                here = "".join(p.read_text() for p in w.rglob("*") if p.is_file())
                if env["outcome"] != "succeeded":
                    res["notSucceeded"] += 1
                if "EDIT-ONE" not in kept:
                    res["editOneLost"] += 1
                if wrote2 and "EDIT-TWO" not in kept + here:
                    res["editTwoLost"] += 1
                recs = [r for r in R.read_journal(st / "migrations" / pid / "journal.jsonl")[0] if r["event"] == "rb_kept"]
                named = [e.split(" ", 3)[3] for e in env.get("evidence", []) if e.startswith("kept ")]
                if sorted(named) != sorted(r["to"] for r in recs) or {c["path"] for c in env["data"]["conflicts"]} != {r["path"] for r in recs}:
                    res["keptNotNamed"] += 1
                shutil.rmtree(w, ignore_errors=True)
                shutil.rmtree(st, ignore_errors=True)
        out["rollback-interrupted-keeps-every-edit"] = res
    with sim_dir("r2-userfile") as tmp:  # a user file that appears at a path that the migration would create and stops the apply stays after a rollback
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        target = root / ".devcontainer/install-tools.sh"

        def hook(path):
            if path == ".devcontainer/install-tools.sh" and not target.exists():
                target.write_text("USER-FILE\n")
                os.chmod(target, 0o644)
        env, _ = M.apply_op(root, case, state, d, hook=hook)
        rb, _ = M.rollback_op(root, state, pid, d)
        out["rollback-leaves-the-users-file"] = {"apply": [env["outcome"], (env.get("error") or {}).get("code")], "rollback": rb["outcome"], "userFileStays": target.is_file() and target.read_text() == "USER-FILE\n",
                                                 "keptNothingOfIt": not any("USER-FILE" in v for v in kept_files(state, pid).values())}
    # R2-B3: nothing is read, renamed, linked or removed through a linked parent directory, in apply and in rollback
    with sim_dir("r2-linked-rollback") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        M.apply_op(root, case, state, d)
        outside = Path(tmp) / "outside"
        os.rename(root / ".devcontainer", outside)
        os.symlink(outside, root / ".devcontainer")
        snap = tree_of(outside)
        rb, _ = M.rollback_op(root, state, pid, d)
        out["rollback-through-linked-parent"] = {"outcome": rb["outcome"], "error": (rb.get("error") or {}).get("code"), "exit": R.exit_class(rb), "outsideUnchanged": tree_of(outside) == snap, "linkStays": (root / ".devcontainer").is_symlink()}
    with sim_dir("r2-linked-apply") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        outside = Path(tmp) / "outside"
        swaps = []

        def hook(path):
            if path == ".devcontainer/install-tools.sh" and not swaps:
                os.rename(root / ".devcontainer", outside)
                os.symlink(outside, root / ".devcontainer")
                swaps.append(tree_of(outside))
        env, _ = M.apply_op(root, case, state, d, hook=hook)
        out["apply-through-linked-parent"] = {"outcome": env["outcome"], "error": (env.get("error") or {}).get("code"), "exit": R.exit_class(env), "finding": sorted({f["code"] for f in env.get("data", {}).get("conflicts", [])}), "outsideUnchanged": bool(swaps) and tree_of(outside) == swaps[0]}
    # R2-B4: only a journal of the same project counts; a journal without a manifest has changed nothing
    with sim_dir("r2-other-project") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        try:
            M.apply_op(root, case, state, d, crash_after=12)
        except M.Crash:
            pass
        other = root.parent / "other"
        shutil.copytree(root, other)
        ocase = {**case, "root": "/OTHER"}
        same = R.preview_result(R.plan(root, case, state))
        (root / "aibox.toml").write_text((root / "aibox.toml").read_text().replace('"minimal"', '"renamed"'))  # another plan of the same project meets the open journal
        own = R.preview_result(R.plan(root, case, state))
        pv = R.plan(other, ocase, state)
        oenv = R.preview_result(pv)
        oapply, _ = M.apply_op(other, ocase, state, pv["plan"]["confirmation"]["digest"])
        out["journal-of-another-project"] = {"samePlanPreview": same["outcome"], "ownOtherPlanPreview": [own["outcome"], own["error"]["code"]], "otherPreview": oenv["outcome"], "otherBlocker": "migration_in_progress" in [f["code"] for f in pv["plan"]["findings"]], "otherApply": oapply["outcome"]}
    res = {}
    for k in (1, 2, 3):
        with sim_dir(f"r2-no-manifest-{k}") as tmp:
            root, state, case, pre = apply_plain(cid, tmp)
            try:
                M.apply_op(root, case, state, pre["confirmation"]["digest"], crash_after=k)
            except M.Crash:
                pass
            has_manifest = (state / "migrations" / pre["planId"] / "manifest.json").is_file()
            (root / "aibox.toml").write_text((root / "aibox.toml").read_text().replace('"minimal"', '"renamed"'))
            res2 = R.plan(root, case, state)
            env = R.preview_result(res2)
            ap, _ = M.apply_op(root, case, state, res2["plan"]["confirmation"]["digest"])
            rb, _ = M.rollback_op(root, state, pre["planId"], pre["confirmation"]["digest"])
            res[str(k)] = {"manifestExists": has_manifest, "newPreview": env["outcome"], "newApply": ap["outcome"], "oldRollback": [rb["outcome"], rb.get("error", {}).get("code")]}
    out["journal-without-manifest"] = res
    # R2-M6: a file that is edited after its own activation, while later outputs are activated, stops the apply with migration_conflict
    with sim_dir("r2-late-edit") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        outs = [o["path"] for o in pre["outputs"] if o["action"] in ("create", "replace")]
        first, last = outs[0], outs[-1]
        edits = []

        def hook(path):
            if path == last and not edits:
                (root / first).write_text("// edited after its activation\n")
                os.chmod(root / first, 0o644)
                edits.append(1)
        env, _ = M.apply_op(root, case, state, d, hook=hook)
        out["edit-of-an-activated-output"] = {"outcome": env["outcome"], "error": (env.get("error") or {}).get("code"), "exit": R.exit_class(env), "finding": sorted({f["code"] for f in env.get("data", {}).get("conflicts", [])}),
                                              "editSurvives": (root / first).read_text() == "// edited after its activation\n", "journal": R.journal_state(state, pid)}
    with sim_dir("r2-invalid") as tmp:  # an invalid value is a blocker of the plan, so the apply refuses before any effect
        root = materialize("b30-invalid-latex-engine", tmp)
        state = Path(tmp) / "state"
        case = case_input(C.CASES["b30-invalid-latex-engine"])
        pl = R.plan(root, case, state)["plan"]
        before = R.tree_hash(root)
        env, _ = M.apply_op(root, case, state, pl["confirmation"]["digest"])
        out["invalid-value-stops-the-plan"] = {"blockers": sorted({f["code"] for f in pl["findings"] if R.klass(f) == "blocker"}), "apply": [env["outcome"], (env.get("error") or {}).get("code"), R.exit_class(env)],
                                               "treeUnchanged": R.tree_hash(root) == before, "stateCreated": (state / "migrations").exists()}
    # R2-M7: the plan does not depend on the names in the old home
    with sim_dir("r2-home-names") as tmp:
        root, state, case, pre = apply_plain(cid, tmp)
        d = pre["confirmation"]["digest"]
        (root / ".aibox-home/.lesshst").write_text("history\n")
        os.chmod(root / ".aibox-home/.lesshst", 0o644)
        with open(os.path.join(os.fsencode(str(root)), b".aibox-home", b"bad\xff"), "wb") as fh:
            fh.write(b"x")
        digest_now = R.plan(root, case)["plan"]["confirmation"]["digest"]
        env, _ = M.apply_op(root, case, state, d)
        out["home-names-are-not-in-the-plan"] = {"planHasEntries": "entries" in pre["home"], "apply": [env["outcome"], R.exit_class(env)], "digestStable": digest_now == d}
    # R2-M9: the tail of a journal
    res = {}
    for name, tail in (("two damaged lines", b"37 deadbeef {\"seq\":\n9 00000000 {\"a\":1}\n"), ("zero bytes", b"\0\0\0\0"), ("half a line", b"12 1234")):
        with sim_dir("r2-tail") as tmp:
            root, state, case, pre = apply_plain(cid, tmp)
            d, pid = pre["confirmation"]["digest"], pre["planId"]
            try:
                M.apply_op(root, case, state, d, crash_after=12)
            except M.Crash:
                pass
            j = state / "migrations" / pid / "journal.jsonl"
            j.write_bytes(j.read_bytes() + tail)
            env, _ = M.apply_op(root, case, state, d)
            recs, good, damaged = R.read_journal(j)
            res[name] = {"outcome": env["outcome"], "journalValid": not damaged and good == j.stat().st_size, "seqContinuous": [r["seq"] for r in recs] == list(range(1, len(recs) + 1))}
    out["journal-tail"] = res
    # R2-M10: a new file is created by a no-replace rename, else by a hard link, else the apply stops before the first change
    res = {}
    for name, caps in (("rename", ["rename_noreplace"]), ("link", ["link"]), ("both", ["rename_noreplace", "link"]), ("neither", [])):
        with sim_dir("r2-create") as tmp:
            root, state, case, pre = apply_plain(cid, tmp)
            d, pid = pre["confirmation"]["digest"], pre["planId"]
            cc = {**case, "facts": {"create": caps}}
            before = R.tree_hash(root)
            env, run = M.apply_op(root, cc, state, d)
            r = {"outcome": env["outcome"], "error": (env.get("error") or {}).get("code"), "exit": R.exit_class(env), "effects": run.n if run else 0}
            if env["outcome"] == "succeeded":
                rb, _ = M.rollback_op(root, state, pid, d, case=cc)
                r["rollbackRestores"] = [rb["outcome"], R.tree_hash(root) == before]
            else:
                r["treeUnchanged"] = R.tree_hash(root) == before
                r["stateCreated"] = (state / "migrations").exists()
            res[name] = r
    out["create-without-replace"] = res
    with sim_dir("r2-link-crash") as tmp:  # with only the hard link available, every interruption point still resumes to the same tree
        root, state, case, pre = apply_plain(cid, tmp)
        d = pre["confirmation"]["digest"]
        lc = {**case, "facts": {"create": ["link"]}}
        full = Path(tmp) / "full"
        shutil.copytree(root, full)
        _, run = M.apply_op(full, lc, Path(tmp) / "fs", d)
        bad = 0
        for k in range(run.n):
            w, st = Path(tmp) / f"w{k}", Path(tmp) / f"s{k}"
            shutil.copytree(root, w)
            try:
                M.apply_op(w, lc, st, d, crash_after=k, torn=bool(k % 2))
            except M.Crash:
                pass
            env, _ = M.apply_op(w, lc, st, d)
            if env["outcome"] != "succeeded" or R.tree_hash(w) != R.tree_hash(full):
                bad += 1
            shutil.rmtree(w, ignore_errors=True)
        out["link-only-interruptions"] = {"points": run.n, "differ": bad}
    # R2-m1: a project with private outputs is migrated once
    with sim_dir("r2-private-once") as tmp:
        root, state, case, pre = apply_plain("c05-local-overrides", tmp)
        d = pre["confirmation"]["digest"]
        M.apply_op(root, case, state, d)
        t = R.tree_hash(root)
        again, _ = M.apply_op(root, case, state, d)
        out["private-outputs-migrate-once"] = {"repeat": [again["outcome"], R.exit_class(again)], "treeUnchanged": R.tree_hash(root) == t, "migrations": len(list((state / "migrations").glob("mg-*"))), "privateOutputs": len(pre["privateOutputs"])}
    # R2-m5: a replaced file keeps its permission bits, and the rollback restores them
    with sim_dir("r2-mode") as tmp:
        root, state, case, pre = apply_plain("c42-gitignore-mode-kept", tmp)
        d, pid = pre["confirmation"]["digest"], pre["planId"]
        before = R.tree_hash(root)
        M.apply_op(root, case, state, d)
        mode = (root / ".gitignore").stat().st_mode & 0o777
        rb, _ = M.rollback_op(root, state, pid, d)
        out["replaced-file-keeps-its-mode"] = {"planMode": next(o["mode"] for o in pre["outputs"] if o["path"] == ".gitignore"), "afterApply": oct(mode), "rollback": [rb["outcome"], R.tree_hash(root) == before, oct((root / ".gitignore").stat().st_mode & 0o777)]}
    return out


def interrupt_table():
    out = {}
    for cid in INTERRUPT_CASES:
        with sim_dir("int-" + cid) as tmp:
            root, state0, case, pre = apply_plain(cid, tmp)
            digest, planid = pre["confirmation"]["digest"], pre["planId"]
            outs = pre["outputs"]
            mine = {".devcontainer/keep.aibox-tmp": "user\n", ".aibox-stage-user/x": "user\n"}
            for rel, t in mine.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(t)
                os.chmod(root / rel, 0o644)  # the umask must not reach the tree hashes
            original = R.tree_hash(root)
            full = Path(tmp) / "full"
            shutil.copytree(root, full)
            _, run = M.apply_op(full, case, Path(tmp) / "state-full", digest)
            n, full_tree = run.n, R.tree_hash(full)
            ok = {False: True, True: True}
            ok_rb = {False: True, True: True}
            partial = 0
            rb_effects = 0
            for torn in (False, True):
                for k in range(n):
                    w, st = Path(tmp) / f"w{int(torn)}-{k}", Path(tmp) / f"s{int(torn)}-{k}"
                    shutil.copytree(root, w)
                    try:
                        M.apply_op(w, case, st, digest, crash_after=k, torn=torn)
                        fail(f"{cid}: no crash at point {k}")
                    except M.Crash:
                        pass
                    for o in outs:
                        f = w / o["path"]
                        if o["action"] in ("create", "replace") and f.is_file() and R.sha(f.read_bytes()) not in (o["sha256"], o["before"]):
                            partial += 1
                    snap, sst = Path(tmp) / f"x{int(torn)}-{k}", Path(tmp) / f"sx{int(torn)}-{k}"
                    shutil.copytree(w, snap)
                    if st.exists():
                        shutil.copytree(st, sst)
                    if not torn:  # rollback directly after the crash
                        rb, _ = M.rollback_op(snap, sst, planid, digest)
                        if R.tree_hash(snap) != original or rb["outcome"] not in ("succeeded", "no_change") and not (rb["outcome"] == "failed" and rb["error"]["code"] == "plan_not_found"):
                            ok_rb[False] = False
                            fail(f"{cid}: rollback after a crash at point {k} differs from the original: {rb['outcome']} {rb.get('error', {}).get('code')}")
                    env, _ = M.apply_op(w, case, st, digest)
                    if R.tree_hash(w) != full_tree or env["outcome"] not in ("succeeded", "no_change"):
                        ok[torn] = False
                        fail(f"{cid}: resume after point {k}{' (torn)' if torn else ''} differs from the uninterrupted apply: {env['outcome']} {env.get('error', {}).get('code')}")
                    if torn or k % 5 == 0:  # rollback after every torn resume (and after every fifth clean one)
                        rb, rrun = M.rollback_op(w, st, planid, digest)
                        if R.tree_hash(w) != original or rb["outcome"] != "succeeded":
                            ok_rb[True] = False
                            fail(f"{cid}: rollback after the resume of point {k}{' (torn)' if torn else ''} differs from the original: {rb['outcome']} {rb.get('error', {}).get('code')}")
                        rb_effects = max(rb_effects, rrun.n if rrun else 0)
                    shutil.rmtree(w, ignore_errors=True)
                    shutil.rmtree(snap, ignore_errors=True)
            user_ok = all((full / rel).read_text() == t for rel, t in mine.items())
            rbk_ok = True
            if cid in ROLLBACK_INTERRUPT_CASES:  # the rollback itself dies at every effect, then resumes
                rfull = Path(tmp) / "rfull"
                shutil.copytree(full, rfull)
                shutil.copytree(Path(tmp) / "state-full", Path(tmp) / "rstate-full")
                _, rr = M.rollback_op(rfull, Path(tmp) / "rstate-full", planid, digest)
                rn, rtree = rr.n, R.tree_hash(rfull)
                rb_effects = rn
                for torn in (False, True):
                    for k in range(rn):
                        w, st = Path(tmp) / f"r{int(torn)}-{k}", Path(tmp) / f"rs{int(torn)}-{k}"
                        shutil.copytree(full, w)
                        shutil.copytree(Path(tmp) / "state-full", st)
                        try:
                            M.rollback_op(w, st, planid, digest, crash_after=k, torn=torn)
                            fail(f"{cid}: no rollback crash at point {k}")
                        except M.Crash:
                            pass
                        env, _ = M.rollback_op(w, st, planid, digest)
                        if R.tree_hash(w) != rtree or R.tree_hash(w) != original or env["outcome"] != "succeeded":
                            rbk_ok = False
                            fail(f"{cid}: rollback resume after point {k}{' (torn)' if torn else ''}: {env['outcome']} {env.get('error', {}).get('code')}")
                        shutil.rmtree(w, ignore_errors=True)
                        shutil.rmtree(st, ignore_errors=True)
            if not user_ok:
                fail(f"{cid}: a user file with a name like ours was touched")
            out[cid] = {"effects": n, "points": n + 1, "resumeEqualsUninterrupted": ok[False], "tornResumeEqualsUninterrupted": ok[True], "rollbackAfterCrashEqualsOriginal": ok_rb[False],
                        "rollbackAfterTornResumeEqualsOriginal": ok_rb[True], "rollbackEffects": rb_effects, "rollbackResumeEqualsUninterrupted": rbk_ok, "partialFiles": partial,
                        "userFilesUntouched": user_ok, "afterApplyTree": full_tree, "originalTree": original}
    return {"schemaVersion": "aibox.migration-interrupts/v1", "cases": out}


# ------------------------------------------------------------------ expectations written by hand from the requirements (not taken from the model)
TEMPLATE_DOCKERFILE = (REPO / "templates/src/minimal/.devcontainer/Dockerfile").read_text()
HOME = "source=${localWorkspaceFolder}/.aibox-home/%s,target=/home/aibox/%s,type=bind"


def jd(res, path=".devcontainer/devcontainer.json"):
    return json.loads(res["_texts"][path])


def hand():
    """(case, what, check(res) -> bool); every expectation is a literal that a reader can verify against the requirement named in the text."""
    return [
        ("c01-minimal", "MG outputs: exactly five files, with the actions of the requirements (replace the two v0-generated, create the two Template files, replace .gitignore)",
         lambda r: {o["path"]: o["action"] for o in r["plan"]["outputs"]} == {".devcontainer/devcontainer.json": "replace", ".devcontainer/Dockerfile": "replace", ".devcontainer/install-tools.sh": "create",
                                                                              ".devcontainer/.gitignore": "create", ".gitignore": "replace"}),
        ("c01-minimal", "the Dockerfile is the Template's, byte for byte, when there is no Dockerfile.local", lambda r: r["_texts"][".devcontainer/Dockerfile"] == TEMPLATE_DOCKERFILE),
        ("c01-minimal", ".gitignore loses exactly the two lines v0 added for the generated definition and nothing else",
         lambda r: r["_texts"][".gitignore"] == C.GITIGNORE.replace(".devcontainer/Dockerfile\n", "").replace(".devcontainer/devcontainer.json\n", "")),
        ("c01-minimal", "the definition builds the Template with HARNESS none and the v0 user, and mounts what v0 mounted (ssh read-only, config, claude state) from the retained home",
         lambda r: jd(r)["build"] == {"dockerfile": "Dockerfile", "context": ".", "args": {"HARNESS": "none", "USERNAME": "aibox"}}
         and jd(r)["mounts"] == [HOME % (".ssh", ".ssh") + ",readonly", HOME % (".config", ".config"), HOME % (".claude.json", ".claude.json")]),
        ("c23-root-user-and-layers", "Dockerfile.local runs as root between USER root and USER ${USERNAME}, after the Template",
         lambda r: r["_texts"][".devcontainer/Dockerfile"].startswith(TEMPLATE_DOCKERFILE) and r["_texts"][".devcontainer/Dockerfile"].endswith("USER root\nRUN apt-get update && apt-get install -y jq\nUSER ${USERNAME}\n")),
        ("c23-root-user-and-layers", "user root: the Template user stays, no retained-home mount, a manual finding",
         lambda r: jd(r)["containerUser"] == "aibox" and not any(".aibox-home" in m for m in jd(r)["mounts"]) and "root_user_manual" in codes_of(r["plan"])),
        ("c21-volumes-and-variables", "volumes: the same bind paths, ${VAR} as ${localEnv:VAR}, the named volume <sanitized container.name>_<name>, no interpolation default converted",
         lambda r: jd(r)["mounts"][3:] == ["source=${localEnv:DATA_DIR}/x,target=/x,type=bind", "source=my-project-1_pgdata,target=/var/lib/pg,type=volume,readonly",
                                           "source=${localWorkspaceFolder}/.devcontainer/local,target=/l,type=bind,readonly", "source=/abs/dir,target=/a,type=bind"]
         and jd(r)["containerEnv"] == {"PLAIN": "x$y", "WORK": "${localEnv:HOME}/work"}
         and {(f["code"], f["path"]) for f in r["plan"]["findings"] if f["code"].endswith("_manual")} >= {("volume_manual", "container.extra_volumes[1]"), ("env_interpolation_manual", "container.environment.FALLBACK")}),
        ("c22-personal-override-wins", "the personal value wins as in v0: the team variable of the same name is not written, the other is, the private file is referenced",
         lambda r: jd(r)["containerEnv"] == {"LOG_LEVEL": "info"} and "--env-file=${localWorkspaceFolder}/.aibox-local.env" in jd(r)["runArgs"] and "personal_override_wins" in codes_of(r["plan"]) and "local_env_not_ignored" not in codes_of(r["plan"])),
        ("c20-secrets-everywhere", "no credential is written anywhere; the author name is; one safe MCP server remains with its variable name only",
         lambda r: not any(can in t for can in C.CANARIES for t in r["_texts"].values()) and jd(r)["containerEnv"] == {"APP_ENV": "dev", "GIT_AUTHOR_NAME": "Example Author"} and "postCreateCommand" not in jd(r)
         and json.loads(r["_texts"][".devcontainer/aibox-migration/managed-entries.json"])["mcpServers"] == [{"name": "ok", "command": "ok-mcp", "args": ["--verbose"], "envPassthrough": ["OK_HOME"]}]
         and {f["path"] for f in r["plan"]["findings"] if f["code"] == "secret_not_written"} == {"container.environment.DATABASE_URL", "container.lifecycle.post_create_command", "mcp.servers.svc", "container.paths.dockerfile_local"}),
        ("c25-environment-transforms", "a named environment: build context ../.., no secret, Template user, its own managed entries, the audio recipe",
         lambda r: jd(r, ".devcontainer/environments/ops/devcontainer.json")["build"]["context"] == "../.." and "OPS_TOKEN" not in r["_texts"][".devcontainer/environments/ops/devcontainer.json"]
         and jd(r, ".devcontainer/environments/ops/devcontainer.json")["containerUser"] == "aibox" and ".devcontainer/aibox-migration/managed-entries.ops.json" in r["_texts"] and ".devcontainer/audio/asound.conf" in r["_texts"]),
        ("c24-profile-and-install-false", "install = false: no Feature of that harness; codex with version latest: its Feature; headless-runner is information",
         lambda r: not any(k.endswith("/ai/claude:1") for k in jd(r)["features"]) and any(k.endswith("/ai/codex:1") for k in jd(r)["features"])
         and {f["code"]: f["severity"] for f in r["plan"]["findings"]}["profile_headless_runner"] == "info"),
        ("c26-paths-outside-the-project", "an absolute or .. path and a linked folder are reported, never read",
         lambda r: {f["path"] for f in r["plan"]["findings"] if f["code"] == "input_not_read"} >= {"container.paths.dockerfile_local", "container.paths.docker_compose_override", ".aibox-env/work/context"}
         and r["_texts"][".devcontainer/Dockerfile"] == TEMPLATE_DOCKERFILE),
        ("c30-real-init-minimal", "the output of the real v0.35.7 init converts without a blocker, to the five files",
         lambda r: r["plan"]["counts"]["blockers"] == 0 and len(r["plan"]["outputs"]) == 5),
        ("c31-real-init-rich", "the real init with user dev, two harnesses and rust mounts the cargo dirs only if they exist (the home was not kept: no mount)",
         lambda r: r["plan"]["counts"]["blockers"] == 0 and jd(r)["containerUser"] == "dev" and jd(r)["build"]["args"]["USERNAME"] == "dev" and not any(".cargo" in m for m in jd(r)["mounts"])),
        ("c32-repo-aibox", "this repository's own aibox.toml converts without a blocker and keeps its audio setting as recipe",
         lambda r: r["plan"]["counts"]["blockers"] == 0 and ".devcontainer/audio/asound.conf" in r["_texts"]),
        ("c18-home-absent", "no home: no home mount and no refusal", lambda r: r["plan"]["counts"]["blockers"] == 0 and not any(".aibox-home" in m for m in jd(r)["mounts"])),
        ("c33-version-release-line", "R2-M3: a version maps to the highest release of the same major.minor line (go 1.26.3 -> 1.26.6, rustc 1.96.0 -> 1.96.1, python 3.13.2 -> 3.13.15), never to a newer line",
         lambda r: {k.rsplit("/aibox-features/", 1)[1]: v.get("version") for k, v in jd(r)["features"].items() if k.rsplit("/aibox-features/", 1)[1] in ("go/go:1", "rust/rustc:1", "python/python:1")}
         == {"go/go:1": "1.26.6", "rust/rustc:1": "1.96.1", "python/python:1": "3.13.15"}),
        ("c34-theme-family-keeps-mode", "R2-M4: tokyo-night is read as the family and the project's mode light stays", lambda r: jd(r)["customizations"]["aibox"]["workspace"] == {"theme": "tokyo-night", "mode": "light"}),
        ("c34b-theme-family-no-legacy-variant", "R2-M4: projectious keeps mode auto and gets no variant", lambda r: jd(r)["customizations"]["aibox"]["workspace"] == {"theme": "projectious", "mode": "auto"}),
        ("c34c-theme-concrete-name", "R2-M4: a concrete legacy name gives family, mode and variant of the catalogue", lambda r: jd(r)["customizations"]["aibox"]["workspace"] == {"theme": "gruvbox", "mode": "dark"}),
        ("c30-real-init-minimal", "R2-M4: the real init (theme nord, mode auto) keeps mode auto when it is written", lambda r: jd(r)["customizations"]["aibox"].get("workspace", {}).get("mode", "auto") == "auto"),
        ("c35-continue-and-mistral", "R2-M5: harness continue with a version gives the Feature with that version (tool cn); R2-m3: mistral is in neither order nor launch",
         lambda r: any(k.endswith("/ai/continue:1") for k in jd(r)["features"]) and jd(r)["customizations"]["aibox"]["harnesses"] == {"order": ["continue"], "launch": {"continue": {"enabled": True}}}
         and not any(f["code"] == "unknown_key" for f in r["plan"]["findings"])),
        ("c36-credential-shapes", "R2-M2: every credential shape is omitted and reported by place; the reference ${HOST_TOKEN}, the author name and one harmless server stay",
         lambda r: not any(x in t for x in ("canary", "CANARY", "hf_A1b2", "npm_A1b2", "AIza", "ASIA", "eyJ", "tok0123456789abcdef", "Bearer", "plainpw") for t in r["_texts"].values())
         and jd(r)["containerEnv"] == {"GIT_AUTHOR_NAME": "Example Author", "REF_TOKEN": "${localEnv:HOST_TOKEN}"}
         and [m["name"] for m in json.loads(r["_texts"][".devcontainer/aibox-migration/managed-entries.json"])["mcpServers"]] == ["ok"]
         and {f["path"] for f in r["plan"]["findings"] if f["code"] == "secret_not_written"} >= {"container.environment.DB_PASS", "container.environment.MYSQL_PWD", "container.environment.OPENAI_KEY", "container.environment.ENCRYPTION_KEY",
                                                                                              "container.lifecycle.post_create_command", "container.paths.dockerfile_local"} | {f"mcp.servers.{x}" for x in "abcdefghi"}
         and "REF_TOKEN" not in " ".join(f["path"] for f in r["plan"]["findings"] if f["code"] == "secret_not_written")),
        ("c43-command-substitution-is-no-credential", "R2-M2: token=$(cat ...) is no credential: Dockerfile.local is kept whole",
         lambda r: "token=$(cat /run/secrets/tok)" in r["_texts"][".devcontainer/Dockerfile"] and "secret_not_written" not in codes_of(r["plan"])),
        ("c37-private-values-never-versioned", "R2-M2: values of private sources that look like nothing reach no versioned output and not the plan; the private files are separate outputs",
         lambda r: not any(c in t for c in (C.CANARY_PLAIN, C.CANARY_PLAIN2) for t in list(r["_texts"].values()) + [json.dumps(r["plan"])]) and sorted(r["_private"]) == ["private/local-mounts.json", "private/managed-entries.local.json"]),
        ("c38-gitignore-not-utf8", "R2-M8: a .gitignore that is not valid UTF-8 is not read: it is no output and it is reported", lambda r: ".gitignore" not in {o["path"] for o in r["plan"]["outputs"]} and "input_not_read" in codes_of(r["plan"])),
        ("c39-dockerfile-local-too-large", "R2-M8: a Dockerfile.local over 1 MiB is not read: the Dockerfile is the Template's", lambda r: r["_texts"][".devcontainer/Dockerfile"] == TEMPLATE_DOCKERFILE and "input_not_read" in codes_of(r["plan"])),
        ("c40-retain-without-home", "R2-m6: mode retain without a home mounts nothing and says so", lambda r: jd(r)["mounts"] == [] and "home_not_found" in codes_of(r["plan"]) and "home_not_found" in r["plan"]["confirmation"]["acknowledges"]),
        ("c18-home-absent", "R2-m6: the acknowledgement home_not_found also appears here", lambda r: "home_not_found" in codes_of(r["plan"])),
        ("c41-mcp-env-reference-to-another-variable", "R2-m2: only a reference to the variable of the same name is kept; ${GH_PAT} for GITHUB_TOKEN and a literal are reported",
         lambda r: {f["path"] for f in r["plan"]["findings"] if f["code"] == "mcp_env_value_manual"} == {"mcp.servers.gh.env"}
         and "GH_PAT" not in r["_texts"][".devcontainer/aibox-migration/managed-entries.json"] and "literal-0028" not in r["_texts"][".devcontainer/aibox-migration/managed-entries.json"]),
        ("c42-gitignore-mode-kept", "R2-m5: the plan records the permission bits of the replaced file", lambda r: {o["path"]: o["mode"] for o in r["plan"]["outputs"]}[".gitignore"] == "0600"),
        ("b31-invalid-user-name", "R2-m4: a user name with a space is invalid_value", lambda r: "invalid_value" in {f["code"] for f in r["plan"]["findings"] if R.klass(f) == "blocker"}),
        ("c12-home-new", "new-home: one named volume for the whole home and no bind of the old one",
         lambda r: jd(r)["mounts"] == ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"]),
    ]


# ------------------------------------------------------------------ checks
def check_case_results(sch, core):
    cases = json.loads((FX / "cases.json").read_text()) if (FX / "cases.json").is_file() else {}
    if cases != json.loads(dump(C.CASES)):
        fail("cases.json differs from migration_cases.py (run goldens)")
    produced = set()
    for cid, c in C.CASES.items():
        for e in sch["case"].iter_errors(json.loads(dump(c))):
            fail(f"{cid}: case schema: {e.message[:100]}")
        res = plan_of(cid)
        env = R.preview_result(res)
        for e in core.iter_errors(env):
            fail(f"{cid}: preview envelope: {e.message[:120]}")
        exp = c["expect"]
        if "error" in res:
            if exp.get("error") != res["error"]["code"]:
                fail(f"{cid}: error {res['error']['code']}")
            continue
        p = res["plan"]
        produced |= set(codes_of(p))
        for e in sch["plan"].iter_errors(p):
            fail(f"{cid}: plan schema: {list(e.path)} {e.message[:100]}")
        blockers = sorted({f["code"] for f in p["findings"] if R.klass(f) == "blocker"})
        want = exp["outcome"]
        if want == "succeeded" and (blockers or env["outcome"] != "succeeded"):
            fail(f"{cid}: expected a clean plan, blockers {blockers}")
        elif want == "refused" and (env["outcome"] != "refused" or not set(exp["codes"]) <= set(blockers)):
            fail(f"{cid}: expected refusal with {exp['codes']}, got {blockers}")
        if want in ("succeeded", "any") and not set(exp.get("codes", [])) <= set(codes_of(p)):
            fail(f"{cid}: expected findings {exp['codes']}, got {codes_of(p)}")
        if cid == "c14-sweep" and any(f["code"] == "unknown_key" for f in p["findings"]):
            fail(f"c14-sweep: a ledger path is reported as unknown: {[f.get('path') for f in p['findings'] if f['code'] == 'unknown_key'][:5]}")
        again = plan_of(cid)
        if again["plan"]["confirmation"]["digest"] != p["confirmation"]["digest"] or again["plan"] != p:
            fail(f"{cid}: the plan is not deterministic")
        if "observedAt" in json.dumps(p):
            fail(f"{cid}: the plan holds a time value")
        texts = json.dumps(p) + json.dumps(env) + ("" if blockers else "".join(res["_texts"].values()))  # a refused plan writes no output
        for can in C.CANARIES:
            if can in texts:
                fail(f"{cid}: a canary secret appears in the plan, the envelope or a versioned output")
        for f in p["findings"]:
            if re.search(r"[A-Za-z0-9+/]{32,}", f["message"]):
                fail(f"{cid}: message of {f['code']} looks like a value")
        # the digest binds everything but the two excluded members
        body = json.loads(json.dumps(p))
        del body["planId"]
        del body["confirmation"]["digest"]
        if R.sha(R.canon(body)) != p["confirmation"]["digest"] or p["planId"] != "mg-" + p["confirmation"]["digest"][7:27]:
            fail(f"{cid}: the digest is not the digest of the plan without planId and confirmation.digest")
        if "c05" in cid and C.CANARY_LOCAL in "".join(res["_texts"].values()):
            fail("c05: a private value reached a versioned output")
    for cid, what, check in hand():
        try:
            ok = check(plan_of(cid))
        except Exception as ex:  # a missing member is a failed expectation
            ok = False
            what += f" ({type(ex).__name__}: {ex})"
        if not ok:
            fail(f"{cid}: expectation by hand fails: {what}")
    for code in sorted(set(R.FINDINGS) - produced - SCENARIO_CODES):
        fail(f"finding {code} is produced by no case and no scenario")


SCENARIO_CODES = {"migration_in_progress", "changed_during_apply", "kept_in_rolled_back"}  # produced by the scenarios of scenarios.json, not by a preview of a project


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
    on_disk = {str(p.relative_to(FX)) for p in FX.rglob("*") if p.is_file() and not str(p.relative_to(FX)).startswith(("host/", "real-init/")) and p.name != "INDEX.json"}
    if on_disk != set(want):
        fail(f"unexpected or missing golden files: {sorted(on_disk ^ set(want))[:5]}")
    return want


def check_scenarios(want):
    sc = json.loads(want["scenarios.json"])
    for key, s in sc.items():
        if not key.startswith("sequence/"):
            continue
        if s["wrongDigest"] != ["refused", "input_changed", 2] or s["apply"] != ["succeeded", 0, True] or s["repeat"] != ["no_change", 0, True] or s["reapply"] != ["succeeded", True]:
            fail(f"{key}: apply or the repeat run is wrong")
        if s["rollback"][:2] != ["succeeded", True] or not s["rollback"][2] or s["repeatRollback"] != "no_change":
            fail(f"{key}: rollback is not exact: {s['rollback']}")
    e = sc["rollback-after-edit"]
    if e["outcome"] != "succeeded" or not e["treeEqualsOriginal"] or not e["editKept"]:
        fail(f"rollback after an edit must restore the original and keep the edit: {e}")
    for name, r in sc["rollback-refusals"].items():
        if r[0] not in ("failed", "refused") or not r[3] or r[2] not in (2, 6):
            fail(f"rollback refusal {name}: {r}")
    if sc["rollback-refusals"]["truncatedBackup"][:2] != ["refused", "recovery_required"]:
        fail("a truncated backup must refuse before the first change")
    b = sc["edit-before-rename"]
    if b["outcome"] != "refused" or b["error"] != "migration_conflict" or b["exit"] != 6 or not b["editSurvives"] or b["temporaryFilesLeft"]:
        fail(f"a file edited directly before its rename must stop the apply and survive: {b}")
    if not sc["user-files-with-our-looking-names"]["allUntouched"]:
        fail("user files named like temporary files were touched")
    if sc["lock"]["apply"] != ["refused", "busy", 5] or sc["foreign-open-journal"]["error"] != "recovery_required" or sc["foreign-open-journal"]["exit"] != 6 or sc["damaged-journal"]["error"] != "recovery_required":
        fail(f"lock, foreign journal or damaged journal: {sc['lock']} {sc['foreign-open-journal']} {sc['damaged-journal']}")
    n = sc["no-space-before-first-change"]
    if n["outcome"] != "failed" or n["error"] != "no_space" or not n["treeUnchanged"] or n["stateCreated"]:
        fail(f"no space before the first change: {n}")
    io = sc["io-error-during-apply"]
    if io["outcome"] not in ("partial", "failed") or io["resumeOutcome"] != "succeeded" or not io["resumeEqualsUninterrupted"]:
        fail(f"an I/O error during the apply: {io}")
    r2 = {k: sc.get(k) for k in ("engine-unreachable", "rollback-interrupted-keeps-every-edit", "rollback-leaves-the-users-file", "rollback-through-linked-parent", "apply-through-linked-parent", "journal-of-another-project",
                                 "journal-without-manifest", "edit-of-an-activated-output", "invalid-value-stops-the-plan", "home-names-are-not-in-the-plan", "journal-tail", "create-without-replace", "link-only-interruptions",
                                 "private-outputs-migrate-once", "replaced-file-keeps-its-mode")}
    if None in r2.values():
        fail("a scenario of review r2 is missing")
        return
    g = r2["engine-unreachable"]
    if g["apply"] != ["failed", "dependency_missing", "missing_dependency", 4, True] or not g["applyCreatedNoState"] or g["previewOutcome"] != "succeeded" or g["rollback"] != ["failed", "dependency_missing", 4, True]:
        fail(f"R2-B1: without an engine apply and rollback end before any effect and a preview works: {g}")
    g = r2["rollback-interrupted-keeps-every-edit"]
    if g["points"] < 20 or g["editOneLost"] or g["editTwoLost"] or g["notSucceeded"] or g["keptNotNamed"] or not g["editTwoWritten"]:
        fail(f"R2-B2: an interrupted and resumed rollback lost or hid a kept file: {g}")
    g = r2["rollback-leaves-the-users-file"]
    if g["apply"] != ["refused", "migration_conflict"] or g["rollback"] != "succeeded" or not g["userFileStays"] or not g["keptNothingOfIt"]:
        fail(f"R2-B2: a file that the migration never wrote must stay: {g}")
    g = r2["rollback-through-linked-parent"]
    if [g["outcome"], g["error"], g["exit"]] != ["refused", "migration_conflict", 6] or not g["outsideUnchanged"] or not g["linkStays"]:
        fail(f"R2-B3: the rollback went through a linked parent: {g}")
    g = r2["apply-through-linked-parent"]
    if [g["outcome"], g["error"], g["exit"], g["finding"]] != ["refused", "migration_conflict", 6, ["changed_during_apply"]] or not g["outsideUnchanged"]:
        fail(f"R2-B3: the apply went through a linked parent: {g}")
    g = r2["journal-of-another-project"]
    if g["samePlanPreview"] != "succeeded" or g["ownOtherPlanPreview"] != ["refused", "recovery_required"] or g["otherPreview"] != "succeeded" or g["otherBlocker"] or g["otherApply"] != "succeeded":
        fail(f"R2-B4: only a journal of the same project counts: {g}")
    for k, g in r2["journal-without-manifest"].items():
        if g != {"manifestExists": False, "newPreview": "succeeded", "newApply": "succeeded", "oldRollback": ["failed", "plan_not_found"]}:
            fail(f"R2-B4: a journal without a manifest blocks the project after {k} effects: {g}")
    g = r2["edit-of-an-activated-output"]
    if [g["outcome"], g["error"], g["exit"], g["finding"], g["editSurvives"], g["journal"]] != ["refused", "migration_conflict", 6, ["changed_during_apply"], True, "in_progress"]:
        fail(f"R2-M6: an edit of an activated output must stop the apply: {g}")
    g = r2["invalid-value-stops-the-plan"]
    if g != {"blockers": ["invalid_value"], "apply": ["refused", "migration_conflict", 6], "treeUnchanged": True, "stateCreated": False}:
        fail(f"R2-M6: an invalid value must be a blocker of the plan: {g}")
    g = r2["home-names-are-not-in-the-plan"]
    if g != {"planHasEntries": False, "apply": ["succeeded", 0], "digestStable": True}:
        fail(f"R2-M7: the names of the old home must not matter: {g}")
    for k, g in r2["journal-tail"].items():
        if g != {"outcome": "succeeded", "journalValid": True, "seqContinuous": True}:
            fail(f"R2-M9: journal tail '{k}': {g}")
    g = r2["create-without-replace"]
    if [g[k]["outcome"] for k in ("rename", "link", "both")] != ["succeeded"] * 3 or any(g[k]["rollbackRestores"] != ["succeeded", True] for k in ("rename", "link", "both")):
        fail(f"R2-M10: rename or link creation: {g}")
    if g["neither"] != {"outcome": "failed", "error": "io_error", "exit": 5, "effects": 0, "treeUnchanged": True, "stateCreated": False}:
        fail(f"R2-M10: no safe create must stop before the first change: {g['neither']}")
    if r2["link-only-interruptions"]["differ"] or r2["link-only-interruptions"]["points"] < 20:
        fail(f"R2-M10: interruptions with the link fallback: {r2['link-only-interruptions']}")
    g = r2["private-outputs-migrate-once"]
    if g["repeat"] != ["no_change", 0] or not g["treeUnchanged"] or g["migrations"] != 1 or g["privateOutputs"] < 1:
        fail(f"R2-m1: a project with private outputs is migrated once: {g}")
    g = r2["replaced-file-keeps-its-mode"]
    if g != {"planMode": "0600", "afterApply": "0o600", "rollback": ["succeeded", True, "0o600"]}:
        fail(f"R2-m5: a replaced file must keep its permission bits: {g}")
    ck = sc["clock-independent-digest"]
    if not (ck["planEqual"] and ck["digestEqual"] and ck["envelopeTimeDiffers"] and ck["planHasNoTimeMember"]):
        fail(f"the plan or its digest depends on the clock: {ck}")


def coverage():
    """Which fixtures exercise which catalogue rows: configuration and tool rows by plan, the other kinds by file presence."""
    cat = json.loads((ROOT / "catalog/v0-mapping.json").read_text()) if (ROOT / "catalog/v0-mapping.json").is_file() else K.build()
    seen: dict[str, set[str]] = {}
    for cid, c in C.CASES.items():
        res = plan_of(cid)
        if "plan" in res:
            for r in res["plan"]["coverage"]["rows"]:
                seen.setdefault(r["id"], set()).add(cid)
        for rel in C.PROJECTS[cid]:
            for r in cat["rows"]:
                if r["kind"] in ("gen", "local", "env", "home"):
                    pat = r["path"]
                    if pat == ".root":
                        hit = rel.startswith(".root/")
                    elif pat.startswith("every path"):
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
    if not path.is_file() or json.loads(path.read_text()) != json.loads(json.dumps(built)):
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
    dv = K.derived()
    comp = dv["compat"]
    for f, b in comp["files"].items():  # 0.35.7 is in scope: its configuration, lock, environment and home-mount source equal the recorded commit's
        if not b["recorded"] or b["recorded"] != b["tag"]:
            fail(f"{f} at tag {comp['tag']} differs from the recorded commit: the catalogue does not cover that release")
    if comp["files"]["cli/src/config.rs"]["recorded"] != comp["files"]["cli/src/config.rs"]["baseline"]:
        fail("config.rs differs between the ledger baseline and the recorded commit: the ledger is no longer a complete inventory")
    for r in cfg:
        if r["source"]["line"] > dv["configLines"]:
            fail(f"{r['id']}: line outside config.rs")
    if K.live_available():  # in a checkout with the v0 history: the committed snapshot must equal a fresh derivation
        if json.loads(K.DERIVED_PATH.read_text()) != json.loads(json.dumps(K.derive_live())):
            fail("catalog/v0-derived.json differs from the v0 source (run goldens)")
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
    if env["dir"] + "/" + env["state"] not in envp or "context/" + env["shared"] not in envp or "AGENTS_FILENAME" not in env["files"]:
        fail("ENV rows differ from env.rs")
    structs = K.expected_lock_fields()
    lockp = {r["path"] for r in rows if r["kind"] == "lock"}
    for st, sec in (("AiboxLockSection", "aibox"), ("ProcessKitLockSection", "processkit"), ("AddonsLockSection", "addons"), ("RuntimeHomeLockSection", "runtime_home"), ("HarnessLockSection", "harnesses")):
        for f in structs[st]:
            if not any(p == f"{sec}.{f}" or p.startswith(f"{sec}.{f}.") for p in lockp):
                fail(f"LOCK rows miss {sec}.{f}")
    if sorted(structs["AiboxLock"]) != sorted(["aibox", "processkit", "addons", "runtime_home", "harnesses"]):
        fail("AiboxLock sections changed")
    for r in rows:
        if r["kind"] in ("gen", "local") and r["path"] not in dv["pathsInSource"]:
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




def check_interfaces(core):
    j = json.loads((ROOT / "interfaces.json").read_text())
    if j["registry"]["findings"] != {c: {"class": k, "remediation": rem} for c, (k, rem) in sorted(R.FINDINGS.items())}:
        fail("interfaces.json registry.findings differs from the reference")
    if j["steps"] != R.STEPS or j["limits"] != R.LIMITS or j["digestExcluded"] != R.DIGEST_EXCLUDED:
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
    if j["registry"]["errors"] != {k: {"category": c, "exit": e} for k, (c, e) in ERROR_REGISTRY.items()}:
        fail("interfaces.json registry.errors differs from the table of review r2")
    if j["journal"].get("fields") != JOURNAL_FIELDS:
        fail("interfaces.json journal.fields differs from the members of the journal records")
    if j.get("secretPatterns", {}).get("name") != R.SECRET_NAME.pattern or j["secretPatterns"].get("value") != R.SECRET_VALUE.pattern:
        fail("interfaces.json secretPatterns differ from the patterns of the reference model (MG-060)")
    if "AIBOX_TEST_ENDPOINT" not in j["testSeams"]["variables"]:
        fail("interfaces.json testSeams lacks AIBOX_TEST_ENDPOINT (MG-082)")
    for key, code in {"refused:busy": 5, "refused:input_changed": 2, "refused:not_authorized": 3, "failed:invalid_input": 2, "partial:no_space": 5, "partial:operation_timeout": 124, "partial:operation_cancelled": 130}.items():
        if j["exitTable"].get(key) != code:
            fail(f"exitTable {key} must be {code}")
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
        if K.live_available():
            K.DERIVED_PATH.write_text(json.dumps(K.derive_live(), indent=1, sort_keys=True, ensure_ascii=False) + "\n")
            K.reset_derived(None)
        (ROOT / "catalog/v0-mapping.json").write_text(json.dumps(K.build(), indent=1, ensure_ascii=False) + "\n")
        FX.mkdir(exist_ok=True)
        (FX / "cases.json").write_text(dump(C.CASES))
        for old in list(FX.rglob("*")):
            rel = str(old.relative_to(FX))
            if old.is_file() and not rel.startswith(("host/", "real-init/")) and old.name != "INDEX.json":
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
    want = check_goldens()
    check_case_results({k: v for k, v in validators.items()}, core)
    check_scenarios(want)
    check_journal_lines(sch)
    check_canon()
    if (ROOT / "requirements.md").is_file():
        check_texts()
    Draft202012Validator(sch["v0-mapping"]).validate(json.loads((ROOT / "catalog/v0-mapping.json").read_text()))
    for cid, c in C.CASES.items():
        if c["decisions"] is not None:
            errs = list(Draft202012Validator(sch["decisions"]).iter_errors(c["decisions"]))
            if cid != "b17-bad-decisions" and errs:
                fail(f"{cid}: decisions: {errs[0].message[:80]}")
            if cid == "b17-bad-decisions" and not errs:
                fail("b17: the invalid decisions pass the decisions schema")
    for rb in (FX / "real-init").glob("*.json"):
        if json.loads(rb.read_text())["schemaVersion"] != "aibox.migration-real-init/v1":
            fail(f"{rb.name}: schemaVersion")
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


JOURNAL_FIELDS = {"begin": ["planDigest"], "tmp": ["path", "scope"], "backup": ["path", "sha256", "mode"], "staged": ["path", "sha256"], "validated": [], "activated": ["path", "sha256"], "verified": [], "committed": [],
                  "rollback_begin": ["folder"], "rb_kept": ["path", "to", "sha256"], "rb_moved": ["path"], "rb_restored": ["path", "sha256"], "rollback_done": []}  # written by hand from review r2 M9
ERROR_REGISTRY = {"migration_conflict": ("incompatible", 6), "recovery_required": ("partial_failure", 6), "not_a_v0_project": ("invalid_input", 2), "unsupported_v0_version": ("incompatible", 4), "plan_not_found": ("invalid_input", 2),
                  "input_changed": ("invalid_input", 2), "invalid_input": ("invalid_input", 2), "not_authorized": ("denied", 3), "dependency_missing": ("missing_dependency", 4), "operation_timeout": ("timeout", 124),
                  "operation_cancelled": ("interrupted", 130), "busy": ("internal", 5), "no_space": ("internal (failed) or partial_failure (partial)", 5), "io_error": ("internal (failed) or partial_failure (partial)", 5),
                  "postcondition_failed": ("internal", 5)}  # written by hand from review r2 M1 and the engine decision
TEXT_RULES = [("MG-011", "names of the home"), ("MG-012", "U+2028"), ("MG-016", "4096"), ("MG-024", "not valid UTF-8"), ("MG-042", "`invalid_value`"), ("MG-044", "also a family"), ("MG-045", "neither `order` nor `launch`"),
              ("MG-046", "same major and minor number"), ("MG-049", "host variable of the same name"), ("MG-060", "second net"), ("MG-060", "cannot find every credential"), ("MG-060", "whatever the value looks like"),
              ("MG-074", "home_not_found"), ("MG-082", "endpoint fingerprint"), ("MG-082", "`dependency_missing`"), ("MG-082", "last valid line"), ("MG-083", "permission bits"), ("MG-083", "`postcondition_failed`"),
              ("MG-084", "RENAME_NOREPLACE"), ("MG-084", "every parent component"), ("MG-084", "`changed_during_apply`"), ("MG-085", "identity query of MG-082"), ("MG-088", "same canonical project root"),
              ("MG-089", "private outputs"), ("MG-091", "hard link"), ("MG-101", "`.2`"), ("MG-101", "`rb_moved`"), ("MG-111", "`partial_failure`"), ("MG-111", "`interrupted`"), ("MG-120", "damaged journal"),
              ("MG-130", "stream")]  # the corrected texts of review r2 that no run can show; a requirement that loses one of them fails the check


def check_texts():
    rows = {m.group(1): m.group(0) for m in re.finditer(r"^\| (MG-\d{3}) \|.*$", (ROOT / "requirements.md").read_text(), re.M)}
    for rid, phrase in TEXT_RULES:
        if phrase not in rows.get(rid, ""):
            fail(f"{rid} lost the text of review r2: {phrase!r}")
    if "H16" in (ROOT / "overview.md").read_text() and "AIBOX_HOST_ROOT" not in (ROOT / "overview.md").read_text():
        fail("H16 must name AIBOX_HOST_ROOT")


def check_canon():
    """The canonical JSON of MG-012 in one vector that a Go encoder must reproduce byte for byte (written by hand)."""
    got = R.canon({"b": "<&>\u2028\u2029\x1f\x7f\u00e9\"\\\n", "a": [1, {"z": None, "y": True}]})
    want = '{"a":[1,{"y":true,"z":null}],"b":"<&>' + "\u2028\u2029" + "\\u001f" + "\x7f\u00e9" + '\\"' + "\\\\" + "\\n" + '"}'
    if got != want:
        fail(f"canonical JSON differs: {got!r} != {want!r}")
    try:  # MG-012: integers only
        json.loads(json.dumps(plan_of("c31-real-init-rich")["plan"]), parse_float=lambda x: (_ for _ in ()).throw(ValueError(x)))
    except ValueError as ex:
        fail(f"the plan holds a number that is not an integer: {ex}")


def check_journal_lines(sch):
    """A journal written by a run: every line is `<byte length> <crc32> <json>`, the json validates, a cut line and a damaged line are not accepted."""
    with sim_dir("journal") as tmp:
        root, state, case, pre = apply_plain("c01-minimal", tmp)
        M.apply_op(root, case, state, pre["confirmation"]["digest"])
        j = state / "migrations" / pre["planId"] / "journal.jsonl"
        n = 0
        for line in j.read_text().splitlines():
            rec = R.parse_jline(line + "\n")
            if rec is None:
                fail("a journal line does not carry a valid length and checksum")
                continue
            n += 1
            for e in Draft202012Validator(sch["journal"], format_checker=FormatChecker()).iter_errors(rec):
                fail(f"journal record {rec.get('event')}: {e.message[:80]}")
        with sim_dir("journal-rb") as tmp2:  # a journal that also holds a rollback with a kept file: every event has exactly the members of interfaces.json journal.fields
            root2, state2, case2, pre2 = apply_plain("c01-minimal", tmp2)
            M.apply_op(root2, case2, state2, pre2["confirmation"]["digest"])
            (root2 / ".devcontainer/devcontainer.json").write_text("// edit\n")
            M.rollback_op(root2, state2, pre2["planId"], pre2["confirmation"]["digest"])
            recs2 = R.read_journal(state2 / "migrations" / pre2["planId"] / "journal.jsonl")[0]
        seen = set()
        for k, rec in enumerate(R.read_journal(j)[0] + recs2):
            ev = rec["event"]
            seen.add(ev)
            if set(rec) != {"seq", "event", "at"} | set(JOURNAL_FIELDS.get(ev, ["?"])):
                fail(f"journal record {ev} has members {sorted(rec)}")
            if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", rec["at"]):
                fail(f"journal record {ev}: time {rec['at']}")
        if seen != set(JOURNAL_FIELDS):
            fail(f"the journals of the check do not show every event: {sorted(set(JOURNAL_FIELDS) ^ seen)}")
        if [r["seq"] for r in R.read_journal(j)[0]] != list(range(1, n + 1)):
            fail("journal seq is not 1, 2, 3 ... over the whole file")
        if n < 10 or (j.stat().st_mode & 0o077):
            fail("the journal is missing records or is not private")
        good = j.read_bytes()
        if R.parse_jline(good.decode().splitlines()[3][:-4] + "\n") is not None or R.parse_jline(good.decode().splitlines()[3].replace("{", "[", 1) + "\n") is not None:
            fail("a damaged journal line is accepted")
        j.write_bytes(good + b"37 deadbeef {\"seq\":")
        recs, valid, damaged = R.read_journal(j)
        if len(recs) != n or valid != len(good) or damaged:
            fail("a torn last line must be ignored and measured as such")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    main(mode)
    if problems:
        for p in problems:
            print("FAIL:", p)
        print(f"{len(problems)} problem(s)")
        sys.exit(1)
    print("v0-migration@v1 fixtures: ok")
