#!/usr/bin/env python3
"""V1-17 host gate: journeys J-SB-18 to J-SB-20 of harness-sidebar@v2 (linux/amd64 + Docker).

NOT RUN AGAINST A HOST by its author: `--selftest` (stand-in product on a local tmux and a real pseudo-terminal) and the check
functions against the real executables and a real tmux in the gate image have run; the container rig and the engine have not.
A check whose tool, file or container is missing is recorded `incomplete` (and not passed), never passed.

    python3 scripts/verify-v1-17-host.py --confirm-disposable --aibox PATH --output ABS_DIR --container NAME \
        [--workdir DIR] [--mcp-policy FILE] [--journey J-SB-18 ...] [--human-evidence FILE] [--terminal-evidence DIR] [--soak-seconds 600]
    python3 scripts/verify-v1-17-host.py --selftest

`--container` names a running container that a human prepared from `aibox up --project examples/customized` (with the Feature
workspace/sidebar and workspace.sidebar.enabled true); `--container-without` names the one rebuilt without the Feature. The script
runs `docker exec` into these (as the user of the container, with its HOME, in the project folder that holds
.devcontainer/devcontainer.json; the image has no harness, so the script puts a stand-in named `claude` into its own scratch directory)
and, with --mcp-policy, starts three more environments from copies of examples/customized (SB-107). It removes the copies but not
the three containers: delete them, or the disposable host, afterwards. `--mcp-policy` is the operator policy of the MCP half of the demo
(as in verify-v1-08-host.py); without it that check is incomplete.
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

    def __init__(self, prefix: list[str], env: dict | None = None, home: Path | None = None, strace: str | None = "strace", docker: dict | None = None,
                 sock: str | None = None):
        self.prefix, self.base_env, self.home, self.strace, self.docker, self.sock = prefix, dict(env or {}), home, strace, docker, sock

    def argv(self, argv, env=None):
        e = {**self.base_env, **(env or {})}
        if self.docker:  # as the user of the container, in the project folder
            envs = [x for k, v in e.items() for x in ("-e", f"{k}={v}")]
            d = self.docker
            return ["docker", "exec", "-i", "-u", d["user"], "-w", d["workdir"], *envs, d["container"], *argv], None
        return [*self.prefix, *argv], {**os.environ, **e} if not e.get("_CLEAN") else e

    def run(self, argv, *, stdin: bytes | None = None, env=None, timeout=90):
        a, e = self.argv(argv, env)
        try:
            p = subprocess.run(a, input=stdin, capture_output=True, env=e, timeout=timeout, cwd=None if self.docker or not self.home else str(self.home))
            return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            return None, "", "timeout"

    def sh(self, script: str, **kw):
        return self.run(["sh", "-c", script], **kw)

    def pty(self, argv, rows=50, cols=160, env=None):
        a, e = self.argv(argv, env)
        if a[:3] == ["docker", "exec", "-i"]:
            a[2] = "-it"
        return Pty(a, e or dict(os.environ), Path(self.home or "/"), rows=rows, cols=cols)


class Results:
    def __init__(self, jid):
        self.jid, self.results, self.measure, self.sources, self.canary = jid, [], {}, [], False
        self.diag: list[str] = []

    def check(self, name: str, ok: bool, why: str = "", incomplete: bool = False):
        """incomplete: the check could not be run (a tool, file or container is missing): recorded as not passed, marked incomplete."""
        if incomplete:
            self.results.append({"check": name, "passed": False, "incomplete": True})
            self.diag.append(f"{name}: INCOMPLETE: {why}"[:2000])
            return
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
    return env.run(["tmux", "-S", env.sock, *a])


# R-SOCKET (READINGS.md): aibox-agent-signal acts only on $HOME/.tmux/aibox.sock (TW-004); a private socket made every signal a no-op.
# The socket is $HOME/.tmux/aibox.sock of the user of the container (Env.sock), never a fixed /root.
SETUP = {"home": "/tmp/sb17-home", "share": "/usr/local/share/aibox", "bin": "/usr/local/bin/aibox-sidebar", "owner": "755:root"}


HARNESS_STANDIN = "claude"


def install_harness(env: Env) -> None:
    """The image has no `claude`: a copy of sleep named claude in the scratch directory (first on PATH) is the harness pane process."""
    d = f"{SETUP['home']}/bin"
    env.sh(f"mkdir -p {d} && cp \"$(command -v sleep)\" {d}/{HARNESS_STANDIN} 2>/dev/null || ln -sf \"$(command -v sleep)\" {d}/{HARNESS_STANDIN}")
    path = env.base_env.get("PATH") or env.sh('printf %s "$PATH"')[1]
    if not path.startswith(d + ":"):
        env.base_env["PATH"] = f"{d}:{path}"


def missing_tools(env: Env, names) -> list[str]:
    return [n for n in names if env.sh(f"command -v {n} >/dev/null 2>&1")[0] != 0]


def start_server(env: Env, panes: int, conf: str | None = None):
    SOCK = env.sock
    env.sh(f"mkdir -p {os.path.dirname(SOCK)}")
    env.run(["tmux", "-S", SOCK, "kill-server"])
    cmd = ["tmux", "-S", SOCK] + (["-f", conf] if conf else ["-f", "/dev/null"]) + ["new-session", "-d", "-s", "main", "-n", "w1", "-x", "160", "-y", "50", "sh -c 'claude 3600; exec sh'"]
    env.run(cmd)
    for i in range(panes - 1):  # a window of 50 rows holds only a few panes: the other harness panes get windows of the same session
        env.run(["tmux", "-S", env.sock, "split-window" if i < 3 else "new-window", "-d", "-t", "main:w1" if i < 3 else "main:", "sh -c 'claude 3600; exec sh'"])
    pid = tm(env, "display-message", "-p", "#{pid}")[1].strip()
    return {"TMUX": f"{SOCK},{pid},0"}


def panes(env: Env):
    out = tm(env, "list-panes", "-s", "-t", "main", "-F", "#{pane_id}|#{pane_pid}|#{@aibox_role}|#{pane_width}")[1]  # a tab would be shown as _ by a tmux without a UTF-8 locale
    return [dict(zip(("id", "pid", "role", "width"), ln.split("|"))) for ln in out.splitlines() if ln.count("|") == 3]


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
    gone = missing_tools(env, ["tmux", "aibox-sidebar", "aibox-agent-signal"])
    if gone:
        R.check("feature_installs", False, f"not found in the container: {gone}", incomplete=True)
        return R
    code, out, _ = env.sh(f"test -x {SETUP['bin']} && stat -L -c %a:%U {SETUP['bin']} && cat {SETUP['share']}/sidebar/feature.json")
    m = None
    with contextlib.suppress(ValueError, IndexError):
        m = json.loads(out.split("\n", 1)[1])
    R.check("feature_installs", code == 0 and out.startswith(SETUP["owner"]) and m is not None and not lib.schema_errors("feature-marker", m, REPO), out[:200])
    if env_without is None:
        R.check("absence_without_feature", False, "no --container-without: the rebuilt container without the Feature was not given", incomplete=True)
    else:
        c2, o2, _ = env_without.sh(f"ls {SETUP.get('without_bin', SETUP['bin'])} {SETUP.get('without_share', SETUP['share'])}/sidebar {SETUP.get('without_share', SETUP['share'])}/1.0.0/sidebar 2>&1 | grep -v 'No such file'; command -v aibox-sidebar")
        R.check("absence_without_feature", o2.strip() == "", o2[:200])
    snippet = f"{SETUP['share']}/sidebar/sidebar.tmux.conf"
    conf = f"{SETUP['home']}/user.conf"
    env.sh(f"mkdir -p {SETUP['home']} && printf 'source-file -q {snippet}\\n' > {conf}")
    tenv = start_server(env, 3, conf)
    pn = [p["id"] for p in panes(env)]
    cl = env.pty(["tmux", "-S", env.sock, "attach", "-t", "main"])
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
    if not env.strace or env.sh(f"command -v {env.strace} >/dev/null 2>&1")[0] != 0:
        R.check("no_network_socket", False, "strace is not available in the container", incomplete=True)
    else:
        tr = f"{SETUP['home']}/net.txt"
        env.sh(f"rm -f {tr} {tr}2")
        env.run([env.strace, "-f", "-qq", "-e", "trace=network,execve", "-o", tr, "--", "aibox-sidebar", "once", "--format", "json"], env=tenv)
        env.run([env.strace, "-f", "-qq", "-e", "trace=network,execve", "-o", tr + "2", "--", "aibox-sidebar", "ingest", "--source", SRC], stdin=b"{}", env=tenv)
        txt = env.sh(f"cat {tr} {tr}2")[1]
        # a trace without the execve of the traced command is no trace (strace refused by the engine, or the call never ran): the check fails
        seen = txt.count("execve(") >= 2
        R.check("no_network_socket", seen and "AF_INET" not in txt, "empty trace (strace saw no process start)" if not seen else txt[:200])
    ok_up, why_up = ctx.up_equal()
    R.check("examples_customized_valid", ok_up, why_up, incomplete=why_up.startswith("incomplete:"))
    ok_t, why_t = ctx.terminal_ok()
    R.check("terminal_journeys_unchanged", ok_t, why_t, incomplete=why_t.startswith("incomplete:"))
    return R


# ---------------------------------------------------------------------------------------------------------------- J-SB-19
def j19(env: Env, env_without, ctx) -> Results:
    R = Results("J-SB-19")
    doc, why = ctx.human_doc()
    if doc is None:
        R.check("source_pointers_match", False, "needs human: " + why, incomplete=True)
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
def sidebar_process(env: Env, pane_pid: str) -> str:
    """The pid of the aibox-sidebar process of a pane: the pane process itself, or its child where tmux started a shell for the command."""
    for _ in range(3):
        if env.sh(f"cat /proc/{pane_pid}/comm")[1].strip() == "aibox-sidebar":
            return pane_pid
        kids = env.sh(f"cat /proc/{pane_pid}/task/{pane_pid}/children")[1].split()
        for k in kids:
            if env.sh(f"cat /proc/{k}/comm")[1].strip() == "aibox-sidebar":
                return k
        time.sleep(0.5)
    return pane_pid


def j20(env: Env, env_without, ctx) -> Results:
    R = Results("J-SB-20")
    gone = missing_tools(env, ["tmux", "aibox-sidebar", "aibox-agent-signal"])
    if gone:
        R.check("demo_once_json", False, f"not found in the container: {gone}", incomplete=True)
        return R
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
    pid = sidebar_process(env, sb[0]["pid"])
    rss = lambda: int(re.search(r"VmRSS:\s+(\d+)", env.sh(f"cat /proc/{pid}/status")[1] or "VmRSS: 0").group(1)) // 1024
    r0 = rss()
    # timed in the container: `docker exec` alone takes 120 to 150 ms on the host of the first run, more than the bound
    loop = 'for i in $(seq 30); do s=$(date +%s%N); aibox-sidebar once --format json >/dev/null || echo failed; echo $((($(date +%s%N) - s) / 1000000)); done'
    timed = env.run(["sh", "-c", loop], env={**tenv, "TMUX_PANE": pl[0]["id"]})[1].split()
    times = sorted(int(t) for t in timed if t.isdigit())
    if len(times) != 30 or "failed" in timed:
        times = [10 ** 6] * 30  # a run that failed has no time, and the check fails
    p95 = times[-(-95 * len(times) // 100) - 1]  # nearest rank: the 29th of 30
    env.run(["kill", "-STOP", pid])
    try:
        tm(env, "send-keys", "-t", shell, "echo TYPED-WHILE-STOPPED", "Enter")
        R.check("shell_unblocked_with_sidebar_stopped", bool(wait(lambda: "TYPED-WHILE-STOPPED" in tm(env, "capture-pane", "-p", "-t", shell)[1], 15)), "")
    finally:
        env.run(["kill", "-CONT", pid])
    calls, strace_say = 0, ""
    have_strace = bool(env.strace) and env.sh(f"command -v {env.strace} >/dev/null 2>&1")[0] == 0
    if have_strace:
        tr = f"{SETUP['home']}/calls.txt"
        tmo = env.sh(f"timeout 5 {env.strace} -f -qq -e trace=execve -p {pid} -o {tr} 2>&1; grep -c 'tmux' {tr}", timeout=30)
        strace_say = tmo[1]
        with contextlib.suppress(ValueError):
            calls = int(tmo[1].strip().splitlines()[-1])
    rate_ok = have_strace and 1 <= calls <= 6  # a window of 5 seconds holds 1 to 6 collections (one per second): 0 means strace saw nothing; joins hidden_stops_polling
    soak = ctx.soak
    time.sleep(soak)
    r1 = rss()
    R.measure = {"collectionWallMillisecondsP95": p95, "rssMiB": max(r0, r1), "tmuxCallsPerSecondMax": max(1 if calls else 0, (calls + 4) // 5)}
    R.check("demo_once_json", p95 <= 50 + ctx.process_allowance and max(r0, r1) <= 64 and r1 - r0 <= 8, f"p95 {p95} ms (+{ctx.process_allowance} ms process start allowance), rss {r0}->{r1} MiB")
    sbp = pid
    tm(env, "kill-pane", "-t", sb[0]["id"])
    gone_ok = bool(wait(lambda: env.sh(f"test -e /proc/{sbp}")[0] != 0, 10))
    if not have_strace:
        R.check("hidden_stops_polling", False, "strace is not available in the container", incomplete=True)
    else:
        R.check("hidden_stops_polling", gone_ok and rate_ok, f"process ended after its pane was killed: {gone_ok}; {calls} tmux calls in 5 s (1 to 6 expected; 0 means the trace is empty); strace said: {strace_say[:200]!r}")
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
        """(ok, why); why starts with `incomplete:` where the check could not run."""
        if self.local:
            return True, ""
        return self.args.up_evidence_ok()

    def terminal_ok(self):
        if self.local:
            return True, ""
        d = self.args.terminal_evidence
        if not d or not Path(d).is_dir():
            return False, "incomplete: no --terminal-evidence directory (passing V1-11/V1-12 host evidence)"
        files = [p for p in Path(d).glob("*.json") if p.name != "host-run.json"]
        if not files:
            return False, "incomplete: the evidence directory holds no journey file"
        bad = [p.name for p in files if not all(r.get("passed") for r in json.loads(p.read_text()).get("results", [{"passed": False}]))]
        return not bad, f"journeys not passed: {bad}"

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
    install_harness(env)
    for jid in selected:
        try:
            R = JOURNEYS[jid](env, env_without, ctx)
        finally:
            env.run(["tmux", "-S", env.sock, "kill-server"])  # the server of the journey and its harness stubs: nothing is left behind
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
def selftest_env(td: Path, brk: str = "", wrong: str = "") -> Env:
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
    (marker / "terminal/feature.json").write_text("{}")  # configPath empty, as in the example: the definition is found from the working directory only
    digest = hashlib.sha256((s / "aibox-sidebar").read_bytes()).hexdigest()
    (marker / "sidebar/feature.json").write_text(json.dumps({"featureVersion": "1.0.0", "assetRoot": "/usr/local/share/aibox/1.0.0/sidebar/", "items": [
        {"name": "aibox-sidebar", "kind": "built", "value": "1.0.0", "sha256": digest}, {"name": "claude-statusline", "kind": "provider-source", "value": None}]}))
    SETUP["share"], SETUP["bin"] = str(marker), str(bin_ / "aibox-sidebar")
    SETUP["without_bin"], SETUP["without_share"] = str(td / "empty/aibox-sidebar"), str(td / "empty")
    SETUP["owner"] = f"{oct((s / 'aibox-sidebar').stat().st_mode & 0o777)[2:]}:{pwd.getpwuid(os.getuid()).pw_name}"
    e = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(home), "AIBOX_TEST_SB_MARKER_ROOT": str(marker), "LC_ALL": "C", "TERM": "xterm-256color", "SBSTANDIN_BREAK": brk,
         "XDG_STATE_HOME": str(home / ".local/state"), "AIBOX_TEST_SB_TRACE": str(td / "trace.jsonl"), "SBFAKE_TRACE": str(td / "trace.jsonl")}
    # the stand-in refuses a call as another user (HOME); from another directory it finds no definition (the marker's configPath is empty)
    e["SBSTANDIN_HOME"] = str(home)
    if wrong == "user":
        e["HOME"] = str(td / "other-home")
    env = Env([], e, td / ("scratch" if wrong == "dir" else "project"), strace=str(bin_ / "strace"))
    SETUP["home"] = str(td / "scratch")
    Path(SETUP["home"]).mkdir(exist_ok=True)
    (Path(SETUP["home"]) / "user.conf").write_text(f"source-file -q {marker / 'sidebar/sidebar.tmux.conf'}\n")
    env.sock = str(td / "tmux.sock")
    return env


def selftest() -> int:
    problems = []
    args = argparse.Namespace(soak_seconds=3, human_evidence=None, terminal_evidence=None, container="x")
    cases = [("correct", "", set())]
    # each broken product must fail the journeys named (J-SB-19 aside, which needs a human: it fails without one in every case)
    cases += [("wrong-user", "", {"J-SB-18", "J-SB-20"}), ("wrong-dir", "", {"J-SB-18", "J-SB-20"}), ("no-strace", "", {"J-SB-18", "J-SB-20"}),
              ("net", "net", {"J-SB-18"}), ("poll-fast", "poll-fast", {"J-SB-20"}), ("leak", "leak", {"J-SB-18"}), ("ingest-block", "ingest-block", {"J-SB-18"}), ("bad-human", "", {"J-SB-19"})]
    human = {"version": "2.1.3", "pointers": {p: {"exists": True, "type": u["type"]} for p, u in I["sources"][SRC]["units"].items()}, "relations": {"percent": True, "reset": True, "sum": True}}
    for name, brk, must_fail in cases:
        with tempfile.TemporaryDirectory(prefix="sb17-host-") as d:
            td = Path(d)
            env = selftest_env(td, brk, {"wrong-user": "user", "wrong-dir": "dir"}.get(name, ""))
            ctx = Ctx(args, local=True)
            ctx.scan_roots = [str(td / "home"), str(td / "marker")]
            ctx.args.human_evidence = None
            hf = td / "human.json"
            hf.write_text(json.dumps(human if name != "bad-human" else {**human, "version": "x"}))
            ctx.args.human_evidence = str(hf)
            out = td / "out"
            env_without = Env([], {**env.base_env, "PATH": "/usr/bin:/bin"}, td, strace=None)
            if name == "no-strace":
                env.strace = None
            try:
                code = run_all(env, env_without, ctx, ["J-SB-18", "J-SB-19", "J-SB-20"], out, "3.5a")
            finally:  # the server of the self-test must not outlive its directory
                subprocess.run(["tmux", "-S", env.sock, "kill-server"], capture_output=True, check=False)
            res = json.loads((out / "host-run.json").read_text())["journeys"]
            failed = {j for j, v in res.items() if not v["passed"]}
            if name == "correct" and failed:
                problems.append(f"the correct product fails {sorted(failed)}: {[res[j]['failed'] for j in failed]}\n" + "\n".join(p_.read_text() for p_ in sorted((out / "diagnostics").glob("*.txt"))))
            if name != "correct" and not (must_fail <= failed):
                problems.append(f"{name}: expected {sorted(must_fail)} to fail, failed {sorted(failed)}")
            if name == "no-strace":  # a missing tool is `incomplete`, never passed
                inc = [r["check"] for j in ("J-SB-18", "J-SB-20") for r in json.loads((out / f"{j}.json").read_text())["results"] if r.get("incomplete")]
                if "no_network_socket" not in inc or "hidden_stops_polling" not in inc:
                    problems.append(f"no-strace: the checks that need strace are not marked incomplete: {inc}")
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
    ap.add_argument("--workdir", help="the project folder in the container (default: its working directory, /workspace)")
    ap.add_argument("--mcp-policy", help="operator policy for the MCP half of the demo (see verify-v1-08-host.py)")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--human-evidence")
    ap.add_argument("--feature-registry", help="HOST/PATH that holds the aibox Features of this commit, for a candidate whose Features are not on ghcr.io yet; needs --devcontainer")
    ap.add_argument("--devcontainer", help="the pinned Dev Container CLI, which writes the lockfile of the copies of examples/customized")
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
    facts, why = discover(args.container, args.workdir)
    if facts is None:
        print(f"verify-v1-17-host: {why}", file=sys.stderr)
        return 2
    env = Env([], {"HOME": facts["home"], "PATH": facts["path"]}, docker={"container": args.container, "user": facts["user"], "workdir": facts["workdir"]},
              sock=f"{facts['home']}/.tmux/aibox.sock", strace="strace")
    env_without = None
    if args.container_without:
        f2, _ = discover(args.container_without, None)  # its project folder has a name of its own
        env_without = Env([], {"HOME": (f2 or facts)["home"]}, strace=None, docker={"container": args.container_without, "user": (f2 or facts)["user"], "workdir": (f2 or facts)["workdir"]})
    tmux_v = (env.run(["tmux", "-V"])[1].split() or ["tmux", "0.0"])[-1]
    return run_all(env, env_without, Ctx(args), args.journey or ALL, Path(args.output), tmux_v)


def discover(container: str, workdir: str | None):
    """The user, HOME, PATH and project folder of the container, read from it (never assumed): (facts, why)."""
    def d(*a):
        r = subprocess.run(["docker", "exec", container, *a], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.strip()
    rc, user = d("id", "-un")
    if rc != 0 or not user:
        return None, f"cannot run `id -un` in {container}"
    _, home = d("sh", "-c", 'printf %s "$HOME"')
    _, path = d("sh", "-c", 'printf %s "$PATH"')
    if not home.startswith("/"):
        return None, f"the container user {user} has no absolute HOME ({home!r})"
    wi = subprocess.run(["docker", "inspect", "-f", "{{.Config.WorkingDir}}", container], capture_output=True, text=True).stdout.strip()
    # the project folder that the Dev Container CLI mounted; the image of the example names no working directory
    mounted = subprocess.run(["docker", "inspect", "-f", '{{range .Mounts}}{{if eq .Type "bind"}}{{println .Destination}}{{end}}{{end}}', container], capture_output=True, text=True).stdout.split()
    for cand in [c for c in (workdir, wi, *mounted, "/workspace") if c]:
        if d("test", "-f", f"{cand}/.devcontainer/devcontainer.json")[0] == 0 or d("test", "-f", f"{cand}/.devcontainer.json")[0] == 0:
            return {"user": user, "home": home, "path": path, "workdir": cand}, ""
    return None, f"no project folder with a .devcontainer definition in {container} (give --workdir)"


# What environment-lifecycle@v2 lets vary between two runs of the same request: members named exactly so (and the project path, names and digests).
# Nothing is dropped by the suffix of its name.
VARYING = ("requestId", "evidence", "actors", "observedAt", "inputDigest", "operationId", "names")


def _norm(doc, root: str, names=()):
    text = json.dumps(doc).replace(root, "/ROOT").replace(f"/workspaces/{os.path.basename(root)}", "/workspaces/ROOT")
    text = re.sub(r"aibox-home-[0-9a-v]{52}", "aibox-home-ID", text)  # derived from the project path, as J-LC-38 of verify-v1-08-host.py treats it
    for n in names:
        text = text.replace(n, "NAME")
    text = re.sub(r"sha256:[0-9a-f]{64}", "sha256:DIGEST", text)
    text = re.sub(r"[0-9a-f]{64}", "ID", text)
    out = json.loads(text)

    def walk(n):
        if isinstance(n, dict):
            for k in VARYING:
                if k in n:
                    n[k] = None
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(out)
    return out


def _up_equal(args) -> tuple[bool, str]:
    """SB-107: `aibox up --project examples/customized --format json` and the MCP tool start_environment (operator context, the full request:
    requestId, projectRoot, runtimeContext, expectedInputDigest) for the same request give equal results, and both equal the result of the same
    request for the project without the Feature. Only what VARYING names is removed."""
    from tw11 import mcp
    if not args.mcp_policy or not os.path.isfile(args.mcp_policy):
        return False, "incomplete: no --mcp-policy (the operator policy of the MCP half of the demo)"
    src = REPO / "examples/customized"
    tmp = Path(tempfile.mkdtemp(prefix="sb17-up-"))
    try:
        roots = {}
        for label in ("cli", "mcp", "without"):
            roots[label] = tmp / label
            shutil.copytree(src, roots[label])
        prefix = "ghcr.io/projectious-work/aibox-features"
        if args.feature_registry:
            for root in roots.values():
                f = root / ".devcontainer/devcontainer.json"
                f.write_text(f.read_text().replace(prefix, args.feature_registry.rstrip("/")))
            prefix = args.feature_registry.rstrip("/")
        dc = roots["without"] / ".devcontainer/devcontainer.json"
        text = dc.read_text()
        stripped = re.sub(re.escape(f'"{prefix}/workspace/sidebar:1"') + r':\{\},?', "", text)
        if stripped == text:
            return False, "the Feature is not in examples/customized, so there is nothing to remove for the comparison"
        dc.write_text(stripped)
        if args.devcontainer:  # aibox starts a definition with Features only with a frozen lockfile (LC-016)
            for root in roots.values():
                w = subprocess.run([args.devcontainer, "upgrade", "--workspace-folder", str(root)], capture_output=True, text=True, timeout=600)
                if w.returncode != 0:
                    return False, f"the lockfile was not written: {w.stderr[-300:]}"

        def cli_up(root):
            p = subprocess.run([args.aibox, "up", "--project", str(root), "--format", "json"], capture_output=True, text=True, timeout=1800)
            if p.returncode != 0:
                return None, f"aibox up exit {p.returncode}: {p.stderr[:200]}"
            return json.loads(p.stdout), ""
        a, why = cli_up(roots["cli"])
        if a is None:
            return False, why
        b, why = cli_up(roots["without"])
        if b is None:
            return False, "without the Feature: " + why
        st = subprocess.run([args.aibox, "status", "--project", str(roots["mcp"]), "--format", "json"], capture_output=True, text=True, timeout=600)
        sd = json.loads(st.stdout) if st.returncode == 0 and st.stdout.strip() else {}
        digest = sd.get("inputDigest") or (sd.get("result") or {}).get("inputDigest")
        if not digest:
            return False, "the input digest of the project could not be read (aibox status --format json)"
        pol = json.loads(Path(args.mcp_policy).read_text())
        pol["grants"] = [{"id": "g-start", "operation": "start_environment", "inputDigest": digest, "requester": "host-agent", "projectRoot": str(roots["mcp"]),
                          "configPath": str(roots["mcp"] / ".devcontainer/devcontainer.json"), "runtimeContext": "disposable", "expiresAt": "2099-01-01T00:00:00Z"}]
        pf = tmp / "policy.json"
        pf.write_text(json.dumps(pol))
        os.chmod(pf, 0o600)
        c = mcp.Client([args.aibox, "mcp", "serve", "--context", "operator", "--policy", str(pf), "--requester", "host-agent"], dict(os.environ), str(roots["mcp"]), timeout=1800)
        try:
            reply = c.call("start_environment", {"requestId": "sb17-" + hashlib.sha256(os.urandom(8)).hexdigest()[:12], "projectRoot": str(roots["mcp"]),
                                                "runtimeContext": "disposable", "expectedInputDigest": digest})
        finally:
            c.close()
        doc = mcp.structured(reply)
        if doc is None or (reply.get("result") or {}).get("isError"):
            return False, f"start_environment gave no result document: {json.dumps(reply)[:300]}"
        na, nb, nm = (_norm(x, str(r)) for x, r in ((a, roots["cli"]), (b, roots["without"]), (doc, roots["mcp"])))
        if na != nm:
            return False, f"aibox up and start_environment differ in {[k for k in {**na, **nm} if na.get(k) != nm.get(k)]}: {json.dumps(na)[:900]} | {json.dumps(nm)[:900]}"
        if na != nb:
            return False, f"the result with the Feature differs from the result without it in {[k for k in {**na, **nb} if na.get(k) != nb.get(k)]}"
        return True, ""
    except (OSError, ValueError, subprocess.TimeoutExpired, mcp.McpError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
