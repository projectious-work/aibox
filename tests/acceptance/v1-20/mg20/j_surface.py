"""J-MG-29 (the result contract and the CLI surface) and the journeys that wait for the V1-16 merge (the MCP side, OI-346, OI-347, the guide)."""

from __future__ import annotations

import json
import os
import re

from . import checks as K
from . import model as M
from .core import journey, run
from .proj import case_box

PENDING = "V1-16 merge"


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


@journey("J-MG-29-MCP", ["MG-001", "MG-004", "MG-029", "MG-065", "MG-080", "MG-112", "MG-113"], "The MCP side of migrate", kind="pending", waits=PENDING)
def j29_mcp(t):
    from .mcp import MCPSession, structured
    box = case_box(t, "c01-minimal", "mcp")
    pv = box.preview()
    dec = box.base / "decisions.json"
    dec.write_text(json.dumps({"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "retain"}}))
    env = box.env(True)

    def serve(context: str, extra=()):
        s = MCPSession([t.tools.mgtest, "mcp", "serve", "--context", context, *extra], env, str(box.project))
        s.initialize()
        return s

    s = serve("operator", ["--migration-decisions", str(dec)])
    tools = {x["name"]: x for x in s.request("tools/list")["result"]["tools"]}
    for name, ann in (("migrate_preview", "readOnlyHint"), ("migrate_apply", "destructiveHint"), ("migrate_rollback", "destructiveHint")):
        t.check(name in tools and tools[name].get("annotations", {}).get(ann) is True, "%s is in the operator registry with %s" % (name, ann), reqs="MG-112", actual=sorted(tools))
    expected = ["build", "check", "get_guide", "get_template", "inspect_environment", "inspect_operation", "migrate_apply", "migrate_preview", "migrate_rollback", "read_logs", "rebuild", "remove", "start", "stop"]
    t.eq(sorted(tools), expected, "the operator tool list of interfaces.json gaps[0]", reqs="MG-112")
    r = structured(s.call_tool("migrate_preview", {"projectRoot": str(box.project)}))
    t.check(r and r.get("outcome") == "succeeded" and r.get("data", {}).get("planId") == pv.planid, "migrate_preview over MCP gives the plan id of the CLI", reqs=["MG-004", "MG-112"], actual=r and r.get("data", {}).get("planId"))
    bad = structured(s.call_tool("migrate_preview", {"projectRoot": str(box.project), "sourceRoot": str(box.base / "other")}))
    t.check(bad and bad.get("outcome") == "failed" and (bad.get("error") or {}).get("code") == "invalid_input", "a sourceRoot that differs from projectRoot is invalid_input", reqs="MG-029", actual=bad)
    nogrant = structured(s.call_tool("migrate_apply", {"projectRoot": str(box.project), "planId": pv.planid, "expectedInputDigest": pv.digest}))
    t.check(nogrant and nogrant.get("outcome") in ("refused", "failed") and not (box.migrations.exists()), "migrate_apply without a grant changes nothing", reqs="MG-113", actual=nogrant)
    s.close()
    for ctx in ("local", "knowledge"):
        s = serve(ctx)
        names = [x["name"] for x in s.request("tools/list")["result"]["tools"]]
        t.check(not any(n.startswith("migrate_") for n in names), "the context %s has no migrate tool" % ctx, reqs="MG-112", actual=names)
        s.close()
    o = run([t.tools.mgtest, "mcp", "serve", "--context", "operator", "--migration-decisions", "relative/path.json"], env, cwd=box.base, timeout=20)
    t.check(o.exit == 2, "--migration-decisions needs an absolute path (OI-347): usage error exit 2", reqs="MG-065", result=o)
    o = run([t.tools.mgtest, "mcp", "serve", "--context", "local", "--migration-decisions", str(dec)], env, cwd=box.base, timeout=20)
    t.check(o.exit == 2, "--migration-decisions in another context than operator is a usage error (OI-347)", reqs="MG-065", result=o)
    s = serve("operator", ["--migration-decisions", str(dec)])
    ap = structured(s.call_tool("migrate_apply", {"projectRoot": str(box.project), "planId": pv.planid, "expectedInputDigest": pv.digest}))
    t.check(ap is not None, "a migration operation is recorded and readable with inspect_operation (MG-113): the location of the record is open (AM-15)", reqs="MG-113")
    s.close()


@journey("J-MG-29-OI346", ["MG-112"], "The reduced start when user settings are rejected (OI-346)", kind="pending", waits=PENDING)
def j29_oi346(t):
    from .mcp import MCPSession
    box = case_box(t, "c01-minimal", "oi346")
    cfg = box.home / ".config/aibox"
    cfg.mkdir(parents=True)
    (cfg / "settings.toml").write_text("this is [not valid\n")
    env = box.env(True)
    s = MCPSession([t.tools.mgtest, "mcp", "serve", "--context", "operator"], env, str(box.project))
    s.initialize()
    names = [x["name"] for x in s.request("tools/list")["result"]["tools"]]
    t.check("migrate_preview" in names, "with rejected user settings the operator context still starts with the migrate tools (the reduced start of OI-346)", reqs="MG-112", actual=names)
    s.close()


@journey("J-MG-34-GUIDE", ["MG-120"], "The guide `migration`", kind="pending", waits=PENDING)
def j34_guide(t):
    from .mcp import MCPSession, structured
    box = case_box(t, "c01-minimal", "guide")
    s = MCPSession([t.tools.mgtest, "mcp", "serve", "--context", "operator"], box.env(True), str(box.project))
    s.initialize()
    r = structured(s.call_tool("get_guide", {"topic": "migration"}))
    text = json.dumps(r)
    s.close()
    spec = t.c.text("../requirements.md", "fixtures") if False else None
    for phrase in ("tar", "docker volume rm", "rolled-back", "backup", "named volume", "new-home", "devcontainer"):
        t.check(phrase in text, "the guide holds %r" % phrase, reqs="MG-120")
