"""J-DM-05: binary, archive, manifest and MCP are one candidate."""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

from . import model as M
from .core import MissingInput, journey, run
from .mcp import MCPError, MCPSession, structured

DEMO = ["inspect", "--context", "local", "--project", "examples/minimal", "--format", "json"]


def parity_view(doc: dict, request_id: str, parity: dict) -> dict:
    """The members of parity.compare of an operation result, parity.ignored removed."""
    def scrub(v):
        if isinstance(v, dict):
            return {k: scrub(x) for k, x in v.items() if k != "observedAt"}
        if isinstance(v, list):
            return [scrub(x) for x in v]
        if isinstance(v, str):
            return v.replace(request_id, "<requestId>")
        return v
    err = doc.get("error") or {}
    view = {"outcome": doc.get("outcome"), "target": doc.get("target"), "inputDigest": doc.get("inputDigest"),
            "data": doc.get("data"), "changedResources": doc.get("changedResources"), "warnings": doc.get("warnings"),
            "evidence": doc.get("evidence"), "completedEffects": doc.get("completedEffects"),
            "unknownEffects": doc.get("unknownEffects")}
    for k in ("code", "category", "message", "retryable", "nextAction"):
        view[f"error.{k}"] = err.get(k)
    return scrub(view)


def parity_rules(t) -> dict:
    p = t.c.json("docs/specs/operator-interface/v2/interfaces.json", base="repo")["parity"]
    return {"compare": p["compare"], "ignored": p["ignored"]}


def one_json_object(text: str):
    try:
        v = json.loads(text)
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


@journey("J-DM-05", ["DM-006", "DM-007", "DM-084"])
def j05(t):
    """J-DM-05 covers DM-006, DM-007, DM-084: match verdicts, the stand-in demo, and the CLI against the MCP result."""
    c = t.c
    cases = c.json("candidates/cases.json")["cases"]
    tripwire = t.tmp("trip")
    marker = tripwire / "ran"
    trap = tripwire / "aibox_trap"
    trap.write_text(f"#!/bin/sh\ntouch '{marker}'\necho v1.1.0-alpha.1\n")
    trap.chmod(0o755)
    for case in cases:
        with t.case(case["id"]):
            args = ["match", "--manifest", t.fx(case["manifest"]), "--version", case["version"], "--archive", t.fx(case["archive"]),
                    "--binary", t.fx(case["binary"]), "--target", case["target"]]
            if case.get("versionOutput") is not None:
                args += ["--version-output", case["versionOutput"]]
            res = t.dm(args)
            if t.check(res.stdout.strip() != b"", "match answers", reqs="DM-006", result=res):
                doc = res.json()
                exp = case["expected"]
                t.eq({k: doc.get(k) for k in ("verdict", "rules", "unchecked")}, exp, "verdict, rules and unchecked equal the case", reqs=["DM-006", "DM-007"], result=res)
                t.eq(res.exit, 0 if exp["verdict"] == "pass" else 1, "exit 0 exactly for a pass", reqs="DM-006")
    with t.case("never runs the binary"):
        case = cases[0]
        res = t.dm(["match", "--manifest", t.fx(case["manifest"]), "--version", case["version"], "--archive", t.fx(case["archive"]),
                    "--binary", trap, "--target", case["target"], "--version-output", "v1.1.0-alpha.1"])
        t.check(not marker.exists(), "an executable offered to match was not started", reqs="DM-006", result=res)
        t.check(res.stdout.strip() != b"" and "binary_digest_mismatch" in res.json().get("rules", []), "and its digest is a mismatch", reqs="DM-006", result=res)
    # (b) the demo with the passing stand-ins
    repo = t.tmp("repo-copy")
    src = t.tools.repo / "examples" / "minimal"
    if not src.is_dir():
        t.missing("examples/minimal in the repository (the demo project)", reqs="DM-084")
    else:
        shutil.copytree(src, repo / "examples" / "minimal", symlinks=True)
        for case in cases:
            if case["expected"]["verdict"] != "pass" or case.get("versionOutput") is None:
                continue
            with t.case(f"demo stand-in {case['id']}"):
                res = run(["sh", t.fx(case["binary"]), *DEMO], env=t.env(t.tmp("home")), cwd=repo)
                t.check(res.exit == 0 and one_json_object(res.out) is not None, "the demo command exits 0 and prints one JSON object", reqs="DM-084", result=res)
    # (c) CLI against MCP with the binary of the checkout
    if not t.tools.aibox:
        t.missing("--aibox (the aibox of the checkout, for the CLI and MCP halves of the demo)", reqs="DM-084")
        return
    parity = parity_rules(t)
    proj_root = t.tmp("demo")
    if not src.is_dir():
        return
    shutil.copytree(src, proj_root / "examples" / "minimal", symlinks=True)
    home = t.tmp("home-cli")
    with t.case("cli"):
        cli = run([t.tools.aibox, *DEMO], env=t.env(home), cwd=proj_root)
        doc = one_json_object(cli.out)
        t.check(cli.exit == 0 and doc is not None, "aibox inspect on examples/minimal exits 0 with one JSON object", reqs="DM-084", result=cli)
    with t.case("mcp"):
        rid = "j-dm-05-mcp"
        session = MCPSession([t.tools.aibox, "mcp", "serve", "--context", "local"], t.env(home), str(proj_root))
        mdoc = None
        try:
            session.initialize()
            resp = session.call_tool("inspect_workspace", {"requestId": rid, "projectRoot": os.path.realpath(proj_root / "examples" / "minimal")})
            mdoc = structured(resp)
        except MCPError as exc:
            t.check(False, f"MCP session: {exc}", reqs="DM-084")
        mres = session.close()
        t.check(mdoc is not None, "inspect_workspace over aibox mcp serve returns a result", reqs="DM-084", result=mres)
        if doc is not None and mdoc is not None:
            cid = (doc.get("requestId") or "<none>")
            a, b = parity_view(doc, cid, parity), parity_view(mdoc, rid, parity)
            t.eq(b, a, "CLI and MCP agree in every member of parity.compare once parity.ignored is removed", reqs="DM-084", result=mres)
