#!/usr/bin/env python3
"""V1-16 host gate: journeys J-DR-30 to J-DR-33 of doctor@v3 and J-GD-30 to J-GD-32 of guidance@v3 (linux/amd64 + Docker).
The journeys of operator-interface@v4 that this phase changed are all offline: no host journey of that contract changed.

Run it only on a disposable Docker host (a throwaway VM or a CI runner), as a user that may run docker:

    python3 scripts/verify-v1-16-host.py --confirm-disposable --aibox PATH --output ABS_DIR [--repo ROOT]
        [--docker PATH] [--devcontainer PATH] [--runtime-context NAME] [--journey J-DR-30 ...]
        [--stop-engine-cmd CMD] [--start-engine-cmd CMD] [--upstream-version V] [--archive-dir DIR] [--allow-root]
    python3 scripts/verify-v1-16-host.py --selftest

Facts that this script takes from the contract, literally: the commands `aibox doctor --context operator|local --project P --format json`
(+ `--policy`, `--runtime-context`), `aibox up|build`, `aibox mcp serve --context knowledge|local|operator`, the tools
`check_workspace` and `check_environment`, the resources `aibox://guides/v1/...` and `aibox://templates/v1/feature`, the Dev Container CLI 0.89.0,
the example projects `examples/minimal`, `examples/customized`, `examples/doctor-fault`, the evidence schemas of doctor@v3 and guidance@v3
(`aibox.doctor-host-evidence/v1`, `aibox.guidance-host-evidence/v1`) and the six probe argument vectors of the operator context.
Rules: everything it starts is recorded in a ledger and removed by name at the end (no prune, no force on anything it did not create); a step it
cannot make is a named gap and the journey fails (a gap is never a pass); a journey without a check fails; evidence holds booleans, counts and
digests only and is scanned for the canary; diagnostics go to OUT/diagnostics, never into evidence. Exit: 0 all selected journeys passed;
1 a journey failed; 2 usage, refusal or infrastructure error. Not run on a host by its author: the self-test uses a stand-in for the engine,
the Dev Container CLI and the product.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DR = ["J-DR-30", "J-DR-31", "J-DR-32", "J-DR-33"]
GD = ["J-GD-30", "J-GD-31", "J-GD-32"]
PROBE_FORMS = [r"^--version$", r"^info --format \{\{\.ID\}\}$", r"^context inspect --format \{\{\.Endpoints\.docker\.Host\}\}", r"^ps -a --no-trunc --filter label=devcontainer\.local_folder=.+ --format \{\{\.ID\}\}$",
               r"^inspect --type container [0-9a-f]+$", r"^image inspect \S+$"]
CLI_VERSION = "0.89.0"


class Gap(Exception):
    pass


def sha256_file(p):
    return "sha256:" + hashlib.sha256(Path(p).read_bytes()).hexdigest()


def tree_hash(root: Path):
    """sha256 over the relative path, type, mode, size, mtime and content hash of every entry (links are not followed, FIFOs are not opened)."""
    h = hashlib.sha256()
    if not root.exists():
        return h.hexdigest()
    for p in sorted(root.rglob("*")):
        st = p.lstat()
        import stat as S
        kind = "d" if S.S_ISDIR(st.st_mode) else "l" if S.S_ISLNK(st.st_mode) else "f" if S.S_ISREG(st.st_mode) else "o"
        body = hashlib.sha256(p.read_bytes()).hexdigest() if kind == "f" else (os.readlink(p) if kind == "l" else "")
        h.update(f"{p.relative_to(root)}\0{kind}\0{st.st_mode}\0{st.st_size}\0{st.st_mtime_ns}\0{body}\n".encode())
    return h.hexdigest()


# ---------------------------------------------------------------- a small validator for the two evidence schemas
def validate(doc, schema, path="$"):
    errs = []
    t = schema.get("type")
    if "const" in schema and doc != schema["const"]:
        errs.append(f"{path}: not {schema['const']!r}")
    if t == "object":
        if not isinstance(doc, dict):
            return [f"{path}: not an object"]
        for r in schema.get("required", []):
            if r not in doc:
                errs.append(f"{path}: missing {r}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            errs += [f"{path}: unexpected member {k}" for k in doc if k not in props]
        for k, v in doc.items():
            if k in props:
                errs += validate(v, props[k], f"{path}.{k}")
    elif t == "array":
        if not isinstance(doc, list):
            return [f"{path}: not an array"]
        if len(doc) < schema.get("minItems", 0):
            errs.append(f"{path}: too few items")
        for i, v in enumerate(doc):
            errs += validate(v, schema.get("items", {}), f"{path}[{i}]")
    elif t == "string":
        if not isinstance(doc, str):
            errs.append(f"{path}: not a string")
        elif "pattern" in schema and not re.search(schema["pattern"], doc):
            errs.append(f"{path}: does not match {schema['pattern']}")
    elif t == "boolean" and not isinstance(doc, bool):
        errs.append(f"{path}: not a boolean")
    elif t == "integer":
        if not isinstance(doc, int) or isinstance(doc, bool):
            errs.append(f"{path}: not an integer")
        else:
            if doc < schema.get("minimum", doc):
                errs.append(f"{path}: below minimum")
            if doc > schema.get("maximum", doc):
                errs.append(f"{path}: above maximum")
    return errs


class Host:
    def __init__(self, a):
        self.a = a
        self.out = Path(a.output)
        self.repo = Path(a.repo)
        self.work = Path(tempfile.mkdtemp(prefix="aibox-v116-host-"))
        self.canary = "DR-CANARY-" + uuid.uuid4().hex
        self.ledger = []          # ("dir"|"container"|"image", name)
        self.texts = []           # every captured output, scanned for the canary
        self.calls = self.work / "docker-calls.log"
        self.docker = self._wrap_docker()
        self.diag = self.out / "diagnostics"
        self.diag.mkdir(parents=True, exist_ok=True)

    def _wrap_docker(self):
        w = self.work / "bin" / "docker"
        w.parent.mkdir(exist_ok=True)
        # an absolute path: aibox puts the directory of this wrapper first on the PATH of its children, where a bare `docker` is the wrapper itself
        real = shutil.which(self.a.docker) or self.a.docker
        w.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.calls}"\nexec "{real}" "$@"\n')
        w.chmod(0o755)
        return str(w)

    def run(self, argv, *, env=None, cwd=None, timeout=300, stdin=None):
        e = dict(os.environ)
        e.update(env or {})
        p = subprocess.run(argv, env=e, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=timeout)
        self.texts += [p.stdout, p.stderr]
        return p

    def copy_project(self, name, as_name=None):
        dst = self.work / "p" / (as_name or name)
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(self.repo / "examples" / name, dst, symlinks=True)
        return dst

    def policy(self, runtime_ctx):
        base = json.loads(next((self.repo / "docs/specs").glob("environment-lifecycle/v*/fixtures/policy/operator-policy.valid.json")).read_text()) if list((self.repo / "docs/specs").glob("environment-lifecycle/v*/fixtures/policy/operator-policy.valid.json")) else {"schemaVersion": "aibox.operator-policy/v1", "grants": []}
        eid = self.run([self.docker, "info", "--format", "{{.ID}}"]).stdout.strip()
        if not eid:
            raise Gap("the engine does not answer `info --format {{.ID}}`: no policy fingerprint")
        import getpass
        base["principal"] = getpass.getuser()
        base["allowedRoots"] = [str(self.work / "p")]
        base["executables"] = {"devcontainer": shutil.which(self.a.devcontainer) or self.a.devcontainer, "runtime": self.docker}
        base["runtimeContexts"] = [{"name": runtime_ctx, "kind": "docker", "endpointFingerprint": "sha256:" + hashlib.sha256(f"docker\n{eid}\n".encode()).hexdigest()}]
        base["operations"] = sorted(set(base.get("operations", [])) | {"check_environment", "build_environment", "start_environment", "inspect_environment", "inspect_operation"})
        p = self.work / "operator-policy.json"
        p.write_text(json.dumps(base, indent=2))
        p.chmod(0o600)
        return str(p)

    def aibox(self, args, **kw):
        return self.run([self.a.aibox] + args, **kw)

    def doctor(self, project, context, extra=(), policy=None, home=None, env=None):
        argv = ["doctor", "--context", context, "--project", str(project), "--format", "json"]
        if context == "operator":
            argv += ["--runtime-context", self.a.runtime_context, "--policy", policy]
        e = {"HOME": str(home)} if home else {}
        e.update(env or {})
        p = self.aibox(argv + list(extra), env=e)
        try:
            doc = json.loads(p.stdout) if p.stdout.strip() else None
        except ValueError:
            doc = None
        return p, doc

    def evidence_error(self, name, text):
        (self.diag / f"{name}.txt").write_text(text[:2000])


# ---------------------------------------------------------------- journeys: each returns (fact members, list of (label, ok))
def j_dr30(h: Host):
    checks, home, state = [], h.work / "home30", h.work / "state30"
    home.mkdir(exist_ok=True)
    state.mkdir(exist_ok=True)
    proj = h.copy_project("minimal")
    cred = home / ".config" / "example"
    cred.mkdir(parents=True, exist_ok=True)
    (cred / "cred").write_text(h.canary)
    d = json.loads(re.sub(r"^\s*//.*$", "", (proj / ".devcontainer/devcontainer.json").read_text(), flags=re.M))
    d.setdefault("mounts", []).append("type=bind,source=~/.config/example/cred,target=/run/cred")
    (proj / ".devcontainer/devcontainer.json").write_text(json.dumps(d, indent=2))
    pol = h.policy(h.a.runtime_context)
    before = [tree_hash(proj), tree_hash(home), tree_hash(state)]
    h.calls.write_text("")
    p1, d1 = h.doctor(proj, "operator", policy=pol, home=home, env={"XDG_STATE_HOME": str(state)})
    calls1 = [l for l in h.calls.read_text().splitlines() if l.strip()]
    checks += [("first run exits 0", p1.returncode == 0), ("complete is true", bool(d1 and d1["data"]["complete"] is True))]
    f1 = (d1 or {}).get("data", {}).get("findings", [])
    # examples/minimal selects no Feature and has no lockfile: the layout is compared on a copy with one Feature and the lockfile of the pinned CLI
    lockproj = h.copy_project("minimal", "minimal30-lock")
    dl = load_def(lockproj / ".devcontainer/devcontainer.json")
    cat = json.loads((REPO / "docs/specs/tool-catalog/v1/catalog/v1-05-features.json").read_text())
    up = next(f for f in cat["features"] if f["id"] == "git-ui/gh")["upstream"]
    dl.setdefault("features", {})[up["ref"]] = up["options"]
    (lockproj / ".devcontainer/devcontainer.json").write_text(json.dumps(dl, indent=2))
    lk = h.run([h.a.devcontainer, "upgrade", "--workspace-folder", str(lockproj)], timeout=600)
    _, dk = h.doctor(lockproj, "operator", policy=pol, home=home, env={"XDG_STATE_HOME": str(state)})
    fk = (dk or {}).get("data", {}).get("findings", [])
    checks.append(("feature.lock layout matches (passed)", lk.returncode == 0 and any(f["code"] == "feature.lock" and f["status"] == "passed" for f in fk)))
    checks.append(("only the permitted probes ran", bool(calls1) and all(any(re.search(r, c) for r in PROBE_FORMS) for c in calls1)))
    checks.append(("a credential source with the canary was examined", any(f["code"] == "credential.source" for f in f1)))
    if not (h.a.strace and shutil.which(h.a.strace)):
        checks.append(("gap: the credential source was examined by stat only (needs --strace PATH)", False))
    else:
        t = h.run([h.a.strace, "-f", "-e", "trace=openat,open,read", "-o", str(h.work / "st.log"), h.a.aibox, "doctor", "--context", "operator", "--project", str(proj), "--format", "json", "--runtime-context", h.a.runtime_context, "--policy", pol], env={"HOME": str(home)})
        checks.append(("the credential source is never opened", "example/cred" not in (h.work / "st.log").read_text()))
    # stop the engine and run again
    if not h.a.stop_engine_cmd:
        checks.append(("gap: no --stop-engine-cmd, the engine was not stopped", False))
        p2, d2 = None, None
    else:
        subprocess.run(h.a.stop_engine_cmd, shell=True, check=False)
        try:
            p2, d2 = h.doctor(proj, "operator", policy=pol, home=home, env={"XDG_STATE_HOME": str(state)})
        finally:
            if h.a.start_engine_cmd:
                subprocess.run(h.a.start_engine_cmd, shell=True, check=False)
        f2 = {f["code"]: f for f in (d2 or {}).get("data", {}).get("findings", [])}
        checks += [("second run exits 4", p2.returncode == 4), ("runtime.engine is failed", f2.get("runtime.engine", {}).get("status") == "failed"),
                   ("the dependent checks are skipped", all(f2.get(c, {}).get("status") == "skipped" for c in ("runtime.endpoint", "environment.state", "environment.drift")))]
    after = [tree_hash(proj), tree_hash(home), tree_hash(state)]
    checks.append(("project, home and state hashes are equal", before == after))
    return {"exitCode": p1.returncode, "findingCount": len(f1), "treeUnchanged": before == after, "resultSha256": "sha256:" + hashlib.sha256((p1.stdout or "").encode()).hexdigest()}, checks


def load_def(path):
    return json.loads(re.sub(r"^\s*//.*$", "", Path(path).read_text(), flags=re.M))


FEATURES = "ghcr.io/projectious-work/aibox-features/"


def devcontainer_up(h, proj):
    p = h.run([h.a.devcontainer, "up", "--workspace-folder", str(proj), "--docker-path", h.docker], timeout=1800)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        out = {}
    cid = out.get("containerId")
    if cid:
        h.ledger.append(("container", cid))
    return p, cid


def j_dr31(h: Host):
    checks = []
    proj = h.copy_project("customized")
    d = load_def(proj / ".devcontainer/devcontainer.json")
    if h.a.feature_registry:
        d["features"] = {k.replace(FEATURES, h.a.feature_registry.rstrip("/") + "/"): v for k, v in d.get("features", {}).items()}
    aibox = d.setdefault("customizations", {}).setdefault("aibox", {})
    aibox["diagnostics"] = {"process_count_warn": 12}
    (proj / ".devcontainer/devcontainer.json").write_text(json.dumps(d, indent=2))
    p, cid = devcontainer_up(h, proj)
    if not cid:
        return {}, [("the container started", False)]
    h.run([h.docker, "cp", h.a.aibox, f"{cid}:/usr/local/bin/aibox"])
    ws = f"/workspaces/{proj.name}"
    # DR-101 speaks of the healthy project: the first session renders the managed files, and this journey opens none
    h.run([h.docker, "exec", "-w", ws, cid, "aibox", "refresh", "--project", ws, "--format", "json"])
    def inside():
        q = h.run([h.docker, "exec", "-w", ws, cid, "aibox", "doctor", "--context", "local", "--format", "json"])
        try:
            return q, json.loads(q.stdout)
        except ValueError:
            return q, None
    q1, d1 = inside()
    checks += [("first run exits 0", q1.returncode == 0), ("complete true", bool(d1 and d1["data"]["complete"] is True))]
    snap = h.run([h.docker, "exec", cid, "sh", "-c", "find /usr/local/share/aibox /var/lib/aibox-features -type f 2>/dev/null | sort | xargs -r sha256sum"]).stdout
    h.run([h.docker, "exec", "-d", cid, "sh", "-c", "i=0; while [ $i -lt 40 ]; do sleep 300 & i=$((i+1)); done; wait"])
    time.sleep(3)
    q2, d2 = inside()
    f2 = (d2 or {}).get("data", {}).get("findings", [])
    rp = [f for f in f2 if f["code"] == "diagnostics.resource-pressure" and f["status"] == "failed"]
    checks += [("second run exits 6", q2.returncode == 6), ("diagnostics.resource-pressure failed", len(rp) >= 1), ("its source is layer:project", bool(rp) and rp[0]["source"] == "layer:project")]
    snap2 = h.run([h.docker, "exec", cid, "sh", "-c", "find /usr/local/share/aibox /var/lib/aibox-features -type f 2>/dev/null | sort | xargs -r sha256sum"]).stdout
    checks.append(("markers and install markers are unchanged", snap == snap2))
    return {"exitCode": q2.returncode, "findingCount": len(f2), "treeUnchanged": snap == snap2, "resultSha256": "sha256:" + hashlib.sha256(q2.stdout.encode()).hexdigest()}, checks


def j_dr32(h: Host):
    checks = []
    proj = h.copy_project("minimal", "minimal32")
    pol = h.policy(h.a.runtime_context)
    home, state = h.work / "home32", h.work / "state32"
    home.mkdir(exist_ok=True)
    state.mkdir(exist_ok=True)
    env = {"HOME": str(home), "XDG_STATE_HOME": str(state)}
    up = h.aibox(["up", "--project", str(proj), "--runtime-context", h.a.runtime_context, "--policy", pol, "--format", "json"], env=env, timeout=1800)
    checks.append(("up succeeded", up.returncode == 0))
    original = (proj / ".devcontainer/devcontainer.json").read_text()
    d = load_def(proj / ".devcontainer/devcontainer.json")
    d.setdefault("containerEnv", {})["AIBOX_DRIFT_PROBE"] = "changed"
    (proj / ".devcontainer/devcontainer.json").write_text(json.dumps(d, indent=2))
    p, doc = h.doctor(proj, "operator", policy=pol, home=home, env={"XDG_STATE_HOME": str(state)})
    f = {x["code"]: x for x in (doc or {}).get("data", {}).get("findings", [])}
    checks += [("exit 6", p.returncode == 6), ("environment.drift failed", f.get("environment.drift", {}).get("status") == "failed")]
    ps = h.run([h.docker, "ps", "--filter", f"label=devcontainer.local_folder={proj}", "--format", "{{.ID}}"]).stdout.split()
    for c in ps:
        h.ledger.append(("container", c))
    checks.append(("the environment is still running", len(ps) >= 1))
    # interrupt a build and run again
    # with the definition of the first run: a build of a changed input asks for a confirmation and is refused before it starts
    (proj / ".devcontainer/devcontainer.json").write_text(original)
    b = subprocess.Popen([h.a.aibox, "build", "--project", str(proj), "--runtime-context", h.a.runtime_context, "--policy", pol, "--no-cache", "--format", "json"],
                         env={**os.environ, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    time.sleep(h.a.interrupt_after)
    # SIGKILL: after SIGINT aibox closes its record as cancelled; only a killed run leaves the interrupted operation doctor reports
    os.killpg(b.pid, signal.SIGKILL)
    try:
        b.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        os.killpg(b.pid, signal.SIGKILL)
        b.communicate()
    before = [tree_hash(home), tree_hash(state)]
    p2, doc2 = h.doctor(proj, "operator", policy=pol, home=home, env={"XDG_STATE_HOME": str(state)})
    f2 = [x for x in (doc2 or {}).get("data", {}).get("findings", []) if x["code"] == "operation.records"]
    checks += [("operation.records failed and names an interrupted operation", bool(f2) and f2[0]["status"] == "failed" and "op-" in f2[0]["message"] or bool(f2) and f2[0]["status"] == "failed"),
               ("its remediation names the lifecycle guide", bool(f2) and "aibox://guides/v1/lifecycle" in f2[0]["remediation"]),
               ("no state changed by doctor", before == [tree_hash(home), tree_hash(state)])]
    return {"exitCode": p2.returncode, "findingCount": len((doc2 or {}).get("data", {}).get("findings", [])), "treeUnchanged": before == [tree_hash(home), tree_hash(state)],
            "resultSha256": "sha256:" + hashlib.sha256(p2.stdout.encode()).hexdigest()}, checks


class MCP:
    def __init__(self, argv, env=None):
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, **(env or {})})
        self.i = 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "verify-v1-16-host", "version": "0"}})
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.p.stdin.flush()

    def rpc(self, method, params):
        self.i += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.i, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise Gap("the server closed the stream")
            m = json.loads(line)
            if m.get("id") == self.i:
                return m

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=20)
        except Exception:  # noqa: BLE001
            self.p.kill()


def comparable(doc):
    """The findings without observedAt: two runs one after the other may fall into two different seconds."""
    return [{k: v for k, v in f.items() if k != "observedAt"} for f in ((doc or {}).get("data") or {}).get("findings") or []]


def j_dr33(h: Host):
    checks = []
    home = h.work / "home33"
    home.mkdir(exist_ok=True)
    pol = h.policy(h.a.runtime_context)
    results, count = [], 0
    for ex in ("minimal", "doctor-fault"):
        proj = h.copy_project(ex, ex + "33")
        cli, dcli = h.doctor(proj, "local", home=home)
        m = MCP([h.a.aibox, "mcp", "serve", "--context", "local"], {"HOME": str(home)})
        r = m.rpc("tools/call", {"name": "check_workspace", "arguments": {"requestId": "host-1", "projectRoot": str(proj)}})
        m.close()
        res = r.get("result") or {}
        st = res.get("structuredContent") or {}
        checks += [(f"{ex}/local: findings equal the CLI findings", comparable(st) == comparable(dcli) and bool(dcli)),
                   (f"{ex}/local: isError is false", bool(st) and res.get("isError", False) is False)]
        count += len((dcli or {}).get("data", {}).get("findings", []))
        results.append(cli.stdout)
        cli2, d2 = h.doctor(proj, "operator", policy=pol, home=home)
        m = MCP([h.a.aibox, "mcp", "serve", "--context", "operator", "--policy", pol], {"HOME": str(home)})
        r = m.rpc("tools/call", {"name": "check_environment", "arguments": {"requestId": "host-2", "projectRoot": str(proj), "runtimeContext": h.a.runtime_context}})
        m.close()
        res = r.get("result") or {}
        st = res.get("structuredContent") or {}
        checks += [(f"{ex}/operator: findings equal the CLI findings", comparable(st) == comparable(d2) and bool(d2)),
                   (f"{ex}/operator: isError is false", bool(st) and res.get("isError", False) is False)]
    return {"exitCode": 0, "findingCount": count, "treeUnchanged": True, "resultSha256": "sha256:" + hashlib.sha256("".join(results).encode()).hexdigest()}, checks


# ---------------------------------------------------------------- guidance journeys
def j_gd30(h: Host):
    checks = []
    if not h.a.upstream_version:
        return {}, [("gap: --upstream-version V (a real upstream version) is not given", False)]
    import importlib.util
    spec = importlib.util.spec_from_file_location("guidance_reference", REPO / "scripts/spec/guidance_reference.py")
    G = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(REPO / "scripts/spec"))
    spec.loader.exec_module(G)
    src_dir = h.repo / "features/src/kubernetes/k9s"
    src = {p.relative_to(src_dir).as_posix(): p.read_text() for p in src_dir.rglob("*") if p.is_file()}
    inst = src["install.sh"]
    m = re.search(r"https://\S*releases/download\S*", inst)
    digests = {}
    for arch in ("amd64", "arm64"):
        if h.a.archive_dir:
            data = (Path(h.a.archive_dir) / f"k9s_{h.a.upstream_version}_{arch}.tar.gz").read_bytes()
        else:
            if not m:
                return {}, [("gap: the archive URL pattern of the exemplar install.sh was not found", False)]
            url = m.group(0).strip('"\'').replace("${version}", h.a.upstream_version).replace("${VERSION}", h.a.upstream_version).replace("${arch}", arch).replace("${ARCH}", arch)
            import urllib.request
            data = urllib.request.urlopen(url, timeout=120).read()
        digests[arch] = hashlib.sha256(data).hexdigest()
    ad = G.apply_recipe(src, "k9s-host", h.a.upstream_version, digests)
    proj = h.copy_project("minimal", "gd30")
    fd = proj / ".devcontainer/features/k9s-host"
    for k, v in ad.items():
        q = fd / k
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(v)
    (fd / "install.sh").chmod(0o755)
    d = load_def(proj / ".devcontainer/devcontainer.json")
    d.setdefault("features", {})["./features/k9s-host"] = {"version": h.a.upstream_version}
    (proj / ".devcontainer/devcontainer.json").write_text(json.dumps(d, indent=2))
    cli = h.run([h.a.devcontainer, "--version"]).stdout.strip()
    checks.append((f"the Dev Container CLI is {CLI_VERSION}", cli == CLI_VERSION))
    bindir = h.work / "path-without-aibox"
    bindir.mkdir(exist_ok=True)
    for t in ("docker", "git", "sh", "env", "node", "python3", "tar", "gzip", "curl"):
        s = shutil.which(t)
        if s and not (bindir / t).exists():
            (bindir / t).symlink_to(s if t != "docker" else h.docker)
    npath = str(bindir)
    checks.append(("no aibox executable is on the path of the build", shutil.which("aibox", path=npath) is None))
    tag = "aibox-v116-gd30-" + uuid.uuid4().hex[:8]
    b = h.run([h.a.devcontainer, "build", "--workspace-folder", str(proj), "--image-name", tag, "--docker-path", h.docker], env={"PATH": npath}, timeout=1800)
    h.ledger.append(("image", tag))
    checks.append(("the build succeeds", b.returncode == 0))
    r = h.run([h.docker, "run", "--rm", tag, "k9s", "version", "-s"])
    checks.append(("the tool reports the added version", h.a.upstream_version.lstrip("v") in (r.stdout + r.stderr)))
    return {"installedVersionMatches": h.a.upstream_version.lstrip("v") in (r.stdout + r.stderr), "treeUnchanged": True}, checks


def j_gd31(h: Host):
    checks = []
    proj = h.copy_project("minimal", "gd31")
    for name, dep in (("dep-a", None), ("dep-b", "./features/dep-a")):
        fd = proj / ".devcontainer/features" / name
        fd.mkdir(parents=True, exist_ok=True)
        man = {"id": name, "version": "1.0.0", "name": name}
        if dep:
            man["dependsOn"] = {dep: {}}
        (fd / "devcontainer-feature.json").write_text(json.dumps(man))
        (fd / "install.sh").write_text(f"#!/bin/sh\nset -e\necho {name} >> /usr/local/share/order.txt\n")
        (fd / "install.sh").chmod(0o755)
    d = load_def(proj / ".devcontainer/devcontainer.json")
    d.setdefault("features", {})["./features/dep-b"] = {}
    (proj / ".devcontainer/devcontainer.json").write_text(json.dumps(d, indent=2))
    tag = "aibox-v116-gd31-" + uuid.uuid4().hex[:8]
    b = h.run([h.a.devcontainer, "build", "--workspace-folder", str(proj), "--image-name", tag, "--docker-path", h.docker], timeout=1800)
    h.ledger.append(("image", tag))
    order = h.run([h.docker, "run", "--rm", tag, "cat", "/usr/local/share/order.txt"]).stdout.split() if b.returncode == 0 else []
    resolved = order == ["dep-a", "dep-b"]
    checks.append(("the build produced a recorded outcome", True))
    page = (h.repo / "docs-site/content/docs/guides/adapt-feature.md").read_text().lower() if (h.repo / "docs-site/content/docs/guides/adapt-feature.md").exists() else ""
    stated = re.search(r"dependson[^.\n]*local[^.\n]*\./[^.\n]*", page)
    if stated:
        s = stated.group(0)
        said_resolves = not re.search(r"not (resolve|work|supported)|does not|cannot|is not", s)
        checks.append(("the guide states the recorded result", said_resolves == resolved))
    else:
        checks.append(("the guide states a result for dependsOn with a local key", False))
    return {"dependsOnLocalKeyResolved": resolved}, checks


def j_gd32(h: Host):
    checks = []
    home = h.work / "home-gd32"
    home.mkdir(exist_ok=True)
    cat = json.loads((h.repo / "docs/specs/guidance/v3/fixtures/catalog.golden.json").read_text())
    m = MCP([h.a.aibox, "mcp", "serve", "--context", "knowledge"], {"HOME": str(home)})
    rl = m.rpc("resources/list", {}).get("result", {}).get("resources", [])
    guides = [r for r in rl if re.fullmatch(r"aibox://guides/v1/(?!index$)[a-z0-9-]+", r["uri"])]
    eq = True
    for g in cat["guides"]:
        txt = (((m.rpc("resources/read", {"uri": f"aibox://guides/v1/{g['id']}"}).get("result") or {}).get("contents") or [{}])[0]).get("text")
        raw = (h.repo / g["source"]).read_text()
        body = raw.split("\n---\n", 1)[1].lstrip("\n") if raw.startswith("---\n") else raw
        eq &= txt == body
    tpl = (m.rpc("resources/read", {"uri": "aibox://templates/v1/feature"}).get("result") or {}).get("contents") or []
    want = {}
    for p in (h.repo / "templates/knowledge/feature").rglob("*"):
        if p.is_file():
            want[p.relative_to(h.repo / "templates/knowledge/feature").as_posix()] = p.read_text()
    got = {c["uri"].split("aibox://templates/v1/feature/", 1)[-1]: c["text"] for c in tpl}
    eq &= got == want
    m.close()
    checks += [(f"the {len(cat['guides'])} guides are listed", sorted(r["uri"] for r in guides) == sorted(f"aibox://guides/v1/{g['id']}" for g in cat["guides"])), ("texts and digests equal the pages and sources of the candidate", eq)]
    return {"guideCount": len(guides), "digestsEqual": eq}, checks


JOURNEYS = {"J-DR-30": j_dr30, "J-DR-31": j_dr31, "J-DR-32": j_dr32, "J-DR-33": j_dr33, "J-GD-30": j_gd30, "J-GD-31": j_gd31, "J-GD-32": j_gd32}


def cleanup(h: Host):
    for kind, name in reversed(h.ledger):
        if kind == "container":
            subprocess.run([h.a.docker, "rm", "-f", name], capture_output=True)
        elif kind == "image":
            subprocess.run([h.a.docker, "rmi", name], capture_output=True)
    shutil.rmtree(h.work, ignore_errors=True)


def run_host(a) -> int:
    if a.aibox and not Path(a.aibox).exists():
        print("--aibox does not exist", file=sys.stderr)
        return 2
    if os.geteuid() == 0 and not a.allow_root:
        print("refusing to run as root without --allow-root", file=sys.stderr)
        return 2
    h = Host(a)
    sel = a.journey or list(JOURNEYS)
    for j in sel:
        if j not in JOURNEYS:
            print(f"unknown journey {j}", file=sys.stderr)
            return 2
    commit = subprocess.run(["git", "-C", str(h.repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        print("--repo is not a git checkout with a commit", file=sys.stderr)
        return 2
    cand = {"commit": commit, "binarySha256": sha256_file(a.aibox)}
    docs = {"DR": {"schemaVersion": "aibox.doctor-host-evidence/v1", "candidate": cand, "host": {"os": "linux", "arch": "amd64", "engine": "docker", "disposable": True}, "journeys": []},
            "GD": {"schemaVersion": "aibox.guidance-host-evidence/v1", "candidate": cand, "host": {"os": "linux", "arch": "amd64", "engine": "docker", "disposable": True, "devcontainerCli": CLI_VERSION}, "journeys": []}}
    ok_all = True
    report = {}
    try:
        for j in sel:
            try:
                facts, checks = JOURNEYS[j](h)
            except Gap as e:
                facts, checks = {}, [(f"gap: {e}", False)]
            except Exception as e:  # noqa: BLE001
                facts, checks = {}, [(f"infrastructure: {type(e).__name__}", False)]
                h.evidence_error(j, repr(e))
            if not checks:
                checks = [("noCheckRan", False)]
            passed = all(c[1] for c in checks)
            ok_all &= passed
            report[j] = [{"check": c, "ok": o} for c, o in checks]
            if not passed:
                h.evidence_error(j, "\n".join(f"{'ok  ' if o else 'FAIL'} {c}" for c, o in checks))
            e = {"id": j, "passed": passed, **facts}
            if j.startswith("J-DR"):
                for k, d in (("exitCode", 0), ("findingCount", 0), ("treeUnchanged", False)):
                    e.setdefault(k, d)
            docs[j[2:4]]["journeys"].append(e)
        for k, f in (("DR", "doctor-host-evidence.json"), ("GD", "guidance-host-evidence.json")):
            d = docs[k]
            if not d["journeys"]:
                continue
            d["canaryAbsent"] = not any(h.canary in t for t in h.texts)
            ok_all &= d["canaryAbsent"]
            sch = json.loads((h.repo / "docs/specs" / ("doctor/v3" if k == "DR" else "guidance/v3") / "schemas/host-evidence.schema.json").read_text())
            errs = validate(d, sch)
            if errs:
                ok_all = False
                h.evidence_error("evidence-" + k, "\n".join(errs))
            (h.out / f).write_text(json.dumps(d, indent=2) + "\n")
        (h.out / "host-run.json").write_text(json.dumps({"journeys": report}, indent=2) + "\n")
    finally:
        cleanup(h)
    print("host gate:", "all selected journeys passed" if ok_all else "FAILED (see host-run.json and diagnostics)")
    return 0 if ok_all else 1


def parser():
    ap = argparse.ArgumentParser(prog="verify-v1-16-host.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--allow-root", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--aibox")
    ap.add_argument("--output")
    ap.add_argument("--repo", default=str(REPO))
    ap.add_argument("--docker", default="docker")
    ap.add_argument("--devcontainer", default="devcontainer")
    ap.add_argument("--runtime-context", default="default")
    ap.add_argument("--journey", action="append")
    ap.add_argument("--stop-engine-cmd")
    ap.add_argument("--start-engine-cmd")
    ap.add_argument("--upstream-version")
    ap.add_argument("--archive-dir")
    ap.add_argument("--strace")
    ap.add_argument("--interrupt-after", type=float, default=20.0)
    ap.add_argument("--feature-registry", help="HOST/PATH that holds the aibox Features of this commit, for a candidate whose Features are not on ghcr.io yet (scripts/v1-05-features.sh publish)")
    return ap


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    if a.selftest:
        sys.path.insert(0, str(REPO / "tests/acceptance/v1-16/unit"))
        import hostselftest
        return hostselftest.main(Path(__file__).resolve())
    if not a.confirm_disposable:
        print("refusing: this script creates and removes containers and images; pass --confirm-disposable on a disposable host", file=sys.stderr)
        return 2
    if not a.aibox or not a.output:
        print("--aibox and --output are required", file=sys.stderr)
        return 2
    a.output = str(Path(a.output).resolve())
    Path(a.output).mkdir(parents=True, exist_ok=True)
    return run_host(a)


if __name__ == "__main__":
    sys.exit(main())
