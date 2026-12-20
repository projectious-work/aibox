"""Offline journeys J-SB-01 to J-SB-11 of harness-sidebar@v2 (black box: only the contract, the products and the stub tmux)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .lib import (FEATURE_VERSION, process_overhead, FX, I, NOW, REPO, SEAM, SPEC_REL, Box, MissingInput, Pty, T, canary_forms, fx, journey, jeq, listing_text,
                  once_doc_without_setup, opt_value, poll, ref, row, run, scan_dir, schema_errors, sha256_bytes, sha256_file, snapshot_case_box,
                  strip_sgr, tmux_cmd, tree_files, write)

ALLOWED_SGR = {"\x1b[0m", "\x1b[1m", "\x1b[2m", "\x1b[31m", "\x1b[32m", "\x1b[33m", "\x1b[36m"}
SRC = "claude-statusline"


def jsonc(text: str):
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1]); i = j + 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            e = text.find("*/", i); i = e + 2 if e >= 0 else n
        else:
            out.append(c); i += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


def listed(snapshot_doc):
    return [h["paneId"] for h in (snapshot_doc or {}).get("harnesses", [])]


def expected_listed(rows, now):
    return [r["paneId"] for r in rows if ref.derive_state(I, r, now) is not None and r["harness"] in I["harnesses"] and I["harnesses"][r["harness"]]["kind"] == "container"]


def clean_exit(t, r, reqs, what="", code=0):
    t.check(r.exit == code, f"{what} exits {code}", reqs=reqs, actual=r.exit, result=r)


# ============================================================================================================ J-SB-01
@journey("J-SB-01", "offline", ["SB-001", "SB-006", "SB-027", "SB-037", "SB-079", "SB-090", "SB-095", "SB-110", "SB-113", "SB-114", "SB-120", "SB-121"])
def j01(t: T):
    repo = t.tools.repo
    spec = repo / SPEC_REL
    with t.case("contract checks of the specification (the scripts the journey names)"):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(t.tmp("h"))}
        uv = t.tools.uv
        if not uv:
            t.missing("uv", "the contract check scripts are run with `uv run --script`", reqs="SB-113")
        else:
            r = run([uv, "run", "--script", "scripts/spec/check-sidebar-fixtures.py"], env=env, cwd=repo, timeout=300)
            t.check(r.exit == 0, "scripts/spec/check-sidebar-fixtures.py passes", reqs=["SB-113", "SB-114", "SB-095", "SB-120"], result=r)
            if os.environ.get("SB17_SELFTEST_NO_GATE"):
                t.note("scripts/verify-v1-17.sh skipped: the stand-in repository of the self-test is not a git checkout (SB17_SELFTEST_NO_GATE)")
            elif (repo / "scripts/verify-v1-17.sh").exists():
                # R-GATE-NESTED: the gate runs this suite, so the gate that J-SB-01 starts must not start the suite again (it would never end);
                # V117_NESTED_GATE=1 makes it skip the acceptance step and the chained gate. It is run by its own interpreter line (bash).
                r = run([str(repo / "scripts" / "verify-v1-17.sh"), "--no-chain"], env={**env, "V117_NESTED_GATE": "1"}, cwd=repo, timeout=1500)
                t.check(r.exit == 0, "scripts/verify-v1-17.sh passes", reqs="SB-113", result=r)
            else:
                t.missing("scripts/verify-v1-17.sh", reqs="SB-113")
    with t.case("goldens equal the reference model (recomputed here without third-party packages)"):
        tab = {"state": lambda c: ref.derive_state(I, c["row"], c["now"]), "listing": lambda c: ref.parse_listing(I, c["text"]),
               "settings": lambda c: ref.resolve_settings(I, c["definition"]),
               "layout": lambda c: ref.resolve_layout(I, c["desired"], c["configured"], c["windowWidth"], c["windowHeight"])}
        for name, fn in tab.items():
            gold = json.loads((spec / "fixtures" / name / "cases.golden.json").read_text())
            for c in json.loads((spec / "fixtures" / name / "cases.json").read_text())["cases"]:
                if not jeq(json.loads(json.dumps(fn(c))), gold[c["id"]]):
                    t.check(False, f"golden {name}/{c['id']} differs from the reference model", reqs="SB-114")
        t.check(True, "state, listing, settings and layout goldens recomputed", reqs="SB-114")
        idx = fx("INDEX.json")["files"]
        disk = sorted(str(p.relative_to(FX)) for p in FX.rglob("*") if p.is_file() and p.name != "INDEX.json")
        t.eq(sorted(idx), disk, "fixtures/INDEX.json lists exactly the files under fixtures/", reqs="SB-114")
    with t.case("schemas, logs, pins, evidence"):
        for p in sorted((spec / "schemas").glob("*.schema.json")):
            s = json.loads(p.read_text())
            t.check(s.get("$schema", "").endswith("2020-12/schema") and s.get("$id") == f"https://github.com/projectious-work/aibox/blob/main/{SPEC_REL.replace("docs/specs/", "spec/")}/schemas/{p.name}",
                    f"{p.name} is a Draft 2020-12 schema with the $id of this version", reqs="SB-113")
        for ev in fx("logs/valid.json")["events"]:
            t.eq(schema_errors("log-event", ev), [], "a valid log fixture validates", reqs="SB-095")
        for ev in fx("logs/invalid.json")["events"]:
            t.check(bool(schema_errors("log-event", ev)), "an invalid log fixture is rejected", reqs="SB-095")
        for f in ("pins.draft", "pins.verified-example"):
            t.eq(schema_errors("pins", fx(f"delivery/{f}.json")), [], f"{f} validates", reqs="SB-006")
        for p in sorted((FX / "delivery" / "invalid").glob("*.json")):
            t.check(bool(schema_errors("pins", json.loads(p.read_text()))), f"{p.name} is rejected by the pins schema", reqs="SB-006")
    with t.case("catalog agrees with frozen contracts"):
        tw = json.loads((repo / "docs/specs/terminal-workspace/v3/interfaces.json").read_text())["attention"]
        for h, v in I["harnesses"].items():
            lvl = tw["integrations"].get(h, {}).get("level", "manual")
            t.check(v["integration"] == lvl, f"integration of {h} equals terminal-workspace@v3 ({lvl})", reqs="SB-027")
        hs = json.loads((repo / "docs/specs/harness-state/v2/schemas/harness-state.schema.json").read_text())
        t.eq(sorted(hs["properties"]["harnesses"]["items"]["properties"]["id"]["enum"]), sorted(I["harnesses"]), "twelve harness identities of harness-state@v2", reqs="SB-090")
        t.eq(sorted(I["sources"]), [SRC], "exactly one source", reqs="SB-037")
        for row_ in I["v0Mapping"]["inventory"]:
            t.check(row_["disposition"] in ("preserved", "changed", "dropped") and bool(row_["reason"]), f"v0 row {row_['id']} has a disposition and a reason", reqs="SB-120")
        t.check(not I["keys"]["aiboxBindings"], "aibox binds no key itself", reqs="SB-001")
    with t.case("product: integration level and harness catalog reach the snapshot"):
        b = Box(t, pins="verified")
        rows = [row(pane=f"%{i + 1}", harness=h, command=h) for i, h in enumerate(I["harnesses"])]
        b.set_listing(rows)
        r, d = b.snapshot()
        t.check(d is not None, "once --format json prints a document", reqs="SB-090", result=r)
        by = {h["harness"]: h for h in (d or {}).get("harnesses", [])}
        t.check("cursor" not in by, "the host-only cursor is never listed", reqs="SB-090")
        for h, v in I["harnesses"].items():
            if v["kind"] == "container":
                t.check(by.get(h, {}).get("integration") == v["integration"], f"integration of {h} is {v['integration']}", reqs="SB-027", actual=by.get(h, {}).get("integration"))
        t.eq(sorted(a["harness"] for a in (d or {}).get("accounts", [])), sorted(h for h, v in I["harnesses"].items() if v["kind"] == "container"), "an account row per listed harness identity", reqs="SB-037")
    with t.case("product log events validate"):
        b = Box(t)
        b.write_definition({"enabled": False})
        b.set_listing([row(ww=120, wh=40)])
        b.run(["open", "--window", "@1"])
        evs = b.log_events()
        t.check(len(evs) >= 1, "a refusal is logged", reqs="SB-079")
        for e in evs:
            t.eq(schema_errors("log-event", e), [], "a log event of the product validates", reqs="SB-079")
            t.check(e.get("event") in I["logs"]["events"], f"event {e.get('event')} is one of logs.events", reqs="SB-079")
            t.check(set((e.get("fields") or {})) <= set(sum(I["logs"]["events"].values(), [])), "fields are those the log allows", reqs="SB-079")


# ============================================================================================================ J-SB-02
@journey("J-SB-02", "offline", ["SB-020", "SB-021", "SB-022", "SB-023", "SB-024", "SB-025", "SB-026"])
def j02(t: T):
    lg = fx("listing/cases.golden.json")
    for c in fx("listing/cases.json")["cases"]:
        with t.case("listing " + c["id"]):
            b = Box(t)
            b.set_listing(c["text"])
            r, d = b.snapshot()
            t.check(d is not None and r.exit == 0, "once succeeds on a listing with bad lines", reqs="SB-020", result=r)
            exp = expected_listed(lg[c["id"]]["rows"], NOW)
            t.eq(listed(d), exp, "the listed panes equal what the parsed rows give (dropped lines never listed)", reqs=["SB-020", "SB-021"])
    sg = fx("state/cases.golden.json")
    for c in fx("state/cases.json")["cases"]:
        with t.case("state " + c["id"]):
            b = Box(t, now=c["now"])
            b.set_listing([c["row"]])
            r, d = b.snapshot()
            g = sg[c["id"]]
            host_only = c["row"]["harness"] in I["harnesses"] and I["harnesses"][c["row"]["harness"]]["kind"] != "container"
            if g is None or c["row"]["harness"] not in I["harnesses"] or host_only:
                t.eq(listed(d), [], "the pane is not listed", reqs=["SB-021"], result=r)
                continue
            h = (d or {"harnesses": [{}]})["harnesses"][0] if (d or {}).get("harnesses") else {}
            t.eq({k: h.get(k) for k in ("state", "reason", "observedAt", "ageSeconds", "stale")}, g, "state, reason, time, age and stale flag equal the golden",
                 reqs=["SB-022", "SB-023", "SB-025", "SB-026"], result=r)
            if not c["row"]["attentionState"]:
                t.check(h.get("state") != "idle", "a pane without a signal is never idle", reqs="SB-022")
    with t.case("waiting_for_user only from a recorded question"):
        for state in ("working", "done", "idle", "error", ""):
            b = Box(t)
            b.set_listing([row(state=state, updated=NOW - 1 if state else "", command="claude")])
            _, d = b.snapshot()
            t.check(all(h["state"] != "waiting_for_user" for h in (d or {}).get("harnesses", [])), f"state {state or 'none'} never gives waiting_for_user", reqs=["SB-024"])
    with t.case("the pane process of the product reads nothing but the listing"):
        b = Box(t)
        b.set_listing([row()])
        b.once()
        cmds = [tmux_cmd(c) for c in b.calls()]
        t.check(set(cmds) <= set(I["tmux"]["allowedCommands"]), "only allowed tmux commands", reqs="SB-002", actual=cmds)
        lp = [c for c in b.calls() if tmux_cmd(c) == "list-panes"]
        t.check(len(lp) == 1 and "-s" in lp[0], "one list-panes -s per collection", reqs="SB-020", actual=lp)
        t.check("-u" in lp[0][:2] or lp[0][0] == "-u" or "-u" in lp[0], "the client flag -u is passed (locale independence)", reqs="SB-020", actual=lp[0][:4])
        fmt = opt_value(lp[0], "-F")
        t.eq(fmt, I["tmux"]["listPanes"]["format"], "list-panes uses tmux.listPanes.format", reqs="SB-020")


# ============================================================================================================ J-SB-03
@journey("J-SB-03", "offline", ["SB-030", "SB-031", "SB-032", "SB-033", "SB-035", "SB-036", "SB-037", "SB-038", "SB-077"])
def j03(t: T):
    gold = fx("metrics/cases.golden.json")
    for c in fx("metrics/cases.json")["cases"]:
        with t.case(c["id"]):
            h, name = c["harness"], c["metric"]
            pane = c["pane"] or {"paneId": "%1", "serverPid": 4242}
            b = Box(t, pins=c["pin"], now=c["now"])
            b.set_listing([row(pane=pane["paneId"], pid=pane["serverPid"], harness=h, command=h, updated=c["now"] - 1)])
            if c["record"] is not None:
                scope = I["metrics"][name]["scope"]
                b.put_record(f"session-{pane['paneId'].lstrip('%')}.json" if scope == "session" else f"account-{h}.json", c["record"])
            r, d = b.snapshot()
            t.check(d is not None, "once prints a snapshot", reqs="SB-077", result=r)
            hh = ((d or {}).get("harnesses") or [{}])[0]
            got = hh.get("metrics", {}).get(name) if name in ("context", "usage") else next((a.get(name) for a in (d or {}).get("accounts", []) if a["harness"] == h), None)
            t.eq(got, gold[c["id"]], "the metric equals the golden", reqs=["SB-031", "SB-033", "SB-035", "SB-036", "SB-037", "SB-038"], result=r)
            if d:
                t.eq(schema_errors("sidebar-snapshot", {k: v for k, v in d.items() if k != "setup"}), [], "the snapshot is valid", reqs="SB-077")
    with t.case("the wrong source or an invented value never appears"):
        b = Box(t, pins="verified")
        b.set_listing([row(harness="claude")])
        b.put_record("session-1.json", {"price": 4, "usage": {"totalTokens": 7}})
        _, d = b.snapshot()
        u = ((d or {}).get("harnesses") or [{}])[0].get("metrics", {}).get("usage", {})
        t.check(u.get("status") == "unavailable" and u.get("reason") == "no_source" and u.get("source") is None, "usage is unavailable (no_source), never estimated", reqs=["SB-030", "SB-032"])
        t.check("value" not in u, "an unavailable metric holds no value", reqs="SB-077")


# ============================================================================================================ J-SB-04
def ingest_env(case_env: dict, sock: str):
    pane, pid = case_env.get("paneId"), case_env.get("tmuxServerPid")
    return {"TMUX_PANE": pane, "TMUX": f"{sock},{pid},0" if pid is not None else None}


def ingest_stdin(c: dict) -> bytes:
    if "pad" in c:
        return ('{"pad":"' + "a" * c["pad"] + '"}').encode()
    if "text" in c:
        return c["text"].encode()
    return json.dumps(c["payload"]).encode()


HOME_VARIANTS = (("unset", {"HOME": None, "XDG_STATE_HOME": None, "XDG_CONFIG_HOME": None}),
                 ("empty", {"HOME": "", "XDG_STATE_HOME": "", "XDG_CONFIG_HOME": ""}),
                 ("relative", {"HOME": "rel-home", "XDG_STATE_HOME": "rel-state", "XDG_CONFIG_HOME": "rel-config"}))


def no_home_cases(t: T, b: Box, command: list[str], *, ingest: bool, stdin: bytes | None = None) -> None:
    """SB-124: with no usable HOME the command creates nothing (also not in the current directory); every subcommand but ingest is refused
    with invalid_input and exit 3, ingest is silent and exits 0. The current directory is an empty temporary directory."""
    import tempfile
    for label, extra in HOME_VARIANTS:
        with t.case(f"{command[0]} with HOME {label}"):
            cwd = Path(tempfile.mkdtemp(prefix="sb17-nohome-", dir=str(b.root)))
            r = run([b.exe, *command], env=b.env(extra), cwd=str(cwd), stdin=stdin, timeout=20)
            if ingest:
                t.check(r.exit == 0 and not r.stdout and not r.stderr, "silent, exit 0", reqs="SB-124", result=r)
            else:
                t.check(r.exit == 3 and "invalid_input" in (r.err or r.out) and "HOME" in (r.err or r.out), "refused: invalid_input, exit 3, the message names HOME", reqs=["SB-124", "SB-007"], result=r)
            t.check(not list(cwd.iterdir()), "no file in the current directory", reqs="SB-124", actual=sorted(x.name for x in cwd.iterdir()))


@journey("J-SB-04", "offline", ["SB-032", "SB-040", "SB-041", "SB-042", "SB-043", "SB-044", "SB-045", "SB-046", "SB-047", "SB-048", "SB-049", "SB-095", "SB-116", "SB-124"])
def j04(t: T):
    ing = fx("ingest/cases.json")
    gold = fx("ingest/cases.golden.json")
    canaries = fx("secrets/canaries.json")["canaries"] + [ing["canary"]] + t.tools.canaries
    forms = canary_forms(canaries)
    b = Box(t, now=ing["now"])
    args = ["ingest", "--source", SRC]

    def reset():
        shutil.rmtree(b.state / "aibox", ignore_errors=True)
        b.clear_calls()

    def names_of(recs):
        return {("account-claude.json" if r["scope"] == "account" else f"session-{r['paneId'].lstrip('%')}.json"): r for r in recs}

    def run_case(c, existing=None, now=None):
        reset()
        ex = existing if existing is not None else c.get("existing") or {}
        pre = {}
        for scope, rec in ex.items():
            if rec:
                n = "account-claude.json" if scope == "account" else f"session-{(c['env']['paneId'] or '%1').lstrip('%')}.json"
                b.put_record(n, rec); pre[n] = rec
        r = b.run(args, stdin=ingest_stdin(c), extra={**ingest_env(c["env"], "/tmp/sb-sock"), **({SEAM["now"]: str(now)} if now else {})})
        return r, pre

    no_home_cases(t, b, args, ingest=True, stdin=b'{"version":"2.1.5"}')
    with t.case("input that never ends while another process holds the lock of the log, and a log that is a named pipe"):
        import fcntl
        reset()
        logdir = b.state / "aibox" / "logs"
        logdir.mkdir(parents=True, exist_ok=True)
        lock = open(logdir / "sidebar.log.lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            env = {k: v for k, v in b.env(ingest_env({"paneId": "%1", "tmuxServerPid": 4242}, "/tmp/s")).items() if v is not None}
            p = subprocess.Popen([b.exe, *args], env=env, cwd=str(b.project), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            p.stdin.write(b'{"version":"2.1.5"')
            p.stdin.flush()
            t0 = time.monotonic()
            done = poll(lambda: p.poll() is not None, 12.0)
            dt = time.monotonic() - t0
            if not done:
                os.killpg(p.pid, 9)
            out, err = p.communicate()
            t.check(done and p.returncode == 0 and not out and not err and dt - process_overhead() <= 2.3, "ends within the 2 seconds of the contract with the lock held", reqs=["SB-040", "SB-046"], actual=round(dt, 2))
            reset()
            logdir.mkdir(parents=True, exist_ok=True)
            os.mkfifo(logdir / "sidebar.log")
            t0 = time.monotonic()
            r = b.run(args, stdin=b'not json', timeout=20)
            t.check(r.exit == 0 and not r.stdout and not r.stderr and time.monotonic() - t0 - process_overhead() <= 2.3, "a log that is a named pipe does not hold ingest", reqs="SB-040", result=r)
        finally:
            lock.close()
    for c in ing["cases"]:
        with t.case("ingest " + c["id"]):
            r, pre = run_case(c)
            g = gold["cases"][c["id"]]
            t.check(r.exit == 0 and not r.stdout and not r.stderr, "exit 0 and nothing on standard output or standard error", reqs="SB-040", result=r)
            exp = names_of(g["records"])
            for n, rec in list(exp.items()):
                if n == "account-claude.json" and "account" in pre and pre["account"].get("metrics") != rec["metrics"] and False:
                    pass
            files = {p.name: p for p in b.records.iterdir()} if b.records.is_dir() else {}
            t.eq(sorted(files), sorted(set(exp) | set(pre)), "the record files are exactly the expected ones (no temporary file is left)", reqs=["SB-041", "SB-042"])
            for n, rec in exp.items():
                got = json.loads(files[n].read_text()) if n in files else None
                t.eq(got, rec, f"record {n} equals the golden", reqs=["SB-041", "SB-043", "SB-045"])
                if got:
                    t.eq(schema_errors("metrics-record", got), [], f"record {n} is valid", reqs="SB-042")
                    t.check(len(files[n].read_bytes()) <= I["records"]["maxBytes"], f"record {n} is within maxBytes", reqs="SB-042")
                    t.check((files[n].stat().st_mode & 0o777) == 0o600, f"record {n} has mode 0600", reqs="SB-042")
            if files:
                t.check((b.records.stat().st_mode & 0o777) == 0o700, "the directory has mode 0700", reqs="SB-042")
            if g["outcome"] != "written":
                ev = [e for e in b.log_events() if e.get("event") == "sidebar.source_failed"]
                t.check(any((e.get("fields") or {}).get("reason") == g["reason"] for e in ev), f"the log holds sidebar.source_failed with reason {g['reason']}", reqs="SB-046",
                        actual=[e.get("fields") for e in ev])
            for e in b.log_events():
                t.eq(schema_errors("log-event", e), [], "the log event is valid", reqs="SB-095")
            blob = (b.logfile.read_bytes() if b.logfile.exists() else b"") + r.stdout + r.stderr
            t.check(not any(f in blob for f in forms) and b"transcript_path" not in blob and b"secret-project" not in blob, "no payload member in the log or the output", reqs=["SB-046", "SB-116"])
    for m in ing["accountMerge"]:
        with t.case("account merge " + m["id"]):
            reset()
            new = m["new"]
            if m["existing"]:
                b.put_record("account-claude.json", m["existing"])
            payload = {"version": new["providerVersion"], "rate_limits": {}}
            for k, key in (("fiveHour", "five_hour"), ("weekly", "seven_day")):
                if k in new["metrics"]:
                    payload["rate_limits"][key] = {"used_percentage": new["metrics"][k]["usedPercent"], "resets_at": ref.parse_ts(new["metrics"][k]["resetsAt"])}
            # the record takes the time of its receipt, so the clock is the time of the new record; where the stored record is not a future record
            # (SB-045: more than 5 seconds ahead of the clock) and is later, the clock is the stored time (the later observation wins)
            clock = ref.parse_ts(new["observedAt"])
            if m["existing"] and not m["id"].startswith("future"):
                clock = max(clock, ref.parse_ts(m["existing"]["observedAt"]))
            r = b.run(args, stdin=json.dumps(payload).encode(), extra={**ingest_env({"paneId": None, "tmuxServerPid": None}, ""), SEAM["now"]: str(clock)})
            t.check(r.exit == 0 and not r.stdout and not r.stderr, "exit 0, silent", reqs="SB-040", result=r)
            p = b.records / "account-claude.json"
            t.eq(json.loads(p.read_text()) if p.exists() else None, gold["accountMerge"][m["id"]], "the account record equals the merge golden (an older observation never wins)", reqs="SB-045")
    with t.case("a payload that fills the pipe and a document of 2 MiB never block"):
        reset()
        big = ('{"pad":"' + "a" * (2 * 1048576) + '"}').encode()
        t0 = time.monotonic()
        r = b.run(args, stdin=big, extra=ingest_env({"paneId": "%1", "tmuxServerPid": 4242}, "/tmp/s"), timeout=20)
        dt = time.monotonic() - t0
        t.check(r.exit == 0 and not r.stdout and not r.stderr and dt - process_overhead() <= 2.3, "exit 0, silent, within the 2 seconds of the contract (measured less the load of the machine)", reqs="SB-040", actual=round(dt, 2), result=r)
        t.check(not b.records.exists() or not list(b.records.glob("*.json")), "no record", reqs="SB-041")
        t.check(any((e.get("fields") or {}).get("reason") == "too_large" for e in b.log_events()), "log reason too_large", reqs="SB-046")
    with t.case("input that never ends"):
        reset()
        env = b.env(ingest_env({"paneId": "%1", "tmuxServerPid": 4242}, "/tmp/s"))
        env = {k: v for k, v in env.items() if v is not None}
        p = subprocess.Popen([b.exe, *args], env=env, cwd=str(b.project), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        p.stdin.write(b'{"version":"2.1.5"'); p.stdin.flush()
        t0 = time.monotonic()
        done = poll(lambda: p.poll() is not None, 12.0)
        dt = time.monotonic() - t0
        if not done:
            os.killpg(p.pid, 9)
        out, err = p.communicate()
        t.check(done and p.returncode == 0 and not out and not err and dt - process_overhead() <= 2.3, "ends by itself within the 2 seconds of the contract (measured less the load of the machine) with exit 0 and no output", reqs="SB-040", actual={"seconds": round(dt, 2), "exit": p.returncode})
        t.check(any((e.get("fields") or {}).get("reason") == "timeout" for e in b.log_events()), "log reason timeout", reqs="SB-046")
    with t.case("canaries and provider files"):
        reset()
        prov = {".claude/.credentials.json": canaries[0], ".codex/auth.json": canaries[1], ".config/gh/hosts.yml": canaries[0], ".netrc": canaries[1], ".ssh/id_x": canaries[0],
                ".claude/projects/p/t.jsonl": "transcript " + canaries[0]}
        for rel, val in prov.items():
            write(b.home / rel, val)
        before = {rel: sha256_file(b.home / rel) for rel in prov}
        c = next(x for x in ing["cases"] if x["id"] == "full-payload")
        env = {**ingest_env(c["env"], "/tmp/s"), "ANTHROPIC_API_KEY": canaries[0], "CLAUDE_CODE_OAUTH_TOKEN": canaries[1], "OPENAI_API_KEY": canaries[0]}
        r = b.run(args, stdin=ingest_stdin(c), extra=env)
        t.check(r.exit == 0 and not r.stdout and not r.stderr, "silent exit 0", reqs="SB-040", result=r)
        t.eq({rel: sha256_file(b.home / rel) for rel in prov}, before, "provider and credential files are unchanged", reqs=["SB-044", "SB-048"])
        hits = [h for h in scan_dir(b.root, forms, ("transcript_path", "session_id", "secret-project")) if not any(h.startswith(x) for x in ("home/.claude/", "home/.codex/", "home/.config/gh/", "home/.netrc", "home/.ssh/", "stub/"))
                and "marker" not in h]
        t.eq(hits, [], "no canary, transcript path, session id or working directory in any file the run produced", reqs=["SB-044", "SB-116"])
        opened = [x.get("open", "") for x in b.trace_lines() if "open" in x]
        t.check(not any(re.search(r"/\.(claude|codex|gemini|ssh|aws)|\.netrc|/\.config/gh", o) for o in opened), "no provider or credential file is opened", reqs="SB-044", actual=opened[:5])
    with t.case("ingest is guarded and does not write when the command is absent"):
        cmd = I["sources"][SRC]["command"]
        t.check("command -v aibox-sidebar" in cmd and "exit 0" in cmd, "the documented command is guarded (contract text)", reqs="SB-049")
        p = subprocess.run(["sh", "-c", cmd], env={"PATH": "/usr/bin:/bin"}, input=b"{}", capture_output=True)
        t.check(p.returncode == 0 and not p.stdout and not p.stderr, "the documented command runs silently where aibox-sidebar is absent", reqs="SB-049")
        wrap = I["sources"][SRC]["wrapperCommand"]
        shim = t.tmp("shim")
        write(shim / "mystatus", "#!/bin/sh\ncat >/dev/null; echo MYLINE\n", 0o755)
        wc = wrap.replace("<your status-line command>", str(shim / "mystatus"))
        p = subprocess.run(["sh", "-c", wc], env={"PATH": "/usr/bin:/bin"}, input=b"{}", capture_output=True)
        t.check(p.returncode == 0 and p.stdout == b"MYLINE\n", "the composing command keeps the user's own command and its output", reqs=["SB-048", "SB-049"], actual=p.stdout[:80])
    with t.case("retention is done by run only and is covered by J-SB-17"):
        t.note("SB-047 is observed in J-SB-17 (it needs a pane process)")
    from .j_extra import retention_timing_case
    retention_timing_case(t)


# ============================================================================================================ J-SB-05
def split_args(calls):
    return [c for c in calls if tmux_cmd(c) == "split-window"]


@journey("J-SB-05", "offline", ["SB-008", "SB-029", "SB-056", "SB-060", "SB-061", "SB-062", "SB-063", "SB-124"])
def j05(t: T):
    gold = fx("settings/cases.golden.json")
    no_home_cases(t, Box(t), ["open", "--window", "@1"], ingest=False)
    no_home_cases(t, Box(t), ["close", "--window", "@1"], ingest=False)
    for c in fx("settings/cases.json")["cases"]:
        with t.case("settings " + c["id"]):
            g = gold[c["id"]]
            for style in ("plain", "jsonc"):
                b = Box(t)
                raw = json.dumps(c["definition"], indent=2)
                if style == "jsonc":
                    raw = "// a comment\n" + re.sub(r"\n(\s*)}", r",\n\1}", raw, count=1) .replace('"image"', '"image"') + "\n/* tail */\n"
                    raw = raw.replace("\n  }\n}", "\n  },\n}") if raw.rstrip().endswith("}\n/* tail */") else raw
                    try:
                        jsonc(raw)
                    except ValueError:
                        raw = "// a comment\n" + json.dumps(c["definition"], indent=2) + "\n"
                b.write_definition(None, raw=raw)
                b.set_listing([row(ww=200, wh=50, harness="claude", state=""), row(pane="%2", harness="claude", state="", updated="", ww=200, wh=50)])
                r, d = b.snapshot("--config", str(b.definition))
                if g["ok"]:
                    t.check(r.exit == 0 and d is not None, f"once accepts the definition ({style})", reqs="SB-060", result=r)
                    t.eq((d or {}).get("setup", {}).get("enabled"), g["settings"]["enabled"], "setup.enabled equals the setting", reqs=["SB-008", "SB-060"])
                    want_hidden = 0 if g["settings"]["showUnknown"] else 2
                    t.eq((d or {}).get("hiddenUnknown"), want_hidden, "showUnknown hides the unknown rows and counts them", reqs="SB-029")
                    b.clear_calls()
                    ro = b.run(["open", "--window", "@1"])
                    if g["settings"]["enabled"]:
                        sp = split_args(b.calls())
                        exp = ref.resolve_layout(I, "expanded", g["settings"]["width"], 200, 50)["width"]
                        t.check(len(sp) == 1 and opt_value(sp[0], "-l") == str(exp), f"open creates the pane at width {exp} (clamp {g['settings']['widthClamped']})", reqs=["SB-062", "SB-056"], actual=sp, result=ro)
                    else:
                        t.check(ro.exit == 3 and "sidebar_disabled" in ro.err and not split_args(b.calls()), "a disabled sidebar refuses open (exit 3) and creates nothing", reqs="SB-008", result=ro)
                        for sub in ("toggle", "expand", "collapse", "fold"):
                            rr = b.run([sub, "--window", "@1"])
                            t.check(rr.exit == 3 and "sidebar_disabled" in rr.err and not b.mutating_calls(), f"{sub} is refused", reqs="SB-008", result=rr)
                        ra = b.run(["open", "--auto", "--window", "@1"])
                        t.check(ra.exit == 0 and not b.mutating_calls(), "open --auto does nothing and exits 0", reqs="SB-008", result=ra)
                else:
                    t.check(r.exit == 3 and "definition_invalid" in (r.err + r.out), "once reports definition_invalid (exit 3)", reqs=["SB-061"], result=r)
                    b.clear_calls()
                    ro = b.run(["open", "--window", "@1"])
                    t.check(ro.exit == 3 and "definition_invalid" in ro.err and not b.mutating_calls(), "open refuses before any change", reqs="SB-061", result=ro)
                    t.check(not any(sh for sh in b.records.glob("*")) if b.records.exists() else True, "nothing was written", reqs="SB-061")
    lg = fx("layout/cases.golden.json")
    for c in fx("layout/cases.json")["cases"]:
        with t.case("layout " + c["id"]):
            g = lg[c["id"]]
            b = Box(t)
            b.write_definition({"enabled": True, "width": c["configured"]})
            b.set_listing([row(ww=c["windowWidth"], wh=c["windowHeight"], harness="claude")])
            b.set_state_option("collapsed" if c["desired"] == "collapsed" else "expanded")
            r = b.run(["open", "--window", "@1"])
            sp = split_args(b.calls())
            if g["state"] == "refused":
                t.check(r.exit == 3 and g["reason"] in r.err and not b.mutating_calls(), f"refused with {g['reason']}, nothing created", reqs="SB-056", result=r)
            else:
                t.check(r.exit == 0 and len(sp) == 1 and opt_value(sp[0], "-l") == str(g["width"]), f"the pane is {g['state']} at {g['width']} columns", reqs="SB-056", actual=sp, result=r)
    with t.case("a changed setting applies at the next open and not before"):
        b = Box(t)
        b.enable()
        b.set_listing([row(ww=200, wh=50)])
        b.run(["open", "--window", "@1"])
        b.write_definition({"enabled": True, "width": 50})
        t.check(len(split_args(b.calls())) == 1, "editing the definition makes no tmux call by itself", reqs="SB-063")
        b.clear_calls()
        b.set_listing([row(ww=200, wh=50)])
        b.run(["open", "--window", "@1"])
        t.eq(opt_value(split_args(b.calls())[0], "-l") if split_args(b.calls()) else None, "50", "the next open uses the new width", reqs="SB-063")


# ============================================================================================================ J-SB-06
@journey("J-SB-06", "offline", ["SB-004", "SB-007", "SB-021", "SB-026", "SB-027", "SB-028", "SB-029", "SB-034", "SB-052", "SB-075", "SB-076", "SB-077", "SB-090", "SB-124"])
def j06(t: T):
    gold = fx("snapshot/cases.golden.json")
    no_home_cases(t, Box(t), ["once", "--format", "json"], ingest=False)
    for c in fx("snapshot/cases.json")["cases"]:
        with t.case("snapshot " + c["id"]):
            if c.get("collectionOk") is False or c.get("collectionAgeSeconds"):
                t.note("a collection that failed cannot be reached through once with a stub; covered in J-SB-14")
                continue
            b = snapshot_case_box(t, c)
            before = b.tree()
            r, d = b.snapshot()
            t.check(r.exit == 0 and d is not None, "once --format json prints a document", reqs="SB-075", result=r)
            t.eq(once_doc_without_setup(d), gold[c["id"]], "the snapshot equals the golden", reqs=["SB-021", "SB-026", "SB-028", "SB-029", "SB-034", "SB-052", "SB-077", "SB-090"], result=r)
            if d:
                t.eq(schema_errors("sidebar-snapshot", d), [], "the snapshot validates with the member setup", reqs=["SB-075", "SB-076"])
                t.check(set(d["setup"]) == set(I["snapshot"]["setup"]["members"]), "setup holds exactly its members", reqs="SB-076")
                t.check(not re.search(r"/|credential|token", json.dumps(d["setup"])), "setup names no path, user or credential", reqs="SB-076")
            t.eq(b.tree(), before, "once writes no file", reqs="SB-075")
            r2 = b.run(["once", "--format", "text", "--width", "40"])
            want = ref.render(I, gold[c["id"]], 40, 1000, False, 0)
            t.eq(r2.out.splitlines(), want, "once --format text equals the rendering at width 40", reqs=["SB-075", "SB-052"], result=r2)
            t.check("\x1b" not in r2.out, "no escape sequence in the text output", reqs="SB-075")
    with t.case("without a terminal marker"):
        b = Box(t, terminal=False)
        b.set_listing([row()])
        r, d = b.snapshot()
        t.check(r.exit == 0 and d and d["setup"]["terminalFeature"] is False, "once works and reports terminalFeature false", reqs=["SB-004", "SB-076"], result=r)
        for sub in (["open", "--window", "@1"], ["toggle", "--window", "@1"], ["close", "--window", "@1"], ["run", "--window", "@1", "--config", "x"]):
            rr = b.run(sub)
            t.check(rr.exit == 4 and "terminal_feature_missing" in rr.err, f"{sub[0]} exits 4 terminal_feature_missing", reqs="SB-004", result=rr)
        t.check(b.run(["--version"]).exit == 0, "--version works", reqs="SB-004")
        ri = b.run(["ingest", "--source", SRC], stdin=b"{}")
        t.check(ri.exit == 0 and not ri.stdout and not ri.stderr, "ingest works", reqs="SB-004", result=ri)
    with t.case("unreachable tmux"):
        b = Box(t)
        b.stub_set("fail", "1")
        r, d = b.snapshot()
        t.check(r.exit == 0 and d and d["harnesses"] == [] and d["collection"]["ok"] is False and d["setup"]["keysBound"] is None and d["setup"]["snippetIncluded"] is None,
                "harnesses empty, collection.ok false, both setup members null, exit 0", reqs="SB-076", result=r)
    with t.case("setup reads the key table"):
        b = Box(t)
        b.set_listing([row()])
        b.stub_set("list-keys.txt", "")
        _, d = b.snapshot()
        t.check(d and d["setup"]["snippetIncluded"] is False and d["setup"]["keysBound"] is False, "no key bound: false and false", reqs="SB-076")
        b.stub_set("list-keys.txt", "".join(f"bind-key    -T prefix       {k} run-shell -b \"aibox-sidebar toggle --window '#{{window_id}}'\"\n" for k in "Se"))
        _, d = b.snapshot()
        t.check(d and d["setup"]["snippetIncluded"] is True and d["setup"]["keysBound"] is True, "S and e bound to aibox-sidebar: true and true", reqs="SB-076")
    with t.case("usage errors"):
        b = Box(t)
        for argv, jsonform in ((["once", "--format", "json", "--bogus"], True), (["once", "--format", "xml"], False), (["frobnicate"], False), (["open", "--nope"], False),
                               ([], False), (["once", "--width", "x"], False), (["ingest"], None)):
            r = b.run(argv, stdin=b"")
            if jsonform is None:
                t.check(r.exit == 0 and not r.stdout and not r.stderr, "ingest without --source still exits 0 silently", reqs="SB-040", result=r)
                continue
            t.check(r.exit == 2, f"{argv} exits 2", reqs="SB-007", result=r)
            if jsonform:
                try:
                    doc = json.loads(r.err.strip().splitlines()[-1])
                    t.eq(schema_errors("sidebar-error", doc), [], "the error object validates", reqs="SB-007")
                    t.check(doc.get("code") == "usage_error" and doc.get("exit") == 2, "code usage_error", reqs="SB-007")
                except (ValueError, IndexError):
                    t.check(False, "standard error holds the error object", reqs="SB-007", result=r)
            else:
                t.check("usage_error" in r.err, "standard error names usage_error", reqs="SB-007", result=r)
    with t.case("a tmux that does not answer: once returns within the limit"):
        b = Box(t)
        b.set_listing([row()])
        b.stub_set("hang", "40")
        t0 = time.monotonic()
        r, d = b.snapshot()
        took = time.monotonic() - t0
        t.check(r.exit == 0 and d is not None and d["collection"]["ok"] is False, "once exits 0 with collection.ok false", reqs=["SB-067", "SB-075"], result=r)
        t.check(took < 6.0 and not r.timed_out, "and within the limit of a tmux call (2 seconds, judged at 6)", reqs=["SB-067", "SB-075"], actual=round(took, 1))
    with t.case("a pane with the role sidebar is never listed, whatever else it carries"):
        b = Box(t)
        b.set_listing([row(), row(pane="%9", role="sidebar", harness="claude", state="working", command="claude", agent="x", message="y")])
        r, d = b.snapshot()
        t.eq([h["paneId"] for h in (d or {}).get("harnesses", [])], ["%1"], "only the harness pane is listed", reqs=["SB-021", "SB-027"], result=r)
    with t.case("a hostile listing with 30 panes does not hang or crash"):
        b = Box(t)
        rows = [row(pane=f"%{i}", harness="claude", agent="a" * 400, message="m\x1b]0;x\x07" * 40, state="question") for i in range(1, 31)]
        b.set_listing(rows)
        r, d = b.snapshot()
        t.check(r.exit == 0 and d and len(d["harnesses"]) == 24 and d["omittedRows"] == 6, "24 rows listed and 6 counted", reqs="SB-028", result=r)
        t.check(all(len(h["agent"]) <= 160 and len(h["message"]) <= 64 and "\x1b" not in h["message"] + h["agent"] for h in (d or {}).get("harnesses", [])), "agent cut at 160, message at 64, no control", reqs="SB-052")
    from .j_extra import env_inputs_case
    env_inputs_case(t)


# ============================================================================================================ J-SB-07
def frame_problems(lines, width, height, color):
    out = []
    for ln in lines:
        for m in re.findall(r"\x1b\[[0-9;]*[A-Za-z]", ln):
            if m not in ALLOWED_SGR:
                out.append(f"escape {m!r}")
            if not color and m in ALLOWED_SGR:
                out.append("colour written where it must not be")
        plain = strip_sgr(ln)
        if re.search(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\u200b-\u200f]", plain):
            out.append(f"control or format character in {plain!r}")
        if ref.width(plain) > width:
            out.append(f"line wider than {width}: {plain!r}")
    if len(lines) > height:
        out.append("more lines than the height")
    return out


def run_pane(t, b, snap_case, w, h, selected=0, extra=None, limit=15.0, want=None, press=b"j"):
    """Run `aibox-sidebar run` on a pty of h x w against the stub; return (frames, pty)."""
    rows = snap_case["panes"] + [row(pane="%0", role="sidebar", harness="", command="aibox-sidebar", state="", updated="", ww=w + 100, wh=h)]
    for r_ in rows:
        r_["windowHeight"] = max(h, 1)
    b.set_listing(rows)
    b.put_keyed(snap_case.get("records", {}))
    env = b.env({"TMUX": f"/tmp/sb-nosock,{4242},0", "TMUX_PANE": "%0", **(extra or {})})
    env = {k: v for k, v in env.items() if v is not None}
    p = Pty([b.exe, "run", "--window", "@1", "--config", str(b.definition)], env, b.project, rows=h, cols=w)
    if selected:
        p.wait_for(lambda q: bool(q.frames()), limit)
        for _ in range(selected):
            p.send(press); p.pump(0.15)
    if want is not None:
        p.wait_for(lambda q: bool(q.frames()) and q.frames()[-1] == want, limit)
    else:
        p.wait_for(lambda q: bool(q.frames()), limit)
    return p


@journey("J-SB-07", "offline", ["SB-028", "SB-033", "SB-034", "SB-036", "SB-050", "SB-052", "SB-080", "SB-081", "SB-082", "SB-083", "SB-084"])
def j07(t: T):
    snaps = {c["id"]: c for c in fx("snapshot/cases.json")["cases"]}
    sgold = fx("snapshot/cases.golden.json")
    rgold = fx("render/cases.golden.json")
    for c in fx("render/cases.json")["cases"]:
        with t.case("render " + c["id"]):
            sc = snaps[c["snapshot"]]
            want = rgold[c["id"]]
            if sc.get("collectionOk") is False or sc.get("collectionAgeSeconds"):
                t.note("needs a failed collection: J-SB-14 observes the header; golden lines are recomputed by the reference model there")
                continue
            plain_want = ref.render(I, sgold[c["snapshot"]], c["width"], c["height"], False, c["selected"])
            if not c["color"] and c["selected"] == 0 and plain_want == ref.render(I, sgold[c["snapshot"]], c["width"], 1000, False, 0):
                b = snapshot_case_box(t, sc)
                r = b.run(["once", "--format", "text", "--width", str(c["width"])])
                t.eq(r.out.splitlines(), want, "once --format text equals the golden lines", reqs=["SB-081", "SB-083", "SB-084", "SB-052"], result=r)
                t.eq(frame_problems(r.out.splitlines(), c["width"], 1000, False), [], "width, escapes and control characters", reqs=["SB-052", "SB-084"])
            b = snapshot_case_box(t, sc)
            p = run_pane(t, b, sc, c["width"], c["height"], c["selected"], want=want, extra={} if c["color"] else {"NO_COLOR": "1"})
            try:
                fr = p.frames()
                t.check(bool(fr), "the pane process draws a frame", reqs="SB-078")
                t.eq(fr[-1] if fr else None, want, "the frame of run equals the golden (frame format ESC[H, line ESC[K LF, ESC[J)", reqs=["SB-081", "SB-084", "SB-082"])
                t.eq(frame_problems(fr[-1] if fr else [], c["width"], c["height"], c["color"]), [], "no escape outside render.sgr, nothing wider than the pane", reqs=["SB-052", "SB-082", "SB-084"])
            finally:
                p.close()
    with t.case("NO_COLOR, empty NO_COLOR, TERM=dumb and TERM unset"):
        sc = snaps["three-harnesses"]
        color_want = ref.render(I, sgold["three-harnesses"], 30, 60, True, 0)
        plain_want = ref.render(I, sgold["three-harnesses"], 30, 60, False, 0)
        for label, term, nc, want in (("colour", "xterm-256color", None, color_want), ("NO_COLOR=1", "xterm-256color", "1", plain_want), ("NO_COLOR empty", "xterm-256color", "", color_want),
                                      ("TERM=dumb", "dumb", None, plain_want), ("TERM unset", None, None, plain_want)):
            b = snapshot_case_box(t, sc)
            b.term = term
            p = run_pane(t, b, sc, 30, 60, 0, extra={"NO_COLOR": nc}, want=want)
            try:
                fr = p.frames()
                t.eq(fr[-1] if fr else None, want, f"{label}: the frame is {'coloured' if want is color_want else 'plain'}", reqs=["SB-082", "SB-080"])
            finally:
                p.close()
    with t.case("hostile text never reaches the terminal"):
        sc = snaps["text-hostile-and-wide"]
        b = snapshot_case_box(t, sc)
        p = run_pane(t, b, sc, 30, 40, 0)
        try:
            raw = p.buf.decode("utf-8", "replace")
            t.check(not re.search(r"\x1b\](?!\Z)|\x07|\u202e", raw), "no OSC, BEL or bidi override in the raw output", reqs="SB-052")
            t.check("$(x) %s" in raw or "$(x)" in raw, "format-looking text appears literally", reqs="SB-052")
        finally:
            p.close()
    with t.case("an unavailable metric always shows the word and its reason"):
        for cid in ("three-harnesses", "unqualified-source", "per-metric-pins"):
            for ln in ref.render(I, sgold[cid], 60, 100, False, 0):
                pass
            b = snapshot_case_box(t, snaps[cid])
            r = b.run(["once", "--format", "text", "--width", "60"])
            for reason in ("source_not_qualified", "no_source", "not_configured"):
                present = any(m["reason"] == reason for h in sgold[cid]["harnesses"] for m in h["metrics"].values() if m["status"] == "unavailable")
                if present:
                    t.check(f"unavailable ({reason})" in r.out, f"{cid}: unavailable ({reason}) is shown", reqs="SB-083")
            t.check(not re.search(r"\d+% .*unavailable", r.out), "an available metric never shows the word", reqs="SB-083")
