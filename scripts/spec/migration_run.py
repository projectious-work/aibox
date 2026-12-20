"""Reference model of the apply and the rollback of v0-migration@v1 (the operations behind `migrate_apply` and `migrate_rollback`).

Both run over real directories (the project and the operator state). Every durable effect is counted so that the checker can stop the model after any of
them (`crash_after`), with a torn write (`torn`), or fail it with an I/O error (`io_error`), and then resume or roll back.
Rules: a journal line carries its length and a checksum; a torn last line is cut before anything is appended; a temporary file has an exclusive name that the
journal records before the file exists, and only such recorded names are ever removed; before a file is replaced the current file is compared with the state
in the plan; nothing is deleted by the rollback (a file is first copied into `rolled-back/<time>/` of the migration state, verified, then moved away).
"""
import errno
import hashlib
import json
import os
import stat
from pathlib import Path

import migration_reference as R
from migration_reference import canon, finding, pretty, sha

ERRNO = {"ENOSPC": errno.ENOSPC, "EIO": errno.EIO, "EACCES": errno.EACCES}


class Crash(Exception):
    pass


class Stopped(Exception):
    """The apply stopped without changing anything it must not: a file differs from the plan (carries the path)."""


class Refused(Exception):
    def __init__(self, code, message, findings=None, next_action="inspect_operation"):
        self.code, self.message, self.findings, self.next_action = code, message, findings or [], next_action


class Run:
    def __init__(self, root, state, pl, texts, private, crash_after=None, torn=False, io_error=None, hook=None):
        self.hook = hook
        self.root, self.state, self.pl, self.texts, self.private = Path(root), Path(state), pl, texts, private
        self.crash_after, self.torn, self.io_error, self.n = crash_after, torn, io_error, 0
        self.mdir = self.state / "migrations" / pl["planId"]
        self.jpath = self.mdir / "journal.jsonl"
        self.clock = 0
        self.completed, self.unknown = [], []
        self.all = []

    # ------------------------------------------------------------ effects and the journal
    def tick(self):
        if self.io_error is not None and self.n == self.io_error[0]:
            raise OSError(ERRNO[self.io_error[1]], os.strerror(ERRNO[self.io_error[1]]))
        if self.crash_after is not None and self.n >= self.crash_after:
            return True
        self.n += 1
        return False

    def now(self):
        self.clock += 1
        return f"2026-12-20T12:{self.clock // 60:02d}:{self.clock % 60:02d}Z"

    def open_journal(self):
        """Read the journal; cut a torn tail (a crash during an append) before anything is appended; a damaged line with valid lines after it is not repairable."""
        recs, good, damaged = R.read_journal(self.jpath)
        if damaged:
            raise Refused("recovery_required", "The journal is damaged in the middle; resume is not possible.", next_action="manual_recovery")
        if self.jpath.is_file() and self.jpath.stat().st_size != good:
            with open(self.jpath, "r+b") as f:
                f.truncate(good)
                f.flush()
                os.fsync(f.fileno())
        self.all = recs
        self.clock = len(recs)

    def seg(self):
        """The records of the current run: since the last `begin`; empty after a finished rollback (the plan can then be applied again)."""
        recs = R.segment(self.all)
        return [] if recs and recs[-1]["event"] == "rollback_done" else recs

    def jappend(self, event, **kw):
        if self.tick():
            if self.torn:
                self.mdir.mkdir(parents=True, exist_ok=True, mode=0o700)
                line = R.jline({"seq": len(self.all) + 1, "event": event, "at": self.now(), **kw}).encode()
                fd = os.open(self.jpath, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                with os.fdopen(fd, "ab") as f:
                    f.write(line[: len(line) // 2])
            raise Crash()
        rec = {"seq": len(self.all) + 1, "event": event, "at": self.now(), **kw}
        self.mdir.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.jpath, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "ab") as f:
            f.write(R.jline(rec).encode())
            f.flush()
            os.fsync(f.fileno())
        self.all.append(rec)

    # ------------------------------------------------------------ files
    def scope_root(self, scope):
        return self.root if scope == "project" else self.state

    def token(self):
        t = 0
        while True:
            tok = hashlib.sha256(f"{self.pl['planId']}:{len(self.all)}:{t}".encode()).hexdigest()[:16]
            t += 1
            yield tok

    def mkdirs(self, d, stop):
        need = []
        while not d.exists() and d != stop:
            need.append(d)
            d = d.parent
        for p in reversed(need):
            if self.tick():
                raise Crash()
            p.mkdir(mode=0o700 if self.scope_of(p) == "state" else 0o755)

    def scope_of(self, p):
        try:
            Path(p).relative_to(self.state)
            return "state"
        except ValueError:
            return "project"

    def mk_temp(self, final, data, mode):
        """A temporary file next to `final`: an exclusive random name, recorded in the journal before it exists, created with O_EXCL."""
        scope = self.scope_of(final)
        self.mkdirs(final.parent, self.scope_root(scope))
        for tok in self.token():
            tmp = final.parent / f".{final.name}.{tok}.aibox-tmp"
            if not os.path.lexists(tmp):
                break
        self.jappend("tmp", path=tmp.relative_to(self.scope_root(scope)).as_posix(), scope=scope)
        if self.tick():
            if self.torn:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(data[: len(data) // 2])
            raise Crash()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        return tmp

    def state_write(self, final, data, mode=0o600):
        tmp = self.mk_temp(final, data, mode)
        if self.tick():
            raise Crash()
        os.replace(tmp, final)

    def cleanup_temps(self):
        """Remove the temporary files that the journal names and nothing else."""
        for r in self.seg():
            if r["event"] == "tmp":
                p = self.scope_root(r["scope"]) / r["path"]
                try:
                    m = os.lstat(p).st_mode
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(m):
                    if self.tick():
                        raise Crash()
                    os.unlink(p)

    def cur(self, rel):
        p = self.root / rel
        try:
            m = os.lstat(p).st_mode
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(m):
            return "other"
        return sha(p.read_bytes())

    # ------------------------------------------------------------ apply
    def outs(self):
        return [o for o in self.pl["outputs"] if o["action"] in ("create", "replace")]

    def apply(self, free_bytes=None):
        self.open_journal()
        recs = self.seg()
        if recs and any(r["event"] == "committed" for r in recs):
            return "no_change"
        outs = self.outs()
        if not recs:
            need = 2 * sum(len(self.texts[o["path"]]) for o in outs) + sum(len(t) for t in self.private.values()) + 4096
            if free_bytes is not None and free_bytes < need:
                raise OSError(errno.ENOSPC, "not enough space before the first change")
        done = {(r["event"], r.get("path")) for r in recs}
        if not recs:
            self.jappend("begin", planDigest=self.pl["confirmation"]["digest"])
        if not (self.mdir / "manifest.json").is_file():
            self.state_write(self.mdir / "manifest.json", pretty(self.pl).encode())
        self.cleanup_temps()
        for o in outs:  # backups first: the originals are safe before the first output is touched
            if o["action"] == "replace" and ("backup", o["path"]) not in done:
                cur = self.cur(o["path"])
                if cur != o["before"]:
                    raise Stopped(o["path"])
                data = (self.root / o["path"]).read_bytes()
                self.state_write(self.mdir / "backup" / o["path"], data)
                self.jappend("backup", path=o["path"], sha256=sha(data), mode="0%o" % ((self.root / o["path"]).stat().st_mode & 0o777))
        for p in self.pl["privateOutputs"]:
            if not (self.mdir / p["path"]).is_file():
                self.state_write(self.mdir / p["path"], self.private[p["path"]].encode())
        staged = {}
        for o in outs:
            if self.cur(o["path"]) == o["sha256"]:
                continue
            tmp = self.mk_temp(self.root / o["path"], self.texts[o["path"]].encode(), int(o["mode"], 8))
            staged[o["path"]] = tmp
            self.jappend("staged", path=o["path"], sha256=o["sha256"])
        R_validate(self.pl, self.texts)
        if ("validated", None) not in done:
            self.jappend("validated")
        for o in outs:
            if self.hook:
                self.hook(o["path"])  # a test edits a file here: after staging, directly before the comparison
            cur = self.cur(o["path"])
            if cur == o["sha256"]:
                continue
            ok = cur is None if o["action"] == "create" else cur == o["before"]
            if cur == "other" or not ok:
                self.cleanup_temps()
                raise Stopped(o["path"])
            tmp, tgt = staged[o["path"]], self.root / o["path"]
            if self.tick():
                raise Crash()
            self.unknown = [{"resource": o["path"], "action": "activate", "status": "unknown"}]
            if o["action"] == "create":
                try:
                    os.link(tmp, tgt)
                except FileExistsError:
                    self.cleanup_temps()
                    raise Stopped(o["path"])
                if self.tick():
                    raise Crash()
                os.unlink(tmp)
            else:
                os.replace(tmp, tgt)
            self.unknown = []
            self.completed.append({"resource": o["path"], "action": "activate", "status": "confirmed"})
            self.jappend("activated", path=o["path"], sha256=o["sha256"])
        for o in outs:
            assert self.cur(o["path"]) == o["sha256"]
        self.jappend("verified")
        self.jappend("committed")
        return "succeeded"

    # ------------------------------------------------------------ rollback
    def backups(self):
        return {r["path"]: r for r in self.seg() if r["event"] == "backup"}

    def verify_backups(self):
        """Before the first change: every backup record names an intact file, and every replaced output has one."""
        bad = []
        bk = self.backups()
        for path, r in bk.items():
            f = self.mdir / "backup" / path
            if not f.is_file() or sha(f.read_bytes()) != r["sha256"]:
                bad.append(path)
        for o in self.outs():
            if o["action"] == "replace" and o["path"] not in bk and self.cur(o["path"]) != o["before"]:
                bad.append(o["path"])
        return sorted(set(bad))

    def rollback(self):
        self.open_journal()
        recs = self.seg()
        if not recs:
            return {"outcome": "no_change", "kept": [], "folder": None}
        if recs[-1]["event"] == "rollback_done":
            return {"outcome": "no_change", "kept": [], "folder": None}
        bad = self.verify_backups()
        if bad:
            raise Refused("recovery_required", f"{len(bad)} backup(s) are missing or differ from their record; nothing was changed.",
                          [finding("destination_unsafe", "backup unusable", p, "state") for p in bad], "manual_recovery")
        begun = [r for r in recs if r["event"] == "rollback_begin"]
        self.cleanup_temps()
        if begun:
            folder = begun[-1]["folder"]
        else:
            folder = f"rolled-back/{self.now().replace(':', '')}"
            self.jappend("rollback_begin", folder=folder)
        kept = []
        bk = self.backups()
        for o in self.outs():
            cur = self.cur(o["path"])
            tgt = self.root / o["path"]
            if cur == "other":
                raise Refused("migration_conflict", "A path is no longer a regular file; nothing more was changed.", [finding("destination_unsafe", "not a regular file", o["path"], "dest:" + o["path"])])
            if o["action"] == "replace" and cur == o["before"]:
                continue
            if cur is not None:  # the file that the migration created or that changed afterwards: kept, verified, then moved away
                dst = self.mdir / folder / o["path"]
                data = tgt.read_bytes()
                if not (dst.is_file() and sha(dst.read_bytes()) == sha(data)):
                    self.state_write(dst, data)
                    self.jappend("rb_kept", path=o["path"], to=f"{folder}/{o['path']}", sha256=sha(data))
                if sha(dst.read_bytes()) != sha(data):
                    raise Refused("postcondition_failed", "The kept copy differs.")
                if self.tick():
                    raise Crash()
                os.unlink(tgt)
                kept.append({"path": o["path"], "state": "planned" if cur == o["sha256"] else "edited"})
                self.jappend("rb_moved", path=o["path"])
            if o["action"] == "replace":
                data = (self.mdir / "backup" / o["path"]).read_bytes()
                tmp = self.mk_temp(tgt, data, int(bk[o["path"]]["mode"], 8))
                if self.tick():
                    raise Crash()
                try:
                    os.link(tmp, tgt)
                except FileExistsError:
                    self.cleanup_temps()
                    raise Refused("migration_conflict", "A file appeared during the rollback; nothing more was changed.", [finding("destination_exists", "appeared", o["path"], "dest:" + o["path"])])
                if self.tick():
                    raise Crash()
                os.unlink(tmp)
                self.jappend("rb_restored", path=o["path"], sha256=o["before"])
        self.jappend("rollback_done")
        return {"outcome": "succeeded", "kept": kept, "folder": folder}


def R_validate(pl, texts):
    for o in pl["outputs"]:
        if o["action"] in ("create", "replace") and o["kind"] == "definition":
            d = json.loads(texts[o["path"]])
            errs = list(R.CUSTOM_V.iter_errors(d["customizations"]["aibox"]))
            assert not errs, errs[0].message
            assert "build" in d and "image" not in d


# ------------------------------------------------------------------ the operations
def err(code, category, message, next_action, retryable=False):
    return {"code": code, "category": category, "message": message, "retryable": retryable, "nextAction": next_action}


def lock_refusal(case, op, request):
    if case.get("facts", {}).get("lockHeld"):
        return R.envelope(op, "refused", error=err("busy", "incompatible", "The environment lock is held by another operation.", "inspect_environment", True), request=request)
    return None


def io_failure(op, ex, run, pl, request):
    code = "no_space" if ex.errno == errno.ENOSPC else "io_error"
    done = run.completed
    if done:
        return R.envelope(op, "partial", pl, err(code, "partial_failure", f"{ex.strerror}; {len(done)} change(s) were made.", "inspect_operation"), request=request,
                          changed=[d["resource"] for d in done], completed=done, unknown=run.unknown)
    return R.envelope(op, "failed", pl, err(code, "internal", f"{ex.strerror}; no project file was changed.", "manual_recovery" if code == "io_error" else "inspect_environment"), request=request)


def resume_changed(manifest, now, root):
    """A resume holds when the sources, the decisions and the content of every output are those of the confirmed plan. An output that is already in its planned
    state is progress, not a change (and the plan of the changed project no longer lists it): every other file is compared directly before its rename."""
    outs = {o["path"] for o in manifest["outputs"]}
    keep = lambda pl: [f for f in pl["source"]["files"] if f["path"] not in outs]
    if keep(manifest) != keep(now) or manifest["decisions"] != now["decisions"] or manifest["privateOutputs"] != now["privateOutputs"]:
        return True
    new = {o["path"]: o for o in now["outputs"]}
    probe = Run(root, "/nonexistent", manifest, {}, {})
    for o in manifest["outputs"]:
        n = new.get(o["path"])
        if (n is not None and n["sha256"] != o["sha256"]) or (n is None and probe.cur(o["path"]) != o["sha256"]):
            return True
    return any(path not in outs for path in new)


def apply_op(root, case, state, digest, planid=None, crash_after=None, torn=False, io_error=None, hook=None, request="req-2"):
    """`migrate_apply`: (envelope, run or None). A crash raises Crash after the durable effects it counted."""
    op = "migrate_apply"
    busy = lock_refusal(case, op, request)
    if busy:
        return busy, None
    res = R.plan(root, case, state)
    if "error" in res:
        return R.envelope(op, "failed", error=res["error"], request=request), None
    p = res["plan"]
    pid = "mg-" + digest[7:27]
    if planid is not None and planid != pid:
        return R.envelope(op, "failed", error=err("plan_not_found", "invalid_input", "No plan with that identifier is recorded for this project.", "inspect_operation"), request=request), None
    js = R.journal_state(state, pid)
    if js == "damaged":
        return R.envelope(op, "refused", p, err("recovery_required", "incompatible", "The journal of this plan is damaged.", "manual_recovery"), request=request), None
    mp = Path(state) / "migrations" / pid / "manifest.json"
    resuming = js in ("in_progress", "committed")
    if js == "rolling_back":
        return R.envelope(op, "refused", p, err("recovery_required", "incompatible", "A rollback of this plan is in progress; finish it first.", "inspect_operation"), request=request), None
    if resuming and mp.is_file():
        manifest = json.loads(mp.read_text())
        if js == "committed":
            bad = [o["path"] for o in manifest["outputs"] if o["action"] in ("create", "replace") and Run(root, state, manifest, {}, {}).cur(o["path"]) != o["sha256"]]
            if bad:
                return R.envelope(op, "refused", manifest, err("migration_conflict", "incompatible", f"{len(bad)} migrated file(s) changed after the migration.", "edit_configuration"),
                                  conflicts=[finding("changed_during_apply", "differs from the plan", x, "dest:" + x) for x in bad], request=request), None
            return R.envelope(op, "no_change", manifest, activated=True, request=request), None
        if resume_changed(manifest, p, root):
            return R.envelope(op, "failed", error=err("input_changed", "invalid_input", "A source file changed since the plan; the plan cannot be resumed.", "edit_configuration"), request=request), None
        plan_doc = manifest
    else:
        if digest != p["confirmation"]["digest"]:
            return R.envelope(op, "failed", error=err("input_changed", "invalid_input", "The confirmed digest differs from the plan of the current sources.", "edit_configuration"), request=request), None
        if p["counts"]["blockers"]:
            code = "recovery_required" if any(f["code"] == "migration_in_progress" for f in p["findings"]) else "migration_conflict"
            return R.envelope(op, "refused", p, err(code, "incompatible", f"The plan has {p['counts']['blockers']} blocking finding(s).", "inspect_operation" if code == "recovery_required" else "edit_configuration"), request=request), None
        if not p["counts"]["create"] and not p["counts"]["replace"] and not p["privateOutputs"]:
            return R.envelope(op, "no_change", p, activated=True, request=request), None
        plan_doc = p
    run = Run(root, state, plan_doc, res["_texts"], res["_private"], crash_after, torn, io_error, hook)
    try:
        r = run.apply(case.get("facts", {}).get("freeBytes"))
    except Stopped as s:
        return R.envelope(op, "refused", plan_doc, err("migration_conflict", "incompatible", "A file differs from the plan; nothing was overwritten. Resume after you restore it, or roll back.", "inspect_operation"),
                          conflicts=[finding("changed_during_apply", "differs from the plan", str(s), "dest:" + str(s))], request=request), run
    except Refused as x:
        return R.envelope(op, "refused", plan_doc, err(x.code, "incompatible", x.message, x.next_action), conflicts=x.findings, request=request), run
    except OSError as ex:
        return io_failure(op, ex, run, plan_doc, request), run
    return R.envelope(op, r, plan_doc, activated=True, request=request, changed=[c["resource"] for c in run.completed], completed=run.completed or None, evidence=[f"planId {plan_doc['planId']}"]), run


def rollback_op(root, state, planid, digest, project_root="/ROOT", case=None, crash_after=None, torn=False, io_error=None, request="req-3"):
    """`migrate_rollback`: refuses a wrong plan id, digest or project root before any effect."""
    op = "migrate_rollback"
    busy = lock_refusal(case or {}, op, request)
    if busy:
        return busy, None
    mp = Path(state) / "migrations" / planid / "manifest.json"
    if not mp.is_file():
        return R.envelope(op, "failed", error=err("plan_not_found", "invalid_input", "No plan with that identifier is recorded for this project.", "inspect_operation"), request=request), None
    pl = json.loads(mp.read_text())
    if pl["source"]["root"] != project_root:
        return R.envelope(op, "failed", error=err("plan_not_found", "invalid_input", "The plan belongs to another project root.", "inspect_operation"), request=request), None
    if digest != pl["confirmation"]["digest"]:
        return R.envelope(op, "failed", error=err("input_changed", "invalid_input", "The expected digest differs from the recorded plan.", "inspect_operation"), request=request), None
    if R.journal_state(state, planid) == "damaged":
        return R.envelope(op, "refused", pl, err("recovery_required", "incompatible", "The journal of this plan is damaged.", "manual_recovery"), request=request), None
    run = Run(root, state, pl, {}, {}, crash_after, torn, io_error)
    try:
        r = run.rollback()
    except Refused as x:
        return R.envelope(op, "refused", pl, err(x.code, "incompatible", x.message, x.next_action), conflicts=x.findings, request=request), run
    except OSError as ex:
        return io_failure(op, ex, run, pl, request), run
    if r["outcome"] == "no_change":
        return R.envelope(op, "no_change", pl, request=request), run
    infos = [finding("kept_in_rolled_back", k["state"], k["path"], "plan") for k in r["kept"]]
    ev = [f"planId {pl['planId']}", f"rolled-back {r['folder']}"] + [f"kept {k['state']} {k['path']}" for k in r["kept"]]
    return R.envelope(op, "succeeded", pl, conflicts=infos, request=request, evidence=ev, changed=[k["path"] for k in r["kept"]]), run
