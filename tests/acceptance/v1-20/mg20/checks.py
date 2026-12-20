"""Assertions that several journeys share. Each one takes the recorder `t`, records checks with requirement IDs and
returns whether everything held."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import model as M
from . import schema as jschema
from .proj import Box, Out

EXIT_TABLE_KEY = "%s:%s"


def exit_table(t) -> dict:
    return t.c.json("results/exit-classes.json")


def envelope_ok(t, out: Out, op: str, reqs=("MG-110", "MG-111"), strict_data: bool = True) -> bool:
    """The envelope of operation-core@v1 (schema, operation name, request id echo), the closed `data`, and the exit class of
    interfaces.json `exitTable` for outcome:code."""
    ok = t.check(out.env is not None, "%s prints one JSON envelope on stdout" % op, reqs=reqs, result=out)
    if not ok:
        return False
    schema = t.c.foreign_schema("operation-core/v1/schemas/operation-result.schema.json")
    errs = jschema.validate(out.env, schema)
    ok &= t.check(not errs, "the envelope validates against operation-result.schema.json", reqs=reqs, actual=errs[:4], result=out)
    ok &= t.eq(out.env.get("operation"), op, "the envelope names the operation", reqs=reqs)
    key = EXIT_TABLE_KEY % (out.outcome, out.code or "ok")
    table = exit_table(t)
    if key in table:
        ok &= t.eq(out.exit, table[key], "the exit code of %s is the one of the exit table" % key, reqs=reqs, result=out)
    else:
        ok &= t.check(False, "the pair outcome:code %s is in the exit table (no other code, MG-111)" % key, reqs="MG-111", result=out)
    if out.data is not None and strict_data:
        ok &= t.eq(sorted(out.data), ["activated", "conflicts", "manifest", "planId"], "data holds exactly planId, manifest, conflicts and activated", reqs=reqs)
        ok &= t.check(re.fullmatch(r"mg-[0-9a-f]{20}", str(out.planid or "")) is not None, "planId is mg- and 20 hexadecimal characters", reqs="MG-012", actual=out.planid)
    if out.data is not None and out.digest:
        ok &= t.check(out.planid == M.plan_id_of(out.digest), "planId is mg- + the first 20 hex of the plan digest (inputDigest)", reqs="MG-012", expected=M.plan_id_of(out.digest), actual=out.planid)
    return bool(ok)


def case_summary(t, cid: str) -> dict:
    return t.c.json("results/summary.json")[cid]


def preview_matches_case(t, cid: str, out: Out, reqs=()) -> bool:
    """The preview of a case against the hand-reviewed result of results/summary.json: outcome, exit, error code, blockers,
    acknowledgements, outputs with their actions, the findings the case is about. The digest and the plan id of the golden
    belong to the symbolic root /ROOT and are not compared here (see digest_of_golden)."""
    want = case_summary(t, cid)
    ok = envelope_ok(t, out, "migrate_preview", reqs=reqs or ("MG-013",))
    ok &= t.eq(out.outcome, want["outcome"], "outcome of %s" % cid, reqs="MG-013", result=out)
    ok &= t.eq(out.exit, want["exit"], "exit code of %s" % cid, reqs="MG-013", result=out)
    if "error" in want:
        ok &= t.eq(out.code, want["error"], "error code of %s" % cid, reqs="MG-013", result=out)
        ok &= t.check(out.data is None, "a failed preview carries no data", reqs="MG-013", result=out)
        return bool(ok)
    ok &= t.eq(sorted(out.blockers), want["blockers"], "blocking findings of %s" % cid, reqs="MG-014", result=out)
    if want["outcome"] == "refused":
        ok &= t.eq(out.code, "migration_conflict", "a plan with a blocker is refused with migration_conflict", reqs="MG-013", result=out)
    if out.outcome == "succeeded":
        ok &= t.check(out.activated is False, "preview returns data.activated false", reqs="MG-013", result=out)
    ok &= t.eq(sorted(out.acknowledges), sorted(want["acknowledges"]), "acknowledgements (evidence line) of %s" % cid, reqs="MG-081", result=out)
    ack_codes = sorted(out.codes_of("acknowledge"))
    ok &= t.check(set(ack_codes) <= set(want["acknowledges"]) | set(out.acknowledges), "warning findings of %s are acknowledgement codes of the plan" % cid, reqs="MG-014", actual=ack_codes)
    if out.evidence:
        ok &= t.eq(out.outputs, want["outputs"], "outputs and their actions of %s" % cid, reqs="MG-011", result=out)
        counts = want["counts"]
        acts = list(out.outputs.values())
        ok &= t.eq([acts.count("create"), acts.count("replace"), acts.count("unchanged")], [counts["create"], counts["replace"], counts["unchanged"]], "create/replace/unchanged counts of %s" % cid, reqs="MG-011")
    ok &= t.eq(len([c for c in out.conflicts if c.get("severity") == "error"]) > 0, bool(want["blockers"]), "the blocker findings are present exactly when the case has blockers", reqs="MG-014")
    for about in want.get("findingsAbout", []):
        hit = [c for c in out.conflicts if c.get("code") == about["code"] and c.get("path", "") == about["path"]]
        ok &= t.check(bool(hit), "finding %s at %r of %s" % (about["code"], about["path"], cid), reqs="MG-014", actual=sorted({(c.get("code"), c.get("path")) for c in out.conflicts}))
    for c in out.conflicts:
        cls = {"error": "blocker", "warning": "acknowledge", "info": "info"}.get(c.get("severity"))
        reg = t.c.interfaces["registry"]["findings"].get(c.get("code"))
        if reg is None:
            ok &= t.check(False, "finding code %s is in registry.findings" % c.get("code"), reqs="MG-014")
            continue
        if reg["class"] != cls:
            ok &= t.check(False, "finding %s has the severity of its class %s" % (c["code"], reg["class"]), reqs="MG-014", actual=c.get("severity"))
        if not str(c.get("message", "")).startswith("["):
            ok &= t.check(False, "the message of %s begins with the bracketed reason" % c["code"], reqs="MG-014", actual=c.get("message"))
        if c.get("remediation") != reg["remediation"]:
            ok &= t.check(False, "the remediation of %s is the registry sentence" % c["code"], reqs="MG-014", actual=c.get("remediation"))
    return bool(ok)


def tree_unchanged(t, box: Box, before: dict, label: str, reqs, state_too: bool = True) -> bool:
    now = box.everything()
    ok = True
    for part in (("project", "project"), ("state", "state"), ("home", "home")):
        if part[0] == "state" and not state_too:
            continue
        d = M.diff_trees(before[part[0]], now[part[0]])
        ok &= t.check(not d, "%s: the %s tree is unchanged" % (label, part[1]), reqs=reqs, actual=d)
    return bool(ok)


def json_file(t, box: Box, rel: str):
    p = box.project / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text())
    except ValueError:
        return None


def golden_json(t, rel: str):
    return t.c.json(rel)


def compare_output(t, box: Box, rel: str, golden_rel: str, reqs, base: Path = None) -> bool:
    """A written output against the golden of fixtures/outputs: equal as JSON (formatting is not specified, READINGS R-3);
    byte equality is recorded as a note only."""
    p = (base or box.project) / rel
    if not t.check(p.is_file(), "output %s exists" % rel, reqs=reqs):
        return False
    gold_text = t.c.text(golden_rel)
    try:
        got, want = json.loads(p.read_text()), json.loads(gold_text)
    except ValueError as exc:
        return t.check(False, "output %s is valid JSON" % rel, reqs=reqs, actual=str(exc))
    ok = t.check(jschema.equal(got, want), "output %s equals the golden %s" % (rel, golden_rel), reqs=reqs, expected=want, actual=got)
    if ok and p.read_text() != gold_text:
        t.note("%s is equal to its golden as JSON but not byte for byte (formatting is not specified)" % rel)
    return ok


def compare_text_output(t, box: Box, rel: str, golden_rel: str, reqs) -> bool:
    p = box.project / rel
    if not t.check(p.is_file(), "output %s exists" % rel, reqs=reqs):
        return False
    return t.check(p.read_bytes() == t.c.bytes(golden_rel), "output %s equals the golden %s byte for byte" % (rel, golden_rel), reqs=reqs, actual=p.read_text()[:300])


def project_fingerprint(box: Box, rels) -> dict:
    return {r: M.tree(box.project / r) if (box.project / r).is_dir() else ((box.project / r).read_bytes() if (box.project / r).exists() else None) for r in rels}


def written_files(box: Box, baseline: dict) -> dict:
    """The files the migration created or changed in the project: {rel: text} (baseline is box.project_tree() before)."""
    now = box.project_tree()
    out = {}
    for rel, desc in now.items():
        if desc.startswith("file") and baseline.get(rel) != desc:
            out[rel] = (box.project / rel).read_text(errors="replace")
    return out


def state_text(box: Box, skip=("backup", "private")) -> dict:
    """Every text file below the state directory except backups and private/ (which holds private values by purpose): {rel: text}."""
    root = box.state_root
    out = {}
    for rel, data in M.files_of(root).items():
        if any(("/%s/" % s) in ("/" + rel) for s in skip):
            continue
        out[rel] = data.decode("utf-8", errors="replace")
    return out


def canary_scan(t, box: Box, baseline: dict, outs, reqs, forbidden=None) -> bool:
    """MG-062, MG-131: no canary, and no value found by the normative credential patterns in the sources, in a file the run
    wrote in the project, in the state directory (backups excluded), or in any envelope or stream."""
    C = t.c.cases_module()
    bad = list(forbidden if forbidden is not None else C.CANARIES)
    hay = {}
    for rel, text in written_files(box, baseline).items():
        hay["project:" + rel] = text
    for rel, text in state_text(box).items():
        hay["state:" + rel] = text
    for i, o in enumerate(outs):
        hay["envelope#%d" % i] = o.res.out + "\n" + o.res.err
    hits = sorted({"%s holds %s" % (where, b[:24]) for where, text in hay.items() for b in bad if b and b in text})
    return t.check(not hits, "no secret-shaped value or canary reaches an output, the plan, a finding, an envelope, the manifest or the journal", reqs=reqs, actual=hits[:6])


def forbidden_from_sources(t, files: dict) -> list:
    """Strings that no output may hold: the canaries, the strings that the normative value pattern finds in the case's own
    source files, and the `canary-NNNN` style values of the generated credentials."""
    C = t.c.cases_module()
    _name_re, value_re = M.secret_regexes(t.c.interfaces)
    bad = set(C.CANARIES)
    for rel, text in files.items():
        if rel.endswith(".toml") and rel != "aibox.lock" or rel.endswith(".local") or rel.endswith(".env"):
            for s in M.secret_matches(text, value_re):
                bad.add(s.strip().strip('"'))
            bad.update(re.findall(r"[A-Za-z0-9_-]*canary-\d{4}[A-Za-z0-9_-]*", text))
    return sorted(b for b in bad if len(b) >= 8)


def golden_files(t, cid: str) -> dict:
    """{relative path: bytes} of fixtures/outputs/<cid>/ (goldens of the written outputs and the private outputs)."""
    root = t.c.path("outputs/%s" % cid)
    return M.files_of(root)


def compare_golden_outputs(t, box: Box, cid: str, reqs, planid: str = None) -> bool:
    """Every golden file of a case against what apply wrote: `private/...` below the state directory of the plan, everything
    else below the project. JSON files are compared as JSON, all others byte for byte."""
    ok = True
    for rel, want in sorted(golden_files(t, cid).items()):
        p = (box.plan_dir(planid) if rel.startswith("private/") else box.project) / rel
        if not p.is_file():
            ok &= t.check(False, "%s: %s was written" % (cid, rel), reqs=reqs)
            continue
        got = p.read_bytes()
        if rel.endswith(".json"):
            try:
                same = jschema.equal(json.loads(got), json.loads(want))
            except ValueError:
                same = False
            ok &= t.check(same, "%s: %s equals its golden (JSON)" % (cid, rel), reqs=reqs, expected=want.decode()[:400], actual=got.decode(errors="replace")[:400])
            if same and got != want:
                t.note("%s: %s equals its golden as JSON, not byte for byte (formatting is not specified)" % (cid, rel))
        else:
            ok &= t.check(got == want, "%s: %s equals its golden byte for byte" % (cid, rel), reqs=reqs, actual=got.decode(errors="replace")[:300])
    return bool(ok)


def changed_files(before: dict, after: dict) -> set:
    return {k for k in set(before) | set(after) if before.get(k) != after.get(k) and not str(after.get(k, before.get(k))).startswith("dir")}


def plan_equals_golden(t, box: Box, cid: str, reqs) -> bool:
    """manifest.json holds the plan (MG-053, READINGS R-2): it equals the golden plan of the case with the real project root,
    its digest is the canonical digest of everything but planId and confirmation.digest (MG-012, computed here), and its
    schema is the closed plan schema."""
    man = box.manifest_doc()
    if not t.check(man is not None, "%s: manifest.json exists in the migration state" % cid, reqs=reqs):
        return False
    ok = True
    errs = jschema.validate(man, t.c.schema("plan"))
    ok &= t.check(not errs, "%s: the manifest validates against plan.schema.json" % cid, reqs="MG-011", actual=errs[:4])
    want = M.subst(t.c.json("plans/%s.plan.json" % cid), "/ROOT", str(box.project))
    d = M.plan_digest(want)
    want["confirmation"]["digest"] = d
    want["planId"] = M.plan_id_of(d)
    ok &= t.eq(M.plan_digest(man), man.get("confirmation", {}).get("digest"), "%s: confirmation.digest is the canonical digest of the manifest without planId and confirmation.digest" % cid, reqs="MG-012")
    ok &= t.eq(man.get("planId"), M.plan_id_of(man.get("confirmation", {}).get("digest", "")), "%s: planId is mg- and the first 20 hex of the digest" % cid, reqs="MG-012")
    same = jschema.equal(man, want)
    if not same:
        keys = [k for k in sorted(set(man) | set(want)) if not jschema.equal(man.get(k), want.get(k))]
        ok &= t.check(False, "%s: the manifest equals the golden plan (root %s)" % (cid, "<real>"), reqs="MG-011", actual="members that differ: %s" % keys)
    else:
        ok &= t.check(True, "%s: the manifest equals the golden plan (root substituted)" % cid, reqs="MG-011")
    return bool(ok)
