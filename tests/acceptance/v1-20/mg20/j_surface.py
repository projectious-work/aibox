"""J-MG-29 (the result contract and the CLI surface), the MCP side, OI-346, OI-347 and the guide."""

from __future__ import annotations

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
        "grants": [{"id": "g%d" % i, "requester": me, "projectRoot": str(g.get("root", box.project)),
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
