#!/usr/bin/env python3
"""Host journeys J-OI-30..36 of operator-interface@v1 on a disposable linux/amd64 Docker host.

    python3 -I scripts/verify-v1-09-host.py --confirm-disposable --devcontainer LAUNCHER --aibox PATH \
        --compose PATH --cli-archive PATH --evidence DIR [--journey ID ...] [--operator-is-human]
    python3 -I scripts/verify-v1-09-host.py --selftest      # fake aibox and fake docker, no host needed

Safety model (the one of scripts/verify-v1-08-host.py, whose code this script derives at start by
reading that file and replacing its prefix v108 by v109, so the run-scoped cleanup, the recorder shim,
the proof by full ID, the decoys and the inventory comparison are the same code with the prefix
aibox-v109-): refuses unless confirmed by a human; refuses root, a non-amd64 host, a non-unix Docker
endpoint (also a context chosen in the Docker configuration file) and a silent engine; every external
command has a timeout, its own process group and an allowlisted environment; aibox runs through a
recorder shim that fails forbidden calls; only resources that pass the proof are removed (a running
container is stopped first and removed without -f); nothing is pruned; the engine inventory is
compared before and after. Evidence (schemas/host-evidence.schema.json) is written only after a schema
check and a scan for paths, names, log lines, prompts and canaries (J-OI-36). A redacted diagnostics
file is written ALWAYS, also after a refusal, a crash or an interruption. Python standard library only.

Real clients (J-OI-32, J-OI-33): the harness prints the exact instructions, then waits for a human at a
terminal (no terminal: the journey fails). It runs a recording relay between the client and aibox that
records only booleans, counts and the negotiated protocol version; it never records a prompt, a path,
a name or an output. The human confirms the client's version.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SPEC = REPO / "docs" / "specs" / "operator-interface" / "v1"
# The tool registry in force: version 4 added check_environment and version 5 the migrate operations.
REGISTRY_SPEC = REPO / "docs" / "specs" / "operator-interface" / "v7"
SUITE = REPO / "tests" / "acceptance" / "v1-09"
V108_SCRIPT = REPO / "scripts" / "verify-v1-08-host.py"
SPEC_ID = "operator-interface@v1"
SELF = Path(__file__).resolve()

sys.path.insert(1, str(REPO / "tests" / "acceptance" / "v1-08"))


def _derive_v108():
    """The V1-08 harness with its prefix changed: same cleanup, same proof, other labels and names."""
    src = V108_SCRIPT.read_text().replace("v108", "v109")
    mod = types.ModuleType("verify_v109_derived")
    mod.__file__ = str(V108_SCRIPT)
    sys.modules[mod.__name__] = mod
    exec(compile(src, str(V108_SCRIPT), "exec"), mod.__dict__)
    return mod


H = _derive_v108()
Refusal, SafetyStop = H.Refusal, H.SafetyStop
run, clean_env, read_log, tally, sha256_file = H.run, H.clean_env, H.read_log, H.tally, H.sha256_file

JOURNEYS = {"J-OI-30": "latency record", "J-OI-31": "the demo on the host", "J-OI-32": "a real client: Codex",
            "J-OI-33": "a real client: Claude", "J-OI-34": "guarded lifecycle through MCP on a real engine",
            "J-OI-35": "runtime logs on a real engine", "J-OI-36": "host evidence hygiene"}
CLAIMED = ("2025-06-18", "2025-11-25")
CANARY = "ghp_" + "A" * 36
LATENCY_SAMPLES = 30
LATENCY_LIMIT_MS = 500.0
GUIDE_URI = "aibox://guides/v1/start"
DOC_ARGV = {"knowledge": ["mcp", "serve", "--context", "knowledge"], "local": ["mcp", "serve", "--context", "local"]}
PROMPTS = ["List the aibox guide topics.", "Read one guide.", "Read one template.",
           "Call inspect_workspace for examples/minimal."]


# --------------------------------------------------------------------------- schema and evidence
def evidence_schema() -> dict:
    return json.loads((SPEC / "schemas" / "host-evidence.schema.json").read_text())


def schema_errors(ev: dict, schema: dict | None = None) -> list[str]:
    """Errors against host-evidence.schema.json, with the validator of the V1-08 suite (it raises on a
    keyword it does not implement instead of ignoring it)."""
    import v108.schema as S
    return S.Validator(schema or evidence_schema()).errors(ev)


def string_values(doc):
    if isinstance(doc, str):
        yield doc
    elif isinstance(doc, dict):
        for k, v in doc.items():
            yield k
            yield from string_values(v)
    elif isinstance(doc, list):
        for v in doc:
            yield from string_values(v)


def hygiene_errors(ev: dict, forbidden: list[str]) -> list[str]:
    """J-OI-36: no path, name, log line, prompt, client output or canary. Every string of the evidence is a
    fixed identifier, a version, a digest or a timestamp-free word: no whitespace, no newline, no `/` except the
    target identifier, and none of the forbidden substrings (canaries, the run directory, the user, the host)."""
    out = []
    for s in string_values(ev):
        if s in ("linux/amd64+docker", "linux/amd64") or re.fullmatch(r"aibox\.[a-z-]+/v[0-9]+", s):
            continue                                        # the target identifier and the schemaVersion constant
        if any(f and f in s for f in forbidden):
            out.append("a forbidden value appears in the evidence")
        if "/" in s or "\\" in s:
            out.append(f"a string holds a path separator: {s[:40]!r}")
        if re.search(r"\s", s):
            out.append(f"a string holds whitespace (a name, log line or prompt?): {s[:40]!r}")
        if len(s) > 80:
            out.append("a string longer than 80 characters")
    return sorted(set(out))


def evidence_errors(ev: dict, forbidden: list[str]) -> list[str]:
    return schema_errors(ev) + hygiene_errors(ev, forbidden)


def write_evidence(path: Path, ev: dict, forbidden: list[str]) -> tuple[bool, list[str]]:
    errs = evidence_errors(ev, forbidden)
    if errs:
        return False, errs
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ev, indent=2, sort_keys=True) + "\n")
    return True, []


def p95(samples: list[float]) -> float:
    """Nearest rank: the smallest sample with at least 95 percent of the samples at or below it."""
    if not samples:
        raise ValueError("no samples")
    s = sorted(samples)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


def go_sdk_version() -> str:
    """The pinned module version (go.mod); the specification's pin where go.mod does not hold it yet."""
    try:
        m = re.search(r"modelcontextprotocol/go-sdk\s+(v\d+\.\d+\.\d+)", (REPO / "go.mod").read_text())
        if m:
            return m.group(1)
    except OSError:
        pass
    return json.loads((SPEC / "interfaces.json").read_text())["protocol"]["sdk"]["version"]


# --------------------------------------------------------------------------- the human
class NoHuman(Exception):
    pass


class Human:
    """The human at the terminal. `ask` is injectable for tests; without a terminal there is no human."""

    def __init__(self, ask=None, tty: bool | None = None, out=None):
        self._ask, self._tty, self.out = ask, tty, out or sys.stderr

    def interactive(self) -> bool:
        if self._tty is not None:
            return self._tty
        return sys.stdin.isatty() and sys.stderr.isatty()

    def say(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def ask(self, prompt: str) -> str:
        if not self.interactive():
            raise NoHuman("no terminal: a human must answer; nothing was approved")
        self.say(prompt)
        return (self._ask or (lambda p: input("> ")))(prompt).strip()

    def confirm(self, prompt: str) -> bool:
        return self.ask(prompt + " [yes/no]").lower() == "yes"


# --------------------------------------------------------------------------- the recording relay
class Relay:
    """Records facts of one client session between a real client and aibox: booleans, counts and the negotiated
    protocol version only. No message body, URI, name, path, prompt or output is kept."""

    GUIDE = re.compile(r"^aibox://guides/v1/(?!index$)[a-z][a-z0-9-]*$")
    TEMPLATE = re.compile(r"^aibox://templates/v1/(?!index$)[a-z][a-z0-9-]*$")

    def __init__(self, argv: list[str]):
        self.pending: dict = {}
        ctx = next((k for k, v in DOC_ARGV.items() if argv == v), None)
        self.facts = {"starts": 1, "documentedStarts": 1 if ctx else 0, "contexts": [ctx] if ctx else [],
                      "protocolVersion": None, "toolsListed": False, "resourcesListed": False,
                      "resourceTemplatesListed": False, "guideRead": False, "templateRead": False,
                      "getGuideOk": False, "getTemplateOk": False, "inspectWorkspaceOk": False}

    def client_line(self, line: bytes) -> None:
        try:
            m = json.loads(line)
        except ValueError:
            return
        if not isinstance(m, dict) or "method" not in m or "id" not in m:
            return
        method, params = m["method"], m.get("params") if isinstance(m.get("params"), dict) else {}
        kind = None
        if method == "initialize":
            kind = "initialize"
        elif method == "tools/list":
            self.facts["toolsListed"] = True
        elif method == "resources/list":
            self.facts["resourcesListed"] = True
        elif method == "resources/templates/list":
            self.facts["resourceTemplatesListed"] = True
        elif method == "resources/read":
            uri = params.get("uri")
            if isinstance(uri, str) and self.GUIDE.match(uri):
                kind = "guideRead"
            elif isinstance(uri, str) and self.TEMPLATE.match(uri):
                kind = "templateRead"
        elif method == "tools/call":
            kind = {"get_guide": "getGuideOk", "get_template": "getTemplateOk",
                    "inspect_workspace": "inspectWorkspaceOk"}.get(params.get("name"))
        if kind:
            self.pending[json.dumps(m["id"])] = kind

    def server_line(self, line: bytes) -> None:
        try:
            m = json.loads(line)
        except ValueError:
            return
        if not isinstance(m, dict) or "id" not in m or "method" in m:
            return
        kind = self.pending.pop(json.dumps(m["id"]), None)
        res = m.get("result")
        if kind is None or not isinstance(res, dict):
            return
        if kind == "initialize":
            v = res.get("protocolVersion")
            self.facts["protocolVersion"] = v if v in CLAIMED else "other"
        elif res.get("isError") is not True:
            self.facts[kind] = True


def merge_facts(files: list[Path]) -> dict:
    """The facts of every relay session of one client: booleans are ORed, counts added, documentedAll is
    true only where every start used a documented argument vector."""
    out = None
    for f in files:
        try:
            d = json.loads(Path(f).read_text())
        except (OSError, ValueError):
            continue
        if out is None:
            out = d
            continue
        for k, v in d.items():
            if isinstance(v, bool):
                out[k] = out[k] or v
            elif isinstance(v, int):
                out[k] += v
            elif k == "contexts":
                out[k] = sorted(set(out[k]) | set(v))
            elif k == "protocolVersion" and v:
                out[k] = v if out[k] in (None, v) else "other"
    return out or {}


def relay_main(argv: list[str]) -> int:
    """`--relay FACTS REAL ARGS...`: proxy standard input and output to the real aibox, record the facts."""
    facts_path, real, args = argv[0], argv[1], argv[2:]
    rl = Relay(args)
    lock = threading.Lock()

    def flush():
        tmp = facts_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(rl.facts, fh)
        os.replace(tmp, facts_path)

    flush()
    p = subprocess.Popen([real, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None)

    def pump_in():
        try:
            for line in iter(sys.stdin.buffer.readline, b""):
                with lock:
                    rl.client_line(line)
                    flush()
                p.stdin.write(line)
                p.stdin.flush()
        except (OSError, ValueError):
            pass
        finally:
            try:
                p.stdin.close()
            except OSError:
                pass

    t = threading.Thread(target=pump_in, daemon=True)
    t.start()
    try:
        for line in iter(p.stdout.readline, b""):
            with lock:
                rl.server_line(line)
                flush()
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
    except (OSError, ValueError):
        pass
    code = p.wait()
    return code


def install_relay(r) -> tuple[Path, Path]:
    """<run>/relay-bin/aibox: a launcher that runs this script in relay mode in front of the real aibox.
    A client started with PATH=<run>/relay-bin:$PATH runs the documented command line unchanged."""
    d = r.dir / "relay-bin"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    facts = r.dir / "relay-facts"
    facts.mkdir(parents=True, exist_ok=True, mode=0o700)
    launcher = d / "aibox"
    launcher.write_text('#!/bin/sh\nexec %s -I %s --relay "%s/$$.json" %s "$@"\n' % (sys.executable, SELF, facts, r.a.aibox))
    os.chmod(launcher, 0o700)
    return d, facts


def client_entry(name: str, version: str, facts: dict, human_ok: bool) -> dict:
    """The clients[] member of schemas/host-evidence.schema.json from the relay facts and the human's answers."""
    guide = bool(facts.get("guideRead"))
    compat = bool(facts.get("getGuideOk")) and not guide
    template = bool(facts.get("templateRead") or facts.get("getTemplateOk"))
    documented = (facts.get("starts", 0) > 0 and facts.get("documentedStarts") == facts.get("starts")
                  and set(facts.get("contexts", [])) == {"knowledge", "local"})
    pv = facts.get("protocolVersion")
    guide_ok = guide or compat
    e = {"name": name, "version": version, "protocolVersion": pv if pv in CLAIMED else CLAIMED[-1],
         "startedByDocumentedCommand": bool(documented), "toolsListed": bool(facts.get("toolsListed")),
         "resourcesListed": bool(facts.get("resourcesListed")),
         "resourceTemplatesListed": bool(facts.get("resourceTemplatesListed")),
         "modelReadGuide": guide, "modelReadTemplate": template,
         "toolCallSucceeded": bool(facts.get("inspectWorkspaceOk")), "compatToolNeeded": compat}
    e["passed"] = bool(human_ok and documented and pv in CLAIMED and e["toolsListed"] and e["toolCallSucceeded"]
                       and guide_ok and template)
    return e


VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.+-]{0,63}$")


def instructions(name: str, relay_dir: Path) -> str:
    pretty = {"codex": "Codex", "claude": "Claude"}[name]
    return "\n".join([
        f"=== {SPEC_ID} {('J-OI-32' if name == 'codex' else 'J-OI-33')}: a real client, {pretty} ===",
        "A human starts a current client. Do this yourself, in your own terminal:",
        f"  1. Put the relay in front of aibox for the client process only:  PATH={relay_dir}:$PATH",
        "  2. Configure the client with these two MCP servers (the documented commands, unchanged):",
        "       aibox mcp serve --context knowledge",
        "       aibox mcp serve --context local",
        "     (the `aibox` that the client finds on that PATH is a recording relay; it forwards to the real binary)",
        "  3. In the client, ask these four things, one after the other:",
        *[f"       {i}. {p}" for i, p in enumerate(PROMPTS, 1)],
        "  4. Quit the client, then answer the questions below.",
        "The relay records only booleans, counts and the negotiated protocol version. It records no prompt, path or output.",
    ])


def run_client_journey(j, name: str, human: Human, expected_clients: list):
    r = j.r
    relay_dir, facts_dir = install_relay(r)
    helper = REPO / "tests" / "acceptance" / "v1-09" / "host-client.sh"
    version = ""
    pretty = {"codex": "Codex", "claude": "Claude"}[name]
    human.say(f"=== {SPEC_ID} {('J-OI-32' if name == 'codex' else 'J-OI-33')}: a real client, {pretty} ===")
    answer = human.ask(f"Press ENTER to start {pretty} here now (you may have to log in once), "
                       "or type `manual` to start it yourself in another terminal, or `skip`.").lower()
    if answer == "" and helper.exists():
        vfile = r.dir / f"{name}-version"
        node_bin = Path(r.a.devcontainer).parent / "node" / "bin"
        env = {**os.environ, "AIBOX_V109_RELAY": str(relay_dir), "AIBOX_V109_VERSION_FILE": str(vfile)}
        if (node_bin / "node").exists():
            env["AIBOX_V109_NODE_BIN"] = str(node_bin)
        subprocess.run(["bash", str(helper), name], cwd=str(REPO), env=env)
        try:
            version = vfile.read_text().strip()
        except OSError:
            version = ""
    elif answer == "manual":
        human.say(instructions(name, relay_dir))
        human.ask(f"Press ENTER when the {name} session is finished.")
    facts = merge_facts(sorted(facts_dir.glob("*.json")))
    for f in facts_dir.glob("*.json"):
        f.unlink()
    j.ok(bool(facts), "the relay recorded a session")
    if not VERSION_RE.match(version):
        version = human.ask(f"Type the {name} version exactly as `{name} --version` prints it (digits and . + -):")
    else:
        human.say(f"{name} version: {version}")
    j.ok(bool(VERSION_RE.match(version)), "the version has the shape of the evidence schema")
    if answer == "":
        ok_started = human.confirm(f"You pressed ENTER to start {name} and watched it work through the four prompts. Is that right?")
    else:
        ok_started = human.confirm(f"Did you start {name} yourself, and did it use the two commands printed above?")
    j.ok(ok_started, "a human started the client")
    entry = client_entry(name, version if VERSION_RE.match(version) else "0", facts, ok_started)
    for k in ("toolsListed", "toolCallSucceeded", "startedByDocumentedCommand", "modelReadTemplate"):
        j.ok(entry[k], f"{name}: {k}")
    j.ok(entry["modelReadGuide"] or entry["compatToolNeeded"], f"{name}: the guide was read, by resource or by get_guide")
    j.ok(not (not entry["modelReadGuide"] and entry["compatToolNeeded"] and not facts.get("getGuideOk")),
         "where modelReadGuide is false, compatToolNeeded is true and get_guide read the guide")
    j.ok(facts.get("protocolVersion") in CLAIMED, "a claimed protocol version was negotiated")
    j.ok(entry["passed"], f"{name}: passed")
    expected_clients.append(entry)


# --------------------------------------------------------------------------- the journey object
class HJ(H.J):
    """The V1-08 journey object that also remembers the labels of failed checks (for the diagnostics)."""

    def __init__(self, run_, jid):
        super().__init__(run_, jid)
        self.failed: list[str] = []

    def ok(self, cond, label=""):
        r = super().ok(cond, label)
        if not r:
            self.failed.append(label)
        return r

    def result(self) -> dict:
        d = self.done()
        return {"id": self.id, "passed": d["passed"], "checks": d["checks"], "failures": d["failures"],
                "durationSeconds": float(d["durationSeconds"])}


def parity_view(env: dict | None, rid: str):
    """`parity.ignored` removed from a copy: actors.initiator, requestId and its echo, data.observedAt."""
    if env is None:
        return None
    d = json.loads(json.dumps(env))
    d.pop("requestId", None)
    if isinstance(d.get("actors"), dict):
        d["actors"].pop("initiator", None)
    if isinstance(d.get("data"), dict):
        d["data"].pop("observedAt", None)
    if isinstance(d.get("evidence"), list):
        d["evidence"] = [e.replace(rid, "<ID>") if isinstance(e, str) else e for e in d["evidence"]]
    return d


def timed(argv, env, cwd, n=LATENCY_SAMPLES):
    """Wall time in milliseconds of n runs after one warm-up; exit codes must be 0."""
    out, bad = [], 0
    run(argv, env=env, cwd=cwd, timeout=60)
    for _ in range(n):
        t0 = time.perf_counter()
        res = run(argv, env=env, cwd=cwd, timeout=60)
        out.append((time.perf_counter() - t0) * 1000)
        bad += res.returncode != 0
    return out, bad


def guide_read_once(j, cwd) -> tuple[float, bool]:
    """Spawn `aibox mcp serve --context knowledge`, initialize, read the start guide, end: wall milliseconds."""
    t0 = time.perf_counter()
    c = H.MCPClient([j.r.a.aibox, "mcp", "serve", "--context", "knowledge"], j.aibox_env(), str(cwd))
    ok = False
    try:
        c.start()
        resp = c.request("resources/read", {"uri": GUIDE_URI}, 30)
        ok = bool(resp and isinstance((resp.get("result") or {}).get("contents"), list))
    finally:
        c.close()
    return (time.perf_counter() - t0) * 1000, ok


# --------------------------------------------------------------------------- J-OI-30
def j30(j, st):
    r = j.r
    cwd = j.work("lat")
    env = j.aibox_env()
    series = {}
    for label, argv in (("help", [r.a.aibox, "help"]), ("version", [r.a.aibox, "version"])):
        ms, bad = timed(argv, env, str(cwd))
        series[label] = ms
        j.ok(bad == 0, f"aibox {label} exits 0 in every run")
    guide_ms, bad = [], 0
    guide_read_once(j, cwd)
    for _ in range(LATENCY_SAMPLES):
        ms, good = guide_read_once(j, cwd)
        guide_ms.append(ms)
        bad += not good
    series["guide"] = guide_ms
    j.ok(bad == 0, "a guide resource read answers contents in every run")
    for label, ms in series.items():
        j.ok(len(ms) == LATENCY_SAMPLES and p95(ms) <= LATENCY_LIMIT_MS, f"p95 of {label} is at most {LATENCY_LIMIT_MS:.0f} ms")
    worst = max(p95(ms) for ms in series.values())
    st["latency"] = {"samples": min(len(ms) for ms in series.values()), "p95Millis": round(worst, 1), "passed": worst <= LATENCY_LIMIT_MS}


# --------------------------------------------------------------------------- J-OI-31
def j31(j, st):
    r = j.r
    work = r.dir.parent / f"aibox-v109-{r.id}-demo"
    (work / "examples").mkdir(parents=True)
    shutil.copytree(REPO / "examples" / "minimal", work / "examples" / "minimal", symlinks=True)
    r.workspaces.add(str(work))
    env = j.aibox_env()
    root = str((work / "examples" / "minimal").resolve())
    v = j.aibox(["version"], cwd=str(work))
    j.ok(v.returncode == 0 and v.stdout.strip() != "", "aibox version answers")
    cases = mismatches = 0

    def pair(label, cli_env, mcp_env, cid, mid):
        nonlocal cases, mismatches
        cases += 1
        same = cli_env is not None and parity_view(cli_env, cid) == parity_view(mcp_env, mid)
        mismatches += 0 if same else 1
        j.ok(same, f"{label}: the CLI and MCP results are equal as parity.compare states")

    # 1 inspect_workspace: the documented command, then the MCP local tool
    res = j.aibox(["inspect", "--context", "local", "--project", "examples/minimal", "--format", "json"], cwd=str(work))
    cli_env = H.stdout_json(res)
    j.ok(res.returncode == 0 and cli_env is not None, "aibox inspect --context local succeeds")
    c = H.MCPClient([r.a.aibox, "mcp", "serve", "--context", "local"], env, str(work))
    try:
        c.start()
        mid = f"h{secrets.token_hex(6)}"
        mdoc, err = H.mcp_result(c.call("inspect_workspace", {"requestId": mid, "projectRoot": root}))
    finally:
        c.close()
    j.ok(mdoc is not None and not err, "MCP inspect_workspace succeeds with isError false")
    if cli_env is not None:
        j.ok(not schema_result_errors("credential-transfer", cli_env), "the CLI result validates against the schema in force")
    pair("inspect_workspace", cli_env, mdoc, (cli_env or {}).get("requestId", ""), mid)
    # 2 the log source: the fixture rotation set, the call ID CURRENT on both sides, logging off
    logd = r.home / "state" / "aibox" / "logs"
    logd.mkdir(parents=True, exist_ok=True)
    for rel in ("aibox.log", "aibox.log.1"):
        shutil.copyfile(SPEC / "fixtures" / "logs" / rel, logd / rel)
    flags = ["--log-file", "aibox.log", "--log-level", "off"]
    res = j.aibox(["logs", "--context", "local", "--source", "aibox", "--tail", "20", "--project", "examples/minimal", "--format", "json",
                   "--request-id", "CURRENT", *flags], cwd=str(work))
    lenv = H.stdout_json(res)
    j.ok(res.returncode == 0 and lenv is not None and lenv.get("outcome") == "succeeded", "aibox logs --context local --source aibox succeeds")
    c = H.MCPClient([r.a.aibox, "mcp", "serve", "--context", "local", *flags], env, str(work))
    try:
        c.start()
        ldoc, err = H.mcp_result(c.call("read_logs", {"requestId": "CURRENT", "projectRoot": root, "source": "aibox", "tailLines": 20}))
    finally:
        c.close()
    j.ok(ldoc is not None and not err, "MCP read_logs (source aibox) succeeds")
    if lenv is not None:
        j.ok(not schema_result_errors("operation-result", lenv), "the read_logs result validates against the result schema of this version")
    pair("read_logs aibox", lenv, ldoc, "CURRENT", "CURRENT")
    # 3 the documented example with --log-file demo.log, run once after a seeding call that writes demo.log
    j.aibox(["inspect", "--context", "local", "--project", "examples/minimal", "--format", "json", "--log-file", "demo.log"], cwd=str(work))
    res = j.aibox(["logs", "--context", "local", "--source", "aibox", "--tail", "20", "--project", "examples/minimal", "--log-file", "demo.log", "--format", "json"], cwd=str(work))
    denv = H.stdout_json(res)
    j.ok(res.returncode == 0 and denv is not None and denv.get("outcome") == "succeeded", "the documented logs example succeeds")
    # 4 operator server with the run's disposable policy (the test equivalent of /etc/aibox/operator-policy.json)
    pol = str(r.dir / "policy.json")
    c = H.MCPClient([r.a.aibox, "mcp", "serve", "--context", "operator", "--policy", pol, "--requester", "host-agent"], env, str(work))
    try:
        c.start()
        tl = c.request("tools/list", {}, 30)
        names = sorted(t["name"] for t in ((tl or {}).get("result") or {}).get("tools", []))
        want = sorted(json.loads((REGISTRY_SPEC / "interfaces.json").read_text())["registry"]["operator"]["tools"])
        j.ok(names == want, "the operator server lists the tools of the operator registry")
        mid = f"h{secrets.token_hex(6)}"
        sdoc, err = H.mcp_result(c.call("inspect_environment", {"requestId": mid, "projectRoot": root, "runtimeContext": "disposable"}))
    finally:
        c.close()
    res = j.aibox(["status", "--project", "examples/minimal", "--runtime-context", "disposable", "--policy", pol, "--format", "json"], cwd=str(work))
    senv = H.stdout_json(res)
    r.sweep(Path(root), senv)
    j.ok(senv is not None and sdoc is not None, "aibox status and MCP inspect_environment both answer")
    pair("inspect_environment", senv, sdoc, (senv or {}).get("requestId", ""), mid)
    st["parity"] = {"cases": cases, "mismatches": mismatches}


def schema_result_errors(which: str, doc) -> list[str]:
    import v108.schema as S
    p = (SPEC / "schemas" / "operation-result.schema.json") if which == "operation-result" else \
        REPO / "docs" / "specs" / "harness-state" / "v2" / "schemas" / "operation-result.schema.json"  # in force once V1-10 is implemented
    sch = json.loads(p.read_text())
    S.REGISTRY.by_id.setdefault(sch["$id"], sch)
    return S.Validator(sch).errors(doc)


# --------------------------------------------------------------------------- J-OI-34
def start_request(c, method, params):
    c.n += 1
    c.send({"jsonrpc": "2.0", "id": c.n, "method": method, "params": params})
    return c.n


def wait_reply(c, rid, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            m = c.q.get(timeout=1)
        except Exception:  # queue.Empty
            continue
        if m is None:
            return None
        if m.get("id") == rid:
            return m
    return None


def j34(j, st):
    r = j.r
    H.j38(j)                                        # granted calls equal the CLI; no grant is refused with no effect
    # ungranted and swapped, on a running environment
    w = j.work("guard")
    d = j.digest(w)
    e, _ = j.op("up", w, "--expected-input-digest", d)
    r.sweep(w, e)
    cid = H.need(H.cid_of(e), "container")
    decoy = H.create_decoy(j, "swap-decoy", {})
    for tool, args in (("start_environment", {"expectedInputDigest": d}), ("stop_environment", {"expectedInputDigest": d, "resourceId": cid}),
                       ("remove_environment", {"expectedInputDigest": d, "resourceId": cid, "acknowledgeDisruption": True}),
                       ("build_environment", {"expectedInputDigest": d}), ("rebuild_environment", {"expectedInputDigest": d, "resourceId": cid, "acknowledgeDisruption": True})):
        n0 = len(read_log(r.log))
        m, err = H.mcp_call(j, w, tool, args, [])
        j.ok(bool(err and m and m.get("outcome") == "refused" and (m.get("error") or {}).get("code") == "not_authorized"), f"{tool} without a grant is refused not_authorized")
        j.ok(not any(H.mutating(c) for c in read_log(r.log)[n0:]), f"{tool} without a grant made no mutating call")
    if decoy:
        for tool in ("stop_environment", "remove_environment"):
            extra = {"acknowledgeDisruption": True} if tool == "remove_environment" else {}
            n0 = len(read_log(r.log))
            m, err = H.mcp_call(j, w, tool, {"expectedInputDigest": d, "resourceId": decoy, **extra},
                                [{"id": "g-sw", "operation": tool, "inputDigest": d, "resourceId": cid}])
            j.ok(bool(err and m and m.get("outcome") == "refused"), f"{tool} with a swapped container ID is refused")
            j.ok(not any(H.mutating(c) for c in read_log(r.log)[n0:]), f"{tool} with a swapped container ID made no mutating call")
        j.ok(r.state(decoy) == "running" and r.state(cid) == "running", "the decoy and the real container are untouched")
    e, _ = j.op("stop", w, "--resource-id", cid, "--expected-input-digest", d)
    e, _ = j.op("remove", w, "--resource-id", cid, "--expected-input-digest", d, "--yes")
    # cancel an up through notifications/cancelled
    r.d("pull", H.PINNED_IMAGE, timeout=900)
    w2 = j.work("cancel", "fixtures/definitions/slow-post-create")
    H.write_slow(w2, "post", r.id + "c")
    d2 = j.digest(w2)
    rid = f"h{secrets.token_hex(6)}"
    pol = H.mcp_policy(j, w2, [{"id": "g-up", "operation": "start_environment", "inputDigest": d2}])
    c = H.MCPClient([r.a.aibox, "mcp", "serve", "--context", "operator", "--policy", pol, "--requester", "host-agent"], j.aibox_env(), str(w2))
    try:
        c.start()
        n = start_request(c, "tools/call", {"name": "start_environment", "arguments": {"requestId": rid, "projectRoot": str(w2), "runtimeContext": "disposable", "expectedInputDigest": d2}})
        t0, running = time.time(), None
        while time.time() - t0 < 900 and running is None:
            running = next((x for x in r.candidates(w2) if r.state(x) == "running"), None)
            time.sleep(1)
        time.sleep(3)
        c.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": n}})
        wait_reply(c, n, 60)                         # a reply is allowed, its absence is accepted
    finally:
        c.close()
    r.sweep(w2, None)
    j.ok(running is not None, "the cancelled up had started a container")
    deadline, state = time.time() + 60, None
    while time.time() < deadline and state not in ("partial", "cancelled"):
        state = H.record_state(r, rid)
        time.sleep(1)
    j.ok(state in ("partial", "cancelled"), "the cancelled up left a partial or cancelled record")
    c = H.MCPClient([r.a.aibox, "mcp", "serve", "--context", "operator", "--policy", str(r.dir / "policy.json"), "--requester", "host-agent"], j.aibox_env(), str(w2))
    try:
        c.start()
        doc, err = H.mcp_result(c.call("inspect_operation", {"requestId": f"h{secrets.token_hex(6)}", "projectRoot": str(w2), "operationId": rid}))
    finally:
        c.close()
    j.ok(doc is not None and not err and (doc.get("data") or {}).get("state") in ("partial", "cancelled"), "inspect_operation reads the record of the cancelled up")
    d3 = j.digest(w2)
    stt, _ = j.op("status", w2)
    k = H.cid_of(stt)
    if k:
        j.op("remove", w2, "--resource-id", k, "--expected-input-digest", d3, "--yes")


# --------------------------------------------------------------------------- J-OI-35
def j35(j, st):
    r = j.r
    w = j.work("logs")
    cfg = str(w / ".devcontainer" / "devcontainer.json")
    vol = H.home_volume(w)
    r.d("volume", "create", "--label", f"aibox-v109-run={r.id}", vol)
    r.ledger["volumes"].add(vol)
    script = f"echo out-line; echo err-line >&2; echo canary {CANARY}; sleep 3600"
    res = r.d("run", "-d", "--name", f"{r.prefix}logger", "--label", f"aibox-v109-run={r.id}",
              "--label", f"devcontainer.local_folder={w}", "--label", f"devcontainer.config_file={cfg}",
              "-v", f"{vol}:/home/aibox", H.PINNED_IMAGE, "sh", "-c", script, timeout=300)
    cid = res.stdout.strip().splitlines()[-1] if res.stdout.strip() else ""
    j.ok(res.returncode == 0 and H.HEX64.match(cid) is not None, "the logging container started")
    if not H.HEX64.match(cid):
        return
    r.track(cid)
    time.sleep(3)
    common = ["--project", str(w), "--runtime-context", "disposable", "--policy", str(r.dir / "policy.json")]
    rid = f"h{secrets.token_hex(6)}"
    res = j.aibox(["logs", "--context", "operator", "--source", "runtime", "--tail", "20", "--resource-id", cid, *common, "--format", "json", "--request-id", rid], cwd=str(w))
    cli = H.stdout_json(res)
    j.ok(res.returncode == 0 and cli is not None and cli.get("outcome") == "succeeded", "aibox logs --source runtime succeeds")
    c = H.MCPClient([r.a.aibox, "mcp", "serve", "--context", "operator", "--policy", str(r.dir / "policy.json"), "--requester", "host-agent"], j.aibox_env(), str(w))
    try:
        c.start()
        mid = f"h{secrets.token_hex(6)}"
        doc, err = H.mcp_result(c.call("read_logs", {"requestId": mid, "projectRoot": str(w), "source": "runtime", "tailLines": 20,
                                                     "runtimeContext": "disposable", "resourceId": cid}))
    finally:
        c.close()
    j.ok(doc is not None and not err, "MCP read_logs (source runtime) succeeds")
    a, b = parity_view(cli, rid), parity_view(doc, mid)
    ea, eb = ((a or {}).get("data") or {}).get("entries"), ((b or {}).get("data") or {}).get("entries")
    j.ok(ea is not None and ea == eb and len(ea) >= 2, "the CLI and MCP entries are equal")
    entries = ea or []
    j.ok(all(e.get("stream") in ("stdout", "stderr") and e.get("timestamp") and len(e.get("text", "")) <= 4096 for e in entries) and len(entries) <= 1000,
         "every entry has stream and timestamp and is bounded")
    j.ok({"stdout", "stderr"} <= {e.get("stream") for e in entries}, "both streams are present")
    j.ok(((cli or {}).get("data") or {}).get("untrusted") is True and ((doc or {}).get("data") or {}).get("untrusted") is True, "untrusted is true in both")
    text = json.dumps([cli, doc])
    j.ok("[redacted]" in text and CANARY not in text and "ghp_" not in text, "the canary the container wrote is redacted")
    r.stop_and_remove(cid)


# --------------------------------------------------------------------------- J-OI-36
def j36(j, st):
    ev = st["evidence_so_far"]
    forbidden = st["forbidden"]
    schema_e = schema_errors(ev)
    j.ok(not schema_e, "the evidence of J-OI-30 to J-OI-35 is valid against host-evidence.schema.json: " + "; ".join(schema_e[:3]))
    hy = hygiene_errors(ev, forbidden)
    j.ok(not hy, "the evidence holds only booleans, digests, counts, versions and fixed identifiers: " + "; ".join(hy[:3]))
    table = docs_client_table()
    passed = sorted(c["name"] for c in ev.get("clients", []) if c["passed"])
    j.ok(table is not None, "the documentation has the section tested-clients of clients.md")
    if table is not None:
        j.ok(sorted(table) == passed, f"the documentation's client table is exactly the clients with passed true (docs {sorted(table)}, evidence {passed})")


def docs_client_table(path: Path | None = None) -> list[str] | None:
    """Names of the clients in the table of the section `tested-clients` of clients.md; None if absent."""
    p = path or REPO / "docs-site" / "content" / "docs" / "interfaces" / "clients.md"
    try:
        text = p.read_text()
    except OSError:
        return None
    sec = None
    parts = re.split(r"^## ", text, flags=re.M)
    for part in parts[1:]:
        head = part.splitlines()[0].strip().lower().replace(" ", "-")
        if head == "tested-clients":
            sec = part
            break
    if sec is None:
        return None
    names = []
    for line in sec.splitlines():
        if line.startswith("|") and not re.match(r"^\|\s*[-: ]+\|", line):
            first = line.strip("|").split("|")[0].strip().strip("`*").lower()
            if first in ("codex", "claude"):
                names.append(first)
    return names


# --------------------------------------------------------------------------- the run
RUNNERS = {"J-OI-30": j30, "J-OI-31": j31, "J-OI-34": j34, "J-OI-35": j35, "J-OI-36": j36}


def prepare_run(r):
    policy_sha, tools = H.prepare(r)
    p = r.dir / "policy.json"
    doc = json.loads(p.read_text())
    if "read_logs" not in doc["operations"]:
        doc["operations"].append("read_logs")
    p.write_text(json.dumps(doc, indent=2))
    os.chmod(p, 0o600)
    return sha256_file(p), tools


def plan_text(r) -> str:
    return "\n".join([
        f"plan for {SPEC_ID}", f"run ID: {r.id}", f"run directory: {r.dir}",
        f"workspace directories: {r.dir.parent}/aibox-v109-{r.id}-<name>",
        f"may create and remove containers labelled {r.label} or with devcontainer.local_folder under a workspace directory",
        f"may create and remove images tagged {r.image_prefix}* and volumes or networks that results of this run listed",
        "stops a running container of the run before removing it and never uses -f; never prunes; no name-pattern-only removal; no removal of a resource that fails the proof",
        "images present before the run are kept",
        "policy: principal the effective user; one context 'disposable'; the seven lifecycle operations, read_logs and inspect_operation; grants only in per-call copies",
        f"executables.runtime is the recorder shim {r.dir}/bin/docker; executables.devcontainer {r.a.devcontainer}; executables.compose {r.a.compose or '(required for a run)'}",
        "J-OI-32 and J-OI-33 stop and wait for a human at a terminal; they print the exact instructions first",
        "a redacted diagnostics file is written to the evidence directory whatever happens"])


def redact_text(s: str, r=None) -> str:
    """Diagnostics redaction: paths of the run and the user's home, the user name, canaries, secret shapes."""
    s = str(s)
    pairs = []
    if r is not None:
        pairs += [(str(r.dir.parent), "<WORK>"), (str(r.dir), "<RUN>"), (str(r.home), "<RUNHOME>")] + [(c, "[redacted]") for c in r.canaries]
    home = os.environ.get("HOME")
    if home and home != "/":
        pairs.append((home, "<HOME>"))
    try:
        user = os.environ.get("USER") or os.getlogin()
        if len(user) > 2:
            pairs.append((user, "<USER>"))
    except OSError:
        pass
    for a, b in sorted(pairs, key=lambda x: -len(x[0])):
        if a:
            s = s.replace(a, b)
    s = s.replace(CANARY, "[redacted]")
    for shape in (r"gh[pousr]_[A-Za-z0-9]{36,}", r"github_pat_[A-Za-z0-9_]{22,}", r"sk-[A-Za-z0-9_-]{20,}", r"AKIA[0-9A-Z]{16}", r"(?i)bearer [A-Za-z0-9._~+/-]{16,}=*"):
        s = re.sub(shape, "[redacted]", s)
    return s[:600]


def write_diagnostics(path: Path, doc: dict, r=None) -> None:
    """Redacted, always written; a failure to write it is reported on stderr and never hides the run's result."""
    try:
        text = json.dumps(_redact_doc(doc, r), indent=2, sort_keys=True, default=str)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n")
    except OSError as e:
        print(f"diagnostics not written: {e}", file=sys.stderr)


def _redact_doc(doc, r):
    if isinstance(doc, str):
        return redact_text(doc, r)
    if isinstance(doc, dict):
        return {k: _redact_doc(v, r) for k, v in doc.items()}
    if isinstance(doc, list):
        return [_redact_doc(v, r) for v in doc]
    return doc


def aibox_version(a) -> str:
    res = run([a.aibox, "version"], env=clean_env("/nonexistent"), timeout=30)
    first = (res.stdout.strip().splitlines() or ["unknown"])[0]
    m = re.search(r"[0-9][0-9A-Za-z.+-]*", first)
    return (m.group(0) if m else "unknown")[:64]


def main_run(a, human: Human | None = None) -> int:
    human = human or Human()
    diag = {"spec": SPEC_ID, "argv": [x for x in sys.argv[1:] if not x.startswith("--evidence")], "stage": "start", "stop": None}
    evdir = Path(a.evidence or Path.cwd() / "host-evidence" / "run").resolve()
    r = None
    try:
        H.check_refusals(a)
        for flag in ("aibox", "compose", "buildx", "cli_archive"):
            if not getattr(a, flag):
                raise Refusal(f"--{flag.replace('_', '-')} is required for a run")
        r = H.Run(a)
        diag["runId"] = r.id
        diag["stage"] = "preflight"
        H.engine_answers(r)
        policy_sha, tools = prepare_run(r)
        diag["tools"] = tools
        r.before = r.inventory()
        diag["inventoryBefore"] = {k: len(v) for k, v in r.before.items()}
        print(plan_text(r))
        sys.stdout.flush()
    except (Refusal, SafetyStop) as e:
        diag.update(stage="refused", stop=str(e))
        write_diagnostics(evdir / "diagnostics.json", diag, r)
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        diag.update(stage="crashed-before-run", stop=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-1500:])
        write_diagnostics(evdir / "diagnostics.json", diag, r)
        raise

    def on_term(signum, frame):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, on_term)
    st: dict = {"forbidden": [*r.canaries, CANARY, str(r.dir), str(r.home), os.environ.get("USER", "")]}
    results, clients, js, stop, cleanup, after = [], [], [], None, None, None
    diag["stage"] = "journeys"
    try:
        for jid in (a.journey or sorted(JOURNEYS)):
            j = HJ(r, jid)
            js.append(j)
            print(f"== {jid} {JOURNEYS[jid]}")
            sys.stdout.flush()
            try:
                if jid == "J-OI-32":
                    run_client_journey(j, "codex", human, clients)
                elif jid == "J-OI-33":
                    run_client_journey(j, "claude", human, clients)
                elif jid == "J-OI-36":
                    st["evidence_so_far"] = build_evidence(r, a, results, clients, st, [])
                    RUNNERS[jid](j, st)
                else:
                    RUNNERS[jid](j, st)
            except KeyboardInterrupt:
                raise
            except NoHuman as e:
                j.ok(False, str(e))
            except Exception as e:  # noqa: BLE001 - a journey crash is a failure, not a harness stop
                j.ok(False, f"journey crashed: {type(e).__name__}: {str(e)[:160]}")
                j.failed.append(traceback.format_exc()[-600:])
            r.check_decoys()
            if any(c["forbidden"] for c in read_log(r.log) if c["aibox"]):
                stop = "a forbidden call was made by aibox"
            results.append(j.result())
            if stop:
                break
    except KeyboardInterrupt:
        stop = "interrupted"
    finally:
        diag["stage"] = "cleanup"
        r.reap_spawned()
        cleanup = r.cleanup()
        after = r.inventory()
        cleanup["inventoryRestored"] = H.inventory_restored(r.before, after)
        log = r.log_snapshot
        diag.update(stage="finished", stop=stop, cleanup=cleanup, recorder=tally(log),
                    journeys=[{"id": j.id, "checks": j.checks, "failures": j.failures, "failed": j.failed[:20]} for j in js],
                    inventoryAfter={k: len(v) for k, v in after.items()})
        write_diagnostics(evdir / "diagnostics.json", diag, r)
    ev = build_evidence(r, a, results, clients, st, log, cleanup=cleanup)
    ok = all(x["passed"] for x in results) and not stop and not any(cleanup["leftovers"].values()) and cleanup["inventoryRestored"]
    wrote, errs = write_evidence(evdir / "host-evidence.json", ev, st["forbidden"])
    diag["evidenceWritten"], diag["evidenceErrors"] = wrote, errs[:5]
    write_diagnostics(evdir / "diagnostics.json", diag, r)
    print(json.dumps({"ok": ok and wrote, "runId": r.id, "evidenceWritten": wrote, "evidenceErrors": errs[:5], "stop": stop}))
    return 0 if ok and wrote else 1


def build_evidence(r, a, results, clients, st, log, cleanup=None) -> dict:
    """The evidence of schemas/host-evidence.schema.json from observations; nothing is typed in."""
    rec = {"childCalls": sum(1 for c in (log or read_log(r.log)) if c.get("aibox")),
           "decoyContainersTouched": int(r.decoys_changed), "leftovers": sum((cleanup or {}).get("leftovers", {}).values()) if cleanup else 0}
    ev = {"schemaVersion": "aibox.operator-interface-host-evidence/v1",
          "run": {"target": "linux/amd64+docker", "aiboxDigest": "sha256:" + sha256_file(a.aibox), "aiboxVersion": aibox_version(a),
                  "goSdkVersion": go_sdk_version(), "operatorConfirmedDisposable": bool(a.confirm_disposable)},
          "journeys": [dict(x) for x in results] or [{"id": "J-OI-30", "passed": False, "checks": 0, "failures": 0, "durationSeconds": 0.0}],
          "recorder": rec}
    if clients:
        ev["clients"] = clients
    if "latency" in st:
        ev["latency"] = st["latency"]
    if "parity" in st:
        ev["parity"] = st["parity"]
    return ev


# --------------------------------------------------------------------------- selftest with a fake aibox
FAKE_AIBOX = r'''#!{py} -I
import json, sys
a = sys.argv[1:]
if a[:1] == ["version"]:
    print("aibox 1.0.0-selftest"); sys.exit(0)
if a[:1] == ["help"]:
    print("aibox v1 preview\n  aibox logs"); sys.exit(0)
if a[:2] != ["mcp", "serve"]:
    sys.exit(2)
ctx = a[a.index("--context") + 1] if "--context" in a else "knowledge"
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    i, meth, p = m["id"], m["method"], m.get("params") or {{}}
    res = {{}}
    if meth == "initialize":
        res = {{"protocolVersion": p.get("protocolVersion"), "serverInfo": {{"name": "aibox", "version": "1.0.0-selftest"}}, "capabilities": {{"tools": {{}}, "resources": {{}}}}}}
    elif meth == "tools/list":
        res = {{"tools": [{{"name": "get_guide"}}, {{"name": "get_template"}}] + ([{{"name": "inspect_workspace"}}] if ctx == "local" else [])}}
    elif meth == "resources/read":
        res = {{"contents": [{{"uri": p["uri"], "mimeType": "text/markdown", "text": "# guide"}}]}}
    elif meth == "tools/call":
        res = {{"isError": False, "structuredContent": {{"schemaVersion": "aibox.operation-result/v1", "outcome": "succeeded"}}, "content": []}}
    sys.stdout.write(json.dumps({{"jsonrpc": "2.0", "id": i, "result": res}}) + "\n"); sys.stdout.flush()
'''


def selftest(a) -> int:
    """Fake docker (the V1-08 selftest of cleanup by proof, with v109 labels) plus fake aibox: the latency
    series, the relay and the evidence writer with its schema check and scan."""
    rc = H.selftest(a)
    tmp = Path(tempfile.mkdtemp(prefix="aibox-v109-selftest-")).resolve()
    try:
        fa = tmp / "aibox"
        fa.write_text(FAKE_AIBOX.replace("{py}", sys.executable).replace("{{", "{").replace("}}", "}"))
        os.chmod(fa, 0o700)
        ms, bad = timed([str(fa), "version"], clean_env(str(tmp)), str(tmp), n=5)
        facts = tmp / "facts.json"
        feed = ""
        for m in ({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                  {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": GUIDE_URI}}):
            feed += json.dumps(m) + "\n"
        pr = subprocess.run([sys.executable, "-I", str(SELF), "--relay", str(facts), str(fa), *DOC_ARGV["knowledge"]], input=feed.encode(),
                            capture_output=True, timeout=60)
        f = json.loads(facts.read_text())
        ok = bad == 0 and len(ms) == 5 and pr.returncode == 0 and f["toolsListed"] and f["guideRead"] and f["protocolVersion"] == "2025-11-25"
        print(json.dumps({"ok": ok and rc == 0, "relayFacts": f, "cleanupSelftestExit": rc}))
        return 0 if ok and rc == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- command line
def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--confirm-disposable", action="store_true", help="a human confirms that this host is disposable")
    p.add_argument("--devcontainer", help="path of the pinned Dev Container CLI launcher (it must exec an absolute Node path)")
    p.add_argument("--aibox", help="absolute path of the linux/amd64 aibox binary under test")
    p.add_argument("--compose", help="absolute path of the pinned docker-compose executable")
    p.add_argument("--buildx", help="absolute path of the pinned docker-buildx binary; installed as a CLI plugin of the run's own HOME (V1-08 harness)")
    p.add_argument("--cli-archive", help="path of the vendored Dev Container CLI archive")
    p.add_argument("--docker", help="path of the docker executable")
    p.add_argument("--journey", action="append", choices=sorted(JOURNEYS))
    p.add_argument("--evidence", help="directory for host-evidence.json and diagnostics.json")
    p.add_argument("--work-dir", help="parent of the run directory (outside HOME)")
    p.add_argument("--allow-root", action="store_true")
    p.add_argument("--keep", action="store_true")
    p.add_argument("--operator-is-human", action="store_true", help="record that a human started the run")
    p.add_argument("--list", action="store_true")
    p.add_argument("--plan", action="store_true")
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--selftest-case", choices=["clean", "forbidden-calls", "canary-in-evidence", "leftover"])
    p.add_argument("--emit-evidence", action="store_true")
    return p


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--relay"]:
        return relay_main(argv[1:])
    a = build_parser().parse_args(argv)
    if a.list:
        for k, v in sorted(JOURNEYS.items()):
            print(f"{k}  {v}")
        return 0
    try:
        if a.selftest:
            return selftest(a)
        if a.plan:
            H.check_refusals(a)
            print(plan_text(H.Run(a)))
            return 0
        return main_run(a)
    except Refusal as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except SafetyStop as e:
        print(f"stopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
