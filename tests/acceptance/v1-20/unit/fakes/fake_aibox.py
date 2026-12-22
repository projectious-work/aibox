#!/usr/bin/env python3
"""A fake `aibox` for the suite's own tests: the command line of `aibox migrate preview|apply|rollback`, the test seams of
`interfaces.json` testSeams, and the behaviour of the reference model of the specification (scripts/spec/migration_*.py).

    fake_aibox.py FAULTS MODE [aibox arguments...]

FAULTS is a comma list of planted faults ("-" for none); MODE is `normal` (no seams: every AIBOX_TEST_ variable is refused) or
`mgtest`. A planted fault changes what the fake does after (or instead of) the correct behaviour, so that a journey of the
suite must fail on it (negative controls, unit/test_journeys.py). This file is test scaffolding; it is not the product."""

import fcntl
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[5]
sys.dont_write_bytecode = True
sys.path.insert(0, str(REPO / "scripts" / "spec"))

import migration_cases as C  # noqa: E402
import migration_reference as R  # noqa: E402
import migration_run as RUN  # noqa: E402


def usage(msg):
    sys.stderr.write("aibox: usage_error: %s\n" % msg)
    sys.exit(2)


def parse(argv):
    if argv[:1] == ["help"]:
        print("aibox commands: ... migrate preview|apply|rollback ...")
        sys.exit(0)
    if argv[:1] != ["migrate"] or len(argv) < 2 or argv[1] not in ("preview", "apply", "rollback"):
        usage("only `migrate preview|apply|rollback` is faked")
    op, flags, i = argv[1], {}, 2
    allowed = {"preview": {"--project", "--format", "--request-id", "--decisions"},
               "apply": {"--project", "--format", "--request-id", "--decisions", "--plan-id", "--digest", "--yes"},
               "rollback": {"--project", "--format", "--request-id", "--plan-id", "--digest", "--yes"}}[op]
    while i < len(argv):
        a = argv[i]
        if a not in allowed:
            usage("unknown flag or operand %s" % a)
        if a == "--yes":
            flags[a] = True
            i += 1
        else:
            if i + 1 >= len(argv):
                usage("%s needs a value" % a)
            flags[a] = argv[i + 1]
            i += 2
    if flags.get("--format", "json") not in ("human", "json", "yaml"):
        usage("--format must be human, json or yaml")
    if op in ("apply", "rollback") and flags.get("--yes") and not ("--plan-id" in flags and "--digest" in flags):
        if flags.get("--format") == "json":  # AM-22
            print(json.dumps({"schemaVersion": "aibox.operation-result/v1", "operation": "invalid_request", "requestId": flags.get("--request-id", "req-1"),
                              "actors": {"initiator": "cli", "executor": "aibox"}, "outcome": "failed", "changedResources": [], "warnings": [], "evidence": [],
                              "error": {"code": "invalid_input", "category": "invalid_input", "message": "--yes requires --plan-id and --digest", "retryable": False, "nextAction": "edit_configuration"}}))
        usage("--yes requires --plan-id and --digest (reason=usage_error)")
    return op, flags


def pairs(s):
    out = {}
    for item in [x for x in (s or "").split(",") if x]:
        k, _, v = item.partition("=")
        out[k] = v
    return out


def facts_of(env):
    f = {"uid": os.geteuid()}
    if env.get("AIBOX_TEST_KINDS"):
        f["kinds"] = pairs(env["AIBOX_TEST_KINDS"])
    if env.get("AIBOX_TEST_OWNERS"):
        f["owners"] = {k: int(v) for k, v in pairs(env["AIBOX_TEST_OWNERS"]).items()}
    if env.get("AIBOX_TEST_SIZES"):
        f["sizes"] = {k: int(v) for k, v in pairs(env["AIBOX_TEST_SIZES"]).items()}
    if env.get("AIBOX_TEST_UNREADABLE"):
        f["unreadable"] = [x for x in env["AIBOX_TEST_UNREADABLE"].split(",") if x]
    if "AIBOX_TEST_ENDPOINT" in env and env["AIBOX_TEST_ENDPOINT"] == "":
        f["engine"] = "unreachable"
    if env.get("AIBOX_TEST_LOCK_HELD") == "1":
        f["lockHeld"] = True
    if env.get("AIBOX_TEST_FREE_BYTES"):
        f["freeBytes"] = int(env["AIBOX_TEST_FREE_BYTES"])
    if "AIBOX_TEST_CREATE" in env:
        f["create"] = [x for x in env["AIBOX_TEST_CREATE"].split(",") if x]
    return f


def harden_model(root, faults):
    """The rules of verification round 1 that the reference model lacks, so that the baseline of the fake passes."""
    def private(rel, local_env):
        clean = os.path.normpath(rel).lower()
        if clean in (".aibox-local.toml", ".aibox-local.env", os.path.normpath(local_env).lower()) or clean.split("/")[0] in (".aibox-home", ".root"):
            return True
        others = [root / ".aibox-local.toml", root / ".aibox-local.env", root / local_env]
        others += [p for h in (".aibox-home", ".root") for p in (root / h).rglob("*")]
        try:
            return any(p.is_file() and os.path.samefile(p, root / rel) for p in others)
        except OSError:
            return False

    resolve, kind, ignored = R.resolve, R.Src.kind, R.gitignored

    def resolve_private(cfg, lock, findings):
        e = resolve(cfg, lock, findings)
        for k in ("dockerfile_local", "docker_compose_override"):
            if private(e["paths"][k], e["paths"]["local_env"]):
                e["paths"][k] = "__private__"
        return e
    if "private_source_read" not in faults:
        R.resolve = resolve_private
        R.Src.kind = lambda self, rel: "special" if rel == "__private__" else kind(self, rel)
    if "gitignore_model_rule" not in faults:
        def counts(line, rel):
            """As Git: a leading space is part of the pattern, and a pattern with a trailing slash matches directories only."""
            if line.startswith(" "):
                return False
            return not line.rstrip().endswith("/") or any(fnmatch.fnmatchcase(part, line.strip().strip("/")) for part in rel.split("/")[:-1])
        R.gitignored = lambda gi, rel: ignored("\n".join(x for x in gi.splitlines() if counts(x, rel)), rel)
    if "resume_ignores_sources" in faults:
        RUN.resume_changed = lambda *a: False


def put_state(state, rel, data):
    p = state / rel
    for d in (state, p.parent):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
    p.write_text(data)
    p.chmod(0o600)


def put_record(state, request, op, outcome, effects=(), result=None):
    put_state(state, "operations/%s.json" % request, json.dumps({"operationId": request, "operation": "migrate_" + op, "state": outcome,
                                                                 "completedEffects": list(effects), "result": result}))


def stopped_rollback(faults, doc, state, planid, request):
    """A rollback that stops names what it did, in the result and in the record (MG-100, MG-113)."""
    recs = R.segment(R.read_journal(state / "migrations" / planid / "journal.jsonl")[0])
    if "stopped_rollback_says_unchanged" in faults:
        doc["error"]["message"] = "A path is no longer a regular file; nothing was changed."
    effects = []
    if "stopped_rollback_silent" not in faults:
        done = list(dict.fromkeys(r["path"] for r in recs if r["event"] in ("rb_moved", "rb_restored")))
        doc["changedResources"] = done
        effects = [{"resource": p, "action": "restore", "status": "confirmed"} for p in done]
        doc["evidence"] = ["planId " + planid] + ["rolled-back " + r["folder"] for r in recs if r["event"] == "rollback_begin"][-1:]
        doc["evidence"] += ["kept planned %s %s" % (r["path"], r["to"]) for r in recs if r["event"] == "rb_kept"]
        if "stopped_rollback_no_completed_lines" not in faults:
            doc["evidence"] += ["completed restore " + p for p in done]
        if "stopped_rollback_effect_lists" in faults:
            doc["completedEffects"], doc["unknownEffects"] = effects, []
    if "stopped_rollback_record_empty" in faults:
        put_record(state, request, "rollback", "refused")
    else:
        put_record(state, request, "rollback", "refused", effects, doc)


def rejected_call(faults, doc, state):
    """A rejected call touches no record; the planted fault closes the record of a killed run (MG-103)."""
    if "rejected_call_closes_record" in faults and doc.get("error", {}).get("code") in ("plan_not_found", "input_changed"):
        for p in (state / "operations").glob("*.json"):
            rec = json.loads(p.read_text())
            if rec.get("state") == "executing":
                p.write_text(json.dumps({**rec, "state": "partial"}))


def cli_policy(faults, env, root):
    """The CLI asks the runtime that the operator policy names, unless the policy lies in the project."""
    p = Path(env.get("XDG_CONFIG_HOME") or (Path(env["HOME"]) / ".config")) / "aibox/operator-policy.json"
    if p.is_file() and (root not in p.resolve().parents or "policy_in_project_run" in faults):
        subprocess.run([json.loads(p.read_text())["executables"]["runtime"], "info", "--format", "{{.ID}}"], check=False, capture_output=True)


def lock_held(faults, env, root, state):
    """OPC-060: the lock of the key of MG-082, where someone made the file, is honoured."""
    key = "\0".join([str(root), str(root / ".devcontainer/devcontainer.json"), env.get("AIBOX_TEST_ENDPOINT", "")])
    p = state / "locks" / (hashlib.sha256(key.encode()).hexdigest() + ".lock")
    if "no_devcontainer_lock" in faults or not p.is_file():
        return False
    fd = os.open(p, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(fd)
    return False


def refusal(op, code, category, message, state_root, request):
    doc = R.envelope(op, "failed", error=RUN.err(code, category, message, "manual_recovery"), request=request)
    sys.exit(emit(doc, state_root))


def bookkeeping_fault(faults, op, doc, state, request):
    """Entries in the state directory that look like the bookkeeping of operation-core@v1 but are not (AM-21)."""
    def put(rel, data):
        p = state / rel
        for d in (state, p.parent):
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
        p.write_text(data)
        p.chmod(0o600)

    def record(name, outcome):
        put("operations/%s.json" % name, json.dumps({"operationId": name, "operation": "migrate_" + op, "state": outcome}))
    if "preview_locks" in faults and op == "preview":
        put("locks/" + "a" * 64 + ".lock", "")
    if op == "preview" or doc["outcome"] == "succeeded":
        return
    if "state_stray" in faults:
        put("stray", "")
    if "lock_with_content" in faults:
        put("locks/" + "a" * 64 + ".lock", "x")
    if "record_wrong_state" in faults:
        record(request, "succeeded")
    if "record_foreign_id" in faults:
        record("someone-else", doc["outcome"])
    if "record_before_engine" in faults and doc.get("error", {}).get("code") == "dependency_missing":
        record(request, doc["outcome"])


def emit(env_doc, state_root):
    env_doc["actors"]["executor"] = "aibox"  # AM-23
    text = json.dumps(env_doc, indent=2)
    text = text.replace("/STATE", str(state_root))
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
    code = R.exit_class(env_doc)
    return code


def main():
    faults = set(x for x in sys.argv[1].split(",") if x and x != "-")
    mode = sys.argv[2]
    op, flags = parse(sys.argv[3:])
    env = os.environ
    seams = [k for k in env if k.startswith("AIBOX_TEST_")]
    if mode == "normal" and seams and "seams_untagged" not in faults:
        sys.stderr.write("aibox: refused: %s is a test seam of a build with the tag mgtest\n" % seams[0])
        sys.exit(2)
    root = Path(os.path.realpath(flags.get("--project", ".")))
    state_root = Path(env.get("AIBOX_TEST_STATE_ROOT") or env.get("XDG_STATE_HOME") or (Path(env["HOME"]) / ".local/state"))
    state = state_root / "aibox"
    if env.get("AIBOX_TEST_CLOCK"):
        R.OBSERVED_AT = env["AIBOX_TEST_CLOCK"]
    request = flags.get("--request-id", "req-1")
    harden_model(root, faults)
    if op in ("apply", "rollback"):
        if not flags.get("--yes") and "yes_not_required" not in faults:
            refusal(op, "invalid_input", "invalid_input", "--yes is required", state_root, request)
        if (state / "operations").is_file():
            code = "operation_record_unavailable" if "record_code_foreign" in faults else "io_error"
            refusal(op, code, "internal", "The operation record cannot be written.", state_root, request)
        inside = Path(os.path.realpath(state_root))
        inside = inside == root or root in inside.parents
        if inside and op == "apply" and "state_inside_project_allowed" not in faults:
            refusal(op, "invalid_input", "invalid_input", "The state directory lies inside the project.", state_root, request)
        if inside and op == "rollback" and "rollback_state_inside_refused" in faults:
            refusal(op, "invalid_input", "invalid_input", "The state directory lies inside the project.", state_root, request)
        regular = [p for p in (root / "aibox.toml", root / ".devcontainer/devcontainer.json") if p.is_file() and not p.is_symlink()]
        needs_toml = "rollback_needs_toml" in faults and op == "rollback" and root / "aibox.toml" not in regular
        if needs_toml or (op == "rollback" and not regular and "no_lock_refusal" not in faults):
            refusal(op, "io_error", "internal", "The environment lock cannot be taken." if needs_toml else "Put aibox.toml or .devcontainer/devcontainer.json back.", state_root, request)
        if mode == "normal" and "AIBOX_TEST_ENDPOINT" not in env:
            cli_policy(faults, env, root)
    dec = None
    if "--decisions" in flags:
        dp = Path(flags["--decisions"]).resolve()
        dec = Path(flags["--decisions"]).read_text()
        if root.resolve() in dp.parents:
            dec = "{ inside the project: not accepted"  # MG-065: the file shall lie outside the project root
        if os.path.islink(flags["--decisions"]) and "decisions_link_followed" not in faults:
            dec = "{ a link: not followed"
    facts = facts_of(env)
    case = {"root": str(root), "decisions": dec, "facts": facts}
    crash = int(env["AIBOX_TEST_CRASH_AFTER"]) if env.get("AIBOX_TEST_CRASH_AFTER") else None
    torn = env.get("AIBOX_TEST_TORN") == "1"
    io_error = None
    if env.get("AIBOX_TEST_IO_ERROR"):
        n, _, name = env["AIBOX_TEST_IO_ERROR"].partition(":")
        io_error = (int(n), name)
    if "engine_not_checked" in faults:
        facts.pop("engine", None)
    if "lock_ignored" in faults:
        facts.pop("lockHeld", None)
    if op in ("apply", "rollback") and lock_held(faults, env, root, state):
        facts["lockHeld"] = True

    try:
        if op == "preview":
            res = R.plan(root, case, state)
            js = "none"
            if "plan" in res:
                js = R.journal_state(state, res["plan"]["planId"])
            doc = R.preview_result(res, js)
            doc["requestId"] = request
            if "hash_depends_on_clock" in faults and doc.get("inputDigest") and env.get("AIBOX_TEST_CLOCK"):
                import hashlib
                d = "sha256:" + hashlib.sha256((doc["inputDigest"] + env["AIBOX_TEST_CLOCK"]).encode()).hexdigest()
                doc["inputDigest"] = d
                doc["data"]["planId"] = "mg-" + d[7:27]
            if "preview_writes" in faults:
                (root / ".aibox-preview-leak").write_text("x\n")
            bookkeeping_fault(faults, op, doc, state, request)
            if "preview_child" in faults:
                subprocess.run(["docker", "version"], check=False)
            sys.exit(emit(doc, state_root) if "exit_zero_on_refusal" not in faults or doc["outcome"] != "refused" else (emit(doc, state_root) and 0))
        digest = flags.get("--digest")
        planid = flags.get("--plan-id")
        if op == "apply":
            cur = R.plan(root, case, state)
            if "plan" in cur and planid == cur["plan"]["planId"] and digest != cur["plan"]["confirmation"]["digest"] and R.journal_state(state, planid) == "none":
                planid = None  # the plan is the current one and the digest is stale: input_changed (parity case p48), not plan_not_found
            if "apply_ignores_digest" in faults:
                pl = R.plan(root, case, state)
                if "plan" in pl:
                    digest = pl["plan"]["confirmation"]["digest"]
                    planid = pl["plan"]["planId"]
            doc, run = RUN.apply_op(root, case, state, digest, planid=planid, crash_after=crash, torn=torn, io_error=io_error, request=request)
            if "overwrite_edit" in faults and doc.get("data") and any(c["code"] == "changed_during_apply" for c in doc["data"]["conflicts"]):
                pl = R.plan(root, case, state)
                for rel, text in pl.get("_texts", {}).items():
                    (root / rel).write_text(text)
            pid = (doc.get("data") or {}).get("planId")
            mdir = state / "migrations" / (pid or "none")
            post_apply(faults, doc, root, state, mdir, crash)
        else:
            doc, run = RUN.rollback_op(root, state, planid, digest, project_root=str(root), case=case, crash_after=crash, torn=torn, io_error=io_error, request=request)
            post_rollback(faults, doc, root, state, planid)
            if doc.get("error", {}).get("code") == "migration_conflict":
                stopped_rollback(faults, doc, state, planid, request)
        rejected_call(faults, doc, state)
        doc["requestId"] = request
        bookkeeping_fault(faults, op, doc, state, request)
        code = emit(doc, state_root)
        if "wrong_exit_class" in faults and code == 6:
            code = 1
        if "exit_zero_on_refusal" in faults and doc["outcome"] == "refused":
            code = 0
        sys.exit(code)
    except RUN.Crash:
        if (state / "migrations").is_dir():
            put_record(state, request, op, "executing")
        sys.stdout.flush()
        os._exit(137)


def post_apply(faults, doc, root, state, mdir, crash):
    ok = doc["outcome"] in ("succeeded", "no_change")
    if "no_backup" in faults and doc["outcome"] == "succeeded":
        shutil.rmtree(mdir / "backup", ignore_errors=True)
    if "leak_canary" in faults and doc["outcome"] == "succeeded":
        with open(mdir / "manifest.json", "a") as fh:
            fh.write("\n" + C.CANARY_ENV + "\n")
    if "secret_written" in faults and doc["outcome"] == "succeeded":
        with open(root / ".devcontainer/devcontainer.json", "a") as fh:
            fh.write("\n// " + C.CANARY_TEAM + "\n")
    if "tmp_left" in faults and ok:
        (root / ".devcontainer/.x.aibox-tmp").write_text("x")
    if "private_in_project" in faults and doc["outcome"] == "succeeded" and (mdir / "private").is_dir():
        shutil.copytree(mdir / "private", root / ".devcontainer/private-leak")
    if "mode_lost" in faults and doc["outcome"] == "succeeded" and (root / ".gitignore").is_file():
        (root / ".gitignore").chmod(0o644)
    if "starts_child" in faults and doc["outcome"] == "succeeded":
        subprocess.run(["docker", "version"], check=False)
    if "repeat_not_noop" in faults and doc["outcome"] == "no_change":
        (root / ".devcontainer/again").write_text("x\n")
    if "state_perms" in faults and mdir.is_dir():
        for p in [mdir, *mdir.rglob("*")]:
            p.chmod(0o777 if p.is_dir() else 0o666)
    if "journal_bad_crc" in faults and (mdir / "journal.jsonl").is_file():
        b = (mdir / "journal.jsonl").read_bytes().split(b"\n")
        if len(b) > 2:
            parts = b[1].split(b" ", 2)
            if len(parts) == 3:
                b[1] = parts[0] + b" 00000000 " + parts[2]
                (mdir / "journal.jsonl").write_bytes(b"\n".join(b))


def post_rollback(faults, doc, root, state, planid):
    if doc["outcome"] == "succeeded" and "restored_not_named" not in faults:
        recs = R.segment(R.read_journal(state / "migrations" / planid / "journal.jsonl")[0])
        doc["changedResources"] = sorted(set(doc.get("changedResources", [])) | {r["path"] for r in recs if r["event"] == "rb_restored"})
    if "rollback_drops_kept" in faults and doc["outcome"] == "succeeded":
        shutil.rmtree(state / "migrations" / planid / "rolled-back", ignore_errors=True)
    if "rollback_deletes_user_file" in faults and doc["outcome"] == "succeeded":
        for p in (root / "README.md",):
            if p.exists():
                p.unlink()


if __name__ == "__main__":
    main()
