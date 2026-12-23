"""J-LC-09 to J-LC-17: approval, MCP, locking, records, recovery, cancellation, time, partial matrix, channels."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import stat
import threading
import time

from . import contract as C


def oi_registry(context):
    """Tool names of one MCP context as operator-interface@v1 freezes them (V1-09 adds knowledge and log tools to the
    registries that environment-lifecycle@v2 named; that later contract governs the lists, see READINGS R-OI-REG)."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[4]
    doc = json.loads((root / "docs/specs/operator-interface/v1/fixtures/registry" / f"{context}.json").read_text())
    return sorted(t["name"] for t in doc["tools"])
from . import safety, schema
from .framework import Ctx, journey
from .mcp import MCPSession, is_rejected, structured
from .sandbox import Outcome, is_dc_child_started, parse_events
from .scenarios import new_sandbox, run_steps, seed_start_record
from .tools import HeldLock, call, lock_files, mcp_args, mcp_session, run_tty, tool_names

USER_DOCS = "operator"


def auth_via(o: Outcome):
    return [(e.get("fields") or {}).get("via") for e in o.events if e.get("event") == "operation.authorized"]


def fix_policy_doc(sb, doc):
    t = json.dumps(doc)
    t = t.replace("/opt/lc-fakes/devcontainer", sb.devcontainer).replace("/opt/lc-fakes/docker", sb.runtime)
    d = json.loads(t)
    if d.get("principal") == "operator":
        d["principal"] = sb.principal
    d["allowedRoots"] = [sb.parent if r == "/tmp" else r for r in d.get("allowedRoots", [])]
    return d


# -- J-LC-09 -----------------------------------------------------------------
@journey("J-LC-09")
def j09(ctx: Ctx):
    sb = new_sandbox(ctx, "s03-up-create")
    ctx.require_lifecycle(sb)
    n = 0
    invalid = C.load(C.FIX / "policy" / "invalid.json")
    cases = [("absent", None)] + [(e["name"], e) for e in invalid if e["name"] != "podman-kind-accepted-by-schema"]
    for name, e in cases:
        sb.reset_calls()
        for f in list(os.listdir(sb.ops)) if os.path.isdir(sb.ops) else []:
            os.unlink(os.path.join(sb.ops, f))
        argv = sb.cmd("up")
        if e is None:
            argv = sb.cmd("up", policy=False)
            env = sb.env(XDG_CONFIG_HOME=os.path.join(sb.base, "empty-config"))
            sb.write_policy()
            o = Outcome(sb, sb.run(argv, env=env))
        else:
            doc = fix_policy_doc(sb, e["document"])
            mode = 0o600
            if e["rule"] == "file":
                if "fileMode" in e:
                    mode = int(e["fileMode"], 8)
                if e.get("fileOwner") == "other" and os.geteuid() != 0:
                    ctx.notes[name] = "not testable as an ordinary user: needs a file owned by another user"
                    continue
                if e.get("filePlacement") == "project":
                    sb.policy_path_saved = sb.policy_path
                    sb.policy_path = os.path.join(sb.root, "policy.json")
                if e.get("executablePlacement") == "project":
                    inside = os.path.join(sb.root, "devcontainer")
                    shutil.copy(sb.devcontainer, inside)
                    os.chmod(inside, 0o755)
                    doc["executables"]["devcontainer"] = inside
            sb.write_policy(doc, mode)
            o = Outcome(sb, sb.run(sb.cmd("up")))
            if getattr(sb, "policy_path_saved", None):
                sb.policy_path = sb.policy_path_saved
                sb.policy_path_saved = None
        ctx.check(o.outcome == "refused" and o.code == "not_authorized" and o.exit == 3, f"step 1 {name}: not_authorized exit 3", o.brief())
        ctx.check(not sb.calls() and not sb.records(), f"step 1 {name}: no child started, no record", (sb.calls(), list(sb.records())))
        if e is not None:
            n += 1
    # the 20th case of invalid.json: valid for the schema, refused by the dependency check (its own `expect`)
    pod = [e for e in invalid if e["name"] == "podman-kind-accepted-by-schema"][0]
    sb.reset_calls()
    sb.write_policy(fix_policy_doc(sb, pod["document"]))
    o = Outcome(sb, sb.run(sb.cmd("up")))
    ent = C.INTERFACES["errors"]["codes"][pod["expect"]]      # outcome and exit come from the errors table (T29)
    ctx.check(o.outcome in ent["outcomes"] and o.code == pod["expect"] and o.exit == ent["exit"] and not sb.calls() and not sb.records(),
              f"step 1 podman-kind-accepted-by-schema: {ent['outcomes']} {pod['expect']} exit {ent['exit']}, no child started, no record", (o.brief(), sb.calls()))
    n += 1
    ctx.check(n + sum(1 for e in invalid if "not testable" in str(ctx.notes.get(e["name"], ""))) == len(invalid) == 20, "evidence: 20 invalid policies of invalid.json refused with zero child calls", n)
    ctx.notes["invalidPoliciesRefused"] = n
    sb.write_policy()
    # step 2
    doc = sb.policy_doc()
    doc["runtimeContexts"].append(dict(doc["runtimeContexts"][0], name="second"))
    sb.write_policy(doc)
    argv = ["up", "--project", sb.root, "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc09-two"]
    o = Outcome(sb, sb.run(argv))
    ctx.check(o.code == "invalid_input" and o.outcome == "failed" and o.exit == 2, "step 2: several contexts and no flag is invalid_input", o.brief())
    sb.write_policy()
    # step 3
    for cmd, sid in (("build", "s01-build-success"), ("up", "s03-up-create"), ("stop", "s05-stop-running-and-again")):
        s2 = new_sandbox(ctx, sid)
        extra = ["--resource-id", C.C1, "--expected-input-digest", s2.digest()] if cmd == "stop" else []
        o = s2.op(cmd, *extra)
        ctx.check(o.outcome == "succeeded" and "cli_invocation" in auth_via(o), f"step 3 {cmd}: succeeds via cli_invocation", (o.brief(), auth_via(o)))
    # step 4-6
    s2 = new_sandbox(ctx, "s06-remove-running-and-again")
    d = s2.digest()
    o = s2.op("remove", "--resource-id", C.C1, "--expected-input-digest", d)
    ctx.check(o.code == "not_authorized" and o.exit == 3 and not safety.effect_targets(s2.calls()), "step 4: remove without --yes and terminal is not_authorized", o.brief())
    for label, extra in (("no --resource-id", ["--yes", "--expected-input-digest", d]), ("no digest", ["--yes", "--resource-id", C.C1])):
        s2.reset_calls()
        r = s2.run(s2.cmd("remove", *extra))
        ctx.check(safety.usage_refusal_ok(r.exit, r.out + r.err, s2.calls()), f"step 5 {label}: usage_error exit 2 before the operation", (r.exit, r.err[:200]))
    o = s2.op("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc09-ok")
    rec = s2.records().get("lc09-ok", {})
    ctx.check(o.outcome == "succeeded" and rec.get("grantId") == "cli-lc09-ok" and rec.get("policyDigest") == s2.policy_digest(),
              "step 6: record holds grantId cli-<id> and the policy digest", (o.brief(), rec.get("grantId")))
    ctx.check("cli_confirmation" in auth_via(o), "step 6: operation.authorized via cli_confirmation", auth_via(o))
    # step 7: typed confirmation
    for attempt in ("wrong", "right", "no-input"):
        s3 = new_sandbox(ctx, "s06-remove-running-and-again")
        d = s3.digest()
        argv = [s3.aibox] + s3.cmd("remove", "--resource-id", C.C1, "--expected-input-digest", d, rid=f"lc09-t-{attempt}")
        if attempt == "no-input":
            argv.append("--no-input")
        typed = {"wrong": "nope", "right": C.C1[:12], "no-input": "x"}[attempt]
        r = run_tty(argv, s3.env(), s3.root, inputs=[("", "")] if False else [("[y/N]", typed)] if False else [(":", typed)], timeout=20)
        o = Outcome(s3, r)
        shown = r.err
        if attempt != "no-input":
            ctx.check(C.C1 in shown and d in shown, "step 7: the summary shows the full container ID and full digest on stderr", shown[:300])
        want = {"wrong": "not_authorized", "right": "succeeded", "no-input": "not_authorized"}[attempt]
        ctx.check(o.outcome == want or o.code == want, f"step 7 {attempt}: {want}", o.brief())
        if attempt == "no-input":
            ctx.check(C.C1 not in shown or "summary" not in shown.lower(), "step 7: no prompt with --no-input")
    # step 8: source paths
    s4 = new_sandbox(ctx, "s01-build-success")
    os.makedirs(os.path.join(s4.root, "sub"), exist_ok=True)
    argv = ["build", "--project", "./sub/..", "--config", "./.devcontainer/../.devcontainer/devcontainer.json", "--runtime-context", "fake",
            "--policy", s4.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc09-sp"]
    o = Outcome(s4, s4.run(argv))
    ev = (o.env or {}).get("evidence", [])
    ctx.check(any(e == "source-path:./sub/.." for e in ev) and any(e.startswith("source-config:") for e in ev) and "operation-record:lc09-sp" in ev,
              "step 8: evidence holds source-path, source-config and the record", ev)
    ctx.check(all(c["cwd"] == s4.root for c in s4.calls()) and not any("./sub" in " ".join(c["argv"]) for c in s4.calls()), "step 8: children only get canonical paths")
    o = Outcome(s4, s4.run(["build", "--project", ".", "--runtime-context", "fake", "--policy", s4.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc09-sq"]))
    ctx.check(not [e for e in (o.env or {}).get("evidence", []) if e.startswith("source-")], "step 8: --project . adds no source evidence")
    # step 9
    s5 = ctx.sandbox("cred", project=C.CREDENTIAL_HOME)
    with open(os.path.join(s5.home, "credential"), "w") as fh:
        fh.write("stand-in\n")
    s5.load_scenario("s01-build-success")
    d = s5.digest()
    o = s5.op("build")
    ctx.check(o.code == "not_authorized", "step 9: credential-file-bind-home without --yes is not_authorized", o.brief())
    o = s5.op("build", "--yes", "--expected-input-digest", d)
    ctx.check(o.outcome == "succeeded", "step 9: with --yes and digest it succeeds", o.brief())
    r = s5.run(s5.cmd("build", "--allow-host-hooks"))
    ctx.check(r.exit == 2 and "usage_error" in (r.out + r.err), "step 9: --allow-host-hooks is a usage_error", (r.exit, r.err[:160]))


# -- J-LC-10 -----------------------------------------------------------------
ANNOT = {"readOnly": "readOnlyHint", "destructive": "destructiveHint", "idempotent": "idempotentHint", "closedWorld": None}


def one_call(sb, grants, tool, args, requester="agent-1"):
    sb.write_policy(sb.grants_doc(*grants) if grants is not None else sb.policy_doc())
    s = mcp_session(sb, requester=requester)
    try:
        resp, env = call(s, tool, args)
    finally:
        res = s.close()
    return resp, env, parse_events(res.err)


@journey("J-LC-10")
def j10(ctx: Ctx):
    sb = new_sandbox(ctx, "s01-build-success")
    ctx.require_lifecycle(sb)
    s = mcp_session(sb)
    tools = tool_names(s)
    s.close()
    by = {t["name"]: t for t in tools}
    ctx.eq(sorted(by), oi_registry("operator"), "step 1: the operator tools (environment-lifecycle@v2's seven plus operator-interface@v1's)")
    ctx.check(set(C.INTERFACES["mcp"]["contexts"]["operator"]) <= set(by), "step 1: the seven environment-lifecycle@v2 operator tools are listed", sorted(by))
    ctx.check(not [n for n in by if any(w in n for w in ("approve", "grant", "exec", "shell", "prune", "policy"))], "step 1: no approval, grant, exec or prune tool")
    for t in C.INTERFACES["mcp"]["tools"]:
        a = (by.get(t["name"]) or {}).get("annotations", {})
        ctx.check(a.get("readOnlyHint") == t["readOnly"] and a.get("idempotentHint") == t["idempotent"] and
                  a.get("openWorldHint") is False and (a.get("destructiveHint") if not t["readOnly"] else True) == (t["destructive"] if not t["readOnly"] else True),
                  f"step 1: annotations of {t['name']}", a)
        ctx.check(by.get(t["name"], {}).get("inputSchema", {}).get("additionalProperties") is False, f"step 1: {t['name']} input schema is closed")
    s = mcp_session(sb, context="local", policy=False, requester=None)
    ctx.eq(sorted(t["name"] for t in tool_names(s)), oi_registry("local"), "step 1: --context local lists inspect_workspace and no lifecycle tool (operator-interface@v1 registry)")
    s.close()
    # step 2
    for label, extra in (("no --policy", ["--context", "operator"]), ("relative --policy", ["--context", "operator", "--policy", "relative/policy.json"])):
        r = sb.run(["mcp", "serve"] + extra, stdin=b"")
        ctx.check(r.exit == 2 and r.out == "" and r.err.strip() != "" and "usage_error" in r.err.strip().splitlines()[-1], f"step 2 {label}: exit 2, empty stdout, the last stderr line holds usage_error", (r.exit, r.out[:80], r.err[:200]))
    # step 3
    sb.write_policy()
    s = mcp_session(sb)
    resp, env = call(s, "inspect_environment", {"requestId": "lc10-i", "projectRoot": sb.root, "runtimeContext": "fake"})
    d = (env or {}).get("inputDigest")
    ctx.check(env is not None and d, "step 3: inspect_environment returns an inputDigest", resp)
    sb.reset_calls()
    resp, env = call(s, "build_environment", mcp_args(sb, "lc10-b0", d or C.ZERO_DIGEST))
    s.close()
    ctx.check(is_rejected(resp) and env and env.get("outcome") == "refused" and env["error"]["code"] == "not_authorized" and not sb.mutating(),
              "step 3: no grant is refused not_authorized, isError, no child call", resp)
    # step 4
    resp, env, ev = one_call(sb, [{"id": "g-build", "operation": "build_environment", "inputDigest": d}], "build_environment", mcp_args(sb, "lc10-b1", d))
    ctx.check(not is_rejected(resp) and env and env["outcome"] == "succeeded", "step 4: a matching grant succeeds, isError false", resp)
    ctx.eq((env or {}).get("inputDigest"), d, "step 4: adding the grant did not change the inputDigest (policy.bindingDigest excludes grants, EL-1)")
    auth = [e for e in ev if e.get("event") == "operation.authorized"]
    ctx.check(auth and auth[0]["fields"].get("via") == "policy_grant" and auth[0]["fields"].get("grantId") == "g-build", "step 4: operation.authorized via policy_grant with the grant ID", auth)
    ctx.check(sb.records().get("lc10-b1", {}).get("grantId") == "g-build", "step 4: the record holds grantId")
    # step 5
    base = {"id": "g1", "operation": "build_environment", "inputDigest": d}
    mism = {"requester": {"requester": "agent-2"}, "projectRoot": {"projectRoot": "/tmp/elsewhere"},
            "configPath": {"configPath": "/tmp/elsewhere/.devcontainer/devcontainer.json"},
            "operation": {"operation": "start_environment"}, "runtimeContext": {"runtimeContext": "other"},
            "inputDigest": {"inputDigest": "sha256:" + "ab" * 32}}
    refused = 0
    for k, v in mism.items():
        sb.reset_calls()
        resp, env, _ = one_call(sb, [{**base, **v}], "build_environment", mcp_args(sb, f"lc10-m-{k}", d))
        ok = env and env["outcome"] == "refused" and env["error"]["code"] == "not_authorized" and not sb.mutating()
        refused += bool(ok)
        ctx.check(ok, f"step 5: a grant with another {k} is not_authorized", env)
    sb.reset_calls()
    resp, env, _ = one_call(sb, [{"id": "g-stop", "operation": "stop_environment", "inputDigest": d, "resourceId": "ab" * 32}],
                            "stop_environment", mcp_args(sb, "lc10-m-res", d, resourceId=C.C1))
    ctx.check(env and env["error"]["code"] == "not_authorized" and not sb.mutating(), "step 5: a grant with another resourceId is not_authorized", env)
    resp, env, _ = one_call(sb, [{**base, "expiresAt": "2020-01-01T00:00:00Z"}], "build_environment", mcp_args(sb, "lc10-exp", d))
    ctx.check(env and env["error"]["code"] == "approval_expired", "step 5: an expired grant is approval_expired", env)
    ctx.notes["refusalsWithZeroChildCalls"] = refused + 2
    # step 6
    hh = ctx.sandbox("hook", project="fixtures/definitions/host-hook")
    hh.load_scenario("s01-build-success")
    hd = hh.digest()
    for flag in (False, True):
        g = {"id": "gh", "operation": "start_environment", "inputDigest": hd, **({"allowHostHooks": True} if flag else {})}
        resp, env, _ = one_call(hh, [g], "start_environment", mcp_args(hh, f"lc10-h{flag}", hd))
        ctx.check(env and env["error"]["code"] == "unsupported_definition" and not hh.mutating(), f"step 6: host hook refused (allowHostHooks {flag})", env)
    # step 7
    sb.write_policy(sb.grants_doc({"id": "g-b", "operation": "build_environment", "inputDigest": d}))
    s = mcp_session(sb)
    for extra in ("requester", "policy", "executable", "env", "actor"):
        resp, env = call(s, "build_environment", {**mcp_args(sb, f"lc10-x-{extra}", d), extra: "x"})
        ctx.check(env is None and (("error" in resp) or is_rejected(resp)), f"step 7: extra member {extra} is a protocol error", resp)
    resp, env = call(s, "remove_environment", {**mcp_args(sb, "lc10-ack", d, resourceId=C.C1), "acknowledgeDisruption": False})
    ctx.check(env is None and is_rejected(resp), "step 7: acknowledgeDisruption false is a protocol error", resp)
    resp, env = call(s, "stop_environment", mcp_args(sb, "lc10-name", d, resourceId="lc-minimal"))
    ctx.check(env and env["outcome"] == "failed" and env["error"]["code"] == "invalid_input", "step 7: a container name is invalid_input", env)
    s.close()
    # step 8: policy edited while the server runs
    sb.write_policy(sb.policy_doc())
    s = mcp_session(sb)
    before = [t["name"] for t in tool_names(s)]
    sb.write_policy(sb.grants_doc({"id": "g-late", "operation": "build_environment", "inputDigest": d}))
    resp, env = call(s, "build_environment", mcp_args(sb, "lc10-late", d))
    ctx.check(env and env["error"]["code"] == "not_authorized", "step 8: a grant added on disk is not honoured", env)
    ctx.eq([t["name"] for t in tool_names(s)], before, "step 8: the tool list is unchanged")
    res = s.close()
    # step 9
    lines = [l for l in res.out.splitlines() if l.strip()]
    ctx.check(lines and all(json.loads(l).get("jsonrpc") == "2.0" for l in lines), "step 9: stdout holds only MCP protocol messages")
    ctx.check(all(isinstance(json.loads(l), dict) for l in res.err.splitlines() if l.strip().startswith("{")) and parse_events(res.err), "step 9: stderr holds jsonl events")


# -- J-LC-11 -----------------------------------------------------------------
@journey("J-LC-11")
def j11(ctx: Ctx):
    sb = new_sandbox(ctx, "s03-up-create")
    ctx.require_lifecycle(sb)
    sb.set_extra(upOverride={"delayMillis": 3000})
    a1 = sb.spawn(sb.cmd("up", rid="lc11-a1"))
    time.sleep(0.5)
    o2 = Outcome(sb, sb.run(sb.cmd("up", rid="lc11-a2"), env=sb.env(AIBOX_EXECUTION__LOCK_WAIT_SECONDS="1")))
    r1 = Outcome(sb, a1.finish())
    err = (o2.env or {}).get("error", {})
    ctx.check(o2.outcome == "refused" and o2.code == "busy" and o2.exit == 5 and err.get("retryable") is True, "step 1: A2 is refused busy, exit 5, retryable", o2.brief())
    ctx.check("operation-record:lc11-a1" in (o2.env or {}).get("evidence", []), "step 1: evidence names A1's record", (o2.env or {}).get("evidence"))
    ctx.check("lc11-a2" not in sb.records(), "step 1: A2 has no record of its own")
    ctx.check(any(e.get("event") == "lock.waiting" for e in o2.events), "step 1: stderr holds lock.waiting")
    # step 2
    sb = new_sandbox(ctx, "s03-up-create")
    sb.set_extra(upOverride={"delayMillis": 2000})
    a1 = sb.spawn(sb.cmd("up", rid="lc11-b1"))
    time.sleep(0.5)
    o2 = Outcome(sb, sb.run(sb.cmd("up", rid="lc11-b2")))
    a1.finish()
    ups = [c for c in sb.calls() if c["argv"][1:2] == ["up"]]
    ctx.check(o2.outcome == "no_change" and len(ups) == 1, "step 2: A2 waits and returns no_change; one up call", (o2.brief(), len(ups)))
    # step 3: two projects at once, shared stores
    sb1 = new_sandbox(ctx, "s03-up-create")
    sb2 = new_sandbox(ctx, "s03-up-create")
    for attr in ("state_home", "ops", "locks", "home", "config_home"):
        setattr(sb2, attr, getattr(sb1, attr))
    for s_ in (sb1, sb2):
        s_.set_extra(upOverride={"delayMillis": 2000})
    la, lb = sb1.spawn(sb1.cmd("up", rid="lc11-p1")), sb2.spawn(sb2.cmd("up", rid="lc11-p2"), env=sb2.env())
    ra, rb = Outcome(sb1, la.finish()), Outcome(sb2, lb.finish())
    def span(s_):
        st = [c["start"] for c in s_.calls() if c["argv"][1:2] == ["up"]]
        en = [c["end"] for c in s_.ends() if c["argv"][1:2] == ["up"]]
        return (st[0], en[0]) if st and en else None
    a, b = span(sb1), span(sb2)
    ctx.check(a and b and a[0] < b[1] and b[0] < a[1], "step 3: the two up calls overlap in time", (a, b))
    ctx.check(ra.outcome == "succeeded" and rb.outcome == "succeeded", "step 3: both succeed", (ra.brief(), rb.brief()))
    # step 4: reads while a mutating call holds the lock
    sb = new_sandbox(ctx, "s03-up-create")
    sb.set_extra(upOverride={"delayMillis": 3000})
    a1 = sb.spawn(sb.cmd("up", rid="lc11-r1"))
    a1.wait_event(is_dc_child_started)
    before = lock_files(sb)
    t0 = time.monotonic()
    o = sb.op("status")
    o2 = Outcome(sb, sb.run(["operation", "status", "lc11-r1", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc11-os"]))
    ctx.check(time.monotonic() - t0 < 2.5 and o.outcome == "succeeded" and o2.env is not None, "step 4: status and operation status return at once", (time.monotonic() - t0, o.brief(), o2.brief()))
    ctx.eq(lock_files(sb), before, "step 4: they create no lock file")
    a1.finish()
    files = lock_files(sb)
    ctx.check(files and all(stat.S_IMODE(os.stat(os.path.join(sb.locks, f)).st_mode) == 0o600 for f in files), "step 5: the lock file stays, mode 0600", files)


# -- J-LC-12 -----------------------------------------------------------------
@journey("J-LC-12")
def j12(ctx: Ctx):
    sb = new_sandbox(ctx, "s01-build-success")
    ctx.require_lifecycle(sb)
    snap = os.path.join(sb.base, "snapshot.json")
    sb.set_extra(snapshot={"dir": sb.ops, "to": snap, "on": ["build"]})
    os.makedirs(sb.log_dir, mode=0o700, exist_ok=True)
    log = os.path.join(sb.log_dir, "step1.log")
    o = Outcome(sb, sb.run(sb.cmd("build", "--log-file", log, "--log-level", "debug", rid="r1")))
    ctx.check(o.outcome == "succeeded", "step 1: the build succeeds", o.brief())
    shot = json.load(open(snap)) if os.path.exists(snap) else {"files": {}}
    mid = json.loads(shot["files"].get("r1.json", "{}") or "{}")
    ctx.check(mid.get("state") == "executing" and mid.get("lastConfirmedStep") == "revalidated" and
              mid.get("unknownEffects") == [{"resource": "image:unresolved", "action": "build", "status": "unknown"}] and mid.get("completedEffects") == [],
              "step 1: the write-ahead record when the build starts", {k: mid.get(k) for k in ("state", "lastConfirmedStep", "unknownEffects", "completedEffects")})
    rec = sb.records().get("r1", {})
    img = (o.data.get("images") or [{}])[0].get("id")
    ctx.check(rec.get("state") == "succeeded" and rec.get("lastConfirmedStep") == "inspected" and rec.get("unknownEffects") == [] and
              rec.get("completedEffects") == [{"resource": f"image:{img}", "action": "build", "status": "confirmed"}], "step 1: the final record", rec)
    ctx.check(rec.get("result") == o.env, "step 1: result equals stdout")
    errs = schema.validate("operation-record", rec)
    ctx.check(not errs, "step 1: the record is valid against operation-record.schema.json", errs[:3])
    ctx.eq(stat.S_IMODE(os.stat(sb.ops).st_mode), 0o700, "step 1: operations directory mode 0700")
    ctx.eq(stat.S_IMODE(os.stat(os.path.join(sb.ops, "r1.json")).st_mode), 0o600, "step 1: record file mode 0600")
    # step 2: fingerprint
    d = rec.get("inputDigest")
    req = {"schemaVersion": "aibox.operation-request/v1", "operation": "build_environment", "projectRoot": sb.root, "configPath": sb.config,
           "expectedInputDigest": d, "runtimeContext": "fake", "frozenLockfile": True, "noCache": False}
    fp = "sha256:" + hashlib.sha256(json.dumps(req, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    ctx.eq(rec.get("requestFingerprint"), fp, "step 2: requestFingerprint is the SHA-256 of the canonical normalized request")
    # step 3: replay
    raw = open(os.path.join(sb.ops, "r1.json"), "rb").read()
    lk = {f: os.stat(os.path.join(sb.locks, f)).st_mtime_ns for f in lock_files(sb)}
    sb.reset_calls()
    o2 = Outcome(sb, sb.run(sb.cmd("build", rid="r1")))
    want = copy.deepcopy(o.env)
    want["warnings"] = list(want.get("warnings", [])) + ["replayed_result"]
    ctx.check(o2.env == want, "step 3: the same envelope with replayed_result appended", {"got": o2.env, "want": want})
    ctx.check(not sb.calls() and open(os.path.join(sb.ops, "r1.json"), "rb").read() == raw, "step 3: no child call, record unchanged")
    ctx.eq({f: os.stat(os.path.join(sb.locks, f)).st_mtime_ns for f in lock_files(sb)}, lk, "step 3: no lock file touched")
    # step 4
    o3 = sb.op("build", "--no-cache", rid="r1")
    ctx.check(o3.outcome == "refused" and o3.code == "request_id_reused" and o3.exit == 2, "step 4: r1 with --no-cache is request_id_reused", o3.brief())
    with open(os.path.join(sb.root, ".devcontainer", "Dockerfile"), "a") as fh:
        fh.write("# changed\n")
    o3 = sb.op("build", rid="r1")
    ctx.check(o3.code == "request_id_reused", "step 4: r1 after a Dockerfile change is request_id_reused", o3.brief())
    # step 5
    os.chmod(sb.ops, 0o500)
    sb.reset_calls()
    o4 = sb.op("build", rid="r5")
    os.chmod(sb.ops, 0o700)
    ctx.check(o4.outcome == "refused" and o4.code == "operation_record_unavailable" and o4.exit == 5 and not [c for c in sb.calls() if c["argv"][1:2] == ["build"]],
              "step 5: unwritable operations directory is operation_record_unavailable, no build call", o4.brief())
    # step 6
    o5 = Outcome(sb, sb.run(sb.cmd("build", "--log-level", "off", rid="r6")))
    ctx.check("r6" in sb.records(), "step 6: --log-level off still writes the record", o5.brief())
    # step 7
    text = json.dumps(rec) + open(log).read() if os.path.exists(log) else json.dumps(rec)
    bad = [x for x in ("--workspace-folder", "--docker-path", "--frozen-lockfile", '"outcome":"success","imageName"', sb.home + "/", "/usr/bin:/bin") if x in text]
    ctx.check(not bad, "step 7: no argument vector, child output or environment value in the record or the log", bad)


# -- J-LC-13 -----------------------------------------------------------------
def crash_for(sb, point, vol=None):
    root = sb.root
    pre = ["ps", "-a", "--no-trunc", "--filter", f"label=devcontainer.local_folder={root}"]
    m = {"before_record": (["info", "--format", "{{.ID}}"], "before", 1),
         "after_validated": (pre, "before", 2), "after_authorized": (pre, "before", 2),
         "after_stop_writeahead": (["stop", "--time", "10", C.C1], "before", 1),
         "after_stop_effect_before_confirm": (["stop", "--time", "10", C.C1], "after_effect", 1),
         "after_stop_confirmed": (["rm", C.C1], "before", 1),
         "after_rm_writeahead": (["rm", C.C1], "before", 1),
         "after_rm_effect_before_confirm": (["rm", C.C1], "after_effect", 1),
         "after_rm_confirmed_before_terminal": (["ps", "-a", "--no-trunc", "--filter", f"id={C.C1}"], "after_response", 1),
         "after_purge_writeahead": (["volume", "rm", vol or ""], "before", 1),
         "after_purge_effect_before_confirm": (["volume", "rm", vol or ""], "after_effect", 1)}[point]
    return {"match": m[0], "when": m[1], "occurrence": m[2], "delayMs": 25}


@journey("J-LC-13")
def j13(ctx: Ctx):
    probe = new_sandbox(ctx, "s06-remove-running-and-again")
    ctx.require_lifecycle(probe)
    reconciled = 0
    for point in C.INDEX["crashPoints"]:
        purge = "purge" in point
        sid = "s15-purge-home" if purge else "s06-remove-running-and-again"
        sb = new_sandbox(ctx, sid)
        d = sb.digest()
        if purge:
            seed_start_record(sb, d, retained=[f"volume:{sb.home_volume}"])
        sb.set_extra(crash=crash_for(sb, point, sb.home_volume))
        flags = ["--resource-id", C.C1, "--expected-input-digest", d, "--yes"] + (["--purge-home", "--home-volume", sb.home_volume] if purge else [])
        r = sb.run(sb.cmd("remove", *flags, rid="lc13-k"), timeout=60)
        ctx.check(r.exit in (-9, 137, None) or r.exit != 0 or point == "after_rm_confirmed_before_terminal", f"{point}: aibox was killed", r.exit)
        time.sleep(0.2)
        recs = {k: v for k, v in sb.records().items() if k == "lc13-k"}
        sb.set_extra(crash=None)
        if point == "before_record":
            ctx.check(not recs, f"{point}: no record yet", list(recs))
            continue
        rec = recs.get("lc13-k")
        terminal = rec and rec["state"] in ("succeeded", "no_change", "failed", "partial", "refused", "cancelled", "timed_out")
        if point == "after_rm_confirmed_before_terminal":
            ctx.check(rec is not None, f"{point}: a record exists")
        else:
            ctx.check(rec is not None and not terminal, f"{point}: the record is non-terminal", rec and rec["state"])
        if point.endswith("writeahead") and rec:
            ctx.check(bool(rec["unknownEffects"]), f"{point}: the write-ahead entry is unknown", rec["unknownEffects"])
        if not rec or terminal:
            continue
        raw = open(os.path.join(sb.ops, "lc13-k.json"), "rb").read()
        argv = ["operation", "status", "lc13-k", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", f"lc13-os-{point}"]
        o = Outcome(sb, sb.run(argv))
        ctx.check(o.exit == 0 and o.data.get("stale") is True and "observed" in o.data, f"{point}: operation status says stale true with observed", o.data)
        ctx.check(open(os.path.join(sb.ops, "lc13-k.json"), "rb").read() == raw, f"{point}: the record is byte-identical")
        sb.reset_calls()
        o = Outcome(sb, sb.run(["remove"] + flags + sb.common("lc13-n")))
        new = sb.records().get("lc13-k", {})
        want = "failed" if rec["state"] in ("validated", "authorized") else "partial"
        ctx.check(new.get("state") == want and new.get("lastConfirmedStep") == "reconciled" and "result" in new, f"{point}: the old record is {want} with reconciled and a result", {k: new.get(k) for k in ("state", "lastConfirmedStep")})
        ctx.check("interrupted_operation_reconciled" in (o.warnings or []), f"{point}: the new result has interrupted_operation_reconciled", o.warnings)
        reconciled += 1
        vrm = [t for t in safety.effect_targets(sb.calls()) if t[0] == "volume rm"]
        # LC-319: reconciliation itself never runs volume rm; only the new purge request may, once, on the home volume
        ctx.check(not vrm if not purge else (len(vrm) <= 1 and all(t[1] == sb.home_volume for t in vrm)),
                  f"{point}: no volume rm by reconciliation (at most the request's own purge of the home volume)", vrm)
    ctx.notes["reconciled"] = reconciled
    # step 4: C2 appears after the kill after rm
    sb = new_sandbox(ctx, "s06-remove-running-and-again")
    d = sb.digest()
    sb.set_extra(crash=crash_for(sb, "after_rm_effect_before_confirm"))
    sb.run(sb.cmd("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc13-c"))
    sb.set_extra(crash=None)
    c2 = {**json.loads(json.dumps(sb.sc["containers"][0])), "id": C.C2}
    sb.edit_state(lambda st: st["containers"].update({C.C2: c2}))
    sb.reset_calls()
    o = sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes")
    on_c2 = safety.named_in_effect(sb.calls(), [C.C2])      # R-T25: reads of C2 are allowed; an effect on it is not
    ctx.notes["callsNamingC2AsTarget"] = len(on_c2)
    ctx.check(o.code == "identity_changed" and not on_c2, "step 4: C1 is identity_changed and C2 is not stopped, removed or named in an effect", (o.brief(), on_c2))
    # step 5: inspect fails during reconciliation
    sb = new_sandbox(ctx, "s06-remove-running-and-again")
    d = sb.digest()
    sb.set_extra(crash=crash_for(sb, "after_stop_effect_before_confirm"))
    sb.run(sb.cmd("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc13-d"))
    sb.set_extra(crash=None)
    sb.sc["docker"]["faults"].append({"match": ["inspect", "--type", "container"], "exit": 1, "skip": 1})
    sb.set_extra()
    sb.reset_calls()
    o = sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes")
    ctx.check(o.outcome == "refused" and o.code == "recovery_required" and o.exit == 6, "step 5: recovery_required, exit 6", o.brief())
    ctx.check(sb.records().get("lc13-d", {}).get("state") == "executing", "step 5: the old record stays non-terminal", sb.records().get("lc13-d", {}).get("state"))
    # step 6 (LC-348, LC-355): Compose, primary already gone, members only by recorded ID
    from .journeys_purge import compose_crash_retry
    compose_crash_retry(ctx)
    # step 7/8: lock held
    sb = new_sandbox(ctx, "s06-remove-running-and-again")
    d = sb.digest()
    sb.set_extra(crash=crash_for(sb, "after_stop_writeahead"))
    sb.run(sb.cmd("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc13-e"))
    sb.set_extra(crash=None)
    os.makedirs(sb.locks, mode=0o700, exist_ok=True)
    sb.op("status")
    os_argv = ["operation", "status", "lc13-e", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc13-os2"]
    o = Outcome(sb, sb.run(os_argv))
    ctx.check(o.data.get("stale") is True, "step 7: stale with the lock free", o.data)
    with HeldLock(sb):
        o = Outcome(sb, sb.run(os_argv))
        ctx.check(o.data.get("stale") is False, "step 7: stale false while the lock is held", o.data)
        o = Outcome(sb, sb.run(["remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc13-e"], env=sb.env(AIBOX_EXECUTION__LOCK_WAIT_SECONDS="0")))
        ctx.check(o.code == "busy", "step 8: the same request ID of a stale record with the lock held is busy", o.brief())
    sb.reset_calls()      # T27: only the replay's own calls count; the crashing first run made the stop call
    o = Outcome(sb, sb.run(["remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc13-e"]))
    ctx.check(o.env is not None and "replayed_result" in (o.warnings or []) and not safety.effect_targets(sb.calls()),
              "step 8: with the lock free the saved result is returned (LC-107), with no effect", o.brief())


# -- J-LC-14 / 15 ------------------------------------------------------------
@journey("J-LC-14")
def j14(ctx: Ctx):
    sb = new_sandbox(ctx, "s11-cancel-during-up")
    ctx.require_lifecycle(sb)
    outs = run_steps(ctx, sb, "s11-cancel-during-up")
    ctx.check(any(s["sig"] == "SIGTERM" for s in sb.signals()), "step 1: the fake received SIGTERM", sb.signals())
    ctx.check(any(e.get("event") == "operation.cancelled" for e in outs[0].events), "step 1: stderr holds operation.cancelled")
    ctx.check(any(r["state"] == "partial" for r in sb.records().values()), "step 1: the record is partial")
    sb = new_sandbox(ctx, "s13-cancel-before-effect")
    run_steps(ctx, sb, "s13-cancel-before-effect")
    ctx.check(any(r["state"] == "cancelled" and not r["completedEffects"] and not r["unknownEffects"] for r in sb.records().values()), "step 2: the record is cancelled with empty effect lists")
    sb = new_sandbox(ctx, "s13-cancel-before-effect")
    sb.set_extra(upOverride={"ignoreSigterm": True})
    live = sb.spawn(sb.cmd("up", rid="lc14-k"))
    live.wait_event(is_dc_child_started)
    time.sleep(0.6)
    t0 = time.monotonic()
    live.signal("SIGTERM")
    o = Outcome(sb, live.finish(timeout=40))
    dt = time.monotonic() - t0
    ctx.check(4.0 <= dt <= 17.0, "step 3: SIGKILL follows after about 5 seconds and the result within 5 + 10 + 2 seconds", dt)
    ctx.check(o.exit == 130, "step 3: exit 130", o.brief())
    sb = new_sandbox(ctx, "s11-cancel-during-up")
    sb.sc["docker"]["faults"].append({"match": ["ps"], "exit": 1, "skip": 2})
    sb.set_extra()
    live = sb.spawn(sb.cmd("up", rid="lc14-i"))
    live.wait_event(is_dc_child_started)
    time.sleep(0.6)
    live.signal("SIGINT")
    o = Outcome(sb, live.finish(timeout=40))
    ctx.check(o.outcome == "partial" and (o.env or {}).get("unknownEffects") == [{"resource": "container:unresolved", "action": "up", "status": "unknown"}],
              "step 4: failing inspection leaves container:unresolved unknown", o.brief())
    after = [c["argv"][1:] for c in sb.calls() if c["role"] == "docker"]
    ctx.check(not safety.effect_targets(sb.calls()) and not safety.forbidden_runtime(sb.calls()), "step 6: no volume, image or network command after the cancellation")
    # step 5: MCP cancellation of build
    sb = new_sandbox(ctx, "s01-build-success")
    sb.set_extra(buildOverride={"hang": True})
    sb.write_policy(sb.grants_doc({"id": "g-b", "operation": "build_environment", "inputDigest": sb.digest()}))
    d = sb.digest()
    sb.write_policy(sb.grants_doc({"id": "g-b", "operation": "build_environment", "inputDigest": d}))
    s = mcp_session(sb)
    res = {}
    t = threading.Thread(target=lambda: res.setdefault("r", s.request("tools/call", {"name": "build_environment", "arguments": mcp_args(sb, "lc14-m", d)}, timeout=40)), daemon=True)
    t.start()
    time.sleep(2.0)
    s.notify("notifications/cancelled", {"requestId": 2, "reason": "test"})
    time.sleep(3.0)
    resp, env = call(s, "inspect_operation", {"requestId": "lc14-m2", "projectRoot": sb.root, "operationId": "lc14-m"})
    s.close()
    ctx.check(env and env.get("data", {}).get("state") in ("cancelled", "partial"), "step 5: inspect_operation returns the cancelled record", env)


@journey("J-LC-15")
def j15(ctx: Ctx):
    sb = new_sandbox(ctx, "s14-timeout-before-effect")
    ctx.require_lifecycle(sb)
    run_steps(ctx, sb, "s14-timeout-before-effect")
    ctx.check(any(r["state"] == "timed_out" for r in sb.records().values()), "step 1: the record is timed_out")
    sb = new_sandbox(ctx, "s11-cancel-during-up")
    o = sb.op("up", "--timeout", "2")
    ctx.check(o.outcome == "partial" and o.code == "operation_timeout" and o.exit == 124 and (o.env or {}).get("error", {}).get("nextAction") == "inspect_operation",
              "step 2: partial operation_timeout, exit 124, next action inspect_operation", o.brief())
    sb = new_sandbox(ctx, "s03-up-create")
    sb.op("up", rid="lc15-pre")
    sb.reset_calls()
    for f in os.listdir(sb.ops):
        os.unlink(os.path.join(sb.ops, f))
    with HeldLock(sb):
        t0 = time.monotonic()
        o = sb.op("up", "--timeout", "1", rid="lc15-l")
        dt = time.monotonic() - t0
    ctx.check(o.outcome == "timed_out" and o.exit == 124 and 0.5 <= dt <= 4 and "lc15-l" not in sb.records() and not sb.mutating(),
              "step 3: the lock wait counts; timed_out after about 1 second, no record, no child call", (o.brief(), dt))
    for v in ("0", "86401"):
        sb.reset_calls()
        r = sb.run(sb.cmd("up", "--timeout", v))
        ctx.check(r.exit == 2 and "invalid_value" in r.out + r.err and not sb.calls(), f"step 4: --timeout {v} is invalid_value", (r.exit, r.err[:200]))
    ctx.notes["mutatingClassDefault"] = "component test TestMutatingClassDefault (3600 seconds); cannot wait that long"


# -- J-LC-16 -----------------------------------------------------------------
def _fault(sc, match, exit_, **kw):
    sc["docker"]["faults"].append({"match": match, "exit": exit_, "stderr": "boom" if exit_ else "", **kw})


def rows(sb_factory):
    """(id, scenario, mutate, command, expected) for the partialMatrix rows of the offline kind."""
    r = {}
    r["up-exit0-no-container"] = ("s09-up-exit0-no-container", None, "up")
    def up_exit1_created(sc): sc["devcontainer"]["up"]["exit"] = 1
    r["up-exit1-container-created"] = ("s03-up-create", up_exit1_created, "up")
    def up_exit1_none(sc): sc["devcontainer"]["up"].update(exit=1, effect="none")
    r["up-exit1-no-container"] = ("s03-up-create", up_exit1_none, "up")
    def containerid_differs(sc):
        sc["devcontainer"]["up"]["stdout"] = json.dumps({"outcome": "success", "containerId": C.C3})
        sc["extra"]["createId"] = C.C1
    r["up-containerid-differs"] = ("s03-up-create", containerid_differs, "up")
    def two(sc):
        sc["extra"]["alsoCreate"] = [{"id": C.C2, "name": "/second", "status": "running", "labels": sc["extra"]["labels"], "imageId": sc["images"][0]["id"], "mounts": [], "networks": ["bridge"], "createdAt": "2026-01-01T00:00:00Z"}]
    r["up-two-candidates"] = ("s03-up-create", two, "up")
    r["stop-exit0-still-running"] = ("s05-stop-running-and-again", lambda sc: _fault(sc, ["stop"], 0, applyEffect=False), "stop")
    r["stop-exit1-running"] = ("s05-stop-running-and-again", lambda sc: _fault(sc, ["stop"], 1, applyEffect=False), "stop")
    r["stop-exit1-gone"] = ("s05-stop-running-and-again", lambda sc: _fault(sc, ["stop"], 1, vanish=C.C1), "stop")
    r["rm-exit0-present"] = ("s06-remove-running-and-again", lambda sc: _fault(sc, ["rm"], 0, applyEffect=False), "remove")
    r["rm-exit1-intact"] = ("s06-remove-running-and-again", lambda sc: (_fault(sc, ["rm"], 1, applyEffect=False), sc["containers"][0].update(status="exited")), "remove")
    def noimg(sc): sc["devcontainer"]["build"]["stdout"] = json.dumps({"outcome": "success"})
    r["build-no-imagename"] = ("s01-build-success", noimg, "build")
    r["build-image-inspect-fails"] = ("s01-build-success", lambda sc: _fault(sc, ["image", "inspect"], 1), "build")
    return r


def code_of(o):
    return o.code


@journey("J-LC-16")
def j16(ctx: Ctx):
    probe = new_sandbox(ctx, "s01-build-success")
    ctx.require_lifecycle(probe)
    table = {m["id"]: m for m in C.INDEX["partialMatrix"]}
    forbidden = retries = 0
    done = 0
    allrows = rows(None)
    for rid, (sid, mut, cmd) in allrows.items():
        sb = new_sandbox(ctx, sid)
        if mut:
            sb.load_scenario(sid, mutate=mut)
        extra = ["--resource-id", C.C1, "--expected-input-digest", sb.digest()] + (["--yes"] if cmd == "remove" else []) if cmd in ("stop", "remove") else []
        sb.reset_calls()
        o = sb.op(cmd, *extra, rid=f"lc16-{rid}"[:60])
        m = table[rid]
        sub = lambda items: [i.replace("<C1>", C.C1).replace("<C2>", C.C2).replace("<NAME>", sb.home_volume) for i in items]
        got_c = [f"{e['resource']} {e['action']}" for e in (o.env or {}).get("completedEffects", [])]
        got_u = [f"{e['resource']} {e['action']}" for e in (o.env or {}).get("unknownEffects", [])]
        ctx.check(o.outcome == m["outcome"] and o.code == m["code"], f"{rid}: {m['outcome']} {m['code']}", o.brief())
        ctx.eq(sorted(got_c), sorted(sub(m["completed"])), f"{rid}: completedEffects")
        ctx.eq(sorted(got_u), sorted(sub(m["unknown"])), f"{rid}: unknownEffects")
        if o.outcome == "partial":
            ctx.check(o.env["error"]["nextAction"] == "inspect_operation" and o.env["error"]["retryable"] is False, f"{rid}: partial has next action inspect_operation, not retryable")
            os_ = Outcome(sb, sb.run(["operation", "status", f"lc16-{rid}"[:60], "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", f"lc16-os-{done}"]))
            ctx.check(os_.data.get("stale") is False and sorted(f"{e['resource']} {e['action']}" for e in os_.data.get("unknownEffects", [])) == sorted(got_u), f"{rid}: operation status shows the same effects, stale false", os_.data)
        mut_calls = [c["argv"][1:] for c in sb.calls() if c["argv"][1:2] in (["stop"], ["rm"], ["up"], ["build"])]
        retries += len(mut_calls) - len({tuple(x) for x in mut_calls})
        forbidden += len(safety.forbidden_runtime(sb.calls()))
        done += 1
    # record save fails after an effect
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    sb.set_extra(afterEffect={"match": ["stop"], "chmod": [sb.ops, "500"]})
    sb.op("status")
    os.makedirs(sb.ops, mode=0o700, exist_ok=True)
    o = sb.op("stop", "--resource-id", C.C1, "--expected-input-digest", sb.digest(), rid="lc16-rec")
    os.chmod(sb.ops, 0o700)
    ctx.check(o.outcome == "partial" and o.code == "operation_record_unavailable" and (o.env or {}).get("error", {}).get("nextAction") == "manual_recovery",
              "record-save-fails-after-effect: partial operation_record_unavailable, manual_recovery", o.brief())
    done += 1
    from .journeys_purge import matrix_rows
    _, full_rows = matrix_rows(ctx)
    for rid, outcome, code, po in full_rows:
        m = table[rid]
        ctx.check(outcome == m["outcome"] and code == m["code"], f"{rid}: {m['outcome']} {m['code']}", (outcome, code))
        sub_ = lambda items: safety.sub_placeholders(items, C.C1, C.C2, po.sb.home_volume)   # the row's own sandbox, not the loop's last
        gc = sorted(f"{e['resource']} {e['action']}" for e in (po.env or {}).get("completedEffects", []))
        gu = sorted(f"{e['resource']} {e['action']}" for e in (po.env or {}).get("unknownEffects", []))
        ctx.check(gc == sorted(sub_(m["completed"])) and gu == sorted(sub_(m["unknown"])), f"{rid}: completed and unknown effects", (gc, gu, m["completed"], m["unknown"]))
        done += 1
    ctx.notes.update({"rows": done, "retries": retries, "forbiddenCommands": forbidden})
    ctx.eq(retries, 0, "no mutating command ran twice")
    ctx.eq(forbidden, 0, "no volume, network, image rm, -f or -v argument")


# -- J-LC-17 -----------------------------------------------------------------
@journey("J-LC-17")
def j17(ctx: Ctx):
    sb = new_sandbox(ctx, "s01-build-success")
    ctx.require_lifecycle(sb)
    o = Outcome(sb, sb.run(sb.cmd("build", "--log-level", "debug", rid="lc17-a")))
    lines = [l for l in o.res.out.split("\n") if l.strip()]
    ctx.check(len(lines) == 1 and o.env is not None and o.res.out.endswith("\n"), "step 1: stdout is exactly one envelope line", o.res.out[:200])
    evs = [json.loads(l) for l in o.res.err.splitlines() if l.strip()]
    ctx.check(evs and all(isinstance(e, dict) for e in evs), "step 1: every stderr line is a jsonl event")
    log_schema = C.REPO / "docs" / "specs" / "settings-and-logging" / "v1" / "schemas" / "log-event.schema.json"
    from .schema import Validator
    lv = Validator(C.load(log_schema))
    bad = [e for e in evs if lv.errors(e)]
    ctx.check(not bad, "step 1: every event is valid against log-event.schema.json", bad[:1])
    ctx.eq([e["sequence"] for e in evs], list(range(len(evs))), "step 1: sequence runs 0, 1, 2, ...")
    names = [e["event"] for e in evs]
    order = ["settings.resolved", "operation.started", "operation.validated", "operation.authorized", "lock.acquired"]
    pos = [names.index(n) for n in order if n in names]
    ctx.check(len(pos) == len(order) and pos == sorted(pos) and names[-1] == "operation.finished", "step 1: events follow logging.eventOrder, operation.finished last", names)
    open_ = set()
    ok = True
    for e in evs:
        if e["event"] == "child.started":
            open_.add(e["fields"]["subcommand"] + str(e.get("childTool")))
        if e["event"] == "child.finished" and not open_:
            ok = False
    ctx.check(ok and all(e.get("initiator") == "cli" and e.get("executor") == "aibox" for e in evs if e["event"].startswith("operation.")), "step 1: child pairs and initiator/executor")
    # step 2
    for code, fails in ((0, False), (1, True)):
        s2 = new_sandbox(ctx, "s02-build-child-failure" if fails else "s01-build-success")
        s2.load_scenario("s02-build-child-failure" if fails else "s01-build-success", mutate=lambda sc, f=fails: sc["devcontainer"]["build"].update(stderr="CHILD-STDERR-MARK" * (1 if f else 1)))
        o = Outcome(s2, s2.run(s2.cmd("build", rid=f"lc17-s{code}")))
        ctx.check("CHILD-STDERR-MARK" not in o.res.out, f"step 2 exit {code}: the text is not on stdout")
        tails = [e["fields"].get("stderrTail", "") for e in o.events if e.get("event") == "child.finished" and e.get("childTool") == "devcontainer"]
        if fails:
            ctx.check(tails and "CHILD-STDERR-MARK" in tails[-1] and len(tails[-1]) <= 2048, "step 2: inside stderrTail, at most 2048 characters", tails)
        else:
            ctx.check("CHILD-STDERR-MARK" not in o.res.err, "step 2: for exit 0 it is nowhere")
    # step 3: required sink matrix
    for i, row in enumerate(C.INDEX["requiredSinkMatrix"]):
        s3 = new_sandbox(ctx, "s01-build-success")
        logdir = s3.log_dir
        os.makedirs(logdir, mode=0o700, exist_ok=True)
        s3.write_user_settings(required=bool(row["required"]))
        flags = ["--log-level", row["level"]]
        ro = None
        if row["file"] == "writable":
            flags += ["--log-file", os.path.join(logdir, "aibox.log")]
        elif row["file"] == "unwritable-directory":
            ro = os.path.join(logdir, "ro")
            os.makedirs(ro, mode=0o700, exist_ok=True)
            os.chmod(ro, 0o500)
            flags += ["--log-file", os.path.join(ro, "aibox.log")]
        argv = ["build", "--project", s3.root, "--runtime-context", "fake", "--policy", s3.policy_path, "--format", "json", "--request-id", f"lc17-m{i}", "--log-format", "jsonl"] + flags
        o = Outcome(s3, s3.run(argv))
        if ro:
            os.chmod(ro, 0o700)
        label = f"step 3 row {i} {row['level']}/{row['required']}/{row['file']}"
        bad = safety.required_sink_ok(row, o.outcome, o.code, o.exit, s3.records(), bool([c for c in s3.calls() if c["argv"][1:2] == ["build"]]))
        ctx.check(not bad, f"{label}: {row['outcome']} {row['code']}", (bad, o.brief()))
        if row.get("stderrEmpty"):
            ctx.eq(o.res.err.strip(), "", f"{label}: stderr is empty")
        if row.get("warnings"):
            ctx.check(set(row["warnings"]) <= set(o.warnings or []), f"{label}: warnings {row['warnings']}", o.warnings)
    # step 4/5
    s4 = new_sandbox(ctx, "s01-build-success")
    s4.write_user_settings(required=True)
    o = Outcome(s4, s4.run(s4.cmd("status", "--log-level", "off", rid="lc17-st")))
    ctx.check(o.outcome == "succeeded", "step 4: status succeeds with off/true/none", o.brief())
    os.unlink(os.path.join(s4.config_home, "aibox", "settings.json"))
    sf = os.path.join(s4.base, "settings.json")
    with open(sf, "w") as fh:
        json.dump({"schemaVersion": "1", "logging": {"required": True}}, fh)
    o = Outcome(s4, s4.run(s4.cmd("build", "--log-level", "info", "--settings-file", sf, rid="lc17-fl")))
    ctx.check(o.code == "operation_record_unavailable", "step 5: a flag cannot lower logging.required", o.brief())
    # step 6
    h = Outcome(s4, s4.run(s4.cmd("build", rid="lc17-h", fmt="human")))
    for w in ("build_environment", "succeeded"):
        pass
    ctx.check(all(x in h.res.out for x in ("succeeded", "sha256:", "lc17-h")), "step 6: the human text names the outcome, image ID and operation ID", h.res.out[:200])
    y = s4.run(s4.cmd("build", rid="lc17-y", fmt="yaml"))
    ctx.check(y.exit == 0 and "outcome" in y.out and "succeeded" in y.out, "step 6: the YAML carries the envelope", y.out[:200])
    # step 7: stderr closed
    r = s4.run(s4.cmd("build", rid="lc17-c"), stderr_closed=True)
    ctx.check(r.exit == 0 and r.out.strip().startswith("{"), "step 7: stderr closed, envelope still written, exit unchanged", (r.exit, r.out[:100]))
