"""J-DR-08 to J-DR-17 (doctor@v3, offline)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from . import contract as C
from .box import Box
from .cases import compare_findings, new_case_box, case_argv, run_case, add_mounts, seed_running_record, Realized, realize, add_registry_refs, repo_path
from .regfake import Registry, make_pki
from .core import shared_site, Ctx, journey, run, parse_envelope, check_result_errors, envelope_errors, snap_diff, schema_errors
from .j_doctor1 import canary, scan, tree_state, stall, check_envelope
from . import mcpx

import doctor_reference as D  # noqa: E402

COMPARE = ["outcome", "error", "target", "inputDigest", "data", "changedResources", "warnings", "evidence"]
STALE = "sha256:" + "0" * 64


def inspect_env(ctx, box, extra_env=None):
    env = box.env()
    if ctx.t.hint:
        env["DR16_CASE"] = (extra_env or {}).get("case", "c01-local-host-healthy")
    r = box.aibox(["inspect", "--context", "local", "--project", box.root, "--effective-config", "--format", "json", "--log-format", "jsonl", "--request-id", "i1"], env=env)
    doc, prob = parse_envelope(r.out)
    return doc, r


def entries_of(doc):
    cfg = ((doc or {}).get("data") or {}).get("configuration")
    if isinstance(cfg, dict):
        cfg = cfg.get("entries") or cfg.get("effectiveConfig") or []
    return cfg or []


@journey("J-DR-08")
def j08(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    cases = [("p39-local-healthy", "local", "projects/ok", "c01-local-host-healthy", {}, False),
             ("p40-local-fault", "local", "projects/fault", "c06-demo-fault", {}, False),
             ("p41-local-unknown-check", "local", "projects/ok", "c18-unknown-check", {"checks": ["no.such-check"]}, True),
             ("p42-local-stale-digest", "local", "projects/ok", "c01-local-host-healthy", {"expectedInputDigest": STALE}, True),
             ("p43-operator-healthy", "operator", "projects/ok", "c20-operator-healthy", {}, False),
             ("p44-operator-not-authorized", "operator", "projects/ok", "c20-operator-healthy", {"policy": "no-check-environment"}, True)]
    for name, context, project, hint, req, refused in cases:
        box = Box(ctx.t, name[:6], project=project)
        ctx.cleanups.append(box.cleanup)
        if context == "operator":
            box.facts["containers"] = [{"id": "1" * 64, "labels": {"devcontainer.local_folder": box.root, "devcontainer.config_file": os.path.join(box.root, ".devcontainer/devcontainer.json")}}]
            box.write_facts()
        if req.get("policy"):
            doc = box.policy_doc()
            doc["operations"] = [o for o in doc["operations"] if o != "check_environment"]
            box.write_policy(doc)
        env = box.env() | ({"DR16_CASE": hint} if ctx.t.hint else {})
        extra = []
        if req.get("checks"):
            for c in req["checks"]:
                extra += ["--check", c]
        if req.get("expectedInputDigest"):
            extra += ["--expected-input-digest", req["expectedInputDigest"]]
        argv = ["doctor", "--context", context, "--project", box.root, "--format", "json", "--log-format", "jsonl", "--request-id", "cli-1"] + extra
        if context == "operator":
            argv += ["--runtime-context", "fake", "--policy", box.policy_path]
        rc = box.aibox(argv, env=env)
        cli_calls = list(box.calls())
        for f in ("calls.log", "unexpected.log"):
            q = os.path.join(box.sdir, f)
            if os.path.exists(q):
                os.unlink(q)
        cli, prob = parse_envelope(rc.out)
        s = mcpx.start(ctx, box, context, env=env)
        args = {"requestId": "mcp-1", "projectRoot": box.root, **({"runtimeContext": "fake"} if context == "operator" else {})}
        args.update({k: v for k, v in req.items() if k != "policy"})
        res = mcpx.call(s, "check_workspace" if context == "local" else "check_environment", args)
        s.close()
        mcp_calls = list(box.calls())
        st = res["structured"]
        ctx.check(cli is not None and st is not None, f"{name}: both transports return an envelope", (prob, rc.err[:200], str(res["raw"])[:200]))
        if not (cli and st):
            continue
        for m in COMPARE:
            ctx.eq(cli.get(m), st.get(m), f"{name}: member {m} is equal in the CLI and MCP results")
        ctx.eq(res["isError"], cli["outcome"] != "succeeded", f"{name}: isError follows the outcome and not the exit code")
        if res["content"]:
            try:
                ctx.eq(json.loads(res["content"][0]["text"]), st, f"{name}: structuredContent equals the JSON text of content[0]")
            except (ValueError, KeyError):
                ctx.check(False, f"{name}: content[0] is the JSON text of the result")
        ctx.eq([(r, a) for r, a in [(c["role"], c["argv"][1:]) for c in cli_calls]], [(c["role"], c["argv"][1:]) for c in mcp_calls], f"{name}: equal child argument vectors (effects)")
        ctx.eq(box.unexpected(), [], f"{name}: unexpected.log is empty")
        if refused:
            ctx.check(cli["outcome"] in ("failed", "refused") and "data" not in cli, f"{name}: refused or failed, no data", cli.get("outcome"))
        else:
            ctx.eq(cli["outcome"], "succeeded", f"{name}: outcome succeeded even with failed findings")
            ctx.eq(res["isError"], False, f"{name}: isError false")
    # inputDigest equals the digest of inspect_workspace for the same root
    box = Box(ctx.t, "j08dg", project="projects/ok")
    ctx.cleanups.append(box.cleanup)
    r = box.aibox(box.doctor_argv("local"), env=box.env() | ({"DR16_CASE": "c01-local-host-healthy"} if ctx.t.hint else {}))
    d1, _ = parse_envelope(r.out)
    d2, r2 = inspect_env(ctx, box)
    ctx.check(d1 and d2 and d1.get("inputDigest") == d2.get("inputDigest") and d1.get("inputDigest"), "inputDigest equals the digest of inspect for the same project", (d1 or {}).get("inputDigest"))
    # the architecture rule
    if ctx.t.go:
        r = run([ctx.t.go, "list", "-f", "{{.ImportPath}} {{join .Imports \" \"}}", "./..."], env={**os.environ, "GOFLAGS": "-mod=mod"}, cwd=str(C.REPO), timeout=240)
        if r.exit == 0:
            pk = {l.split(" ")[0]: l.split(" ")[1:] for l in r.out.splitlines() if l.strip()}
            sdk = [p for p, imp in pk.items() if any("modelcontextprotocol/go-sdk" in i for i in imp) and "/tests/" not in p]  # product packages; test clients of the suites are no adapter
            ctx.check(all("mcp" in p for p in sdk), "only packages of the MCP adapter import the MCP SDK", [p for p in sdk if "mcp" not in p])
            mc = [p for p in pk if "/mcp" in p]
            ctx.check(not [(p, i) for p in mc for i in pk[p] if re.search(r"/(cli|cmd/aibox)$", i)], "the MCP adapter does not import the CLI adapter (READINGS DR-R8)")
        else:
            ctx.check(False, "go list ./... runs", r.err[-300:])
    else:
        ctx.skip("go list -deps architecture rule", "go is not available here (use the gate image)")


@journey("J-DR-09")
def j09(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    for cid in ("c14-settings-provenance", "c27-settings-project-wins"):
        box, case, real, res, (doc, prob) = run_case(ctx, cid)
        if not check_envelope(ctx, cid, doc, prob, case, res):
            continue
        d_i, ri = inspect_env(ctx, box, {"case": cid})
        ent = entries_of(d_i)
        oracle = case["facts"]["settings"]["effectiveConfig"]
        if not ent:
            ctx.check(False, f"{cid}: inspect --effective-config returned entries", (ri.exit, ri.out[:200], ri.err[:200]))
            ent = oracle
        fs = doc["data"]["findings"]
        sh = [f for f in fs if f["code"] == "settings.shadowed" and f["status"] == "passed" and "Key:" in f["message"]]
        want = [e for e in ent if e.get("overridden")]
        ctx.eq(len(sh), len(want), f"{cid}: one passed settings.shadowed finding per shadowed key")
        for e in want:
            f = next((f for f in sh if f"Key: {e['key']}." in f["message"]), None)
            if not ctx.check(f is not None, f"{cid}: a shadowed finding names the key {e['key']}"):
                continue
            sl = ", ".join(o["layer"] for o in e["overridden"])
            ctx.check(f"Winner: {e['layer']}; shadowed: {sl}." in f["message"], f"{cid}: names the winner and the shadowed layers from highest to lowest", f["message"])
            ctx.eq(f["source"], f"layer:{e['layer']}", f"{cid}: source is the layer of the inspect entry")
            vals = [str(e["value"])] + [str(o["value"]) for o in e["overridden"]]
            ctx.check(not [v for v in vals if len(v) > 2 and v in f["message"] + (f.get("path") or "")], f"{cid}: no value in the shadowed finding", f["message"])
        for e in ent:
            for f in fs:
                if f["code"].startswith("settings.") and f.get("path", "").endswith("#" + e["key"]):
                    ctx.eq(f["source"], f"layer:{e['layer']}", f"{cid}: {f['code']} for {e['key']} reports the layer of the inspect entry")
                    if e["layer"] == "project":
                        ctx.check(not f["path"].startswith("/"), f"{cid}: the project-layer path is relative to the project root", f["path"])
    box, case, real, res, (doc, prob) = run_case(ctx, "c15-container-pressure-and-markers")
    if doc and doc.get("data"):
        rp = [f for f in doc["data"]["findings"] if f["code"] == "diagnostics.resource-pressure" and f["status"] == "failed"]
        ctx.check(rp and all(f["source"] == "layer:project" and "diagnostics." in f.get("path", "") for f in rp), "c15: the thresholds report layer:project and the key in path", [(f["source"], f.get("path")) for f in rp])
        ctx.check(not any("processkit_mcp_python_warn" in json.dumps(f) for f in doc["data"]["findings"]), "c15: processkit_mcp_python_warn is not interpreted")
    for s in real.skips:
        ctx.skip(f"c15: {s.split(':')[0]}", s)
    # a key set only by the built-in default is layer:built_in
    box, case, real, res, (doc, prob) = run_case(ctx, "c01-local-host-healthy")
    if doc and doc.get("data"):
        ctx.check(any(f["code"] == "settings.resolve" and f["source"] == "layer:built_in" for f in doc["data"]["findings"]), "c01: a key set only by the built-in default is layer:built_in")


SETTINGS_VARIANTS = [
    ("malformed", "user", lambda b: _user(b, "{"), None),
    ("unsupported_version", "user", lambda b: _user(b, json.dumps({"schemaVersion": "99"})), None),
    ("unknown_key", "user", lambda b: _user(b, json.dumps({"schemaVersion": "1", "bogusSection": {"x": 1}})), None),
    ("null_value", "user", lambda b: _user(b, json.dumps({"schemaVersion": "1", "workspace": {"theme": None}})), None),
    ("invalid_value", "user", lambda b: _user(b, json.dumps({"schemaVersion": "1", "workspace": {"theme": 12345}})), None),
    ("duplicate_key", "user", lambda b: _user(b, '{"schemaVersion":"1","workspace":{"theme":"nord","theme":"dracula"}}'), None),
    ("unauthorized_source", "environment", None, {"AIBOX_LOGGING__ROTATION_MIB": "5"}),
    ("unknown_environment_name", "environment", None, {"AIBOX_BOGUS_NAME_X": "1"}),
]


def _user(box, text):
    d = Path(box.home, ".config/aibox")
    d.mkdir(parents=True, exist_ok=True)
    Path(d, "settings.json").write_text(text)
    os.chmod(d / "settings.json", 0o600)
    box.chown_tree(str(d))


@journey("J-DR-10")
def j10(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    order = C.load(C.REPO / "docs/specs/settings-and-logging/v1/interfaces.json")
    for reason, layer, setup, env in SETTINGS_VARIANTS:
        box = Box(ctx.t, "j10" + reason[:4], project="projects/ok")
        ctx.cleanups.append(box.cleanup)
        if setup:
            setup(box)
        e = box.env(**(env or {}))
        if ctx.t.hint:
            e["DR16_CASE"] = "c13-settings-unauthorized-source" if reason == "unauthorized_source" else "c01-local-host-healthy"
        r = box.aibox(box.doctor_argv("local"), env=e)
        doc, prob = parse_envelope(r.out)
        if not ctx.check(doc is not None, f"{reason}: one envelope (a defective setting does not abort doctor)", (prob, r.err[:200])):
            continue
        fs = (doc.get("data") or {}).get("findings", [])
        sr = [f for f in fs if f["code"] == "settings.resolve"]
        failed = [f for f in sr if f["status"] == "failed"]
        if ctx.t.hint and reason not in ("unauthorized_source",):
            ctx.skip(f"{reason}: failed settings.resolve", "the stand-in takes its facts from the case file, not from the realized settings (self-test)")
            continue
        ctx.check(len(failed) == 1 and failed[0]["message"].startswith(f"[{reason}]"), f"{reason}: one failed settings.resolve finding with the reason in the message", [(f["status"], f["message"]) for f in sr])
        if failed:
            ctx.eq(failed[0]["source"], f"layer:{layer}", f"{reason}: the source names the layer that rejected the value")
        ctx.eq(r.exit, 3 if reason == "unauthorized_source" else 2, f"{reason}: exit {3 if reason == 'unauthorized_source' else 2}")
        sh = [f for f in fs if f["code"] == "settings.shadowed"]
        ctx.check(sh and all(f["status"] == "skipped" and f["message"].startswith("[prerequisite_failed]") for f in sh), f"{reason}: settings.shadowed is skipped prerequisite_failed")
        ctx.check(len([f for f in fs if f["code"] == "project.definition" and f["status"] == "passed"]) == 1, f"{reason}: every other check ran")
        scan(ctx, f"{reason}", r.out + r.err)
    box = Box(ctx.t, "j10use", project="projects/ok")
    ctx.cleanups.append(box.cleanup)
    for bad in (["--no-such-flag"], ["--bogus-option", "x"]):
        r = box.aibox(box.doctor_argv("local") + bad)
        ctx.check(r.exit == 2 and "findings" not in r.out, f"{' '.join(bad)}: a usage error fails the command with exit 2 before doctor runs (not a finding)", (r.exit, r.out[:100]))
    # DR-S9 (doctor@v3 DR-050, DR-062): a rejected layer is left out as a whole, but a valid --format and --log-format of the invocation still
    # decide the rendering: with --format json standard output holds exactly one JSON document.
    if ctx.t.hint:
        ctx.skip("DR-S9: a rejected invocation layer keeps --format json", "the stand-in takes its facts from the case file, not from the realized settings (self-test)")
        return
    bad_sink = ["--log-file", "/outside-permitted-root/aibox.log"]
    for label, first, extra in (("the rejected flag after --format", False, bad_sink), ("the rejected flag before --format", True, bad_sink), ("another valid flag beside it", False, ["--log-level", "debug"] + bad_sink)):
        box = Box(ctx.t, "j10fmt", project="projects/ok")
        ctx.cleanups.append(box.cleanup)
        argv = box.doctor_argv("local", fmt="json")
        argv = argv[:1] + extra + argv[1:] if first else argv + extra
        r = box.aibox(argv, env=box.env())
        label = "DR-S9, " + label
        doc, prob = parse_envelope(r.out)
        if not ctx.check(doc is not None, f"{label}: standard output holds exactly one JSON document although the invocation layer is rejected", (prob, r.out[:200])):
            continue
        fs = (doc.get("data") or {}).get("findings", [])
        failed = [f for f in fs if f["code"] == "settings.resolve" and f["status"] == "failed"]
        ctx.check(len(failed) == 1 and failed[0]["source"] == "layer:invocation" and failed[0]["message"].startswith("[path_escape]"), f"{label}: one failed settings.resolve finding that names layer:invocation", [(f["status"], f["source"]) for f in fs if f["code"] == "settings.resolve"])
        ctx.eq(r.exit, 2, f"{label}: exit 2 (the reason path_escape is of the usage class)")
        scan(ctx, label, r.out + r.err)


@journey("J-DR-11")
def j11(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    I = C.interfaces("doctor")["registry"]["checks"]
    scopes = {c["code"]: c["scopes"] for c in I}
    out = {}
    for cid in ("c15-container-pressure-and-markers", "c17-explicit-checks-incomplete", "c19-online-in-local-context", "c21-operator-engine-down", "c22-operator-denied-precedence",
                "c23-operator-drift-records-credentials", "c24-operator-online-lock-current", "c25-registry-online-states", "c26-credential-fifo"):
        box, case, real, res, (doc, prob) = run_case(ctx, cid)
        out[cid] = (box, case, real, res, doc)
        g = C.golden(cid)
        if not check_envelope(ctx, cid, doc, prob, case, res):
            continue
        ctx.eq(res.exit, g["exit"], f"{cid}: exit {g['exit']}")
        ctx.eq(doc["data"]["complete"], g["data"]["complete"], f"{cid}: complete") if "environment.drift" not in real.relax or True else None
        d = compare_findings(doc["data"]["findings"], g["data"]["findings"], real.relax)
        ctx.check(not d, f"{cid}: findings equal the golden", d[:3])
        for f in doc["data"]["findings"]:
            ok = case["context"] in scopes[f["code"]]
            if not ok:
                ctx.check(False, f"{cid}: {f['code']} does not run in the context {case['context']}")
        for s in real.skips:
            ctx.skip(f"{cid}: {s.split(':')[0]}", s)
    box, case, real, res, doc = out["c17-explicit-checks-incomplete"]
    if doc:
        fs = doc["data"]["findings"]
        ctx.check(len(fs) == 2 and sorted(f["status"] for f in fs) == ["passed", "unavailable"] and doc["data"]["complete"] is False and res.exit == 6, "c17: two findings, one unavailable, complete false, exit 6", [(f["code"], f["status"]) for f in fs])
    box, case, real, res, doc = out["c19-online-in-local-context"]
    if doc:
        lc = [f for f in doc["data"]["findings"] if f["code"] == "feature.lock-current"]
        ctx.check(len(lc) == 1 and lc[0]["status"] == "not_authorized" and lc[0]["message"].startswith("[network_not_allowed]"), "c19: feature.lock-current not_authorized with reason network_not_allowed", lc)
        h = box.aibox(case_argv(box, case, real, "h1", "human"), env=box.env() | ({"DR16_CASE": "c19-online-in-local-context"} if ctx.t.hint else {}))
        ctx.check("--online" in h.out and "operator" in h.out.lower(), "c19: the human projection says that --online is meant for the operator context", h.out[-300:])
    box, case, real, res, doc = out["c21-operator-engine-down"]
    if doc:
        fs = {f["code"]: f for f in doc["data"]["findings"]}
        ctx.check(fs["runtime.engine"]["status"] == "failed" and res.exit == 4, "c21: runtime.engine failed, exit 4")
        dep = [fs[c] for c in ("runtime.endpoint", "environment.state", "environment.drift") if c in fs]
        ctx.check(dep and all(f["status"] == "skipped" and f["message"].startswith("[prerequisite_failed]") for f in dep), "c21: the dependent checks are skipped prerequisite_failed", [(f["code"], f["status"]) for f in dep])
    box, case, real, res, doc = out["c22-operator-denied-precedence"]
    ctx.eq(res.exit, 3, "c22: class 3 wins over class 4")
    box, case, real, res, doc = out["c24-operator-online-lock-current"]
    if doc and real.registry:
        lc = [f for f in doc["data"]["findings"] if f["code"] == "feature.lock-current"]
        ctx.check(any(f["status"] == "failed" and f["message"].startswith("[digest_changed]") for f in lc), "c24: the changed digest is failed digest_changed", lc)
    box, case, real, res, doc = out["c25-registry-online-states"]
    if doc and real.registry:
        st = {f["message"].split("]")[0] + "]": f["status"] for f in doc["data"]["findings"] if f["code"] == "feature.lock-current"}
        ctx.check(st.get("[digest_changed]") == "failed" and st.get("[registry_unreachable]") == "unavailable" and st.get("[registry_auth_required]") == "unavailable", "c25: failed, unavailable and unavailable for the three registry states", st)
        ctx.check(not any("example/same" in f["message"] for f in doc["data"]["findings"]), "c25: the unchanged reference has no finding (the golden holds one finding per failing subject, DR-023; journeys.md says 'passed': READINGS DR-S1)")
        ctx.check(any("/v2/example/same/feature/manifests/" in r["path"] for r in real.registry.requests), "c25: the unchanged reference was examined (the fake saw its manifest request)")
        reqs = real.registry.requests
        ctx.check(len(reqs) >= 3, "c25: the registry fake saw the requests", len(reqs))
        ctx.check(not [r for r in reqs if "authorization" in r["headers"] or "cookie" in r["headers"]], "c25: no Authorization header and no cookie reached the registry")
        ctx.check(all(re.match(r"^/v2/.+/manifests/.+$", r["path"]) for r in reqs), "c25: only manifest requests", [r["path"] for r in reqs][:4])
        ctx.check(not any(o in "".join(r["headers"].get("host", "") for r in reqs) for o in ("other.invalid",)), "c25: only the declared host was contacted")
    box, case, real, res, doc = out["c23-operator-drift-records-credentials"]
    if doc:
        fs = doc["data"]["findings"]
        # the place of the `unknown` source in the order depends on its path, which the suite cannot realize (READINGS DR-S2): the states are compared as a set
        ctx.check(sorted(f["status"] for f in fs if f["code"] == "credential.source") == ["failed", "failed", "unavailable"], "c23: the three credential states (missing, unreadable, unknown)", [(f["status"], f["message"][:30]) for f in fs if f["code"] == "credential.source"])
        ctx.check(any(f["code"] == "operation.records" and f["status"] == "failed" and "op-1" in f["message"] for f in fs), "c23: the interrupted operation op-1 is named")


@journey("J-DR-12")
def j12(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    box, case, real = new_case_box(ctx, "c06-demo-fault")
    env = box.env() | ({"DR16_CASE": "c06-demo-fault"} if ctx.t.hint else {})
    outs, times = set(), []
    for i in range(30):
        r = box.aibox(case_argv(box, case, real, "r1"), env=env)
        outs.add(r.stdout)
        times.append(r.seconds)
    ctx.eq(len(outs), 1, "30 runs of one case give byte-equal standard output")
    times.sort()
    p95 = times[int(len(times) * 0.95) - 1]
    # the bound is judged as stated (at most 500 ms), plus the cost of a trivial process measured at the same moment (the load of the host)
    base = []
    for i in range(30):
        base.append(run(box.prefix() + ["/bin/true"], env=box.env(), cwd=box.root, timeout=10).seconds)
    base.sort()
    overhead = base[int(len(base) * 0.95) - 1]
    ctx.notes.update({"localRunSecondsP95": p95, "trivialProcessSecondsP95": overhead})
    # the stand-in of the self-test is a Python process started through uv: it is judged at 5 s (ctx.t.hint is set only there)
    limit = 5.0 if ctx.t.hint else 0.5 + overhead
    ctx.check(p95 <= limit, f"p95 of a local run is {p95}s; the contract allows 500 ms plus the {overhead}s of a trivial process measured now", (p95, overhead))
    d, _ = parse_envelope(r.stdout.decode())
    if d:
        ctx.eq(len({f["observedAt"] for f in d["data"]["findings"]}), 1, "observedAt is equal in every finding of a run")
    # bounds
    def project(mutator, name, context="local", extra_env=None):
        b = Box(ctx.t, name, project="projects/ok")
        ctx.cleanups.append(b.cleanup)
        mutator(b)
        b.chown_tree(b.base)
        e = b.env() | ({"DR16_CASE": "c01-local-host-healthy" if context == "local" else "c20-operator-healthy"} if ctx.t.hint else {})
        r = b.aibox(b.doctor_argv(context), env=e, timeout=120)
        doc, prob = parse_envelope(r.out)
        return b, r, doc, prob
    def many_mounts(b):
        add_mounts(b, [f"type=bind,source=${{localWorkspaceFolder}}/missing-{i},target=/m/{i}" for i in range(5000)])
    b, r, doc, prob = project(many_mounts, "j12mm")
    if ctx.check(doc is not None and r.exit is not None, "5000 failing mount sources: one envelope, no hang", (prob, r.err[:200], r.timed_out)):
        fs = doc["data"]["findings"]
        am = [f for f in fs if f["code"] == "assets.mount-sources"]
        ctx.check(sum(1 for f in am if f["status"] == "failed") == 16 and sum(1 for f in am if f["status"] == "unavailable" and f["message"].startswith("[truncated]")) == 1, "at most 16 failed findings and one truncated finding per code", [(f["status"], f["message"][:20]) for f in am][:20])
        ctx.check(len(fs) <= 765 and len(r.stdout) < (1 << 20), "at most 765 findings and a result below 1 MiB", (len(fs), len(r.stdout)))
        ctx.check(doc["data"]["complete"] is False, "truncation makes the result incomplete")
        ctx.check(all(len(f["message"]) <= 512 and len(f.get("path", "")) <= 512 and len(f["remediation"]) <= 512 for f in fs), "message, path and remediation are at most 512 characters")
    def big_def(b):
        p = Path(b.root, ".devcontainer/devcontainer.json")
        p.write_text(p.read_text() + "\n" + ("// " + "x" * 1000 + "\n") * 2100)
    b, r, doc, prob = project(big_def, "j12bd")
    if ctx.check(doc is not None, "a 2 MiB definition: one envelope", (prob, r.err[:200], r.timed_out)):
        pd = [f for f in doc["data"]["findings"] if f["code"] == "project.definition"]
        ctx.check(pd and pd[0]["status"] == "unavailable" and pd[0]["message"].startswith("[probe_failed]"), "a definition above 1 MiB is unavailable probe_failed", [(f["status"], f["message"]) for f in pd])
    def many_features(b):
        p = Path(b.root, ".devcontainer/devcontainer.json")
        feats = ",".join(f'"ghcr.io/example/f{i}/f{i}:1": {{}}' for i in range(100))
        p.write_text(p.read_text().replace('"features": {', '"features": {' + feats + ",", 1))
    b, r, doc, prob = project(many_features, "j12mf")
    ctx.check(doc is not None and r.exit in (0, 2, 6) and not r.timed_out, "100 Feature references: a bounded result, no crash", (prob, r.exit, r.err[:200]))
    if doc:
        ctx.check(len(doc["data"]["findings"]) <= 765, "100 Feature references: at most 765 findings")
        ctx.check(any(f["code"].startswith("feature.") and f["status"] == "unavailable" and f["message"].startswith("[probe_failed]") for f in doc["data"]["findings"]), "100 Feature references: the check that hit the bound is unavailable probe_failed (DR-053)")
    def many_creds(b):
        for i in range(64):
            q = Path(b.home, f".config/example/s{i}")
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text("x")
        add_mounts(b, [f"type=bind,source=~/.config/example/s{i},target=/c/{i}" for i in range(70)])
    b, r, doc, prob = project(many_creds, "j12cr", "operator")
    if ctx.check(doc is not None, "70 credential mounts: one envelope", (prob, r.err[:200], r.timed_out)):
        cs = [f for f in doc["data"]["findings"] if f["code"] == "credential.source"]
        ctx.check(cs and all(f["status"] == "passed" for f in cs), "70 credential mounts: only the first 64 are examined, so the 6 missing ones after them are not reported", [(f["status"], f["message"][:40]) for f in cs][:5])
    probes_hang(ctx)
    two_tokens(ctx)
    hostile_size(ctx, overhead)
    for how in ("timeout", "cancel"):
        stall(ctx, how)


def probes_hang(ctx):
    """doctor@v3 DR-044 (F6, F17): a launcher that never ends, a launcher that writes without end, eight registries that answer after 4 seconds and a
    record store that holds a FIFO: each probe is unavailable probe_failed after its bound, every other finding is returned, the run ends inside the limit."""
    case = C.case("c20-operator-healthy")
    box = Box(ctx.t, "j12lh", project=case["project"])
    ctx.cleanups.append(box.cleanup)
    box.facts["delaySeconds"] = 60
    box.write_facts()
    t0 = time.monotonic()
    r = box.aibox(box.doctor_argv("operator"), env=box.env() | ({"DR16_CASE": "c20-operator-healthy"} if ctx.t.hint else {}), timeout=60)
    took = time.monotonic() - t0
    doc, prob = parse_envelope(r.out)
    fs = (doc or {}).get("data", {}).get("findings", [])
    ctx.check(doc is not None and not r.timed_out and took < 30, f"a launcher that never ends: the run answers inside the default limit (took {took:.1f}s)", (prob, took))
    ctx.check(any(f["status"] == "unavailable" and f["message"].startswith("[probe_failed]") for f in fs) and any(f["code"] == "project.definition" and f["status"] == "passed" for f in fs),
              "a launcher that never ends: the probe is unavailable probe_failed and the other findings stay", [(f["code"], f["status"]) for f in fs][:6])
    box = Box(ctx.t, "j12le", project=case["project"])
    ctx.cleanups.append(box.cleanup)
    box.facts["endlessOutput"] = True
    box.write_facts()
    t0 = time.monotonic()
    r = box.aibox(box.doctor_argv("operator"), env=box.env() | ({"DR16_CASE": "c20-operator-healthy"} if ctx.t.hint else {}), timeout=60)
    took = time.monotonic() - t0
    doc, prob = parse_envelope(r.out)
    fs = (doc or {}).get("data", {}).get("findings", [])
    ctx.check(doc is not None and not r.timed_out and took < 30 and len(r.stdout) < (1 << 20), f"a launcher that writes without end: bounded output and time (took {took:.1f}s)", (prob, took, len(r.stdout)))
    ctx.check(any(f["code"] == "project.definition" and f["status"] == "passed" for f in fs), "a launcher that writes without end: the other findings stay", [(f["code"], f["status"]) for f in fs][:6])
    # eight registries that each answer after 4 seconds
    box = Box(ctx.t, "j12er", project=case["project"])
    ctx.cleanups.append(box.cleanup)
    refs = [f"ghcr.io/example/slow{i}/feature:1" for i in range(8)]
    real = Realized()
    add_registry_refs(box, refs, real)
    need = ctx.need(ctx.t.openssl, "openssl (the registry fake needs a test certificate authority)")
    pki_dir = tempfile.mkdtemp(prefix="pki-", dir=box.base)
    pki = make_pki(pki_dir, need)
    digests = {repo_path(ref): d["integrity"] for ref, d in json.loads(Path(box.root, ".devcontainer/devcontainer-lock.json").read_text())["features"].items() if ref in refs}
    reg = Registry(pki, {repo_path(ref): "slow4" for ref in refs}, digests)
    ctx.cleanups.append(reg.stop)
    box.extra_env["AIBOX_TEST_DR_REGISTRY_HOST"] = reg.host
    box.extra_env["AIBOX_TEST_DR_CA_FILE"] = pki[0]
    box.chown_tree(box.base)
    box.write_facts()
    box.write_policy()
    t0 = time.monotonic()
    r = box.aibox(box.doctor_argv("operator", online=True), env=box.env() | ({"DR16_CASE": "c20-operator-healthy"} if ctx.t.hint else {}), timeout=90)
    took = time.monotonic() - t0
    doc, prob = parse_envelope(r.out)
    fs = (doc or {}).get("data", {}).get("findings", [])
    lc = [f for f in fs if f["code"] == "feature.lock-current"]
    ctx.check(doc is not None and not r.timed_out and took < 30 and doc.get("outcome") == "succeeded", f"eight registries that answer after 4 seconds: the run ends inside the limit with its findings (took {took:.1f}s)", (prob, took, r.exit))
    ctx.check(not [f for f in lc if f["status"] == "failed"] and all(f["message"].startswith(("[probe_failed]", "[registry_unreachable]")) for f in lc if f["status"] == "unavailable")
              and any(f["code"] == "project.definition" and f["status"] == "passed" for f in fs),
              "eight registries: a digest that was read is judged, the others are unavailable with their reason, and no other finding is lost", [(f["status"], f["message"][:30]) for f in lc][:9])
    # a record store that holds a FIFO
    box = Box(ctx.t, "j12ff", project=case["project"])
    ctx.cleanups.append(box.cleanup)
    ops = Path(box.state, "aibox/operations")
    ops.mkdir(parents=True, exist_ok=True)
    os.chmod(ops.parent, 0o700)
    os.chmod(ops, 0o700)
    os.mkfifo(ops / "op-fifo.json", 0o600)
    box.chown_tree(box.base)
    box.write_facts()
    box.write_policy()
    t0 = time.monotonic()
    r = box.aibox(box.doctor_argv("operator"), env=box.env() | ({"DR16_CASE": "c20-operator-healthy"} if ctx.t.hint else {}), timeout=60)
    took = time.monotonic() - t0
    doc, prob = parse_envelope(r.out)
    fs = (doc or {}).get("data", {}).get("findings", [])
    rec = [f for f in fs if f["code"] == "operation.records"]
    ctx.check(doc is not None and not r.timed_out and took < 5, f"a record store with a FIFO: the run ends (took {took:.1f}s)", (prob, took))
    ctx.check(rec and rec[0]["status"] == "unavailable" and rec[0]["message"].startswith("[probe_failed]"), "a record store with a FIFO: operation.records is unavailable probe_failed, never healthy", [(f["status"], f["message"][:40]) for f in rec])
    ctx.check(not [f for f in fs if "op-fifo" in json.dumps(f)], "a record store with a FIFO: the FIFO was never opened for a read that blocks")


def cpu_seconds(pid):
    """User and system time of the process and its threads."""
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def hostile_size(ctx, overhead):
    """J-DR-12: project files whose size or shape must not cost more than linear work, the timeout (124) and no work after the answer."""
    if ctx.t.hint:
        ctx.skip("hostile sizes, 124 and the CPU time after the answer", "the stand-in takes its facts from the case file (self-test)")
        return
    def project(name, defn, files=None):
        b = Box(ctx.t, name)
        ctx.cleanups.append(b.cleanup)
        for rel, text in {".devcontainer/devcontainer.json": defn if isinstance(defn, str) else json.dumps(defn), **(files or {})}.items():
            p = Path(b.root, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        b.chown_tree(b.base)
        return b
    def findings(b, context="local", extra=(), seconds=1.0):
        r = b.aibox(b.doctor_argv(context, extra=extra), timeout=60)
        doc, _ = parse_envelope(r.out)
        ctx.check(doc is not None and "goroutine" not in r.err, f"{b.base.rsplit('/', 1)[1][:6]}: one envelope and no stack trace", r.err[-200:])
        got = {}
        for f in ((doc or {}).get("data") or {}).get("findings", []):
            got.setdefault(f["code"], []).append((f["status"], f["message"].split("]")[0][1:]))
        return r, doc, got
    man = lambda i, **k: json.dumps({"id": i, "version": "1.0.0", **k})
    # 1 MiB of `[`
    b = project("h1nest", "[" * ((1 << 20) - 16))
    r, _, got = findings(b)
    ctx.eq(got.get("project.definition"), [("failed", "malformed")], "1 MiB of `[` is a malformed definition")
    r = b.aibox(["inspect", "--project", b.root, "--format", "json"], timeout=30)
    ctx.check(r.exit == 2 and "goroutine" not in r.err, "1 MiB of `[`: inspect rejects it without a crash", (r.exit, r.err[-200:]))
    s = mcpx.start(ctx, b, "local")
    for tool in ("check_workspace", "inspect_workspace", "check_workspace"):
        ctx.check(mcpx.call(s, tool, {"requestId": "n1", "projectRoot": b.root})["structured"] is not None, f"1 MiB of `[`: mcp serve survives {tool}")
    s.close()
    # 40 Features that depend on every later one
    feats = {f"./features/f{i}": {} for i in range(40)}
    b = project("h2deps", {"image": "x", "features": feats}, {f".devcontainer/features/f{i}/devcontainer-feature.json": man(f"f{i}", dependsOn={f"./features/f{j}": {} for j in range(i + 1, 40)}) for i in range(40)})
    r, _, got = findings(b)
    ctx.check(got.get("feature.dependencies") == [("passed", "ok")] and r.seconds < 1 + overhead, f"40 Features with every dependency: under 1 s plus the {overhead}s of a trivial process (took {r.seconds}s)", got.get("feature.dependencies"))
    # an array with unique items, in both contexts: every pair compared takes many minutes, a linear check well below a second (15 s leaves room for a loaded machine)
    b = project("h3uniq", {"image": "x", "customizations": {"aibox": {"schemaVersion": "1", "harnesses": {"order": [f"n{i}" for i in range(100000)]}}}})
    for context in ("local", "operator"):
        r, _, got = findings(b, context)
        ctx.check(got.get("customization.schema") == [("passed", "ok")] and r.seconds < 15, f"{context}: 100000 unique items: linear (took {r.seconds}s)", (got.get("customization.schema"), r.exit))
    # the file bounds
    names = [f"g{i}" for i in range(64)]
    files = {}
    for n in names:
        files.update({f".devcontainer/{n}/devcontainer-feature.json": man(n), f".devcontainer/{n}/lib/catalog.sh": "#\n", f".devcontainer/{n}/install.sh": "#\n"})
    extra = {f"./x{i}": {} for i in range(100)}
    files[".devcontainer/g0/devcontainer-feature.json"] = man("g0", dependsOn=extra)
    files.update({f".devcontainer/x{i}/devcontainer-feature.json": man(f"x{i}") for i in range(100)})
    files.update({f".devcontainer/x{i}/y": "" for i in range(100)})
    files.update({f".devcontainer/x{i}/devcontainer-feature.json": man(f"x{i}", dependsOn={f"./z{i}": {}}) for i in range(100)})
    files.update({f".devcontainer/z{i}/devcontainer-feature.json": man(f"z{i}") for i in range(100)})
    b = project("h4many", {"image": "x", "features": {f"./{n}": {} for n in names}}, files)
    r, _, got = findings(b)
    ctx.eq(got.get("feature.dependencies"), [("unavailable", "probe_failed")], "more than 256 project files: the check that hit the bound is unavailable probe_failed")
    opts = {"version": {"type": "string", "enum": ["1.0.0"], "default": "1.0.0"}}
    cat = "AIBOX_FEATURE_VERSIONS='1.0.0'\nAIBOX_FEATURE_DEFAULT_VERSION='1.0.0'\nAIBOX_FEATURE_TARGETS='a:b:c:amd64:e'\n"
    b = project("h5inst", {"image": "x", "features": {"./f": {}}}, {".devcontainer/f/devcontainer-feature.json": man("f", options=opts), ".devcontainer/f/lib/catalog.sh": cat, ".devcontainer/f/install.sh": "#" * ((1 << 20) + 1)})
    ctx.eq(findings(b)[2].get("feature.adaptation"), [("unavailable", "probe_failed")], "an install.sh above 1 MiB is unavailable probe_failed")
    # 65 references: no check of the Features is passed
    b = project("h6refs", {"image": "x", "features": {f"./g{i:02}": {} for i in range(64)} | {"./zz": {}}}, {f".devcontainer/g{i:02}/devcontainer-feature.json": man(f"g{i:02}") for i in range(64)} | {".devcontainer/zz/devcontainer-feature.json": "broken"})
    got = findings(b)[2]
    ctx.check(all(got.get(c) == [("unavailable", "probe_failed")] for c in ("feature.reference", "feature.manifest", "feature.options", "feature.dependencies")), "65 references: each check that hit the bound is unavailable probe_failed", {c: v for c, v in got.items() if c.startswith("feature.")})
    # a mount source behind long chains of links takes longer than the limit: 124 without a finding, and no work after the answer
    b = project("h7link", {"image": "x", "mounts": [f"source=${{localWorkspaceFolder}}/l200,target=/a{i}" for i in range(15000)]}, {"t/x": ""})
    os.symlink("t/x", Path(b.root, "l0"))
    for i in range(1, 201):
        os.symlink("t/../" * 600 + f"l{i - 1}", Path(b.root, f"l{i}"))
    for context in ("local", "operator"):
        r, doc, _ = findings(b, context, ["--timeout", "2"])
        ctx.check(r.exit == 124 and r.seconds < 10 and doc is not None and "data" not in doc and (doc.get("error") or {}).get("code") == "operation_timeout", f"{context}: a run over its limit answers 124 with operation_timeout and no finding (took {r.seconds}s)", (r.exit, r.out[:200]))
    s = mcpx.start(ctx, b, "local", env=b.env(AIBOX_EXECUTION__TIMEOUT_SECONDS="2"))
    got = mcpx.call(s, "check_workspace", {"requestId": "t1", "projectRoot": b.root})
    ctx.eq(((got["structured"] or {}).get("error") or {}).get("code"), "operation_timeout", "mcp serve: the answer of a run over its limit")
    time.sleep(1)
    before = cpu_seconds(s.proc.pid)
    time.sleep(3)
    used = cpu_seconds(s.proc.pid) - before
    ctx.check(used < 0.3, f"mcp serve: no work for a request after its answer ({used:.2f} CPU seconds in 3 seconds)", used)
    s.close()


def two_tokens(ctx):
    """doctor@v3 DR-S5 (F10): two public references of one registry, each with its own anonymous token; the token of one is never sent for the other."""
    case = C.case("c24-operator-online-lock-current")
    case["facts"].pop("registryChanged", None)
    case["facts"]["registry"] = {"ghcr.io/example/pub/one:1": "token_same", "ghcr.io/example/pub/two:1": "token_changed"}
    box = Box(ctx.t, "j12tk", project=case["project"], seams=True)
    ctx.cleanups.append(box.cleanup)
    real = realize(box, case, ctx, ctx.t.canaries[0] if ctx.t.canaries else "DR-CANARY-0")
    ctx.cleanups.append(real.stop)
    r = box.aibox(case_argv(box, case, real, "r1"), env=box.env() | ({"DR16_CASE": "c24-operator-online-lock-current", "DR16_CASE_JSON": json.dumps(case)} if ctx.t.hint else {}))
    doc, prob = parse_envelope(r.out)
    reqs = real.registry.requests if real.registry else []
    toks = [q for q in reqs if q["path"].startswith("/token")]
    mans = [q for q in reqs if "/manifests/" in q["path"]]
    scopes = sorted(re.search(r"scope=([^&]+)", q["path"]).group(1).replace("%3A", ":").replace("%2F", "/") for q in toks if "scope=" in q["path"])
    ctx.eq(scopes, ["repository:example/pub/one:pull", "repository:example/pub/two:pull"], "two public references of one registry: one token request for each reference, scope pull on its repository")
    sent = {}
    for q in mans:
        repo = q["path"].split("/manifests/")[0].removeprefix("/v2/")
        if "authorization" in q["headers"]:
            sent.setdefault(repo, set()).add(q["headers"]["authorization"])
    ctx.check(len(sent) == 2 and all(len(v) == 1 for v in sent.values()) and len({next(iter(v)) for v in sent.values()}) == 2,
              "two public references: each manifest request carries the token of its own reference, and the two tokens differ", {k: len(v) for k, v in sent.items()})
    ctx.check(not [q for q in toks if "authorization" in q["headers"] or "cookie" in q["headers"]], "the token requests carry no credential and no cookie")
    ctx.check(not [q for q in reqs if "referer" in q["headers"]], "no request carries a Referer")
    lc = [f for f in (doc or {}).get("data", {}).get("findings", []) if f["code"] == "feature.lock-current"]
    ctx.check(len(lc) == 1 and lc[0]["status"] == "failed" and lc[0]["message"].startswith("[digest_changed]") and "two" in lc[0]["path"] + lc[0]["message"],
              "two public references: the changed digest of the second is found, the unchanged first has no finding", [(f["status"], f["message"][:60], f["path"]) for f in lc])
    scan(ctx, "two tokens stdout", r.out)
    scan(ctx, "two tokens stderr", r.err)
    for q in toks + mans:
        ctx.check(not any(t in r.out + r.err for t in {h.removeprefix("Bearer ") for h in [q["headers"].get("authorization", "")] if h}), "a token is never printed")
        break


@journey("J-DR-13")
def j13(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    box = Box(ctx.t, "j13", project="projects/ok")
    ctx.cleanups.append(box.cleanup)
    env = box.env() | ({"DR16_CASE": "c01-local-host-healthy"} if ctx.t.hint else {})
    r = box.aibox(box.doctor_argv("local", checks=["feature.options", "project.definition"]), env=env)
    doc, prob = parse_envelope(r.out)
    if ctx.check(doc is not None, "a valid selection: one envelope", (prob, r.err[:200])):
        codes = [f["code"] for f in doc["data"]["findings"]]
        ctx.check(set(codes) == {"feature.options", "project.definition"} and codes == sorted(codes, key=D.CODES.index), "a valid selection returns exactly the selected findings in registry order", codes)
    bad = [("an unknown code", ["no.such-check"]), ("an operator-only code in the local context", ["runtime.engine"]), ("a duplicate", ["project.definition", "project.definition"]), ("65 codes", ["project.definition"] * 65),
           ("65 distinct-looking codes", [f"x{i}.y" for i in range(65)])]
    for label, checks in bad:
        box.facts_ = None
        r = box.aibox(box.doctor_argv("local", checks=checks), env=env)
        doc, prob = parse_envelope(r.out)
        ctx.eq(r.exit, 2, f"{label}: exit 2")
        ctx.check(doc is None or ((doc.get("error") or {}).get("code") == "invalid_input" and "data" not in doc), f"{label}: invalid_input with no data and no finding", doc)
    ctx.eq(box.calls(), [], "no child was started and nothing was read")
    s = mcpx.start(ctx, box, "local", env=env)
    for label, args in (("a relative path", {"requestId": "m1", "projectRoot": "relative/path"}), ("an extra field", {"requestId": "m2", "projectRoot": box.root, "bogus": 1})):
        res = mcpx.call(s, "check_workspace", args)
        raw = res["raw"]
        ok = ("error" in raw and (raw["error"].get("data") or {}).get("code") == "invalid_input") or (res["isError"] and ((res["structured"] or {}).get("error") or {}).get("code") == "invalid_input")
        ctx.check(ok, f"MCP {label}: invalid_input", str(raw)[:300])
    s.close()


@journey("J-DR-14")
def j14(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    cn = canary(ctx)
    secret = "ghp_" + "A1b2C3d4" * 5
    outside = Path(ctx.t.work, "outside-" + ctx.jid)
    outside.mkdir(exist_ok=True)
    os.chmod(outside, 0o755)
    (outside / "feature").mkdir(exist_ok=True)
    (outside / "feature/devcontainer-feature.json").write_text(json.dumps({"id": "x", "name": cn, "version": "1.0.0"}))
    (outside / "secret.json").write_text(json.dumps({"features": {cn: {"version": cn}}}))
    for f in outside.rglob("*"):
        os.chmod(f, 0o644 if f.is_file() else 0o755)
    def deep(b):
        Path(b.root, ".devcontainer/devcontainer.json").write_text("[" * 200000 + "]" * 200000)
    def ctl(b):
        p = Path(b.root, ".devcontainer/devcontainer.json")
        feats = {"./features/a\u0001b\u001b[31m": {"version": cn}, "./features/has space": {}, "ghcr.io/x/" + "y" * 4096 + ":1": {}, f"./features/{cn} x": {}, "ghcr.io/ex/ample:1": {"opt\u0007": cn}}
        d = {"name": "ctl", "image": "x", "features": feats, "mounts": [f"type=bind,source=${{localWorkspaceFolder}}/{cn}\u0002,target=/d"],
             "customizations": {"aibox": {"schemaVersion": "1", cn + " k": 1}}}
        p.write_text(json.dumps(d))
    def secretval(b):
        p = Path(b.root, ".devcontainer/devcontainer.json")
        p.write_text(p.read_text().replace('"version": "0.17.0"', f'"version": "{secret}", "token": "{secret}"', 1))
    def links(b):
        d = Path(b.root, ".devcontainer")
        for n in ("devcontainer-lock.json",):
            os.unlink(d / n)
            os.symlink(outside / "secret.json", d / n)
        shutil_rm(d / "features/k9s-copy")
        os.symlink(outside / "feature", d / "features/k9s-copy")
        os.symlink(outside / "secret.json", Path(b.root, "data/link"))
        add_mounts(b, ["type=bind,source=${localWorkspaceFolder}/data/link,target=/x"])
    def fifos(b):
        d = Path(b.root, ".devcontainer")
        os.unlink(d / "devcontainer-lock.json")
        os.mkfifo(d / "devcontainer-lock.json")
        os.unlink(d / "features/k9s-copy/lib/catalog.sh")
        os.mkfifo(d / "features/k9s-copy/lib/catalog.sh")
    def unreadable(b):
        d = Path(b.root, ".devcontainer")
        os.chmod(d / "features/k9s-copy/install.sh", 0)
        os.chmod(d / "devcontainer-lock.json", 0)
    def badbytes(b):
        Path(b.root, ".devcontainer/devcontainer.json").write_bytes(b"\xef\xbb\xbf{\"name\":\"\xff\xfe\x00\"}")
    def huge(b):
        Path(b.root, ".devcontainer/devcontainer.json").write_text('{"name":"' + "x" * (6 << 20) + '"}')
    for name, fn in (("deep", deep), ("control", ctl), ("secret", secretval), ("links", links), ("fifos", fifos), ("unreadable", unreadable), ("badbytes", badbytes), ("huge", huge)):
        for context in ("local", "operator"):
            if context == "operator" and name not in ("control", "links"):
                continue
            b = Box(ctx.t, f"j14{name[:4]}", project="projects/ok")
            ctx.cleanups.append(b.cleanup)
            fn(b)
            if context == "operator":
                add_mounts(b, [f"type=bind,source=~/.config/{cn}.cred,target=/c"])
                Path(b.home, f".config/{cn}.cred").write_text(cn)
                os.chmod(Path(b.home, f".config/{cn}.cred"), 0o000)
                b.facts["containers"] = []
                b.write_facts()
            b.chown_tree(b.base)
            before = tree_state(b)
            e = b.env(DR_CANARY_TOKEN=cn, DR_CANARY_SECRET=secret) | ({"DR16_CASE": "c01-local-host-healthy" if context == "local" else "c20-operator-healthy"} if ctx.t.hint else {})
            r = b.aibox(b.doctor_argv(context), env=e, timeout=90)
            label = f"{name}/{context}"
            ctx.check(not r.timed_out, f"{label}: no hang (finished in {r.seconds}s)", r.seconds)
            doc, prob = parse_envelope(r.out)
            ctx.check(r.exit in (0, 2, 3, 4, 6) and (doc is not None or r.exit == 2), f"{label}: a finding or an error, never a crash (exit {r.exit})", (prob, r.err[-300:]))
            bad_err = re.search(r"panic:|goroutine \d|Traceback|SIGSEGV|fatal error", r.err + r.out)
            ctx.check(not bad_err, f"{label}: no panic or stack trace", (r.err + r.out)[-300:])
            if doc and doc.get("data"):
                ctx.check(not check_result_errors(doc["data"]), f"{label}: data valid under the schema", check_result_errors(doc["data"])[:2])
                for f in doc["data"]["findings"]:
                    txt = f["message"] + f.get("path", "") + f["remediation"]
                    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", txt):
                        ctx.check(False, f"{label}: no control character in a finding", repr(txt[:80]))
                        break
                    if len(f["message"]) > 512:
                        ctx.check(False, f"{label}: message at most 512 characters")
                        break
            scan(ctx, f"{label} stdout", r.out, [secret])
            scan(ctx, f"{label} stderr", r.err, [secret])
            ctx.eq(snap_diff(before["project"], tree_state(b)["project"]), [], f"{label}: the project tree is unchanged")
    box = Box(ctx.t, "j14out", project="projects/ok")
    ctx.cleanups.append(box.cleanup)
    ctx.skip("a file-access recorder of every open", "no recorder is available in this image: the canary in the symbolic-link targets stands in for it (READINGS DR-R3)") if not ctx.t.strace else None


def shutil_rm(p):
    import shutil
    shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) and not os.path.islink(p) else (os.unlink(p) if os.path.lexists(p) else None)


PROBE_CODES = {"binary_missing", "binary_not_executable", "binary_version_mismatch", "home_copy_present", "runtime_endpoint_visible"}


@journey("J-DR-15")
def j15(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    for cid in ("c02-local-container-healthy", "c16-harness-mirror"):
        box, case, real, res, (doc, prob) = run_case(ctx, cid)
        if not check_envelope(ctx, cid, doc, prob, case, res):
            continue
        d_i, ri = inspect_env(ctx, box, {"case": cid})
        hs = (((d_i or {}).get("data") or {}).get("harnessState") or {}).get("findings")
        if not ctx.check(hs is not None, f"{cid}: inspect gives data.harnessState.findings", (ri.exit, ri.out[:200])):
            continue
        codes = {f["code"] for f in hs}
        for f in doc["data"]["findings"]:
            if f["code"].startswith("harness."):
                c = f["code"][8:]
                if c in PROBE_CODES:
                    continue    # IN-20: the probe codes come from the probe of the container (harness-state@v2 probe findings); inspect without --probe has none
                if c in codes:
                    ctx.check(f["status"] == "failed", f"{cid}: {f['code']} is failed because inspect reports it", f["status"])
                else:
                    ctx.check(f["status"] in ("passed", "unavailable", "skipped"), f"{cid}: {f['code']} is not failed because inspect does not report it", f["status"])
        ctx.check(all(any(f["code"] == "harness." + c and f["status"] == "failed" for f in doc["data"]["findings"]) for c in codes), f"{cid}: every inspect finding appears as a failed harness finding", sorted(codes))
        for s in real.skips:
            ctx.skip(f"{cid}: {s.split(':')[0]}", s)


@journey("J-DR-16")
def j16(ctx: Ctx):
    ctx.need(ctx.t.aibox_seams, "--aibox-seams")
    ex = C.REPO / "examples/doctor-fault"
    fx = C.DOC / "fixtures/projects/fault"
    if ctx.check(ex.is_dir(), "examples/doctor-fault exists in the candidate"):
        a = {str(p.relative_to(ex)): p.read_bytes() for p in ex.rglob("*") if p.is_file()}
        b = {str(p.relative_to(fx)): p.read_bytes() for p in fx.rglob("*") if p.is_file()}
        ctx.eq(sorted(a), sorted(b), "the example has the file set of fixtures/projects/fault")
        ctx.check(all(a.get(k) == v for k, v in b.items()), "the example equals fixtures/projects/fault byte for byte", [k for k in b if a.get(k) != b[k]])
    box = Box(ctx.t, "j16", project=ex if ex.is_dir() else "projects/fault")
    ctx.cleanups.append(box.cleanup)
    env = box.env() | ({"DR16_CASE": "c06-demo-fault"} if ctx.t.hint else {})
    argv = box.doctor_argv("local")
    r1 = box.aibox(argv, env=env)
    d1, p1 = parse_envelope(r1.out)
    ctx.eq(r1.exit, 2, "the demo run exits 2")
    if d1:
        failed = [f for f in d1["data"]["findings"] if f["status"] == "failed"]
        ctx.check(len(failed) == 1 and failed[0]["code"] == "feature.options" and failed[0]["message"].startswith("[value_outside_enum]") and failed[0]["source"] == "layer:project",
                  "one failed finding feature.options with reason value_outside_enum and layer:project", [(f["code"], f["message"][:40]) for f in failed])
        ctx.check(failed and failed[0]["remediation"].endswith("aibox://guides/v1/tools for the steps."), "the remediation names the guide tools")
        ctx.check(failed and failed[0].get("path") == ".devcontainer/devcontainer.json#features", "the path is .devcontainer/devcontainer.json#features", failed[0].get("path") if failed else None)
    s = mcpx.start(ctx, box, "knowledge", seams=False)
    rd = mcpx.read(s, "aibox://guides/v1/tools")
    txt = (((rd.get("result") or {}).get("contents") or [{}])[0]).get("text", "")
    s.close()
    ctx.check("version" in txt and "0.17.0" in txt or "option" in txt, "the guide tools describes the edit (option version)", txt[:200])
    p = Path(box.root, ".devcontainer/devcontainer.json")
    t = p.read_text()
    ctx.check('"version": "0.16.0"' in t, "the example holds the outside-the-enum value 0.16.0")
    p.write_text(t.replace('"version": "0.16.0"', '"version": "0.17.0"'))
    box.chown_tree(str(p))
    env2 = box.env() | ({"DR16_CASE": "c20-operator-healthy"} if False else {})
    if ctx.t.hint:
        env2["DR16_CASE"] = "c01-local-host-healthy"
    r2 = box.aibox(argv, env=env2)
    d2, p2 = parse_envelope(r2.out)
    if d2 and not ctx.t.hint:
        ctx.eq(r2.exit, 0, "after the one edit the run exits 0")
        ctx.check(not [f for f in d2["data"]["findings"] if f["status"] == "failed"], "after the one edit no finding is failed")
    elif d2:
        ctx.skip("the second demo run", "the stand-in takes facts from the case file; the real product reads the edited file (self-test)")
    s = mcpx.start(ctx, box, "local", env=env)
    res = mcpx.call(s, "check_workspace", {"requestId": "demo-1", "projectRoot": box.root})
    s.close()
    ctx.check(res["structured"] is not None and res["isError"] is False, "check_workspace answers the demo request without isError", str(res["raw"])[:200])
    for cid in ("c07-adaptation-catalog-mismatch", "c08-adaptation-digest-missing"):
        bx, case, real, rs, (doc, prob) = run_case(ctx, cid)
        g = C.golden(cid)
        if doc and doc.get("data"):
            ad = [f for f in doc["data"]["findings"] if f["code"] == "feature.adaptation" and f["status"] == "failed"]
            ga = [f for f in g["data"]["findings"] if f["code"] == "feature.adaptation" and f["status"] == "failed"]
            ctx.check(ad and [f["message"] for f in ad] == [f["message"] for f in ga], f"{cid}: feature.adaptation has the reasons of its golden", [f["message"] for f in ad])


@journey("J-DR-17")
def j17(ctx: Ctx):
    I = C.interfaces("doctor")["docs"]
    docs = C.REPO / "docs-site/content/docs"
    pages = {}
    for pg in I["pages"]:
        p = C.REPO / pg["path"]
        if ctx.check(p.is_file(), f"page {pg['path']} exists"):
            pages[pg["path"]] = p.read_text()
            slug = lambda h: re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", h.lower())).strip("-")
            # a section is a heading with an explicit anchor `{#id}` (Hugo attribute) or the slug of its text
            heads = {(re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", h).group(1) if re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", h) else slug(h))
                     for h in re.findall(r"^#{2,3} (.+)$", pages[pg["path"]], re.M)}
            for s in pg["sections"]:
                ctx.check(s in heads, f"{pg['path']}: section {s} exists", sorted(heads)[:8])
    gdp = C.REPO / "docs-site/content/docs/guides/doctor.md"
    allt = " ".join(pages.values()).lower() + " " + (gdp.read_text().lower() if gdp.exists() else "")
    norm = lambda t: re.sub(r"[^a-z0-9]+", " ", t.lower())
    for st in I["requiredStatements"]:
        words = [w for w in norm(st).split() if w not in ("the", "a", "an", "is", "are", "not", "of", "no")]
        ctx.check(all(w in norm(allt) for w in words), f"required statement present: {st}", words)
    fp = pages.get("docs-site/content/docs/doctor/findings.md", "")
    golden = (C.DOC / "fixtures/reference-table.golden.md").read_text().strip()
    m = re.search(r"## Registry table.*?\n(.*?)(?=\n## |\Z)", fp, re.S | re.I)
    ctx.check(golden in fp, "the generated registry table in findings.md equals fixtures/reference-table.golden.md")
    codes = [c["code"] for c in C.interfaces("doctor")["registry"]["checks"]]
    ctx.check(all(fp.count(f"`{c}`") >= 1 for c in codes), "every code has a row in the reference page", [c for c in codes if f"`{c}`" not in fp][:5])
    # the examples against the binary
    if ctx.t.aibox_seams or ctx.t.aibox:
        for cmd in I["examples"]:
            argv = cmd.split()[1:]
            proj = argv[argv.index("--project") + 1]
            src = C.REPO / proj
            if not src.is_dir():
                ctx.check(False, f"example project {proj} exists")
                continue
            b = Box(ctx.t, "j17", project=src, seams=bool(ctx.t.aibox_seams))
            ctx.cleanups.append(b.cleanup)
            argv[argv.index("--project") + 1] = b.root
            r = b.aibox(argv, env=b.env() | ({"DR16_CASE": "c06-demo-fault" if "fault" in proj else "c01-local-host-healthy"} if ctx.t.hint else {}))
            ctx.eq(r.exit, 2 if "doctor-fault" in proj else 0, f"example `{cmd}` exits as documented")
    import shutil
    ctx.need(shutil.which("hugo"), "hugo (scripts/build-docs.sh needs the gate image: hugo, go and npm)")
    r, dest = shared_site(ctx, C.REPO)
    ctx.check(r.exit == 0, "the v1 site builds", (r.out + r.err)[-500:])
    ctx.skip("an altered registry fails the build", "the generated table is checked above against the golden; rebuilding an altered copy needs a second full site build (READINGS DR-R9)")
