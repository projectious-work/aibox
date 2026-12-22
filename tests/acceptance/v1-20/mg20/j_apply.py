"""J-MG-25 to J-MG-28: interruption, edits during apply, I/O errors, rollback, locks and damaged journals."""

from __future__ import annotations

import json
import os
import re
import shutil

from . import checks as K
from . import model as M
from .core import journey
from .proj import case_box, mode_of

SWEEP_DEFAULT = ["c01-minimal", "c06-modified-generated", "c07-named-environments", "c23-root-user-and-layers"]
TMP_NAMES = re.compile(r"\.aibox-tmp$|\.aibox-stage-")


def sweep_cases(t) -> list:
    return t.tools.sweep_cases or SWEEP_DEFAULT


def prepared(t, cid: str, name: str = None):
    box = case_box(t, cid, name)
    pv = box.preview()
    K.preview_matches_case(t, cid, pv, reqs="MG-010")
    return box, pv


def completed(o) -> bool:
    return (not o.crashed) and o.outcome == "succeeded"


def crash_apply(box, k: int, torn: bool = False):
    seams = {"AIBOX_TEST_CRASH_AFTER": k}
    if torn:
        seams["AIBOX_TEST_TORN"] = 1
    return box.apply(seams=seams)


def count_effects(t, cid: str, op: str = "apply") -> int:
    """The number of durable effects, found by running: the smallest k for which `crash_after=k` completes (MG-141). The golden
    count of interrupts.json is only the place to start (AM-12)."""
    key = ("effects", cid, op)
    if key in t.tools.cache:
        return t.tools.cache[key]
    gold = t.c.json("interrupts.json")["cases"].get(cid, {})
    hint = gold.get("effects" if op == "apply" else "rollbackEffects", 40)
    box, pv = prepared(t, cid, cid + "-count")

    def done(k: int) -> bool:
        box.reset()
        box.preview()
        if op == "apply":
            return completed(crash_apply(box, k))
        box.apply()
        o = box.rollback(seams={"AIBOX_TEST_CRASH_AFTER": k})
        return (not o.crashed) and o.outcome in ("succeeded", "no_change")

    lo, hi = 0, max(hint * 2, 8)
    if not done(hi):
        t.check(False, "%s: the %s completes with crash_after = %d (twice the reviewed count)" % (cid, op, hi), reqs="MG-141")
        return hint
    while lo < hi:
        mid = (lo + hi) // 2
        if done(mid):
            hi = mid
        else:
            lo = mid + 1
    t.tools.cache[key] = lo
    t.note("%s: %s has %d durable effects (reviewed count %s)" % (cid, op, lo, hint))
    return lo


def points(n: int, stride: int) -> list:
    pts = list(range(0, n, stride))
    if n - 1 not in pts:
        pts.append(n - 1)
    return pts


def temp_leftovers(box) -> list:
    return sorted(r for r in M.tree(box.project, dirs=False) if TMP_NAMES.search(os.path.basename(r)))


def planned_states_ok(box, orig: dict, ref: dict) -> list:
    """Each file that the migration changes is in its before or its planned state (MG-086)."""
    now = M.tree(box.project, dirs=False)
    bad = []
    for p in sorted(set(orig) | set(ref)):
        if orig.get(p) != ref.get(p) and now.get(p) not in (orig.get(p), ref.get(p)):
            bad.append(p)
    return bad


@journey("J-MG-25", ["MG-003", "MG-082", "MG-083", "MG-084", "MG-086", "MG-087", "MG-090", "MG-091", "MG-113", "MG-141"], "Interruption, edits during apply, I/O errors and temporary files")
def j25(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    # 1-3: the sweep, clean and torn
    for cid in sweep_cases(t):
        with t.case(cid):
            box, pv = prepared(t, cid)
            orig = box.project_tree()
            origf = M.files_tree(box.project)
            ap = box.apply()
            ref = box.project_tree()
            reff = M.files_tree(box.project)
            t.check(completed(ap) and ref != orig, "%s: the uninterrupted apply changes the tree" % cid, reqs="MG-086", result=ap)
            n = count_effects(t, cid)
            gold = t.c.json("interrupts.json")["cases"].get(cid, {})
            t.reading("AM-12")
            if gold.get("effects") and n != gold["effects"]:
                t.note("%s: %d durable effects found, the reviewed model counts %d (not asserted: AM-12)" % (cid, n, gold["effects"]))
            bad = {"state": [], "resume": [], "tmp": [], "journal": [], "rollback": [], "rollback_resume": []}
            for torn in (False, True):
                for k in points(n, t.tools.stride):
                    tag = "%s k=%d%s" % (cid, k, " torn" if torn else "")
                    box.reset()
                    box.preview()
                    cr = crash_apply(box, k, torn)
                    if not cr.crashed:
                        bad["state"].append(tag + " did not stop")
                        continue
                    b = planned_states_ok(box, origf, reff)
                    if b:
                        bad["state"].append("%s: %s" % (tag, b[:2]))
                    # a rollback directly after the crash
                    snap = (box.project_tree(), box.state_tree())
                    if box.manifest_doc() is None:
                        rb = box.rollback()
                        if not (rb.outcome == "failed" and rb.code == "plan_not_found") or M.files_tree(box.project) != origf:
                            bad["rollback"].append(tag + " (no manifest)")
                    else:
                        shadow = box.base / "shadow"
                        shutil.rmtree(shadow, ignore_errors=True)
                        shutil.copytree(box.project, shadow / "project", symlinks=True)
                        shutil.copytree(box.state_root, shadow / "state", symlinks=True)
                        rb = box.rollback()
                        if rb.outcome not in ("succeeded", "no_change") or M.files_tree(box.project) != origf:
                            bad["rollback"].append("%s -> %s %s" % (tag, rb.outcome, rb.code))
                        shutil.rmtree(box.project)
                        shutil.rmtree(box.state_root)
                        shutil.copytree(shadow / "project", box.project, symlinks=True)
                        shutil.copytree(shadow / "state", box.state_root, symlinks=True)
                        shutil.rmtree(shadow)
                    # the resume
                    rs = box.apply()
                    if not completed(rs) or box.project_tree() != ref:
                        bad["resume"].append("%s -> %s %s" % (tag, rs.outcome, rs.code))
                        continue
                    if temp_leftovers(box):
                        bad["tmp"].append("%s %s" % (tag, temp_leftovers(box)[:2]))
                    recs, problems = box.journal()
                    if problems or not recs or recs[-1].get("event") not in ("committed",):
                        bad["journal"].append("%s %s" % (tag, problems[:2] if problems else recs[-1:]))
                    rb = box.rollback()
                    if rb.outcome != "succeeded" or M.files_tree(box.project) != origf:
                        bad["rollback_resume"].append(tag)
            t.check(not bad["state"], "%s: at every crash point each output is in its before or planned state" % cid, reqs=["MG-086", "MG-003"], actual=bad["state"][:4])
            t.check(not bad["resume"], "%s: a second apply resumes and gives the tree of the uninterrupted run, clean and torn" % cid, reqs=["MG-086", "MG-087"], actual=bad["resume"][:4])
            t.check(not bad["tmp"], "%s: no temporary file is left after a resume" % cid, reqs="MG-083", actual=bad["tmp"][:4])
            t.check(not bad["journal"], "%s: the journal is valid (frames, CRC, seq) and ends with committed" % cid, reqs=["MG-082", "MG-113"], actual=bad["journal"][:4])
            t.check(not bad["rollback"], "%s: a rollback after a crash point gives the original tree" % cid, reqs=["MG-100", "MG-104"], actual=bad["rollback"][:4])
            t.check(not bad["rollback_resume"], "%s: a rollback after each resume (also after a torn one) gives the original tree" % cid, reqs=["MG-100", "MG-104"], actual=bad["rollback_resume"][:4])
    # the user's own files with our names stay
    box, pv = prepared(t, "c01-minimal", "usernames")
    mine = {".devcontainer/devcontainer.json.aibox-tmp": "USER-1\n", ".devcontainer/.aibox-stage-7": "USER-2\n", "notes.aibox-tmp": "USER-3\n", ".aibox-stage-x": "USER-4\n"}
    for rel, text in mine.items():
        box.write(rel, text)
    pv = box.preview()
    ap = box.apply()
    rb = box.rollback()
    t.check(completed(ap) and rb.outcome == "succeeded" and all(box.read(r) == x for r, x in mine.items()), "files named like *.aibox-tmp or .aibox-stage-* that the user made are never touched (apply and rollback)", reqs="MG-083", result=ap)


@journey("J-MG-25-EDITS", ["MG-084", "MG-087"], "A file edited or linked during an apply stops it")
def j25_edits(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    cid = "c06-modified-generated"
    box, pv = prepared(t, cid)
    origf = M.files_tree(box.project)
    n = count_effects(t, cid)
    dev = ".devcontainer/devcontainer.json"

    def find(pred) -> int:
        for k in range(1, n):
            box.reset()
            box.preview()
            o = crash_apply(box, k)
            recs, _ = box.journal()
            if o.crashed and pred(recs):
                return k
        return -1

    # a file edited between its staging and its rename
    k = find(lambda r: any(x["event"] == "staged" and x.get("path") == dev for x in r) and not any(x["event"] == "activated" and x.get("path") == dev for x in r))
    t.check(k > 0, "a crash point exists between the staging and the rename of %s" % dev, reqs="MG-084")
    if k > 0:
        box.write(dev, "// EDITED BY THE USER\n{}\n")
        edited = box.read(dev)
        ap = box.apply()
        t.eq([ap.outcome, ap.code, ap.exit], ["refused", "migration_conflict", 6], "the edit stops the apply with migration_conflict", reqs="MG-084", result=ap)
        t.check(box.read(dev) == edited, "the edit survives", reqs="MG-084")
        t.check(not temp_leftovers(box), "no temporary file is left", reqs="MG-084", actual=temp_leftovers(box))
        rb = box.rollback()
        t.check(rb.outcome == "succeeded" and any("EDITED BY THE USER" in d.decode("utf-8", "replace") for p, d in M.files_of(box.plan_dir() / "rolled-back").items()), "the rollback succeeds and keeps the edit in rolled-back/", reqs=["MG-084", "MG-101"], result=rb)
    # an output edited after its own activation, while later ones are activated
    k = find(lambda r: any(x["event"] == "activated" and x.get("path") == dev for x in r) and not any(x["event"] == "verified" for x in r))
    t.check(k > 0, "a crash point exists after the activation of %s and before the end" % dev, reqs="MG-084")
    if k > 0:
        box.write(dev, "// EDITED AFTER ACTIVATION\n{}\n")
        ap = box.apply()
        t.eq([ap.outcome, ap.code, ap.exit], ["refused", "migration_conflict", 6], "an edit of an activated output stops the apply", reqs="MG-084", result=ap)
        t.check("changed_during_apply" in ap.codes, "the finding is changed_during_apply", reqs="MG-084", actual=sorted(ap.codes))
        t.check("EDITED AFTER ACTIVATION" in box.read(dev), "the edit survives", reqs="MG-084")
        recs, _ = box.journal()
        t.check(not any(x["event"] == "committed" for x in recs), "the plan stays in progress (no committed event)", reqs="MG-084")
    # a parent directory that becomes a link during the apply
    k = find(lambda r: any(x["event"] == "activated" for x in r))
    if k > 0:
        outside = box.base / "outside"
        os.rename(box.project / ".devcontainer", outside)
        os.symlink(outside, box.project / ".devcontainer")
        before = M.tree(outside)
        ap = box.apply()
        t.reading("AM-16")  # the scenario swaps the parent *during* the apply; a swap while the apply is down may already be seen as a changed source
        t.check(ap.outcome == "refused" and (ap.code, ap.exit) in (("migration_conflict", 6), ("input_changed", 2)), "a parent that became a link stops the apply with migration_conflict (or input_changed, AM-16)", reqs="MG-084", result=ap)
        t.check(M.tree(outside) == before and (box.project / ".devcontainer").is_symlink(), "nothing is written or removed through the link and the link stays", reqs=["MG-084", "MG-130"])
        if ap.code == "migration_conflict":
            t.check("changed_during_apply" in ap.codes, "the finding is changed_during_apply", reqs="MG-084", actual=sorted(ap.codes))


@journey("J-MG-25-IO", ["MG-084", "MG-090", "MG-091", "MG-141"], "No space, I/O errors and the ways to create a file")
def j25_io(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    cid = "c01-minimal"
    box, pv = prepared(t, cid)
    ref_box, _ = prepared(t, cid, "ref")
    ref_box.apply()
    ref = ref_box.project_tree()
    snap = box.everything()
    ap = box.apply(seams={"AIBOX_TEST_FREE_BYTES": 100})
    t.eq([ap.outcome, ap.code, ap.exit], ["failed", "no_space", 5], "no space before the first change fails with no_space", reqs="MG-090", result=ap)
    K.tree_unchanged(t, box, snap, "after no space", "MG-090")
    t.check(not box.migrations.exists(), "no state is written", reqs="MG-090")
    n = count_effects(t, cid)
    for spec in ("%d:ENOSPC" % (n - 4), "%d:EIO" % (n - 4)):
        with t.case(spec):
            box.reset()
            box.preview()
            ap = box.apply(seams={"AIBOX_TEST_IO_ERROR": spec})
            t.check(ap.outcome == "partial" and ap.exit == 5 and ap.code in ("no_space", "io_error"), "an I/O error during the apply gives partial (exit 5)", reqs="MG-090", result=ap)
            t.check(box.project_tree() != ref and box.project_tree() != snap["project"], "the tree is in a middle state", reqs="MG-090")
            rs = box.apply()
            t.check(completed(rs) and box.project_tree() == ref, "a resume completes it to the uninterrupted tree", reqs=["MG-090", "MG-087"], result=rs)
    for label, create, ok in (("rename_noreplace", "rename_noreplace", True), ("link", "link", True), ("both", "rename_noreplace,link", True), ("neither", "", False)):
        with t.case("create " + label):
            box.reset()
            box.preview()
            ap = box.apply(seams={"AIBOX_TEST_CREATE": create})
            if ok:
                t.check(completed(ap) and box.project_tree() == ref, "a new file is created with %s: the same tree" % label, reqs="MG-084", result=ap)
                rb = box.rollback(seams={"AIBOX_TEST_CREATE": create})
                t.check(rb.outcome == "succeeded" and M.files_tree(box.project) == M.files_tree(case_box(t, cid, "orig").project), "rollback restores", reqs="MG-100", result=rb)
            else:
                t.eq([ap.outcome, ap.code, ap.exit], ["failed", "io_error", 5], "without a no-replace way to create the apply ends with io_error", reqs="MG-084", result=ap)
                t.check(not box.migrations.exists() and not [r for r in M.tree(box.project, dirs=False) if r not in snap["project"]], "before the first change: nothing changed, no state", reqs="MG-084")
    # link-only: every interruption point resumes to the same tree
    ln = {"AIBOX_TEST_CREATE": "link"}
    m = 0
    while m < 80:
        box.reset()
        box.preview()
        o = box.apply(seams={**ln, "AIBOX_TEST_CRASH_AFTER": m})
        if completed(o):
            break
        m += 1
    bad = []
    for k in points(m, t.tools.stride):
        box.reset()
        box.preview()
        box.apply(seams={**ln, "AIBOX_TEST_CRASH_AFTER": k})
        rs = box.apply(seams=ln)
        if not completed(rs) or box.project_tree() != ref:
            bad.append(k)
    t.check(not bad and m >= 40, "link-only: all %d interruption points resume to the same tree" % m, reqs="MG-084", actual=bad[:5])
    # the journal tail: everything after the last valid line is cut
    for label, junk in (("two damaged lines", b'37 deadbeef {"seq":\n9 00000000 {"a":1}\n'), ("zero bytes", b"\0\0\0\0"), ("half a line", b"12 1234")):
        with t.case(label):
            box.reset()
            box.preview()
            crash_apply(box, 12)
            jp = box.plan_dir() / "journal.jsonl"
            good = jp.read_bytes()
            jp.write_bytes(good + junk)
            rs = box.apply()
            recs, problems = box.journal()
            seqs = [r.get("seq") for r in recs]
            t.check(completed(rs) and not problems and seqs == list(range(1, len(seqs) + 1)) and jp.read_bytes().startswith(good), "%s: cut before the next append, the journal is valid, seq continuous" % label, reqs="MG-082", result=rs, actual=problems[:2])
            t.check(box.project_tree() == ref, "%s: the resume reaches the same tree" % label, reqs="MG-087")
    # state files: 0600 files, 0700 directories, no secret
    box.reset()
    pv = box.preview()
    box.apply()
    plan_files = [p for p in box.plan_dir().rglob("*") if p.is_file()]
    bad = [str(p.relative_to(box.state_root)) for p in plan_files if mode_of(p) != 0o600]
    t.check(plan_files and not bad, "every state file is mode 0600 (MG-113); 0700 directories are required for private/ only (MG-063, J-MG-06)", reqs=["MG-113", "MG-062"], actual=bad[:4])
    bad = [str(p.relative_to(box.state_root)) for p in [box.plan_dir(), *[q for q in box.plan_dir().rglob("*") if q.is_dir()]] if mode_of(p) & 0o022]
    t.check(not bad, "no state directory is writable by group or others", reqs="MG-113", actual=bad[:4])
    t.reading("AM-13")
    # a new file in the old home between preview and apply does not change the digest
    box, pv = prepared(t, "c11-home-retain-shadow", "homenames")
    (box.project / ".aibox-home/.new-file").write_text("new\n")
    t.check(box.preview().digest == pv.digest, "a new file in the old home does not change the digest", reqs="MG-011")
    ap = box.apply(digest=pv.digest)
    t.check(completed(ap), "apply with that digest succeeds", reqs="MG-011", result=ap)
    # private outputs are migrated once
    box, pv = prepared(t, "c05-local-overrides", "private-once")
    box.apply()
    snap = box.everything()
    ap = box.apply()
    t.check(ap.outcome == "no_change" and box.unchanged(snap), "a repeat of a project with private outputs gives no_change and changes nothing", reqs="MG-089", result=ap)
    t.eq(len([d for d in box.migrations.iterdir()]), 1, "one migration only", reqs="MG-089")
    t.check(M.files_of(box.plan_dir() / "private").keys() and len(M.files_of(box.plan_dir() / "private")) == 2, "two private outputs", reqs="MG-089")


@journey("J-MG-26", ["MG-028", "MG-073", "MG-089", "MG-100", "MG-101", "MG-103", "MG-104", "MG-105"], "Rollback restores and keeps; repeats are no-ops")
def j26(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    for cid in ("c01-minimal", "c02-full", "c05-local-overrides", "c06-modified-generated", "c07-named-environments"):
        with t.case(cid):
            box, pv = prepared(t, cid)
            orig, origf = box.project_tree(), M.files_tree(box.project)
            wrong = box.apply(digest="sha256:" + "0" * 64, planid=pv.planid)
            t.check(wrong.outcome == "refused" and wrong.code == "input_changed" and wrong.exit == 2, "a wrong digest for the right plan id is input_changed (exit 2)", reqs="MG-080", result=wrong)
            t.check(box.project_tree() == orig, "nothing changes after the wrong digest", reqs="MG-080")
            ap = box.apply()
            t.check(completed(ap) and ap.activated, "apply succeeds and names what it activated", reqs="MG-089", result=ap)
            after = box.project_tree()
            snap = box.everything()
            rp = box.apply()
            t.check(rp.outcome == "no_change" and rp.exit == 0 and box.unchanged(snap), "the same digest again is no_change and changes nothing", reqs=["MG-089", "MG-103"], result=rp)
            rb = box.rollback()
            t.check(rb.outcome == "succeeded" and M.files_tree(box.project) == origf, "rollback gives the original tree (directories that the migration made may stay)", reqs=["MG-100", "MG-105"], result=rb)
            t.check(any(re.fullmatch(r"rolled-back rolled-back/\d{4}-\d{2}-\d{2}T\d{6}Z", e) for e in rb.evidence) and (box.plan_dir() / "rolled-back").is_dir(), "the result names rolled-back/<time>/", reqs="MG-100", actual=rb.evidence)
            kept = {r for r in M.tree(box.project, dirs=True) if r not in orig and M.tree(box.project, dirs=True)[r].startswith("dir")}
            t.check(all(os.path.isdir(box.project / r) for r in kept), "empty directories that the migration made stay (it removes no directory)", reqs="MG-105")
            r2 = box.rollback()
            t.check(r2.outcome == "no_change" and r2.exit == 0, "a second rollback is no_change", reqs="MG-103", result=r2)
            ra = box.apply()
            t.check(completed(ra) and box.project_tree() == after, "applying the same digest again runs from begin and gives the tree of the first apply", reqs=["MG-103", "MG-089"], result=ra)
    # a replaced file keeps its permission bits
    box, pv = prepared(t, "c01-minimal", "mode")
    os.chmod(box.project / ".gitignore", 0o600)
    pv = box.preview()
    box.apply()
    t.eq(mode_of(box.project / ".gitignore"), 0o600, "a replaced file keeps its permission bits through the apply", reqs="MG-083")
    box.rollback()
    t.eq(mode_of(box.project / ".gitignore"), 0o600, "and through the rollback", reqs="MG-083")
    # a parent that became a link: rollback is refused
    box, pv = prepared(t, "c01-minimal", "rb-link")
    box.apply()
    outside = box.base / "outside"
    os.rename(box.project / ".devcontainer", outside)
    os.symlink(outside, box.project / ".devcontainer")
    before = M.tree(outside)
    rb = box.rollback()
    t.eq([rb.outcome, rb.code, rb.exit], ["refused", "migration_conflict", 6], "a rollback through a parent that became a link is refused", reqs="MG-101", result=rb)
    t.check(M.tree(outside) == before and (box.project / ".devcontainer").is_symlink(), "nothing outside the project is changed and the link stays", reqs=["MG-101", "MG-130"])


def operation_record(box, request: str):
    p = box.state_root / "aibox" / "operations" / (request + ".json")
    return p.read_bytes() if p.is_file() else None


@journey("J-MG-26-STOP", ["MG-082", "MG-100", "MG-101", "MG-105", "MG-113"], "Rollback without aibox.toml, a rollback that stops midway, restored files")
def j26_stop(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    cid, toml, dev = "c02-full", "aibox.toml", ".devcontainer/devcontainer.json"
    # aibox.toml removed, made a link, removed after an interrupted apply: the rollback still works
    for label in ("removed", "a link", "removed after an interrupted apply"):
        with t.case("aibox.toml " + label):
            box, pv = prepared(t, cid, "toml-" + label)
            origf = M.files_tree(box.project)
            if label.startswith("removed after"):
                cr = crash_apply(box, 40)
                t.check(cr.crashed and box.manifest_doc() is not None, "the apply was interrupted after its manifest", reqs="MG-100", result=cr)
            else:
                box.apply()
            if label == "a link":
                os.rename(box.project / toml, box.base / "v0.toml")
                os.symlink(box.base / "v0.toml", box.project / toml)
            else:
                os.remove(box.project / toml)
            rb = box.rollback()
            rest = lambda tree: {k: v for k, v in tree.items() if k != toml}
            t.check(rb.outcome == "succeeded" and rb.exit == 0 and rest(M.files_tree(box.project)) == rest(origf), "rollback succeeds and restores the other files", reqs=["MG-100", "MG-101"], result=rb)
            t.check((box.project / toml).is_symlink() == (label == "a link"), "aibox.toml stays as the user left it", reqs="MG-101")
    with t.case("both lock files missing"):
        box, pv = prepared(t, cid, "nofiles")
        box.apply()
        os.remove(box.project / toml)
        os.remove(box.project / dev)
        snap = box.everything()
        rb = box.rollback()
        t.check(rb.outcome in ("refused", "failed") and rb.exit not in (0, None), "without aibox.toml and devcontainer.json the rollback is refused", reqs="MG-105", result=rb)
        t.check(box.unchanged(snap), "and changes nothing", reqs="MG-105", actual=box.changes(snap))
        msg = str(rb.error.get("message", ""))
        t.reading("AM-26")
        t.check("aibox.toml" in msg or "devcontainer.json" in msg, "the message says which file to put back", reqs="MG-105", actual=msg)
    with t.case("a restored file is named"):
        box, pv = prepared(t, "c07-named-environments", "restored")
        origf = M.files_tree(box.project)
        box.apply()
        os.remove(box.project / dev)
        rb = box.rollback()
        t.check(rb.outcome == "succeeded" and M.files_tree(box.project) == origf, "rollback restores the removed file", reqs="MG-101", result=rb)
        t.check(dev in ((rb.env or {}).get("changedResources") or []), "changedResources names the restored file", reqs=["MG-100", "MG-113"], actual=(rb.env or {}).get("changedResources"))
    with t.case("a rollback that stops midway"):
        box, pv = prepared(t, cid, "midway")
        box.apply()
        os.remove(box.project / ".gitignore")
        os.mkdir(box.project / ".gitignore")
        before = M.tree(box.project, dirs=False)
        rb = box.rollback()
        request = list(box.mutations)[-1]
        after = M.tree(box.project, dirs=False)
        changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
        kept = sorted("rolled-back/" + p for p in M.files_of(box.plan_dir() / "rolled-back"))
        t.eq([rb.outcome, rb.code, rb.exit], ["refused", "migration_conflict", 6], "it is refused with migration_conflict", reqs="MG-101", result=rb)
        t.check(bool(changed) and bool(kept), "the run stopped after it had changed files", reqs="MG-101", actual=[changed, kept])
        env = rb.env or {}
        named = env.get("changedResources") or []
        t.check(all(p in named for p in changed), "changedResources names every changed file", reqs=["MG-100", "MG-113"], expected=changed, actual=named)
        t.check("completedEffects" not in env and "unknownEffects" not in env, "a refused result carries no effect lists (OPC-012)", reqs="MG-113", actual=sorted(env))
        done = [e.split(" ", 2)[2] for e in rb.evidence if re.match(r"completed \S+ \S", e)]
        t.check(all(p in done for p in changed), "the result names every changed file as completed", reqs="MG-113", expected=changed, actual=rb.evidence)
        folders = [e.split(" ", 1)[1] for e in rb.evidence if e.startswith("rolled-back ")]
        t.check(len(folders) == 1 and all(k.startswith(folders[0] + "/") for k in kept), "the result names the folder rolled-back/<time>", reqs="MG-100", actual=rb.evidence)
        lines = [e for e in rb.evidence if e.startswith("kept ")]
        t.check(all(any(e.endswith(" " + k) for e in lines) for k in kept), "the result names every kept file", reqs=["MG-100", "MG-101"], expected=kept, actual=lines)
        msg = str(rb.error.get("message", ""))
        t.check(not re.search(r"(?i)\bnothing (was |has been )?changed|no (project )?files? (was|were) changed", msg), "the message does not say that nothing was changed", reqs="MG-100", actual=msg)
        raw = operation_record(box, request)
        rec = json.loads(raw) if raw else {}
        rdone = [e.get("resource") for e in rec.get("completedEffects") or []]
        t.check(all(p in rdone for p in changed), "the operation record lists every changed file", reqs="MG-113", expected=changed, actual=rdone)
        text = (raw or b"").decode()
        t.check(bool(folders) and folders[0] in text and all(k in text for k in kept), "the operation record names the folder and every kept file", reqs=["MG-100", "MG-113"], actual=text[:600])


@journey("J-MG-28-STATE", ["MG-063", "MG-103", "MG-111", "MG-113"], "A state directory inside the project or unwritable, rejected calls and the record of a killed run")
def j28_state(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    cid = "c05-local-overrides"

    def where(box, label):
        """(state root, seams) for a state directory inside the project."""
        if label == "the project root is HOME":
            return box.project / ".local/state", {"HOME": box.project, "XDG_STATE_HOME": None, "AIBOX_TEST_STATE_ROOT": None}
        root = {"below": box.project / ".state", "directly": box.project, "through a link": box.base / "statelink"}[label]
        return root, {"XDG_STATE_HOME": root, "AIBOX_TEST_STATE_ROOT": root}

    for n, label in enumerate(("below", "directly", "through a link", "the project root is HOME")):
        with t.case("state " + label):
            box, pv = prepared(t, cid, "state%d" % n)
            root, seams = where(box, label)
            if label == "through a link":
                (box.project / ".linked-state").mkdir()
                os.symlink(box.project / ".linked-state", root)
            orig, origf = box.project_tree(), M.files_tree(box.project)
            ap = box.apply(seams=seams)
            t.eq([ap.outcome, ap.code, ap.exit], ["failed", "invalid_input", 2], "apply is refused with invalid_input", reqs=["MG-063", "MG-111"], result=ap)
            t.check(box.project_tree() == orig, "before any effect: nothing below the project changes", reqs="MG-063", actual=M.diff_trees(orig, box.project_tree())[:8])
    # state that is already inside the project (an earlier version wrote it) can still be rolled back
    for n, label in enumerate(("below", "the project root is HOME")):
        with t.case("rollback, state " + label):
            box, pv = prepared(t, cid, "oldstate%d" % n)
            root, seams = where(box, label)
            origf = M.files_tree(box.project)
            box.apply()
            shutil.copytree(box.state_root / "aibox", root / "aibox")
            shutil.rmtree(box.state_root / "aibox")
            rb = box.rollback(seams=seams)
            prefix = root.relative_to(box.project).parts[0] + "/"
            now = {k: v for k, v in M.files_tree(box.project).items() if not k.startswith(prefix)}
            t.reading("AM-27")
            t.check(rb.outcome == "succeeded" and now == origf, "rollback of state inside the project stays possible", reqs=["MG-100", "MG-063"], result=rb)
    with t.case("the operation record cannot be written"):
        box, pv = prepared(t, "c01-minimal", "norecord")
        (box.state_root / "aibox").mkdir(mode=0o700)
        (box.state_root / "aibox/operations").write_text("")
        orig = box.project_tree()
        ap = box.apply()
        t.reading("AM-28")
        t.eq([ap.outcome, ap.code, ap.exit], ["failed", "io_error", 5], "it is io_error, a code of MG-111", reqs="MG-111", result=ap)
        t.check(box.project_tree() == orig, "and nothing changes in the project", reqs="MG-111")
    # a rejected call changes nothing of the record that a killed run left
    other = case_box(t, "c01-minimal", "elsewhere")
    for op in ("apply", "rollback"):
        with t.case("after a killed " + op):
            box, pv = prepared(t, "c02-full", "killed-" + op)
            if op == "apply":
                cr = crash_apply(box, 50)
            else:
                box.apply()
                cr = box.rollback(seams={"AIBOX_TEST_CRASH_AFTER": 8})
            request = list(box.mutations)[-1]
            record = operation_record(box, request)
            t.check(cr.crashed and record is not None, "the killed run left a record", reqs="MG-113", result=cr)
            none = "mg-" + "0" * 20
            calls = [("apply, unknown plan id", lambda: box.apply(planid=none)),
                     ("apply, wrong digest", lambda: box.apply(digest="sha256:" + "5" * 64)),
                     ("rollback, unknown plan id", lambda: box.rollback(planid=none)),
                     ("rollback, wrong digest", lambda: box.rollback(digest="sha256:" + "5" * 64)),
                     ("rollback, wrong project root", lambda: box.rollback(project=other.project))]
            for label, call in calls:
                o = call()
                t.check(o.code in ("plan_not_found", "input_changed"), "%s is rejected" % label, reqs="MG-103", result=o)
                t.check(operation_record(box, request) == record, "%s leaves the record of the killed run byte-equal" % label, reqs=["MG-103", "MG-113"],
                        actual=(operation_record(box, request) or b"")[:600].decode(errors="replace"))


@journey("J-MG-27", ["MG-064", "MG-101", "MG-104"], "Rollback after a user edit, a missing file and a damaged backup")
def j27(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    dev = ".devcontainer/devcontainer.json"
    box, pv = prepared(t, "c06-modified-generated", "edit")
    origf = M.files_tree(box.project)
    box.apply()
    box.write(dev, "EDIT-ONE\n")
    if (box.project / ".devcontainer/install-tools.sh").exists():
        os.remove(box.project / ".devcontainer/install-tools.sh")
    rb = box.rollback()
    t.check(rb.outcome == "succeeded" and M.files_tree(box.project) == origf, "rollback succeeds after an edit and a missing created file; the original is restored", reqs="MG-101", result=rb)
    kept = {p: d for p, d in M.files_of(box.plan_dir() / "rolled-back").items()}
    t.check(any(d == b"EDIT-ONE\n" for d in kept.values()), "the edit is kept in rolled-back/<time>/", reqs="MG-101", actual=sorted(kept))
    t.check("kept_in_rolled_back" in rb.codes and any(e.startswith("kept ") for e in rb.evidence), "the result reports kept_in_rolled_back and names the kept file", reqs="MG-101", actual=sorted(rb.codes))
    # refusals
    box, pv = prepared(t, "c01-minimal", "refusals")
    box.apply()
    snap = box.everything()
    for label, kw, want in (("a wrong plan id", {"planid": "mg-" + "1" * 20}, ["failed", "plan_not_found", 2]),
                            ("a wrong digest", {"digest": "sha256:" + "2" * 64}, ["refused", "input_changed", 2])):
        with t.case(label):
            o = box.rollback(**kw)
            t.eq([o.outcome, o.code, o.exit], want, "rollback with %s" % label, reqs="MG-103", result=o)
            t.check(box.unchanged(snap), "nothing changes", reqs="MG-103")
    other = case_box(t, "c01-minimal", "other-root")
    o = box.rollback(project=other.project)
    t.check(o.outcome == "failed" and o.code == "plan_not_found" and box.unchanged(snap), "a wrong project root is plan_not_found and changes nothing", reqs="MG-103", result=o)
    bk = sorted(p for p in (box.plan_dir() / "backup").rglob("*") if p.is_file())
    if bk:
        data = bk[0].read_bytes()
        bk[0].write_bytes(data[: max(len(data) // 2, 1)])
        snap = box.everything()
        o = box.rollback()
        t.eq([o.outcome, o.code, o.exit], ["refused", "recovery_required", 6], "a truncated backup is refused with recovery_required", reqs="MG-104", result=o)
        t.check(box.unchanged(snap), "nothing changes", reqs="MG-104")
    else:
        t.check(False, "c01 has a backup to damage", reqs="MG-104")
    # the rollback crashes at every effect
    for cid in [c for c in sweep_cases(t)]:
        with t.case(cid):
            box, pv = prepared(t, cid, cid + "-rb")
            origf = M.files_tree(box.project)
            box.apply()
            n = count_effects(t, cid, "rollback")
            bad = []
            for torn in (False, True):
                for k in points(n, t.tools.stride):
                    box.reset()
                    box.preview()
                    box.apply()
                    seams = {"AIBOX_TEST_CRASH_AFTER": k, **({"AIBOX_TEST_TORN": 1} if torn else {})}
                    cr = box.rollback(seams=seams)
                    rs = box.rollback()
                    if not cr.crashed or rs.outcome not in ("succeeded", "no_change") or M.files_tree(box.project) != origf or temp_leftovers(box):
                        bad.append("k=%d%s %s" % (k, " torn" if torn else "", rs.code))
            t.check(not bad, "%s: a rollback killed at every durable effect (clean and torn) resumes to the original tree" % cid, reqs="MG-104", actual=bad[:5])
    # an interrupted rollback loses no kept file; a second content of the same path gets the suffix .2
    box, pv = prepared(t, "c01-minimal", "keeps")
    box.apply()
    box.write(dev, "EDIT-ONE\n")
    n = count_effects(t, "c01-minimal", "rollback")
    lost, notnamed = [], []
    for k in points(n, t.tools.stride):
        box.reset()
        box.preview()
        box.apply()
        box.write(dev, "EDIT-ONE\n")
        cr = box.rollback(seams={"AIBOX_TEST_CRASH_AFTER": k})
        if cr.crashed and not (box.project / dev).exists():
            box.write(dev, "EDIT-TWO\n")
        rs = box.rollback()
        kept = "".join(d.decode("utf-8", "replace") for d in M.files_of(box.plan_dir() / "rolled-back").values())
        if rs.outcome != "succeeded" or "EDIT-ONE" not in kept:
            lost.append(k)
        named = [e.split(" ", 3)[-1] for e in rs.evidence if e.startswith("kept ")]
        if "EDIT-ONE" in kept and not named:
            notnamed.append(k)
    t.check(not lost, "an interrupted rollback loses no kept file", reqs="MG-101", actual=lost[:5])
    t.check(not notnamed, "the result of the resumed rollback names the kept files, also those before the interruption", reqs="MG-101", actual=notnamed[:5])
    # a user file at a path that the migration would create stays after the rollback
    box, pv = prepared(t, "c01-minimal", "userfile")
    target = box.project / ".devcontainer/install-tools.sh"
    n = count_effects(t, "c01-minimal")
    for k in range(2, n):
        box.reset()
        box.preview()
        crash_apply(box, k)
        recs, _ = box.journal()
        if box.manifest_doc() is not None and not target.exists() and not any(x.get("path") == ".devcontainer/install-tools.sh" and x["event"] in ("staged", "activated") for x in recs):
            break
    target.write_text("USER-FILE\n")
    ap = box.apply()
    t.reading("AM-16")
    t.check(ap.outcome == "refused" and (ap.code, ap.exit) in (("migration_conflict", 6), ("input_changed", 2)), "a user file that appears where the migration would create one stops the apply (migration_conflict, or input_changed, AM-16)", reqs="MG-101", result=ap)
    rb = box.rollback()
    t.check(rb.outcome == "succeeded" and target.read_text() == "USER-FILE\n" and not any(b"USER-FILE" in d for d in M.files_of(box.plan_dir() / "rolled-back").values()), "a file that the migration never wrote stays where it is and is not kept", reqs="MG-101", result=rb)


@journey("J-MG-28", ["MG-082", "MG-088", "MG-105", "MG-111"], "Another plan in progress, the lock and a damaged journal")
def j28(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    # 1 another plan in progress: the same project, another decisions file, so another plan
    a = case_box(t, "c01-minimal", "plan-a")
    pa = a.preview()
    crash_apply(a, 12)
    a.decisions_path.write_text(json.dumps({"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "new-home"}}))
    a.decisions = "file"
    pb = a.preview()
    t.check(pb.outcome == "refused" and pb.code == "recovery_required" and pb.exit == 6 and "migration_in_progress" in pb.blockers, "preview of another plan shows migration_in_progress and answers recovery_required (exit 6)", reqs=["MG-088", "MG-111"], result=pb)
    snap = a.project_tree()
    ap = a.apply() if pb.digest else None
    t.check(ap is not None and ap.outcome == "refused" and ap.code == "recovery_required" and a.project_tree() == snap, "apply of plan B is refused and changes nothing", reqs="MG-088", result=ap)
    # 2 the lock
    box, pv = prepared(t, "c01-minimal", "lock")
    snap = box.everything()
    ap = box.apply(seams={"AIBOX_TEST_LOCK_HELD": 1})
    t.eq([ap.outcome, ap.code, ap.exit], ["refused", "busy", 5], "a held lock gives busy for apply", reqs="MG-082", result=ap)
    t.check(box.unchanged(snap), "nothing changes", reqs="MG-082")
    box.apply()
    rb = box.rollback(seams={"AIBOX_TEST_LOCK_HELD": 1})
    t.check(rb.outcome == "refused" and rb.code == "busy", "a held lock gives busy for rollback", reqs=["MG-082", "MG-105"], result=rb)
    # 3 a journal damaged in the middle
    box, pv = prepared(t, "c01-minimal", "damaged")
    crash_apply(box, 20)
    jp = box.plan_dir() / "journal.jsonl"
    lines = jp.read_bytes().split(b"\n")
    lines[3] = b"37 deadbeef " + lines[3].split(b" ", 2)[-1]
    jp.write_bytes(b"\n".join(lines))
    snap = box.project_tree()
    ap = box.apply()
    t.eq([ap.outcome, ap.code, ap.exit], ["refused", "recovery_required", 6], "a journal damaged in the middle is refused with recovery_required", reqs="MG-082", result=ap)
    t.check(box.project_tree() == snap, "nothing changes", reqs="MG-082")
    # 4 the engine cannot be queried
    box, pv = prepared(t, "c01-minimal", "engine")
    snap = box.everything()
    ap = box.apply(seams={"AIBOX_TEST_ENDPOINT": ""})
    t.check(ap.outcome == "failed" and ap.code == "dependency_missing" and ap.exit == 4 and box.unchanged(snap) and not box.migrations.exists(), "without a reachable engine apply ends with dependency_missing (exit 4) before any effect and writes no state", reqs="MG-082", result=ap)
    t.check(pv.outcome == "succeeded", "a preview works without an engine", reqs="MG-082")
    box.apply()
    snap = box.project_tree()
    rb = box.rollback(seams={"AIBOX_TEST_ENDPOINT": ""})
    t.check(rb.outcome == "failed" and rb.code == "dependency_missing" and rb.exit == 4 and box.project_tree() == snap, "rollback ends with dependency_missing too", reqs="MG-082", result=rb)
    # 5 only a journal of the same project counts
    a = case_box(t, "c01-minimal", "proj-one")
    pa = a.preview()
    crash_apply(a, 12)
    o = case_box(t, "c02-full", "proj-two")
    o.state_root = a.state_root
    po = o.preview()
    t.check(po.outcome == "succeeded" and "migration_in_progress" not in po.blockers, "the preview of an unrelated project is not blocked by an interrupted migration of another", reqs="MG-088", result=po)
    t.check(o.apply().outcome == "succeeded", "and its apply succeeds", reqs="MG-088")
    # 6 a journal without a manifest
    for k in (1, 2, 3):
        with t.case("crash %d" % k):
            box, pv = prepared(t, "c01-minimal", "nomanifest%d" % k)
            crash_apply(box, k)
            if box.manifest_doc() is not None:
                t.note("crash_after=%d already holds a manifest: not the case of this step" % k)
                continue
            old = pv.planid
            np_ = box.preview()
            ap = box.apply()
            t.check(np_.outcome == "succeeded" and completed(ap), "a new plan of that project is not blocked", reqs="MG-088", result=np_)
            box2, pv2 = prepared(t, "c01-minimal", "nomanifest-rb%d" % k)
            crash_apply(box2, k)
            rb = box2.rollback(planid=old, digest=pv2.digest)
            t.check(rb.outcome == "failed" and rb.code == "plan_not_found", "the old plan id gives plan_not_found for a rollback", reqs="MG-088", result=rb)
