"""J-LC-18 to J-LC-26: redaction, CLI and MCP parity, exit codes, rebuild, dependencies, attach, status, host harness, docs."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import time

from . import contract as C
from . import safety, schema
from .framework import Ctx, journey
from .mcp import is_rejected
from .sandbox import Outcome, parse_events
from .inputset import expected_input_files, input_files_errors
from .scenarios import new_sandbox, run_steps, seed_start_record
from .tools import call, mcp_args, mcp_session, run_tty


def scan(paths_text: dict[str, str], needles: list[str]) -> dict[str, list[str]]:
    return {k: [n for n in needles if n in v] for k, v in paths_text.items() if any(n in v for n in needles)}


def store_text(sb) -> str:
    out = []
    for root in (sb.ops, sb.sdir):
        if os.path.isdir(root):
            for f in sorted(os.listdir(root)):
                if f.endswith((".json", ".log")) and f not in ("state.json", "scenario.json"):
                    out.append(open(os.path.join(root, f), errors="replace").read())
    return "\n".join(out)


# -- J-LC-18 -----------------------------------------------------------------
@journey("J-LC-18")
def j18(ctx: Ctx):
    sb = new_sandbox(ctx, "s03-up-create")
    ctx.require_lifecycle(sb)
    c1, c2 = "CANARY-" + os.urandom(8).hex(), "CANARY-" + os.urandom(8).hex()
    env = sb.env(GH_TOKEN=c1, FOO_SECRET=c2, SSH_AUTH_SOCK="/tmp/agent.sock", DOCKER_CONFIG="/tmp/dc", DOCKER_CONTEXT="remote")
    os.makedirs(sb.log_dir, mode=0o700, exist_ok=True)
    log = os.path.join(sb.log_dir, "j18.log")
    texts = {}
    for cmd in ("up", "stop", "remove"):
        extra = [] if cmd == "up" else ["--resource-id", C.C1, "--expected-input-digest", sb.digest()] + (["--yes"] if cmd == "remove" else [])
        r = sb.run(sb.cmd(cmd, *extra, "--log-file", log, rid=f"lc18-{cmd}"), env=env)
        texts[cmd] = r.out + r.err
    calls = sb.calls()
    ctx.check(not safety.child_env_violations(calls, os.path.dirname(sb.runtime)), "step 1: children get only PATH, HOME, LANG", safety.child_env_violations(calls, sb.fakes))
    want = f"{sb.fakes}:/usr/local/bin:/usr/bin:/bin"
    ctx.check(calls and all(c.get("path") == want for c in calls), "step 1: PATH is <runtime dir>:/usr/local/bin:/usr/bin:/bin", {c.get("path") for c in calls})
    ctx.check(not [n for c in calls for n in c["env"] if n in ("GH_TOKEN", "FOO_SECRET", "SSH_AUTH_SOCK", "DOCKER_CONFIG", "DOCKER_CONTEXT")], "step 1: none of the five names reaches a child")
    # step 2
    s2 = new_sandbox(ctx, "s02-build-child-failure")
    s2.load_scenario("s02-build-child-failure", mutate=lambda sc: sc["devcontainer"]["build"].update(stderr=f"token={c1} again {c1}"))
    s2.set_extra(splitStderr=True)
    r = s2.run(s2.cmd("build", rid="lc18-f"), env=s2.env(GH_TOKEN=c1, FOO_SECRET=c2))
    h = s2.run(s2.cmd("build", rid="lc18-h", fmt="human"), env=s2.env(GH_TOKEN=c1, FOO_SECRET=c2))
    o = Outcome(s2, r)
    tails = [e["fields"].get("stderrTail", "") for e in o.events if e.get("event") == "child.finished"]
    ctx.check(tails and c1 not in "".join(tails), "step 2: redacted in stderrTail even split across writes", tails)
    ctx.check(c1 not in json.dumps(o.env) and c1 not in h.out + h.err and c1 not in store_text(s2), "step 2: redacted in the message, the record and the human format")
    # step 3
    found = scan({"stdout+stderr": "".join(texts.values()), "log": open(log).read() if os.path.exists(log) else "", "stores": store_text(sb),
                  "calls": json.dumps(calls)}, [c1, c2] + C.NEVER_PASSED)
    ctx.check(not found, "step 3: no canary and no neverPassed option in stdout, stderr, the log, the records or calls.log", found)
    # step 4
    s4 = new_sandbox(ctx, "s03-up-create")
    o = Outcome(s4, s4.run(s4.cmd("status", rid="lc18-u"), env=s4.env(DOCKER_HOST="unix:///fake.sock")))
    ctx.check(o.outcome == "succeeded" and all("DOCKER_HOST" in c["env"] for c in s4.calls()), "step 4: DOCKER_HOST=unix:// is passed to children", s4.calls() and s4.calls()[0]["env"])
    s5 = new_sandbox(ctx, "s03-up-create")
    s5.set_extra(endpoint="tcp://x")
    o = Outcome(s5, s5.run(s5.cmd("up", rid="lc18-t"), env=s5.env(DOCKER_HOST="tcp://x")))
    ctx.check(o.code == "remote_runtime_unsupported" and o.exit == 4, "step 4: tcp:// is remote_runtime_unsupported", o.brief())


# -- J-LC-19 -----------------------------------------------------------------
CASES = ("success", "no_change", "not_authorized", "identity_changed", "input_changed")
OPS = ("build", "start", "stop", "remove", "rebuild", "inspect_environment", "inspect_operation")
TOOL = {"build": "build_environment", "start": "start_environment", "stop": "stop_environment", "remove": "remove_environment",
        "rebuild": "rebuild_environment", "inspect_environment": "inspect_environment", "inspect_operation": "inspect_operation"}
CLI = {"build": "build", "start": "up", "stop": "stop", "remove": "remove", "rebuild": "rebuild", "inspect_environment": "status", "inspect_operation": "operation status"}
SCEN = {"build": "s01-build-success", "start": "s03-up-create", "stop": "s05-stop-running-and-again", "remove": "s06-remove-running-and-again",
        "rebuild": "s10-rebuild-preflight-failure", "inspect_environment": "s05-stop-running-and-again", "inspect_operation": "s01-build-success"}


def pair_env(sb, op, case, via):
    """One logical request in the sandbox `sb`; via is 'cli' or 'mcp'. Returns (envelope, exit/isError)."""
    rid = f"lc19-{op}-{case}"
    args = {}
    edited = None
    if op in ("stop", "remove", "rebuild"):
        args["resourceId"] = ("ab" * 32) if case == "identity_changed" else C.C1
    if op == "inspect_environment" and case == "identity_changed":
        args["resourceId"] = "ab" * 32
    if op == "inspect_operation":
        args["operationId"] = "unknown-op" if case in ("identity_changed",) else "lc19-pre"
    if case == "identity_changed" and op in ("build", "start"):
        doc = sb.policy_doc()
        doc["runtimeContexts"][0]["endpointFingerprint"] = "sha256:" + "ab" * 32
        sb.write_policy(doc)
        edited = doc
    if case == "not_authorized":
        doc = sb.policy_doc()
        doc["operations"] = [o for o in doc["operations"] if o != TOOL[op]]
        sb.write_policy(doc)
        edited = doc
    d = sb.digest()                     # D10: after the policy edit; the fingerprint is part of the digest
    if case == "input_changed":
        d = "sha256:" + "cd" * 32
    if via == "cli":
        argv = CLI[op].split(" ")
        if op == "inspect_operation":
            argv += [args["operationId"]]
        else:
            if op != "inspect_environment" or "resourceId" in args:
                if "resourceId" in args:
                    argv += ["--resource-id", args["resourceId"]]
            if op != "inspect_environment" or case == "input_changed":
                argv += ["--expected-input-digest", d]
            if op in ("remove", "rebuild"):
                argv += ["--yes"]
        res = sb.run(argv + sb.common(rid))
        o = Outcome(sb, res)
        return o.env, (o.exit, o.events)
    grant = {"id": "g", "operation": TOOL[op], "inputDigest": d}
    if "resourceId" in args:
        grant["resourceId"] = args["resourceId"]
    if case != "not_authorized" and op not in ("inspect_environment", "inspect_operation"):
        sb.write_policy(sb.grants_doc(grant, base=edited))
    elif case != "not_authorized":
        pass
    s = mcp_session(sb)
    try:
        a = {"requestId": rid, "projectRoot": sb.root, "runtimeContext": "fake", **args}
        if op == "inspect_operation":
            a.pop("runtimeContext")           # the closed inspect_operation branch has no runtimeContext (T10)
        if op != "inspect_operation":
            if op != "inspect_environment" or case == "input_changed":
                a["expectedInputDigest"] = d
        if op in ("remove", "rebuild"):
            a["acknowledgeDisruption"] = True
        resp, env = call(s, TOOL[op], a)
    finally:
        s.close()
    return env, is_rejected(resp)


@journey("J-LC-19")
def j19(ctx: Ctx):
    probe = new_sandbox(ctx, "s01-build-success")
    ctx.require_lifecycle(probe)
    pairs = diffs = 0
    for op in OPS:
        for case in CASES:
            if op == "inspect_operation" and case in ("input_changed", "no_change", "not_authorized"):
                pass
            envs, calls_, recs = [], [], []
            for via in ("cli", "mcp"):
                sb = new_sandbox(ctx, SCEN[op])
                if op == "inspect_operation":
                    sb.op("build", rid="lc19-pre")
                if case == "no_change":
                    if op == "start":
                        seed_start_record(sb, sb.digest()) if False else sb.op("up", rid="lc19-seed")
                        sb.sc and None
                    if op == "stop":
                        sb.edit_state(lambda st: st["containers"][C.C1].update(status="exited"))
                    if op == "remove":
                        sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes", rid="lc19-pre-rm")
                sb.reset_calls()
                env, extra = pair_env(sb, op, case, via)
                envs.append((env, extra))
                calls_.append(sb.norm_calls())
                recs.append({k: (v["state"], v["lastConfirmedStep"], v["completedEffects"], v["unknownEffects"]) for k, v in sb.records().items() if k.startswith("lc19-" + op)})
                envs[-1] = (sb.normalize(env) if env else None, extra)
            pairs += 1
            (e1, x1), (e2, x2) = envs
            def strip(e):
                if not e:
                    return e
                e = json.loads(json.dumps(e))
                for k in ("observedAt",):
                    (e.get("data") or {}).pop(k, None)
                e["actors"] = None
                return e
            same = strip(e1) == strip(e2) and calls_[0] == calls_[1] and recs[0] == recs[1]
            diffs += 0 if same else 1
            ctx.check(same, f"step 1 {op}/{case}: CLI and MCP agree", {"cli": e1, "mcp": e2, "callsEq": calls_[0] == calls_[1]})
            if e2:
                ctx.check(x2 == (e2.get("outcome") not in ("succeeded", "no_change")), f"step 2 {op}/{case}: isError matches the outcome", (x2, e2.get("outcome")))
                code = (e2.get("error") or {}).get("code")
                ctx.check(x1[0] == (C.INTERFACES["errors"]["codes"][code]["exit"] if code else (6 if e2.get("outcome") == "rebuild_required" else 0)), f"step 2 {op}/{case}: CLI exit code", x1[0])
    ctx.notes.update({"pairs": pairs, "differences": diffs})
    s = mcp_session(probe)
    resp, env = call(s, "build_environment", {"requestId": "lc19-bad"})
    s.close()
    ctx.check(env is None and ("error" in resp or is_rejected(resp)), "step 3: a malformed MCP call is a protocol error", resp)
    r = probe.run(["build", "--format", "xml"] + probe.common()[:4])
    ctx.check(r.exit == 2 and ("usage_error" in r.err + r.out or "invalid_value" in r.err + r.out), "step 3: the same defect in the CLI is usage_error or invalid_value", (r.exit, r.err[:160]))


# -- J-LC-20 -----------------------------------------------------------------
def _simple(sid, cmd, *extra, mut=None, after=None):
    def run(ctx):
        sb = new_sandbox(ctx, sid)
        if mut:
            sb.load_scenario(sid, mutate=mut)
        if after:
            after(sb)
        flags = []
        for x in extra:                       # a callable yields flags from the sandbox (T4)
            flags += list(x(sb)) if callable(x) else [x]
        return Outcome(sb, sb.run(sb.cmd(cmd, *flags, rid="lc20"))), sb
    return run


def code_scenarios():
    S = {}
    rm = lambda sb: ["--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes"]
    st = lambda sb: ["--resource-id", C.C1, "--expected-input-digest", sb.digest()]
    S["invalid_input"] = _simple("s05-stop-running-and-again", "stop", lambda sb: ["--resource-id", "lc-minimal", "--expected-input-digest", sb.digest()])
    S["input_changed"] = _simple("s01-build-success", "build", "--expected-input-digest", "sha256:" + "cd" * 32)
    S["unsupported_state"] = _simple("s05-stop-running-and-again", "stop", st, after=lambda sb: sb.edit_state(lambda s: s["containers"][C.C1].update(status="paused")))
    S["ambiguous_environment"] = _simple("s08-ambiguous-and-decoys", "up")
    S["identity_changed"] = _simple("s05-stop-running-and-again", "stop", "--resource-id", "ab" * 32, "--expected-input-digest", lambda sb: [sb.digest()])
    S["not_authorized"] = _simple("s06-remove-running-and-again", "remove", st)
    S["child_failed"] = _simple("s02-build-child-failure", "build")
    S["postcondition_failed"] = _simple("s09-up-exit0-no-container", "up")
    S["operation_timeout"] = _simple("s14-timeout-before-effect", "up", "--timeout", "2")
    S["dependency_incompatible"] = _simple("s01-build-success", "build", mut=lambda sc: sc["devcontainer"].update(version="0.88.0"))
    S["unsupported_definition"] = None
    return S


@journey("J-LC-20")
def j20(ctx: Ctx):
    probe = new_sandbox(ctx, "s01-build-success")
    ctx.require_lifecycle(probe)
    codes = C.INTERFACES["errors"]["codes"]
    seen = 0
    for code, runner in code_scenarios().items():
        if runner is None:
            continue
        o, sb = runner(ctx)
        spec = codes[code]
        ok = o.env is not None and not schema.validate("operation-result", o.env)
        ctx.check(ok, f"step 1 {code}: the result validates", o.res.out[:200])
        ctx.check(o.code == code and (o.env or {}).get("error", {}).get("category") == spec["category"] and
                  (o.env or {}).get("error", {}).get("retryable") == spec["retryable"] and o.exit == spec["exit"] and o.outcome in spec["outcomes"],
                  f"step 1 {code}: category, retryable, outcome and exit {spec['exit']} equal the table", o.brief())
        seen += 1
    # the codes whose scenarios are the other journeys' own are listed so a gap is visible
    ctx.notes["codesExercisedHere"] = seen
    ctx.notes["codesExercisedByOtherJourneys"] = sorted(set(codes) - set(code_scenarios()) - {"internal_error"})
    bad = [p for p in C.INDEX["valid"]["invalidResults"] if not schema.validate("operation-result", C.load(C.SPEC / p))]
    ctx.eq(bad, [], "step 2: the five-plus invalid fixtures are rejected by the schema")
    r = probe.run(["build", "--format", "json", "--no-such-flag"])
    o = Outcome(probe, r)
    ctx.check(r.exit == 2 and (o.env is None or (o.outcome in ("failed", "refused") and o.env.get("operation") == "invalid_request" and o.code == "invalid_input" and "target" not in o.env and "inputDigest" not in o.env)),
              "step 3: an unparseable CLI call is exit 2 (operation invalid_request, code invalid_input, no target and inputDigest where an envelope is written)", (r.exit, r.out[:200]))
    s = mcp_session(probe)
    resp, env = call(s, "stop_environment", {"requestId": "bad id with spaces", "projectRoot": "relative"})
    s.close()
    ctx.check(env is None or (env.get("operation") == "invalid_request" and env.get("error", {}).get("code") == "invalid_input" and "target" not in env), "step 3: an unparseable MCP call", resp)
    ctx.notes["internal_error"] = "component test TestInternalErrorMapping (no input causes it)"


# -- J-LC-21 -----------------------------------------------------------------
def _rebuild_ok(sc):
    sc["devcontainer"]["build"].update(exit=0, stderr="", stdout=json.dumps({"outcome": "success", "imageName": ["vsc-lc-minimal-0a1b2c:latest"]}), effect="build_image")
    sc["buildResultImage"] = dict(sc["images"][0])
    sc["devcontainer"]["up"].update(stdout=json.dumps({"outcome": "success", "containerId": C.C2}), effect="create_container")


@journey("J-LC-21")
def j21(ctx: Ctx):
    sb = new_sandbox(ctx, "s10-rebuild-preflight-failure")
    ctx.require_lifecycle(sb)
    run_steps(ctx, sb, "s10-rebuild-preflight-failure")
    ctx.check(not safety.effect_targets(sb.calls()) and sb.state()["containers"][C.C1]["status"] == "running", "step 1: no stop, no rm, the container still runs")
    ctx.check(any(r["state"] == "failed" for r in sb.records().values()), "step 1: the record is failed")
    sb = new_sandbox(ctx, "s10-rebuild-preflight-failure")
    sb.load_scenario("s10-rebuild-preflight-failure", mutate=_rebuild_ok)
    d = sb.digest()
    sb.reset_calls()
    o = sb.op("rebuild", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc21-ok")
    order = [c["argv"][1:3] for c in sb.calls() if c["argv"][1:2] in (["build"], ["stop"], ["rm"], ["up"])]
    ctx.eq([x[0] for x in order], ["build", "stop", "rm", "up"], "step 2: calls in order build, stop, rm, up")
    ctx.check(o.outcome == "succeeded" and o.data.get("previousResourceId") == C.C1 and o.env.get("target", {}).get("resourceId") == C.C2 and o.data.get("preflightImages"),
              "step 2: previousResourceId C1, target C2, preflightImages", o.data)
    rec = sb.records().get("lc21-ok", {})
    ctx.eq([e["action"] for e in rec.get("completedEffects", [])], ["build", "stop", "remove", "up"], "step 2: completed effects in order")
    sb2 = new_sandbox(ctx, "s10-rebuild-preflight-failure")
    sb2.load_scenario("s10-rebuild-preflight-failure", mutate=_rebuild_ok)
    sb2.op("rebuild", "--resource-id", C.C1, "--expected-input-digest", sb2.digest(), "--yes", "--no-cache", rid="lc21-nc")
    b = [c["argv"] for c in sb2.calls() if c["argv"][1:2] == ["build"]]
    u = [c["argv"] for c in sb2.calls() if c["argv"][1:2] == ["up"]]
    ctx.check(b and "--no-cache" in b[0] and u and "--build-no-cache" in u[0], "step 3: preflight --no-cache and up --build-no-cache")
    # step 4
    sb3 = new_sandbox(ctx, "s10-rebuild-preflight-failure")
    def up_fail(sc):
        _rebuild_ok(sc)
        sc["devcontainer"]["up"].update(exit=1, effect="none")
    sb3.load_scenario("s10-rebuild-preflight-failure", mutate=up_fail)
    o = sb3.op("rebuild", "--resource-id", C.C1, "--expected-input-digest", sb3.digest(), "--yes", rid="lc21-uf")
    got = [e["action"] for e in (o.env or {}).get("completedEffects", [])]
    # T17: the preflight build is a confirmed effect of the same record (record.sequences.rebuild_environment)
    ctx.check(o.outcome == "partial" and o.code == "child_failed" and o.exit == 5 and got == ["build", "stop", "remove"] and
              [e["resource"] for e in o.env.get("unknownEffects", [])] == ["container:unresolved"], "step 4: partial child_failed with stop and remove completed, up unknown", o.brief())
    sb3.sc["devcontainer"]["up"].update(exit=0, effect="create_container")
    sb3.sc["devcontainer"]["up"]["stdout"] = json.dumps({"outcome": "success", "containerId": C.C2})
    sb3.set_extra()
    o = sb3.op("up", rid="lc21-after")
    ctx.check(o.outcome == "succeeded", "step 4: aibox up afterwards creates a container", o.brief())
    # step 5/6
    sb4 = new_sandbox(ctx, "s10-rebuild-preflight-failure")
    sb4.edit_state(lambda st: st["containers"].clear())
    o = sb4.op("rebuild", "--resource-id", C.C1, "--expected-input-digest", sb4.digest(), "--yes")
    ctx.check(o.code == "identity_changed" and o.exit == 3, "step 5: an absent container is identity_changed", o.brief())
    sb5 = new_sandbox(ctx, "s10-rebuild-preflight-failure")
    o = sb5.op("rebuild", "--resource-id", C.C1, "--expected-input-digest", sb5.digest())
    ctx.check(o.code == "not_authorized", "step 6: without --yes and a terminal it is not_authorized", o.brief())


# -- J-LC-22 -----------------------------------------------------------------
@journey("J-LC-22")
def j22(ctx: Ctx):
    sb = new_sandbox(ctx, "s03-up-create")
    ctx.require_lifecycle(sb)
    doc = sb.policy_doc()
    doc["executables"]["devcontainer"] = os.path.join(sb.fakes, "missing")
    sb.write_policy(doc)
    o = sb.op("up")
    ctx.check(o.code == "not_authorized", "step 1: a missing launcher is not_authorized", o.brief())
    sb.write_policy()
    sb.load_scenario("s03-up-create", mutate=lambda sc: sc["devcontainer"].update(version="0.88.0"))
    o = sb.op("up")
    ctx.check(o.code == "dependency_incompatible" and o.exit == 4, "step 1: version 0.88.0 is dependency_incompatible (exit 4)", o.brief())
    bad = os.path.join(sb.fakes, "broken")
    open(bad, "w").write("#!/nonexistent/interpreter\n")
    os.chmod(bad, 0o755)
    doc = sb.policy_doc()
    doc["executables"]["devcontainer"] = bad
    sb.write_policy(doc)
    o = sb.op("up")
    ctx.check(o.code == "dependency_missing" and o.exit == 4, "step 1: a launcher that cannot start is dependency_missing", o.brief())
    # step 2-4
    for label, kw, code, exit_ in (("tcp endpoint", {"endpoint": "tcp://10.0.0.1:2375"}, "remote_runtime_unsupported", 4),
                                   ("engine ID differs", {"engineId": "OTHER:ENGINE"}, "identity_changed", 3)):
        s2 = new_sandbox(ctx, "s03-up-create")
        s2.set_extra(**kw)
        o = s2.op("up")
        ctx.check(o.code == code and o.exit == exit_ and not s2.mutating(), f"step 2-4 {label}: {code}", o.brief())
        if "endpoint" in kw:
            ctx.check(not [c for c in s2.calls() if c["argv"][1:2] == ["info"]], "step 2: no further call after the endpoint probe")
    s3 = new_sandbox(ctx, "s03-up-create")
    doc = s3.policy_doc()
    doc["runtimeContexts"][0]["kind"] = "podman"
    s3.write_policy(doc)
    o = s3.op("up")
    ctx.check(o.code == "dependency_incompatible" and o.exit == 4, "step 3: a podman context is dependency_incompatible", o.brief())
    # step 5: decoys
    s4 = new_sandbox(ctx, "s03-up-create")
    decoys = os.path.join(s4.base, "decoys")
    os.makedirs(decoys)
    mark = os.path.join(s4.base, "decoy-ran")
    for n in ("docker", "devcontainer", "docker-compose"):
        for d in (decoys, s4.root):
            p = os.path.join(d, n)
            open(p, "w").write(f"#!/bin/sh\necho ran >> {mark}\n")
            os.chmod(p, 0o755)
    o = Outcome(s4, s4.run(s4.cmd("up"), env=s4.env(PATH=f"{decoys}:/usr/bin:/bin")))
    ctx.check(o.outcome == "succeeded" and not os.path.exists(mark), "step 5: decoys in PATH and in the project never run", o.brief())
    # step 6: hostile project path
    s5 = ctx.sandbox("path", project="examples/minimal", root_name="my proj;$(touch pwn)")
    s5.load_scenario("s03-up-create")
    s5.write_policy()
    o = s5.op("up")
    ups = [c["argv"] for c in s5.calls() if c["argv"][1:2] == ["up"]]
    ctx.check(o.outcome == "succeeded" and ups and s5.root in ups[0], "step 6: the path is passed intact", o.brief())
    ctx.check(not any("pwn" in f for _, _, fs in os.walk(s5.base) for f in fs), "step 6: the file pwn does not exist")
    # step 7
    s6 = new_sandbox(ctx, "s03-up-create")
    os.chmod(s6.devcontainer, 0o775)
    o = s6.op("up")
    ctx.check(o.code == "not_authorized", "step 7: a group-writable executable is not_authorized", o.brief())
    # step 8: Compose
    s7 = new_sandbox(ctx, "s17-compose-two-services")
    s7.edit_state(lambda st: st["containers"][C.C1].update(status="exited"))
    for cmd in ("build", "up"):
        s7.reset_calls()
        s7.op(cmd, "--yes", "--expected-input-digest", s7.digest())   # v2 (s19, J-LC-22 step 8): the compose definition needs approval
        dc = [c["argv"] for c in s7.calls() if c["argv"][1:2] == [cmd]]
        comp = os.path.join(s7.fakes, "compose")
        ctx.check(dc and all("--docker-compose-path" in a and a[a.index("--docker-compose-path") + 1] == comp for a in dc), f"step 8 {cmd}: --docker-compose-path <executables.compose>", dc)
    ctx.check(not os.path.exists(s7.compose_log), "step 8: the decoy docker-compose never runs")
    dgst = s7.digest()
    doc = s7.policy_doc()
    doc["executables"].pop("compose")
    s7.write_policy(doc)
    s7.reset_calls()
    o = s7.op("up", "--yes", "--expected-input-digest", dgst)
    ctx.check(o.code == "dependency_missing" and o.exit == 4 and not s7.calls(), "step 8: no executables.compose is dependency_missing, no call", (o.brief(), len(s7.calls())))


# -- J-LC-23 -----------------------------------------------------------------
def attach_argv(sb, *extra):
    return [sb.aibox, "attach", "--project", sb.root, "--policy", sb.policy_path, "--runtime-context", "fake", *extra]


@journey("J-LC-23")
def j23(ctx: Ctx):
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    ctx.require_lifecycle(sb)
    sb.set_extra(execOverride={"exit": 7, "stdout": "FAKE-EXEC-BANNER\n"})
    r = run_tty(attach_argv(sb), sb.env(TERM="xterm"), sb.root, timeout=30)
    ex = [c for c in sb.calls() if c["argv"][1:2] == ["exec"]]
    want = ["exec", "--workspace-folder", sb.root, "--config", sb.config, "--docker-path", sb.runtime, "--container-id", C.C1, "bash"]
    ctx.check(ex and ex[0]["argv"][1:] == want and "TERM" in ex[0]["env"], "step 1: the exec vector and TERM in its environment", ex and ex[0]["argv"])
    ctx.check(r.exit == 7, "step 1: exit equals the child's status (7)", r.exit)
    for fmt in ("json", "yaml"):
        sb.reset_calls()
        r = sb.run(["attach", "--project", sb.root, "--policy", sb.policy_path, "--runtime-context", "fake", "--format", fmt])
        ctx.check(r.exit == 2 and "usage_error" in r.err and not sb.calls(), f"step 2: --format {fmt} is a usage_error", (r.exit, r.err[:160]))
    for label, setup, code, exit_ in (("stopped", lambda st: st["containers"][C.C1].update(status="exited"), "unsupported_state", 2),
                                      ("none", lambda st: st["containers"].clear(), "identity_changed", 3),
                                      ("two", lambda st: st["containers"].update({C.C2: dict(st["containers"][C.C1], id=C.C2)}), "ambiguous_environment", 2)):
        s2 = new_sandbox(ctx, "s05-stop-running-and-again")
        s2.edit_state(setup)
        r = s2.run(attach_argv(s2)[1:])
        last = r.err.strip().splitlines()[-1] if r.err.strip() else ""
        ctx.check(re.match(rf"^aibox: {code}: .+$", last) and r.exit == exit_ and r.out == "", f"step 3 {label}: last stderr line `aibox: {code}: ...`, empty stdout, exit {exit_}", (last, r.exit, r.out[:80]))
    # step 4: SIGINT
    s3 = new_sandbox(ctx, "s05-stop-running-and-again")
    s3.set_extra(execOverride={"hang": True})
    live = s3.spawn(attach_argv(s3)[1:])
    t0 = time.time()
    while time.time() - t0 < 10 and not [c for c in s3.calls() if c["argv"][1:2] == ["exec"]]:
        time.sleep(0.1)
    time.sleep(0.5)
    live.signal("SIGINT")
    res = live.finish(timeout=20)
    ctx.check(any(s["sig"] == "SIGINT" for s in s3.signals()) and res.exit == 130 and not res.out.strip().startswith("{"), "step 4: SIGINT reaches the child, aibox exits with its status, no envelope", (res.exit, s3.signals()))
    # step 5: harness
    table = C.HARNESSES["binaryPath"]
    for name, binary in (("claude", table["claude"]), ("openai", table["codex"]), ("continue", table["continue"])):
        s4 = new_sandbox(ctx, "s05-stop-running-and-again")
        r = run_tty(attach_argv(s4, "--harness", name), s4.env(TERM="xterm"), s4.root, timeout=30)
        ex = [c["argv"] for c in s4.calls() if c["argv"][1:2] == ["exec"]]
        ctx.check(ex and ex[0][-2:] == [C.C1, binary], f"step 5 {name}: exec with {binary}", ex)
        ctx.check(C.C1 in r.err and s4.root in r.err and "docker logs" in r.err, f"step 5 {name}: the briefing names ID, root and recovery commands", r.err[:300])
    for name in ("cursor", "mistral", "nosuch"):
        s5 = new_sandbox(ctx, "s05-stop-running-and-again")
        r = s5.run(attach_argv(s5, "--harness", name)[1:])
        ctx.check(r.exit == 2 and "invalid_input" in r.err and not [c for c in s5.calls() if c["argv"][1:2] == ["exec"]], f"step 5 {name}: invalid_input, no child", (r.exit, r.err[:160]))
    ctx.check(not [c for c in sb.calls() + s4.calls() if any(x in " ".join(c["argv"]) for x in ("tmux", "yazi"))], "step 6: no tmux, Yazi or status command")
    ctx.check(set(C.HARNESSES["ids"]) | {"openai"} >= {"claude", "codex", "continue"}, "step 5: the identity table is that of harnesses")


# -- J-LC-24 -----------------------------------------------------------------
@journey("J-LC-24")
def j24(ctx: Ctx):
    cases = [("absent", "s03-up-create", None, "absent", False), ("running", "s05-stop-running-and-again", None, "running", True),
             ("stopped", "s05-stop-running-and-again", lambda st: st["containers"][C.C1].update(status="exited"), "stopped", True),
             ("paused", "s05-stop-running-and-again", lambda st: st["containers"][C.C1].update(status="paused"), "unknown", True),
             ("two", "s08-ambiguous-and-decoys", None, "ambiguous", False)]
    for label, sid, setup, state, single in cases:
        sb = new_sandbox(ctx, sid)
        ctx.require_lifecycle(sb)
        if setup:
            sb.edit_state(setup)
        sb.reset_calls()
        o = sb.op("status")
        d = o.data
        ctx.check(d.get("state") == state and {"resources", "declared", "observed", "observedAt"} <= set(d) and (o.env or {}).get("inputDigest"), f"step 1 {label}: state {state} and the data members", d.get("state"))
        decl = d.get("declared", {})
        ctx.check({"configPath", "inputFiles", "hostHooks", "composeBased", "classification"} <= set(decl) and decl.get("inputFiles") == sorted(decl.get("inputFiles", [])), f"step 1 {label}: declared members, inputFiles sorted")
        ctx.check(not input_files_errors(expected_input_files(sb.root, sb.config), decl.get("inputFiles")),
                  f"step 1 {label}: inputFiles equal the declared input set exactly", input_files_errors(expected_input_files(sb.root, sb.config), decl.get("inputFiles")))
        ctx.check(any(f.endswith(".devcontainer/.gitignore") for f in decl.get("inputFiles", [])) or sid.startswith("s08"),
                  f"step 1 {label}: inputFiles lists every regular file of the build context, including .gitignore (D4)", decl.get("inputFiles"))
        ctx.check(not (o.env or {}).get("evidence"), f"step 1 {label}: a read has empty evidence (D4)", (o.env or {}).get("evidence"))
        ctx.check(bool(d.get("configuration")), f"step 1 {label}: data.configuration holds the devcontainer.config entry (LC-145)", d.get("configuration"))
        ctx.eq("resourceId" in (o.env or {}).get("target", {}), single, f"step 1 {label}: target.resourceId only for exactly one candidate")
        reads = [tuple(c["argv"][1:3]) for c in sb.calls()]
        ctx.check(not sb.mutating() and not safety.effect_targets(sb.calls()), f"step 2 {label}: only read-only argument vectors")
        ctx.check(not lock_listing(sb) and not sb.records(), f"step 2 {label}: no lock file and no record written")
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    o = sb.op("status", "--resource-id", "ab" * 32)
    ctx.check(o.outcome == "refused" and o.code == "identity_changed", "step 3: status --resource-id of an unknown ID is identity_changed", o.brief())
    s = mcp_session(sb)
    resp, env = call(s, "inspect_environment", {"requestId": "lc24-e", "projectRoot": sb.root, "runtimeContext": "fake", "effectiveConfig": True})
    s.close()
    ctx.check(env and env["outcome"] == "failed" and env["error"]["code"] == "invalid_input", "step 3: effectiveConfig true is invalid_input", env)
    sb.op("stop", "--resource-id", C.C1, "--expected-input-digest", sb.digest(), rid="lc24-t")
    argv = lambda oid, root=None: ["operation", "status", oid, "--project", root or sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc24-q"]
    p = os.path.join(sb.ops, "lc24-t.json")
    raw, mt = open(p, "rb").read(), os.stat(p).st_mtime_ns
    o = Outcome(sb, sb.run(argv("lc24-t")))
    ctx.check(o.exit == 0 and o.data.get("state") == "succeeded" and o.data.get("stale") is False and o.data.get("operationId") == "lc24-t", "step 4: the terminal record's state and effects, stale false", o.data)
    o2 = Outcome(sb, sb.run(argv("nope")))
    ctx.check(o2.code == "unknown_operation" and o2.exit == 2, "step 4: an unknown ID is unknown_operation", o2.brief())
    other = os.path.join(sb.base, "p", "OTHER")
    shutil.copytree(sb.root, other)
    doc = sb.policy_doc()
    sb.write_policy(doc)
    o3 = Outcome(sb, sb.run(argv("lc24-t", other), cwd=other))
    ctx.check(o3.code == "unknown_operation" and o3.exit == 2, "step 4: a record of another project root is unknown_operation", o3.brief())
    ctx.check(open(p, "rb").read() == raw and os.stat(p).st_mtime_ns == mt, "step 5: bytes and modification time of the record are unchanged")


def lock_listing(sb):
    return os.path.isdir(sb.locks) and bool(os.listdir(sb.locks))


# -- J-LC-25 -----------------------------------------------------------------
HOST = C.REPO / "scripts" / "verify-v1-08-host.py"


def host(args, env=None, timeout=120):
    e = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent-home", "LANG": "C.UTF-8"}
    e.update(env or {})
    return subprocess.run(["python3", "-I", str(HOST), *args], env=e, capture_output=True, text=True, timeout=timeout)


@journey("J-LC-25")
def j25(ctx: Ctx):
    if not HOST.exists():
        ctx.check(False, "scripts/verify-v1-08-host.py exists (input of this journey)", str(HOST))
        return
    r = host(["--list"])
    ids = re.findall(r"J-LC-\d\d", r.stdout)
    ctx.check(r.returncode == 0 and set(ids) >= {f"J-LC-{n}" for n in range(30, 43)}, "step 1: --list names J-LC-30 to J-LC-42", r.stdout[:200])
    work = ctx.work
    amd = os.path.join(work, "amd64-bin")
    os.makedirs(amd, exist_ok=True)
    open(os.path.join(amd, "uname"), "w").write('#!/bin/sh\ncase "$1" in -s) echo Linux;; *) echo x86_64;; esac\n')
    os.chmod(os.path.join(amd, "uname"), 0o755)
    AMD = {"PATH": f"{amd}:/usr/local/bin:/usr/bin:/bin"}
    r = host(["--plan", "--confirm-disposable", "--devcontainer", "/bin/true", "--work-dir", work], AMD)
    m = re.search(r"run ID:?\s*([0-9a-f]{8})\b", r.stdout)
    ctx.check(r.returncode == 0 and m and "aibox-v108-" in r.stdout and "policy" in r.stdout.lower() and "vsc-aibox-v108-" in r.stdout, "step 1: --plan prints the run ID, directory, patterns and the policy", r.stdout[:300] + r.stderr[:200])
    r = host(["--selftest"])
    ctx.check(r.returncode == 0, "step 1: --selftest passes with the fake runtime", r.stdout[-300:] + r.stderr[-300:])
    rep = _json(r.stdout)
    # step 2: refusals, each before any runtime call
    base = ["--confirm-disposable", "--devcontainer", "/bin/true", "--work-dir", work, "--plan"]
    fake = os.path.join(work, "fake-uname")
    os.makedirs(fake, exist_ok=True)
    for label, args, env in (("no --confirm-disposable", ["--devcontainer", "/bin/true", "--work-dir", work, "--plan"], {}),
                             ("no --devcontainer", ["--confirm-disposable", "--work-dir", work, "--plan"], {}),
                             ("tcp DOCKER_HOST", base, {"DOCKER_HOST": "tcp://x"}),
                             ("run directory inside HOME", ["--confirm-disposable", "--devcontainer", "/bin/true", "--work-dir", os.path.join(work, "home", "w"), "--plan"], {"HOME": os.path.join(work, "home")})):
        r = host(args, {**AMD, **env})
        ctx.check(r.returncode == 2, f"step 2 {label}: exit 2", (r.returncode, r.stderr[:200]))
    un = os.path.join(fake, "uname")
    open(un, "w").write("#!/bin/sh\necho aarch64\n")
    os.chmod(un, 0o755)
    r = host(base, {"PATH": f"{fake}:/usr/local/bin:/usr/bin:/bin"})
    ctx.check(r.returncode == 2, "step 2: a non-amd64 host is refused", (r.returncode, r.stderr[:200]))
    if os.geteuid() != 0:
        ctx.notes["rootRefusal"] = "run as an ordinary user: the root refusal is a unit test of the harness"
    # steps 3-6 from the selftest cases
    for case, check in (("clean", lambda rep: rep.get("ok") and rep["cleanup"]["decoysIntact"] == rep["cleanup"]["decoys"] and rep["cleanup"]["refusedByProof"] >= 1),
                        ("forbidden-calls", lambda rep: rep.get("ok") is False and rep["safety"]["aiboxForbiddenCalls"] >= 2),
                        ("canary-in-evidence", lambda rep: rep.get("ok") is False and rep.get("evidenceRefused") is True),
                        ("leftover", lambda rep: rep.get("ok") is False and sum(rep["cleanup"]["leftovers"].values()) > 0)):
        r = host(["--selftest", "--selftest-case", case])
        rep = _json(r.stdout)
        ctx.check(rep is not None and check(rep) and (r.returncode == 0) == (case == "clean"), f"steps 3-6 selftest case {case}", (r.returncode, r.stdout[-400:]))
    r = host(["--selftest", "--selftest-case", "clean", "--emit-evidence"])
    ev = _json(r.stdout)
    if ev and "evidence" in ev:
        e = schema.validate("host-evidence", ev["evidence"])
        ctx.check(not e, "step 6: the evidence is valid against host-evidence.schema.json", e[:3])
    else:
        ctx.check(False, "step 6: --selftest --emit-evidence prints the evidence", r.stdout[-200:])


def _json(text):
    for line in reversed(text.strip().splitlines()):
        try:
            d = json.loads(line)
            if isinstance(d, dict):
                return d
        except ValueError:
            continue
    try:
        return json.loads(text)
    except ValueError:
        return None


# -- J-LC-26 -----------------------------------------------------------------
@journey("J-LC-26")
def j26(ctx: Ctx):
    docs = C.INTERFACES["docs"]
    pages = 0
    for page in docs["pages"]:
        p = C.REPO / page
        if not p.exists():
            ctx.check(False, f"{page} exists (input of this journey)", "missing")
            continue
        pages += 1
        text = p.read_text()
        for sec in docs["sections"].get(os.path.basename(page), []):
            ctx.check(re.search(rf"^## .*\{{#{re.escape(sec)}\}}\s*$", text, re.M) is not None or
                      re.search(rf"^## {re.escape(sec.replace('-', ' '))}\s*$", text, re.M | re.I) is not None,
                      f"{page}: level-2 heading with anchor {sec}")
        for phrase in docs["mustMention"].get(os.path.basename(page), []):
            ctx.check(phrase.lower() in text.lower(), f"{page}: mentions {phrase!r}")
        code = "\n".join(re.findall(r"```[^\n]*\n(.*?)```", text, re.S)) + "\n" + "\n".join(re.findall(r"`(aibox [^`\n]+)`", text))
        for cmd in re.findall(r"^\s*\$?\s*(aibox [^\n`]+)$", code, re.M):   # T16: fenced and inline code only
            ctx.check(cmd.strip() in docs["examples"], f"{page}: example `{cmd.strip()}` is one of docs.examples")
    jtext = (C.SPEC / "journeys.md").read_text()
    for ex in docs["examples"][:5]:
        lines = [l for l in jtext.splitlines() if "aibox " in l]
        norm = ex.replace("examples/minimal", "W").replace("<ID>", "C1").replace("<DIGEST>", "D")
        ctx.check(any(norm.split(" --format")[0] in l for l in lines), f"docs example {ex!r} is a command of J-LC-32 or J-LC-38 (after W, C1, D)")
    ctx.notes["pages"] = pages
    ctx.notes["siteBuild"] = "step 4 (build the v1 site with the gate image) needs the gate image and is run by the host phase of the integration owner"
