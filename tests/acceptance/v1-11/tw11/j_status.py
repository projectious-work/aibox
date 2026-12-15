"""J-TW-09 (collectors, plugin JSON, providers)."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import evaluator, seams
from .core import T, journey, new_canary, scan_tree, write
from .httpfake import StatusServer
from .j_generation import aibox_def
from .j_render import render_home
from .sandbox import Home

NOW = 1_800_000_000
MEMBERS = ["name", "value", "health", "icon", "degraded"]
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def proc_tree(root: Path, procs: list[tuple[int, str, int]], *, oom_kill: int | None = 0, uptime: float = 7200.0, cgroup: bool = True) -> Path:
    """A fake /proc and cgroup tree: procs is (pid, comm, threads)."""
    (root / "proc").mkdir(parents=True, exist_ok=True)
    for pid, comm, threads in procs:
        d = root / "proc" / str(pid)
        d.mkdir(exist_ok=True)
        (d / "comm").write_text(comm + "\n")
        (d / "cmdline").write_bytes(comm.encode("utf-8", "replace") + b"\0")
        (d / "status").write_text(f"Name:\t{comm[:15]}\nPid:\t{pid}\nThreads:\t{threads}\n")
        (d / "stat").write_text(f"{pid} ({comm[:15]}) S 1 {pid} {pid} 0 -1 0 0 0 0 0 0 0 0 0 20 0 {threads} 0 1 0 0\n")
    (root / "proc" / "uptime").write_text(f"{uptime:.2f} 100.00\n")
    (root / "proc" / "loadavg").write_text("0.10 0.20 0.30 1/100 1\n")
    (root / "proc" / "meminfo").write_text("MemTotal: 1000000 kB\nMemFree: 500000 kB\nMemAvailable: 600000 kB\n")
    if cgroup:
        cg = root / "sys" / "fs" / "cgroup"
        cg.mkdir(parents=True, exist_ok=True)
        if oom_kill is not None:
            (cg / "memory.events").write_text(f"low 0\nhigh 0\nmax 0\noom {oom_kill}\noom_kill {oom_kill}\n")
        (cg / "memory.current").write_text("123456\n")
        (cg / "pids.current").write_text(f"{len(procs)}\n")
    return root


def plugin_json(t: T, h: Home, name: str, *, timeout=20):
    r = h.run([h.exe("aibox-status"), "--plugin-json", name], timeout=timeout)
    try:
        return r, json.loads(r.stdout.decode("utf-8"))
    except ValueError:
        return r, None


def check_shape(t: T, r, doc, label: str, reqs=("TW-113",)) -> bool:
    ok = isinstance(doc, dict) and set(MEMBERS) <= set(doc) and isinstance(doc.get("degraded"), bool) \
        and all(isinstance(doc[k], str) for k in MEMBERS if k != "degraded") and doc.get("health") in ("ok", "info", "warning", "error")
    t.check(ok and r.exit == 0, f"{label}: one JSON object with the pluginJson members, every value a string except degraded", reqs=list(reqs), result=r)
    return ok


@journey("J-TW-09", "offline", ["TW-112", "TW-113", "TW-114", "TW-116", "TW-117", "TW-118", "TW-119"])
def j09(t: T) -> None:
    """J-TW-09: TW-112 to TW-114, TW-116 to TW-119.

    `aibox-status --plugin-json` for each collector against a fake /proc and cgroup tree (seam), with normal,
    missing, huge and hostile inputs; a local HTTP fake for provider status and the quota variable."""
    # -- normal
    with t.case("normal"):
        h = Home(t)
        root = proc_tree(t.tmp("proc"), [(1, "init", 1), (7, "bash", 3), (8, "claude", 4), (9, "codex", 5), (10, "gemini", 2), (11, "sleep", 1), (12, "vim", 3)], oom_kill=4)
        h.seam_env = seams.env(proc_root=root, now=NOW)
        logs = h.state / "aibox" / "logs"
        ts = lambda d: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - d))
        write(logs / "aibox.log", "".join(json.dumps({"schemaVersion": "aibox.log-event/v1", "timestamp": ts(60 + i), "severity": s, "event": "x", "component": "c", "requestId": "r", "sequence": i}) + "\n"
                                           for i, s in enumerate(["error", "warn", "info"])))
        write(logs / "session.log", json.dumps({"schemaVersion": "aibox.log-event/v1", "timestamp": ts(30), "severity": "error", "event": "status.collector_failed", "component": "aibox-tmux", "requestId": "s", "sequence": 0}) + "\n")
        r, doc = plugin_json(t, h, "aibox_oom")
        if check_shape(t, r, doc, "aibox_oom"):
            t.check("4" in doc["value"], "aibox_oom reports the oom_kill count of memory.events", reqs="TW-112", actual=doc)
            t.check(doc["health"] in ("warning", "error"), "a non-zero OOM count is not ok", reqs="TW-112", actual=doc)
        r, doc = plugin_json(t, h, "aibox_proc")
        if check_shape(t, r, doc, "aibox_proc"):
            t.check("7" in doc["value"] and "19" in doc["value"], "aibox_proc shows 7 processes and 19 threads (R-ARITH: 1+3+4+5+2+1+3)", reqs="TW-112", actual=doc)
        r, doc = plugin_json(t, h, "aibox_ai")
        if check_shape(t, r, doc, "aibox_ai"):
            t.check("3" in doc["value"], "aibox_ai counts the three agent process families", reqs="TW-112", actual=doc)
        r, doc = plugin_json(t, h, "aibox_log")
        if check_shape(t, r, doc, "aibox_log"):
            t.check("3" in doc["value"], "aibox_log counts the error and warning events of aibox.log and session.log", reqs="TW-112", actual=doc)
        for name in ("aibox_mcp", "aibox_mig"):  # R-SD10: not shipped; an unknown collector is a usage error
            r = h.run([h.exe("aibox-status"), "--plugin-json", name])
            t.eq(r.exit, 2, f"{name} is not a collector of this version (R-SD10)", reqs="TW-113", result=r)
        r = h.run([h.exe("aibox-status"), "--once"])
        t.check(r.exit == 0, "--once exits 0", reqs="TW-112", result=r)
    # -- missing inputs are `unavailable`, never 0
    with t.case("missing"):
        h = Home(t)
        root = proc_tree(t.tmp("proc-missing"), [], oom_kill=None, cgroup=False)
        h.seam_env = seams.env(proc_root=root, now=NOW)
        for name in ("aibox_oom", "aibox_log"):
            r, doc = plugin_json(t, h, name)
            if check_shape(t, r, doc, name):
                t.eq(doc["value"], "unavailable", f"{name}: an unreadable input gives the value unavailable, never 0", reqs="TW-113", result=r)
        h2 = Home(t)
        h2.seam_env = seams.env(proc_root=t.tmp("proc-none"), now=NOW)  # no proc/ at all
        for name in ("aibox_proc", "aibox_ai", "aibox_oom"):
            r, doc = plugin_json(t, h2, name)
            if check_shape(t, r, doc, name + " (no /proc)"):
                t.eq(doc["value"], "unavailable", f"{name}: no /proc gives unavailable", reqs="TW-113", result=r)
    # -- huge: 5000 processes, 100 KiB lines
    with t.case("huge"):
        h = Home(t)
        procs = [(i, f"p{i}", 1) for i in range(1, 5001)]
        root = proc_tree(t.tmp("proc-huge"), procs, oom_kill=0)
        write(root / "sys" / "fs" / "cgroup" / "memory.events", "oom_kill 0\n" + "x" * 102400 + "\n")
        h.seam_env = seams.env(proc_root=root, now=NOW)
        write(h.state / "aibox" / "logs" / "aibox.log", ("y" * 102400 + "\n") * 3)
        for name in ("aibox_proc", "aibox_ai", "aibox_oom", "aibox_log"):
            t0 = time.monotonic()
            r, doc = plugin_json(t, h, name, timeout=30)
            dt = time.monotonic() - t0
            check_shape(t, r, doc, f"{name} (5000 processes)")
            t.check(dt < 2.0, f"{name} finishes within 2 seconds", reqs="TW-114", actual=f"{dt:.2f}s")
            t.check(len(r.stdout) < 4096, f"{name} output is bounded", reqs="TW-118", actual=len(r.stdout))
    # -- hostile
    with t.case("hostile"):
        h = Home(t)
        marker = h.root / "X"
        hostile = [(1, "init", 1), (2, "evil\x1b[31m#(touch %s)\x07claude" % marker, 2), (3, "#{@aibox_attention_task}" + "z" * 200, 1), (4, "claude", 1)]
        root = proc_tree(t.tmp("proc-evil"), hostile, oom_kill=1)
        h.seam_env = seams.env(proc_root=root, now=NOW)
        write(h.state / "aibox" / "logs" / "aibox.log", json.dumps({"schemaVersion": "aibox.log-event/v1", "timestamp": "2026-01-01T00:00:00Z", "severity": "error", "event": "#(touch %s)" % marker, "component": "\x1b]0;x\x07", "requestId": "r", "sequence": 0}) + "\n")
        for name in ("aibox_oom", "aibox_proc", "aibox_ai", "aibox_log"):
            r, doc = plugin_json(t, h, name)
            if check_shape(t, r, doc, f"{name} (hostile)"):
                blob = json.dumps(doc, ensure_ascii=False)
                t.check(not CTRL.search("".join(str(v) for v in doc.values() if isinstance(v, str))), f"{name}: no control character in any value", reqs="TW-118", actual=blob[:200])
                t.check(len(doc["value"]) <= 64, f"{name}: value is cut at 64 characters", reqs="TW-118", actual=len(doc["value"]))
                t.check("#(" not in doc["value"] and "#{" not in doc["value"], f"{name}: no raw tmux format text (# is doubled)", reqs="TW-118", actual=doc["value"])
        t.check(not marker.exists(), "no value was run as a command", reqs="TW-118")
    # -- network: off by default, on per segment, one poll per TTL, unknown on failure, credentials
    srv = StatusServer("ok")
    try:
        with t.case("providers off by default"):
            h = render_home(t, {}, name="demo")
            if h:
                ev = evaluator.evaluate((h.generation_dir() / "tmux" / "tmux.conf").read_text())
                h.fake_tmux.start_server(global_options=ev.options)
                h.seam_env = seams.env(proc_root=proc_tree(t.tmp("proc-net"), [(1, "init", 1)]), now=NOW)
                for args in (["--once"], ["--plugin-json", "aibox_ai"], ["list", "right", "datetime,git,cpu"]):
                    h.run([h.exe("aibox-status"), *args])
                t.eq(srv.requests, [], "with every network segment off no connection is opened", reqs=["TW-116", "TW-119"])
        with t.case("provider on"):
            ws = {"tmux": {"status": {"model_providers": {"enabled": True, "cache-ttl-seconds": 300, "timeout-seconds": 3,
                                                          "providers": [{"provider": "openai", "status-url": srv.url}]}}}}
            h = render_home(t, ws, name="demo")
            if h:
                ev = evaluator.evaluate((h.generation_dir() / "tmux" / "tmux.conf").read_text())
                h.fake_tmux.start_server(global_options=ev.options)
                h.seam_env = seams.env(proc_root=proc_tree(t.tmp("proc-net2"), [(1, "init", 1)]), now=NOW)
                r, doc = plugin_json(t, h, "modelstatus_openai")
                check_shape(t, r, doc, "modelstatus_openai")
                t.eq(len(srv.requests), 1, "with the provider on exactly one poll of its status-url", reqs="TW-116")
                plugin_json(t, h, "modelstatus_openai")
                t.eq(len(srv.requests), 1, "at most one poll per cache-ttl-seconds", reqs="TW-116")
                srv2 = StatusServer("fail")
                try:
                    ws2 = {"tmux": {"status": {"model_providers": {"enabled": True, "providers": [{"provider": "openai", "status-url": srv2.url}]}}}}
                    h2 = render_home(t, ws2, name="demo")
                    if h2:
                        ev2 = evaluator.evaluate((h2.generation_dir() / "tmux" / "tmux.conf").read_text())
                        h2.fake_tmux.start_server(global_options=ev2.options)
                        h2.seam_env = h.seam_env
                        r, doc = plugin_json(t, h2, "modelstatus_openai")
                        if check_shape(t, r, doc, "failed poll"):
                            t.check("unknown" in doc["value"].lower() and doc["health"] != "ok", "a failed poll shows unknown and never ok", reqs="TW-116", actual=doc)
                finally:
                    srv2.close()
        with t.case("quota credential"):
            canary = new_canary()
            ws = {"tmux": {"status": {"model_providers": {"enabled": True, "providers": [{"provider": "anthropic", "status-url": srv.url, "show-quota": True, "quota-api-key-env": "OI_V111_QUOTA_KEY"}]}}}}
            h = render_home(t, ws, name="demo")
            if h:
                ev = evaluator.evaluate((h.generation_dir() / "tmux" / "tmux.conf").read_text())
                h.fake_tmux.start_server(global_options=ev.options)
                trace = h.root / "trace.jsonl"
                h.seam_env = seams.env(proc_root=proc_tree(t.tmp("proc-q"), [(1, "init", 1)]), now=NOW, trace=trace)
                r = h.run([h.exe("aibox-status"), "--plugin-json", "modelstatus_anthropic"], extra_env={"OI_V111_QUOTA_KEY": canary})
                t.check(canary not in r.out and canary not in r.err, "the credential value never appears in the output", reqs="TW-117", result=r)
                h.run([h.exe("aibox-status"), "list", "right", "modelstatus_anthropic"], extra_env={"OI_V111_QUOTA_KEY": canary})
                hits = scan_tree(h.root, [canary])
                t.eq(hits, [], "the credential value is in no file (generation, cache, log, state)", reqs="TW-117")
                # R-QUOTA-PLUGIN (READINGS.md): quota polling and its `unavailable` display belong to the vendored powerkit plugin; aibox-status
                # serves the provider status only. That a quota value is displayed as `unavailable` is therefore not observable offline.
                # What aibox owns is checked above: the credential value is read from the named variable and written nowhere.
        with t.case("no network call by the other collectors"):
            h = Home(t)
            h.seam_env = seams.env(proc_root=proc_tree(t.tmp("proc-n3"), [(1, "init", 1)]), now=NOW, trace=h.root / "t.jsonl")
            before = len(srv.requests)
            for n in ("aibox_log", "aibox_oom", "aibox_proc", "aibox_ai"):
                h.run([h.exe("aibox-status"), "--plugin-json", n])
            tr = h.root / "t.jsonl"
            conns = [json.loads(x) for x in tr.read_text().splitlines()] if tr.exists() else []
            t.eq([c for c in conns if c.get("kind") in ("connect", "network", "exec")], [], "the collectors open no connection and execute no external program", reqs=["TW-114", "TW-119"])
            t.eq(len(srv.requests), before, "and the fake saw no request", reqs="TW-119")
    finally:
        srv.close()
