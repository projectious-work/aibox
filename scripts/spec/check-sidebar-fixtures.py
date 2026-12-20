#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of harness-sidebar@v1 or @v2 (roadmap V1-17): schemas, fixtures, goldens and traceability.

Usage: check-sidebar-fixtures.py [check|goldens] [--version 1|2]   (default: check, version 2)

* check (default): schemas are Draft 2020-12 with the $id of this version; valid fixtures validate and invalid
  ones are rejected; every golden equals harness_sidebar_reference.py; INDEX.json lists exactly the files under
  fixtures/; requirements and journeys cite each other; the interface catalog agrees with the frozen
  terminal-workspace@v3, harness-state@v2 and workspace-customization@v1; the keys of the snippet collide with
  no key of terminal-workspace@v3; the v0 inventory cites existing requirements and, where origin/lts/v0
  resolves, the git blob of each source; the rendering holds no escape sequence outside the allowed set; no
  canary reaches a golden; the status in SPEC.toml agrees with the presence of FREEZE.sha256.
* version 2 also checks the snippet against tmux 3.5a where tmux is found (fixtures/snippet/refusal.json: a refused or missing
  command never puts a pane into a mode), the argument rule of tmux (fixtures/tmux/args.json) and the new goldens.
* goldens: regenerate the golden files and INDEX.json from the reference model.
Exits non-zero on any difference.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

import spec_paths
from spec_paths import REPO, TERMINAL_WORKSPACE_V3 as TW, HARNESS_STATE as HS, WORKSPACE_CUSTOMIZATION as WC, SETTINGS_AND_LOGGING as SL
import harness_sidebar_reference as ref

VERSION = 2
for _i, _a in enumerate(sys.argv):
    if _a == "--version":
        VERSION = int(sys.argv[_i + 1])
        del sys.argv[_i:_i + 2]
        break
ROOT = spec_paths.HARNESS_SIDEBAR_V1 if VERSION == 1 else spec_paths.HARNESS_SIDEBAR_V2

FX = ROOT / "fixtures"
problems: list[str] = []


def fail(msg):
    problems.append(msg)


def load(rel):
    return json.loads((ROOT / rel).read_text())


def dump(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


I = ref.load(ROOT)
ALLOWED_SGR = {"\x1b[0m", "\x1b[1m", "\x1b[2m", "\x1b[31m", "\x1b[32m", "\x1b[33m", "\x1b[36m"}


def snapshots():
    out = {}
    for c in load("fixtures/snapshot/cases.json")["cases"]:
        out[c["id"]] = ref.build_snapshot(I, c)
    return out


def ingest_case(ing, c):
    text = c.get("text")
    if "pad" in c:
        text = '{"pad":"' + "a" * c["pad"] + '"}'
    return ref.ingest(I, ing["source"], c.get("payload"), c["env"], ing["now"], c.get("existing"), text)


def compute():
    g = {}
    g["state/cases.golden.json"] = dump({c["id"]: ref.derive_state(I, c["row"], c["now"]) for c in load("fixtures/state/cases.json")["cases"]})
    g["listing/cases.golden.json"] = dump({c["id"]: ref.parse_listing(I, c["text"]) for c in load("fixtures/listing/cases.json")["cases"]})
    pins = lambda p: {"claude-statusline": p}
    g["metrics/cases.golden.json"] = dump({c["id"]: ref.evaluate_metric(I, c["metric"], c["harness"], c["record"], pins(c["pin"]), c["now"], c["pane"]) for c in load("fixtures/metrics/cases.json")["cases"]})
    ing = load("fixtures/ingest/cases.json")
    g["ingest/cases.golden.json"] = dump({"cases": {c["id"]: ingest_case(ing, c) for c in ing["cases"]},
                                          "accountMerge": {c["id"]: (ref.merge_account(c["existing"], c["new"], ing["now"]) if VERSION >= 2 else ref.merge_account(c["existing"], c["new"])) for c in ing["accountMerge"]}})
    g["settings/cases.golden.json"] = dump({c["id"]: ref.resolve_settings(I, c["definition"]) for c in load("fixtures/settings/cases.json")["cases"]})
    g["layout/cases.golden.json"] = dump({c["id"]: ref.resolve_layout(I, c["desired"], c["configured"], c["windowWidth"], c["windowHeight"]) for c in load("fixtures/layout/cases.json")["cases"]})
    if VERSION >= 2:
        g["lastpane/cases.golden.json"] = dump({c["id"]: ref.sidebar_alone(c["rows"], c["paneId"]) for c in load("fixtures/lastpane/cases.json")["cases"]})
        g["dirs/cases.golden.json"] = dump({c["id"]: ref.resolve_dirs(c["env"]) for c in load("fixtures/dirs/cases.json")["cases"]})
        g["tmux/args.golden.json"] = dump({v: ref.tmux_arg(v) for v in load("fixtures/tmux/args.json")["values"]})
    snaps = snapshots()
    g["snapshot/cases.golden.json"] = dump(snaps)
    g["render/cases.golden.json"] = dump({c["id"]: ref.render(I, snaps[c["snapshot"]], c["width"], c["height"], c["color"], c["selected"]) for c in load("fixtures/render/cases.json")["cases"]})
    snaps2 = snaps
    red = {}
    for c in load("fixtures/redraw/cases.json")["cases"]:
        r = ref.redraw(I, snaps2[c["snapshot"]], c["now"])
        red[c["id"]] = {"snapshot": r, "lines": ref.render(I, r, c["width"], c["height"], False, 0)}
    g["redraw/cases.golden.json"] = dump(red)
    used = ref.used_keys(TW)
    kc = load("fixtures/keys/cases.json")
    g["keys/cases.golden.json"] = dump({"bound": [{**k, "collides": (k["table"], k["key"]) in used} for k in kc["bound"]],
                                        "negatives": [{**k, "collides": (k["table"], k["key"]) in used} for k in kc["negatives"]]})
    return g


def all_files():
    return sorted(str(p.relative_to(FX)) for p in FX.rglob("*") if p.is_file() and p.name != "INDEX.json")


def write_goldens():
    for rel, text in compute().items():
        p = FX / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (FX / "INDEX.json").write_text(dump({"schemaVersion": "aibox.fixture-index/v1", "note": "Lists every file under fixtures/ except this one; goldens are generated by scripts/spec/check-sidebar-fixtures.py goldens.", "files": all_files()}))


def registry():
    res = []
    for p in (SL / "schemas").glob("*.schema.json"):
        s = json.loads(p.read_text())
        res.append((s["$id"], Resource.from_contents(s)))
    for p in (ROOT / "schemas").glob("*.schema.json"):
        s = json.loads(p.read_text())
        res.append((s["$id"], Resource.from_contents(s)))
    return Registry().with_resources(res)


def tmux_proof(snippet):
    """SB-122: with real tmux, a refused or missing command shows the message and puts no pane into a mode. Skipped (printed)
    where no tmux 3.x is found; the gate image has tmux 3.5a."""
    import fcntl
    import pty
    import select
    import struct
    import termios
    tmux = shutil.which("tmux")
    if not tmux:
        print("note: tmux not found, the snippet is not run against tmux")
        return
    cfg = load("fixtures/snippet/refusal.json")
    for trig in cfg["triggers"]:
        for case in cfg["cases"]:
            d = tempfile.mkdtemp(prefix="sbspec")
            sock, calls, binp = f"{d}/sock", f"{d}/calls", f"{d}/bin"
            os.mkdir(binp)
            if not case.get("missing"):
                body = f"#!/bin/sh\necho \"$@\" >> {calls}\n"
                if case["exit"]:
                    text = case["output"].replace("touch MARK", f"touch {d}/MARK")
                    body += f"printf '%s\\n' '{text}' >&2\n"
                body += f"exit {case['exit']}\n"
                with open(f"{binp}/aibox-sidebar", "w") as f:
                    f.write(body)
                os.chmod(f"{binp}/aibox-sidebar", 0o755)
            conf = f"{d}/t.conf"
            only = "client-attached" if trig["keys"] is None else f"bind-key -T prefix {trig['keys'].split()[-1]} "
            with open(conf, "w") as f:  # one binding or the hook per run, so that the attach hook does not answer a key
                f.write("\n".join(l for l in snippet.splitlines() if l.startswith("#") or only in l) + "\n")
            env = dict(os.environ, PATH=(f"{binp}:" if not case.get("missing") else "") + "/usr/bin:/bin", TERM="xterm-256color", HOME=d, LC_ALL="C.UTF-8")
            env.pop("TMUX", None)
            run = lambda *a: subprocess.run([tmux, "-S", sock, *a], env=env, capture_output=True, text=True, timeout=20)
            pid = None
            try:
                sub_ = subprocess.run([tmux, "-S", sock, "-f", conf, "new-session", "-d", "-s", "s", "-x", "100", "-y", "30", "sh -c 'while :; do sleep 1; done'"], env=env, capture_output=True, text=True, timeout=20)
                if sub_.returncode:
                    fail(f"refusal {trig['id']}/{case['id']}: tmux did not start: {sub_.stderr[:100]}")
                    continue
                run("split-window", "-d", "-t", "s", "sh -c 'while :; do sleep 1; done'")
                pid, fd = pty.fork()
                if pid == 0:
                    os.execvpe(tmux, [tmux, "-S", sock, "attach", "-t", "s"], env)
                fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))

                def drain(sec):
                    end = time.time() + sec
                    while time.time() < end:
                        if select.select([fd], [], [], 0.1)[0]:
                            try:
                                os.read(fd, 65536)
                            except OSError:
                                return
                drain(1.0)
                if trig["keys"]:
                    os.write(fd, b"\x02" + trig["keys"].split()[-1].encode())
                drain(1.5)
                modes = [l for l in run("list-panes", "-t", "s", "-F", "#{pane_in_mode}").stdout.split() if l != "0"]
                shown = [l for l in run("show-messages").stdout.splitlines() if " message: " in l and cfg["message"] in l]
                called = os.path.exists(calls)
                where = f"snippet {trig['id']}/{case['id']}"
                if modes:
                    fail(f"{where}: a pane is in a mode")
                if bool(shown) != case["expectMessage"]:
                    fail(f"{where}: message shown {bool(shown)}, expected {case['expectMessage']}")
                if len(shown) > 1:
                    fail(f"{where}: the message is shown more than once")
                if called != case["expectCalled"]:
                    fail(f"{where}: called {called}")
                if called and open(calls).read().split() != trig["argv"]:
                    fail(f"{where}: argv {open(calls).read().split()}")
                if os.path.exists(f"{d}/MARK"):
                    fail(f"{where}: the marker file exists: a format was executed")
            finally:
                run("kill-server")
                if pid:
                    try:
                        os.kill(pid, 9)
                        os.waitpid(pid, 0)
                    except OSError:
                        pass
                shutil.rmtree(d, ignore_errors=True)


def tmux_args_proof():
    tmux = shutil.which("tmux")
    if not tmux:
        return
    d = tempfile.mkdtemp(prefix="sbspec")
    sock = f"{d}/sock"
    try:
        subprocess.run([tmux, "-S", sock, "-f", "/dev/null", "new-session", "-d", "-s", "q", "sleep 30"], check=True, capture_output=True, timeout=20)
        for v in load("fixtures/tmux/args.json")["values"]:
            if v == "":
                continue
            out = subprocess.run([tmux, "-S", sock, "display-message", "-p", "-t", "q", "--", ref.tmux_arg(v)], capture_output=True, text=True, timeout=20).stdout.rstrip("\n")
            if out != v:
                fail(f"tmux.argumentRule: {v!r} reads as {out!r}")
    finally:
        subprocess.run([tmux, "-S", sock, "kill-server"], capture_output=True)
        shutil.rmtree(d, ignore_errors=True)


def check_v2(snippet):
    msg = I["keys"]["refusal"]["message"]
    if snippet.count(msg) != 3:
        fail("the snippet must hold the refusal message exactly three times (two keys and the hook)")
    if I["keys"]["hookCommand"].replace('"', '\\"') not in snippet:
        fail("the snippet lacks keys.hookCommand")
    for line in snippet.splitlines():
        if line.startswith("#"):
            continue
        if "run-shell" in line:
            fail("the snippet runs a command with run-shell, which shows the output of a refusal in a pane")
        if re.search(r"#\(|\$\(|\$\{|`", line):
            fail("the snippet holds a command or format substitution")
    for c in load("fixtures/cli/triggers.json")["cases"]:
        if c["code"] is not None and (c["code"] not in I["errors"]["codes"] or I["errors"]["codes"][c["code"]]["exit"] != c["exit"]):
            fail(f"cli trigger {c['argv']}: code and exit differ from errors.codes")
    tmux_proof(snippet)
    tmux_args_proof()


def check():
    reg = registry()
    schemas = {}
    for p in sorted((ROOT / "schemas").glob("*.schema.json")):
        s = json.loads(p.read_text())
        Draft202012Validator.check_schema(s)
        want = f"https://github.com/projectious-work/aibox/blob/main/spec/harness-sidebar/v{VERSION}/schemas/{p.name}"
        if s.get("$id") != want:
            fail(f"{p.name}: $id {s.get('$id')}")
        schemas[p.name.removesuffix(".schema.json")] = Draft202012Validator(s, format_checker=FormatChecker(), registry=reg)

    # status and freeze
    toml = (ROOT / "SPEC.toml").read_text()
    frozen = (ROOT / "FREEZE.sha256").exists()
    if f'status = "{"frozen" if frozen else "draft"}"' not in toml:
        fail("SPEC.toml status and FREEZE.sha256 disagree")

    index = load("fixtures/INDEX.json")
    if all_files() != sorted(index["files"]):
        fail(f"INDEX.json differs from disk: {sorted(set(all_files()) ^ set(index['files']))[:5]}")

    def valid(name, doc, where):
        errs = [e.message[:160] for e in schemas[name].iter_errors(doc)]
        if errs:
            fail(f"{where}: not valid under {name}: {errs[:2]}")

    def invalid(name, doc, where):
        if not list(schemas[name].iter_errors(doc)):
            fail(f"{where}: accepted by {name} but listed invalid")

    for f in ("delivery/pins.draft.json", "delivery/pins.verified-example.json"):
        valid("pins", load("fixtures/" + f), f)
    for p in sorted((FX / "delivery/invalid").glob("*.json")):
        invalid("pins", json.loads(p.read_text()), str(p.relative_to(FX)))
    valid("host-evidence", load("fixtures/evidence/host-evidence.example.json"), "evidence example")
    if VERSION >= 2:
        valid("host-evidence", load("fixtures/evidence/incomplete.example.json"), "evidence with an incomplete check")
    for p in sorted((FX / "evidence/invalid").glob("*.json")):
        invalid("host-evidence", json.loads(p.read_text()), str(p.relative_to(FX)))
    for e in load("fixtures/logs/valid.json")["events"]:
        valid("log-event", e, "logs/valid.json")
    for e in load("fixtures/logs/invalid.json")["events"]:
        invalid("log-event", e, "logs/invalid.json " + e["event"])
    for k, v in I["errors"]["codes"].items():
        valid("sidebar-error", {"schemaVersion": "aibox.sidebar-error/v1", "code": k, "message": "x", "nextAction": v["nextAction"], "exit": v["exit"]}, "error " + k)
    invalid("sidebar-error", {"schemaVersion": "aibox.sidebar-error/v1", "code": "usage_error", "message": "bad\x1b[31m", "nextAction": "none", "exit": 2}, "error with escape")
    marker = {"featureVersion": "1.0.0", "assetRoot": "/usr/local/share/aibox/1.0.0/sidebar/", "items": [{"name": "aibox-sidebar", "kind": "built", "value": "1.0.0", "sha256": "a" * 64}, {"name": "claude-statusline", "kind": "provider-source", "value": None}]}
    valid("feature-marker", marker, "marker")
    invalid("feature-marker", {**marker, "assetRoot": "/tmp/"}, "marker assetRoot")

    # goldens
    gold = compute()
    for rel, text in gold.items():
        p = FX / rel
        if not p.is_file() or p.read_text() != text:
            fail(f"golden {rel} differs from the reference model")
    snaps = snapshots()
    for k, s in snaps.items():
        valid("sidebar-snapshot", s, "snapshot " + k)
    once = {**snaps["three-harnesses"], "setup": {"enabled": True, "terminalFeature": True, "snippetIncluded": None, "keysBound": False, "sources": [{"id": "claude-statusline", "qualified": True}]}}
    valid("sidebar-snapshot", once, "once with setup")
    invalid("sidebar-snapshot", {**snaps["three-harnesses"], "extra": 1}, "snapshot extra member")
    bad = json.loads(json.dumps(snaps["three-harnesses"]))
    bad["harnesses"][0]["metrics"]["context"] = {"status": "available", "value": {"usedTokens": 1, "windowTokens": 2, "usedPercent": 50}, "source": "claude-statusline", "observedAt": "2026-01-01T00:00:00Z", "ageSeconds": 1, "stale": False, "reason": "no_source"}
    invalid("sidebar-snapshot", bad, "available metric with a reason")
    for k, v in json.loads(gold["redraw/cases.golden.json"]).items():
        valid("sidebar-snapshot", v["snapshot"], "redraw " + k)
    ing = json.loads(gold["ingest/cases.golden.json"])
    for cid, r in ing["cases"].items():
        for rec in r["records"]:
            valid("metrics-record", rec, "ingest " + cid)
        if load("fixtures/ingest/cases.json")["canary"] in json.dumps(r):
            fail(f"ingest {cid}: the canary reached a record")
        for bad_word in ("secret-project", "abcd-1234", ".jsonl", "Model "):
            if bad_word in json.dumps(r):
                fail(f"ingest {cid}: {bad_word} reached a record")
    for cid, r in json.loads(gold["settings/cases.golden.json"]).items():
        valid("sidebar-settings", r, "settings " + cid)
    rec0 = ing["cases"]["full-payload"]["records"]
    invalid("metrics-record", {**rec0[0], "extra": "x"}, "record extra member")
    invalid("metrics-record", {**rec0[0], "metrics": {"fiveHour": rec0[1]["metrics"]["fiveHour"]}}, "session record with an allowance")
    invalid("metrics-record", {k: v for k, v in rec0[0].items() if k != "paneId"}, "session record without pane")
    invalid("metrics-record", {**rec0[1], "paneId": "%1"}, "account record with a pane")
    for rec in rec0:
        if len(json.dumps(rec)) > I["records"]["maxBytes"]:
            fail("a record exceeds records.maxBytes")

    # rendering: widths, escapes, controls
    rend = json.loads(gold["render/cases.golden.json"])
    rcases = [(c["id"], c["width"], c["height"], c["color"], rend[c["id"]]) for c in load("fixtures/render/cases.json")["cases"]]
    rcases += [("redraw " + k, c["width"], c["height"], False, json.loads(gold["redraw/cases.golden.json"])[k]["lines"])
               for c in load("fixtures/redraw/cases.json")["cases"] for k in [c["id"]]]
    for cid, cwid, chei, ccol, lines in rcases:
        for line in lines:
            plain = line
            for m in re.findall(r"\x1b\[[0-9;]*m", line):
                if m not in ALLOWED_SGR:
                    fail(f"render {cid}: escape {m!r} not allowed")
                plain = plain.replace(m, "")
            if not ccol and plain != line:
                fail(f"render {cid}: escape sequence without colour")
            if re.search(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", plain):
                fail(f"render {cid}: control or bidi character in {plain!r}")
            if ref.width(plain) > cwid:
                fail(f"render {cid}: line wider than {cwid}: {plain!r}")
        if len(lines) > chei:
            fail(f"render {cid}: more lines than the height")
        if cwid < 4:  # version 2: the header is cut to the width (SB-084)
            if lines and not ("Harnesses".startswith(lines[0].rstrip("…")) and lines[0] != ""):
                fail(f"render {cid}: the first line is not the cut header")
        elif lines and not re.match(r"(\x1b\[1m)?(HS|Harnesses)", lines[0]) :
            fail(f"render {cid}: the first line is not the header")

    # keys
    kg = json.loads(gold["keys/cases.golden.json"])
    if any(k["collides"] for k in kg["bound"]):
        fail("a bound key collides with terminal-workspace@v3")
    if not all(k["collides"] for k in kg["negatives"]):
        fail("a negative key does not collide: the used set is incomplete")
    snippet = (FX / "snippet/sidebar.tmux.conf").read_text()
    if VERSION >= 2:
        check_v2(snippet)
    for row in I["keys"]["prefixTable"]:
        if f"bind-key -T prefix {row['key']} {row['command']}" not in snippet:
            fail(f"snippet lacks the binding of {row['key']}")
    if [b["key"] for b in load("fixtures/keys/cases.json")["bound"]] != [r["key"] for r in I["keys"]["prefixTable"]]:
        fail("keys/cases.json differs from keys.prefixTable")
    if f"client-attached[{I['tmux']['hook']['index']}]" not in snippet:
        fail("snippet lacks the hook")
    if I["tmux"]["hook"]["index"] == 90 or "pane-died[90]" in snippet:
        fail("the hook index of terminal-workspace is used")
    if set(I["tmux"]["allowedCommands"]) & set(I["tmux"]["forbiddenCommands"]):
        fail("tmux commands are both allowed and forbidden")
    for line in snippet.splitlines():
        if line.startswith("bind-key") and "send-keys" in line:
            fail("snippet sends keys")

    # agreement with frozen contracts
    twi = json.loads((TW / "interfaces.json").read_text())
    att = twi["attention"]
    if set(I["state"]["fromAttention"]) != set(att["states"]):
        fail("state.fromAttention differs from terminal-workspace attention.states")
    levels = {h: "manual" for h in I["harnesses"]}
    for h, v in att["integrations"].items():
        if h != "others":
            levels[h] = v["level"]
    for h, v in I["harnesses"].items():
        if v["integration"] != levels[h]:
            fail(f"integration of {h}: {v['integration']} differs from terminal-workspace ({levels[h]})")
    hs = json.loads((HS / "schemas/harness-state.schema.json").read_text())
    ids = hs["properties"]["harnesses"]["items"]["properties"]["id"]["enum"]
    if sorted(ids) != sorted(I["harnesses"]):
        fail("harness ids differ from harness-state@v2")
    fmt = I["tmux"]["listPanes"]["format"]
    opts = re.findall(r"#\{@([a-z_]+)\}", fmt)
    for o in opts:
        if o != "aibox_role" and not o.startswith("aibox_attention_"):
            fail(f"list-panes option {o} is not a role or attention option")
        if o.startswith("aibox_attention_") and o.removeprefix("aibox_attention_") not in att["paneOptions"]:
            fail(f"list-panes option {o} is not a pane option of terminal-workspace@v3")
    if len(fmt.split("\t")) != len(I["tmux"]["listPanes"]["fields"]):
        fail("list-panes format and fields differ in length")
    if att["limits"]["message"] != "title.message-max-length" or I["state"]["messageMax"] > 256:
        fail("message limit")
    wc = json.loads((WC / "schemas/customization.schema.json").read_text())
    sb = wc["properties"]["workspace"]["properties"]["sidebar"]
    if set(sb["properties"]) != set(I["settings"]["defaults"]) or sb["properties"]["width"]["minimum"] != I["layout"]["minWidth"] or sb.get("additionalProperties") is not False:
        fail("settings differ from workspace-customization@v1 schema")
    if not (I["layout"]["minWidth"] <= I["layout"]["defaultWidth"] <= I["layout"]["maxWidth"]) or I["settings"]["defaults"]["width"] != I["layout"]["defaultWidth"]:
        fail("layout widths")
    if I["cadence"]["periodMilliseconds"] < 1000 or I["freshness"]["collectionStaleSeconds"] != 10:
        fail("cadence or collection stale threshold differs from chapter 18")
    ch18 = (REPO / "docs/product/v1/18-operational-contracts.md").read_text()
    if "stale after 10 seconds by default" not in ch18:
        fail("chapter 18 no longer states the stale default")
    # the closed lists
    for c in I["errors"]["codes"]:
        if c not in I["executables"]["exit"]["3"] + I["executables"]["exit"]["4"] + "usage_error":
            fail(f"error code {c} not in executables.exit")
    # no secret-like string outside the fixtures that carry the canaries on purpose
    for p in list(ROOT.rglob("*")) + [REPO / "scripts/spec/harness_sidebar_reference.py"]:
        rel = str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else ""
        if not p.is_file() or rel.startswith(("fixtures/ingest/", "fixtures/secrets/")) or p.suffix not in (".md", ".json", ".toml", ".py", ".conf"):
            continue
        if re.search(r"sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}", p.read_text()):
            fail(f"{p.relative_to(REPO)}: holds a secret-like string")

    # v0 sources
    res = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--verify", "-q", "origin/lts/v0"], capture_output=True, text=True)
    v0_ok = res.returncode == 0
    for src in I["v0Mapping"]["sources"]:
        if not re.fullmatch(r"[0-9a-f]{40}", src["blob"]):
            fail(f"v0 blob of {src['path']} malformed")
        if v0_ok:
            r = subprocess.run(["git", "-C", str(REPO), "rev-parse", f"origin/lts/v0:{src['path']}"], capture_output=True, text=True)
            if r.stdout.strip() != src["blob"]:
                fail(f"v0 blob of {src['path']} differs: {r.stdout.strip()}")
    # the branch moves (security fixes); the commit that the inventory names must stay in its history and every blob above must still match
    if v0_ok and subprocess.run(["git", "-C", str(REPO), "merge-base", "--is-ancestor", I["v0Mapping"]["commit"], "origin/lts/v0"], capture_output=True).returncode != 0:
        fail("the v0 commit of the inventory is not in the history of origin/lts/v0")

    # traceability
    req = (ROOT / "requirements.md").read_text()
    jny = (ROOT / "journeys.md").read_text()
    rows = re.findall(r"^\| (SB-\d{3}) \|.*\| ([^|]+) \|$", req, re.M)
    req_ids = [r[0] for r in rows]
    if len(set(req_ids)) != len(req_ids):
        fail("duplicate requirement id")
    journeys = re.findall(r"^### (J-SB-\d{2}):", jny, re.M)
    cited = set()
    for rid, js in rows:
        found = re.findall(r"J-SB-\d{2}", js)
        if not found:
            fail(f"{rid}: cites no journey")
        for j in found:
            cited.add(j)
            if j not in journeys:
                fail(f"{rid}: cites unknown journey {j}")
    for j in journeys:
        if j not in cited:
            fail(f"{j}: cited by no requirement")
    kinds = {}
    for block in re.split(r"^### ", jny, flags=re.M)[1:]:
        jid = block[:7]
        covers = set(re.findall(r"SB-\d{3}", re.search(r"\*\*Covers:\*\* (.*)", block).group(1)))
        kinds[jid] = re.search(r"\*\*Kind:\*\* ([a-z-]+)", block).group(1)
        expect = {rid for rid, js in rows if jid in js}
        if covers != expect:
            fail(f"{jid}: Covers differs from the requirement table: {sorted(covers ^ expect)[:4]}")
    if set(kinds.values()) != {"offline", "offline-tmux", "host"}:
        fail("journey kinds must be offline, offline-tmux and host")
    for m in set(re.findall(r"(?<![0-9A-Za-z-])SB-\d{3}", json.dumps(I) + req)):
        if m not in req_ids:
            fail(f"unknown requirement {m}")
    for m in set(re.findall(r"J-SB-\d{2}", json.dumps(I) + req)):
        if m not in journeys:
            fail(f"unknown journey {m}")
    for item in I["v0Mapping"]["inventory"]:
        if item["disposition"] not in ("preserved", "changed", "dropped") or not item["reason"]:
            fail(f"v0 row {item['id']}: disposition or reason")
        if item["source"] not in [s["path"] for s in I["v0Mapping"]["sources"]]:
            fail(f"v0 row {item['id']}: source")
    qs = set(I["ownerQuestions"]["questions"])
    for m in set(re.findall(r"\((Q\d+)\)", req)):
        if m not in qs:
            fail(f"requirement marker {m} has no owner question")
    for q in qs:
        if f"({q})" not in req:
            fail(f"owner question {q} has no marked requirement")
    for g in re.findall(r"\bG\d\b", req + jny + (ROOT / "overview.md").read_text()):
        if g not in I["gaps"]:
            fail(f"unknown gap {g}")
    pages = load("fixtures/docs/required.json")["pages"]
    if sorted("docs-site/content/docs/workspace/sidebar/" + p for p in pages) != sorted(I["docs"]["pages"]):
        fail("docs/required.json pages differ from docs.pages")
    for rid in req_ids:
        if not re.search(r"\b(shall|shall not)\b", re.search(rf"^\| {rid} \|(.*?)\|", req, re.M).group(1)):
            fail(f"{rid}: no shall")
    return len(req_ids), len(journeys), len(all_files())


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mode == "goldens":
        write_goldens()
        print("goldens written")
        sys.exit(0)
    n = check()
    if problems:
        print("\n".join(problems[:60]))
        print(f"{len(problems)} problems")
        sys.exit(1)
    print(f"harness-sidebar@v{VERSION}: {n[0]} requirements, {n[1]} journeys, {n[2]} fixtures ok")
