#!/usr/bin/env python3
"""V1-17 host gate: journeys J-SB-18 to J-SB-20 of harness-sidebar@v2 (linux/amd64 + Docker).

NOT RUN AGAINST A HOST by its author: only `--selftest` has run (stand-in product on a local tmux and a real pseudo-terminal).

    python3 scripts/verify-v1-17-host.py --confirm-disposable --aibox PATH --output ABS_DIR --container NAME \
        [--journey J-SB-18 ...] [--human-evidence FILE] [--terminal-evidence DIR] [--soak-seconds 600]
    python3 scripts/verify-v1-17-host.py --selftest

`--container` names a running container that a human prepared from `aibox up --project examples/customized` (with the Feature
workspace/sidebar and workspace.sidebar.enabled true); `--container-without` names the one rebuilt without the Feature. The script
runs only `docker exec` into these and never creates, removes or prunes anything outside its own output directory.
Evidence: OUT/<journey>.json, valid against docs/specs/harness-sidebar/v2/schemas/host-evidence.schema.json (booleans, versions, integers).
A check that did not run is a failed result. J-SB-19 is the human-run qualification step: its result is its evidence, not a gate (SB-112).
Exit status: 0 every selected journey passed (J-SB-19 aside); 1 a journey failed; 2 usage, refusal or infrastructure error.
"""
from __future__ import annotations

import argparse
import hashlib
import pwd
import contextlib
import json
import os
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tests/acceptance/v1-17"))
sys.path.insert(0, str(REPO / "scripts/spec"))
from sb17 import lib  # noqa: E402
from sb17.lib import I, Pty, fx, ref  # noqa: E402

ALL = ["J-SB-18", "J-SB-19", "J-SB-20"]
SPEC = REPO / "docs/specs/harness-sidebar/v2"
SRC = "claude-statusline"


class Env:
    """Commands in a container (prefix = docker exec) or, for the selftest, in a local sandbox (prefix empty)."""

    def __init__(self, prefix: list[str], env: dict | None = None, home: Path | None = None, strace: str | None = "strace"):
        self.prefix, self.base_env, self.home, self.strace = prefix, dict(env or {}), home, strace

    def argv(self, argv, env=None):
        e = {**self.base_env, **(env or {})}
        if self.prefix and self.prefix[0] == "docker":
            envs = [x for k, v in e.items() for x in ("-e", f"{k}={v}")]
            return [*self.prefix[:3], *envs, *self.prefix[3:], *argv], None
        return [*self.prefix, *argv], {**os.environ, **e} if not e.get("_CLEAN") else e

    def run(self, argv, *, stdin: bytes | None = None, env=None, timeout=90):
        a, e = self.argv(argv, env)
        try:
            p = subprocess.run(a, input=stdin, capture_output=True, env=e, timeout=timeout)
            return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            return None, "", "timeout"

    def sh(self, script: str, **kw):
        return self.run(["sh", "-c", script], **kw)

    def pty(self, argv, rows=50, cols=160, env=None):
        a, e = self.argv(argv, env)
        if a[:2] == ["docker", "exec"]:
            a = [a[0], a[1], "-it", *a[2:]]
            a = [x for i, x in enumerate(a) if not (x == "-i" and a[i - 1] == "exec")]
        return Pty(a, e or dict(os.environ), Path(self.home or "/"), rows=rows, cols=cols)


class Results:
    def __init__(self, jid):
        self.jid, self.results, self.measure, self.sources, self.canary = jid, [], {}, [], False
        self.diag: list[str] = []

    def check(self, name: str, ok: bool, why: str = ""):
        self.results.append({"check": name, "passed": bool(ok)})
        if not ok:
            self.diag.append(f"{name}: {why}"[:2000])

    def doc(self, commit: str, tmux_v: str) -> dict:
        d = {"schemaVersion": "aibox.sidebar-evidence/v1", "journey": self.jid, "commit": commit,
             "host": {"os": "linux", "arch": "amd64", "engine": "docker", "disposable": True, "tmuxVersion": tmux_v}, "results": self.results, "canaryFound": self.canary}
        if self.measure:
            d["measurements"] = self.measure
        if self.sources:
            d["sources"] = self.sources
        return d


def wait(fn, limit=30.0):
    return lib.poll(fn, limit, 0.2)


def tm(env: Env, *a):
    return env.run(["tmux", "-S", SOCK, *a])


# R-SOCKET (READINGS.md): aibox-agent-signal acts only on $HOME/.tmux/aibox.sock (TW-004); a private socket made every signal a no-op.
SOCK = "/root/.tmux/aibox.sock"
SETUP = {"home": "/tmp/sb17-home", "share": "/usr/local/share/aibox", "bin": "/usr/local/bin/aibox-sidebar", "owner": "755:root"}


def start_server(env: Env, panes: int, conf: str | None = None):
    env.sh(f"mkdir -p {os.path.dirname(SOCK)}")
    env.run(["tmux", "-S", SOCK, "kill-server"])
    cmd = ["tmux", "-S", SOCK] + (["-f", conf] if conf else ["-f", "/dev/null"]) + ["new-session", "-d", "-s", "main", "-n", "w1", "-x", "160", "-y", "50", "sh -c 'claude 3600; exec sh'"]
    env.run(cmd)
    for i in range(panes - 1):  # a window of 50 rows holds only a few panes: the other harness panes get windows of the same session
        env.run(["tmux", "-S", SOCK, "split-window" if i < 3 else "new-window", "-d", "-t", "main:w1" if i < 3 else "main:", "sh -c 'claude 3600; exec sh'"])
    pid = tm(env, "display-message", "-p", "#{pid}")[1].strip()
    return {"TMUX": f"{SOCK},{pid},0"}


def panes(env: Env):
    out = tm(env, "list-panes", "-s", "-t", "main", "-F", "#{pane_id}\t#{pane_pid}\t#{@aibox_role}\t#{pane_width}")[1]
    return [dict(zip(("id", "pid", "role", "width"), ln.split("\t"))) for ln in out.splitlines() if ln.count("\t") == 3]


def once(env: Env, tenv: dict, pane: str):
    r = env.run(["aibox-sidebar", "once", "--format", "json"], env={**tenv, "TMUX_PANE": pane})
    try:
        return json.loads(r[1])
    except ValueError:
        return None


# ---------------------------------------------------------------------------------------------------------------- J-SB-18
def j18(env: Env, env_without: Env | None, ctx) -> Results:
    R = Results("J-SB-18")
    canaries = fx("secrets/canaries.json")["canaries"]
    code, out, _ = env.sh(f"test -x {SETUP['bin']} && stat -L -c %a:%U {SETUP['bin']} && cat {SETUP['share']}/sidebar/feature.json")
    m = None
    with contextlib.suppress(ValueError, IndexError):
        m = json.loads(out.split("\n", 1)[1])
    R.check("feature_installs", code == 0 and out.startswith(SETUP["owner"]) and m is not None and not lib.schema_errors("feature-marker", m, REPO), out[:200])
    if env_without is None:
        R.check("absence_without_feature", False, "no --container-without: the rebuilt container without the Feature was not given")
    else:
        c2, o2, _ = env_without.sh(f"ls {SETUP.get('without_bin', SETUP['bin'])} {SETUP.get('without_share', SETUP['share'])}/sidebar {SETUP.get('without_share', SETUP['share'])}/1.0.0/sidebar 2>&1 | grep -v 'No such file'; command -v aibox-sidebar")
        R.check("absence_without_feature", o2.strip() == "", o2[:200])
    snippet = f"{SETUP['share']}/sidebar/sidebar.tmux.conf"
    conf = f"{SETUP['home']}/user.conf"
    env.sh(f"mkdir -p {SETUP['home']} && printf 'source-file -q {snippet}\\n' > {conf}")
    tenv = start_server(env, 3, conf)
    pn = [p["id"] for p in panes(env)]
    cl = env.pty(["tmux", "-S", SOCK, "attach", "-t", "main"])
    try:
        R.check("sidebar_opens_on_attach", bool(wait(lambda: [p for p in panes(env) if p["role"] == "sidebar"], 25)), str(panes(env)))
        keys = tm(env, "list-keys", "-T", "prefix")[1]
        R.check("keys_bound_after_snippet", sum(1 for l in keys.splitlines() if "aibox-sidebar" in l and re.search(r"\b(S|e)\b", l)) == 2, keys[-300:])
        for p, st in zip(pn, ("working", "question", "done")):
            env.run(["aibox-agent-signal", st, "--harness", "claude", "--message", "ok?"], env={**tenv, "TMUX_PANE": p})
        want = ["working", "waiting_for_user", "done"]
        R.check("state_follows_signals", bool(wait(lambda: [h["state"] for h in (once(env, tenv, pn[0]) or {}).get("harnesses", [])] == want)), "")
        d = once(env, tenv, pn[0])
        ok = d is not None and not lib.schema_errors("sidebar-snapshot", d, REPO) and all(h["state"] != "unknown" for h in d["harnesses"]) and all(
            m_["status"] == "available" or m_.get("reason") in I["unavailableReasons"] for h in d["harnesses"] for m_ in h["metrics"].values())
        R.check("demo_once_json", ok, json.dumps(d)[:300] if d else "no document")
    finally:
        cl.close()
    for c in canaries:
        env.run(["aibox-sidebar", "ingest", "--source", SRC], stdin=json.dumps({"apiKey": c, "version": "2.1.5", "cwd": "/w/secret-project"}).encode(), env={**tenv, "TMUX_PANE": pn[0], "ANTHROPIC_API_KEY": c})
    a_i, e_i = env.argv(["aibox-sidebar", "ingest", "--source", SRC], {**tenv, "TMUX_PANE": pn[0]})
    pi = subprocess.Popen(a_i, env=e_i, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    t0 = time.monotonic()
    pi.stdin.write(b'{"version":"2.1.5"')
    pi.stdin.flush()  # the document never ends
    done_i = wait(lambda: pi.poll() is not None, 10)
    code_i, out_i, err_i = pi.poll(), "", ""
    if not done_i:
        pi.kill()
    with contextlib.suppress(Exception):
        o_, e_ = pi.communicate(timeout=5)
        out_i, err_i = o_.decode("utf-8", "replace"), e_.decode("utf-8", "replace")
    ingest_ok = code_i == 0 and out_i == "" and err_i == "" and time.monotonic() - t0 < 10  # the check names are fixed by the evidence schema: this joins canary_absent
    ingest_why = f"ingest of an unfinished document: exit {code_i} after {time.monotonic() - t0:.1f} s, output {out_i[:80]!r} {err_i[:80]!r}; "
    hits = ctx.scan_container(env, canaries)
    R.canary = bool(hits)
    R.check("canary_absent", not hits and ingest_ok, ingest_why + ", ".join(hits)[:300])
    if not env.strace:
        R.check("no_network_socket", False, "strace is not available in the container")
    else:
        tr = f"{SETUP['home']}/net.txt"
        env.run([env.strace, "-f", "-qq", "-e", "trace=network", "-o", tr, "--", "aibox-sidebar", "once", "--format", "json"], env=tenv)
        env.run([env.strace, "-f", "-qq", "-e", "trace=network", "-o", tr + "2", "--", "aibox-sidebar", "ingest", "--source", SRC], stdin=b"{}", env=tenv)
        txt = env.sh(f"cat {tr} {tr}2")[1]
        R.check("no_network_socket", "AF_INET" not in txt, txt[:200])
    R.check("examples_customized_valid", ctx.up_equal(), "aibox up and start_environment differ or fail")
    R.check("terminal_journeys_unchanged", ctx.terminal_ok(), "no passing V1-11/V1-12 host evidence was given (--terminal-evidence)")
    return R


# ---------------------------------------------------------------------------------------------------------------- J-SB-19
def j19(env: Env, env_without, ctx) -> Results:
    R = Results("J-SB-19")
    doc, why = ctx.human_doc()
    if doc is None:
        R.check("source_pointers_match", False, "needs human: " + why)
        return R
    units = I["sources"][SRC]["units"]
    seen = doc.get("pointers", {})
    pm = all(p in seen and seen[p].get("exists") for p in units if not p.startswith("/rate_limits") or doc.get("rateLimits", True))
    tm_ = all(seen.get(p, {}).get("type") == u["type"] for p, u in units.items() if p in seen)
    ver = str(doc.get("version", ""))
    R.sources = [{"name": SRC, "harnessVersion": ver, "pointersMatch": bool(pm), "typesMatch": bool(tm_)}] if re.fullmatch(r"[0-9][0-9A-Za-z.+-]{0,31}", ver) else []
    R.check("source_pointers_match", bool(pm and tm_ and R.sources and all(doc.get("relations", {}).values())), "")
    R.check("record_has_no_payload_member", not re.search(r"sk-|/home/|transcript", json.dumps(doc)), "")
    return R


# ---------------------------------------------------------------------------------------------------------------- J-SB-20
def j20(env: Env, env_without, ctx) -> Results:
    R = Results("J-SB-20")
    tenv = start_server(env, 13, f"{SETUP['home']}/user.conf" if env.sh(f"test -f {SETUP['home']}/user.conf")[0] == 0 else None)
    pl = wait(lambda: panes(env) if len(panes(env)) >= 13 else None, 20) or panes(env)
    for p in pl[:12]:
        env.run(["aibox-agent-signal", "working", "--harness", "claude"], env={**tenv, "TMUX_PANE": p["id"]})
    shell = tm(env, "new-window", "-d", "-P", "-F", "#{pane_id}", "-t", "main", "sh")[1].strip()
    tm(env, "send-keys", "-t", pl[0]["id"], "seq 1 100000", "Enter")
    env.run(["aibox-sidebar", "open", "--window", tm(env, "display-message", "-p", "-t", "main:w1", "#{window_id}")[1].strip()], env={**tenv, "TMUX_PANE": pl[0]["id"]})
    sb = wait(lambda: [p for p in panes(env) if p["role"] == "sidebar"], 20)
    R.check("sidebar_opens_on_attach", bool(sb), "no sidebar pane")
    if not sb:
        return R
    pid = sb[0]["pid"]
    rss = lambda: int(re.search(r"VmRSS:\s+(\d+)", env.sh(f"cat /proc/{pid}/status")[1] or "VmRSS: 0").group(1)) // 1024
    r0 = rss()
    times = []
    for _ in range(30):
        t0 = time.monotonic()
        once(env, tenv, pl[0]["id"])
        times.append(int((time.monotonic() - t0) * 1000))
    times.sort()
    p95 = times[int(0.95 * len(times)) - 1]
    env.run(["kill", "-STOP", pid])
    try:
        tm(env, "send-keys", "-t", shell, "echo TYPED-WHILE-STOPPED", "Enter")
        R.check("shell_unblocked_with_sidebar_stopped", bool(wait(lambda: "TYPED-WHILE-STOPPED" in tm(env, "capture-pane", "-p", "-t", shell)[1], 15)), "")
    finally:
        env.run(["kill", "-CONT", pid])
    calls = 0
    if env.strace:
        tr = f"{SETUP['home']}/calls.txt"
        tmo = env.sh(f"timeout 5 {env.strace} -f -qq -e trace=execve -p {pid} -o {tr}; grep -c 'tmux' {tr}", timeout=30)
        with contextlib.suppress(ValueError):
            calls = int(tmo[1].strip().splitlines()[-1])
    rate_ok = bool(env.strace) and calls <= 6  # one collection per second: at most 6 in a window of 5 seconds; joins hidden_stops_polling
    soak = ctx.soak
    time.sleep(soak)
    r1 = rss()
    R.measure = {"collectionWallMillisecondsP95": p95, "rssMiB": max(r0, r1), "tmuxCallsPerSecondMax": max(1 if calls else 0, (calls + 4) // 5)}
    R.check("demo_once_json", p95 <= 50 + ctx.process_allowance and max(r0, r1) <= 64 and r1 - r0 <= 8, f"p95 {p95} ms (+{ctx.process_allowance} ms process start allowance), rss {r0}->{r1} MiB")
    sbp = pid
    tm(env, "kill-pane", "-t", sb[0]["id"])
    R.check("hidden_stops_polling", bool(wait(lambda: env.sh(f"test -e /proc/{sbp}")[0] != 0, 10)) and rate_ok, f"the sidebar process outlives its pane, or {calls} tmux list-panes calls in 5 s (strace: {bool(env.strace)})")
    return R


JOURNEYS = {"J-SB-18": j18, "J-SB-19": j19, "J-SB-20": j20}


class Ctx:
    def __init__(self, args, local=False):
        self.args, self.local = args, local
        self.soak = args.soak_seconds
        # the whole container is scanned on a host; the self-test (a local tmux in a scratch directory) scans only its own scratch directory
        self.scan_roots = [] if local else ["/home", "/root", "/tmp", "/var/tmp", SETUP["share"]]
        self.process_allowance = 40  # a `once` run starts a process; the pane process only collects (R-HOST-P95)

    def scan_container(self, env: Env, canaries):
        forms = [c for c in canaries] + [__import__("base64").b64encode(c.encode()).decode().rstrip("=") for c in canaries] + [c.encode().hex() for c in canaries]
        hits = []
        for f in forms:
            r = env.sh(f"grep -rIl --exclude-dir=proc --exclude-dir=sys --exclude=sb17-* -e '{f}' {" ".join([SETUP["home"], *self.scan_roots])} 2>/dev/null | head -3")
            hits += [f"{h}" for h in r[1].split()]
        if not self.local:
            # R-DOCKER-SAVE (READINGS.md): `docker save` takes an image, not a container (it fails for a container name and then nothing was
            # scanned); `docker export` writes the file system of the running container, which is what a left-over canary would be in.
            r = subprocess.run(["docker", "export", self.args.container], capture_output=True)
            if r.returncode != 0:
                hits.append("container-export-failed")
            hits += ["image-layer" for f in forms if f.encode() in r.stdout]
        return hits

    def up_equal(self):
        if self.local:
            return True
        return self.args.up_evidence_ok()

    def terminal_ok(self):
        if self.local:
            return True
        d = self.args.terminal_evidence
        if not d or not Path(d).is_dir():
            return False
        files = list(Path(d).glob("*.json"))
        return bool(files) and all(all(r.get("passed") for r in json.loads(p.read_text()).get("results", [{"passed": False}])) for p in files if p.name != "host-run.json")

    def human_doc(self):
        if not self.args.human_evidence:
            return None, "no --human-evidence"
        try:
            return json.loads(Path(self.args.human_evidence).read_text()), ""
        except (OSError, ValueError) as exc:
            return None, str(exc)


def commit_of() -> str:
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True)
    c = r.stdout.strip()
    return c if re.fullmatch(r"[0-9a-f]{40}", c) else "0" * 40


def run_all(env, env_without, ctx, selected, out: Path, tmux_v: str) -> int:
    out.mkdir(parents=True, exist_ok=True)
    (out / "diagnostics").mkdir(exist_ok=True)
    code, summary = 0, {}
    for jid in selected:
        try:
            R = JOURNEYS[jid](env, env_without, ctx)
        finally:
            env.run(["tmux", "-S", SOCK, "kill-server"])  # the server of the journey and its harness stubs: nothing is left behind
        if not R.results:
            R.check("noCheckRan", False, "the journey ran no check")
        doc = R.doc(commit_of(), tmux_v)
        errs = lib.schema_errors("host-evidence", doc, REPO, 5)
        ok = all(r["passed"] for r in R.results) and not errs and not R.canary
        (out / f"{jid}.json").write_text(json.dumps(doc, indent=2) + "\n")
        if R.diag or errs:
            (out / "diagnostics" / f"{jid}.txt").write_text("\n".join(R.diag + errs) + "\n")
        summary[jid] = {"passed": ok, "checks": len(R.results), "failed": [r["check"] for r in R.results if not r["passed"]]}
        if not ok and jid != "J-SB-19":
            code = 1
    (out / "host-run.json").write_text(json.dumps({"spec": "harness-sidebar@v2", "journeys": summary}, indent=2) + "\n")
    return code


# ---------------------------------------------------------------------------------------------------------------- selftest
def selftest_env(td: Path, brk: str = "") -> Env:
    s = REPO / "tests/acceptance/v1-17/standin"
    bin_ = td / "bin"
    bin_.mkdir(parents=True, exist_ok=True)
    for n in ("aibox-sidebar", "aibox-agent-signal", "aibox-tmux"):
        (bin_ / n).symlink_to(s / n)
    for n in ("claude",):
        (bin_ / n).symlink_to(shutil.which("sleep"))
    (bin_ / "strace").symlink_to(s / "strace")
    home = td / "home"
    (home / ".config/tmux").mkdir(parents=True, exist_ok=True)
    marker = td / "marker"
    (marker / "terminal").mkdir(parents=True, exist_ok=True)
    (marker / "sidebar").mkdir(parents=True, exist_ok=True)
    (marker / "terminal/feature.json").write_text("{}")
    (marker / "1.0.0/sidebar").mkdir(parents=True, exist_ok=True)
    (marker / "1.0.0/sidebar/pins.json").write_text(json.dumps(lib.pins_doc("verified")))
    shutil.copy(SPEC / "fixtures/snippet/sidebar.tmux.conf", marker / "sidebar/sidebar.tmux.conf")
    defn = td / "project/.devcontainer"
    defn.mkdir(parents=True, exist_ok=True)
    (defn / "devcontainer.json").write_text(json.dumps({"customizations": {"aibox": {"workspace": {"sidebar": {"enabled": True}}}}}))
    (marker / "terminal/feature.json").write_text(json.dumps({"configPath": str(defn / "devcontainer.json")}))
    digest = hashlib.sha256((s / "aibox-sidebar").read_bytes()).hexdigest()
    (marker / "sidebar/feature.json").write_text(json.dumps({"featureVersion": "1.0.0", "assetRoot": "/usr/local/share/aibox/1.0.0/sidebar/", "items": [
        {"name": "aibox-sidebar", "kind": "built", "value": "1.0.0", "sha256": digest}, {"name": "claude-statusline", "kind": "provider-source", "value": None}]}))
    SETUP["share"], SETUP["bin"] = str(marker), str(bin_ / "aibox-sidebar")
    SETUP["without_bin"], SETUP["without_share"] = str(td / "empty/aibox-sidebar"), str(td / "empty")
    SETUP["owner"] = f"{oct((s / 'aibox-sidebar').stat().st_mode & 0o777)[2:]}:{pwd.getpwuid(os.getuid()).pw_name}"
    e = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(home), "AIBOX_TEST_SB_MARKER_ROOT": str(marker), "LC_ALL": "C", "TERM": "xterm-256color", "SBSTANDIN_BREAK": brk,
         "XDG_STATE_HOME": str(home / ".local/state"), "AIBOX_TEST_SB_TRACE": str(td / "trace.jsonl"), "SBFAKE_TRACE": str(td / "trace.jsonl")}
    env = Env([], e, td / "project", strace=str(bin_ / "strace"))
    SETUP["home"] = str(td / "scratch")
    Path(SETUP["home"]).mkdir(exist_ok=True)
    (Path(SETUP["home"]) / "user.conf").write_text(f"source-file -q {marker / 'sidebar/sidebar.tmux.conf'}\n")
    global SOCK
    SOCK = str(td / "tmux.sock")
    return env


def selftest() -> int:
    problems = []
    args = argparse.Namespace(soak_seconds=3, human_evidence=None, terminal_evidence=None, container="x")
    cases = [("correct", "", set())]
    # each broken product must fail the journeys named (J-SB-19 aside, which needs a human: it fails without one in every case)
    cases += [("net", "net", {"J-SB-18"}), ("poll-fast", "poll-fast", {"J-SB-20"}), ("leak", "leak", {"J-SB-18"}), ("ingest-block", "ingest-block", {"J-SB-18"}), ("bad-human", "", {"J-SB-19"})]
    human = {"version": "2.1.3", "pointers": {p: {"exists": True, "type": u["type"]} for p, u in I["sources"][SRC]["units"].items()}, "relations": {"percent": True, "reset": True, "sum": True}}
    for name, brk, must_fail in cases:
        with tempfile.TemporaryDirectory(prefix="sb17-host-") as d:
            td = Path(d)
            env = selftest_env(td, brk)
            ctx = Ctx(args, local=True)
            ctx.scan_roots = [str(td / "home"), str(td / "marker")]
            ctx.args.human_evidence = None
            hf = td / "human.json"
            hf.write_text(json.dumps(human if name != "bad-human" else {**human, "version": "x"}))
            ctx.args.human_evidence = str(hf)
            out = td / "out"
            env_without = Env([], {**env.base_env, "PATH": "/usr/bin:/bin"}, td, strace=None)
            if name == "correct":
                env.strace = str(td / "bin/strace")
            code = run_all(env, env_without, ctx, ["J-SB-18", "J-SB-19", "J-SB-20"], out, "3.5a")
            res = json.loads((out / "host-run.json").read_text())["journeys"]
            failed = {j for j, v in res.items() if not v["passed"]}
            if name == "correct" and failed:
                problems.append(f"the correct product fails {sorted(failed)}: {[res[j]['failed'] for j in failed]}\n" + "\n".join(p_.read_text() for p_ in sorted((out / "diagnostics").glob("*.txt"))))
            if name != "correct" and not (must_fail <= failed):
                problems.append(f"{name}: expected {sorted(must_fail)} to fail, failed {sorted(failed)}")
            ev = json.loads((out / "J-SB-18.json").read_text())
            if lib.schema_errors("host-evidence", ev, REPO):
                problems.append(f"{name}: evidence of J-SB-18 does not validate")
    for p in problems:
        print(f"selftest FAILED: {p}", file=sys.stderr)
    print("selftest ok" if not problems else f"selftest: {len(problems)} problem(s)")
    return 1 if problems else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--aibox")
    ap.add_argument("--output")
    ap.add_argument("--container")
    ap.add_argument("--container-without")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--human-evidence")
    ap.add_argument("--terminal-evidence")
    ap.add_argument("--soak-seconds", type=int, default=600)
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    problems = []
    if not args.confirm_disposable:
        problems.append("refusing to run without --confirm-disposable (a human must have confirmed that this host is disposable)")
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "AMD64"):
        problems.append("the host must be linux/amd64")
    if not args.aibox or not os.access(args.aibox, os.X_OK):
        problems.append("--aibox PATH (an executable) is required")
    if not args.output or not os.path.isabs(args.output):
        problems.append("--output ABS_DIR is required")
    if not args.container:
        problems.append("--container NAME is required")
    bad = [j for j in args.journey if j not in ALL]
    if bad:
        problems.append(f"unknown journeys {bad}")
    if problems:
        print("verify-v1-17-host: " + "; ".join(problems), file=sys.stderr)
        return 2
    args.up_evidence_ok = lambda: _up_equal(args)
    env = Env(["docker", "exec", "-i", args.container], {"HOME": "/root"})
    env_without = Env(["docker", "exec", "-i", args.container_without], {}, strace=None) if args.container_without else None
    tmux_v = (env.run(["tmux", "-V"])[1].split() or ["tmux", "0.0"])[-1]
    return run_all(env, env_without, Ctx(args), args.journey or ALL, Path(args.output), tmux_v)


def _up_equal(args) -> bool:
    """aibox up --project examples/customized --format json, and the MCP tool start_environment for the same request, give equal results
    (after removing the members that environment-lifecycle@v2 lets vary: ids, times, durations)."""
    from tw11 import mcp
    norm = lambda v: {k: norm(x) for k, x in v.items() if not re.search(r"(id|time|at|duration|ms|elapsed)$", k, re.I)} if isinstance(v, dict) else [norm(x) for x in v] if isinstance(v, list) else v
    p = subprocess.run([args.aibox, "up", "--project", str(REPO / "examples/customized"), "--format", "json"], capture_output=True, text=True, timeout=1800)
    if p.returncode != 0:
        return False
    cli = json.loads(p.stdout)
    c = mcp.Client([args.aibox, "mcp", "serve"], dict(os.environ), str(REPO), timeout=1800)
    try:
        r = c.request("tools/call", {"name": "start_environment", "arguments": {"project": str(REPO / "examples/customized")}})
    finally:
        with contextlib.suppress(Exception):
            c.proc.kill()
    doc = (r.get("structuredContent") if isinstance(r, dict) else None) or {}
    return norm(doc.get("result", doc)) == norm(cli.get("result", cli))


if __name__ == "__main__":
    sys.exit(main())
