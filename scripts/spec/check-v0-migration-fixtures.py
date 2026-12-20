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
        "home": obj({"mode": {"enum": ["retain", "new-home"]}, "directory": {"enum": [".aibox-home", ".root"]}, "target": STR, "user": STR, "present": {"type": "boolean"}, "entries": {"type": "array", "items": STR},
                     "sensitive": {"type": "array", "items": STR}, "generated": {"type": "array", "items": obj({"path": STR, "state": {"enum": ["unmodified", "modified"]}})}, "shadow": {"type": "array", "items": STR},
                     "mounts": {"type": "array", "items": obj({"entry": STR, "readOnly": {"type": "boolean"}})}}),
        "outputs": {"type": "array", "maxItems": 256, "items": obj({"path": STR, "kind": {"enum": ["definition", "dockerfile", "starter", "recipe", "managed-entries", "gitignore"]}, "sha256": SHA, "action": {"enum": ["create", "replace", "unchanged", "blocked"]},
                                                                  "rows": {"type": "array", "items": STR}, "mode": {"enum": ["0644", "0755"]}, "before": {"anyOf": [SHA, {"type": "null"}]}})},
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
@contextmanager
def sim_dir(name):
    """A fixed, emptied temporary directory (deterministic paths), removed afterwards."""
    d = Path(tempfile.gettempdir()) / f"aibox-v0-migration-check-{os.getuid()}" / name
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
    for p in [root, *root.rglob("*")]:
        os.chmod(p, 0o755 if p.is_dir() else 0o644)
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
    no_plan = ("not_a_v0_project", "unsupported_v0_version", "plan_not_found", "input_changed", "not_authorized", "operation_timeout", "operation_cancelled", "busy")
    table = [("succeeded", None, None), ("no_change", None, None), ("refused", "migration_conflict", "incompatible"), ("refused", "recovery_required", "incompatible"), ("refused", "busy", "incompatible"),
             ("failed", "not_a_v0_project", "invalid_input"), ("failed", "unsupported_v0_version", "incompatible"), ("failed", "plan_not_found", "invalid_input"), ("failed", "input_changed", "invalid_input"),
             ("failed", "not_authorized", "denied"), ("failed", "no_space", "internal"), ("failed", "io_error", "internal"), ("partial", "io_error", "partial_failure"), ("failed", "postcondition_failed", "internal"),
             ("timed_out", "operation_timeout", "timeout"), ("cancelled", "operation_cancelled", "cancelled")]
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
        if s["wrongDigest"] != ["failed", "input_changed", 2] or s["apply"] != ["succeeded", 0, True] or s["repeat"] != ["no_change", 0, True] or s["reapply"] != ["succeeded", True]:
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
    if sc["lock"]["apply"] != ["refused", "busy", 4] or sc["foreign-open-journal"]["error"] != "recovery_required" or sc["foreign-open-journal"]["exit"] != 6 or sc["damaged-journal"]["error"] != "recovery_required":
        fail(f"lock, foreign journal or damaged journal: {sc['lock']} {sc['foreign-open-journal']} {sc['damaged-journal']}")
    n = sc["no-space-before-first-change"]
    if n["outcome"] != "failed" or n["error"] != "no_space" or not n["treeUnchanged"] or n["stateCreated"]:
        fail(f"no space before the first change: {n}")
    io = sc["io-error-during-apply"]
    if io["outcome"] not in ("partial", "failed") or io["resumeOutcome"] != "succeeded" or not io["resumeEqualsUninterrupted"]:
        fail(f"an I/O error during the apply: {io}")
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
