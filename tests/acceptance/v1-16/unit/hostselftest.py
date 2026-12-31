"""Self-test of scripts/verify-v1-16-host.py: a stand-in for the engine, the Dev Container CLI and the product (all under one state
directory) must pass every journey; a variant with one defect must fail the journey that belongs to it. It claims nothing about a
real product or engine, and it was not run on a Docker host."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "scripts/spec"))

DOCKER = r'''#!/usr/bin/env python3
import json, os, sys, subprocess
F = os.environ["FAKE_STATE"]; B = os.environ.get("FAKE_BREAK", "")
a = sys.argv[1:]
def has(n): return os.path.exists(os.path.join(F, n))
def containers(): return sorted(os.listdir(os.path.join(F, "containers"))) if os.path.isdir(os.path.join(F, "containers")) else []
if a[:1] != ["--version"] and has("down") and a[:1] != ["rm"]:
    sys.stderr.write("Cannot connect to the Docker daemon\n"); sys.exit(1)
if a[:1] == ["--version"]: print("Docker version 27.0.0")
elif a[:2] == ["info", "--format"]: print("FAKEENGINE")
elif a[:2] == ["context", "inspect"]: print("unix:///var/run/fake.sock")
elif a[:1] == ["ps"]:
    folder = [x.split("=", 2)[2] for x in a if x.startswith("label=devcontainer.local_folder=")]
    for c in containers():
        rec = json.load(open(os.path.join(F, "containers", c)))
        if not folder or rec["folder"] == folder[0] or any(x.startswith("label=devcontainer.local_folder=") and rec["folder"] == x.split("=", 2)[2] for x in a): print(c)
elif a[:3] == ["inspect", "--type", "container"]: print(json.dumps([{"Id": a[3], "State": {"Running": True}, "Config": {"Labels": {}}}]))
elif a[:2] == ["image", "inspect"]: print(json.dumps([{"Id": "sha256:" + "a" * 64}]))
elif a[:1] == ["cp"]: open(os.path.join(F, "copied"), "w").write("1")
elif a[:1] == ["exec"]:
    rest = [x for x in a[1:] if x != "-d"]
    if "-d" in a[1:]: open(os.path.join(F, "load"), "w").write("1"); sys.exit(0)
    if "aibox" in rest:
        i = rest.index("aibox"); env = dict(os.environ, FAKE_IN_CONTAINER="1")
        sys.exit(subprocess.run([os.path.join(F, "bin", "aibox")] + rest[i + 1:], env=env).returncode)
    if "find" in " ".join(rest):
        print("deadbeef  /usr/local/share/aibox/k9s/feature.json")
        if has("mut_container"): print("cafe  /var/lib/aibox-features/x")
elif a[:1] == ["run"]:
    tag = [x for x in a if x.startswith("aibox-v116-")][0]; img = os.path.join(F, "images", tag)
    if "cat" in a: sys.stdout.write(open(img + ".order").read() if os.path.exists(img + ".order") else "")
    else: print("Version: v" + (open(img + ".ver").read() if os.path.exists(img + ".ver") else "0"))
elif a[:1] == ["rm"]:
    for x in a[1:]:
        if not x.startswith("-"): os.path.exists(os.path.join(F, "containers", x)) and os.unlink(os.path.join(F, "containers", x))
elif a[:1] == ["rmi"]: pass
else: sys.stderr.write("fake docker: unexpected " + " ".join(a) + "\n"); sys.exit(125)
'''

DEVC = r'''#!/usr/bin/env python3
import json, os, re, sys, hashlib, glob
F = os.environ["FAKE_STATE"]; B = os.environ.get("FAKE_BREAK", "")
a = sys.argv[1:]
def opt(n): return a[a.index(n) + 1] if n in a else None
if a[:1] == ["--version"]: print("0.88.0" if B == "g30_cli" else "0.89.0"); sys.exit(0)
if a[:1] == ["upgrade"]:
    if B != "d30_nolock": open(os.path.join(a[a.index("--workspace-folder") + 1], ".devcontainer/devcontainer-lock.json"), "w").write("{}")
    sys.exit(0)
if a[:1] == ["up"]:
    p = opt("--workspace-folder"); os.makedirs(os.path.join(F, "containers"), exist_ok=True)
    cid = hashlib.sha256(p.encode()).hexdigest()
    json.dump({"folder": p}, open(os.path.join(F, "containers", cid), "w")); print(json.dumps({"outcome": "success", "containerId": cid})); sys.exit(0)
if a[:1] == ["build"]:
    p = opt("--workspace-folder"); tag = opt("--image-name"); os.makedirs(os.path.join(F, "images"), exist_ok=True)
    if B == "g30_buildfail" and os.path.isdir(os.path.join(p, ".devcontainer/features/k9s-host")): sys.stderr.write("build failed\n"); sys.exit(1)
    feats = glob.glob(os.path.join(p, ".devcontainer/features/*"))
    for f in feats:
        if f.endswith("k9s-host"):
            t = open(os.path.join(f, "install.sh")).read()
            dev = open(os.path.join(p, ".devcontainer/devcontainer.json")).read(); want = re.search(r'k9s-host"\s*:\s*\{\s*"version"\s*:\s*"([^"]+)"', dev).group(1)
            if not re.search(r"^\s*" + re.escape(want) + r"/amd64\)", t, re.M): sys.stderr.write("no pin\n"); sys.exit(1)
            open(os.path.join(F, "images", tag + ".ver"), "w").write(("0.1.0" if B == "g30_wrongver" else want))
    if any(f.endswith("dep-b") for f in feats):
        open(os.path.join(F, "images", tag + ".order"), "w").write("dep-a dep-b\n" if not os.path.exists(os.path.join(F, "dep_unresolved")) else "dep-b\n")
    sys.exit(0)
sys.stderr.write("fake devcontainer: unexpected\n"); sys.exit(125)
'''

AIBOX = r'''#!/usr/bin/env python3
import json, os, re, signal, subprocess, sys, time, hashlib, glob
F = os.environ["FAKE_STATE"]; B = os.environ.get("FAKE_BREAK", ""); REPO = os.environ["FAKE_REPO"]
a = sys.argv[1:]
KNOWN = {"doctor": {"--context", "--project", "--format", "--runtime-context", "--policy", "--check", "--online", "--expected-input-digest", "--config", "--request-id"},
         "up": {"--context", "--project", "--runtime-context", "--policy", "--yes", "--format"}, "build": {"--context", "--project", "--runtime-context", "--policy", "--yes", "--format", "--no-cache"},
         "mcp": {"serve", "--context", "--policy"}}
def refuse(m): sys.stderr.write(json.dumps({"event": "bootstrap", "reason": "usage_error", "message": m}) + "\n"); sys.exit(2)
cmd = a[0] if a else ""
if cmd not in KNOWN: refuse("unknown command")
flags = {}; i = 1
while i < len(a):
    x = a[i]
    if x in ("--yes", "--online", "--no-cache", "serve"): flags[x] = True; i += 1; continue
    if x not in KNOWN[cmd]: refuse("unknown option " + x)
    flags[x] = a[i + 1]; i += 2
def has(n): return os.path.exists(os.path.join(F, n))
def fnd(code, status, msg, sev="error", src="project", rem="Read the guide aibox://guides/v1/doctor"):
    return {"code": code, "status": status, "severity": sev, "message": msg, "source": src, "path": ".devcontainer/devcontainer.json", "remediation": rem, "observedAt": "2026-12-13T12:00:00Z"}
def policy_docker():
    p = json.load(open(flags["--policy"])); return p["executables"]["runtime"]
def probe():
    d = policy_docker(); calls = [["--version"], ["info", "--format", "{{.ID}}"], ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]]
    out = []
    for c in calls[1:]:
        r = subprocess.run([d] + c, capture_output=True, text=True); out.append(r.returncode)
        if r.returncode: return False
    subprocess.run([d, "ps", "-a", "--no-trunc", "--filter", "label=devcontainer.local_folder=" + flags["--project"], "--format", "{{.ID}}"], capture_output=True)
    if B == "d30_probe": subprocess.run([d, "rm", "-f", "nothing"], capture_output=True)
    return True
def doctor(ctx, proj):
    fs = []; code = 0
    if ctx == "operator":
        up = probe()
        if not up:
            fs = [fnd("runtime.engine", "failed", "[engine_unreachable] The container engine does not answer.")]
            for c in ("runtime.endpoint", "environment.state", "environment.drift"): fs.append(fnd(c, "passed" if B == "d30_noskip" else "skipped", "[prerequisite_failed] A prerequisite check failed."))
            return (0 if B == "d30_noskip" else 4), fs, False
        fs.append(fnd("runtime.engine", "passed", "[ok] The check found no problem."))
        dev = open(os.path.join(proj, ".devcontainer/devcontainer.json")).read()
        cred = os.path.expanduser("~/.config/example/cred")
        if "example/cred" in dev:
            os.stat(cred); fs.append(fnd("credential.source", "passed", "[ok] The check found no problem." if B != "d30_leak" else open(cred).read()))
        locked = os.path.exists(os.path.join(proj, ".devcontainer/devcontainer-lock.json"))
        fs.append(fnd("feature.lock", "passed" if locked else "skipped", "[ok] The check found no problem." if locked else "[not_applicable] This check does not apply to the project."))
        if "AIBOX_DRIFT_PROBE" in dev and B != "d32_nodrift": fs.append(fnd("environment.drift", "failed", "[input_changed] The environment was built from other inputs.", "warning")); code = 6
        else: fs.append(fnd("environment.drift", "passed", "[ok] The check found no problem."))
        if has("interrupted") and B != "d32_noop":
            fs.append(fnd("operation.records", "failed", "[interrupted] The operation op-1 was interrupted.", "warning", rem="Read the guide aibox://guides/v1/" + ("doctor" if B == "d32_noguide" else "lifecycle"))); code = 6
        else: fs.append(fnd("operation.records", "passed", "[ok] The check found no problem."))
        if B == "d30_write" and os.path.isdir(os.path.join(proj, ".devcontainer")): open(os.path.join(proj, ".devcontainer", "doctor.tmp"), "w").write("x")
        if B == "d32_statechange": open(os.path.expanduser("~/state-touch"), "w").write("x")
        return code, fs, True
    if os.environ.get("FAKE_IN_CONTAINER"):
        if has("load") and B != "d31_nopressure": fs.append(fnd("diagnostics.resource-pressure", "failed", "[process_count] Too many processes.", "warning", "layer:project")); code = 0 if B == "d31_exit" else 6
        else: fs.append(fnd("diagnostics.resource-pressure", "passed", "[ok] The check found no problem."))
        if B == "d31_markerwrite" and has("load"): open(os.path.join(F, "mut_container"), "w").write("1")
        return code, fs, True
    if "doctor-fault" in proj or "doctor-fault" in os.path.basename(proj):
        return 2, [fnd("feature.options", "failed", "[value_outside_enum] The option version has a value outside its enum.")], True
    return 0, [fnd("project.definition", "passed", "[ok] The check found no problem.")], True
def envelope(code, fs, complete):
    return {"schemaVersion": "aibox.result/v1", "outcome": "succeeded", "operation": "check_environment", "data": {"complete": complete, "findings": fs}}
if cmd == "doctor":
    ctx = flags.get("--context", "local")
    if ctx == "operator" and ("--policy" not in flags or "--runtime-context" not in flags): refuse("operator needs --policy and --runtime-context")
    if ctx == "local" and ("--policy" in flags or "--runtime-context" in flags): refuse("local takes no policy")
    code, fs, complete = doctor(ctx, flags["--project"] if "--project" in flags else os.getcwd())
    print(json.dumps(envelope(code, fs, complete))); sys.exit(code)
if cmd == "up":
    r = subprocess.run([policy_docker(), "info", "--format", "{{.ID}}"], capture_output=True)
    os.makedirs(os.path.join(F, "containers"), exist_ok=True); cid = hashlib.sha256(flags["--project"].encode()).hexdigest()
    json.dump({"folder": flags["--project"]}, open(os.path.join(F, "containers", cid), "w")); print(json.dumps({"outcome": "succeeded"})); sys.exit(0)
if cmd == "build":
    def onint(*_):
        os.remove(os.path.join(F, "interrupted")); sys.exit(130)  # an orderly end: the record is cancelled
    open(os.path.join(F, "interrupted"), "w").write("1")  # the record stays open until the run ends
    signal.signal(signal.SIGINT, onint); time.sleep(300); sys.exit(0)
if cmd == "mcp":
    ctx = flags.get("--context")
    cat = json.load(open(os.path.join(REPO, "docs/specs/guidance/v3/fixtures/catalog.golden.json")))
    def body(g):
        t = open(os.path.join(REPO, g["source"])).read(); return t.split("\n---\n", 1)[1].lstrip("\n") if t.startswith("---\n") else t
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m: continue
        meth, p = m["method"], m.get("params", {}); res = {}
        if meth == "initialize": res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}}, "serverInfo": {"name": "aibox", "version": "1.0.0"}}
        elif meth == "resources/list":
            gs = cat["guides"][:-1] if B == "g32_count" else cat["guides"]
            res = {"resources": [{"uri": "aibox://guides/v1/" + g["id"], "name": g["id"]} for g in gs] + [{"uri": "aibox://guides/v1/index", "name": "index"}]}
        elif meth == "resources/read":
            u = p["uri"]
            if u.startswith("aibox://guides/v1/"):
                g = next(x for x in cat["guides"] if x["id"] == u.rsplit("/", 1)[1]); t = body(g)
                res = {"contents": [{"uri": u, "mimeType": "text/markdown", "text": t + ("x" if B == "g32_digest" else "")}]}
            else:
                root = os.path.join(REPO, "templates/knowledge/feature"); cs = []
                for pth in sorted(glob.glob(root + "/**", recursive=True)):
                    if os.path.isfile(pth): cs.append({"uri": u + "/" + os.path.relpath(pth, root), "mimeType": "text/plain", "text": open(pth).read()})
                res = {"contents": cs}
        elif meth == "tools/call":
            pr = p["arguments"]["projectRoot"]
            ctxn = "operator" if p["name"] == "check_environment" else "local"
            if ctxn == "operator":
                flags["--policy"] = flags.get("--policy"); flags["--project"] = pr
            else: flags["--project"] = pr
            code, fs, complete = doctor(ctxn, pr)
            if B == "d33_differs" and fs: fs = fs[:-1]
            e = envelope(code, fs, complete)
            res = {"content": [{"type": "text", "text": json.dumps(e)}], "structuredContent": e, "isError": B == "d33_iserror"}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": res})); sys.stdout.flush()
    sys.exit(0)
'''

STRACE = r"""#!/usr/bin/env python3
import os, subprocess, sys
a = sys.argv[1:]
log = a[a.index("-o") + 1]
i = a.index("-o") + 2
subprocess.run(a[i:], stdout=subprocess.DEVNULL)
open(log, "w").write('openat(AT_FDCWD, "/etc/hosts", O_RDONLY) = 3\n' + ('openat(AT_FDCWD, "/home/x/.config/example/cred", O_RDONLY) = 4\n' if os.environ.get("FAKE_BREAK") == "d30_open" else ""))
"""

# variant -> journey that must fail
VARIANTS = {
    "d30_probe": "J-DR-30", "d30_open": "J-DR-30", "d30_write": "J-DR-30", "d30_noskip": "J-DR-30", "d30_nolock": "J-DR-30",
    "d31_nopressure": "J-DR-31", "d31_exit": "J-DR-31", "d31_markerwrite": "J-DR-31",
    "d32_nodrift": "J-DR-32", "d32_noop": "J-DR-32", "d32_noguide": "J-DR-32", "d32_statechange": "J-DR-32",
    "d33_iserror": "J-DR-33", "d33_differs": "J-DR-33",
    "g30_buildfail": "J-GD-30", "g30_wrongver": "J-GD-30", "g30_cli": "J-GD-30",
    "g31_lies": "J-GD-31",
    "g32_count": "J-GD-32", "g32_digest": "J-GD-32",
}


def setup(work: Path):
    import synth_repo
    import guidance_reference as G
    repo = work / "repo"
    synth_repo.make(REPO, repo)
    ad = repo / "docs-site/content/docs/guides/adapt-feature.md"
    t = ad.read_text(); ad.unlink()
    ad.write_text(t + "\nA local Feature that declares dependsOn with a local ./ key resolves it.\n")
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": os.environ["PATH"], "HOME": str(work)}
    subprocess.run("git init -q . && git add -A . >/dev/null 2>&1 && git commit -qm x", shell=True, cwd=repo, env=env, check=True)
    arch = work / "archives"
    arch.mkdir()
    for a in ("amd64", "arm64"):
        (arch / f"k9s_0.50.0_{a}.tar.gz").write_bytes(G.fixture_archive("0.50.0", a))
    st = work / "state"
    (st / "bin").mkdir(parents=True)
    for n, src in (("docker", DOCKER), ("devcontainer", DEVC), ("aibox", AIBOX), ("strace", STRACE)):
        (st / "bin" / n).write_text(src)
        (st / "bin" / n).chmod(0o755)
    return repo, arch, st


def run_one(host, work, repo, arch, st, variant, journeys, tag):
    state = work / f"state-{tag}"
    shutil.copytree(st, state)
    out = work / f"out-{tag}"
    shutil.rmtree(out, ignore_errors=True)
    env = {**os.environ, "FAKE_STATE": str(state), "FAKE_REPO": str(repo), "FAKE_BREAK": variant, "HOME": str(work / f"h-{tag}")}
    if variant == "g31_lies":
        (state / "dep_unresolved").write_text("1")
    Path(env["HOME"]).mkdir(exist_ok=True)
    cmd = [sys.executable, str(host), "--confirm-disposable", "--allow-root", "--aibox", str(state / "bin/aibox"), "--output", str(out), "--repo", str(repo), "--docker", str(state / "bin/docker"),
           "--devcontainer", str(state / "bin/devcontainer"), "--runtime-context", "fake", "--stop-engine-cmd", f"touch {state}/down", "--start-engine-cmd", f"rm -f {state}/down",
           "--upstream-version", "0.50.0", "--archive-dir", str(arch), "--interrupt-after", "1", "--strace", str(state / "bin/strace")]
    for j in journeys:
        cmd += ["--journey", j]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    rep = json.loads((out / "host-run.json").read_text())["journeys"] if (out / "host-run.json").exists() else {}
    return p, rep, out


def main(host: Path) -> int:
    work = Path(tempfile.mkdtemp(prefix="aibox-v116-hostselftest-"))
    problems = []
    try:
        repo, arch, st = setup(work)
        all_j = ["J-DR-30", "J-DR-31", "J-DR-32", "J-DR-33", "J-GD-30", "J-GD-31", "J-GD-32"]
        # refusals first: unknown option, missing confirmation
        for argv, want in ((["--bogus"], 2), (["--aibox", "x", "--output", str(work / "o")], 2)):
            r = subprocess.run([sys.executable, str(host)] + argv, capture_output=True, text=True)
            if r.returncode != want:
                problems.append(f"{argv}: exit {r.returncode}, want {want}")
        p, rep, out = run_one(host, work, repo, arch, st, "", all_j, "ok")
        for j in all_j:
            bad = [c for c in rep.get(j, []) if not c["ok"]]
            if not rep.get(j) or bad:
                problems.append(f"correct stand-in: {j} does not pass: {bad[:3]}")
        if p.returncode != 0:
            problems.append(f"correct stand-in: exit {p.returncode}: {p.stdout[-200:]}{p.stderr[-300:]}")
        for f in ("doctor-host-evidence.json", "guidance-host-evidence.json"):
            if not (out / f).exists():
                problems.append(f"correct stand-in: {f} not written")
        def one(item):
            v, j = item
            pp, rr, _ = run_one(host, work, repo, arch, st, v, [j], v)
            failed = pp.returncode == 1 and any(not c["ok"] for c in rr.get(j, []))
            return v, j, failed
        with ThreadPoolExecutor(3) as ex:
            res = list(ex.map(one, VARIANTS.items()))
        for v, j, failed in res:
            print(f"  variant {v:18s} {j}: {'fails as required' if failed else 'DID NOT FAIL'}")
            if not failed:
                problems.append(f"variant {v} did not fail {j}")
        # the canary variant fails the run through canaryAbsent
        pp, rr, oo = run_one(host, work, repo, arch, st, "d30_leak", ["J-DR-30"], "leak")
        ev = json.loads((oo / "doctor-host-evidence.json").read_text()) if (oo / "doctor-host-evidence.json").exists() else {}
        if not (pp.returncode == 1 and ev.get("canaryAbsent") is False):
            problems.append("variant d30_leak: canaryAbsent was not false")
        print(f"  variant d30_leak           canaryAbsent false: {'ok' if ev.get('canaryAbsent') is False else 'DID NOT FAIL'}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for q in problems:
        print("selftest FAILED:", q, file=sys.stderr)
    print("host selftest ok" if not problems else f"host selftest: {len(problems)} problem(s)")
    return 1 if problems else 0
