"""J-HS-03 (plan goldens, inspect equivalence) and J-HS-04 (no leak, CLI/MCP identity)."""

from __future__ import annotations

import copy
import json
import os
import shutil
from pathlib import Path

from . import schema as js
from .core import (T, canary_forms, jcs, journey, new_canary, scan_bytes, sha256_file, tree_digest, write)
from .j_schemas import PLAN_CASES
from .mcp import MCPError, MCPSession, structured

STATUSES = {"launchable", "installed_not_launched", "requested_not_installed", "not_requested", "host_only"}
INSPECT = ["inspect", "--context", "local", "--format", "json"]


def make_project(t: T, case: str, *, text: str | None = None, name: str | None = None) -> Path:
    proj = t.tmp(name or case)
    src = text if text is not None else t.c.text(f"fixtures/plan/{case}.devcontainer.json")
    write(proj / ".devcontainer" / "devcontainer.json", src)
    return proj


def harness_state(res) -> dict | None:
    try:
        return res.json()["data"]["harnessState"]
    except (ValueError, KeyError, TypeError):
        return None


def definition_ids(doc: dict) -> list[str]:
    """Ids the definition names in harnesses.order and harnesses.launch."""
    h = (((doc.get("customizations") or {}).get("aibox") or {}).get("harnesses")) or {}
    ids = [x for x in h.get("order", []) if isinstance(x, str)] if isinstance(h, dict) else []
    ids += list(h.get("launch", {})) if isinstance(h, dict) and isinstance(h.get("launch"), dict) else []
    return ids


@journey("J-HS-03", ["HS-001", "HS-003", "HS-010", "HS-011", "HS-012", "HS-013", "HS-014", "HS-015", "HS-016", "HS-017",
                     "HS-020", "HS-021", "HS-022", "HS-066", "HS-067", "HS-068", "HS-073", "HS-081", "HS-090", "HS-091",
                     "HS-095", "HS-096"])
def j_hs_03(t: T) -> None:
    c = t.c
    opres = c.schema("operation-result")
    seen_status: set[str] = set()
    states: dict[str, dict] = {}
    for case in PLAN_CASES:
        with t.case(case):
            expected = c.json(f"fixtures/plan/{case}.expected.json")
            proj = make_project(t, case)
            home = t.tmp(case + "-home")
            defn = proj / ".devcontainer" / "devcontainer.json"
            h0 = sha256_file(defn)
            ra = t.aibox([*INSPECT, "--project", str(proj)], home=home)
            if not t.check(ra.exit == 0, "inspect exits 0", reqs="HS-090", result=ra):
                continue
            try:
                doc = ra.json()
            except ValueError:
                t.check(False, "inspect prints one JSON document", reqs="HS-090", result=ra)
                continue
            t.eq(js.validate(doc, opres)[:6], [], "the whole result validates against operation-result.schema.json", reqs=["HS-091", "HS-020"], result=ra)
            t.eq(doc.get("outcome"), "succeeded", "outcome succeeded", reqs="HS-090", result=ra)
            state = (doc.get("data") or {}).get("harnessState")
            t.check(state is not None, "data.harnessState is present", reqs="HS-090", result=ra)
            t.eq(state, expected, "data.harnessState equals the golden", reqs=["HS-020", "HS-095", "HS-021"], result=ra)
            if state is None:
                continue
            states[case] = state
            seen_status |= {h["status"] for h in state.get("harnesses", [])}
            rb = t.harness(["plan", "--project", str(proj), "--format", "json"], home=home)
            if t.check(rb.exit == 0, "plan exits 0", reqs="HS-022", result=rb):
                try:
                    plan = rb.json()
                    t.check(jcs(plan) == jcs(state), "plan equals data.harnessState after canonical re-serialization", reqs="HS-022", result=rb,
                            expected=jcs(state).decode()[:400], actual=jcs(plan).decode()[:400])
                except ValueError:
                    t.check(False, "plan prints one JSON document", reqs="HS-022", result=rb)
            t.eq(sha256_file(defn), h0, "the definition file is byte-identical after the runs", reqs=["HS-016", "HS-018"])
            blob = ra.stdout + ra.stderr + (rb.stdout if rb else b"")
            if case == "none":
                t.eq((state["harnesses"], state["panes"], state["findings"]), ([], [], []), "none: harnesses [], panes [], no finding", reqs="HS-096")
            if case == "not-installed-cursor-unknown":
                raw = json.loads(c.text(f"fixtures/plan/{case}.devcontainer.json"))
                ids = [i for i in definition_ids(raw) if i not in {h["id"] for h in state["harnesses"]}]
                codes = [f["code"] for f in state["findings"]]
                t.check(codes.count("harness_invalid_id") == 1 and codes.count("harness_not_in_catalog") == 1, "invalid and unknown ids are reported once each", reqs="HS-017")
                t.check(ids and not any(i.encode() in blob for i in ids), "neither the invalid nor the unknown id is echoed", reqs=["HS-017", "HS-094"], actual=ids)
            if case == "custom-user-version":
                t.eq((state["home"]["path"], state["home"]["mount"]["kind"]), ("/home/dev", "bind"), "home /home/dev with a bind mount", reqs=["HS-066", "HS-067"])
                codex = next((h for h in state["harnesses"] if h["id"] == "codex"), {})
                t.eq(codex.get("feature", {}).get("selectedVersion"), None, "codex selectedVersion is null", reqs="HS-015")
            if case == "invalid-config":
                t.check(any(f["code"] == "launch_config_invalid" for f in state["findings"]) and state["panes"] == [], "the invalid section is ignored whole and reported", reqs=["HS-016", "HS-012"])
            if case == "sensitive-request":
                t.check(state["authority"]["kinds"] == ["runtime_socket_mount"] and state["authority"]["sensitiveRequestCount"] == 1, "docker.sock is reported as runtime_socket_mount", reqs=["HS-081", "HS-080"])
                sblob = json.dumps(state).encode()
                t.check(b"docker.sock" not in sblob and b"/var/run" not in sblob, "harnessState prints no path of the socket", reqs=["HS-068", "HS-094"])
                t.check(any(f["code"] == "sensitive_request_present" for f in state["findings"]), "sensitive_request_present is reported", reqs="HS-081")
            for h in state["harnesses"]:
                t.check(not any(k in h for k in ("binaryPresent", "binaryVersionMatches")), f"{h['id']}: no probe fields without --probe", reqs="HS-028")
    t.check(STATUSES <= seen_status, "the cases cover launchable, installed_not_launched, requested_not_installed, not_requested and host_only",
            reqs=["HS-020"], actual=sorted(seen_status))
    ordered = states.get("ordered")
    if ordered:
        t.eq(ordered["panes"], ["opencode", "claude", "codex"], "ordered: order first, then remaining requested in catalog order", reqs="HS-021")
        pos = {h["id"]: h["launch"]["position"] for h in ordered["harnesses"]}
        t.eq([pos.get(p) for p in ordered["panes"]], [1, 2, 3], "position is the 1-based index in panes", reqs="HS-021")


def canaryize(doc, canaries: list[str]):
    """Replace every string value, and every unknown id used as a key of
    harnesses.launch, with a canary. Keys elsewhere stay (Feature keys must keep
    their shape for the harness to be installed)."""
    def fresh(lower=False):
        cn = new_canary()
        canaries.append(cn)
        return cn.lower() if lower else cn

    def walk(n):
        if isinstance(n, str):
            return fresh()
        if isinstance(n, list):
            return [walk(x) for x in n]
        if isinstance(n, dict):
            return {k: walk(v) for k, v in n.items()}
        return n
    out = walk(doc)
    h = (((out.get("customizations") or {}).get("aibox") or {}).get("harnesses"))
    if isinstance(h, dict) and isinstance(h.get("launch"), dict):
        h["launch"] = {fresh(lower=True): v for v in h["launch"].values()}
    return out


@journey("J-HS-04", ["HS-017", "HS-065", "HS-068", "HS-069", "HS-092", "HS-093", "HS-094", "HS-096", "HS-127"])
def j_hs_04(t: T) -> None:
    c = t.c
    priv = t.tools.priv
    priv.ensure()
    home = t.tmp("home")
    for harness_dir in (".claude", ".config/opencode", ".codex"):
        f = write(home / harness_dir / "surrogate-login", "stand-in login, no secret\n")
    for p in (home / ".claude", home / ".config" / "opencode", home / ".codex", home / ".config"):
        p.chmod(0o700)
    priv.own(home)
    for harness_dir in (".claude", ".config/opencode", ".codex"):
        (home / harness_dir / "surrogate-login").chmod(0)
    canaries: list[str] = []
    env_canaries = {"EXAMPLE_FIXTURE_NOTE": new_canary(), "EXAMPLE_API_TOKEN": new_canary()}
    canaries += list(env_canaries.values())
    t.tools.canaries += canaries
    projects = {}
    projects["ordered"] = make_project(t, "ordered", name="ordered")
    leaky_doc = canaryize(json.loads(c.text("fixtures/plan/not-installed-cursor-unknown.devcontainer.json")), canaries)
    t.tools.canaries += canaries
    projects["canary"] = make_project(t, "x", text=json.dumps(leaky_doc, indent=2) + "\n", name="canary")
    work = t.tmp("out")
    state_home = t.tmp("state")  # R24: XDG_STATE_HOME outside the fresh home; the file sink lies below it
    priv.own(state_home)
    env_canaries["XDG_STATE_HOME"] = str(state_home)
    for p in projects.values():
        priv.own(p)
    priv.own(work)
    before = tree_digest(home)
    states: dict[str, list[dict]] = {}
    leaks: list[str] = []
    opres = c.schema("operation-result")
    for label, proj in projects.items():
        for eff in (False, True):
            with t.case(f"{label} effective-config={eff}"):
                args = [*INSPECT, "--project", str(proj), "--log-level", "trace", "--log-file", f"j04-{label}-{eff}.log"]  # relative: inside the log directory (R24)
                if eff:
                    args.append("--effective-config")
                res = t.aibox(args, home=home, cwd=str(work), extra_env=env_canaries, drop=True)
                ok = t.check(res.exit == 0, "inspect succeeds although every surrogate file is unreadable", reqs=["HS-069", "HS-127"], result=res)
                st = harness_state(res) if ok else None
                t.check(st is not None, "harnessState is present with and without --effective-config", reqs=["HS-090", "HS-094"], result=res)
                if st is not None:
                    states.setdefault(f"{label}:cli", []).append(st)
                    try:
                        t.eq(js.validate(res.json(), opres)[:5], [], "the result validates", reqs="HS-091")
                    except ValueError:
                        pass
                logs = [f for f in sorted((state_home / "aibox").rglob("*")) if f.is_file()] if (state_home / "aibox").is_dir() else []
                t.check(any(f.name == f"j04-{label}-{eff}.log" and f.stat().st_size > 0 for f in logs), "the file sink wrote the trace log (it is scanned below)", reqs=["HS-094", "HS-065"], result=res)
                blob = res.stdout + res.stderr + b"".join(f.read_bytes() for f in logs)
                leaks += [f"{label}/cli/{eff}: {h}" for h in scan_bytes(blob, canaries)]
                # MCP
                argv = priv.wrap([t.tools.aibox, "mcp", "serve", "--context", "local"])
                session = MCPSession(argv, t.env(home, env_canaries), str(work))
                mdoc = None
                try:
                    session.initialize()
                    resp = session.call_tool("inspect_workspace", {"requestId": f"j-hs-04-{label}-{int(eff)}", "projectRoot": str(proj), "effectiveConfig": eff})
                    mdoc = structured(resp)
                except MCPError as exc:
                    t.check(False, f"MCP session: {exc}", reqs="HS-092")
                mres = session.close()
                if t.check(mdoc is not None, "inspect_workspace over mcp serve returns an operation result", reqs="HS-092", result=mres):
                    mst = (mdoc.get("data") or {}).get("harnessState")
                    t.check(mst is not None, "MCP data.harnessState is present", reqs=["HS-090", "HS-092"], result=mres)
                    if mst is not None and st is not None:
                        t.check(jcs(mst) == jcs(st), "CLI and MCP harnessState are identical", reqs="HS-092",
                                expected=jcs(st).decode()[:300], actual=jcs(mst).decode()[:300])
                        states.setdefault(f"{label}:mcp", []).append(mst)
                leaks += [f"{label}/mcp/{eff}: {h}" for h in scan_bytes(mres.stdout + mres.stderr, canaries)]
    t.eq(leaks, [], "no output, log, trace or result holds a canary (no echo of any project string, option, mount source or environment value)", reqs=["HS-017", "HS-068", "HS-094"])
    # (b) two runs, identical bytes
    for label, proj in projects.items():
        with t.case(f"{label} determinism"):
            r1 = t.aibox([*INSPECT, "--project", str(proj)], home=home, cwd=str(work), drop=True)
            r2 = t.aibox([*INSPECT, "--project", str(proj)], home=home, cwd=str(work), drop=True)
            s1, s2 = harness_state(r1), harness_state(r2)
            t.check(s1 is not None and s1 == s2 and jcs(s1) == jcs(s2), "two runs give identical harnessState bytes", reqs="HS-093", result=r2)
    for key, lst in states.items():
        if len(lst) == 2:
            t.check(jcs(lst[0]) == jcs(lst[1]), f"{key}: the same with and without --effective-config", reqs=["HS-090", "HS-093"])
    t.eq(tree_digest(home), before, "no file below the home was created, opened for writing or copied (tree digest unchanged)", reqs=["HS-065", "HS-069"])
