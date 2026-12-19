"""J-TW-16 (refresh operation), J-TW-17 (crash recovery and rollback), J-TW-18 (local record store),
J-TW-19 (local inspect_operation)."""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat

from . import mcp, seams
from .core import T, journey, tree_files, write
from .fakes import SHEBANG
from .j_generation import ID12, aibox_def
from .refresh_lib import (DIGEST, NOW, HeldLock, compare_result, flat_calls, expected_exit, fixture_result, input_digest, iso, mcp_client,
                          mcp_refresh, norm, read_record, records, standard_home)
from .sandbox import Home


def warnings_of(doc: dict | None) -> list[str]:
    return [w.get("code") if isinstance(w, dict) else w for w in (doc or {}).get("warnings", [])]


def load(r) -> dict | None:
    try:
        return json.loads(r.stdout.decode()) if r.stdout else None
    except ValueError:
        return None


def exit_check(t: T, r, doc, label: str) -> None:
    t.eq(r.exit, expected_exit(doc), f"{label}: the exit code follows operation-core OPC-020 to OPC-026", reqs="TW-273", result=r)


def only_one_json(t: T, r, label: str) -> dict | None:
    doc = load(r)
    t.check(doc is not None, f"{label}: standard output is exactly one JSON result", reqs="TW-273", result=r)
    return doc


@journey("J-TW-16", "offline", ["TW-006", "TW-014", "TW-015", "TW-016", "TW-019", "TW-020", "TW-032", "TW-190", "TW-191", "TW-192", "TW-193", "TW-194",
                                 "TW-195", "TW-198", "TW-199", "TW-200", "TW-222", "TW-229", "TW-271", "TW-273", "TW-292"])
def j16(t: T) -> None:
    """J-TW-16: TW-006, TW-014 to TW-016, TW-019, TW-020, TW-032, TW-190 to TW-195, TW-198 to TW-200, TW-222, TW-229, TW-271, TW-273.

    `refresh` through the CLI and the MCP tool for the cases of fixtures/results/refresh-*.json."""
    c = t.c
    scenario = c.fixture("scenarios/refresh-workspace.json")
    with t.case("succeeded, no change, replay (scenario tw-refresh-workspace)"):
        h = standard_home(t)
        r, rid = h.refresh("--scope", "tmux", request_id="refresh-1")
        doc = only_one_json(t, r, "first")
        compare_result(t, doc, "refresh-succeeded", h, rid, restart=False)
        exit_check(t, r, doc, "first")
        t.check(DIGEST.match((doc or {}).get("inputDigest", "")) is not None, "inputDigest is a sha256 digest", reqs="TW-191")
        t.eq(len(records(h)), 1, "the first refresh saves exactly one record", reqs="TW-222")
        t.eq((doc or {}).get("data", {}).get("rebuildRequired"), False, "rebuildRequired is false", reqs="TW-194")
        r, rid2 = h.refresh("--scope", "tmux", request_id="refresh-2")
        doc2 = only_one_json(t, r, "second")
        compare_result(t, doc2, "refresh-no-change", h, rid2, restart=False)
        exit_check(t, r, doc2, "second")
        t.eq(len(records(h)), 2, "a no_change refresh saves its record", reqs="TW-193")
        snap = tree_files(h.config)
        before_store = tree_files(h.state)
        r, _ = h.refresh("--scope", "tmux", request_id="refresh-1")
        docr = only_one_json(t, r, "replay")
        want = copy.deepcopy(doc or {})
        want["warnings"] = list(want.get("warnings", [])) + ["replayed_result"]
        t.eq(norm(docr, h, "refresh-1"), norm(want, h, "refresh-1"), "a replay returns the saved result plus the warning replayed_result", reqs="TW-198")
        compare_result(t, docr, "refresh-replayed", h, "refresh-1", restart=False)
        t.eq(tree_files(h.config), snap, "a replay has no effect", reqs="TW-198")
        nolock = lambda tr: {k: v for k, v in tr.items() if ".refresh-" not in k}
        t.eq(nolock(tree_files(h.state)), nolock(before_store), "a replay writes no record", reqs="TW-198")
        r, _ = h.refresh("--scope", "tmux", "--layout", "focus", request_id="refresh-1")
        docu = only_one_json(t, r, "reuse")
        compare_result(t, docu, "refresh-request-id-reused", h, "refresh-1", restart=None, reqs="TW-229")
        exit_check(t, r, docu, "reuse")
        t.eq(tree_files(h.config), snap, "a reused request ID changes nothing", reqs="TW-229")
        r, _ = h.refresh("--scope", "tmux", "--expected-input-digest", "sha256:" + "f" * 64, request_id="refresh-12")
        doci = only_one_json(t, r, "stale digest")
        compare_result(t, doci, "refresh-input-changed", h, "refresh-12", restart=None, reqs="TW-191")
        exit_check(t, r, doci, "stale digest")
        t.eq(tree_files(h.config), snap, "input_changed changes no file", reqs="TW-191")
        t.eq(len(records(h)), 2, "input_changed leaves no record (it fails before the lock)", reqs="TW-222")
        t.eq([s["id"] for s in scenario["steps"]], ["first", "stale"], "the scenario of the fixture has the two steps run above")
        # CLI and MCP parity: the same logical request through MCP in a sibling home with the same project path
        h2 = standard_home(t)
        h2.project = h.project
        dig = input_digest(h2)
        mdoc = mcp_refresh(h2, scope="tmux", expectedInputDigest=dig or "sha256:" + "0" * 64)
        t.check(mdoc is not None and "_protocolError" not in mdoc, "the MCP tool refresh_workspace answers", reqs="TW-190", actual=mdoc)
        if mdoc and "_protocolError" not in mdoc and doc:
            a = norm(doc, h, "refresh-1")
            b = norm(mdoc, h2, mdoc.get("requestId"))
            for d in (a, b):
                d.get("actors", {}).pop("initiator", None)
                d.pop("requestId", None)
                d["evidence"] = [e.split(":")[0] for e in d.get("evidence", [])]
            t.eq(b, a, "CLI and MCP results of the same logical request are equal except actors.initiator and requestId", reqs="TW-200")
            t.eq(mdoc.get("actors", {}).get("initiator"), "mcp", "the MCP initiator is mcp", reqs="TW-200")
            t.eq(c.validate("local-operation-result", mdoc), [], "the MCP result validates", reqs="TW-190")
            rec_a, rec_b = read_record(h, "refresh-1"), read_record(h2, mdoc.get("requestId", ""))
            if rec_a and rec_b:
                def strip(rec, rid):
                    rec = norm(rec, h, rid)
                    for k in ("operationId", "createdAt", "updatedAt"):
                        rec.pop(k, None)
                    rec.get("result", {}).get("actors", {}).pop("initiator", None)
                    rec.get("result", {}).pop("requestId", None)
                    rec.get("result", {}).pop("evidence", None)
                    return rec
                t.eq(strip(rec_b, mdoc.get("requestId")), strip(rec_a, "refresh-1"), "the records are equal except operationId, createdAt, updatedAt and result.actors.initiator", reqs="TW-200")
        cl = mcp_client(h)
        try:
            tool = next((x for x in cl.tools() if x["name"] == "refresh_workspace"), None)
            props = (tool or {}).get("inputSchema", {}).get("properties", {})
            t.check(tool is not None, "refresh_workspace is registered in the local context", reqs="TW-190")
            t.check(not ({"theme", "mode", "policy", "store", "policyPath"} & set(props)), "no request member accepts a theme, mode, policy or store", reqs=["TW-190", "TW-199"], actual=sorted(props))
            t.eq(sorted((props.get("scope") or {}).get("enum") or []), ["all", "tmux"], "the scope enum is tmux and all", reqs="TW-199")
            rep = cl.call("refresh_workspace", {"requestId": h.rid("m"), "projectRoot": str(h.project), "scope": "theme", "expectedInputDigest": "sha256:" + "0" * 64})
            t.check("error" in rep and rep["error"].get("code") == -32602, "scope theme through MCP is a protocol error -32602", reqs="TW-199", actual=rep)
        finally:
            cl.close()
        r, _ = h.refresh("--scope", "theme")
        t.eq(r.exit, 2, "scope theme on the CLI is a usage_error, exit 2 (TW-199; fixture refresh-theme-scope-refused conflicts, SD-3)", reqs="TW-199", result=r)
    with t.case("scope all"):
        h = standard_home(t)
        r, rid = h.refresh("--scope", "all", request_id="refresh-11")
        doc = only_one_json(t, r, "all")
        compare_result(t, doc, "refresh-all-theme-deferred", h, "refresh-11", restart=False, reqs="TW-199")
    with t.case("inactive integration"):
        h = standard_home(t)
        write(h.config / "tmux" / "tmux.conf", "# user file\n")
        r, rid = h.refresh(request_id="refresh-10")
        doc = only_one_json(t, r, "inactive")
        compare_result(t, doc, "refresh-managed-integration-inactive", h, "refresh-10", restart=False, reqs=["TW-016", "TW-006"])
        t.eq((h.config / "tmux" / "tmux.conf").read_text(), "# user file\n", "an existing tmux.conf is untouched", reqs="TW-015")
        started = [x for x in h.calls("tmux") if x["argv"] and any(a in ("start-server", "new-session", "new") for a in x["argv"])]
        t.eq(started, [], "no tmux server, session or container is started", reqs="TW-006")
    with t.case("tmux absent"):
        h = standard_home(t)
        h.remove_tmux()
        r, rid = h.refresh()
        doc = only_one_json(t, r, "no tmux")
        t.check(doc is not None and doc["outcome"] == "succeeded" and "reload_skipped_no_server" in warnings_of(doc), "without tmux the generation is rendered and the reload skipped (reload_skipped_no_server)", reqs="TW-006", result=r)
        t.check(h.current.is_symlink(), "the generation is stored and selected", reqs="TW-006")
    with t.case("target not owned"):
        h = standard_home(t)
        h.refresh()
        shutil.move(str(h.generated), str(h.root / "gen-moved"))
        h.generated.symlink_to(h.root / "gen-moved")
        snap = h.digest_inputs()
        r, rid = h.refresh(request_id="refresh-13")
        doc = only_one_json(t, r, "not owned")
        compare_result(t, doc, "refresh-target-not-owned", h, "refresh-13", restart=None, reqs="TW-014")
        exit_check(t, r, doc, "not owned")
        t.eq(h.digest_inputs(), snap, "a refusal leaves every file unchanged and no record", reqs="TW-014")
    with t.case("busy"):
        h = standard_home(t)
        with HeldLock(h):
            r, rid = h.refresh(request_id="refresh-15", timeout=120)
        doc = only_one_json(t, r, "busy")
        compare_result(t, doc, "refresh-busy", h, "refresh-15", restart=None, reqs="TW-192")
        exit_check(t, r, doc, "busy")
        t.check(not h.current.exists(), "a busy refresh changes nothing", reqs="TW-192")
    with t.case("outside a container"):
        h = standard_home(t)
        shutil.rmtree(h.marker_root)
        snap = h.digest_inputs()
        r, rid = h.refresh(request_id="refresh-30")
        doc = only_one_json(t, r, "outside")
        compare_result(t, doc, "refresh-outside-container", h, "refresh-30", restart=None, reqs="TW-019")
        exit_check(t, r, doc, "outside")
        t.check("feature.json" in (r.out + r.err), "the message names the missing marker file (terminal/feature.json, TW-019; the fixture names workspace-runtime.json: SD-4)", reqs="TW-019", result=r)
        t.eq(h.digest_inputs(), snap, "outside a container nothing changes (no host file, no host tmux server)", reqs="TW-019")
        t.eq(h.calls("tmux"), [], "and no tmux command ran", reqs="TW-019")
    with t.case("plugin at another version than its pin"):
        h = standard_home(t)
        h.set_pin("tmux-yank", "9" * 40)
        snap = h.digest_inputs()
        r, rid = h.refresh(request_id="refresh-31")
        doc = only_one_json(t, r, "pin")
        compare_result(t, doc, "refresh-plugin-pin-conflict", h, "refresh-31", restart=None, reqs="TW-020")
        t.check("tmux-yank" in r.out and ("d" * 40) in r.out and ("9" * 40) in r.out, "the message names the item, the pinned value and the observed value", reqs="TW-020", result=r)
        t.eq(h.digest_inputs(), snap, "a pin conflict changes nothing", reqs="TW-020")
        (h.bin / "dpkg-query").write_text(SHEBANG + "print('3.4-1', end='')\n")
        h.set_pin("tmux-yank", "d" * 40)
        r, _ = h.refresh()
        t.check(r.exit != 0 and "tmux" in r.out and "3.5a-3" in r.out and "3.4-1" in r.out, "another tmux package version than the marker's refuses the refresh and names both", reqs="TW-020", result=r)
    with t.case("--layout is invocation-only; --config"):
        h = standard_home(t)
        r, rid = h.refresh("--layout", "focus")
        doc = only_one_json(t, r, "layout")
        t.check(doc is not None and doc["outcome"] == "succeeded", "refresh --layout succeeds", reqs="TW-032", result=r)
        t.check(any("tmux.conf" in f for f in (doc or {}).get("data", {}).get("changedFiles", [])), "changedFiles lists the generation files", reqs="TW-193")
        r, _rid = h.refresh("--config", str(h.project / ".devcontainer" / "devcontainer.json"))
        t.check(r.exit == 0, "--config names the definition", reqs="TW-190", result=r)
    with t.case("reload into a running server; sessionRestartRequired"):
        h = standard_home(t)
        h.refresh()
        h.fake_tmux.start_server(session="demo", panes=("%1", "%2", "%3"), path=str(h.project))
        h.definition(aibox_def({"tmux": {"title": {"max-length": 44}}}))
        r, rid = h.refresh()
        doc = only_one_json(t, r, "live")
        t.eq((doc or {}).get("data", {}).get("sessionRestartRequired"), False, "a live setting does not set sessionRestartRequired", reqs="TW-194", result=r)
        # R-VALIDATION-SERVER: the private validation server of TW-195 is started and killed by the refresh itself; only the
        # commands for the running server count for "no pane, window or process is killed".
        calls = [" ".join(c["argv"]) for c in h.calls("tmux") if "/aibox-validate-" not in " ".join(c["argv"])]
        t.check(any("source-file" in a for a in calls), "the new generation is loaded into the running server (source-file)", reqs="TW-195")
        t.check(not any(w in a for a in calls for w in ("kill-pane", "kill-window", "respawn-pane", "kill-session", "kill-server")), "no pane, window or process is killed by the reload", reqs="TW-195")
        h.definition(aibox_def({"tmux": {"layout": "ai"}}))
        r, rid = h.refresh()
        doc = only_one_json(t, r, "layout change")
        t.eq((doc or {}).get("data", {}).get("sessionRestartRequired"), True, "a changed layout of the running plan sets sessionRestartRequired", reqs=["TW-194", "TW-277"], result=r)
        calls = [" ".join(c["argv"]) for c in h.calls("tmux")]
        t.check(not any(w in a for a in calls for w in ("kill-pane", "kill-window", "kill-session")), "a layout change kills no pane", reqs="TW-194")
    with t.case("candidate rejected by tmux"):
        # R-REJECT (READINGS.md): the fake rejects a `source-file` whose text holds the marker, which the candidate holds.
        h = standard_home(t)
        h.refresh()
        before = h.current_id()
        gens_before = sorted(p.name for p in (h.config / "aibox" / "generated").iterdir())
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        st = h.fake_tmux.load()
        st["reject_source"] = r're:@aibox_title_message_max_length .?47.?'

        h.fake_tmux.save(st)
        h.definition(aibox_def({"tmux": {"title": {"message-max-length": 47}}}))
        r, rid = h.refresh()
        doc = only_one_json(t, r, "rejected")
        t.check((doc or {}).get("outcome") == "failed" and ((doc or {}).get("error") or {}).get("code") == "invalid_input", "a candidate that the validation server rejects fails with invalid_input", reqs="TW-195", result=r)
        exit_check(t, r, doc, "rejected")
        t.eq(h.current_id(), before, "current is unchanged", reqs="TW-195")
        t.eq(sorted(p.name for p in (h.config / "aibox" / "generated").iterdir()), gens_before, "no generation directory is left", reqs="TW-195")
        flat = flat_calls(h)
        t.check(any("/aibox-validate-" in a and "start-server" in a for a in flat), "a private validation server is started", reqs="TW-195")
        t.check(not any("/aibox-validate-" not in a and "source-file" in a for a in flat), "nothing is loaded into the running server", reqs="TW-195")
    with t.case("output channel"):
        h = standard_home(t)
        # R-HUMAN (READINGS.md): the helper adds --format json itself, and a second --format is a usage error (TW-273).
        r = h.aibox(["refresh", "--project", str(h.project), "--format", "human", "--request-id", "human-1"])
        t.check(r.exit == 0 and r.out.strip() != "", "human output on standard output, exit 0", reqs="TW-273", result=r)
        r = h.aibox(["refresh", "--project", str(h.project), "--format", "json", "--no-such-flag"])
        t.eq(r.exit, 2, "an unknown flag is a usage error, exit 2", reqs="TW-273", result=r)


def make_prior_generation(t: T, h: Home) -> str | None:
    h.definition(aibox_def({"tmux": {"title": {"max-length": 51}}}))
    r, doc, _ = h.refresh_json()
    t.check(r.exit == 0, "prior generation A rendered", reqs="TW-017", result=r)
    return h.current_id()


@journey("J-TW-17", "offline", ["TW-013", "TW-017", "TW-192", "TW-196", "TW-197", "TW-198", "TW-201", "TW-226", "TW-232"])
def j17(t: T) -> None:
    """J-TW-17: TW-013, TW-017, TW-192, TW-196 to TW-198, TW-201, TW-226, TW-232.

    SIGKILL (seam) after each step of record.sequence, then refresh again; failing reload and failing restore."""
    expected_reconcile = {"validated": "failed", "authorized": "failed", "staged": "failed", "selected": "partial", "reset": "partial", "reloaded": "succeeded"}
    for step in ("validated", "authorized", "staged", "selected", "reset", "reloaded"):
        with t.case(f"kill after {step}"):
            h = standard_home(t)
            make_prior_generation(t, h)
            h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
            h.definition(aibox_def({"tmux": {"title": {"max-length": 52}}}))
            h.seam_env = seams.env(kill_after=step)
            r, rid = h.refresh(request_id="killed-1")
            t.check(r.exit in (-9, 137), f"the process was killed after {step}", reqs="TW-197", result=r)
            h.seam_env = {}
            rec = read_record(h, "killed-1")
            errs = t.c.validate("local-operation-record", rec) if rec else ["missing"]
            t.check(not errs, "the record was saved before the kill and is valid", reqs=["TW-197", "TW-232"], actual=errs)
            if rec:
                want_state = step if step in ("validated", "authorized") else "executing"
                t.eq(rec["state"], want_state, "the record is in the last confirmed state", reqs="TW-197")
                if want_state == "executing":
                    t.eq(rec.get("lastConfirmedStep"), step, "lastConfirmedStep is the last confirmed step", reqs="TW-232")
            cur = h.current_id()
            t.check(cur is None or ID12.match(cur) is not None, "no generation is half-selected", reqs="TW-013")
            r2, rid2 = h.refresh(request_id="next-1")
            doc2 = load(r2)
            t.check(doc2 is not None and doc2.get("outcome") in ("succeeded", "no_change"), "the next refresh succeeds after reconciling first", reqs="TW-197", result=r2)
            old = read_record(h, "killed-1")
            if old:
                t.eq(old["state"], expected_reconcile[step], f"the killed record is reconciled to {expected_reconcile[step]} (record.outcomes.reconciled; R-RECON)", reqs="TW-197")
                if expected_reconcile[step] == "partial":
                    t.check(bool(old.get("unknownEffects")), "partial lists the unknown effects", reqs="TW-197")
                t.eq(t.c.validate("local-operation-record", old), [], "the reconciled record validates", reqs="TW-197")
            t.check(read_record(h, "next-1") is not None, "the reconciling refresh saves its own record", reqs="TW-197")
            t.check(not any(p.name.startswith((".staging-", ".current-")) for p in h.generated.iterdir()), "no staging directory or .current-* link remains", reqs="TW-013")
    with t.case("failed reload restores the previous pointer"):
        h = standard_home(t)
        prior = make_prior_generation(t, h)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        h.definition(aibox_def({"tmux": {"title": {"max-length": 53}}}))
        h.seam_env = seams.env(fail_reload=True)
        r, rid = h.refresh(request_id="refresh-16")
        compare_result(t, load(r), "refresh-reload-failed", h, "refresh-16", restart=None, reqs="TW-196")
        t.eq(h.current_id(), prior, "the previous pointer is restored", reqs="TW-196")
        src = [x for x in flat_calls(h) if "source-file" in x]
        t.check(bool(src) and prior in src[-1], "the previous generation is loaded again", reqs="TW-196", actual=src[-2:])
        t.check(not any(w in x for x in flat_calls(h) if "/aibox-validate-" not in x for w in ("kill-session", "kill-server")), "no session is restarted as a recovery", reqs="TW-196")
        rec = read_record(h, "refresh-16")
        t.check(rec is not None and rec["state"] == "failed", "the record is failed", reqs="TW-232", actual=rec and rec.get("state"))
    with t.case("failed restore is partial"):
        h = standard_home(t)
        make_prior_generation(t, h)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        h.definition(aibox_def({"tmux": {"title": {"max-length": 54}}}))
        h.seam_env = seams.env(fail_reload=True, fail_restore=True)
        r, rid = h.refresh(request_id="refresh-4")
        doc = load(r)
        compare_result(t, doc, "refresh-partial", h, "refresh-4", restart=None, reqs="TW-196")
        exit_check(t, r, doc, "partial")
        rec = read_record(h, "refresh-4")
        t.check(rec is not None and rec["state"] == "partial" and rec.get("lastConfirmedStep") in ("restored", "selected"), "the record is partial with lastConfirmedStep restored or selected", reqs="TW-232", actual=rec and (rec["state"], rec.get("lastConfirmedStep")))
        t.check(bool(rec and rec.get("unknownEffects")), "partial carries unknownEffects", reqs="TW-196")
    with t.case("reset commands (TW-201) precede the new generation"):
        h = standard_home(t)
        make_prior_generation(t, h)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        h.definition(aibox_def({"tmux": {"title": {"max-length": 55}}}))
        n0 = len(h.calls("tmux"))
        r, rid = h.refresh()
        flat = flat_calls(h, n0)
        i_src = max([i for i, s in enumerate(flat) if "source-file" in s] or [-1])
        i_unbind = min([i for i, s in enumerate(flat) if "unbind-key" in s] or [10**6])
        t.check(i_unbind < i_src, "unbind-key commands precede the source-file of the new generation", reqs="TW-201", actual=flat[:6])
        t.check(any("set-hook" in s and "-gu" in s and "pane-died" in s for s in flat), "the reset removes pane-died[90]", reqs="TW-201")
        t.check(any(("set-option -gu" in s or "set -gu" in s) for s in flat), "the reset unsets the options of the previous generation", reqs="TW-201")
        t.check(any("unbind-key -a -T aibox_layouts" in s for s in flat), "the reset empties the aibox_layouts table", reqs="TW-201")
        rec = read_record(h, rid)
        t.check(bool(rec) and any(e.get("action") == "reset" for e in rec.get("completedEffects", [])), "the effect reset is recorded", reqs="TW-201", actual=rec and rec.get("completedEffects"))


def make_record(template: dict, *, op: str, state: str, step: str, updated: float, root: str = "/ROOT") -> dict:
    rec = copy.deepcopy(template)
    rec["operationId"] = op
    rec["state"] = state
    rec["lastConfirmedStep"] = step
    rec["projectRoot"] = root
    rec["configPath"] = root + "/.devcontainer/devcontainer.json"
    rec["createdAt"] = iso(updated - 2)
    rec["updatedAt"] = iso(updated)
    rec["requestFingerprint"] = "sha256:" + (op.encode().hex() * 8)[:64].ljust(64, "0")
    if "result" in rec:
        rec["result"]["requestId"] = op
        rec["result"]["evidence"] = [f"operation-record:{op}"]
    return rec


def record_for_state(t: T, state: str, op: str, updated: float) -> dict:
    c = t.c
    if state == "succeeded":
        return make_record(c.fixture("store/record-refresh-succeeded.json"), op=op, state="succeeded", step="reloaded", updated=updated)
    if state == "no_change":
        return make_record(c.fixture("store/record-refresh-no-change.json"), op=op, state="no_change", step="authorized", updated=updated)
    if state == "partial":
        return make_record(c.fixture("store/record-refresh-partial.json"), op=op, state="partial", step="restored", updated=updated)
    if state in ("executing", "validated", "authorized"):
        rec = make_record(c.fixture("store/record-refresh-executing.json"), op=op, state=state,
                          step={"executing": "staged", "validated": "validated", "authorized": "authorized"}[state], updated=updated)
        if state != "executing":
            rec["completedEffects"], rec["unknownEffects"] = [], []
        return rec
    base = make_record(c.fixture("store/record-refresh-no-change.json"), op=op, state=state, step="validated" if state == "refused" else "authorized", updated=updated)
    base["result"] = {"schemaVersion": "aibox.operation-result/v1", "operation": "refresh_workspace", "requestId": op, "actors": {"initiator": "cli", "executor": "aibox"},
                      "outcome": state, "changedResources": [], "warnings": [], "evidence": [],
                      "error": {"code": "invalid_input", "category": "invalid_input", "message": "x", "retryable": False, "nextAction": "edit_configuration"}}
    base["completedEffects"], base["unknownEffects"] = [], []
    return base


def plant_retention(t: T, h: Home, case: dict, now: float) -> None:
    store = h.local_store
    (store / "tombstones").mkdir(parents=True, exist_ok=True)
    os.chmod(store, 0o700)
    os.chmod(store / "tombstones", 0o700)
    for f in case["files"]:
        stem = f["name"][:-5] if f["name"].endswith(".json") else f["name"]
        updated = now - f["ageDays"] * 86400
        if f["kind"] == "record":
            rec = record_for_state(t, f["state"], stem, updated)
            errs = t.c.validate("local-operation-record", rec)
            if errs:
                t.check(False, f"planted record {f['name']} validates (suite self-check)", reqs="TW-228", actual=errs)
            write(store / f["name"], json.dumps(rec), 0o600)
        elif f["kind"] == "tombstone":
            tb = copy.deepcopy(t.c.fixture("store/tombstone.example.json"))
            tb["operationId"] = stem
            tb["deletedAt"] = iso(updated)
            tb["originalUpdatedAt"] = iso(updated - 30 * 86400)
            write(store / "tombstones" / f["name"], json.dumps(tb), 0o600)
        else:
            write(store / f["name"], "stray\n", 0o600)


@journey("J-TW-18", "offline", ["TW-220", "TW-221", "TW-222", "TW-228", "TW-229", "TW-230", "TW-232", "TW-233"])
def j18(t: T) -> None:
    """J-TW-18: TW-220 to TW-222, TW-228 to TW-230, TW-232, TW-233.

    Record layout and permissions, only refresh writes records, the retention cases with an injected clock, the
    tombstone request-ID rule and an unusable store."""
    c = t.c
    with t.case("record layout and writers"):
        h = standard_home(t)
        h.refresh(request_id="rec-1")
        rec = read_record(h, "rec-1")
        t.check(rec is not None, "the record is the file <operationId>.json in local-operations/", reqs=["TW-220", "TW-229"])
        if rec:
            t.eq(c.validate("local-operation-record", rec), [], "the record validates against local-operation-record.schema.json", reqs="TW-221")
            t.eq((rec["state"], rec.get("lastConfirmedStep")), ("succeeded", "selected"), "succeeded without a server ends at selected", reqs="TW-232")
            t.eq(rec["projectRoot"], str(h.project), "projectRoot is the canonical project root", reqs="TW-221")
            t.eq(rec["operationId"], "rec-1", "operationId is the request ID", reqs="TW-229")
        t.eq(stat.S_IMODE(h.local_store.stat().st_mode), 0o700, "the directory is mode 0700", reqs="TW-220")
        t.check(all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in records(h)), "record files are mode 0600", reqs="TW-220")
        t.check(all(p.stat().st_uid == os.geteuid() for p in records(h)), "owned by the effective user", reqs="TW-220")
        t.check(not h.operator_store.exists(), "the operator store directory is not created or used", reqs="TW-220")
        def snap():
            return {k: v for k, v in tree_files(h.state).items() if "session.log" not in k and ".lock" not in k and "/logs" not in k and k != "aibox/logs"}  # R-LOGDIR: the log writer makes aibox/logs; the claim is about records
        before = snap()
        h.cli(["inspect"])
        h.cli(["logs", "--context", "local", "--source", "session"])
        h.cli(["operation", "status", "rec-1", "--context", "local"])
        h.run([h.exe("aibox-tmux"), "plan", "--project", str(h.project), "--format", "json"])
        h.run([h.exe("aibox-tmux"), "keys", "--format", "json"])
        h.run([h.exe("aibox-status"), "--once"])
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"], extra_env={"TMUX": f"{h.home}/.tmux/aibox.sock,1,0", "TMUX_PANE": "%1"})
        t.eq(snap(), before, "inspect_workspace, read_logs, inspect_operation and the helpers write no record", reqs="TW-222")
        h.refresh("--layout", "nope", request_id="rec-bad")
        t.check(read_record(h, "rec-bad") is None, "a request that fails before the lock leaves no record", reqs="TW-222")
        h.refresh(request_id="rec-nc")
        rec = read_record(h, "rec-nc")
        t.check(rec is not None and rec["state"] == "no_change" and rec.get("lastConfirmedStep") == "authorized", "no_change ends in no_change with lastConfirmedStep authorized", reqs="TW-232", actual=rec and (rec["state"], rec.get("lastConfirmedStep")))
        for n in sorted(os.listdir(c.spec / "fixtures/store/invalid")):
            doc = c.json("fixtures/store/invalid/" + n)
            schema = "local-tombstone" if n.startswith("tombstone") else "local-operation-record"
            t.check(bool(c.validate(schema, doc)), f"{n} is rejected by its schema", reqs=["TW-221", "TW-233"])
    with t.case("files that do not validate are never deleted"):
        h = standard_home(t)
        store = h.local_store
        (store / "tombstones").mkdir(parents=True)
        os.chmod(store, 0o700)
        names = []
        for n in sorted(os.listdir(c.spec / "fixtures/store/invalid")):
            if n.startswith("record"):
                write(store / f"inv-{n}", json.dumps(c.json("fixtures/store/invalid/" + n)), 0o600)
                names.append(f"inv-{n}")
        h.seam_env = seams.env(now=NOW + 1000 * 86400)
        h.refresh()
        t.eq(sorted(n for n in names if not (store / n).exists()), [], "files that do not validate are never deleted by the retention", reqs="TW-228")
    for case in c.fixture("store/retention-case.json")["cases"]:
        with t.case(f"retention {case['id']}"):
            h = standard_home(t)
            plant_retention(t, h, case, NOW)
            h.seam_env = seams.env(now=NOW)
            r, rid = h.refresh(request_id="ret-run")
            t.check(r.exit == 0, "the refresh that runs the retention succeeds", reqs="TW-228", result=r)
            store = h.local_store
            left = set()
            for p in store.rglob("*"):
                if p.is_file() and ".lock" not in p.name and p.name != "ret-run.json":
                    left.add(str(p.relative_to(store)))
            remaining = set(case["remaining"])
            t.eq(sorted(left - remaining)[:6], [], "no file beyond `remaining` exists", reqs=["TW-228", "TW-233"])
            t.eq(sorted(remaining - left)[:6], [], "every file of `remaining` exists (nothing else deleted, a stray file kept)", reqs="TW-228")
            gone = set()
            for f in case["files"]:
                loc = store / f["name"] if f["kind"] != "tombstone" else store / "tombstones" / f["name"]
                if f["kind"] != "stray" and not loc.exists():
                    gone.add(f["name"])
            t.eq(sorted(gone), sorted(case["expectedDeleted"]), "the deleted files equal expectedDeleted", reqs="TW-228")
            tombs = {p.name for p in (store / "tombstones").glob("*.json")}
            t.check(set(case["expectedTombstones"]) <= tombs, "the tombstones of expectedTombstones were created first", reqs="TW-233", actual=sorted(set(case["expectedTombstones"]) - tombs))
            for n in sorted(set(case["expectedTombstones"]) & tombs)[:5]:
                t.eq(c.validate("local-tombstone", json.loads((store / "tombstones" / n).read_text())), [], f"tombstone {n} validates", reqs="TW-233")
            if case["id"].startswith("cap"):
                t.eq(len(case["expectedDeleted"]), 100, "the second case deletes exactly the 100 oldest files", reqs="TW-228")
    with t.case("a tombstone keeps a request ID reserved"):
        h = standard_home(t)
        (h.local_store / "tombstones").mkdir(parents=True)
        for d in (h.local_store.parent, h.local_store, h.local_store / "tombstones"):
            os.chmod(d, 0o700)  # R-STOREMODE: every directory of the store is 0700 (TW-220); mkdir leaves the umask mode
        tb = copy.deepcopy(c.fixture("store/tombstone.example.json"))
        tb["operationId"] = "refresh-1"
        write(h.local_store / "tombstones" / "refresh-1.json", json.dumps(tb), 0o600)
        r, rid = h.refresh(request_id="refresh-1")
        compare_result(t, load(r), "refresh-request-id-reused-tombstone", h, "refresh-1", restart=None, reqs=["TW-228", "TW-229"])
    for label, prep in (("symbolic link", "link"), ("a regular file", "file"), ("mode 0755", "mode")):
        with t.case(f"unusable store: {label}"):
            h = standard_home(t)
            (h.state / "aibox").mkdir(parents=True, exist_ok=True)
            if prep == "link":
                other = h.root / "elsewhere"
                other.mkdir(mode=0o700)
                h.local_store.symlink_to(other)
            elif prep == "file":
                write(h.local_store, "not a directory")
            else:
                h.local_store.mkdir(mode=0o755)
                os.chmod(h.local_store, 0o755)
            snap_cfg = tree_files(h.config)
            r, rid = h.refresh()
            doc = load(r)
            t.check(doc is not None and doc.get("error", {}).get("code") == "operation_record_unavailable", "refresh refuses with operation_record_unavailable", reqs="TW-230", result=r)
            t.eq(r.exit, 5, "exit 5 (operation-core)", reqs="TW-230", result=r)
            t.eq(tree_files(h.config), snap_cfg, "before any change", reqs="TW-230")
    with t.case("unwritable store"):
        h = standard_home(t)
        h.refresh()
        os.chmod(h.local_store, 0o500)
        try:
            h.drop_privileges()
            snap_cfg = tree_files(h.config)
            r, rid = h.refresh()
            t.check((load(r) or {}).get("error", {}).get("code") == "operation_record_unavailable", "an unwritable store refuses with operation_record_unavailable", reqs="TW-230", result=r)
            t.eq(tree_files(h.config), snap_cfg, "before any change", reqs="TW-230")
        finally:
            os.chmod(h.local_store, 0o700)
    with t.case("a 2 MiB file in the store"):
        h = standard_home(t)
        h.refresh(request_id="big-base")
        write(h.local_store / "big-1.json", "x" * (2 * 1024 * 1024), 0o600)
        r, _ = h.cli(["operation", "status", "big-1", "--context", "local"])
        err = (load(r) or {}).get("error", {}).get("code")
        t.check(err in ("operation_record_unavailable", "unknown_operation"), "an oversize record is refused, never returned (R-BOUND)", reqs=["TW-221", "TW-271"], result=r)
        r, rid = h.refresh()
        t.check(r.exit == 0, "a refresh is not prevented by a stray oversize file", reqs="TW-228", result=r)
        t.check((h.local_store / "big-1.json").exists(), "and the stray file is never deleted", reqs="TW-228")


def inspect_cli(h: Home, op: str, extra=None):
    extra = list(extra or [])
    rid = None
    if "--request-id" in extra:  # R-RID: h.cli adds the request ID itself; a second one is a usage error
        k = extra.index("--request-id")
        rid = extra[k + 1]
        del extra[k:k + 2]
    return h.cli(["operation", "status", op, "--context", "local"], request_id=rid, extra=extra)


def inspect_mcp(h: Home, op: str) -> dict | None:
    cl = mcp_client(h)
    try:
        return mcp.structured(cl.call("inspect_operation", {"requestId": h.rid("mi"), "projectRoot": str(h.project), "operationId": op}))
    finally:
        cl.close()


EXACT = ["operationId", "originalOperation", "state", "lastConfirmedStep", "completedEffects", "unknownEffects", "nextAction"]


@journey("J-TW-19", "offline", ["TW-220", "TW-223", "TW-224", "TW-225", "TW-226", "TW-227", "TW-230", "TW-273"])
def j19(t: T) -> None:
    """J-TW-19: TW-220, TW-223 to TW-227, TW-230, TW-273.

    `aibox operation status ID --context local` and the MCP tool on records made by refresh (succeeded, no change,
    partial, executing with a free and a held lock), an ID of another root, an absent ID and an ID of the operator store."""
    c = t.c
    h = standard_home(t)
    h.refresh(request_id="ins-ok")
    h.refresh(request_id="ins-nc")
    h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
    h.definition(aibox_def({"tmux": {"title": {"max-length": 47}}}))
    h.seam_env = seams.env(fail_reload=True, fail_restore=True)
    h.refresh(request_id="ins-partial")
    h.seam_env = {}
    h.fake_tmux.stop_server()
    h.definition(aibox_def({"tmux": {"title": {"max-length": 46}}}))
    h.seam_env = seams.env(kill_after="staged")
    h.refresh(request_id="ins-exec")
    h.seam_env = {}

    def view():
        return {k: v for k, v in tree_files(h.root).items() if ".lock" not in k and "calls.jsonl" not in k}
    snap = view()
    for op, state, nxt in (("ins-ok", "succeeded", "none"), ("ins-nc", "no_change", "none"), ("ins-partial", "partial", "manual_recovery"), ("ins-exec", "executing", "manual_recovery")):
        for via in ("cli", "mcp"):
            with t.case(f"{op} via {via}"):
                if via == "cli":
                    r, rid = inspect_cli(h, op)
                    doc = load(r)
                    exit_check(t, r, doc, op)
                else:
                    doc = inspect_mcp(h, op)
                t.check(doc is not None and doc.get("outcome") == "succeeded", "the inspection succeeds", reqs="TW-224", actual=doc)
                if not doc:
                    continue
                d = doc.get("data", {})
                t.eq(sorted(d), sorted(EXACT), "data has exactly the members of the operation-core payload", reqs="TW-224")
                t.eq(d.get("state"), state, "the state is the record's", reqs="TW-226")
                t.eq(d.get("nextAction"), nxt, "nextAction follows TW-227", reqs="TW-227")
                t.eq(doc.get("target", {}).get("scope"), "local", "target.scope is local", reqs="TW-224")
                t.eq(doc.get("evidence"), [], "evidence is empty", reqs="TW-224")
                t.eq(c.validate("local-operation-result", doc), [], "the result validates against local-operation-result.schema.json", reqs="TW-224")
                rec = read_record(h, op)
                if rec:
                    t.eq(d.get("completedEffects"), rec.get("completedEffects"), "completedEffects are the record's, verbatim", reqs="TW-226")
                    t.eq(d.get("unknownEffects"), rec.get("unknownEffects"), "unknownEffects are the record's, verbatim", reqs="TW-226")
                    t.check(all(e.get("status") == "unknown" for e in d.get("unknownEffects", [])), "an unknown effect keeps the status unknown", reqs="TW-226")
    with t.case("a held lock means in progress"):
        with HeldLock(h):
            r, rid = inspect_cli(h, "ins-exec")
            t.eq((load(r) or {}).get("data", {}).get("nextAction"), "inspect_operation", "a non-terminal record whose lock is held has nextAction inspect_operation", reqs="TW-227", result=r)
    with t.case("fixtures"):
        r, rid = inspect_cli(h, "no-such-op", ["--request-id", "insp-4"])
        doc = load(r)
        compare_result(t, doc, "inspect-operation-unknown", h, "insp-4", restart=None, reqs="TW-225")
        exit_check(t, r, doc, "unknown")
        shape = fixture_result(t, "inspect-operation-succeeded")
        r, rid = inspect_cli(h, "ins-ok", ["--request-id", "insp-1"])
        a, b = norm(load(r) or {}, h, "insp-1"), norm(shape, None, shape["requestId"])
        for d in (a, b):
            for k in ("lastConfirmedStep", "completedEffects", "unknownEffects", "operationId"):
                d.get("data", {}).pop(k, None)
            d.pop("requestId", None)
            d.pop("schemaVersion", None)
            d.get("actors", {}).pop("initiator", None)  # the fixture is the MCP answer, this call is the CLI (parity is checked in J-TW-20)
        t.eq(a, b, "the succeeded inspection equals inspect-operation-succeeded.json except the effects and the step (R-INSPECT, SD-5)", reqs="TW-224")
    rec = read_record(h, "ins-ok")
    if rec is None:
        t.check(False, "refresh saved the record ins-ok that the remaining cases copy", reqs="TW-220")
        return
    with t.case("another root and an absent ID give the same result"):
        other = copy.deepcopy(rec)
        other.update({"operationId": "other-root-1", "projectRoot": "/some/other/root", "configPath": "/some/other/root/.devcontainer/devcontainer.json"})
        other["result"]["requestId"] = "other-root-1"
        other["result"]["evidence"] = ["operation-record:other-root-1"]
        write(h.local_store / "other-root-1.json", json.dumps(other), 0o600)
        r1, _ = inspect_cli(h, "other-root-1", ["--request-id", "same-1"])
        r2, _ = inspect_cli(h, "never-existed", ["--request-id", "same-1"])
        a, b = load(r1) or {}, load(r2) or {}
        t.eq(a.get("error", {}).get("code"), "unknown_operation", "another project root's ID is unknown_operation", reqs="TW-225", result=r1)
        t.eq(norm(a, h, "same-1"), norm(b, h, "same-1"), "the same result for an absent ID and for another root (existence is not disclosed)", reqs="TW-225")
        t.eq(r1.exit, 2, "unknown_operation exits 2 (invalid_input)", reqs="TW-273", result=r1)
        t.eq((inspect_mcp(h, "other-root-1") or {}).get("error", {}).get("code"), "unknown_operation", "also through MCP", reqs="TW-225")
    with t.case("an ID that exists only in the operator store"):
        h.operator_store.mkdir(parents=True, exist_ok=True)
        os.chmod(h.operator_store, 0o700)
        op_rec = copy.deepcopy(rec)
        op_rec["operationId"] = "op-only-1"
        write(h.operator_store / "op-only-1.json", json.dumps(op_rec), 0o600)
        r, _ = inspect_cli(h, "op-only-1")
        t.eq((load(r) or {}).get("error", {}).get("code"), "unknown_operation", "a record of the operator store is unknown_operation in the local context", reqs=["TW-223", "TW-220"], result=r)
        r, _ = h.cli(["operation", "status", "ins-ok", "--context", "local", "--policy", "/nonexistent/policy.json"])
        t.eq(r.exit, 2, "--policy together with --context local is a usage_error (exit 2)", reqs="TW-223", result=r)
        t.check(not (h.operator_store / "ins-ok.json").exists(), "no local record is written to the operator store", reqs="TW-223")
    after = view()
    changed = {k for k, v in after.items() if k in snap and v != snap[k]}
    t.eq(sorted(changed), [], "no file, record or tmux state changes by an inspection", reqs="TW-226")
    with t.case("an unreadable store and an absent directory"):
        h2 = standard_home(t)
        h2.refresh(request_id="un-1")
        os.chmod(h2.local_store, 0o000)
        try:
            h2.drop_privileges()
            r, _ = inspect_cli(h2, "un-1")
            t.eq((load(r) or {}).get("error", {}).get("code"), "operation_record_unavailable", "an unreadable store gives operation_record_unavailable", reqs="TW-230", result=r)
        finally:
            os.chmod(h2.local_store, 0o700)
        h3 = standard_home(t)
        r, _ = inspect_cli(h3, "anything")
        t.eq((load(r) or {}).get("error", {}).get("code"), "unknown_operation", "an absent directory gives unknown_operation", reqs="TW-230", result=r)
