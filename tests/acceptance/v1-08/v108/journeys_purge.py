"""J-LC-27 to J-LC-29: purge of the home volume and Compose environments."""

from __future__ import annotations

import json
import os
import re
import shutil

from . import contract as C
from . import inputset
from . import safety
from .framework import Ctx, journey
from .mcp import is_rejected
from .sandbox import Outcome, parse_events
from .scenarios import new_sandbox, run_steps, seed_start_record
from .tools import call, mcp_args, mcp_session, run_tty

OTHER_VOL = "aibox-home-" + "1" * 52


def purge_flags(sb, d, name=None, yes=True):
    return ["--resource-id", C.C1, "--expected-input-digest", d, "--purge-home", "--home-volume", name or sb.home_volume] + (["--yes"] if yes else [])


def purge_sandbox(ctx, sid="s16-purge-refusals", *, prior=True, mutate=None, drop_d1=True):
    sb = new_sandbox(ctx, sid)
    def mut(sc):
        if drop_d1 and sid == "s16-purge-refusals":
            sc["containers"] = [c for c in sc["containers"] if c["id"] != C.D1]
        if mutate:
            mutate(sc, sb)
    sb.load_scenario(sid, mutate=mut)
    d = sb.digest()
    if prior:
        seed_start_record(sb, d, retained=[f"volume:{sb.home_volume}"])
    return sb, d


# -- partial-matrix rows that need the purge and Compose scenarios -------------
def matrix_rows(ctx):
    out = []
    def row(rid, sb, d, cmd_extra, fn=None):
        o = sb.op("remove", *cmd_extra, rid=f"lc16-{rid}"[:60])
        out.append((rid, o.outcome, o.code, o))
    sb, d = purge_sandbox(ctx, mutate=lambda sc, sb: sc["docker"]["swaps"].append(
        {"afterCall": ["rm", C.C1], "remove": "00" * 32, "create": {**sc["containers"][0], "id": C.C3, "status": "exited"}}))
    row("purge-volume-appears-after-removal", sb, d, purge_flags(sb, d))
    for rid, f in (("purge-rm-exit1", {"exit": 1}), ("purge-rm-exit0-present", {"exit": 0})):
        sb, d = purge_sandbox(ctx, "s15-purge-home", mutate=lambda sc, sb, f=f: sc["docker"]["faults"].append({"match": ["volume", "rm"], "applyEffect": False, "stderr": "boom", **f}))
        row(rid, sb, d, purge_flags(sb, d))
    sb = new_sandbox(ctx, "s17-compose-two-services")
    sb.load_scenario("s17-compose-two-services", mutate=lambda sc: sc["docker"]["faults"].append({"match": ["rm", C.C2], "exit": 1, "stderr": "boom"}))
    row("compose-sidecar-rm-fails", sb, sb.digest(), ["--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes"])
    return [(r, o, c) for r, o, c, _ in out], out


REFUSED_ALWAYS = ("compose-sensitive", "compose-privileged", "compose-host-network", "compose-devices", "compose-host-hook")


def override_expected(e):
    """Coordinator decision: requirement text wins over frozen goldens (see READINGS.md)."""
    e = json.loads(json.dumps(e))
    if e["name"] == "compose":
        e["status"]["classification"] = sorted(set(e["status"]["classification"]) | {"db/container_env:sensitive"})
        e["build"] = {"flags": [], "outcome": "refused", "code": "not_authorized", "exit": 3, "childCalls": False}
        e["buildApproved"] = {"flags": ["--yes", "--expected-input-digest <D>"], "outcome": "succeeded", "code": None, "exit": 0, "childCalls": True}
    if e["name"] == "compose-merge-key":
        e["status"]["classification"] = []
    if e["name"] == "compose-workspace-bind":
        e["status"]["classification"] = []
        e["build"] = {"flags": [], "outcome": "refused", "code": "unsupported_definition", "exit": 4, "childCalls": False}
        e.pop("buildApproved", None)
    if e["name"] == "compose-parent-bind":
        e["status"]["classification"] = []
        e["build"] = {"flags": [], "outcome": "refused", "code": "unsupported_definition", "exit": 4, "childCalls": False}
        e.pop("buildApproved", None)
    return e


@journey("J-LC-27")
def j27(ctx: Ctx):
    sb = new_sandbox(ctx, "s15-purge-home")
    ctx.require_lifecycle(sb)
    outs = run_steps(ctx, sb, "s15-purge-home")
    mut = [c["argv"][1:] for c in sb.calls()]
    ctx.check(not safety.forbidden_runtime(sb.calls(), allowed_volume=sb.home_volume), "step 1: no option on a volume call; volume rm only of the computed name")
    ctx.check(not safety.acted_outside(sb.calls(), {C.C1}, {sb.home_volume}), "step 1: effects only on C1 and the computed home volume")
    pr = (outs[0].env or {}).get("data", {})
    ctx.check(f"volume:{sb.home_volume}" not in pr.get("retainedData", []) and pr.get("purged") == [f"volume:{sb.home_volume}"],
              "step 1: the purged volume is in data.purged and not in retainedData (LC-141, LC-311)", pr)
    rec = [r for r in sb.records().values() if r["operation"] == "remove_environment" and r["state"] == "succeeded"]
    ctx.check(any(any(e["action"] == "purge" for e in r["completedEffects"]) for r in rec), "step 1: the record holds the effect action purge")
    ctx.check(set((outs[0].env or {}).get("changedResources", [])) == {f"container:{C.C1}", f"volume:{sb.home_volume}"}, "step 1: changedResources holds the container and the volume")
    # step 3: usage
    sb, d = purge_sandbox(ctx, "s15-purge-home")
    base = ["--resource-id", C.C1, "--expected-input-digest", d, "--yes"]
    for label, cmd, extra in (("no --home-volume", "remove", base + ["--purge-home"]),
                              ("--home-volume without --purge-home", "remove", base + ["--home-volume", sb.home_volume]),
                              ("--purge-home on stop", "stop", ["--resource-id", C.C1, "--expected-input-digest", d, "--purge-home", "--home-volume", sb.home_volume]),
                              ("--purge-home on rebuild", "rebuild", base + ["--purge-home", "--home-volume", sb.home_volume]),
                              ("--purge-home on up", "up", ["--purge-home"]), ("--purge-home on build", "build", ["--purge-home"]),
                              ("bad name", "remove", base + ["--purge-home", "--home-volume", "not-a-home"])):
        sb.reset_calls()
        r = sb.run(sb.cmd(cmd, *extra))
        ctx.check(r.exit == 2 and ("usage_error" in r.out + r.err or "invalid_input" in r.out + r.err) and not safety.docker_args(sb.calls()), f"step 3 {label}: usage_error or invalid_input before any call", (r.exit, r.err[:160]))
    # step 4
    sb, d = purge_sandbox(ctx, "s15-purge-home")
    argv = [sb.aibox] + sb.cmd("remove", *purge_flags(sb, d, yes=False), rid="lc27-t1")
    r = run_tty(argv, sb.env(), sb.root, inputs=[(":", C.C1[:12])], timeout=20)
    ctx.check(sb.home_volume in r.err and Outcome(sb, r).code == "not_authorized", "step 4: the summary names the volume; the ID prefix gives not_authorized", r.err[:200])
    argv = [sb.aibox] + sb.cmd("remove", *purge_flags(sb, d, yes=False), rid="lc27-t2")
    r = run_tty(argv, sb.env(), sb.root, inputs=[(":", sb.home_volume)], timeout=20)
    ctx.check(Outcome(sb, r).outcome == "succeeded", "step 4: typing the volume name succeeds", Outcome(sb, r).brief())
    # step 5: proof failures
    def sidecar(sc, sb):
        base = sc["containers"][0]
        sc["containers"].append({**base, "id": C.D2, "labels": {}, "mounts": [{"Type": "volume", "Name": OTHER_VOL, "Source": "/x", "Destination": "/data"}]})
        sc.setdefault("volumes", []).append({"name": OTHER_VOL, "driver": "local", "options": {}, "labels": {}})
    variants = {
        "name-differs": dict(name=OTHER_VOL, mutate=lambda sc, sb: sc.setdefault("volumes", []).append({"name": OTHER_VOL, "driver": "local", "options": {}, "labels": {}})),
        "labelled-volume": dict(mutate=lambda sc, sb: sc["volumes"][0].update(labels={"x": "y"})),
        "volume-options": dict(mutate=lambda sc, sb: sc["volumes"][0].update(options={"type": "none", "o": "bind"})),
        "no-creator-record": dict(prior=False),
        "sidecar-volume": dict(name=OTHER_VOL, mutate=sidecar),
        "shared-by-stopped-container": dict(drop_d1=False),
        "ps-omits-primary": dict(mutate=lambda sc, sb: sc["docker"]["faults"].append({"match": ["ps", "-a", "--no-trunc", "--filter", f"volume={sb.home_volume}"], "exit": 0, "stdout": "", "applyEffect": False})),
    }
    for name, v in variants.items():
        sb, d = purge_sandbox(ctx, prior=v.get("prior", True), mutate=v.get("mutate"), drop_d1=v.get("drop_d1", True))
        sb.reset_calls()
        o = sb.op("remove", *purge_flags(sb, d, v.get("name")), rid=f"lc27-{name}"[:60])
        ctx.check(o.outcome == "refused" and o.code == "volume_not_proven" and o.exit == 3, f"step 5 {name}: volume_not_proven, exit 3", o.brief())
        ctx.check(not safety.effect_targets(sb.calls()) and C.C1 in sb.state()["containers"], f"step 5 {name}: no rm, no volume rm, the container is still present")
    # step 5 (f): hard-coded source and (g) another environment's record
    sb, d = purge_sandbox(ctx)
    cfg = open(sb.config).read() if os.path.exists(sb.config) else ""
    doc = {"name": "lc", "build": {"dockerfile": "Dockerfile"}, "mounts": ["source=aibox-home-shared,target=/home/aibox,type=volume"]}
    open(sb.config, "w").write(json.dumps(doc))
    d2 = sb.digest()
    o = sb.op("remove", *purge_flags(sb, d2), rid="lc27-hard")
    ctx.check(o.code == "volume_not_proven" and not safety.effect_targets(sb.calls()), "step 5: a hard-coded home source is volume_not_proven", o.brief())
    sb, d = purge_sandbox(ctx)
    ret = seed_start_record(sb, d, retained=[f"volume:{sb.home_volume}"], rid="other-env-3")
    ret["projectRoot"], ret["configPath"] = "/somewhere/else", "/somewhere/else/.devcontainer/devcontainer.json"
    ret["result"]["target"]["workspaceRoot"] = "/somewhere/else"
    sb.seed_record(ret)
    sb.reset_calls()
    o = sb.op("remove", *purge_flags(sb, d), rid="lc27-g")
    ctx.check(o.code == "volume_not_proven" and not safety.effect_targets(sb.calls()), "step 5: a record of another environment listing the volume refuses", o.brief())
    # step 6
    sb, d = purge_sandbox(ctx, mutate=lambda sc, sb: sc["docker"]["swaps"].append(
        {"afterCall": ["rm", C.C1], "occurrence": 1, "remove": "00" * 32, "create": {**sc["containers"][0], "id": C.C3, "status": "exited"}}), drop_d1=True)
    o = sb.op("remove", *purge_flags(sb, d), rid="lc27-6")
    ctx.check(o.outcome == "partial" and o.code == "postcondition_failed" and not [t for t in safety.effect_targets(sb.calls()) if t[0] == "volume rm"] and
              [e["action"] for e in (o.env or {}).get("completedEffects", [])] == ["remove"] and sb.home_volume in sb.state().get("volumes", {}),
              "step 6: a new reference after rm gives partial postcondition_failed, no volume rm, and the volume is still present", o.brief())
    # step 7
    for f, code in (({"exit": 1}, "child_failed"), ({"exit": 0}, "postcondition_failed")):
        sb, d = purge_sandbox(ctx, "s15-purge-home", mutate=lambda sc, sb, f=f: sc["docker"]["faults"].append({"match": ["volume", "rm"], "applyEffect": False, "stderr": "boom", **f}))
        o = sb.op("remove", *purge_flags(sb, d), rid="lc27-7")
        n = [t for t in safety.effect_targets(sb.calls()) if t[0] == "volume rm"]
        ctx.check(o.outcome == "partial" and o.code == code and len(n) == 1, f"step 7: volume rm {f}: partial {code}, one call", (o.brief(), n))
    # step 8, 9
    sb, d = purge_sandbox(ctx, "s15-purge-home")
    sb.edit_state(lambda st: st["containers"].clear())
    old = seed_start_record(sb, d, retained=[f"volume:{OTHER_VOL}"], rid="older")
    o = sb.op("remove", *purge_flags(sb, d, OTHER_VOL), rid="lc27-8")
    ctx.check(o.code == "volume_not_proven" and not [t for t in safety.effect_targets(sb.calls()) if t[0] == "volume rm"], "step 8: another computed name is volume_not_proven with no container", o.brief())
    for bad in ("f" * 64, "/var/lib/docker"):
        sb.reset_calls()
        o = sb.op("remove", *purge_flags(sb, d, bad), rid="lc27-9")
        ctx.check(o.code == "invalid_input" and o.outcome == "failed" and o.exit == 2 and not safety.docker_args(sb.calls()), f"step 9: {bad[:12]} is invalid_input before any call", o.brief())
    # step 10: MCP grants
    sb, d = purge_sandbox(ctx, "s15-purge-home")
    args = mcp_args(sb, "lc27-m", d, resourceId=C.C1, acknowledgeDisruption=True, purgeHome=True, homeVolume=sb.home_volume)
    grants = {"a": {"id": "ga", "operation": "remove_environment", "inputDigest": d, "resourceId": C.C1},
              "b": {"id": "gb", "operation": "remove_environment", "inputDigest": d, "resourceId": C.C1, "allowPurgeHome": True, "homeVolume": OTHER_VOL},
              "c": {"id": "gc", "operation": "remove_environment", "inputDigest": d, "resourceId": C.C1, "allowPurgeHome": True, "homeVolume": sb.home_volume}}
    for k in ("a", "b"):
        sb.write_policy(sb.grants_doc(grants[k]))
        s = mcp_session(sb)
        resp, env = call(s, "remove_environment", {**args, "requestId": f"lc27-m{k}"})
        s.close()
        ctx.check(env and env["error"]["code"] == "not_authorized" and not sb.mutating(), f"step 10 ({k}): not_authorized, no call", env)
    sb.write_policy(sb.grants_doc(grants["c"]))
    s = mcp_session(sb)
    resp, env2 = call(s, "remove_environment", {**mcp_args(sb, "lc27-mp", d, resourceId=C.C1, acknowledgeDisruption=True), })
    resp, env = call(s, "remove_environment", {**args, "requestId": "lc27-mc"})
    cres = s.close()
    ctx.check(env2 and env2["error"]["code"] == "not_authorized", "step 10: a plain remove with the purge grant is not_authorized", env2)
    ctx.check(env and env["outcome"] == "succeeded", "step 10 (c): the matching purge grant succeeds", env)
    auth = [e for e in parse_events(cres.err) if e.get("event") == "operation.authorized" and (e.get("fields") or {}).get("grantId") == "gc"]
    ctx.check(auth and auth[0]["fields"].get("via") == "policy_grant", "step 10 (c): authorized via policy_grant with the grant ID gc", auth)
    # step 11: crash after the write-ahead of the purge
    from .journeys_ops import crash_for
    from .tools import HeldLock
    sb, d = purge_sandbox(ctx, "s15-purge-home")
    sb.set_extra(crash=crash_for(sb, "after_purge_writeahead", sb.home_volume))
    sb.run(sb.cmd("remove", *purge_flags(sb, d), rid="lc27-k"))
    sb.set_extra(crash=None)
    o = Outcome(sb, sb.run(["operation", "status", "lc27-k", "--project", sb.root, "--runtime-context", "fake", "--policy", sb.policy_path, "--format", "json", "--log-format", "jsonl", "--request-id", "lc27-os"]))
    ctx.check(o.data.get("stale") is True and any(e["resource"] == f"volume:{sb.home_volume}" for e in o.data.get("unknownEffects", [])) and
              any(x.get("observed") in ("present", "absent") for x in o.data.get("observed", [])), "step 11: stale, the volume unknown, observed present or absent", o.data)
    sb.reset_calls()
    o = sb.op("remove", *purge_flags(sb, d), rid="lc27-k2")
    ctx.check(o.outcome in ("succeeded", "no_change") and "interrupted_operation_reconciled" in (o.warnings or []), "step 11: the new request reconciles and completes the purge", o.brief())


@journey("J-LC-28")
def j28(ctx: Ctx):
    sid = "s17-compose-two-services"
    sb = new_sandbox(ctx, sid)
    ctx.require_lifecycle(sb)
    outs = run_steps(ctx, sb, sid)
    st = outs[0].data
    ro = (outs[2].env or {}).get("data", {}).get("retainedData", [])
    ctx.eq(ro, ["image:" + C.IMAGE_ID, "network:lcproj_default", "volume:lcproj_aibox-home-lc", "volume:lcproj_dbdata"],
           "step 4: retainedData is exactly the union of the removed members' image, network and volumes (LC-344, D13)")
    comp = st.get("compose", {})
    ctx.check(comp.get("project") == "lcproj" and (comp.get("primaryService") == "app" or comp.get("service") == "app"), "step 1: data.compose holds project lcproj and service app", comp)
    ctx.check(st.get("declared", {}).get("composeBased") is True, "step 1: composeBased true")
    ctx.check(not safety.compose_down_used(sb.calls()) and not os.path.exists(sb.compose_log), "steps 3-4: no compose call")
    calls_all = []
    def variant(name, mutate=None, setup=None, cmd="stop", extra=None, rid="lc28"):
        s = new_sandbox(ctx, sid)
        if mutate:
            s.load_scenario(sid, mutate=mutate)
        if setup:
            s.edit_state(setup)
        d = s.digest()
        flags = extra(s, d) if extra else ["--resource-id", C.C1, "--expected-input-digest", d] + (["--yes"] if cmd == "remove" else [])
        s.reset_calls()
        o = s.op(cmd, *flags, rid=f"{rid}-{name}"[:60])
        calls_all.extend(s.calls())
        return o, s
    def up_starts(sc):                  # T22: S17b, `up` starts the stopped members and reports C1
        sc["devcontainer"]["up"].update(effect="start_container", stdout=json.dumps({"outcome": "success", "containerId": C.C1}))
        sc["extra"]["alsoStart"] = [C.C2]
    o, s = variant("stopped-start", mutate=up_starts, setup=lambda st: [st["containers"][i].update(status="exited") for i in (C.C1, C.C2)], cmd="up", extra=lambda s, d: ["--yes", "--expected-input-digest", d])
    ups = [c["argv"] for c in s.calls() if c["argv"][1:2] == ["up"]]
    ctx.check(o.outcome == "succeeded" and len(ups) == 1 and "--docker-compose-path" in ups[0] and not safety.compose_down_used(s.calls()), "stopped start: one up with --docker-compose-path, no compose call", o.brief())
    o, s = variant("primary-stop-fails", mutate=lambda sc: sc["docker"]["faults"].append({"match": ["stop", "--time", "10", C.C1], "exit": 1, "stderr": "boom"}))
    ctx.check(o.outcome == "failed" and o.code == "child_failed" and C.C2 not in " ".join(" ".join(c["argv"]) for c in s.calls() if c["argv"][1:2] == ["stop"]), "step 5: failed child_failed, no call for db", o.brief())
    o, s = variant("sidecar-rm-fails", mutate=lambda sc: sc["docker"]["faults"].append({"match": ["rm", C.C2], "exit": 1, "stderr": "boom"}), cmd="remove")
    got = [f"{e['resource'].split(':')[1][:4]} {e['action']}" for e in (o.env or {}).get("completedEffects", [])]
    ctx.check(o.outcome == "partial" and o.code == "child_failed" and got == ["c1c1 stop", "c2c2 stop", "c1c1 remove"] and not (o.env or {}).get("unknownEffects"), "step 6: partial with the three confirmed effects", (o.brief(), got))
    o, s = variant("purge", cmd="remove", extra=lambda s, d: ["--resource-id", C.C1, "--expected-input-digest", d, "--purge-home", "--home-volume", s.home_volume, "--yes"])
    ctx.check(o.code == "purge_not_supported" and o.exit == 4 and not safety.effect_targets(s.calls()), "step 10: purge_not_supported (exit 4), no container removed", o.brief())
    o, s = variant("member-gone", mutate=lambda sc: sc["docker"]["swaps"].append({"afterCall": ["inspect", "--type", "container", C.C2], "remove": C.C2, "create": None}))
    ctx.check(o.code == "identity_changed" and not safety.effect_targets(s.calls()), "step 8: a member that disappears is identity_changed, no effect", o.brief())
    third = lambda sc: sc["docker"]["swaps"].append({"afterCall": ["inspect", "--type", "container", C.C2], "remove": "00" * 32,
        "create": {**sc["containers"][1], "id": C.C3, "name": "/lcproj-db-2"}})
    o, s = variant("second-db", mutate=third)       # D11: a second container of the declared service db changes the member set
    ctx.check(o.code == "identity_changed" and not safety.effect_targets(s.calls()), "step 8: a second db container appearing is identity_changed", o.brief())
    orphan = lambda sc: sc["docker"]["swaps"].append({"afterCall": ["inspect", "--type", "container", C.C2], "remove": "00" * 32,
        "create": {**sc["containers"][1], "id": C.C3, "name": "/lcproj-cache-1", "labels": {**sc["containers"][1]["labels"], "com.docker.compose.service": "cache"}}})
    o, s = variant("orphan", mutate=orphan)         # D11: an orphan between the discoveries is not identity_changed (LC-337, LC-346)
    ctx.check(o.outcome == "succeeded" and safety.member_effects_only(s.calls(), {C.C1, C.C2}) == [] and
              sorted(t for _, t in safety.effect_targets(s.calls())) == sorted([C.C1, C.C2]) and not safety.named_in_effect(s.calls(), [C.C3]),
              "step 8: an orphan appearing is not a member: succeeded, effects on exactly APP and DB, only reads name the orphan", (o.brief(), safety.effect_targets(s.calls())))
    # rebuild
    sbr = new_sandbox(ctx, sid)
    sbr.load_scenario(sid, mutate=lambda sc: sc["devcontainer"]["build"].update(exit=1))
    o = sbr.op("rebuild", "--resource-id", C.C1, "--expected-input-digest", sbr.digest(), "--yes")
    ctx.check(o.outcome == "failed" and not safety.effect_targets(sbr.calls()), "step 9: a failing preflight touches no member", o.brief())
    # S18-S22
    for sid2, cmd, code, exit_ in (("s18-compose-shared-membership", "stop", "ambiguous_environment", 2), ("s20-compose-foreign-config-file", "stop", "ambiguous_environment", 2),
                                   ("s19-compose-same-dirname", "up", "ambiguous_environment", 2), ("s21-compose-env-name", "up", "ambiguous_environment", 2),
                                   ("s22-compose-name-interpolated", "up", "unsupported_definition", 4)):
        s2 = new_sandbox(ctx, sid2)
        outs = run_steps(ctx, s2, sid2)
        ctx.check(not s2.mutating() and not safety.effect_targets(s2.calls()), f"{sid2}: no mutating call")
        calls_all.extend(s2.calls())
    s3 = new_sandbox(ctx, "s18-compose-shared-membership")
    st3 = s3.op("status")           # the contract names no field for "shared"; status is read-only and still answers (LC-339)
    ctx.check(st3.outcome == "succeeded" and not s3.mutating() and bool(st3.data.get("compose")), "step 7: status of a shared Compose environment answers with data.compose and no mutating call", st3.brief())
    ctx.check(not safety.acted_outside(calls_all, {C.C1, C.C2}, set()), "effects only on the two members of S17")
    compose_crash_retry(ctx)
    # step 14
    bad = [a for a in safety.docker_args(calls_all) if any(x in ("compose", "docker-compose", "down") for x in a) or a[:2] in (["volume", "rm"], ["network", "rm"])]
    ctx.check(not bad, "step 14: no compose, docker-compose, down, volume rm or network rm call in the whole journey", bad[:3])


def _edit(path, fn):
    with open(path) as fh:
        text = fh.read()
    with open(path, "w") as fh:
        fh.write(fn(text))


def _fix_duplicate_volumes(text: str) -> str:
    """The fixtures of compose-parent-bind and compose-workspace-bind repeat `volumes:` under `app`
    (real Compose rejects that). Merge the second list into the first: the valid copy of the same intent."""
    m = re.search(r"\n    volumes:\n((?:      - .*\n)+)(?=volumes:|$)", text)
    if not m:
        return text
    extra = m.group(1)
    text = text[:m.start()] + "\n" + text[m.end():]
    return text.replace("      - aibox-home-lc:/home/aibox\n", "      - aibox-home-lc:/home/aibox\n" + extra, 1)


def _compose_sandbox(ctx, name, project, edits=None):
    sb = ctx.sandbox(name, project=project)
    dev = os.path.join(sb.root, ".devcontainer")
    for rel, fn in (edits or {}).items():
        _edit(os.path.join(dev, rel), fn) if os.path.exists(os.path.join(dev, rel)) else open(os.path.join(dev, rel), "w").write(fn(""))
    sb.load_scenario("s01-build-success")
    ctx.require_lifecycle(sb)
    return sb


def compose_variants(ctx):
    """T-B6 and P-B1: Compose classification with valid copies generated in the sandbox."""
    for name, project, want, approval in (
            ("parent-bind", "fixtures/definitions/compose-parent-bind", {"app/bind_mount:sensitive", "app/named_volume_mount:ordinary"}, True),
            ("workspace-bind", "fixtures/definitions/compose-workspace-bind", {"app/bind_mount:ordinary", "app/named_volume_mount:ordinary"}, False)):
        sb = _compose_sandbox(ctx, "v-" + name, project, {"compose.yaml": _fix_duplicate_volumes})
        st = sb.op("status")
        got = set(st.data.get("declared", {}).get("classification", []))
        ctx.check(got == want, f"{name} (valid copy): classification", sorted(got))
        d = (st.env or {}).get("inputDigest")
        sb.reset_calls()
        o = sb.op("build", rid=f"lc29-v-{name}"[:60])
        if approval:
            ctx.check(o.outcome == "refused" and o.code == "not_authorized" and not sb.mutating(), f"{name} (valid copy): build without approval is not_authorized", o.brief())
            o = sb.op("build", "--yes", "--expected-input-digest", d or "", rid=f"lc29-v-{name}-y"[:60])
            ctx.check(o.outcome == "succeeded", f"{name} (valid copy): build with --yes and the digest succeeds", o.brief())
        else:
            ctx.check(o.outcome == "succeeded", f"{name} (valid copy): build succeeds without flags", o.brief())
    # P-B1: top-level members declared in a second Compose file
    mount_data = lambda t: t.replace("      - aibox-home-lc:/home/aibox\n", "      - aibox-home-lc:/home/aibox\n      - data:/d\n", 1)
    ctl = _compose_sandbox(ctx, "v-control", "fixtures/definitions/compose", {
        "compose.yaml": mount_data,
        "compose.local.yaml": lambda t: "volumes:\n  data: {}\n"})
    o = ctl.op("build", rid="lc29-v-ctl")
    ctx.check(o.outcome == "succeeded", "control: an ordinary named volume declared in the second file needs no approval", o.brief())
    bind_root = _compose_sandbox(ctx, "v-bindvol", "fixtures/definitions/compose", {
        "compose.yaml": mount_data,
        "compose.local.yaml": lambda t: "volumes:\n  data:\n    driver: local\n    driver_opts:\n      type: none\n      o: bind\n      device: /\n"})
    secret = _compose_sandbox(ctx, "v-secret", "fixtures/definitions/compose", {
        "compose.yaml": lambda t: t.replace("    command: sleep infinity\n", "    command: sleep infinity\n    secrets:\n      - s\n", 1),
        "compose.local.yaml": lambda t: "secrets:\n  s:\n    file: /etc/shadow\n"})
    for label, sb in (("a volume with driver_opts bind of / declared in the second file", bind_root), ("a secret file outside the root declared in the second file", secret)):
        st = sb.op("status")
        d = (st.env or {}).get("inputDigest")
        cls = st.data.get("declared", {}).get("classification", [])
        sb.reset_calls()
        o = sb.op("build", rid="lc29-v-x")
        errs = safety.approval_needed_errors(o.outcome, o.code, bool(sb.mutating()))
        ctx.check(not errs and not sb.mutating(), f"P-B1: {label} is classified sensitive or refused and needs approval", (errs, cls, o.brief()))
        ctx.check(st.outcome == "refused" or any(c.endswith(":sensitive") for c in cls), f"P-B1: {label}: the classification says sensitive (or status refuses)", cls)


def compose_crash_retry(ctx):
    """LC-348, LC-355: after a kill following `rm <APP>` the retry takes the members from the record, by ID,
    and never acts on a decoy that carries the same project and service labels."""
    sb = new_sandbox(ctx, "s17-compose-two-services")
    ctx.require_lifecycle(sb)
    d = sb.digest()
    sb.set_extra(crash={"match": ["rm", C.C1], "when": "after_effect", "occurrence": 1, "delayMs": 25})
    sb.run(sb.cmd("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc28-k"), timeout=60)
    sb.set_extra(crash=None)
    st = sb.state()["containers"]
    ctx.check(C.C1 not in st and C.C2 in st, "crash: the primary is gone and the sidecar remains", sorted(st))
    decoy = {**json.loads(json.dumps(st[C.C2])), "id": C.C3, "name": "/lcproj-db-decoy", "status": "running"}
    sb.edit_state(lambda s_: s_["containers"].update({C.C3: decoy}))
    sb.reset_calls()
    o = sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc28-retry")
    tg = safety.effect_targets(sb.calls())
    ctx.check(safety.member_effects_only(sb.calls(), {C.C2}) == [] and ("rm", C.C2) in tg and not safety.named_in_effect(sb.calls(), [C.C3]),
              "retry: only the recorded member that still exists is acted on; the decoy of the same project and service is never an effect target", (tg, o.brief()))
    ctx.check(C.C3 in sb.state()["containers"] and C.C2 not in sb.state()["containers"], "retry: the decoy remains and the recorded sidecar is removed")


@journey("J-LC-29")
def j29(ctx: Ctx):
    n = refused = 0
    for e in C.EXPECTED_DEFS:
        if not e["name"].startswith("compose"):
            continue
        sb = ctx.sandbox("c", project=e["source"])
        sb.load_scenario("s01-build-success")
        ctx.require_lifecycle(sb)
        st = sb.op("status")
        d = st.env.get("inputDigest") if st.env else None
        e = override_expected(e)
        if e["name"] in ("compose-include", "compose-extends-outside", "compose-unknown-key", "compose-interpolated-mount", "compose-bad-yaml", "compose-cache-to", "compose-host-hook", "compose-name-interpolated", "compose-parent-bind", "compose-workspace-bind"):
            ctx.check(st.code in (None, "unsupported_definition") or st.outcome in ("refused", "succeeded"), f"{e['name']}: status answers")
        elif e["name"] in REFUSED_ALWAYS:
            got = set(st.data.get("declared", {}).get("classification", []))
            ctx.check(set(e["status"]["classification"]) <= got, f"{e['name']}: the golden entry is a subset of the classification", sorted(got))
        else:
            ctx.eq(sorted(set(st.data.get("declared", {}).get("classification", []))), sorted(set(e["status"]["classification"])), f"{e['name']}: classification")
        if "inputFiles" in st.data.get("declared", {}):
            ctx.eq(st.data["declared"]["inputFiles"], inputset.expected_input_files(sb.root, sb.config), f"{e['name']}: inputFiles in LC-332 order (D4)")
        if e["name"] == "compose-host-hook":
            ctx.check(bool(st.data.get("declared", {}).get("hostHooks")), "compose-host-hook: the hook is listed (LC-075 over the golden)", st.data.get("declared"))
        for key in ("build", "buildApproved"):
            if key not in e:
                continue
            t = e[key]
            sb.reset_calls()
            flags = [f for fl in t["flags"] for f in fl.replace("<D>", d or "").split(" ", 1)]
            o = sb.op("build", *flags, rid=f"lc29-{n}-{key}"[:60])
            ctx.check(o.outcome == t["outcome"] and o.code == t["code"] and o.exit == t["exit"], f"{e['name']}/{key}: {t['outcome']} {t['code']}", o.brief())
            ctx.eq(bool([c for c in sb.calls() if c["argv"][1:2] in (["build"], ["up"])]), t["childCalls"], f"{e['name']}/{key}: child call presence")
            if t["outcome"] == "refused":
                refused += 1
                if t["code"] == "unsupported_definition":
                    msg = (o.env or {}).get("error", {}).get("message", "")
                    ctx.check(not re.search(r"\$\{|docker\.sock|\.\./", msg), f"{e['name']}: the message names no value", msg)
        n += 1
    ctx.notes.update({"definitions": n, "refusedBeforeChild": refused})
    # step 3-4: digest (five changing cases, one outside the set; T-B7)
    sb = ctx.sandbox("dg", project="fixtures/definitions/compose")
    sb.load_scenario("s01-build-success")
    dev = os.path.join(sb.root, ".devcontainer")
    cy = os.path.join(dev, "compose.yaml")
    with open(cy) as fh:
        text = fh.read()
    with open(cy, "w") as fh:
        fh.write(text.replace("    command: sleep infinity\n", "    command: sleep infinity\n    env_file:\n      - app.env\n", 1))
    for name, body in (("app.env", "A=1\n"), (".env", "B=2\n")):
        with open(os.path.join(dev, name), "w") as fh:
            fh.write(body)
    base = sb.digest()
    cases = {"compose": "compose.yaml", "override": "compose.local.yaml", "env_file": "app.env", "dotenv": ".env", "dockerfile": "Dockerfile"}
    changed = {}
    for key, rel in cases.items():
        pth = os.path.join(dev, rel)
        with open(pth, "rb") as fh:
            orig = fh.read()
        with open(pth, "ab") as fh:
            fh.write(b"\n# x\n" if rel != ".env" and rel != "app.env" else b"C=3\n")
        changed[key] = sb.digest() != base
        with open(pth, "wb") as fh:
            fh.write(orig)
    with open(os.path.join(sb.root, "OUTSIDE.txt"), "w") as fh:
        fh.write("x")
    changed["outside"] = sb.digest() != base
    ctx.check(not safety.digest_case_errors(changed), "step 3: the first five edits change the digest and a file outside the set does not", (changed, safety.digest_case_errors(changed)))
    ctx.notes["digestsChanged"] = sum(1 for k, v in changed.items() if v and k != "outside")
    cfg = open(sb.config).read()
    open(sb.config, "w").write(re.sub(r'"compose.yaml",\s*"compose.local.yaml"', '"compose.local.yaml", "compose.yaml"', cfg))
    ctx.check(sb.digest() != base, "step 4: reordering dockerComposeFile changes the digest")
    open(sb.config, "w").write(cfg)
    local = os.path.join(dev, "compose.local.yaml")
    before = (open(local, "rb").read(), os.stat(local).st_mtime_ns)
    os.unlink(local)
    sb.reset_calls()
    o = sb.op("status")
    ctx.check(o.code == "invalid_input" and o.exit == 2 and not sb.calls(), "step 5: an absent listed override is invalid_input", o.brief())
    open(local, "wb").write(before[0])
    os.utime(local, ns=(before[1], before[1]))
    # step 6
    out = os.path.join(sb.base, "outside.yaml")
    open(out, "w").write("services: {}\n")
    os.unlink(os.path.join(dev, "compose.local.yaml"))
    os.symlink(out, os.path.join(dev, "compose.local.yaml"))
    o = sb.op("status")
    ctx.check(o.code in ("invalid_input", "unsupported_definition") and "services" not in json.dumps(o.env or {}), "step 6: a symlink leaving the root is refused without content", o.brief())
    os.unlink(os.path.join(dev, "compose.local.yaml"))
    open(local, "wb").write(before[0])
    os.utime(local, ns=(before[1], before[1]))
    bomb = "a: &a [x, x]\n" + "".join(f"b{i}: &b{i} [*{'a' if i == 0 else 'b' + str(i - 1)}, *{'a' if i == 0 else 'b' + str(i - 1)}]\n" for i in range(12))
    open(os.path.join(dev, "compose.yaml"), "a").write("\nx-bomb:\n" + "".join("  " + l + "\n" for l in bomb.splitlines()))
    stb = sb.op("status")
    bd = (stb.env or {}).get("inputDigest") or C.ZERO_DIGEST
    o = sb.op("build", "--expected-input-digest", bd)
    ctx.check(o.code in ("unsupported_definition", "invalid_input") and "x, x" not in json.dumps(o.env or {}), "step 6: an alias bomb is refused without content", o.brief())
    s513 = ctx.sandbox("many", project="fixtures/definitions/compose")
    s513.load_scenario("s01-build-success")
    for i in range(513):
        with open(os.path.join(s513.root, ".devcontainer", f"f{i:03d}.txt"), "w") as fh:
            fh.write("CONTENT-MARK")
    st513 = s513.op("status")
    o = s513.op("build", "--expected-input-digest", (st513.env or {}).get("inputDigest") or C.ZERO_DIGEST)
    ctx.check(o.code in ("unsupported_definition", "invalid_input") and "CONTENT-MARK" not in json.dumps(o.env or {}), "step 6: 513 files are refused without content (limits.files 512)", o.brief())
    compose_variants(ctx)
    ctx.check(open(local, "rb").read() == before[0] and os.stat(local).st_mtime_ns == before[1], "step 7: compose.local.yaml is unchanged")
