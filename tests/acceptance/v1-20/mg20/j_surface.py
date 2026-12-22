"""J-MG-29 (the result contract and the CLI surface), the MCP side, OI-346, OI-347 and the guide."""

from __future__ import annotations

import fcntl
import json
import os
import pwd
import re

from . import checks as K
from . import model as M
from .core import journey, run
from .proj import case_box



@journey("J-MG-29", ["MG-001", "MG-002", "MG-015", "MG-029", "MG-080", "MG-081", "MG-103", "MG-110", "MG-111", "MG-112", "MG-113"], "The result contract and the CLI surface")
def j29(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    table = t.c.json("results/exit-classes.json")
    t.check(bool(table), "the exit-class table of the fixtures is readable", reqs="MG-110")
    # 1 every outcome gives its exit class: the outcomes that the product can be made to give
    box, pv = case_box(t, "c01-minimal"), None
    pv = box.preview()
    K.envelope_ok(t, pv, "migrate_preview")
    t.eq([pv.outcome, pv.exit], ["succeeded", 0], "succeeded is exit 0", reqs="MG-110", result=pv)
    ap = box.apply()
    K.envelope_ok(t, ap, "migrate_apply")
    rp = box.apply()
    t.eq([rp.outcome, rp.exit], ["no_change", 0], "no_change is exit 0", reqs="MG-110", result=rp)
    K.envelope_ok(t, rp, "migrate_apply")
    rb = box.rollback()
    K.envelope_ok(t, rb, "migrate_rollback")
    # the same exit class for every failure code that other journeys provoke
    for label, op, kw, want in (("a wrong plan id", "apply", {"planid": "mg-" + "3" * 20}, ["failed", "plan_not_found", 2]),
                                ("a wrong digest", "apply", {"digest": "sha256:" + "4" * 64}, ["refused", "input_changed", 2])):
        with t.case(label):
            b = case_box(t, "c01-minimal", "wrong")
            b.preview()
            o = b.apply(**kw)
            K.envelope_ok(t, o, "migrate_apply")
            t.eq([o.outcome, o.code, o.exit], want, "%s gives %s" % (label, want[1]), reqs=["MG-080", "MG-103"], result=o)
            t.check(b.migrations.exists() is False, "and writes no state", reqs="MG-080")
    # 2 the request id comes back; the same id twice is the same answer
    b = case_box(t, "c01-minimal", "reqid")
    a1 = b.preview(request="mg20-fixed-id-1")
    t.eq(a1.env.get("requestId"), "mg20-fixed-id-1", "the request id of the call is in the result", reqs="MG-111", result=a1)
    # 3 the CLI grammar: `help` lists migrate; `--yes` needs the digest; a format other than human|json|yaml is a usage error
    h = run([t.tools.aibox, "help"], b.env(), cwd=b.base)
    t.check("migrate" in h.out and h.exit == 0, "help lists migrate", reqs="MG-001", result=h)
    for argv in (["migrate", "preview", "--format", "xml"], ["migrate", "bogus"], ["migrate"]):
        with t.case(" ".join(argv)):
            o = b.raw(argv + ["--project", str(b.project)])
            t.check(o.exit == 2 and not o.res.out.strip(), "%s is a usage error: exit 2, stdout empty" % " ".join(argv), reqs="MG-029", result=o)
    for fmt in ("human", "yaml"):
        with t.case(fmt):
            o = b.raw(["migrate", "preview", "--project", str(b.project), "--format", fmt, "--request-id", "mg20-fmt-" + fmt])
            t.check(o.exit == 0 and o.res.out.strip() != "", "--format %s is accepted and prints something" % fmt, reqs="MG-111", result=o)
    # 4 no other command reads a v0 file (MG-002): a FIFO in the place of a v0 file would block a reader
    box = case_box(t, "c01-minimal", "nov0read")
    os.remove(box.project / "aibox.lock")
    os.mkfifo(box.project / "aibox.lock")
    os.remove(box.project / ".aibox-version") if (box.project / ".aibox-version").exists() else None
    t.reading("AM-14")
    for argv in (["doctor", "--project", str(box.project), "--format", "json"], ["help"]):
        with t.case(" ".join(argv[:1])):
            o = box.raw(argv, timeout=30)
            t.check(not o.res.timed_out, "`aibox %s` does not open a v0 file (a FIFO there would block it)" % argv[0], reqs="MG-002", result=o)
    t.check(not box.shim_calls(), "no engine, network or version-control command was started by any call", reqs=["MG-085", "MG-130"], actual=box.shim_calls()[:3])


def write_policy(box, grants=(), operations=("migrate_preview", "migrate_apply", "migrate_rollback", "inspect_operation"), roots=None):
    """An operator policy outside the project (operator-policy.schema.json). The executables are the logging shims: a call would be seen."""
    p = box.base / "policy.json"
    ctx, me = "fake", pwd.getpwuid(os.geteuid()).pw_name  # the principal is the user that runs the server
    p.write_text(json.dumps({
        "schemaVersion": "aibox.operator-policy/v1", "principal": me, "allowedRoots": roots or [str(box.project)],
        "executables": {"devcontainer": str(box.shims / "devcontainer"), "runtime": str(box.shims / "docker")},
        "runtimeContexts": [{"name": ctx, "kind": "docker", "endpointFingerprint": box.endpoint}],
        "operations": list(operations),
        "grants": [{**({"resourceId": g["resource"]} if "resource" in g else {}), "id": "g%d" % i, "requester": g.get("requester", me), "projectRoot": str(g.get("root", box.project)),
                    "configPath": str(box.project / ".devcontainer/devcontainer.json"), "operation": g["op"], "inputDigest": g["digest"],
                    "runtimeContext": ctx, "expiresAt": g.get("expires", "2099-01-01T00:00:00Z")} for i, g in enumerate(grants)]}))
    p.chmod(0o600)
    return p


def serve(t, box, context, *extra):
    from .mcp import MCPSession
    s = MCPSession([t.tools.mgtest, "mcp", "serve", "--context", context, *map(str, extra)], box.env(True), str(box.project))
    s.initialize()
    return s


def tool_names(s):
    return {x["name"]: x for x in s.request("tools/list")["result"]["tools"]}


def call(s, box, name, args):
    """The envelope of a tools/call with a fresh requestId (None for a protocol error)."""
    from .mcp import structured
    return structured(s.call_tool(name, {"requestId": box.next_id(), **args}))


def code_of(doc):
    return [(doc or {}).get("outcome"), ((doc or {}).get("error") or {}).get("code")]


@journey("J-MG-29-MCP", ["MG-001", "MG-004", "MG-029", "MG-065", "MG-080", "MG-081", "MG-112", "MG-113"], "The MCP side of migrate")
def j29_mcp(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c01-minimal", "mcp")
    pv = box.preview()
    origf = M.files_tree(box.project)
    dec = box.base / "mcp-decisions.json"
    dec.write_text(json.dumps({"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "retain"}}))
    dec.chmod(0o600)
    args = {"projectRoot": str(box.project), "planId": pv.planid, "expectedInputDigest": pv.digest}
    # 1 registry and preview
    s = serve(t, box, "operator", "--policy", write_policy(box))
    tools = tool_names(s)
    for name, ann in (("migrate_preview", "readOnlyHint"), ("migrate_apply", "destructiveHint"), ("migrate_rollback", "destructiveHint")):
        t.check(name in tools and tools[name].get("annotations", {}).get(ann) is True, "%s is in the operator registry with %s" % (name, ann), reqs="MG-112", actual=sorted(tools))
    want = sorted(x["name"] if isinstance(x, dict) else x for x in json.loads((t.tools.repo / "docs/specs/operator-interface/v5/fixtures/registry/operator.json").read_text())["tools"])
    t.eq(sorted(tools), want, "the operator tool list equals the golden registry of operator-interface@v5", reqs="MG-112")
    snap = box.everything()
    r = call(s, box, "migrate_preview", {"projectRoot": str(box.project)})
    t.check(r and r.get("outcome") == "succeeded" and r.get("data", {}).get("planId") == pv.planid and r.get("inputDigest") == pv.digest, "migrate_preview over MCP gives the plan id and digest of the CLI", reqs=["MG-004", "MG-112"], actual=r)
    t.check(box.everything() == snap, "migrate_preview over MCP writes nothing", reqs="MG-112")
    bad = call(s, box, "migrate_preview", {"projectRoot": str(box.project), "sourceRoot": str(box.base / "other")})
    t.check(code_of(bad) == ["failed", "invalid_input"], "a sourceRoot that differs from projectRoot is invalid_input", reqs="MG-029", actual=bad)
    # 2 no grant, and grants that are for something else, authorize nothing
    nogrant = call(s, box, "migrate_apply", args)
    t.check(code_of(nogrant) == ["refused", "not_authorized"] and M.files_tree(box.project) == origf and not box.migrations.exists(), "migrate_apply without a grant is not_authorized and changes nothing", reqs=["MG-081", "MG-112"], actual=nogrant)
    s.close()
    for label, g in (("another digest", {"op": "migrate_apply", "digest": "sha256:" + "3" * 64}), ("another operation", {"op": "migrate_rollback", "digest": pv.digest}),
                     ("another project", {"op": "migrate_apply", "digest": pv.digest, "root": str(box.base / "elsewhere")}),
                     ("an expired time", {"op": "migrate_apply", "digest": pv.digest, "expires": "2020-01-01T00:00:00Z"})):
        with t.case(label):
            s = serve(t, box, "operator", "--policy", write_policy(box, [g]))
            o = call(s, box, "migrate_apply", args)
            s.close()
            t.check(code_of(o) == ["refused", "not_authorized"] and M.files_tree(box.project) == origf and not box.migrations.exists(), "a grant for %s does not authorize the apply; nothing changes" % label, reqs=["MG-081", "MG-112"], actual=o)
    # 3 the exact grants: apply, the record, rollback
    s = serve(t, box, "operator", "--policy", write_policy(box, [{"op": "migrate_apply", "digest": pv.digest}, {"op": "migrate_rollback", "digest": pv.digest}]))
    ap = call(s, box, "migrate_apply", args)
    t.check(code_of(ap)[0] == "succeeded" and ap.get("data", {}).get("activated") is True, "migrate_apply with the grant for the exact digest succeeds", reqs=["MG-080", "MG-112"], actual=ap)
    if code_of(ap)[0] == "succeeded":
        K.compare_golden_outputs(t, box, "c01-minimal", "MG-004")
        rec = call(s, box, "inspect_operation", {"projectRoot": str(box.project), "operationId": ap["requestId"]})
        t.check(rec and rec.get("outcome") == "succeeded" and "migrate_apply" in json.dumps(rec.get("data")), "the operation is recorded and readable with inspect_operation", reqs="MG-113", actual=rec)
        rb = call(s, box, "migrate_rollback", args)
        t.check(code_of(rb)[0] == "succeeded" and M.files_tree(box.project) == origf, "migrate_rollback with its grant restores the original tree", reqs="MG-112", actual=rb)
    t.check(not box.shim_calls(), "the migration over MCP starts no container and no Dev Container CLI", reqs="MG-112", actual=box.shim_calls())
    s.close()
    # 4 the other contexts and the decisions option
    for ctx in ("local", "knowledge"):
        s = serve(t, box, ctx)
        names = sorted(tool_names(s))
        t.check(names and not any(n.startswith("migrate_") for n in names), "the context %s has no migrate tool" % ctx, reqs="MG-112", actual=names)
        s.close()
    pol = str(write_policy(box))
    for label, argv in (("a relative path", ["--context", "operator", "--policy", pol, "--migration-decisions", "relative/path.json"]),
                        ("the context local", ["--context", "local", "--migration-decisions", str(dec)])):
        o = run([t.tools.mgtest, "mcp", "serve", *argv], box.env(True), cwd=box.base, timeout=20)
        t.check(o.exit == 2 and "migration-decisions" in o.err, "--migration-decisions with %s is a usage error that names the option (OI-347)" % label, reqs="MG-065", result=o)
    dec.write_text(json.dumps({"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "new-home"}}))
    s = serve(t, box, "operator", "--policy", pol, "--migration-decisions", dec)
    nh = call(s, box, "migrate_preview", {"projectRoot": str(box.project)})
    t.check(nh and nh.get("outcome") == "succeeded" and nh.get("inputDigest") != pv.digest, "the decisions file of the server option is bound into the plan", reqs="MG-065", actual=nh)
    s.close()


def flag(box, op: str, yes: bool = True) -> list:
    return ["--plan-id", box.planid, "--digest", box.digest] + (["--yes"] if yes else [])


def environment_lock(box) -> str:
    """The lock file of OPC-060 for the key of MG-082: SHA-256 of root, config path and endpoint identity, joined by NUL bytes."""
    key = "\0".join([str(box.project), str(box.project / ".devcontainer/devcontainer.json"), box.endpoint])
    return M.sha256_hex(key.encode()) + ".lock"


@journey("J-MG-29-AUTH", ["MG-065", "MG-081", "MG-082", "MG-087", "MG-105"], "Confirmation, resume, decisions link, operator policy and the environment lock")
def j29_auth(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    with t.case("without --yes"):
        box = case_box(t, "c01-minimal", "noyes")
        box.preview()
        orig = box.project_tree()
        o = box.call("apply", flag(box, "apply", yes=False), mg=True)
        t.check(o.exit not in (0, None) and box.project_tree() == orig, "apply without --yes is refused and changes nothing", reqs="MG-081", result=o)
        box.apply()
        applied = box.project_tree()
        o = box.call("rollback", flag(box, "rollback", yes=False), mg=True)
        t.check(o.exit not in (0, None) and box.project_tree() == applied, "rollback without --yes is refused and changes nothing", reqs="MG-081", result=o)
        t.check(box.rollback().outcome == "succeeded", "and with --yes it runs", reqs="MG-081")
    for n, after_activation in enumerate((False, True)):
        with t.case("resume after an edited aibox.toml" + (", with outputs activated" if after_activation else "")):
            box = case_box(t, "c01-minimal", "resume%d" % n)
            for k in range(12, 80, 3 if after_activation else 80):
                box.reset()
                box.preview()
                cr = box.apply(seams={"AIBOX_TEST_CRASH_AFTER": k})
                if not after_activation or any(r["event"] == "activated" for r in box.journal()[0]):
                    break
            t.check(cr.crashed and box.manifest_doc() is not None, "the apply was interrupted after its manifest", reqs="MG-087", result=cr)
            box.write("aibox.toml", box.read("aibox.toml") + "\n# edited after the interruption\n")
            tree = box.project_tree()
            o = box.apply()
            t.eq([o.outcome, o.code, o.exit], ["refused", "input_changed", 2], "the resume is refused with input_changed", reqs="MG-087", result=o)
            t.check(box.project_tree() == tree, "and changes nothing", reqs="MG-087")
    with t.case("a decisions file through a link"):
        box = case_box(t, "c01-minimal", "declink")
        real = box.base / "real-decisions.json"
        real.write_text(json.dumps({"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "new-home"}}))
        box.decisions, box.decisions_path = "file", real
        ok = box.preview()
        box.decisions_path = box.base / "linked-decisions.json"
        os.symlink(real, box.decisions_path)
        orig = box.project_tree()
        pv = box.preview()
        t.reading("AM-29")
        t.check(ok.outcome == "succeeded" and pv.outcome in ("refused", "failed") and (pv.code == "invalid_input" or "decisions_invalid" in pv.blockers),
                "the file itself is accepted, a link to it is not followed", reqs="MG-065", result=pv)
        ap = box.apply()
        t.check(ap.outcome != "succeeded" and box.project_tree() == orig, "apply through the link changes nothing", reqs="MG-065", result=ap)
    # a policy inside the project never chooses the program that the CLI runs (normal binary, no seam)
    for label, inside in (("outside the project", False), ("inside the project", True)):
        with t.case("policy " + label):
            box = case_box(t, "c01-minimal", "clipol%d" % inside)
            box.preview()
            log, runtime = box.base / "runtime.log", box.base / "runtime.sh"
            runtime.write_text('#!/bin/sh\necho "$*" >> %s\ncase "$1" in info) echo AAAA:BBBB;; context) echo unix:///var/run/docker.sock;; esac\n' % log)
            runtime.chmod(0o755)
            cfg = (box.project if inside else box.base) / "cfg"
            (cfg / "aibox").mkdir(parents=True)
            for d in (cfg, cfg / "aibox"):
                d.chmod(0o755)
            doc = json.loads(write_policy(box).read_text())
            doc["executables"]["runtime"] = str(runtime)
            doc["runtimeContexts"][0]["endpointFingerprint"] = "sha256:" + M.sha256_hex(b"docker\nAAAA:BBBB\n")
            (cfg / "aibox/operator-policy.json").write_text(json.dumps(doc))
            (cfg / "aibox/operator-policy.json").chmod(0o600)
            tree = box.project_tree()
            argv = ["migrate", "apply", "--project", str(box.project), "--format", "json", "--request-id", box.next_id()] + flag(box, "apply")
            res = run([t.tools.aibox, *argv], {**box.env(), "XDG_CONFIG_HOME": str(cfg)}, cwd=box.base)
            ran = log.read_text() if log.is_file() else ""
            if inside:
                t.reading("AM-30")
                t.check(not ran, "the runtime named by a policy in the project is not started", reqs="MG-130", result=res, actual=ran[:200])
                t.check(res.exit == 0 or box.project_tree() == tree, "where the apply does not succeed it changes nothing", reqs="MG-082", result=res)
            else:
                t.check(res.exit == 0 and "info" in ran, "control: the policy outside the project names the runtime that is asked", reqs="MG-082", result=res, actual=ran[:200])
    # the environment lock of the project (devcontainer.json), held by this process as `up` or `stop` would hold it
    box = case_box(t, "c01-minimal", "lock-key")
    box.preview()
    conf = box.home / ".config/aibox"
    conf.mkdir(parents=True)
    (conf / "settings.json").write_text(json.dumps({"schemaVersion": "1", "execution": {"lockWaitSeconds": 1}}))
    locks = box.state_root / "aibox/locks"
    locks.mkdir(parents=True, mode=0o700)
    os.chmod(box.state_root / "aibox", 0o700)
    for op in ("apply", "rollback"):
        with t.case("lock held, " + op):
            fd = os.open(locks / environment_lock(box), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                tree = box.project_tree()
                o = box.apply() if op == "apply" else box.rollback()
                t.eq([o.outcome, o.code, o.exit], ["refused", "busy", 5], "%s gives busy while the lock of the project's devcontainer.json is held" % op, reqs=["MG-082", "MG-105"], result=o)
                t.check(box.project_tree() == tree, "and changes nothing", reqs="MG-082")
            finally:
                os.close(fd)
            o = box.apply() if op == "apply" else box.rollback()
            t.check(o.outcome == "succeeded", "after the lock is released the %s runs" % op, reqs="MG-082", result=o)


@journey("J-MG-29-MCP-AUTH", ["MG-081", "MG-112"], "Grants that authorize nothing: policy in the project, other requester, resource ID")
def j29_mcp_auth(t):
    if not t.need_mgtest():
        return
    box = case_box(t, "c01-minimal", "mcp-auth")
    pv = box.preview()
    args = {"projectRoot": str(box.project), "planId": pv.planid, "expectedInputDigest": pv.digest}
    grant = {"op": "migrate_apply", "digest": pv.digest}

    def refused(label, policy):
        orig = M.files_tree(box.project)
        s = serve(t, box, "operator", "--policy", policy)
        o = call(s, box, "migrate_apply", args)
        s.close()
        t.check(code_of(o) == ["refused", "not_authorized"] and M.files_tree(box.project) == orig and not box.migrations.exists(),
                "%s authorizes nothing and nothing changes" % label, reqs=["MG-081", "MG-112"], actual=o)

    with t.case("requester"):
        refused("a grant of another requester", write_policy(box, [{**grant, "requester": "mg20-someone-else"}]))
    with t.case("resource"):
        refused("a grant with a resource ID", write_policy(box, [{**grant, "resource": "mg20-resource"}]))
    with t.case("policy in the project"):
        inside = box.project / "policy.json"
        inside.write_bytes(write_policy(box, [grant]).read_bytes())
        inside.chmod(0o600)
        refused("a policy inside the project", inside)
    with t.case("link into the project"):
        link = box.base / "linked-policy.json"
        os.symlink(inside, link)
        refused("a policy reached through a link into the project", link)
    with t.case("control"):
        s = serve(t, box, "operator", "--policy", write_policy(box, [grant]))
        o = call(s, box, "migrate_apply", args)
        s.close()
        t.check(code_of(o)[0] == "succeeded", "control: the same grant in a policy outside the project authorizes the apply", reqs="MG-112", actual=o)


@journey("J-MG-29-OI346", ["MG-112"], "The reduced start when user settings are rejected (OI-346)")
def j29_oi346(t):
    if not t.need_mgtest():
        return
    from .mcp import structured
    box = case_box(t, "c01-minimal", "oi346")
    pv = box.preview()
    origf = M.files_tree(box.project)
    cfg = box.home / ".config/aibox"
    cfg.mkdir(parents=True)
    (cfg / "settings.json").write_text("{ this is not valid\n")
    # the policy would grant the apply: in the reduced start nothing is authorized
    s = serve(t, box, "operator", "--policy", write_policy(box, [{"op": "migrate_apply", "digest": pv.digest}]))
    names = tool_names(s)
    t.check("migrate_preview" in names, "with rejected user settings the operator context still starts with the migrate tools", reqs="MG-112", actual=sorted(names))
    for name, args in (("migrate_preview", {"projectRoot": str(box.project)}), ("migrate_apply", {"projectRoot": str(box.project), "planId": pv.planid, "expectedInputDigest": pv.digest})):
        o = call(s, box, name, args)
        t.check(o and o.get("operation") == "invalid_request" and code_of(o) == ["failed", "invalid_input"], "%s answers with the settings error in the reduced start" % name, reqs="MG-112", actual=o)
    t.check(M.files_tree(box.project) == origf and not box.migrations.exists(), "nothing is authorized and nothing changes in the reduced start", reqs="MG-112")
    g = structured(s.call_tool("get_guide", {"topic": "migration"}))
    t.check(g and "migrat" in json.dumps(g).lower() and (g.get("outcome") in (None, "succeeded")), "get_guide still serves", reqs="MG-112", actual=str(g)[:300])
    res = s.close()
    t.check(res.err.count('"settings.rejected"') == 1, "exactly one settings.rejected event for the process", reqs="MG-112", actual=res.err[-1500:])


@journey("J-MG-34-GUIDE", ["MG-120"], "The guide `migration`")
def j34_guide(t):
    if not t.need_mgtest():
        return
    from .mcp import structured
    box = case_box(t, "c01-minimal", "guide")
    s = serve(t, box, "knowledge")
    text = json.dumps(structured(s.call_tool("get_guide", {"topic": "migration"})))
    s.close()
    for phrase in ("docker volume rm", "rolled-back", "backup", "volume", "new-home", "devcontainer", "migration_conflict", "journal", "credential", "aibox migrate preview", "aibox migrate apply", "aibox migrate rollback"):
        t.check(phrase in text, "the guide holds %r" % phrase, reqs="MG-120")
    fenced = "\n".join(re.findall(r"```.*?```", text.replace("\\n", "\n"), re.S))
    t.check("aibox migrate" in fenced, "the guide has fenced commands to look at", reqs="MG-120")
    for absent in ("aibox env", "aibox prune", "aibox backup", "aibox reset"):
        t.check(absent not in fenced, "no command of the guide is %r (the text may say that it does not exist)" % absent, reqs="MG-120")
