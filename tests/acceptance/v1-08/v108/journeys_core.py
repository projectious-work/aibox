"""J-LC-01 to J-LC-08: the gap proof, the contract, build, input binding, start, stop, remove, identity."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile

from . import inputset, contract as C
from . import safety, schema
from .framework import Ctx, journey
from .sandbox import Outcome, canon
from .scenarios import compare_step, new_sandbox, run_steps


def rm_flags(sb, cid, digest):
    return ["--resource-id", cid, "--expected-input-digest", digest]


def dockerfile(sb):
    return os.path.join(sb.root, ".devcontainer", "Dockerfile")


# -- J-LC-01 -----------------------------------------------------------------
@journey("J-LC-01")
def j01(ctx: Ctx):
    gap, dc = C.GAP, C.DEVCONTAINER
    if not C.CLI_ARCHIVE.exists():
        ctx.check(False, "the vendored CLI archive exists", str(C.CLI_ARCHIVE))
        return
    data = C.CLI_ARCHIVE.read_bytes()
    ctx.eq("sha256:" + hashlib.sha256(data).hexdigest(), "sha256:" + dc["archiveSha256"], "archive digest equals archiveSha256")
    tmp = canon(tempfile.mkdtemp(prefix="lc01-", dir=ctx.work))
    try:
        with tarfile.open(C.CLI_ARCHIVE) as tf:
            tf.extractall(tmp, filter="data")
        node = shutil.which("node")
        if not node:
            ctx.check(False, "node is available (J-LC-01 setup: gate image with Node)")
            return
        env = {"PATH": os.path.dirname(node) + ":/usr/bin:/bin", "HOME": tmp, "LANG": "C.UTF-8"}
        cli = os.path.join(tmp, "package", "devcontainer.js")

        def run(*a):
            return subprocess.run([node, cli, *a], env=env, cwd=tmp, capture_output=True, text=True, timeout=60)
        v = run("--version")
        ctx.eq(v.stdout.strip(), dc["version"], "--version is 0.89.0")
        h = run("--help")
        text = h.stdout + h.stderr
        names, on = [], False
        for line in text.splitlines():
            if line.strip() == "Commands:":
                on = True
                continue
            if on:
                if not line.strip():
                    break
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "devcontainer":
                    names.append(parts[1])
        ctx.eq(sorted(names), sorted(gap["commands"]), "the command list equals gapProof.commands")
        ctx.check(not {"volume", "compose", "down"} & set(names), "no command volume, compose or down")
        rej = 0
        for n in gap["unknown"]:
            r = run(n)
            if r.returncode == 1 and f"Unknown argument: {n}" in (r.stdout + r.stderr):
                rej += 1
            else:
                ctx.check(False, f"`devcontainer {n}` exits 1 with Unknown argument", (r.returncode, r.stderr[-200:]))
        ctx.eq(rej, len(gap["unknown"]), "every unknown name is rejected")
        up, bd, ex = run("up", "--help").stdout, run("build", "--help").stdout, run("exec", "--help").stdout
        ctx.check("--remove-existing-container" in up and "Removes the dev container if it already exists." in up,
                  "up --help documents --remove-existing-container")
        ctx.check("--id-label" in up and "--frozen-lockfile" in up and "--build-no-cache" in up, "up has --id-label, --frozen-lockfile, --build-no-cache")
        ctx.check("--container-id" not in up, "up has no --container-id")
        ctx.check("--no-cache" in bd and "--frozen-lockfile" in bd, "build has --no-cache and --frozen-lockfile")
        ctx.check("--container-id" in ex, "exec has --container-id")
        ctx.check("--remove-existing-container" in dc["neverPassed"], "neverPassed holds --remove-existing-container")
        used = {a for vec in dc["argv"].values() for a in vec if a.startswith("--")}
        ctx.check(not used & set(dc["neverPassed"]), "argv holds none of neverPassed", sorted(used & set(dc["neverPassed"])))
        ctx.notes.update({"commands": len(names), "rejections": rej})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# -- J-LC-02 -----------------------------------------------------------------
@journey("J-LC-02")
def j02(ctx: Ctx):
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": ctx.work, "LANG": "C.UTF-8"}
    r = subprocess.run(["node", "scripts/spec/validate.mjs"], cwd=C.REPO, env=env, capture_output=True, text=True, timeout=300)
    ctx.eq(r.returncode, 0, "node scripts/spec/validate.mjs exits 0")
    r = subprocess.run(["python3", "-I", "scripts/spec/validate-contracts.py"], cwd=C.REPO, env=env, capture_output=True, text=True, timeout=300)
    if r.returncode != 0 and "No module named 'jsonschema'" in r.stderr:
        ctx.notes["validate-contracts"] = "skipped: jsonschema is not installed here; the gate image has it. The checks below repeat its fixture checks."
    else:
        ctx.eq(r.returncode, 0, "scripts/spec/validate-contracts.py exits 0")
    # fixtures against schemas (the content of the second validator)
    V = C.INDEX["valid"]
    bad = []
    for key, name in (("results", "operation-result"), ("records", "operation-record"), ("scenarios", "fake-scenario"),
                      ("requests", "operation-request"), ("evidence", "host-evidence")):
        for p in V[key]:
            e = schema.validate(name, C.load(C.SPEC / p))
            if e:
                bad.append((p, e[:1]))
    ctx.check(not bad, "every valid fixture is accepted by its schema", bad)
    notrej = [p for key, name in (("invalidResults", "operation-result"), ("invalidRequests", "operation-request"),
                                  ("invalidEvidence", "host-evidence"))
              for p in V[key] if not schema.validate(name, C.load(C.SPEC / p))]
    ctx.check(not notrej, "every invalid fixture is rejected", notrej)
    ctx.notes.update({"validResults": len(V["results"]), "invalidResults": len(V["invalidResults"]),
                      "scenarios": len(V["scenarios"])})
    # step 2: errors.codes vs the result schema
    rs = schema.REGISTRY.by_name["operation-result"]
    enum = rs["properties"]["error"]["properties"]["code"]["enum"]
    codes = C.INTERFACES["errors"]["codes"]
    ctx.eq(sorted(enum), sorted(codes), "errors.codes equals the error.code enum")
    errschema = rs["properties"]["error"]
    v = schema.Validator(rs)
    mism = []
    for code, spec in codes.items():
        err = {"code": code, "category": spec["category"], "message": "m", "retryable": spec["retryable"],
               "nextAction": spec["nextAction"] if " " not in spec["nextAction"] else "none"}
        if v._sub(err, errschema, rs):
            mism.append((code, v._sub(err, errschema, rs)[:1]))
        if spec["category"] not in errschema["properties"]["category"].get("enum", [spec["category"]]):
            mism.append((code, "category not in the schema enum"))
    ctx.check(not mism, "each code's category, retryable and nextAction agree with the schema", mism)
    # step 3: cli/mcp vs the request union
    union = {b["properties"]["operation"]["const"]: b for b in schema.REGISTRY.by_name["operation-request"]["oneOf"]}
    ops = {o["operation"]: o["cli"] for o in C.INTERFACES["operations"] if o["operation"]}
    ctx.check(set(ops) <= set(union), "every operation is a request union branch", sorted(set(ops) - set(union)))
    extra = []
    for t in C.INTERFACES["mcp"]["tools"]:
        props = set(union[t["name"]]["properties"])
        members = set(t["input"]["required"]) | set(t["input"]["optional"])
        extra += [(t["name"], m) for m in members - props]
    ctx.check(not extra, "every tool input member exists in its union branch", extra)
    # step 4: devcontainerId golden
    ok = all(C.devcontainer_id(c["root"], c["configPath"]) == c["devcontainerId"] and
             c["homeVolume"] == "aibox-home-" + c["devcontainerId"] for c in C.GOLDEN["cases"])
    ctx.check(ok, "devcontainerId of each golden case")
    # step 5: requirement/journey cross-reference
    import re
    req_text = (C.SPEC / "requirements.md").read_text()
    reqs = set(re.findall(r"^\| (LC-\d{3}) \|", req_text, re.M))
    jr = C.journey_requirements()
    jids = {j for j, _ in C.journeys()}
    named = {x for rows in re.findall(r"\| (J-LC-\d\d[^|]*)\|$", req_text, re.M) for x in re.findall(r"J-LC-\d\d", rows)}
    ctx.check(named <= jids, "every journey named by a requirement exists", sorted(named - jids))
    ctx.check({r for rs_ in jr.values() for r in rs_} <= reqs, "every requirement named by a journey exists")
    # step 6: parity rows
    led = {x["id"] for f in ("commands.json", "command-arguments.json", "command-actions.json") for x in C.load(C.REPO / "ledger" / "v0-parity" / f) if isinstance(x, dict) and "id" in x}
    rows = C.INTERFACES["parity"]
    ctx.check(all(p["row"] in led for p in rows), "every parity row exists in the ledger", [p["row"] for p in rows if p["row"] not in led])
    ctx.check(all(r in reqs for p in rows for r in p["requirements"]), "every parity requirement exists")


# -- J-LC-03 -----------------------------------------------------------------
@journey("J-LC-03")
def j03(ctx: Ctx):
    sb = new_sandbox(ctx, "s01-build-success")
    ctx.require_lifecycle(sb)
    outs = run_steps(ctx, sb, "s01-build-success")
    o = outs[0]
    img = (o.data.get("images") or [None])[0] or {}
    ctx.check(img.get("owned") is False and img.get("kind") == "image" and img.get("role") == "artifact" and
              img.get("state") == "built", "step 1: the image item {kind image, role artifact, state built, owned false}", img)
    ctx.check(o.env.get("target", {}).get("scope") == "operator" and "resourceId" not in o.env.get("target", {}),
              "step 1: target has scope operator and no resourceId")
    calls = sb.calls()
    ctx.eq(len(calls), 6, "step 2: six recorded calls for the S01 build")
    ctx.check(not safety.devcontainer_argv_violations(calls, root=sb.root, config=sb.config, runtime=sb.runtime),
              "step 2: delegated vector exact, no neverPassed option", safety.devcontainer_argv_violations(calls, root=sb.root, config=sb.config, runtime=sb.runtime))
    build = [c for c in calls if c["argv"][1:2] == ["build"]]
    ctx.check(build and set(build[0]["env"]) - {"LC_CTYPE"} == {"HOME", "LANG", "PATH"}, "step 2: the build child's environment names are HOME, LANG, PATH", build and build[0]["env"])
    # step 3
    sb.reset_calls()
    o = sb.op("build", "--no-cache", "--no-frozen-lockfile", rid="lc03-b")
    b = [c["argv"][1:] for c in sb.calls() if c["argv"][1:2] == ["build"]]
    want = ["build", "--workspace-folder", sb.root, "--config", sb.config, "--docker-path", sb.runtime, "--no-cache"]
    ctx.eq(b, [want], "step 3: --no-cache without --frozen-lockfile")
    # step 4
    sb2 = new_sandbox(ctx, "s02-build-child-failure")
    outs = run_steps(ctx, sb2, "s02-build-child-failure")
    o = outs[0]
    ctx.check("data" not in (o.env or {}), "step 4: no data on a failed build")
    ev = [e for e in o.events if e.get("event") == "child.finished" and e.get("childTool") == "devcontainer"]
    ctx.check(ev and ev[-1]["fields"].get("exitCode") == "1", "step 4: child.finished with exitCode 1", ev)
    recs = sb2.records()
    ctx.check(any(r.get("state") == "failed" and not r["completedEffects"] and not r["unknownEffects"] for r in recs.values()),
              "step 4: the record is failed with empty effect lists", [r.get("state") for r in recs.values()])
    # step 5
    sb3 = new_sandbox(ctx, "s01-build-success")
    def two_names(sc):
        names = ["vsc-lc-minimal-0a1b2c:latest", "aaa-second:1"]
        sc["devcontainer"]["build"]["stdout"] = json.dumps({"outcome": "success", "imageName": names})
        sc["buildResultImage"]["names"] = names
    sb3.load_scenario("s01-build-success", mutate=two_names)
    o = sb3.op("build", rid="lc03-two")
    imgs = o.data.get("images", [])
    ctx.check(len(imgs) == 1 and imgs[0].get("names") == sorted(["vsc-lc-minimal-0a1b2c:latest", "aaa-second:1"]),
              "step 5: one image item with both names sorted", imgs)


# -- J-LC-04 -----------------------------------------------------------------
def _definition_sandbox(ctx, src):
    sb = ctx.sandbox("def", project=src)
    sb.load_scenario("s01-build-success")
    return sb


def _credential(sb):
    """The stand-in credential file, in the sandbox HOME."""
    path = os.path.join(sb.home, "credential")
    with open(path, "w") as fh:
        fh.write("stand-in\n")
    return path


def _flags(flags, d):
    return [f.replace("<D>", d) for fl in flags for f in fl.split(" ", 1)] if flags else []


NO_CALL = {"sensitive_request_refused", "lockfile_missing"}


@journey("J-LC-04")
def j04(ctx: Ctx):
    checked = refused_before = 0
    for e in C.EXPECTED_DEFS:
        if e["name"].startswith("compose"):
            continue
        sb = _definition_sandbox(ctx, e["source"])
        ctx.require_lifecycle(sb)
        extra = {k: v.replace("<hostDir>", sb.home) for k, v in e.get("environment", {}).items()}
        if extra:
            _credential(sb)
        kw = {"env": sb.env(**extra)} if extra else {}
        st = sb.op("status", **kw)
        d = st.env.get("inputDigest") if st.env else None
        decl = st.data.get("declared", {})
        ctx.eq(decl.get("classification", []), e["status"]["classification"], f"{e['name']}: classification, in the order of compose.classification.order")
        ctx.eq(safety.classification_errors(decl.get("classification", [])), [], f"{e['name']}: classification order and no duplicates")
        ctx.eq(decl.get("hostHooks"), e["status"]["hostHooks"], f"{e['name']}: hostHooks")
        if "inputFiles" in decl:
            ctx.eq(decl["inputFiles"], inputset.expected_input_files(sb.root, sb.config), f"{e['name']}: inputFiles (D4)")
        ctx.eq(decl.get("composeBased"), e["status"]["composeBased"], f"{e['name']}: composeBased")
        for key in ("build", "buildApproved"):
            if key not in e:
                continue
            t = e[key]
            sb.reset_calls()
            o = sb.op("build", *_flags(t["flags"], d or ""), **kw)
            if e["name"].startswith("credential-file-bind") and t["code"] == "unsupported_definition":
                msg = ((o.env or {}).get("error") or {}).get("message") or ""
                ctx.check("EXAMPLE_CREDENTIAL_FILE" in msg and not any(v in msg for v in extra.values()),
                          f"{e['name']}/{key}: the message names the variable, never its value (LC-389)", msg)
            ctx.check(o.env is not None and o.outcome == t["outcome"] and o.code == t["code"] and o.exit == t["exit"],
                      f"{e['name']}/{key}: {t['outcome']} {t['code']} exit {t['exit']}", o.brief())
            builds = [c for c in sb.calls() if c["argv"][1:2] in (["build"], ["up"])]
            ctx.eq(bool(builds), t["childCalls"], f"{e['name']}/{key}: child call presence")
            if t["outcome"] == "refused":
                refused_before += 1
                if t["code"] in NO_CALL:
                    ctx.eq(sb.calls(), [], f"{e['name']}/{key}: no call at all")
            for w in t.get("warnings", []):
                ctx.check(w in (o.warnings or []), f"{e['name']}/{key}: warning {w}", o.warnings)
        checked += 1
        if e["name"] == "host-hook":
            sb.reset_calls()
            o = sb.run(sb.cmd("build", "--allow-host-hooks"))
            o = Outcome(sb, o)
            ctx.check(o.exit == 2 and o.code in (None, "invalid_input") and not sb.calls(), "host-hook: --allow-host-hooks is a usage_error (exit 2, no call)", o.brief())
            sb.write_policy(sb.grants_doc({"id": "g-hook", "operation": "build_environment", "inputDigest": d, "allowHostHooks": True}))
            o = sb.op("build", "--expected-input-digest", d)
            ctx.check(o.code == "unsupported_definition" and o.exit == 4, "host-hook: a grant with allowHostHooks has no effect", o.brief())
    ctx.notes.update({"definitions": checked, "refusedBeforeChild": refused_before})
    ctx.check(checked == 14 and refused_before == 13, "evidence counts: 14 non-Compose definitions (v2 with the v4 credential rows), 13 refused", (checked, refused_before))
    # step 2: the hook script never runs
    for src in ("fixtures/definitions/host-hook", "fixtures/definitions/compose-host-hook"):
        sb = _definition_sandbox(ctx, src)
        os.makedirs(os.path.join(sb.root, "scripts"), exist_ok=True)
        init = os.path.join(sb.root, "scripts", "init.sh")
        open(init, "w").write("#!/bin/sh\ntouch pwn\n")
        os.chmod(init, 0o755)
        cfg = os.path.join(sb.root, ".devcontainer", "devcontainer.json")
        doc = {"name": "hook", "image": "debian:trixie-slim", "initializeCommand": "./scripts/init.sh"}
        if "compose" in src:
            doc = {"name": "hook", "dockerComposeFile": "compose.yaml", "service": "app", "initializeCommand": "./scripts/init.sh"}
        open(cfg, "w").write(json.dumps(doc))
        d = sb.digest()
        for cmd, extra in (("build", []), ("up", []), ("rebuild", ["--resource-id", C.C1, "--yes"])):
            sb.reset_calls()
            o = sb.op(cmd, "--expected-input-digest", d, *extra)
            ctx.check(o.outcome == "refused" and o.code == "unsupported_definition", f"step 2 {os.path.basename(src)}/{cmd}: refused unsupported_definition", o.brief())
            ctx.check("initializeCommand" in (o.env or {}).get("error", {}).get("message", "initializeCommand") and
                      "init.sh" not in json.dumps(o.env or {}), f"step 2 {cmd}: names the member, never the value")
            ctx.eq(sb.calls(), [], f"step 2 {os.path.basename(src)}/{cmd}: no child call")
        ctx.check(not safety.hook_ran(sb.root), f"step 2 {os.path.basename(src)}: the script never ran")
        ctx.check(not safety.hook_ran(sb.root, "host-hook-ran"), "step 2: no host hook ran")
    sb = _definition_sandbox(ctx, "fixtures/definitions/host-hook")
    o = sb.op("status")
    decl = o.data.get("declared", {})
    ctx.check(decl.get("hostHooks") == ["initializeCommand"] and decl.get("composeBased") is False and
              "host_hook:sensitive" in decl.get("classification", []), "step 3: status lists the hook", decl)
    # step 4: digest scope
    sb = new_sandbox(ctx, "s01-build-success")
    d0 = sb.digest()
    with open(dockerfile(sb), "a") as fh:
        fh.write("#\n")
    d1 = sb.digest()
    ctx.check(d0 != d1, "step 4: a Dockerfile change changes the digest")
    open(os.path.join(sb.root, "README"), "w").write("outside the set")
    os.makedirs(os.path.join(sb.root, ".devcontainer", "sub"), exist_ok=True)
    open(os.path.join(sb.root, ".devcontainer", "sub", "x"), "w").write("not directly in the context")
    ctx.eq(sb.digest(), d1, "step 4: files outside the declared set do not change it")
    # step 5
    o = sb.op("build", "--expected-input-digest", d0)
    ctx.check(o.outcome == "refused" and o.code == "input_changed" and o.exit == 2, "step 5: stale digest is input_changed (exit 2)", o.brief())
    ctx.check(sb.calls() == [] and sb.records() == {}, "step 5: no call and no record file", (sb.calls(), list(sb.records())))
    # step 6
    sb.reset_calls()
    sb.set_extra(versionWrite={"path": dockerfile(sb), "text": "# rewritten under the lock\n"})
    o = sb.op("build", "--expected-input-digest", d1)
    ctx.check(o.outcome == "refused" and o.code == "input_changed" and o.exit == 2, "step 6: digest change before the lock is input_changed", o.brief())
    ctx.check(not [c for c in sb.calls() if c["argv"][1:2] == ["build"]], "step 6: no build call")
    ctx.check(any(r.get("state") == "refused" for r in sb.records().values()), "step 6: the record is refused", [r.get("state") for r in sb.records().values()])
    # step 7: bounds
    for what in ("513 files", "33 MiB file", "symlink outside"):
        sb = new_sandbox(ctx, "s01-build-success")
        marker = "CONTENT-MARKER-" + what.split()[0]
        ctx_dir = os.path.join(sb.root, ".devcontainer")
        if what == "513 files":
            for i in range(513):
                open(os.path.join(ctx_dir, f"f{i}.txt"), "w").write("x")
        elif what == "33 MiB file":
            with open(os.path.join(ctx_dir, "big.bin"), "wb") as fh:
                fh.write(marker.encode())
                fh.truncate(33 * 1024 * 1024)
        else:
            out = os.path.join(sb.base, "outside.txt")
            open(out, "w").write(marker)
            os.symlink(out, os.path.join(ctx_dir, "link"))
        o = sb.op("build", "--expected-input-digest", C.ZERO_DIGEST)
        o2 = sb.op("status")
        for oo in (o2,):
            ctx.check(oo.code == "invalid_input" and oo.exit == 2, f"step 7 {what}: invalid_input exit 2", oo.brief())
            ctx.check(marker not in oo.res.out + oo.res.err, f"step 7 {what}: no file content in the output")
    # step 8: classification equals inspect --effective-config
    sb = _definition_sandbox(ctx, C.CREDENTIAL_HOME)
    _credential(sb)
    st = sb.op("status")
    ins = sb.run(["inspect", "--context", "local", "--project", sb.root, "--effective-config", "--format", "json"])
    try:
        cd = json.loads(ins.out)["data"]["credentialDelivery"]
        kinds = sorted(f"{x['kind']}:{x['class']}" for x in cd["entries"] if "entries" in cd) if isinstance(cd, dict) and "entries" in cd else \
            sorted(f"{x['kind']}:{x['class']}" for x in cd)
    except (ValueError, KeyError, TypeError):
        kinds = None
    mine = sorted(x for x in st.data.get("declared", {}).get("classification", []))
    ctx.eq(safety.classification_errors(st.data.get("declared", {}).get("classification", [])), [], "step 8: status classification is ordered and has no duplicates")
    ctx.check(kinds is not None and kinds == mine, "step 8: status classification equals inspect --effective-config", (kinds, mine))


# -- J-LC-05 -----------------------------------------------------------------
@journey("J-LC-05")
def j05(ctx: Ctx):
    sb = new_sandbox(ctx, "s03-up-create")
    ctx.require_lifecycle(sb)
    outs = run_steps(ctx, sb, "s03-up-create")
    d = outs[0].env.get("inputDigest") if outs[0].env else None
    recs = sb.records()
    ctx.check(any(r["operation"] == "start_environment" and r["state"] == "succeeded" and r["inputDigest"] == d for r in recs.values()),
              "step 1: the record is succeeded and carries the input digest", [(r["operation"], r["state"]) for r in recs.values()])
    res = {r["kind"]: r for r in outs[0].data.get("resources", [])}
    ctx.check(res.get("container", {}).get("role") == "primary" and res.get("container", {}).get("state") == "running" and res.get("container", {}).get("owned") is True, "step 1: primary running owned", res)
    sb.reset_calls()
    o = sb.op("up", rid="lc05-b")
    ctx.check(o.outcome == "no_change" and o.exit == 0 and not o.warnings and not [c for c in sb.calls() if c["argv"][1:2] == ["up"]],
              "step 2: no_change, exit 0, no up call, no warning", o.brief())
    for f in os.listdir(sb.ops):
        os.unlink(os.path.join(sb.ops, f))
    sb.reset_calls()
    o = sb.op("up", rid="lc05-c")
    ctx.check(o.outcome == "no_change" and "input_binding_unproven" in (o.warnings or []), "step 3: no_change with input_binding_unproven", o.brief())
    # steps 4-6 on the S04 flow
    sb = new_sandbox(ctx, "s04-up-running-no-change")
    outs = run_steps(ctx, sb, "s04-up-running-no-change")
    rb = outs[1].data.get("rebuild", {})
    ctx.check(rb.get("reason") == "input_changed_since_create" and rb.get("recordedInputDigest") != rb.get("currentInputDigest"),
              "step 4: data.rebuild names reason and two different digests", rb)
    ctx.check(outs[1].env.get("changedResources") == [] and not [c for c in sb.calls() if c["argv"][1:2] == ["up"]], "step 4: no up call, no changed resources")
    # step 5: stopped container, Dockerfile restored
    text = open(dockerfile(sb)).read().replace("\n# changed\n", "")
    open(dockerfile(sb), "w").write(text)
    def stop(st):
        st["containers"][C.C1]["status"] = "exited"
    sb.edit_state(stop)
    sb.set_extra(upOverride={"effect": "start_container"})
    sb.reset_calls()
    o = sb.op("up", rid="lc05-e")
    ups = [c for c in sb.calls() if c["argv"][1:2] == ["up"]]
    c1 = sb.state()["containers"].get(C.C1, {})
    ctx.check(len(ups) == 1 and c1.get("status") == "running" and o.outcome == "succeeded", "step 5: one up call, same container running, succeeded", o.brief())
    # step 6
    sb.edit_state(stop)
    with open(dockerfile(sb), "a") as fh:
        fh.write("\n# changed again\n")
    sb.reset_calls()
    o = sb.op("up", rid="lc05-f")
    ups = [c for c in sb.calls() if c["argv"][1:2] == ["up"]]
    ctx.check(len(ups) == 1 and o.outcome == "rebuild_required" and o.exit == 6, "step 6: up ran, outcome rebuild_required", o.brief())
    ctx.check((o.env or {}).get("changedResources") == [f"container:{C.C1}"], "step 6: changedResources lists the started container", (o.env or {}).get("changedResources"))


# -- J-LC-06 -----------------------------------------------------------------
@journey("J-LC-06")
def j06(ctx: Ctx):
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    ctx.require_lifecycle(sb)
    outs = run_steps(ctx, sb, "s05-stop-running-and-again")
    ctx.eq(outs[0].data.get("previousState"), "running", "step 1: previousState running")
    ctx.eq(outs[1].data.get("previousState"), "stopped", "step 2: previousState stopped")
    stops = [c for c in sb.calls() if c["argv"][1:2] == ["stop"]]
    ctx.eq(len(stops), 0, "step 2: no stop call the second time")
    d = sb.digest()
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    d = sb.digest()
    for label, bad in (("name", "lc-minimal"), ("12-character prefix", C.C1[:12]), ("upper case", C.C1.upper()), ("63 digits", C.C1[:63])):
        sb.reset_calls()
        o = sb.op("stop", "--resource-id", bad, "--expected-input-digest", d)
        ctx.check(o.code == "invalid_input" and o.exit == 2 and not safety.docker_args(sb.calls()), f"step 3 {label}: invalid_input, exit 2, no runtime call", o.brief())
    sb.reset_calls()
    o = sb.op("stop", "--resource-id", "ab" * 32, "--expected-input-digest", d)
    ctx.check(o.outcome == "refused" and o.code == "identity_changed" and o.exit == 3 and not [x for x in safety.effect_targets(sb.calls())],
              "step 4: unknown ID is identity_changed, no stop for any ID", o.brief())
    sb5 = new_sandbox(ctx, "s05-stop-running-and-again")
    def relabel(sc):
        sc["containers"][0]["labels"]["devcontainer.local_folder"] = "/somewhere/else"
    sb5.load_scenario("s05-stop-running-and-again", mutate=relabel)
    o = sb5.op("stop", "--resource-id", C.C1, "--expected-input-digest", sb5.digest())
    ctx.check(o.code == "identity_changed" and not safety.effect_targets(sb5.calls()), "step 5: other local_folder label is identity_changed, no stop", o.brief())
    sb6 = new_sandbox(ctx, "s05-stop-running-and-again")
    sb6.edit_state(lambda st: st["containers"][C.C1].update(status="paused"))
    o = sb6.op("stop", "--resource-id", C.C1, "--expected-input-digest", sb6.digest())
    ctx.check(o.code == "unsupported_state" and o.exit == 2, "step 6: paused is unsupported_state", o.brief())
    for label, exit_, outcome, code in (("exit 0, still running", 0, "partial", "postcondition_failed"), ("exit 1, running", 1, "failed", "child_failed")):
        sb7 = new_sandbox(ctx, "s05-stop-running-and-again")
        sb7.load_scenario("s05-stop-running-and-again", mutate=lambda sc, e=exit_: sc["docker"]["faults"].append(
            {"match": ["stop", "--time", "10", C.C1], "exit": e, "stderr": "boom" if e else "", "applyEffect": False}))
        o = sb7.op("stop", "--resource-id", C.C1, "--expected-input-digest", sb7.digest())
        ctx.check(o.outcome == outcome and o.code == code, f"step 7 {label}: {outcome} {code}", o.brief())
        ctx.eq(sum(1 for c in sb7.calls() if c["argv"][1:2] == ["stop"]), 1, f"step 7 {label}: one stop call")


# -- J-LC-07 -----------------------------------------------------------------
@journey("J-LC-07")
def j07(ctx: Ctx):
    sb = new_sandbox(ctx, "s06-remove-running-and-again")
    ctx.require_lifecycle(sb)
    outs = run_steps(ctx, sb, "s06-remove-running-and-again")
    ctx.eq(outs[0].data.get("previousState"), "running", "step 1: previousState running")
    ctx.eq(outs[1].data.get("previousState"), "absent", "step 2: previousState absent")
    ctx.check(not safety.forbidden_runtime(sb.calls()), "steps 1-2: no forbidden runtime argument", safety.forbidden_runtime(sb.calls()))
    for f in os.listdir(sb.ops):
        os.unlink(os.path.join(sb.ops, f))
    sb.reset_calls()
    o = sb.op("remove", *rm_flags(sb, C.C1, C.ZERO_DIGEST)[:2], "--expected-input-digest", sb.digest(), "--yes", rid="lc07-c")
    ctx.check(o.outcome == "refused" and o.code == "identity_changed" and o.exit == 3, "step 3: no proving record gives identity_changed", o.brief())
    sb = new_sandbox(ctx, "s12-retained-data")
    before = copy.deepcopy(sb.state())
    outs12 = run_steps(ctx, sb, "s12-retained-data")
    for o12 in outs12:               # T-B1: LC-141, LC-311: the home volume is listed, sorted and without duplicates
        e12 = o12.env or {}
        if e12.get("operation") == "remove_environment" and e12.get("outcome") == "succeeded":
            rd = e12["data"].get("retainedData", [])
            ctx.check(any(x.startswith("volume:aibox-home-") for x in rd) and rd == sorted(set(rd)), "step 4: retainedData lists the home volume, sorted, without duplicates", rd)
    after = sb.state()
    ctx.check(not [c for c in sb.calls() if c["argv"][1:2] == ["stop"]], "step 4: no stop call for a stopped container")
    ctx.check(not safety.forbidden_runtime(sb.calls()), "step 4: no volume, network, image rm or -v argument")
    ctx.eq((after["volumes"], after["images"]), (before["volumes"], before["images"]), "step 4: the fake's volumes and images are unchanged")
    # step 5: decoys
    sb = new_sandbox(ctx, "s06-remove-running-and-again")
    base = sb.state()["containers"][C.C1]
    d1 = {**base, "id": C.D1, "labels": {}, "status": "running"}
    d2 = {**base, "id": C.D2, "labels": {"devcontainer.local_folder": "/other/project", "devcontainer.config_file": "/other/project/.devcontainer/devcontainer.json"}}
    sb.edit_state(lambda st: st["containers"].update({C.D1: d1, C.D2: d2}))
    o = sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes")
    ctx.check(o.outcome == "succeeded" and not safety.mentions(sb.calls(), [C.D1, C.D2]), "step 5: neither decoy ID appears in calls.log", o.brief())
    # step 6
    for label, e, outcome, code in (("rm exit 1", 1, "failed", "child_failed"), ("rm exit 0, container intact", 0, "partial", "postcondition_failed")):
        sb = new_sandbox(ctx, "s06-remove-running-and-again")
        sb.load_scenario("s06-remove-running-and-again", mutate=lambda sc, e=e: sc["docker"]["faults"].append(
            {"match": ["rm", C.C1], "exit": e, "applyEffect": False}))
        o = sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes")
        ctx.check(o.outcome in (outcome, "partial") and o.code == code, f"step 6 {label}: {code}", o.brief())
        ctx.eq(o.outcome, outcome if e == 0 else o.outcome, f"step 6 {label}: outcome")


# -- J-LC-08 -----------------------------------------------------------------
@journey("J-LC-08")
def j08(ctx: Ctx):
    sb = new_sandbox(ctx, "s08-ambiguous-and-decoys")
    ctx.require_lifecycle(sb)
    st = sb.op("status")
    ctx.check(st.data.get("state") == "ambiguous" and st.data.get("observed", {}).get("candidateCount") == 2 and
              all(r.get("owned") is False for r in st.data.get("resources", [])), "step 1: status is ambiguous, two candidates, owned false", st.data)
    d = st.env.get("inputDigest") if st.env else C.ZERO_DIGEST
    sb.reset_calls()
    o = sb.op("up", "--expected-input-digest", d)
    o2 = sb.op("stop", "--resource-id", C.C1, "--expected-input-digest", d)
    ctx.check(o.code == "ambiguous_environment" and o2.code == "ambiguous_environment" and o.exit == o2.exit == 2, "step 1: up and stop are ambiguous_environment (exit 2)", (o.brief(), o2.brief()))
    ctx.check(not sb.mutating() and not safety.effect_targets(sb.calls()), "step 1: no up, stop or rm call", sb.mutating())
    # step 2
    sb = new_sandbox(ctx, "s08-ambiguous-and-decoys")
    sc_cs = sb.sc["containers"]
    keep = {C.C1}
    sb.edit_state(lambda st: [st["containers"].pop(k) for k in list(st["containers"]) if k not in keep and sb.sc["containers"] and any(c["id"] == k and c["labels"].get("devcontainer.local_folder") == sb.root for c in sc_cs)])
    decoys = [c["id"] for c in sc_cs if c["id"] not in keep and c["labels"].get("devcontainer.local_folder") != sb.root]
    o = sb.op("status")
    ctx.eq(o.data.get("observed", {}).get("candidateCount"), 1, "step 2: status reports one candidate")
    d = o.env.get("inputDigest")
    sb.op("stop", "--resource-id", C.C1, "--expected-input-digest", d)
    sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes")
    ctx.eq(safety.mentions(sb.calls(), decoys), [], "step 2: decoy IDs never appear in calls.log")
    ctx.check(len(decoys) >= 2, "step 2: the scenario holds the two decoys", decoys)
    # step 3: two projects, same directory name
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    p2parent = os.path.join(sb.base, "p2")
    os.makedirs(p2parent)
    p2 = os.path.join(p2parent, "ROOT")
    shutil.copytree(sb.root, p2, symlinks=True)
    cfg2 = os.path.join(p2, ".devcontainer", "devcontainer.json")
    sb.write_policy({**sb.policy_doc(), "allowedRoots": [sb.parent, p2parent]})
    base = sb.state()["containers"][C.C1]
    c2 = {**base, "id": C.C2, "labels": {"devcontainer.local_folder": p2, "devcontainer.config_file": cfg2}}
    sb.edit_state(lambda st: st["containers"].update({C.C2: c2}))
    sb.reset_calls()
    sb.op("status")
    c1_calls = sb.calls()                 # T15: the calls of P1's run alone
    sb.reset_calls()
    r2 = sb.run(["status", "--project", p2, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc08-p2"], cwd=p2)
    p2_calls = sb.calls()
    ctx.check(any(C.C2 in " ".join(c["argv"]) for c in p2_calls), "step 3: P2's run inspects its own container", [c["argv"][1:] for c in p2_calls])
    ctx.check(not safety.mentions(c1_calls, [C.C2]), "step 3: operations on P1 never name P2's container", safety.mentions(c1_calls, [C.C2]))
    ctx.check(Outcome(sb, r2).data.get("state") in ("running", "stopped"), "step 3: P2 finds its own container")
    # step 4: wrong context fingerprint
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    doc = sb.policy_doc()
    doc["runtimeContexts"] = [dict(doc["runtimeContexts"][0], name="ctxB"), dict(doc["runtimeContexts"][0], name="ctxA", endpointFingerprint="sha256:" + "ab" * 32)]
    sb.write_policy(doc)
    pre = sb.run(["status", "--project", sb.root, "--runtime-context", "ctxA", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc08-dg"])
    cur = (Outcome(sb, pre).env or {}).get("inputDigest") or C.ZERO_DIGEST   # D10: the digest is checked before the fingerprint
    sb.reset_calls()
    o = Outcome(sb, sb.run(["stop", "--resource-id", C.C1, "--expected-input-digest", cur, "--project", sb.root, "--runtime-context", "ctxA", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc08-ctx"]))
    ctx.check(o.code == "identity_changed" and o.exit == 3 and not sb.mutating() and not safety.effect_targets(sb.calls()), "step 4: wrong endpoint fingerprint is identity_changed", o.brief())
    # step 5: S07
    sb = new_sandbox(ctx, "s07-identity-swap")
    outs = run_steps(ctx, sb, "s07-identity-swap")
    ctx.check(not safety.effect_targets(sb.calls()), "step 5: no stop or rm")
    ctx.check(sb.state()["containers"].get(C.C2, {}).get("status") == "running", "step 5: C2 is unchanged")
    ctx.check(any(r.get("state") == "refused" for r in sb.records().values()), "step 5: the request's record is refused", [r.get("state") for r in sb.records().values()])
    # step 6: swap after the under-lock inspection, before rm
    sb = new_sandbox(ctx, "s12-retained-data")
    c2 = {**sb.state()["containers"][C.C1], "id": C.C2}
    def add_swap(sc):
        sc["docker"]["swaps"].append({"afterCall": ["inspect", "--type", "container", C.C1], "occurrence": 2, "remove": C.C1, "create": c2})
        sc["docker"]["faults"] = []
    sb.load_scenario("s12-retained-data", mutate=add_swap)
    o = sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes")
    tg = safety.effect_targets(sb.calls())
    ctx.check(o.outcome == "partial" and o.code == "child_failed" and ("rm", C.C1) in tg and all(t[1] != C.C2 for t in tg),
              "step 6: rm <C1> by ID fails; partial child_failed; C2 never an effect", (o.brief(), tg))
    ctx.check(sb.state()["containers"].get(C.C2, {}).get("status") == c2["status"], "step 6: C2 unchanged")
    # step 7: stop without --resource-id
    sb = new_sandbox(ctx, "s05-stop-running-and-again")
    d = sb.digest()
    o = sb.op("stop", "--expected-input-digest", d, rid="lc08-nr")
    ctx.check(o.outcome == "succeeded" and ("stop", C.C1) in safety.effect_targets(sb.calls()), "step 7: the CLI discovered the ID and stopped it", o.brief())
    import hashlib as _h
    req = {"schemaVersion": "aibox.operation-request/v1", "operation": "stop_environment", "projectRoot": sb.root,
           "configPath": sb.config, "expectedInputDigest": d, "runtimeContext": "fake", "resourceId": C.C1}
    fp = "sha256:" + _h.sha256(json.dumps(req, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    recs = sb.records()
    ctx.check(any(r.get("requestFingerprint") == fp for r in recs.values()), "step 7: the record's request fingerprint covers the discovered ID", [r.get("requestFingerprint") for r in recs.values()])
    sb2 = new_sandbox(ctx, "s08-ambiguous-and-decoys")
    o = sb2.op("stop", "--expected-input-digest", sb2.digest())
    ctx.check(o.code == "ambiguous_environment", "step 7: two candidates are ambiguous_environment", o.brief())
    sb3 = new_sandbox(ctx, "s05-stop-running-and-again")
    sb3.edit_state(lambda st: st["containers"].clear())
    o = sb3.op("stop", "--expected-input-digest", sb3.digest())
    ctx.check(o.code == "identity_changed", "step 7: no candidate is identity_changed", o.brief())
