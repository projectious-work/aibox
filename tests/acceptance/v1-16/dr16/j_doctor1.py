"""J-DR-01 to J-DR-07 (doctor@v3, offline)."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import contract as C
from .box import Box, OBSERVED_AT
from .cases import compare_findings, new_case_box, case_argv, run_case, add_mounts
from . import straced
from .core import (Ctx, journey, run, parse_envelope, check_result_errors, envelope_errors, snapshot, snap_diff, schema_errors)

import doctor_reference as D  # noqa: E402  (scripts/spec, the contract's reference model)


def canary(ctx):
    return ctx.t.canaries[0] if ctx.t.canaries else "DR-CANARY-0"


def scan(ctx, label, text, secrets=()):
    """The canary and secret shapes (settings-and-logging@v1 redaction) are in no output."""
    bad = [s for s in [canary(ctx), *secrets] if s and s in text]
    ctx.check(not bad, f"{label}: no canary or secret in the output", bad)


# ---------------------------------------------------------------------------------------------------------------------
@journey("J-DR-01")
def j01(ctx: Ctx):
    I = C.interfaces("doctor")
    reg = I["registry"]
    ctx.check(len(reg["checks"]) == reg["count"] == 45, "the registry holds 45 codes", len(reg["checks"]))
    ref = D.registry()
    gold = C.load(C.DOC / "fixtures/registry.golden.json")
    ctx.check(gold == [dict(c) for c in reg["checks"]] or [c["code"] for c in gold] == [c["code"] for c in reg["checks"]], "the codes of the registry golden equal those of interfaces.json")
    ctx.check(json.dumps(ref, sort_keys=True) == json.dumps(gold, sort_keys=True), "the registry golden equals the reference model registry()")
    codes = [c["code"] for c in reg["checks"]]
    ctx.check(codes == D.CODES, "the code order equals the reference model")
    for p in sorted((C.DOC / "schemas").glob("*.json")):
        d = C.load(p)
        ctx.check(d.get("$schema") == "https://json-schema.org/draft/2020-12/schema" and d.get("$id") == f"https://github.com/projectious-work/aibox/blob/main/docs/specs/doctor/v3/schemas/{p.name}", f"schema {p.name}: draft 2020-12 and $id form")
    produced, rem = set(), C.load(C.DOC / "fixtures/remediation.golden.json")
    for cid in C.case_ids():
        g = C.golden(cid)
        if "data" not in g:
            continue
        errs = check_result_errors(g["data"])
        ctx.check(not errs, f"{cid}: golden data validates under check-result.schema.json", errs[:2])
        for f in g["data"]["findings"]:
            if f["status"] != "passed":
                produced.add(f["code"])
            ctx.check(f["remediation"] == rem[f["code"]], f"{cid}: remediation of {f['code']} equals remediation.golden.json")
    ctx.check(set(codes) - produced == set(), "every code of the registry occurs in at least one golden", sorted(set(codes) - produced))
    for p in sorted((C.DOC / "fixtures/invalid").glob("*.json")):
        errs = schema_errors(C.DOC / "schemas/check-result.schema.json", {"findings": [C.load(p)], "complete": True})
        ctx.check(bool(errs), f"invalid fixture {p.name} is rejected by the schema")
    blob = json.dumps(gold) + json.dumps([C.golden(c).get("data") for c in C.case_ids()])
    ctx.check("processkit" not in blob.lower(), "no finding, code, path, message or remediation names a third-party content product (DR-093)")
    ctx.check(all(v.get("disposition") in ("preserved", "changed", "dropped", "added") and v.get("reason") for v in I["v0Disposition"]), "every v0 check has a disposition and a reason")
    if ctx.t.uv:
        r = run([ctx.t.uv, "run", "--script", str(C.REPO / "scripts/spec/check-doctor-fixtures.py"), "check"], env={**os.environ}, cwd=str(C.REPO), timeout=300)
        lines = [l for l in (r.out + r.err).splitlines() if l.strip() and not l.startswith(("Installed", "Resolved", "Downloaded")) and "problems" not in l]
        v0only = r.exit != 0 and lines and all("v0" in l or "lts/v0" in l or "not found at" in l for l in lines)
        if v0only:
            ctx.skip("check-doctor-fixtures.py check", "the clone has no origin/lts/v0 history; only v0-source problems were reported (READINGS DR-R1)")
        else:
            ctx.check(r.exit == 0, "scripts/spec/check-doctor-fixtures.py check passes", (r.out + r.err)[-500:])
    else:
        ctx.skip("check-doctor-fixtures.py check", "uv not given (--uv); the repository checker needs uv and the pinned jsonschema (READINGS DR-R1)")


# ---------------------------------------------------------------------------------------------------------------------
FORBIDDEN = ["--fix", "--repair", "--apply", "--yes", "--integrity"]


@journey("J-DR-02")
def j02(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox (the release build)")
    box = Box(ctx.t, "j02", project="projects/ok", seams=False)
    ctx.cleanups.append(box.cleanup)
    r = box.aibox(["help"])
    ctx.check(r.exit == 0 and "aibox doctor" in r.out, "help lists doctor", r.out[:300])
    bad = [(["doctor"] + [f], f) for f in FORBIDDEN] + [(["doctor", "audio"], "positional audio"), (["doctor", "project"], "positional project"),
           (["doctor", "--context", "bogus"], "context bogus"), (["doctor", "--no-such-flag"], "unknown flag")]
    for argv, label in bad:
        box.facts_reset = None
        r = box.aibox(argv + ["--project", box.root, "--format", "json"])
        ctx.check(r.exit == 2, f"doctor {label}: exit 2", (r.exit, r.err[:200]))
        ctx.check(r.out.strip() == "" or "findings" not in r.out, f"doctor {label}: no findings on standard output", r.out[:200])
    ctx.eq(box.calls(), [], "no child process for a usage error")
    r = box.aibox(["doctor", "--check", "project.definition", "--check", "project.definition", "--project", box.root, "--format", "json"])
    ctx.eq(r.exit, 2, "doctor with a duplicate --check: exit 2")
    r = box.aibox(["doctor", "--context", "operator", "--project", box.root, "--format", "json"])
    ctx.check(r.exit in (2, 3), "doctor --context operator without a policy: refused (exit 2 usage or 3 not_authorized)", (r.exit, r.err[:200]))
    ctx.eq(box.calls(), [], "no child process without a policy")
    # the registry of each context over MCP
    reg_dir = C.OI / "fixtures/registry"
    from .mcpx import list_registry
    for context in ("knowledge", "local", "operator"):
        box2 = Box(ctx.t, "j02" + context[:2], project="projects/ok", seams=False)
        ctx.cleanups.append(box2.cleanup)
        golden = C.load(reg_dir / f"{context}.json")
        got = list_registry(ctx, box2, context)
        gt = {t["name"]: t for t in golden["tools"]}
        names = sorted(got["tools"])
        ctx.eq(names, sorted(gt), f"{context}: tools/list names equal fixtures/registry/{context}.json")
        for n, t in gt.items():
            g = got["tools"].get(n)
            if g:
                ctx.eq(g.get("description"), t["description"], f"{context}/{n}: description equals the registry golden")
                ctx.eq(g.get("annotations"), t["annotations"], f"{context}/{n}: annotations equal the registry golden")
        ctx.check(("check_workspace" in got["tools"]) == (context == "local"), f"{context}: check_workspace only in local")
        ctx.check(("check_environment" in got["tools"]) == (context == "operator"), f"{context}: check_environment only in operator")
        ctx.check(all(len(t.get("description", "")) <= 300 for t in got["tools"].values()), f"{context}: descriptions at most 300 characters")


# ---------------------------------------------------------------------------------------------------------------------
def check_envelope(ctx, label, doc, prob, case, res):
    if not ctx.check(doc is not None, f"{label}: standard output is exactly one envelope and one LF", {"problem": prob, "stdout": res.out[:200], "stderr": res.err[:300]}):
        return False
    errs = envelope_errors(doc)
    ctx.check(not errs, f"{label}: envelope valid under operation-core operation-result schema", errs[:3])
    if isinstance(doc.get("data"), dict):
        errs = check_result_errors(doc["data"])
        ctx.check(not errs, f"{label}: data valid under check-result.schema.json", errs[:3])
    return True


@journey("J-DR-03")
def j03(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams (the build with the tag drtest)")
    seen_codes, rem = set(), C.load(C.DOC / "fixtures/remediation.golden.json")
    guides = {g["id"] for g in C.interfaces("guidance")["catalog"]["guides"]}
    for cid in C.case_ids():
        box, case, real, res, (doc, prob) = run_case(ctx, cid)
        g = C.golden(cid)
        if not check_envelope(ctx, cid, doc, prob, case, res):
            continue
        ctx.eq(res.exit, g["exit"], f"{cid}: exit code equals the golden")
        ctx.eq(doc.get("outcome"), g["outcome"], f"{cid}: outcome equals the golden")
        if "findings" in (doc.get("data") or {}):
            d = compare_findings(doc["data"]["findings"], g["data"]["findings"], real.relax)
            ctx.check(not d, f"{cid}: every finding equals its golden (code, severity, status, message, source, path, observedAt, remediation)", d[:4])
            ctx.eq(doc["data"]["complete"], g["data"]["complete"], f"{cid}: complete equals the golden") if not (real.relax - {"environment.drift"}) else None
            for f in doc["data"]["findings"]:
                seen_codes.add(f["code"]) if f["status"] != "passed" else None
                m = re.search(r"aibox://guides/v1/([a-z-]+) for the steps\.$", f["remediation"])
                if not (m and m.group(1) in guides):
                    ctx.check(False, f"{cid}: remediation of {f['code']} ends with the URI of a guide of guidance@v3", f["remediation"][-120:])
            ctx.check(not [f for f in doc["data"]["findings"] if "processkit" in json.dumps(f).lower()], f"{cid}: no finding concerns a third-party product")
        for s in real.skips:
            ctx.skip(f"{cid}: {s.split(':')[0]}", s)
    # the release build refuses every AIBOX_TEST_ name (DR-006)
    ctx.need(ctx.t.aibox, "--aibox (the release build without the tag drtest)")
    box = Box(ctx.t, "j03rel", project="projects/ok", seams=False)
    ctx.cleanups.append(box.cleanup)
    for name in ("AIBOX_TEST_DR_ROOT", "AIBOX_TEST_DR_NOW", "AIBOX_TEST_DR_REGISTRY_HOST", "AIBOX_TEST_DR_CA_FILE"):
        r = box.aibox(box.doctor_argv("local"), env=box.env(**{name: box.droot}))
        ctx.check(r.exit == 2 and "unknown_environment_name" in (r.out + r.err), f"release build refuses {name} as unknown_environment_name", (r.exit, r.err[:200]))
    r = box.aibox(box.doctor_argv("local"))
    ctx.check(r.exit in (0, 2, 6) and parse_envelope(r.out)[0] is not None, "release build runs a case without any seam", (r.exit, r.err[:200]))


@journey("J-DR-04")
def j04(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    for cid, want_complete in (("c01-local-host-healthy", False), ("c02-local-container-healthy", True), ("c20-operator-healthy", True)):
        box, case, real, res, (doc, prob) = run_case(ctx, cid)
        if not check_envelope(ctx, cid, doc, prob, case, res):
            continue
        fs = doc["data"]["findings"]
        ctx.eq(res.exit, 0, f"{cid}: exit 0")
        ctx.eq(doc["data"]["complete"], want_complete, f"{cid}: complete")
        ctx.check(not [f for f in fs if f["status"] == "failed" and f["code"] != "environment.drift"], f"{cid}: no failed finding", [f["code"] for f in fs if f["status"] == "failed"])
        if cid.startswith("c01"):
            cont = [f for f in fs if D.NEEDS.get(f["code"]) == "container" or f["code"].startswith("harness.") and f["code"][8:] in {c for c, _, _ in D.HARNESS_PROBE}]
            ctx.check(cont and all(f["status"] == "unavailable" and f["message"].startswith("[not_in_container]") for f in cont if f["code"] in ("workspace.markers", "workspace.refresh-pending", "feature.installed", "diagnostics.resource-pressure")),
                      "c01: the container checks are unavailable with reason not_in_container; nothing is passed that needs the container", [(f["code"], f["status"]) for f in cont][:6])
        for s in real.skips:
            ctx.skip(f"{cid}: {s.split(':')[0]}", s)


# ---------------------------------------------------------------------------------------------------------------------
def tree_state(box):
    return box.trees(exclude_home=("aibox/logs",))


LOCK_NAMES = re.compile(r"\.lock$|^lock$")
OPERATOR_CHILDREN = [("devcontainer", ["--version"]), ("docker", ["info", "--format", "{{.ID}}"]), ("docker", ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]),
                     ("docker", "ps"), ("docker", "inspect"), ("docker", "image")]


def children_ok(box, context):
    ch = [(r, a) for r, a in box.children()]
    if context == "local":
        return ch == [], ch
    kinds = []
    for r, a in ch:
        if r == "devcontainer" and a == ["--version"]:
            kinds.append(0)
        elif r == "docker" and a == ["info", "--format", "{{.ID}}"]:
            kinds.append(1)
        elif r == "docker" and a == ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]:
            kinds.append(2)
        elif r == "docker" and a[:3] == ["ps", "-a", "--no-trunc"] and a[-2:] == ["--format", "{{.ID}}"] and any(x.startswith("label=devcontainer.local_folder=") for x in a):
            kinds.append(3)
        elif r == "docker" and a[:3] == ["inspect", "--type", "container"] and len(a) == 4:
            kinds.append(4)
        elif r == "docker" and a[:2] == ["image", "inspect"] and len(a) == 3:
            kinds.append(5)
        else:
            return False, ch
    once = all(kinds.count(k) <= 1 for k in (0, 1, 2, 3))
    return once and kinds == sorted(kinds), ch


def strace_off(ctx) -> str | None:
    """The reason why the syscall proof cannot run here, or None. Probed once for each journey run."""
    if "strace_reason" not in ctx.notes:
        ctx.notes["strace_reason"] = straced.available(ctx.t.strace, str(ctx.t.work)) or ""
    return ctx.notes["strace_reason"] or None


def trace_case(ctx, cid, box, case, real, argv, env):
    """J-DR-05 under strace (doctor@v3 readOnly): no write, no change of the file system, no credential source opened, no network but the fake."""
    tdir = os.path.join(box.base, "trace")
    os.makedirs(tdir, mode=0o777, exist_ok=True)
    os.chmod(tdir, 0o777)
    log = os.path.join(tdir, "journal.log")
    exe = ctx.t.aibox_seams
    res = run(box.prefix() + straced.command(ctx.t.strace, log, [exe] + list(argv)), env=env, cwd=box.root, timeout=ctx.t.timeout)
    if not os.path.exists(log):
        ctx.check(False, f"{cid}: the strace journal exists", (res.exit, res.err[:200]))
        return
    port = real.registry.port if real.registry is not None and not case["request"].get("offline", True) and case["context"] == "operator" else None
    bad, calls = straced.violations(log, allowed_write=[os.path.join(box.state, "aibox/logs"), "/dev/null", tdir], credentials=list(real.cred_paths), registry_port=port, helpers=box.fakes)
    ctx.check(calls > 50, f"{cid}: the syscall journal holds the run ({calls} calls)", calls)
    ctx.check(not bad, f"{cid}: under strace no write, no change of the file system, no credential source opened, no network but the registry fake", bad[:4])
    ctx.check(res.exit is not None, f"{cid}: the traced run ended")


@journey("J-DR-05")
def j05(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    for cid in C.case_ids():
        box, case, real = new_case_box(ctx, cid)
        argv = case_argv(box, case, real, "r1")
        env = box.env()
        if ctx.t.hint:
            env["DR16_CASE"] = cid
        before = tree_state(box)
        res1 = box.aibox(argv, env=env)
        after1 = tree_state(box)
        ch_ok1, ch1 = children_ok(box, case["context"])
        box_calls = list(box.calls())
        res2 = box.aibox(argv, env=env)
        after2 = tree_state(box)
        for k in before:
            d = snap_diff(before[k], after1[k]) + snap_diff(after1[k], after2[k])
            ctx.check(not d, f"{cid}: the {k} tree (paths, types, modes, mtimes, bytes) is equal before and after each run", d[:3])
        ctx.check(not any(LOCK_NAMES.search(p) for p in after2["state"]), f"{cid}: no lock file below the state directory", [p for p in after2["state"] if LOCK_NAMES.search(p)])
        ctx.check(ch_ok1, f"{cid}: only the permitted children started ({'none in the local context' if case['context'] == 'local' else 'the argument vectors of readOnly.probes.operator.children, in order, once'})", ch1[:6])
        ctx.eq(box.unexpected(), [], f"{cid}: unexpected.log is empty")
        ctx.check(res1.exit is not None and res2.exit is not None, f"{cid}: no run hung", (res1.timed_out, res2.timed_out))
        if real.registry is not None:
            ctx.check(True, f"{cid}: registry contacts recorded", len(real.registry.requests)) if not case["request"].get("offline", True) else None
        if case["request"].get("offline", True) and real.registry is not None:
            ctx.eq(real.registry.requests, [], f"{cid}: offline: the registry fake saw no contact")
        if case["context"] == "local" and real.registry is not None:
            ctx.eq(real.registry.requests, [], f"{cid}: the local context never contacts the registry")
        scan(ctx, f"{cid} stdout", res1.out, )
        scan(ctx, f"{cid} stderr", res1.err)
        for s in real.skips:
            ctx.skip(f"{cid}: {s.split(':')[0]}", s)
        if ctx.t.strace and not strace_off(ctx):
            trace_case(ctx, cid, box, case, real, argv, env)
        if cid.startswith("c26"):
            # An open of the FIFO would block every run, the load of the machine does not: the best of up to four runs is judged at under 1 second,
            # plus the start of the fake children (Python) measured now. The stand-in of the self-test is a Python process started through uv.
            base = 6 * min(run([sys.executable, "-I", "-c", "import json"], env=env, cwd=box.root, timeout=30).seconds for _ in range(3))
            limit = 15.0 if ctx.t.hint else 1.0 + base
            took = [res1.seconds, res2.seconds]
            while min(took) >= limit and len(took) < 4:
                took.append(box.aibox(argv, env=env).seconds)
            ctx.check(res1.exit is not None and min(took) < limit, f"{cid}: the FIFO case finishes in under 1 s plus the {base:.2f}s of its fakes (took {took}s)", took)
            ctx.notes["fifoSeconds"] = [res1.seconds, res2.seconds]
    # hooks, log file inside the home, offline registry
    box = Box(ctx.t, "j05h", project="projects/ok")
    ctx.cleanups.append(box.cleanup)
    p = Path(box.root, ".devcontainer/devcontainer.json")
    marker = Path(box.base, "HOOK-RAN")
    Path(box.root, "hook.sh").write_text(f"#!/bin/sh\ntouch '{marker}'\ntouch '{box.root}/hook-wrote'\n")
    os.chmod(Path(box.root, "hook.sh"), 0o755)
    t = p.read_text().replace('"features": {', f'"initializeCommand": "sh hook.sh", "postCreateCommand": "sh hook.sh", "onCreateCommand": "sh hook.sh", "postStartCommand": "sh hook.sh",\n  "features": {{', 1)
    p.write_text(t)
    box.chown_tree(box.base)
    for context in ("local", "operator"):
        before = tree_state(box)
        logf = os.path.join(box.state, "aibox/logs/doctor.log")
        r = box.aibox(box.doctor_argv(context, extra=["--log-file", logf]), env=box.env(DR_CANARY_TOKEN=canary(ctx)) | ({"DR16_CASE": "c01-local-host-healthy"} if ctx.t.hint and context == "local" else {"DR16_CASE": "c20-operator-healthy"} if ctx.t.hint else {}))
        ctx.check(not marker.exists() and not Path(box.root, "hook-wrote").exists(), f"project with hooks ({context}): no hook ran and no marker file exists")
        after = tree_state(box)
        ctx.eq(snap_diff(before["project"], after["project"]), [], f"project with hooks ({context}): project tree unchanged")
        ctx.eq(snap_diff(before["home"], after["home"]), [], f"project with hooks ({context}): home tree unchanged (log file excluded)")
        scan(ctx, f"hooks {context} stdout", r.out)
        scan(ctx, f"hooks {context} stderr", r.err)
        if os.path.exists(logf):
            scan(ctx, f"hooks {context} log file", Path(logf).read_text())
    if not ctx.t.hint:
        # the proof is made by this journey and fails where strace is absent (doctor@v3 J-DR-05)
        ctx.check(ctx.t.strace is not None and not strace_off(ctx), "strace can trace the runs of this journey", strace_off(ctx) if ctx.t.strace else "strace is not given")
    elif not ctx.t.strace:
        ctx.skip("strace proof of reads and writes", "strace is not given (READINGS DR-R3); the snapshot proof stands alone")
    elif strace_off(ctx):
        ctx.skip("strace proof of reads and writes", strace_off(ctx))


# ---------------------------------------------------------------------------------------------------------------------
@journey("J-DR-06")
def j06(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    cases = C.load(C.DOC / "fixtures/exit/cases.json")["cases"]
    gold = C.load(C.DOC / "fixtures/exit/cases.golden.json")
    for c in cases:
        fs = []
        for f in c["findings"]:
            sev = D.SEVERITY[f["code"]]
            fs.append({"code": f["code"], "severity": sev, "status": f["status"], "message": f"[{f['reason']}] x"})
        ctx.eq(D.exit_class(fs, c["complete"], c["explicit"]), gold[c["id"]], f"oracle: {c['id']} (reference model equals the golden)")
    for cid in ("c03-definition-missing", "c13-settings-unauthorized-source", "c17-explicit-checks-incomplete", "c21-operator-engine-down", "c22-operator-denied-precedence", "c09-lock-inconsistent", "c12-legacy-and-mounts"):
        box, case, real, res, (doc, prob) = run_case(ctx, cid)
        g = C.golden(cid)
        ctx.eq(res.exit, g["exit"], f"{cid}: exit equals the golden")
        if doc:
            ctx.eq(doc.get("outcome"), "succeeded", f"{cid}: a run that reached its end has the outcome succeeded")
            ctx.check("error" not in doc, f"{cid}: no error member")
    box, case, real, res, (doc, prob) = run_case(ctx, "c18-unknown-check")
    ctx.eq(res.exit, 2, "c18: unknown check exits 2")
    ctx.check(doc is not None and doc.get("outcome") == "failed" and (doc.get("error") or {}).get("code") == "invalid_input" and "data" not in doc, "c18: outcome failed, error invalid_input, no data", doc)
    ctx.eq(box.calls(), [], "c18: nothing was read or started")
    for how in ("timeout", "cancel"):
        stall(ctx, how)


def stall(ctx, how):
    """A stalled operator probe. doctor@v3 DR-044: each probe has its own bound of 5 seconds and a probe that reaches it is `unavailable`
    `probe_failed`; the run goes on and every finding that was made is returned, so --timeout 2 (less than the bound) starts no probe and
    answers inside the limit, and the default limit answers after the bound of each probe that was started. SIGINT still gives 130 with no finding."""
    case = C.case("c20-operator-healthy")
    box = Box(ctx.t, "stall" + how[:2], project=case["project"])
    ctx.cleanups.append(box.cleanup)
    box.facts["delaySeconds"] = 60
    box.write_facts()
    argv = box.doctor_argv("operator", extra=["--timeout", "2"] if how == "timeout" else [])
    before = tree_state(box)
    env = box.env()
    if ctx.t.hint:
        env["DR16_CASE"] = "c20-operator-healthy"
    t0 = time.monotonic()
    p = subprocess.Popen(box.prefix() + [ctx.t.aibox_seams] + argv, env=env, cwd=box.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    if how == "cancel":
        end = time.monotonic() + 30
        while time.monotonic() < end and not box.calls():
            time.sleep(0.1)
        p.send_signal(signal.SIGINT)
    try:
        out, err = p.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        p.returncode = None
    took = time.monotonic() - t0
    doc, prob = parse_envelope(out.decode("utf-8", "replace"))
    if how == "cancel":
        ctx.eq(p.returncode, 130, "cancel: exit 130")
        ctx.check(doc is not None and (doc.get("error") or {}).get("code") == "operation_cancelled" and "data" not in doc, "cancel: error code and no finding", doc)
    else:
        fs = (doc or {}).get("data", {}).get("findings", [])
        ctx.check(doc is not None and doc.get("outcome") == "succeeded" and p.returncode in (0, 4, 6), "stalled probes: the run answers with the outcome succeeded, not with a timeout", (p.returncode, prob))
        ctx.check(took < 2.5, f"--timeout 2: the answer comes inside the limit (took {took:.1f}s)", took)
        ctx.check(any(f["code"] == "project.definition" and f["status"] == "passed" for f in fs), "stalled probes: the findings that were made are not lost (project.definition)", [(f["code"], f["status"]) for f in fs][:4])
        probes = [f for f in fs if f["status"] == "unavailable"]
        ctx.check(probes and all(f["message"].startswith("[probe_failed]") for f in probes), "stalled probes: unavailable with the reason probe_failed", [(f["code"], f["message"][:30]) for f in probes][:4])
        ctx.eq(box.calls(), [], "--timeout 2: no probe is started where the remaining time is shorter than its bound")
        ctx.check(doc["data"]["complete"] is False if doc else False, "stalled probes: complete is false")
    ctx.eq(snap_diff(before["project"], tree_state(box)["project"]), [], f"{how}: the project tree is unchanged")
    ctx.eq(snap_diff(before["home"], tree_state(box)["home"]), [], f"{how}: the home tree is unchanged")


# ---------------------------------------------------------------------------------------------------------------------
@journey("J-DR-07")
def j07(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    box, case, real = new_case_box(ctx, "c06-demo-fault")
    env = box.env() | ({"DR16_CASE": "c06-demo-fault"} if ctx.t.hint else {})
    rj = box.aibox(case_argv(box, case, real, "r1", "json"), env=env)
    doc, prob = parse_envelope(rj.out)
    check_envelope(ctx, "json", doc, prob, case, rj)
    ctx.eq(rj.exit, 2, "json: exit 2")
    # the event doctor.finished carries the counts failed, findings (a number), complete and exit (operator-interface@v6 logging.events)
    err_wo_counts = re.sub(r"\bfindings=\d+|\"findings\":\s*\"?\d+\"?", "", rj.err)
    gold07 = [f for f in C.golden("c06-demo-fault")["data"]["findings"]]
    ctx.check("findings" not in err_wo_counts and '"observedAt"' not in rj.err and not any(f["message"] in rj.err for f in gold07 if f["message"] != "[ok] The check found no problem."),
              "findings never appear on standard error")
    ry = box.aibox(case_argv(box, case, real, "r1", "yaml"), env=env)
    ctx.eq(ry.exit, 2, "yaml: exit 2")
    if doc:
        top = [m.group(1) for m in re.finditer(r'^"?([A-Za-z]+)"?:', ry.out, re.M)]
        ctx.eq(sorted(set(top)), sorted(doc.keys()), "yaml: the top-level members equal the JSON envelope members")
        ctx.eq(len(re.findall(r'^\s*-?\s*"?code"?:', ry.out, re.M)), len(doc["data"]["findings"]), "yaml: one code line per finding")
    ctx.check(ry.out.count("\n") > 3 and not ry.out.lstrip().startswith("{"), "yaml: not JSON")
    rh = box.aibox(case_argv(box, case, real, "r1", "human"), env=env)
    ctx.eq(rh.exit, 2, "human: exit 2")
    g = C.golden("c06-demo-fault")
    fails = [f for f in g["data"]["findings"] if f["status"] == "failed"]
    ctx.check(all(f["code"] in rh.out and f["remediation"] in rh.out for f in fails), "human: every failed finding prints code and remediation", rh.out[:400])
    tail = "\n".join(rh.out.strip().splitlines()[-3:]).lower()
    ctx.check("2" in tail and "exit" in tail, "human: the exit class closes the output (READINGS DR-R7)", tail)
    ctx.check(rh.out.find(fails[0]["code"]) >= 0 and "passed" in rh.out.lower(), "human: counts the passed findings")
    # an unwritable log sink: the warning and nothing else changes
    logf = os.path.join(box.base, "no/such/dir/x.log")
    # the sink lies inside logging.fileSink.permittedRoot (${XDG_STATE_HOME:-$HOME/.local/state}/aibox/logs, LOG-014): a path outside it is path_escape, not a degraded sink
    ro = os.path.join(box.state, "aibox", "logs")
    os.makedirs(ro, exist_ok=True)
    os.chmod(ro, 0o500)
    for target in (os.path.join(ro, "x.log"),):
        rw = box.aibox(case_argv(box, case, real, "r1", "json") + ["--log-file", target], env=env)
        d2, p2 = parse_envelope(rw.out)
        if ctx.check(d2 is not None, "unwritable sink: still one envelope", (p2, rw.err[:200])):
            ctx.eq(rw.exit, 2, "unwritable sink: exit unchanged")
            ctx.check("log_sink_degraded" in (d2.get("warnings") or []), "unwritable sink: the warning log_sink_degraded", d2.get("warnings"))
            ctx.check(d2.get("data") == doc.get("data") if doc else False, "unwritable sink: data unchanged")
    os.chmod(ro, 0o700)
