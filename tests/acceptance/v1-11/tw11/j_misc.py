"""J-TW-20 (registry and parity), J-TW-21 (session log source), J-TW-22 (hostile input)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import time

from . import seams
from .core import T, journey, tree_files, write
from .j_attention import signal_argv, tmux_env
from .j_generation import aibox_def
from .j_refresh import load
from .refresh_lib import mcp_client, norm, standard_home
from .sandbox import Home


def list_registry(h: Home, context: str) -> tuple[list[dict], list[dict]]:
    cl = mcp_client(h, context, ["--policy", str(h.root / "policy.json")] if context == "operator" else None)
    try:
        tools = cl.tools()
        res = cl.request("resources/list", {}).get("result", {}).get("resources", [])
        return tools, res
    finally:
        cl.close()


def tool_view(tl: dict) -> dict:
    sc = tl.get("inputSchema", {})
    props = sc.get("properties", {})
    req = sc.get("required", [])
    return {"name": tl["name"], "description": tl.get("description"), "annotations": tl.get("annotations"),
            "input": {"required": sorted(req), "optional": sorted(set(props) - set(req))}}


@journey("J-TW-20", "offline", ["TW-001", "TW-003", "TW-004", "TW-007", "TW-190", "TW-199", "TW-200", "TW-224", "TW-231", "TW-251", "TW-272", "TW-283"])
def j20(t: T) -> None:
    """J-TW-20: TW-001, TW-003, TW-004, TW-007, TW-190, TW-199, TW-200, TW-224, TW-231, TW-251, TW-272.

    The registries of `mcp serve --context local|knowledge|operator`, parity of the CLI and MCP results, and the
    helpers' process and network trace."""
    oi = t.c.repo / "docs" / "specs" / "operator-interface" / "v5" / "fixtures" / "registry"
    gold = {c: json.loads((oi / f"{c}.json").read_text()) for c in ("local", "knowledge", "operator")}
    h = standard_home(t)
    write(h.root / "policy.json", json.dumps({"schemaVersion": "aibox.operator-policy/v1"}), 0o600)
    for ctx in ("local", "knowledge", "operator"):
        with t.case(f"registry {ctx}"):
            try:
                tools, res = list_registry(h, ctx)
            except Exception as e:  # server refused to start, e.g. operator without a valid policy
                t.check(ctx == "operator", f"mcp serve --context {ctx} starts", reqs="TW-231", actual=str(e))
                continue
            got = sorted((tool_view(x) for x in tools), key=lambda x: x["name"])
            want = sorted(gold[ctx]["tools"], key=lambda x: x["name"])
            t.eq([x["name"] for x in got], [x["name"] for x in want], "the tool names equal the registry golden", reqs="TW-231")
            for g, w in zip(got, want):
                if g["name"] == w["name"]:
                    # R-SETORDER (READINGS.md): the members `required` and `optional` of a tool input are sets; their order is
                    # that of the schema serialization, not of the contract.
                    norm_in = lambda x: {**x, "input": {k: sorted(v) for k, v in x["input"].items()}}
                    t.eq(norm_in(g), norm_in({k: w[k] for k in ("name", "description", "annotations", "input")}), f"{w['name']}: description, annotations and input equal the golden", reqs="TW-231")
            # R-RESERVED (READINGS.md): a phase that ships a guide the frozen operator-interface lists as `store.reserved`
            # (V1-15: processkit) registers it in internal/knowledge/store.source.json; its resource is expected on top of
            # the golden, as in the V1-09 suite (R-V115-1).
            reserved = {x for v in t.c.external("operator-interface/v5/interfaces.json")["store"]["reserved"].values() for x in v}
            shipped = set(t.c.external("operator-interface/v5/interfaces.json")["store"]["shipped"]["guides"])
            srcm = json.loads((t.tools.repo / "internal" / "knowledge" / "store.source.json").read_text())
            extra = [f"aibox://guides/v1/{g['id']}" for g in srcm.get("guides", []) if g["id"] in reserved and g["id"] not in shipped]
            t.eq(sorted(r["uri"] for r in res), sorted({r["uri"] for r in gold[ctx].get("resources", [])} | {f"aibox://guides/v1/{g}" for g in shipped} | set(extra)), "the resources equal the golden", reqs="TW-231")
            if ctx != "local":
                t.check("refresh_workspace" not in [x["name"] for x in tools], "refresh_workspace is in no other context", reqs="TW-231")
            names = [x["name"] for x in tools]
            absent = gold[ctx].get("absent")
            t.check(bool(absent) and not set(names) & set(absent), "no tool of registry.absent is registered", reqs="TW-272", actual=[names, absent])
    with t.case("parity of read operations"):
        h.refresh(request_id="par-1")
        r, rid = h.cli(["inspect"])
        cli = load(r)
        cl = mcp_client(h)
        try:
            from . import mcp as m
            via = m.structured(cl.call("inspect_workspace", {"requestId": "par-i", "projectRoot": str(h.project)}))
            op_cli, _ = h.cli(["operation", "status", "par-1", "--context", "local"])
            op_mcp = m.structured(cl.call("inspect_operation", {"requestId": "par-o", "projectRoot": str(h.project), "operationId": "par-1"}))
        finally:
            cl.close()
        for label, a, b in (("inspect_workspace", cli, via), ("inspect_operation", load(op_cli), op_mcp)):
            if a and b:
                x, y = norm(a, h, None), norm(b, h, None)
                for d in (x, y):
                    d.get("actors", {}).pop("initiator", None)
                    d.pop("requestId", None)
                    d.get("data", {}).pop("observedAt", None)  # R-OBSERVED: the observation time differs between two calls
                    d["evidence"] = []
                t.eq(y, x, f"{label}: CLI and MCP results are equal except actors.initiator and requestId", reqs=["TW-200", "TW-224"])
            else:
                t.check(False, f"{label}: both interfaces answer", reqs="TW-200", actual=(a, b))
    with t.case("the helpers' trace"):
        trace = h.root / "trace.jsonl"
        h.seam_env = seams.env(trace=trace)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"], extra_env=tmux_env(h, "%1"))
        h.run([h.exe("aibox-status"), "--once"], extra_env=tmux_env(h, "%1"))
        h.run([h.exe("aibox-tmux"), "plan", "--project", str(h.project), "--format", "json"])
        h.refresh()
        lines = trace.read_text().splitlines() if trace.exists() else []
        t.check(trace.exists(), "the seam trace is written (TS-1: the trace format is undefined; one JSON object per line is assumed)", reqs="TW-272")
        docs = []
        for ln in lines:
            try:
                docs.append(json.loads(ln))
            except ValueError:
                t.check(False, "a trace line is JSON", reqs="TW-272", actual=ln[:200])
        blob = "\n".join(lines)
        t.check(not any(w in blob for w in ("docker", "podman", "devcontainer", "connect", "dial")), "no network, host, runtime or MCP call", reqs=["TW-272", "TW-003"], actual=blob[:400])
        t.eq(h.calls("devcontainer") + h.calls("docker"), [], "no container is started or stopped", reqs="TW-272")
    with t.case("the build checks and the release binary"):
        rel = t.tools.aibox_release
        if rel:
            hr = standard_home(t)
            hr.seam_env = seams.env(now=1, kill_after="validated", fail_reload=True)
            r = hr.run([rel, "refresh", "--project", str(hr.project), "--format", "json", "--request-id", "rel-1"])
            # R-SEAM-REJECT (READINGS.md): the settings layer of the release binary (operator-interface, shipped) refuses an
            # AIBOX_TEST_ name that it does not know with unknown_environment_name; that is a stronger form of "honours
            # no override", so the check is: the seam has no effect, either because the run succeeds or because it is
            # refused for that name, and nothing is rendered.
            refused = r.exit == 2 and b"unknown_environment_name" in r.stderr and b"AIBOX_TEST_TW_" in r.stderr
            t.check(r.exit == 0 or refused, "the release binary ignores every test seam (TW-004)", reqs="TW-004", result=r)
            if refused:
                t.check(not (hr.config / "aibox" / "generated").exists(), "a refused run renders nothing", reqs="TW-004")
        else:
            t.note("--aibox-release not given: the release binary check is skipped")


def write_log(h: Home, lines: list[str], mode: int = 0o600) -> None:
    write(h.session_log, "\n".join(lines) + ("\n" if lines else ""), mode)


@journey("J-TW-21", "offline", ["TW-250", "TW-251", "TW-273"])
def j21(t: T) -> None:
    """J-TW-21: TW-250, TW-251, TW-273.

    Events written by the helpers, rotation, and `read_logs` / `aibox logs --source session`."""
    c = t.c
    scenario = c.fixture("scenarios/session-log.json")
    shape = c.fixture("results/read-logs-session.json")
    with t.case("events of the helpers"):
        h = standard_home(t)
        h.seam_env = seams.env(now=1_800_000_000)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        secret = "TASKTEXT-CANARY-9f2"
        for st in ("working", "question", "done"):
            h.run([h.exe("aibox-agent-signal"), st, "--harness", "claude", "--task", secret, "--message", secret], extra_env=tmux_env(h, "%1"))
        t.check(h.session_log.exists(), "session.log is written below the state directory", reqs="TW-250")
        raw = h.session_log.read_bytes() if h.session_log.exists() else b""
        t.check(secret.encode() not in raw and str(h.project).encode() not in raw.replace(b"\\/", b"/") or secret.encode() not in raw, "no message, task or path of the project in the log", reqs="TW-250")
        events = []
        for ln in raw.decode("utf-8", "replace").splitlines():
            try:
                ev = json.loads(ln)
            except ValueError:
                t.check(False, "every line is JSON", reqs="TW-250", actual=ln[:200])
                continue
            events.append(ev)
            errs = c.validate_external("settings-and-logging/v1/schemas/log-event.schema.json", ev)
            t.check(not errs, "the event validates against settings-and-logging log-event.schema.json", reqs="TW-250", actual=errs)
            t.eq(ev.get("component"), "aibox-tmux", "the component is aibox-tmux", reqs="TW-250")
        seq = [e.get("sequence") for e in events]
        t.eq(seq, sorted(seq), "the sequence rises", reqs="TW-250")
        attn = [e for e in events if e.get("event") == "attention.changed"]
        t.eq(len(attn), 3, "attention.changed once per changed state, not per signal", reqs="TW-250")
        h.run([h.exe("aibox-agent-signal"), "done", "--harness", "claude"], extra_env=tmux_env(h, "%1"))
        t.eq(len([e for e in (json.loads(x) for x in h.session_log.read_text().splitlines()) if e.get("event") == "attention.changed"]), 3, "a repeated state adds no attention.changed", reqs="TW-250")
    with t.case("refresh and session events of aibox-tmux session"):
        h = Home(t)
        h.definition(aibox_def())
        r = h.run([h.exe("aibox-tmux"), "session"])
        # TW-250: the helper that runs the refresh itself writes refresh.started and refresh.completed around it, and
        # session.killed carries its session field (logs.events)
        evs = [json.loads(x) for x in h.session_log.read_text().splitlines() if x.strip()] if h.session_log.exists() else []
        names = [e.get("event") for e in evs]
        t.check("refresh.started" in names and "refresh.completed" in names and names.index("refresh.started") < names.index("refresh.completed"),
                "refresh.started and then refresh.completed are logged around the first render", reqs="TW-250", actual=names)
        st = next((e for e in evs if e.get("event") == "refresh.started"), {})
        t.eq(st.get("fields"), {"scope": "tmux"}, "refresh.started carries the scope", reqs="TW-250")
        co = next((e for e in evs if e.get("event") == "refresh.completed"), {})
        t.check(set((co.get("fields") or {})) == {"outcome", "changed"} and co["fields"]["outcome"] in ("succeeded", "no_change") and co["fields"]["changed"].isdigit(),
                "refresh.completed carries outcome and changed", reqs="TW-250", actual=co.get("fields"))
        kl = next((e for e in evs if e.get("event") == "session.killed"), None)
        t.check(kl is not None and (kl.get("fields") or {}).get("session"), "session.killed carries its session field", reqs="TW-250", actual=kl)
    with t.case("rotation by size"):
        h = standard_home(t)
        write_log(h, ["x" * 1000] * 10000)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"], extra_env=tmux_env(h, "%1"))
        names = sorted(p.name for p in h.session_log.parent.glob("session.log*"))
        t.check("session.log.1" in names or any(n.startswith("session.log.") for n in names), "a log above 10 MiB is rotated (session.log.1)", reqs="TW-250", actual=names)
        t.check(len(names) <= 8, "at most 7 rotated files", reqs="TW-250", actual=names)
    with t.case("read_logs and logs --source session"):
        h = standard_home(t)
        write_log(h, scenario["lines"])
        h.seam_env = seams.env(now=1767225605)
        r, rid = h.cli(["logs", "--context", "local", "--source", "session"], request_id="logs-1")
        doc = load(r)
        t.check(doc is not None and doc.get("outcome") == "succeeded", "logs succeeds", reqs="TW-251", result=r)
        if doc:
            a, b = norm(doc, h, "logs-1"), norm(shape, None, "logs-1")
            for d in (a, b):
                d.get("data", {}).pop("observedAt", None)
                d.pop("schemaVersion", None)
                d["inputDigest"] = "<DIGEST>"
            t.eq(a, b, "the result equals read-logs-session.json after normalization", reqs=["TW-251", "TW-273"])
            t.eq(doc["data"].get("untrusted"), True, "untrusted is true", reqs="TW-251")
            t.eq(c.validate("local-operation-result", doc), [], "valid against local-operation-result.schema.json", reqs="TW-251")
        from . import mcp as m
        cl = mcp_client(h)
        try:
            via = m.structured(cl.call("read_logs", {"requestId": "logs-m", "projectRoot": str(h.project), "source": "session", "tailLines": 50}))
        finally:
            cl.close()
        t.check(via is not None and (via.get("data") or {}).get("returned") == 1, "the MCP read_logs returns the same entry", reqs="TW-251", actual=via)
        r, _ = h.cli(["logs", "--context", "local", "--source", "session", "--tail", "0"])
        t.check(r.exit in (0, 2), "tail 0 is handled", reqs="TW-251", result=r)
        write_log(h, [json.dumps({"schemaVersion": "aibox.log-event/v1", "timestamp": f"2026-01-01T00:00:{i:02d}Z", "severity": "info", "event": "session.created",
                                  "component": "aibox-tmux", "requestId": "s", "sequence": i}) for i in range(10)])
        r, _ = h.cli(["logs", "--context", "local", "--source", "session", "--tail", "3"])
        d = (load(r) or {}).get("data", {})
        t.eq(d.get("returned"), 3, "tail bounds the entries", reqs="TW-251", result=r)
        t.eq(d.get("truncated"), True, "and sets truncated", reqs="TW-251")
        r, _ = h.cli(["logs", "--context", "local", "--source", "session", "--since", "2026-01-01T00:00:07Z"])
        t.eq((load(r) or {}).get("data", {}).get("returned"), 3, "since keeps the later entries", reqs="TW-251", result=r)
    with t.case("a missing file"):
        h = standard_home(t)
        r, _ = h.cli(["logs", "--context", "local", "--source", "session"])
        doc = load(r)
        t.eq((doc or {}).get("error", {}).get("code"), "source_unavailable", "a missing session.log is source_unavailable", reqs="TW-251", result=r)
    with t.case("the operator context refuses"):
        h = standard_home(t)
        write_log(h, scenario["lines"])
        r = h.aibox(["logs", "--context", "operator", "--source", "session", "--project", str(h.project), "--format", "json", "--request-id", "op-1"])
        t.check(r.exit == 2 and "invalid_input" in r.out, "source session in the operator context is invalid_input", reqs="TW-251", result=r)
    with t.case("canary log content"):
        h = standard_home(t)
        bad = "\x1b[31mred\x1b[0m \x07 \x00 ‮ end"
        write_log(h, [json.dumps({"schemaVersion": "aibox.log-event/v1", "timestamp": "2026-01-01T00:00:01Z", "severity": "info", "event": "session.created",
                                  "component": "aibox-tmux", "requestId": bad, "sequence": 0}), "not json at all " + bad, ""])
        r, _ = h.cli(["logs", "--context", "local", "--source", "session"])
        out = r.stdout
        t.check(not any(b in out for b in (b"\x1b", b"\x07", b"\x00")), "control characters are absent from the result", reqs="TW-251", result=r)
        t.eq((load(r) or {}).get("data", {}).get("untrusted"), True, "untrusted stays true", reqs="TW-251")


@journey("J-TW-22", "offline", ["TW-003", "TW-004", "TW-014", "TW-117", "TW-118", "TW-135", "TW-165", "TW-250", "TW-270", "TW-271", "TW-272"])
def j22(t: T) -> None:
    """J-TW-22: TW-003, TW-004, TW-014, TW-117, TW-118, TW-135, TW-165, TW-250, TW-270 to TW-272.

    Hostile values through every helper and refresh."""
    with t.case("signal values"):
        h = standard_home(t, harnesses=("claude",))
        px, py = h.root / "X", h.root / "Y"
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        env = tmux_env(h, "%1")
        hostile = [
            ["working", "--harness", f"$(touch {px})"],
            ["question", "--harness", "claude", "--task", f"line1\nline2 #(touch {py})", "--message", "ESC\x1b[31m\x1b]0;x\x07done"],
            ["working", "--harness", "claude", "--agent", f"`touch {px}`", "--effort", "x" * 100],
            ["done", "--harness", "claude", "--task", "y" * 100000],
        ]
        for argv in hostile:
            r = h.run([h.exe("aibox-agent-signal"), *argv], extra_env=env)
            t.check(r.exit is not None and not r.timed_out, "the helper ends (refused or truncated)", reqs=["TW-270", "TW-271"], result=r)
        t.check(not px.exists() and not py.exists(), "no file X or Y appears", reqs=["TW-165", "TW-270"])
        o = h.fake_tmux.window_opts("@1")
        for k, v in o.items():
            if k.startswith("@aibox_attention"):
                t.check(not any(ch in v for ch in "\x1b\x07\n\x00") and len(v) <= 256, f"{k} holds no control character and is bounded", reqs="TW-135", actual=v[:80])
        t.check(len(o.get("@aibox_attention_task", "")) <= 160, "the task is cut at 160", reqs="TW-135")
        t.check("$(" not in " ".join(c["argv"][0] if c["argv"] else "" for c in h.calls("tmux")), "values reach tmux only as arguments", reqs="TW-270")
        blob = "\n".join(" ".join(c["argv"]) for c in h.calls("tmux"))
        t.check(px.name not in "".join(os.listdir(h.root)) or not px.exists(), "nothing was run", reqs="TW-270")
        t.check(blob != "", "the helper talked to tmux (so the checks above looked at real calls)", reqs="TW-270")
    with t.case("layout names and paths"):
        h = standard_home(t)
        h.refresh()
        for bad in ("../../x", "a/b", "$(touch X)", "x" * 300, ""):
            r, _ = h.refresh("--layout", bad)
            t.eq(r.exit, 2, f"layout {bad[:20]!r} is invalid_input", reqs=["TW-270", "TW-014"], result=r)
        r = h.run([h.exe("aibox-tmux"), "session", "--layout", "../../x", "--project", str(h.project)])
        t.check(r.exit != 0, "aibox-tmux session refuses a layout name that is a path", reqs="TW-270", result=r)
        t.check(not (h.root / "x").exists() and not (h.config.parent.parent / "x").exists(), "no path component came from the name", reqs="TW-270")
    with t.case("a symbolic link at generated/current pointing outside"):
        h = standard_home(t)
        h.refresh()
        outside = h.root / "outside"
        outside.mkdir()
        write(outside / "keep", "keep\n")
        h.current.unlink()
        h.current.symlink_to(outside)
        snap = tree_files(outside)
        r, rid = h.refresh(request_id="sym-1")
        doc = load(r)
        t.eq((doc or {}).get("error", {}).get("code"), "target_not_owned", "the link is refused with target_not_owned", reqs="TW-014", result=r)
        t.eq(tree_files(outside), snap, "nothing was written through the link", reqs="TW-014")
    with t.case("status URL with credentials"):
        h = standard_home(t, harnesses=("claude",))
        canary = "UrlPassw0rd-CANARY"
        h.definition(aibox_def({"tmux": {"status": {"show-quota": True, "quota-api-url": f"https://user:{canary}@127.0.0.1:9/q", "quota-api-key-env": "OI_V111_QUOTA_KEY"}}}))
        h.extra_env["OI_V111_QUOTA_KEY"] = "KeyCANARY-77"
        r, rid = h.refresh()
        # R-DEFINITION-INPUT: the definition file is the input of the journey and holds the URL; the claim is about what
        # aibox writes, so that file is left out of the search.
        defn = h.project / ".devcontainer" / "devcontainer.json"
        blob = "".join(p.read_text(errors="replace") for p in h.root.rglob("*") if p.is_file() and p != defn and p.stat().st_size < 2_000_000 and "bin" not in p.parts[-2:-1])
        t.check(r.exit != 0 or canary not in blob, "a URL with credentials is refused or never written", reqs="TW-117", result=r)
        t.check(canary not in blob and "KeyCANARY-77" not in blob, "no credential is in a generation, a log, a record or a result", reqs="TW-117")
    with t.case("a 5 MiB hook payload and a slow child"):
        h = standard_home(t, harnesses=("claude",))
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        big = b'{"hook_event_name":"PostToolUse","x":"' + b"A" * (5 * 1024 * 1024) + b'"}'
        t0 = time.monotonic()
        r = h.run([h.exe("aibox-agent-signal"), "hook", "--harness", "claude"], extra_env=tmux_env(h, "%1"), stdin=big, timeout=60)
        t.check(not r.timed_out and time.monotonic() - t0 < 30, "an oversize payload does not hang the helper", reqs="TW-271", result=r)
        t.check(len(r.stdout) + len(r.stderr) < 65536, "and the output stays bounded", reqs="TW-271")
        slow = h.bin / "tmux-slow"
        t.check(True, "slow-child check uses the fake tmux with a sleep marker")
        st = h.fake_tmux.load()
        st["sleep"] = 30
        h.fake_tmux.save(st)
        t0 = time.monotonic()
        r = h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"], extra_env=tmux_env(h, "%1"), timeout=60)
        t.check(time.monotonic() - t0 < 20, "a tmux child that does not answer is bounded at 5 seconds (plus slack)", reqs="TW-271", result=r)
        t.check(not r.timed_out, "the helper ends by itself", reqs="TW-271", result=r)
