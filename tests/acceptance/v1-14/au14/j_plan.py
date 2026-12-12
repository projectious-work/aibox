"""J-AU-10: host plans."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import core, rig as R
from .core import Ctx, canon, journey, json_diff, run, schema_errors
from .rig import make_rig, parse_doc

PLACEHOLDERS = ["<ENGINE_SUBNET>", "<ENGINE_GATEWAY>"]


def plan_args(plan: dict) -> list[str]:
    a = ["host", "plan", "--target", plan["target"], "--server", plan["server"], "--route", plan["route"]]
    return a


def strings(step: dict) -> list[str]:
    out = list(step.get("argv") or [])
    out += (step.get("file") or {}).get("lines", [])
    out.append(step.get("title", ""))
    return out


def invariants(plan: dict, name: str, port: int) -> list[str]:
    bad = []
    steps = plan["steps"]
    if plan.get("execution") != "never":
        bad.append("execution is not never")
    for s in steps:
        if s.get("executedByAibox") is not False:
            bad.append(f"{s['id']}: executedByAibox is not false")
        if s.get("changesHost") and (not s.get("scope") or s["scope"] == "none"):
            bad.append(f"{s['id']}: changesHost without a scope")
    ids = {s["id"] for s in steps}
    undone = {s.get("undoes") for s in steps if s["kind"] == "undo"}
    for s in steps:
        if s.get("changesHost") and s["kind"] not in ("undo", "note") and not any(
                u["kind"] == "undo" and u.get("undoes") == s["id"] for u in steps) and s["kind"] != "permission":
            bad.append(f"{s['id']}: changes the host and no undo step names it")
        if s["kind"] == "undo" and s.get("undoes") not in ids:
            bad.append(f"{s['id']}: undo names no step")
    alltext = "\n".join("\n".join(strings(s)) for s in steps)
    if "auth-anonymous" in alltext or "0.0.0.0/0" in alltext:
        bad.append("auth-anonymous or 0.0.0.0/0 appears")
    non_undo = [s for s in steps if s["kind"] != "undo"]
    acl = [m for s in non_undo for ln in strings(s) for m in re.findall(r"auth-ip-acl=([^\s\"';]+)", ln)]
    if plan["route"] == "tcp":
        if len(acl) != 1 or acl[0] not in ("127.0.0.1", "<ENGINE_SUBNET>"):
            bad.append(f"the ACL lines are {acl}")
        exp = plan["exposure"]
        if sorted(exp.get("capabilities", [])) != ["play", "record"]:
            bad.append("exposure does not state play and record")
        want = {"127.0.0.1": "loopback", "<ENGINE_SUBNET>": "engine_gateway"}.get(acl[0] if acl else "")
        if want and exp.get("listener") != want:
            bad.append(f"the listener {exp.get('listener')} does not match the ACL {acl}")
        if not exp.get("reachableBy"):
            bad.append("exposure.reachableBy is empty")
    else:
        if acl:
            bad.append("a socket plan holds an ACL")
    # placeholders: every placeholder in a configure/load step is produced by a discover step earlier
    disc = "\n".join(" ".join(strings(s)) for s in steps if s["kind"] == "discover")
    for ph in PLACEHOLDERS:
        used = any(ph in "\n".join(strings(s)) for s in steps if s["kind"] in ("configure", "load"))
        if used and ph not in disc:
            bad.append(f"{ph} is used by a configure step and no discover step produces it")
    # module lines between .nofail and .fail on Linux
    if plan["target"] in ("T04", "T05", "T06") and plan["route"] == "tcp":
        for s in steps:
            lines = (s.get("file") or {}).get("lines", [])
            for i, ln in enumerate(lines):
                if "load-module module-native-protocol-tcp" in ln:
                    if not (i > 0 and lines[i - 1] == ".nofail" and i + 1 < len(lines) and lines[i + 1] == ".fail"):
                        bad.append(f"{s['id']}: the module line is not between .nofail and .fail")
    if not plan["verified"] and plan.get("unverifiedUntil") != "V1-22":
        bad.append("an unverified plan does not carry V1-22")
    if port != 4714:
        if "update-definition" not in ids:
            bad.append("the port differs from 4714 and there is no update-definition step")
    elif "update-definition" in ids:
        bad.append("update-definition appears for the default port")
    return bad


@journey("J-AU-10")
def j10(ctx: Ctx):
    """Host plans.

    Checks AU-080 (a plan per cell, never executed), AU-081 (steps, scope and undo, placeholders), AU-082
    (one ACL, loopback or engine subnet, never auth-anonymous), AU-083 (unverified plans carry V1-22) and
    AU-090 (nothing is run, written, read or contacted)."""
    c = ctx.c
    exe = ctx.audio()
    schema = c.schema("host-plan")
    d = c.spec / "fixtures/host-plan"
    files = sorted(p for p in d.glob("T*.json"))
    ctx.check(len(files) == 11, "eleven plan fixtures exist", [p.name for p in files])
    inv = sorted((d / "invalid").glob("p*.json"))
    ctx.check(len(inv) == 6, "six invalid plans exist", [p.name for p in inv])
    for p in inv:
        ctx.check(bool(schema_errors(json.loads(p.read_text()), schema)), f"{p.name} is rejected by the schema")
    scen = c.scenario("c01-ready")
    unshare = ctx.tools.unshare
    strace = ctx.tools.strace
    for f in files:
        want = json.loads(f.read_text())
        port = 4800 if f.stem.endswith("4800") else 4714
        rig = make_rig(ctx, scen, label=f.stem, commands=R.FAKE_NAMES + ["systemctl", "brew", "docker", "sh"], recorder=True)
        before = rig.digests()
        # the recorder dir is the whole PATH; a read-only home
        mode = os.stat(rig.caller_home).st_mode & 0o7777
        os.chmod(rig.caller_home, 0o555)
        env = {"PATH": str(rig.fakebin), "HOME": str(rig.caller_home), "LC_ALL": "C", "TMPDIR": str(rig.tmp), "AIBOX_V114_DECOY": ctx.tools.decoy}
        argv = [exe] + plan_args(want) + (["--port", str(port)] if port != 4714 else []) + ["--format", "json"]
        net = "none"
        if unshare:
            probe = run([unshare, "-rn", "true"], env=env, cwd=rig.cwd, timeout=20)
            if probe.exit == 0:
                argv = [unshare, "-rn", "--"] + argv
                net = "namespace"
        trace = rig.dir / "strace.log"
        if net == "none":
            if not strace:
                ctx.missing("unshare or strace", "J-AU-10 needs a network namespace or a strace check for connect")
                continue
            argv = [strace, "-f", "-qq", "-e", "trace=connect,execve,openat", "-o", str(trace), "--"] + argv
            net = "strace"
        res = run(argv, env=env, cwd=rig.cwd, timeout=60)
        os.chmod(rig.caller_home, mode)
        doc = parse_doc(res)
        L = f.stem
        ctx.check(res.exit == 0 and doc is not None and "\x1b" not in res.out, f"{L}: exit 0 and one JSON document", res.describe())
        if doc is None:
            continue
        ctx.check(not schema_errors(doc, schema), f"{L}: the plan validates against host-plan.schema.json", schema_errors(doc, schema))
        ctx.check(canon(doc) == canon(want), f"{L}: the output equals the fixture", json_diff(doc, want))
        bad = invariants(doc, L, port)
        ctx.check(not bad, f"{L}: the plan invariants hold (AU-080 to AU-083)", bad[:6])
        ctx.check(rig.calls_raw() == [], f"{L}: the recorder on PATH saw no child", rig.calls_raw()[:2])
        ctx.check(rig.digests() == before and rig.leftovers() == [], f"{L}: no file was written")
        if net == "strace" and trace.exists():
            t = trace.read_text()
            ctx.check(not re.search(r"connect\(\d+, \{sa_family=AF_(INET6?|UNIX)", t) and t.count("execve(") <= 1,
                      f"{L}: no connection was attempted and no child started", t[:300])
        ph = [p for p in PLACEHOLDERS if p in res.out]
        if want["route"] == "tcp" and want["target"] in ("T04", "T05", "T06"):
            ctx.check(bool(ph), f"{L}: placeholders stay literal in the output")
        ctx.check(ctx.tools.decoy not in res.out + res.err, f"{L}: the environment is not read into the plan")
    ctx.note("network", "namespace" if unshare else "strace")
    # usage errors, exit 2
    env = {"PATH": str(ctx.tmp("empty")), "HOME": str(ctx.tmp("h")), "LC_ALL": "C"}
    cases = [(["host", "plan", "--target", "T07", "--format", "json"], "an unknown target T07"),
             (["host", "plan", "--target", "T01", "--route", "socket", "--format", "json"], "T01 with --route socket"),
             (["host", "plan", "--target", "T04", "--port", "80", "--format", "json"], "--port 80"),
             (["host", "plan", "--target", "T04", "--route", "socket", "--port", "4800", "--format", "json"], "a socket plan with --port"),
             (["host", "plan", "--target", "T04", "--server", "pipewire", "--route", "socket", "--format", "json"], "T04 pipewire socket (no fixture)"),
             (["host", "plan", "--target", "T01", "--server", "pipewire", "--format", "json"], "T01 with --server pipewire")]
    for args, what in cases:
        r = run([exe] + args, env=env, cwd=ctx.tmp("c"), timeout=30)
        ctx.check(r.exit == 2 and r.out.strip() == "" and r.err.strip() != "", f"{what}: exit 2, nothing on standard output, a diagnostic on standard error", r.describe())
