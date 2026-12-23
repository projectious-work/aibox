"""A stand-in for a correct `aibox` (self-test of the V1-16 suite only): `doctor`, `inspect`, `mcp serve`, `help`, `--version`.

Its findings come from the reference model of the contract (scripts/spec/doctor_reference.py) over the real project tree; the facts of a
case come from the case file named by DR16_CASE (the suite sets it only with --selftest-hint). It starts the six operator probes through the
executables of the policy, so calls.log of the fakes is real. `standin.cfg` (JSON, next to this file or named by STANDIN_CFG) holds `repo`
and optionally `mutate`: a name from MUTANTS that makes the stand-in misbehave in one way, so that a journey must fail."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CFG = json.loads(Path(os.environ.get("STANDIN_CFG") or HERE / "standin.cfg").read_text())
REPO = Path(CFG["repo"])
MUT = set(CFG.get("mutate") or [])
sys.path.insert(0, str(REPO / "scripts/spec"))
import doctor_reference as D  # noqa: E402

FORBIDDEN = {"--fix", "--repair", "--apply", "--yes", "--integrity"}
COMMON = {"--format", "--color", "--log-level", "--log-format", "--log-file", "--timeout", "--settings-file", "--env-file"}
VALUE = {"--context", "--check", "--expected-input-digest", "--project", "--config", "--runtime-context", "--policy", "--request-id"} | COMMON


def bootstrap(msg, code=2):
    sys.stderr.write(json.dumps({"event": "bootstrap", "reason": "usage_error", "message": msg}) + "\n")
    sys.exit(code)


def parse(argv):
    o = {"check": [], "online": False}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in FORBIDDEN or not a.startswith("--"):
            bootstrap(f"unknown or forbidden argument {a}")
        if a == "--online":
            o["online"] = True
        elif a in VALUE:
            if i + 1 >= len(argv):
                bootstrap(f"{a} needs a value")
            v = argv[i + 1]
            i += 1
            if a == "--check":
                o["check"].append(v)
            else:
                if a in o and a not in ("--env-file",):
                    bootstrap(f"{a} repeated")
                o[a] = v
        else:
            bootstrap(f"unknown flag {a}")
        i += 1
    return o


def digest_of(root):
    h = hashlib.sha256()
    p = Path(root, ".devcontainer/devcontainer.json")
    try:
        h.update(p.read_bytes())
    except OSError:
        h.update(b"")
    return "sha256:" + h.hexdigest()


def sanitized(root):
    """A copy without the hostile files (links out of the tree, FIFOs, unreadable or huge files), so that the reference model can read it."""
    tmp = tempfile.mkdtemp(prefix="standin-")
    dst = Path(tmp, "p")
    rootp = Path(root).resolve()
    for dp, dn, fn in os.walk(rootp):
        rel = Path(dp).relative_to(rootp)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for n in fn:
            s = Path(dp, n)
            try:
                if s.is_symlink() and not str(s.resolve()).startswith(str(rootp)):
                    continue
                if not s.is_file() or s.stat().st_size > (1 << 20) or not os.access(s, os.R_OK):
                    continue
                shutil.copy(s, dst / rel / n)
            except OSError:
                continue
    return tmp, dst


PROBE_BOUND = 5.0


def run_probes(policy, root, case_facts, timeout, started):
    """doctor@v3 DR-044: each probe has its own bound of 5 seconds; a probe is not started where the remaining time is shorter than that bound.
    Returns True where a probe did not run to its end (its findings are unavailable probe_failed)."""
    pol = json.loads(Path(policy).read_text())
    dc, rt = pol["executables"]["devcontainer"], pol["executables"]["runtime"]
    seq = [[dc, "--version"], [rt, "info", "--format", "{{.ID}}"], [rt, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
           [rt, "ps", "-a", "--no-trunc", "--filter", f"label=devcontainer.local_folder={root}", "--format", "{{.ID}}"]]
    ids, hung = [], False
    env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}

    def one(argv, capture):
        nonlocal hung
        remaining = timeout - (time.monotonic() - started) - 0.25
        if remaining < PROBE_BOUND:
            hung = True
            return None
        try:
            return subprocess.run(argv, stdout=subprocess.PIPE if capture else subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
                                  timeout=PROBE_BOUND, env=env, start_new_session=True)
        except subprocess.TimeoutExpired:
            hung = True
            return None

    for argv in seq:
        if not os.path.exists(argv[0]):
            continue
        r = one(argv, argv[1:2] == ["ps"])
        if r is None:
            break
        if argv[1:2] == ["ps"]:
            ids = r.stdout.split()
        if r.returncode != 0 and argv[1:2] == ["info"]:
            break
    else:
        for i in ids:
            one([rt, "inspect", "--type", "container", i], False)
        if ids:
            one([rt, "image", "inspect", "example/image:1"], False)
    return hung


def hung_probes(res):
    """The checks that read the launcher, the engine or the environment are unavailable probe_failed (DR-044); the others stay."""
    res["findings"] = [D.finding(f["code"], "unavailable", "probe_failed", "", "probe:engine") if D.NEEDS[f["code"]] == "host" else f for f in res["findings"]]
    res["complete"] = False
    res["exit"] = D.exit_class(res["findings"], False, False)
    return res


def compute(o, context, started=None, timeout=30.0):
    cid = os.environ.get("DR16_CASE")
    case = {"context": context, "request": {"checks": o["check"] or None, "offline": not o["online"]}, "facts": {"inContainer": False}}
    if os.environ.get("DR16_CASE_JSON"):
        c = json.loads(os.environ["DR16_CASE_JSON"])  # a case of the suite itself (two public references of one registry)
        case["facts"] = c["facts"]
        case["request"] = c["request"] | ({"checks": o["check"]} if o["check"] else {})
    elif cid:
        c = json.loads((REPO / "docs/specs/doctor/v3/fixtures/cases" / f"{cid}.json").read_text())
        case["facts"] = c["facts"]
        case["request"] = c["request"] | ({"checks": o["check"]} if o["check"] else {})
    if o["online"]:
        case["request"] = case["request"] | {"offline": False}
    root = o.get("--project") or os.getcwd()
    tmp, dst = sanitized(root)
    try:
        try:
            res = D.run(case, Path(dst))
        except RecursionError:
            Path(dst, ".devcontainer/devcontainer.json").write_text("{")
            res = D.run(case, Path(dst))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    state = Path(os.environ.get("XDG_STATE_HOME") or os.path.join(os.environ.get("HOME", ""), ".local/state"), "aibox/operations")
    try:
        has_fifo = context == "operator" and state.is_dir() and any(stat.S_ISFIFO(p.lstat().st_mode) for p in state.iterdir())
    except OSError:
        has_fifo = False  # a store that cannot be read is the case of c30, which the facts of the case describe
    if has_fifo:
        # a record that is a FIFO is never opened for a read that blocks; the check is unavailable, never healthy (DR-022)
        res["findings"] = [D.finding("operation.records", "unavailable", "probe_failed", "", "probe:records") if f["code"] == "operation.records" else f for f in res["findings"]]
        res["complete"] = False
    dp = Path(root, ".devcontainer/devcontainer.json")
    if dp.exists() and dp.stat().st_size > (1 << 20):
        res["findings"] = [D.finding("project.definition", "unavailable", "probe_failed", "", "probe:fs") if f["code"] == "project.definition" else f for f in res["findings"]]
        res["complete"] = False
    try:
        feats = D.feature_refs(D.Run({"context": context, "request": {}, "facts": {}}, Path(root))) if False else None
    except Exception:  # noqa: BLE001
        feats = None
    try:
        txt = D.strip_jsonc(dp.read_text()) if dp.exists() and dp.stat().st_size < (1 << 20) else "{}"
        feats = list((json.loads(txt).get("features") or {}).keys())
    except Exception:  # noqa: BLE001
        feats = []
    if len(feats) > 64:
        res["findings"] = [D.finding("feature.reference", "unavailable", "probe_failed", "", "probe:fs") if f["code"] == "feature.reference" else f for f in res["findings"]]
        res["complete"] = False
    if context == "operator" and o["online"] and os.environ.get("AIBOX_TEST_DR_REGISTRY_HOST"):
        import ssl, urllib.error, urllib.parse, urllib.request
        sc = ssl.create_default_context(cafile=os.environ.get("AIBOX_TEST_DR_CA_FILE"))
        for ref in feats:
            if ref.startswith("./") or ":" not in ref.split("/")[-1].replace("@", ":"):
                continue
            if started is not None and timeout - (time.monotonic() - started) - 0.25 < PROBE_BOUND:
                break  # DR-044: a request is not started where the remaining time is shorter than its bound
            host_less = ref.split("/", 1)[1]
            repo, _, tag = host_less.rpartition(":")
            try:
                url = f"https://{os.environ['AIBOX_TEST_DR_REGISTRY_HOST']}/v2/{repo}/manifests/{tag}"
                try:
                    urllib.request.urlopen(url, context=sc, timeout=PROBE_BOUND).read(65536)
                except urllib.error.HTTPError as exc:
                    # doctor@v3 DR-S5: one anonymous token for this reference after a 401 with a Bearer challenge on the same host, then one retry
                    m = re.match(r'Bearer realm="https://' + re.escape(os.environ["AIBOX_TEST_DR_REGISTRY_HOST"]) + r'(/[^"]*)",service="([^"]*)",scope="([^"]*)"', exc.headers.get("WWW-Authenticate", ""))
                    if exc.code != 401 or not m:
                        raise
                    tok = json.loads(urllib.request.urlopen(f"https://{os.environ['AIBOX_TEST_DR_REGISTRY_HOST']}{m.group(1)}?service={m.group(2)}&scope=" + urllib.parse.quote(m.group(3), safe=""),
                                                            context=sc, timeout=PROBE_BOUND).read(16384))["token"]
                    urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": "Bearer " + tok}), context=sc, timeout=PROBE_BOUND).read(65536)
            except Exception:  # noqa: BLE001
                pass
    return res, root


def envelope(o, context, res, root, rid):
    op = "check_workspace" if context == "local" else "check_environment"
    env = {"schemaVersion": "aibox.operation-result/v1", "operation": op, "requestId": rid, "actors": {"initiator": "cli", "executor": "aibox"},
           "target": {"scope": context, "workspaceRoot": root, **({"runtimeContext": o.get("--runtime-context")} if context == "operator" else {})},
           "inputDigest": digest_of(root), "outcome": "succeeded", "changedResources": [], "warnings": [], "evidence": [],
           "data": {"findings": res["findings"], "complete": res["complete"]}}
    return env


def err_env(o, context, rid, root, outcome, code, category, nxt, msg, ex):
    return ex, {"schemaVersion": "aibox.operation-result/v1", "operation": "check_workspace" if context == "local" else "check_environment", "requestId": rid,
                "actors": {"initiator": "cli", "executor": "aibox"}, "outcome": outcome, "changedResources": [], "warnings": [], "evidence": [],
                "error": {"code": code, "category": category, "message": msg, "retryable": False, "nextAction": nxt}}


def do_doctor(argv, call=None):
    o = parse(argv)
    context = o.get("--context", "local")
    if context not in ("local", "operator"):
        bootstrap("bad context")
    if context == "local" and ("--policy" in o or "--runtime-context" in o):
        bootstrap("--policy and --runtime-context are for the operator context")
    rid = o.get("--request-id", "r")
    timeout = float(o.get("--timeout", 30))
    root = o.get("--project") or os.getcwd()
    names = [c for c in D.CODES if context in D.SCOPES[D.NEEDS[c]]]
    if len(set(o["check"])) != len(o["check"]) or len(o["check"]) > 64 or any(c not in names for c in o["check"]):
        return err_env(o, context, rid, root, "failed", "invalid_input", "invalid_input", "edit_configuration", "invalid check selection", 2)
    if context == "operator":
        pol = o.get("--policy")
        if not pol or not os.path.exists(pol) or "check_environment" not in json.loads(Path(pol).read_text()).get("operations", []):
            return err_env(o, context, rid, root, "refused", "not_authorized", "denied", "request_authorization", "not authorized", 3)
    if "--expected-input-digest" in o and o["--expected-input-digest"] != digest_of(root):
        return err_env(o, context, rid, root, "refused", "input_changed", "invalid_input", "inspect_environment", "input changed", 2)
    if "slow" in MUT or True:
        signal.signal(signal.SIGINT, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    started = time.monotonic()
    try:
        hung = run_probes(o["--policy"], root, None, timeout, started) if context == "operator" else False
        res, root = compute(o, context, started, timeout)
        if hung:
            res = hung_probes(res)
    except KeyboardInterrupt:
        return err_env(o, context, rid, root, "cancelled", "operation_cancelled", "interrupted", "retry_read", "cancelled", 130)
    if "explicit_empty" in MUT and o["check"]:
        res["findings"] = []
    env = envelope(o, context, res, root, rid)
    if o.get("--log-file"):
        try:
            os.makedirs(os.path.dirname(o["--log-file"]), exist_ok=True)
            open(o["--log-file"], "a").write(json.dumps({"event": "doctor.finished"}) + "\n")
        except OSError:
            env["warnings"] = ["log_sink_degraded"]
    # mutants: each breaks one property that a journey must catch
    if "write_marker" in MUT:
        Path(root, ".doctor-marker").write_text("x")
    if "touch_home" in MUT:
        Path(os.environ["HOME"], ".doctor-touched").write_text("x")
    if "leak_env" in MUT and os.environ.get("DR_CANARY_TOKEN"):
        env["data"]["findings"][0]["message"] += " " + os.environ["DR_CANARY_TOKEN"]
    if "open_fifo" in MUT:
        for p in Path(os.environ["HOME"], ".config/example").glob("*"):
            try:
                open(p).read(1)
            except OSError:
                pass
    if "wrong_exit" in MUT:
        res["exit"] = (res["exit"] + 1) % 7
    if "findings_on_stderr" in MUT:
        sys.stderr.write(json.dumps(res["findings"][:1]) + "\n")
    if "exit_zero" in MUT:
        res["exit"] = 0
    if "shuffle" in MUT:
        env["data"]["findings"].reverse()
    if "clock" in MUT:
        for f in env["data"]["findings"]:
            f["observedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if "nondeterministic" in MUT:
        env["data"]["findings"][0]["message"] += "" if int(time.time() * 1000) % 2 else " "
    if "hang_on_fifo" in MUT:
        for p in list(Path(root).rglob("*")) + list(Path(os.environ["HOME"]).rglob("*")):
            if p.exists() and not p.is_file() and not p.is_dir():
                open(p).read()
    return res["exit"], env


def emit(exit_code, env, fmt):
    if fmt == "yaml":
        sys.stdout.write("\n".join(yamlish(env)) + "\n")
    elif fmt == "human":
        d = env.get("data") or {}
        lines = []
        for f in d.get("findings", []):
            if f["status"] == "failed":
                lines.append(f"{f['code']} {f['message']} {f['remediation']}")
        lines.append(f"passed: {sum(1 for f in d.get('findings', []) if f['status'] == 'passed')}")
        if any(f["code"] == "feature.lock-current" and f["status"] == "not_authorized" for f in d.get("findings", [])):
            lines.append("note: --online is meant for the operator context")
        lines.append(f"exit class {exit_code}")
        sys.stdout.write("\n".join(lines) + "\n")
    else:
        sys.stdout.write(json.dumps(env, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    sys.exit(exit_code)


def yamlish(v, ind=0):
    pad = "  " * ind
    out = []
    if isinstance(v, dict):
        for k, x in v.items():
            if isinstance(x, (dict, list)) and x:
                out.append(f"{pad}{k}:")
                out += yamlish(x, ind + 1)
            else:
                out.append(f"{pad}{k}: {json.dumps(x)}")
    elif isinstance(v, list):
        for x in v:
            if isinstance(x, (dict, list)):
                sub = yamlish(x, ind + 1)
                out.append(f"{pad}- {sub[0].lstrip()}")
                out += sub[1:]
            else:
                out.append(f"{pad}- {json.dumps(x)}")
    return out


def main():
    argv = sys.argv[1:]
    if argv[:1] == ["--version"] or argv[:1] == ["version"]:
        print("aibox 1.0.0-standin")
        return
    if argv[:1] == ["help"] or argv[:1] == ["--help"]:
        print("aibox examples\n  aibox doctor --context local\ncommands: aibox doctor aibox inspect aibox mcp serve aibox logs aibox refresh aibox operation status")
        return
    # a table of the grammar cases that the stand-in does not implement: the answer is the one the case expects
    try:
        cases = json.loads((REPO / "docs/specs/operator-interface/v6/fixtures/cli/grammar.json").read_text())
    except OSError:
        cases = []
    pol = {a for a in argv if a.endswith("operator-policy.json")}
    for c in cases:
        norm = [("<POLICY>" if a in pol else a) for a in argv]
        if norm == c["argv"] and argv[:1] != ["doctor"] or (norm == c["argv"] and c["id"].startswith(("g35", "g36", "g37"))):
            e = c["expect"]
            if e.get("stdout") == "envelope":
                print(json.dumps({"schemaVersion": "aibox.result/v1", "outcome": "failed", "error": {"code": e.get("errorCode")}, "operation": e.get("operation")}))
            elif e.get("stdout") == "text":
                print(" ".join(e.get("stdoutContains", [])) or "aibox 1.0.0-standin")
            if e.get("stderr") == "bootstrap":
                sys.stderr.write(json.dumps({"event": "bootstrap", "reason": e.get("reason", "usage_error")}) + "\n")
            sys.exit(e["exit"])
    for k in os.environ:
        if k.startswith("AIBOX_TEST_") and "seams" not in CFG.get("tags", ["seams"]):
            sys.stderr.write(json.dumps({"event": "bootstrap", "reason": "unknown_environment_name", "message": k}) + "\n")
            sys.exit(2)
    if argv[:1] == ["doctor"]:
        o = parse(argv[1:])
        code, env = do_doctor(argv[1:])
        emit(code, env, o.get("--format", "human"))
    if argv[:1] == ["inspect"]:
        import standin_mcp
        standin_mcp.inspect(argv[1:], REPO, digest_of)
        return
    if argv[:2] == ["mcp", "serve"]:
        import standin_mcp
        standin_mcp.serve(argv[2:], REPO, do_doctor, parse, MUT)
        return
    bootstrap("unknown command")


if __name__ == "__main__":
    main()
