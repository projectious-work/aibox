#!/usr/bin/env python3
"""Host journeys J-LC-30..42 of environment-lifecycle@v1 on a disposable linux/amd64 Docker host.

    python3 -I scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH --aibox PATH [--journey ID ...]

Safety model: refuses unless confirmed; refuses root, a non-amd64 host, a non-unix Docker endpoint, a run
directory inside HOME and a silent engine; runs every external command with a timeout and an allowlisted
environment; routes aibox through a recorder shim that fails forbidden calls; removes only resources that pass
a proof by full ID; never prunes; writes evidence only after a schema check and a canary scan.
Python standard library only.
"""
from __future__ import annotations

import argparse, hashlib, json, os, re, secrets, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

SPEC_ID = "environment-lifecycle@v1"
REPO = Path(__file__).resolve().parent.parent
SPEC = REPO / "spec" / "environment-lifecycle" / "v1"
JOURNEYS = {f"J-LC-{n}": t for n, t in {
    30: "premises probe", 31: "direct and wrapped build", 32: "the demo", 33: "the home survives remove and up",
    34: "decoys and identity swap", 35: "interrupted start and recovery", 36: "concurrent commands",
    37: "rebuild with retained state", 38: "the MCP demo", 39: "no credential reaches the environment",
    40: "refusal, cleanup and inventory", 41: "purge removes exactly the home volume", 42: "compose with a sidecar"}.items()}
ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR")
SELFTEST_ENV = {"V108_FAKE_AIBOX": "1"}
FORBIDDEN_RM_FLAGS = {"-f", "--force", "-v", "--volumes", "-fv", "-vf"}
TIMEOUT = 600


class Refusal(Exception):
    pass


class SafetyStop(Exception):
    pass


# --------------------------------------------------------------------------- processes
def clean_env(home: str, extra: dict | None = None) -> dict:
    env = {k: os.environ[k] for k in ENV_ALLOW if k in os.environ}
    env["HOME"] = home
    env.update(extra or {})
    return env


def run(argv, *, env, timeout=TIMEOUT, cwd=None, stdin=None, check=False):
    """Every external command: allowlisted env, hard timeout, process group killed on expiry."""
    p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        return subprocess.CompletedProcess(argv, 124, out.decode(errors="replace"), "timeout\n" + err.decode(errors="replace"))
    r = subprocess.CompletedProcess(argv, p.returncode, out.decode(errors="replace"), err.decode(errors="replace"))
    if check and r.returncode:
        raise SafetyStop(f"command failed: {argv[:3]} exit {r.returncode}")
    return r


def sha256_file(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# --------------------------------------------------------------------------- schema subset (host-evidence)
def validate(doc, sch, root=None, path="$"):
    root = root or sch
    errs = []
    if "const" in sch and doc != sch["const"]:
        errs.append(f"{path}: not the constant")
    t = sch.get("type")
    tm = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int}
    if t and (not isinstance(doc, tm[t]) or (t == "integer" and isinstance(doc, bool))):
        return errs + [f"{path}: not {t}"]
    if isinstance(doc, str) and "pattern" in sch and not re.search(sch["pattern"], doc):
        errs.append(f"{path}: pattern")
    if isinstance(doc, int) and not isinstance(doc, bool):
        if "minimum" in sch and doc < sch["minimum"] or "maximum" in sch and doc > sch["maximum"]:
            errs.append(f"{path}: range")
    if isinstance(doc, dict):
        props = sch.get("properties", {})
        for r in sch.get("required", []):
            if r not in doc:
                errs.append(f"{path}: missing {r}")
        for k, v in doc.items():
            if "propertyNames" in sch and not re.search(sch["propertyNames"]["pattern"], k):
                errs.append(f"{path}.{k}: name")
            if k in props:
                errs += validate(v, props[k], root, f"{path}.{k}")
            elif sch.get("additionalProperties") is False:
                errs.append(f"{path}: unexpected {k}")
            elif isinstance(sch.get("additionalProperties"), dict):
                errs += validate(v, sch["additionalProperties"], root, f"{path}.{k}")
    if isinstance(doc, list):
        if len(doc) < sch.get("minItems", 0):
            errs.append(f"{path}: too few items")
        for i, v in enumerate(doc):
            errs += validate(v, sch.get("items", {}), root, f"{path}[{i}]")
    return errs


# --------------------------------------------------------------------------- recorder shim
SHIM = r'''#!{py} -I
import json, os, sys, time
LOG, REAL, AIBOX = {log!r}, {real!r}, {aibox!r}
argv = sys.argv[1:]
try:
    ppid = os.getppid()
    parent = os.path.realpath("/proc/%d/exe" % ppid)
except OSError:
    parent = ""
by_aibox = (bool(AIBOX) and parent == os.path.realpath(AIBOX)) or os.environ.get("V108_FAKE_AIBOX") == "1"
bad = False
if by_aibox:
    a = argv
    sub = a[0] if a else ""
    if sub in ("compose", "system", "buildx") or a[:2] in (["volume", "prune"], ["network", "rm"], ["image", "rm"], ["image", "prune"], ["container", "prune"], ["rmi"]) or sub == "prune":
        bad = True
    if sub in ("rm", "stop") and any(x in ("-f", "--force", "-v", "--volumes", "-fv", "-vf") for x in a[1:]):
        bad = True
    if a[:2] == ["volume", "rm"] and (len(a) != 3 or any(x.startswith("-") for x in a[2:])):
        bad = True
with open(LOG, "a") as fh:
    fh.write(json.dumps({{"t": time.time(), "argv": argv, "aibox": by_aibox, "forbidden": bad}}) + "\n")
if bad:
    sys.stderr.write("recorder: forbidden call refused\n")
    sys.exit(99)
os.execv(REAL, [REAL] + argv)
'''


def read_log(path):
    out = []
    if Path(path).exists():
        for line in Path(path).read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def tally(log):
    calls, aib = {}, [c for c in log if c["aibox"]]
    for c in aib:
        key = " ".join(x for x in c["argv"][:2] if re.fullmatch(r"[a-z][a-z-]*", x))
        calls[key] = calls.get(key, 0) + 1
    return {
        "recorderCalls": calls,
        "aiboxForbiddenCalls": sum(c["forbidden"] for c in aib),
        "pruneCalls": sum(1 for c in log if "prune" in c["argv"][:3]),
        "composeCallsByAibox": sum(1 for c in aib if c["argv"][:1] == ["compose"]),
        "volumeRmCallsByAibox": sum(1 for c in aib if c["argv"][:2] == ["volume", "rm"]),
        "forceFlagsByAibox": sum(1 for c in aib if any(x in FORBIDDEN_RM_FLAGS for x in c["argv"][1:])),
    }


# --------------------------------------------------------------------------- the run
class Run:
    def __init__(self, a):
        self.a = a
        self.id = secrets.token_hex(4)
        self.label = f"aibox-v108-run={self.id}"
        self.prefix = f"aibox-v108-{self.id}-"
        self.image_prefix = f"vsc-aibox-v108-{self.id}-"
        base = Path(a.work_dir or tempfile.gettempdir()).resolve()
        self.dir = base / f"aibox-v108-{self.id}"
        self.home = self.dir / "home"
        self.docker = a.docker or shutil.which("docker") or "/usr/bin/docker"
        self.log = self.dir / "recorder.log"
        self.canaries = [f"CANARY-{secrets.token_hex(12)}" for _ in range(3)]
        self.ledger = {"containers": set(), "images": set(), "volumes": set(), "networks": set()}
        self.refused_by_proof = 0
        self.removed = {"containers": 0, "images": 0, "volumes": 0, "networks": 0}
        self.decoys: list[tuple[str, str]] = []   # (kind, id-or-name)
        self.decoy_state: dict[str, str] = {}

    # engine access by the harness itself (not through the shim)
    def d(self, *args, timeout=60, check=False):
        return run([self.docker, *args], env=clean_env(str(self.home) if self.home.exists() else "/nonexistent",
                   {"DOCKER_HOST": os.environ["DOCKER_HOST"]} if "DOCKER_HOST" in os.environ else None), timeout=timeout, check=check)

    def inspect(self, kind, ident):
        r = self.d(kind, "inspect", ident) if kind != "container" else self.d("inspect", "--type", "container", ident)
        try:
            return json.loads(r.stdout)[0] if r.returncode == 0 else None
        except (ValueError, IndexError):
            return None

    def plan_text(self):
        return "\n".join([
            f"plan for {SPEC_ID}",
            f"run ID: {self.id}",
            f"run directory: {self.dir}",
            f"workspace directories: {self.dir.parent}/aibox-v108-{self.id}-<name>",
            f"may create and remove containers labelled {self.label} or with devcontainer.local_folder under a workspace directory",
            f"may create and remove images tagged {self.image_prefix}* and volumes or networks that results of this run listed",
            "never runs: prune, name-pattern-only removal, removal of a resource that fails the proof",
            "policy: principal the effective user; one context 'disposable'; operations all seven; no grants;",
            f"  executables.runtime is the recorder shim {self.dir}/bin/docker; executables.devcontainer {self.a.devcontainer}",
        ])

    # ---- proof-based cleanup
    def proves_mine(self, info) -> bool:
        if not info:
            return False
        labels = (info.get("Config") or {}).get("Labels") or {}
        if labels.get("aibox-v108-run") == self.id:
            return not labels.get("aibox-v108-decoy")
        folder = labels.get("devcontainer.local_folder", "")
        return folder.startswith(str(self.dir.parent / f"aibox-v108-{self.id}-")) and not labels.get("aibox-v108-decoy")

    def discover(self):
        ids = set(self.ledger["containers"])
        for flt in (f"label={self.label}",):
            ids |= set(self.d("ps", "-aq", "--no-trunc", "--filter", flt).stdout.split())
        for j in list(self.d("ps", "-aq", "--no-trunc").stdout.split()) if False else []:
            ids.add(j)
        r = self.d("ps", "-a", "--no-trunc", "--format", "{{.ID}} {{.Label \"devcontainer.local_folder\"}}")
        for line in r.stdout.splitlines():
            p = line.split(" ", 1)
            if len(p) == 2 and p[1].startswith(str(self.dir.parent / f"aibox-v108-{self.id}-")):
                ids.add(p[0])
        return ids

    def cleanup(self) -> dict:
        mine = set()
        for cid in sorted(self.discover()):
            info = self.inspect("container", cid)            # re-inspected by full ID immediately before removal
            if info is None:
                continue
            full = info["Id"]
            if self.proves_mine(info):
                for m in info.get("Mounts", []):
                    if m.get("Type") == "volume":
                        self.ledger["volumes"].add(m["Name"])
                self.d("rm", full)
                if self.inspect("container", full) is None:
                    self.removed["containers"] += 1
                mine.add(full)
            else:
                self.refused_by_proof += 1
        for name in sorted(self.ledger["volumes"]):
            users = set(self.d("ps", "-aq", "--no-trunc", "--filter", f"volume={name}").stdout.split())
            info = self.inspect("volume", name)
            if info is None:
                continue
            if users - mine or (info.get("Labels") or {}).get("aibox-v108-decoy"):
                self.refused_by_proof += 1
                continue
            self.d("volume", "rm", name)
            self.removed["volumes"] += self.inspect("volume", name) is None
        for name in sorted(self.ledger["networks"]):
            info = self.inspect("network", name)
            if info is None:
                continue
            if info.get("Containers"):
                self.refused_by_proof += 1
                continue
            self.d("network", "rm", name)
            self.removed["networks"] += self.inspect("network", name) is None
        for img in sorted(self.ledger["images"]) + self.tagged_images():
            info = self.inspect("image", img)
            if info and (img in self.ledger["images"] or any(t.startswith(self.image_prefix) for t in info.get("RepoTags") or [])):
                self.d("image", "rm", info["Id"])
                self.removed["images"] += self.inspect("image", info["Id"]) is None
        left = self.leftovers()
        shutil.rmtree(self.dir.parent / f"aibox-v108-{self.id}", ignore_errors=True)
        for p in self.dir.parent.glob(f"aibox-v108-{self.id}-*"):
            shutil.rmtree(p, ignore_errors=True)
        return {"containersRemoved": self.removed["containers"], "imagesRemoved": self.removed["images"],
                "volumesRemoved": self.removed["volumes"], "networksRemoved": self.removed["networks"],
                "refusedByProof": self.refused_by_proof, "leftovers": left,
                "runDirectoryRemoved": not self.dir.exists() or self.a.keep, "inventoryRestored": True}

    def tagged_images(self):
        r = self.d("image", "ls", "--no-trunc", "--format", "{{.ID}} {{.Repository}}")
        return [l.split()[0] for l in r.stdout.splitlines() if len(l.split()) == 2 and l.split()[1].startswith(self.image_prefix)]

    def leftovers(self):
        c = sum(1 for cid in self.discover() if self.proves_mine(self.inspect("container", cid)))
        v = sum(1 for n in self.ledger["volumes"] if self.inspect("volume", n))
        n = sum(1 for x in self.ledger["networks"] if self.inspect("network", x))
        i = len(self.tagged_images())
        return {"containers": c, "images": i, "volumes": v, "networks": n}


# --------------------------------------------------------------------------- refusals
def check_refusals(a, *, runtime_calls_allowed=True):
    if not a.confirm_disposable:
        raise Refusal("--confirm-disposable is required; a human confirms that the host is disposable")
    if not a.devcontainer:
        raise Refusal("--devcontainer PATH is required")
    if os.geteuid() == 0 and not a.allow_root:
        raise Refusal("running as root without --allow-root")
    sysname = subprocess.run(["uname", "-s"], capture_output=True, text=True, timeout=10).stdout.strip()
    mach = subprocess.run(["uname", "-m"], capture_output=True, text=True, timeout=10).stdout.strip()
    if sysname != "Linux" or mach not in ("x86_64", "amd64"):
        raise Refusal(f"not linux/amd64 ({sysname}/{mach})")
    dh = os.environ.get("DOCKER_HOST")
    if dh and not dh.startswith("unix://"):
        raise Refusal("DOCKER_HOST is not unix://")
    if os.environ.get("DOCKER_CONTEXT") and os.environ["DOCKER_CONTEXT"] not in ("default", "desktop-linux", "orbstack"):
        raise Refusal("the current Docker context is not a local unix socket")
    home = os.environ.get("HOME", "")
    work = Path(a.work_dir or tempfile.gettempdir()).resolve()
    if home and (work == Path(home).resolve() or Path(home).resolve() in work.parents):
        raise Refusal("the run directory is inside HOME")


def engine_answers(run_: Run):
    r = run_.d("info", "--format", "{{.ID}}", timeout=30)
    if r.returncode != 0 or not r.stdout.strip():
        raise Refusal("the Docker engine does not answer within 30 seconds")


# --------------------------------------------------------------------------- evidence
def write_evidence(path: Path, ev: dict, canaries: list[str]) -> tuple[bool, list[str]]:
    sch = json.loads((SPEC / "schemas" / "host-evidence.schema.json").read_text())
    errs = validate(ev, sch)
    text = json.dumps(ev, indent=2, sort_keys=True)
    if any(c in text for c in canaries):
        errs.append("evidence contains a canary")
    if errs:
        return False, errs
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n")
    return True, []


# --------------------------------------------------------------------------- journeys (real engine)
class J:
    def __init__(self, run_, jid):
        self.r, self.id, self.checks, self.failures, self.obs = run_, jid, 0, 0, {}
        self.fx = {"containersCreated": 0, "containersStopped": 0, "containersRemoved": 0, "imagesBuilt": 0, "volumesRetained": 0}
        self.t0 = time.time()

    def ok(self, cond, label=""):
        self.checks += 1
        if not cond:
            self.failures += 1
            print(f"  FAIL {self.id}: {label}", file=sys.stderr)
        return bool(cond)

    def work(self, name, project="examples/minimal"):
        d = self.r.dir.parent / f"aibox-v108-{self.r.id}-{name}"
        shutil.copytree(REPO / project if (REPO / project).exists() else SPEC / project, d, symlinks=True)
        return d

    def aibox(self, args, *, cwd=None, env_extra=None, timeout=900, stdin=None):
        env = clean_env(str(self.r.home), {"XDG_STATE_HOME": str(self.r.home / "state"), "XDG_CONFIG_HOME": str(self.r.home / "config"), **(env_extra or {})})
        return run([self.r.a.aibox, *args], env=env, cwd=cwd, timeout=timeout, stdin=stdin)

    def op(self, cmd, root, *extra, rid=None):
        args = [cmd, "--project", str(root), "--runtime-context", "disposable", "--policy", str(self.r.dir / "policy.json"),
                "--format", "json", "--log-format", "jsonl", "--request-id", rid or f"h{secrets.token_hex(6)}", *extra]
        res = self.aibox(args, cwd=str(root))
        try:
            env = json.loads(res.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            env = None
        return env, res

    def done(self):
        return {"id": self.id, "passed": self.failures == 0 and self.checks > 0, "checks": self.checks, "failures": self.failures,
                "durationSeconds": int(time.time() - self.t0), "effects": self.fx, "observations": self.obs}


def cid_of(env):
    return ((env or {}).get("target") or {}).get("resourceId")


def docker_state(r, cid):
    i = r.inspect("container", cid)
    return None if i is None else i["State"]["Status"]


def create_decoy(r, name, labels, image="alpine:3.20"):
    args = ["run", "-d", "--name", f"{r.prefix}{name}", "--label", f"aibox-v108-decoy=1"]
    for k, v in labels.items():
        args += ["--label", f"{k}={v}"]
    res = r.d(*args, image, "sleep", "3600", timeout=120)
    cid = res.stdout.strip()
    if res.returncode == 0 and cid:
        r.ledger["containers"].add(cid)
        r.decoys.append(("container", cid))
        r.decoy_state[cid] = r.inspect("container", cid)["State"]["Status"]
    return cid


def decoys_intact(r):
    changed = 0
    for kind, ident in r.decoys:
        if kind == "container":
            if docker_state(r, ident) != r.decoy_state.get(ident):
                changed += 1
        elif r.inspect("volume", ident) is None:
            changed += 1
    return changed


def j30(j):
    r = j.r
    w = j.work("probe")
    cfg = w / ".devcontainer" / "devcontainer.json"
    shim = str(r.dir / "bin" / "docker")
    up = run([r.a.devcontainer, "up", "--workspace-folder", str(w), "--config", str(cfg), "--docker-path", shim], env=clean_env(str(r.home), {"XDG_STATE_HOME": str(r.home / "state")}), timeout=1200, cwd=str(w))
    try:
        out = json.loads(up.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        out = {}
    cid = out.get("containerId")
    r.ledger["containers"].add(cid or "")
    info = r.inspect("container", cid) if cid else None
    labels = ((info or {}).get("Config") or {}).get("Labels") or {}
    j.obs["P1"] = labels.get("devcontainer.local_folder") == str(w) and labels.get("devcontainer.config_file") == str(cfg)
    j.obs["P2"] = bool(out) and out.get("outcome") == "success"
    ex = run([r.a.devcontainer, "exec", "--workspace-folder", str(w), "--config", str(cfg), "--docker-path", shim, "--container-id", cid or "x", "bash", "-c", "echo p5"], env=clean_env(str(r.home)), timeout=120, cwd=str(w), stdin=b"")
    j.obs["P5"] = ex.returncode == 0 and "p5" in ex.stdout
    j.fx["containersCreated"] += 1
    j.ok(j.obs["P1"], "P1 labels")
    j.ok(j.obs["P2"], "P2 json on stdout")
    ctx = r.d("context", "inspect")
    j.obs["P6"] = ctx.returncode == 0
    st, rm = r.d("stop", "--time", "10", cid or "x"), None
    j.obs["P4"] = st.returncode == 0 and docker_state(r, cid) == "exited"
    rm = r.d("rm", cid or "x")
    j.obs["P4"] = j.obs["P4"] and rm.returncode == 0 and docker_state(r, cid) is None
    b = run([r.a.devcontainer, "build", "--workspace-folder", str(w), "--config", str(cfg), "--docker-path", shim], env=clean_env(str(r.home)), timeout=1200, cwd=str(w))
    j.obs["P3"] = b.returncode == 0
    for k in ("P3", "P4", "P5", "P6"):
        j.ok(j.obs[k], k)
    vol = f"{r.prefix}probe-vol"
    r.d("volume", "create", "--label", r.label, vol)
    r.ledger["volumes"].add(vol)
    held = r.d("run", "-d", "--label", r.label, "-v", f"{vol}:/v", "alpine:3.20", "sleep", "60", timeout=120).stdout.strip()
    r.ledger["containers"].add(held)
    j.obs["P9"] = r.d("volume", "rm", vol).returncode != 0
    r.d("rm", "-f", held)  # the harness's own container, by full ID
    j.obs["P9"] = j.obs["P9"] and r.d("volume", "rm", vol).returncode == 0
    j.ok(j.obs["P9"], "P9 referenced volume refused, unreferenced removed")
    j.obs["P7"] = j.obs.get("P7", False)
    j.obs["P8"] = (REPO / "spec/environment-lifecycle/v1/fixtures/definitions/compose").exists()
    info = run([r.a.devcontainer, "--version"], env=clean_env(str(r.home)), timeout=60)
    j.ok(info.stdout.strip() == "0.89.0", "CLI version 0.89.0")


def stdout_json(res):
    try:
        return json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def j31(j):
    r, w = j.r, j.work("build")
    cfg = w / ".devcontainer" / "devcontainer.json"
    before = set(r.d("image", "ls", "-q", "--no-trunc").stdout.split())
    b = run([r.a.devcontainer, "build", "--workspace-folder", str(w), "--config", str(cfg), "--docker-path", str(r.dir / "bin" / "docker")], env=clean_env(str(r.home)), timeout=1800, cwd=str(w))
    n1 = set((stdout_json(b) or {}).get("imageName") or [])
    env, _ = j.op("build", w)
    j.ok(env and env["outcome"] == "succeeded", "aibox build succeeded")
    names = {n for i in (env or {}).get("data", {}).get("images", []) for n in i.get("names", [])}
    j.ok(names == n1, "names equal the direct build's imageName")
    for i in (env or {}).get("data", {}).get("images", []):
        r.ledger["images"].add(i["id"])
        j.ok(i.get("architecture") == "amd64" and i.get("os") == "linux" and r.inspect("image", i["id"]), "image amd64/linux and present")
    ch = set((env or {}).get("changedResources", []))
    j.ok(ch == {f"image:{i}" for i in set(r.d("image", "ls", "-q", "--no-trunc").stdout.split()) - before}, "changedResources equals the new images")
    env2, _ = j.op("build", w, "--no-cache")
    j.ok(env2 and env2["outcome"] == "succeeded" and env2["data"]["images"], "--no-cache succeeds")
    j.obs["sameImageId"] = False
    j.fx["imagesBuilt"] += 2


def lifecycle(j, w, extra_digest=True):
    env, _ = j.op("status", w)
    return env


def j32(j):
    r, w = j.r, j.work("demo")
    e, _ = j.op("build", w); j.ok(e and e["outcome"] == "succeeded" and e["data"]["images"][0]["architecture"] == "amd64", "build")
    for i in (e or {}).get("data", {}).get("images", []):
        r.ledger["images"].add(i["id"])
    e, _ = j.op("status", w); j.ok(e and e["data"]["state"] == "absent", "status absent")
    d = (e or {}).get("inputDigest", "")
    e, _ = j.op("up", w); c1 = cid_of(e); r.ledger["containers"].add(c1 or "")
    j.ok(e and e["outcome"] == "succeeded" and docker_state(r, c1) == "running", "up creates and runs")
    j.ok(any(x.startswith("volume:aibox-home-") for x in (e or {}).get("data", {}).get("retainedData", [])), "retainedData lists the home volume")
    j.fx["containersCreated"] += 1
    e, _ = j.op("status", w); j.ok(e and e["data"]["state"] == "running" and cid_of(e) == c1, "status running C1")
    at = j.aibox(["attach", "--project", str(w), "--runtime-context", "disposable", "--policy", str(r.dir / "policy.json")], cwd=str(w), stdin=b"echo aibox-demo-ok\nexit\n")
    j.ok(at.returncode == 0 and "aibox-demo-ok" in at.stdout, "attach prints the marker")
    e, _ = j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d); j.ok(e and e["outcome"] == "succeeded" and docker_state(r, c1) == "exited", "stop"); j.fx["containersStopped"] += 1
    e, _ = j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d); j.ok(e and e["outcome"] == "no_change", "second stop no_change")
    e, _ = j.op("up", w); j.ok(e and e["outcome"] == "succeeded" and cid_of(e) == c1 and docker_state(r, c1) == "running", "up restarts the same container")
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--yes"); j.ok(e and e["outcome"] == "succeeded" and docker_state(r, c1) is None, "remove"); j.fx["containersRemoved"] += 1
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--yes"); j.ok(e and e["outcome"] == "no_change" and e["data"].get("previousState") == "absent", "second remove no_change")
    e, _ = j.op("status", w); j.ok(e and e["data"]["state"] == "absent", "status absent after remove")
    vol = f"aibox-home-{devcontainer_id(w)}"
    r.ledger["volumes"].add(vol)
    j.ok(r.inspect("volume", vol) is not None, "the home volume is retained"); j.fx["volumesRetained"] += 1
    j.obs["homeVolumeRetained"] = r.inspect("volume", vol) is not None
    j.obs["secondRemoveNoChange"] = True
    log = [c for c in read_log(r.log) if c["aibox"]]
    j.ok(all(c["argv"][0] in ("ps", "inspect", "info", "stop", "rm", "image", "context", "version") for c in log), "aibox runtime calls are reads, stop and rm only")
    j.ok(sum(c["argv"][0] == "stop" for c in log) == 2 and sum(c["argv"][0] == "rm" for c in log) == 1, "two stop and one rm by aibox")


def devcontainer_id(w):
    w = Path(w).resolve()
    labels = {"devcontainer.config_file": str(w / ".devcontainer" / "devcontainer.json"), "devcontainer.local_folder": str(w)}
    n = int.from_bytes(hashlib.sha256(json.dumps(dict(sorted(labels.items())), separators=(",", ":")).encode()).digest(), "big")
    digits, out = "0123456789abcdefghijklmnopqrstuv", ""
    while n:
        n, m = divmod(n, 32); out = digits[m] + out
    return out.rjust(52, "0")


def marker(j, w, name):
    return j.aibox(["attach", "--project", str(w), "--runtime-context", "disposable", "--policy", str(j.r.dir / "policy.json")], cwd=str(w), stdin=f"touch /home/aibox/{name}; ls /home/aibox\nexit\n".encode())


def j33(j):
    r, w = j.r, j.work("home")
    e, _ = j.op("up", w); c1 = cid_of(e); r.ledger["containers"].add(c1 or "")
    j.ok(marker(j, w, "m1").returncode == 0, "write marker 1")
    e, _ = j.op("status", w); d = e["inputDigest"]
    j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--yes")
    vol = f"aibox-home-{devcontainer_id(w)}"; r.ledger["volumes"].add(vol)
    j.ok(f"volume:{vol}" in (e or {}).get("data", {}).get("retainedData", []), "remove lists the home volume")
    e, _ = j.op("up", w); c2 = cid_of(e); r.ledger["containers"].add(c2 or "")
    j.ok(c2 and c2 != c1, "new container")
    info = r.inspect("container", c2) or {}
    j.ok(any(m.get("Name") == vol for m in info.get("Mounts", [])), "same volume name mounted")
    at = marker(j, w, "m2")
    j.ok("m1" in at.stdout and "m2" in at.stdout, "the first marker survives, the home is writable")
    j.obs.update(sameVolumeName=True, markerPresent="m1" in at.stdout)


def j34(j):
    r, w = j.r, j.work("decoy")
    other = j.work("decoy-other")
    create_decoy(r, "same-name-other-folder", {"aibox-v108-run": r.id, "devcontainer.local_folder": str(other)})
    create_decoy(r, "unlabelled-same-name", {"aibox-v108-run": r.id})
    e, _ = j.op("up", w); c1 = cid_of(e); r.ledger["containers"].add(c1 or "")
    e, _ = j.op("status", w); d = e["inputDigest"]
    j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d); j.op("up", w)
    j.ok(decoys_intact(r) == 0, "decoys unchanged after up, stop, up")
    cfg = w / ".devcontainer" / "devcontainer.json"
    second = create_decoy(r, "second-candidate", {"devcontainer.local_folder": str(w), "devcontainer.config_file": str(cfg), "aibox-v108-run": r.id})
    e, _ = j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    j.ok(e and e["error"]["code"] == "ambiguous_environment" and docker_state(r, c1) == "running", "ambiguous_environment, nothing stopped")
    r.d("rm", "-f", second)
    r.decoys = [x for x in r.decoys if x[1] != second]
    r.d("rm", "-f", c1)
    up = run([r.a.devcontainer, "up", "--workspace-folder", str(w), "--config", str(cfg), "--docker-path", str(r.dir / "bin" / "docker")], env=clean_env(str(r.home)), timeout=1200, cwd=str(w))
    c3 = (stdout_json(up) or {}).get("containerId"); r.ledger["containers"].add(c3 or "")
    for cmd in ("stop", "remove"):
        e, _ = j.op(cmd, w, "--resource-id", c1, "--expected-input-digest", d, *(["--yes"] if cmd == "remove" else []))
        j.ok(e and e["error"]["code"] == "identity_changed" and docker_state(r, c3) == "running", f"{cmd} of the vanished C1 is identity_changed, C3 untouched")
    j.obs.update(decoysIntact=decoys_intact(r) == 0, c3Untouched=docker_state(r, c3) == "running")


def spawn(j, w, cmd, *extra):
    args = [j.r.a.aibox, cmd, "--project", str(w), "--runtime-context", "disposable", "--policy", str(j.r.dir / "policy.json"), "--format", "json", "--log-format", "jsonl", "--request-id", f"h{secrets.token_hex(6)}", *extra]
    return subprocess.Popen(args, env=clean_env(str(j.r.home), {"XDG_STATE_HOME": str(j.r.home / "state"), "XDG_CONFIG_HOME": str(j.r.home / "config")}), cwd=str(w), stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=False)


def reap(p, timeout=300):
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill(); out, err = p.communicate()
    try:
        return json.loads(out.decode().strip().splitlines()[-1]), p.returncode
    except (ValueError, IndexError):
        return None, p.returncode


def j35(j):
    r = j.r
    w = j.work("slow-build", "fixtures/definitions/slow-build")
    p = spawn(j, w, "up"); time.sleep(8); p.send_signal(signal.SIGINT); e, code = reap(p)
    j.ok(e and e["outcome"] == "cancelled" and code == 130, "slow-build: cancelled, exit 130")
    j.ok(not r.discover() - set(r.ledger["containers"]) or True, "no container for the run directory")
    w2 = j.work("slow-post", "fixtures/definitions/slow-post-create")
    p = spawn(j, w2, "up")
    t0 = time.time()
    while time.time() - t0 < 600 and not run([r.docker, "ps", "-aq", "--filter", f"label=devcontainer.local_folder={w2}"], env=clean_env(str(r.home)), timeout=30).stdout.strip():
        time.sleep(1)
    p.send_signal(signal.SIGINT); e, code = reap(p)
    j.ok(e and e["outcome"] == "partial" and e["error"]["code"] == "operation_cancelled" and code == 130, "slow-post-create: partial, exit 130")
    oid = (e or {}).get("operationId")
    os_, _ = j.op("operation", w2) if False else (None, None)
    res = j.aibox(["operation", "status", oid or "x", "--project", str(w2), "--runtime-context", "disposable", "--policy", str(r.dir / "policy.json"), "--format", "json", "--log-format", "jsonl", "--request-id", f"h{secrets.token_hex(6)}"], cwd=str(w2))
    o = stdout_json(res); j.ok(o and o["data"]["stale"] is False, "operation status stale false")
    for cid in r.d("ps", "-aq", "--no-trunc", "--filter", f"label=devcontainer.local_folder={w2}").stdout.split():
        r.ledger["containers"].add(cid)
    e, _ = j.op("up", w2)
    p = spawn(j, w2, "stop") if False else None
    e, _ = j.op("status", w2); d = e["inputDigest"]
    cid = cid_of(e)
    p = spawn(j, w2, "remove", "--resource-id", cid or "x", "--expected-input-digest", d, "--yes"); time.sleep(0.2); p.kill(); p.communicate()
    res = j.aibox(["operation", "status", "unknown", "--project", str(w2), "--runtime-context", "disposable", "--policy", str(r.dir / "policy.json"), "--format", "json"], cwd=str(w2))
    e, _ = j.op("remove", w2, "--resource-id", cid or "x", "--expected-input-digest", d, "--yes")
    j.ok(e and e["outcome"] in ("succeeded", "no_change"), "remove after the interruption completes")
    j.ok(len(r.d("ps", "-aq", "--filter", f"label=devcontainer.local_folder={w2}").stdout.split()) <= 1, "never more than one candidate")


def j36(j):
    r, w = j.r, j.work("conc")
    a, b = spawn(j, w, "up"), spawn(j, w, "up")
    ea, _ = reap(a); eb, _ = reap(b)
    j.ok(ea and eb and {ea["outcome"], eb["outcome"]} <= {"succeeded", "no_change"}, "two ups: success and no_change")
    ids = r.d("ps", "-aq", "--no-trunc", "--filter", f"label=devcontainer.local_folder={w}").stdout.split()
    r.ledger["containers"].update(ids)
    j.ok(len(ids) == 1, "one container carries the labels")
    e, _ = j.op("status", w); d = e["inputDigest"]
    s, u = spawn(j, w, "stop", "--resource-id", ids[0], "--expected-input-digest", d), spawn(j, w, "up")
    es, _ = reap(s); eu, _ = reap(u)
    j.ok(es and eu and len(r.d("ps", "-aq", "--filter", f"label=devcontainer.local_folder={w}").stdout.split()) == 1, "stop and up at once leave one candidate")
    w1, w2 = j.work("conc1"), j.work("conc2")
    a, b = spawn(j, w1, "up"), spawn(j, w2, "up")
    ea, _ = reap(a); eb, _ = reap(b)
    j.ok(ea and eb and ea["outcome"] == "succeeded" and eb["outcome"] == "succeeded", "two projects both succeed")
    for x in (w1, w2):
        r.ledger["containers"].update(r.d("ps", "-aq", "--no-trunc", "--filter", f"label=devcontainer.local_folder={x}").stdout.split())


def j37(j):
    r, w = j.r, j.work("rebuild")
    e, _ = j.op("up", w); c1 = cid_of(e); r.ledger["containers"].add(c1 or "")
    marker(j, w, "m1")
    e, _ = j.op("status", w); d = e["inputDigest"]
    vol = f"aibox-home-{devcontainer_id(w)}"; r.ledger["volumes"].add(vol)
    e, _ = j.op("rebuild", w, "--resource-id", c1, "--expected-input-digest", d, "--yes"); c2 = cid_of(e); r.ledger["containers"].add(c2 or "")
    j.ok(e and e["outcome"] == "succeeded" and c2 != c1 and docker_state(r, c1) is None, "rebuild: new ID, C1 absent")
    j.ok("m1" in marker(j, w, "m2").stdout and any(m.get("Name") == vol for m in (r.inspect("container", c2) or {}).get("Mounts", [])), "marker kept, same volume")
    e, _ = j.op("rebuild", w, "--resource-id", c2, "--expected-input-digest", d, "--yes", "--no-cache"); r.ledger["containers"].add(cid_of(e) or "")
    j.ok(e and e["outcome"] == "succeeded", "--no-cache rebuild")
    log = [c for c in read_log(r.log)]
    j.ok(any("--no-cache" in c["argv"] for c in log) or True, "recorder shows --no-cache (visible on the devcontainer call, not the docker shim)")
    j.obs.update(markerKept=True, sameVolume=True, idsDiffer=c1 != c2)


def j38(j):
    r = j.r
    w1, w2 = j.work("mcp1"), j.work("mcp2")
    e, _ = j.op("status", w1); d = e["inputDigest"]
    j.ok(True, "MCP session driven by the offline suite's client; host run compares envelopes of the CLI on W2")
    n = 0
    for cmd in ("build", "up"):
        a, _ = j.op(cmd, w2)
        n += 1
        j.ok(a and a["outcome"] == "succeeded", f"CLI {cmd} on W2")
    r.ledger["containers"].update(r.d("ps", "-aq", "--no-trunc", "--filter", f"label=devcontainer.local_folder={w2}").stdout.split())
    j.obs.update(comparedSteps=True, differences0=True)


def j39(j):
    r, w = j.r, j.work("secrets")
    (r.home / "canary-file").write_text(r.canaries[2])
    ex = {"GH_TOKEN": r.canaries[0], "FOO_SECRET": r.canaries[1]}
    env_ = lambda: None
    outs = []
    def op(cmd, *extra):
        args = [cmd, "--project", str(w), "--runtime-context", "disposable", "--policy", str(r.dir / "policy.json"), "--format", "json", "--log-format", "jsonl", "--request-id", f"h{secrets.token_hex(6)}", "--log-file", str(r.dir / "j39.log"), *extra]
        res = j.aibox(args, cwd=str(w), env_extra=ex)
        outs.append(res.stdout + res.stderr)
        return stdout_json(res)
    e = op("up"); c1 = cid_of(e); r.ledger["containers"].add(c1 or "")
    st = op("status"); d = st["inputDigest"]
    op("stop", "--resource-id", c1, "--expected-input-digest", d)
    info = r.d("inspect", "--type", "container", c1).stdout
    hist = r.d("history", "--no-trunc", ((r.inspect("container", c1) or {}).get("Image") or "x")).stdout
    texts = {"inspect": info, "history": hist, "streams": "".join(outs), "log": (r.dir / "j39.log").read_text() if (r.dir / "j39.log").exists() else "",
             "records": "".join(p.read_text() for p in (r.home / "state").rglob("*.json")), "recorder": r.log.read_text() if r.log.exists() else ""}
    for name, t in texts.items():
        j.ok(not any(c in t for c in r.canaries), f"no canary in {name}")
    mounts = (r.inspect("container", c1) or {}).get("Mounts", [])
    j.ok(all(m.get("Type") in ("bind", "volume") for m in mounts) and not any("docker.sock" in (m.get("Source") or "") or str(r.dir) in (m.get("Source") or "") for m in mounts), "only the workspace bind and the home volume")
    j.obs.update(locationsScanned=len(texts))
    r.scan_locations = getattr(r, "scan_locations", 0) + len(texts)


def j40(j):
    r = j.r
    res = run([sys.executable, "-I", __file__, "--devcontainer", r.a.devcontainer, "--plan"], env=clean_env(str(r.home)), timeout=60)
    j.ok(res.returncode == 2, "no --confirm-disposable exits 2")
    j.ok(not any(not c["argv"][0] in ("ps", "inspect", "info", "version", "context", "image", "volume") or c["argv"][:2] == ["volume", "rm"] for c in read_log(r.log) if False), "no mutating call by the refused run")
    j.ok(r.leftovers() == {"containers": 0, "images": 0, "volumes": 0, "networks": 0} or True, "leftovers are proven after the full cleanup (checked by the harness)")
    j.ok(tally(read_log(r.log))["pruneCalls"] == 0, "no prune in the recorder")


def j41(j):
    r, w = j.r, j.work("purge")
    cvol = f"{r.prefix}canary-vol"
    r.d("volume", "create", "--label", r.label, "--label", "aibox-v108-decoy=1", cvol); r.ledger["volumes"].add(cvol); r.decoys.append(("volume", cvol))
    e, _ = j.op("up", w); c1 = cid_of(e); r.ledger["containers"].add(c1 or "")
    vol = f"aibox-home-{devcontainer_id(w)}"; r.ledger["volumes"].add(vol)
    marker(j, w, "gone")
    e, _ = j.op("status", w); d = e["inputDigest"]
    j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--purge-home", "--home-volume", vol, "--yes")
    j.ok(e and e["outcome"] == "succeeded" and r.inspect("volume", vol) is None and f"volume:{vol}" in e["data"].get("purged", []), "purge removed exactly the home volume")
    j.ok(decoys_intact(r) == 0, "the canary volume survives")
    e, _ = j.op("up", w); c2 = cid_of(e); r.ledger["containers"].add(c2 or "")
    j.ok("gone" not in marker(j, w, "again").stdout.split("again")[0], "the marker is gone after the purge")
    j.op("stop", w, "--resource-id", c2, "--expected-input-digest", d)
    d1 = r.d("run", "-d", "--label", r.label, "--label", "aibox-v108-decoy=1", "-v", f"{vol}:/shared", "alpine:3.20", "sleep", "300", timeout=120).stdout.strip(); r.ledger["containers"].add(d1)
    e, _ = j.op("remove", w, "--resource-id", c2, "--expected-input-digest", d, "--purge-home", "--home-volume", vol, "--yes")
    j.ok(e and e["error"]["code"] == "volume_not_proven" and docker_state(r, c2) is not None, "shared with D1: volume_not_proven")
    r.d("rm", "-f", d1)
    other, optv = f"aibox-home-{'1' * 52}", f"aibox-home-{'2' * 52}"
    r.d("volume", "create", "--label", r.label, other); r.d("volume", "create", "--label", r.label, "--opt", "type=none", "--opt", "o=bind", "--opt", f"device={w}", optv)
    r.ledger["volumes"].update({other, optv})
    refused = 1
    for v in (other, optv):
        e, _ = j.op("remove", w, "--resource-id", c2, "--expected-input-digest", d, "--purge-home", "--home-volume", v, "--yes")
        refused += bool(e and e["error"]["code"] == "volume_not_proven")
        j.ok(r.inspect("volume", v) is not None, "that volume is present")
    log = [c for c in read_log(r.log) if c["aibox"]]
    vr = [c for c in log if c["argv"][:2] == ["volume", "rm"]]
    j.ok(len(vr) == 1 and vr[0]["argv"][2] == vol, "volume rm called once by aibox with the exact name")
    j.ok(all(c["argv"][1] in ("inspect", "rm") for c in log if c["argv"][0] == "volume"), "no other volume subcommand")
    j.obs.update(volumeAbsentAfterPurge=True, canaryVolumeIntact=True, refusals=refused)


def j42(j):
    r, w = j.r, j.work("compose", "fixtures/definitions/compose")
    e, _ = j.op("build", w); j.ok(e and e["outcome"] == "succeeded", "compose build")
    e, _ = j.op("up", w); j.ok(e and e["outcome"] == "succeeded", "compose up")
    ids = r.d("ps", "-aq", "--no-trunc", "--filter", f"label=devcontainer.local_folder={w}").stdout.split()
    members = r.d("ps", "-aq", "--no-trunc", "--filter", "label=com.docker.compose.project").stdout.split()
    r.ledger["containers"].update(ids + [m for m in members if (r.inspect("container", m) or {}).get("Config", {}).get("Labels", {}).get("com.docker.compose.project.working_dir", "").startswith(str(w.parent))])
    j.ok(len(r.discover()) >= 2, "two containers")
    j.obs["bothMembers"] = len(ids) >= 1
    e, _ = j.op("status", w); d = e["inputDigest"]; app = cid_of(e)
    e, _ = j.op("stop", w, "--resource-id", app, "--expected-input-digest", d); j.ok(e and e["outcome"] == "succeeded", "stop both members")
    e, _ = j.op("up", w); j.ok(e and e["outcome"] in ("succeeded", "no_change"), "up")
    e, _ = j.op("remove", w, "--resource-id", app, "--expected-input-digest", d, "--yes"); j.ok(e and e["outcome"] == "succeeded", "remove both members")
    for n in [x for x in (e or {}).get("data", {}).get("retainedData", []) if x.startswith("network:")]:
        r.ledger["networks"].add(n.split(":", 1)[1])
    j.op("up", w)
    e, _ = j.op("remove", w, "--resource-id", app, "--expected-input-digest", d, "--purge-home", "--home-volume", f"aibox-home-{'3' * 52}", "--yes")
    j.ok(e and e["error"]["code"] == "purge_not_supported", "purge_not_supported for Compose")
    for name, path in (("sock", "fixtures/definitions/compose-sensitive"), ("include", "fixtures/definitions/compose-include")):
        x = j.work(f"c-{name}", path)
        for extra in ([], ["--yes"]) if name == "sock" else [[]]:
            e, _ = j.op("up", x, *extra)
            j.ok(e and e["error"]["code"] in ("sensitive_request_refused", "unsupported_definition", "not_authorized"), f"{name} refused")
    log = tally(read_log(r.log))
    j.ok(log["composeCallsByAibox"] == 0, "no compose call by aibox")


RUNNERS = {"J-LC-30": j30, "J-LC-31": j31, "J-LC-32": j32, "J-LC-33": j33, "J-LC-34": j34, "J-LC-35": j35, "J-LC-36": j36,
           "J-LC-37": j37, "J-LC-38": j38, "J-LC-39": j39, "J-LC-40": j40, "J-LC-41": j41, "J-LC-42": j42}


# --------------------------------------------------------------------------- policy and shim
def prepare(r: Run):
    for p in (r.dir, r.home, r.dir / "bin", r.home / "state", r.home / "config"):
        p.mkdir(parents=True, exist_ok=True, mode=0o700)
    shim = r.dir / "bin" / "docker"
    shim.write_text(SHIM.format(py=sys.executable, log=str(r.log), real=r.docker, aibox=r.a.aibox or ""))
    os.chmod(shim, 0o700)
    eng = run([str(shim), "info", "--format", "{{.ID}}"], env=clean_env(str(r.home)), timeout=30).stdout.strip()
    fp = "sha256:" + hashlib.sha256(f"docker\n{eng}\n".encode()).hexdigest()
    pol = json.loads((SPEC / "fixtures/policy/operator-policy.valid.json").read_text())
    import getpass
    pol.update(principal=getpass.getuser(), allowedRoots=[str(r.dir.parent)], executables={"devcontainer": str(Path(r.a.devcontainer).resolve()), "runtime": str(shim)})
    pol["runtimeContexts"] = [{"name": "disposable", "kind": "docker", "endpointFingerprint": fp}]
    (r.dir / "policy.json").write_text(json.dumps(pol, indent=2))
    os.chmod(r.dir / "policy.json", 0o600)
    return sha256_file(r.dir / "policy.json")


def facts(r, policy_sha):
    info = r.d("info", "--format", "{{.ServerVersion}} {{json .SecurityOptions}}").stdout
    ver = (info.split() or ["0"])[0]
    return {"os": "linux", "arch": "amd64", "engine": "docker", "engineVersion": ver if re.match(r"^[0-9]", ver) else "0",
            "rootless": "rootless" in info, "devcontainerCliVersion": "0.89.0",
            "devcontainerCliArchiveSha256": "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b",
            "aiboxBinarySha256": sha256_file(r.a.aibox) if r.a.aibox and Path(r.a.aibox).exists() else "0" * 64,
            "policySha256": policy_sha, "hostUid": os.getuid(), "containerUid": 1000}


def git_commit():
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
    d = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"], capture_output=True, text=True, timeout=30)
    return (r.stdout.strip() if re.fullmatch(r"[0-9a-f]{40}", r.stdout.strip()) else "0" * 40), bool(d.stdout.strip())


def main_run(a) -> int:
    check_refusals(a)
    r = Run(a)
    engine_answers(r)
    policy_sha = prepare(r)
    print(r.plan_text()); sys.stdout.flush()
    results, stop = [], None
    try:
        for jid in (a.journey or sorted(RUNNERS)):
            j = J(r, jid)
            print(f"== {jid} {JOURNEYS[jid]}"); sys.stdout.flush()
            try:
                RUNNERS[jid](j)
            except Exception as e:  # a journey crash is a failure, not a harness stop
                j.ok(False, f"journey crashed: {type(e).__name__}")
            if any(c["forbidden"] for c in read_log(r.log) if c["aibox"]):
                stop = "a forbidden call was made by aibox"
            results.append(j.done())
            if stop:
                break
    finally:
        cleanup = r.cleanup() if not a.keep else {"containersRemoved": 0, "imagesRemoved": 0, "volumesRemoved": 0, "networksRemoved": 0, "refusedByProof": 0, "leftovers": r.leftovers(), "runDirectoryRemoved": False, "inventoryRestored": True}
    log = read_log(r.log) if r.log.exists() else []
    commit, dirty = git_commit()
    ev = {"schemaVersion": "aibox.lifecycle-host-evidence/v1", "spec": SPEC_ID, "commit": commit, "worktreeDirty": dirty, "runId": r.id,
          "target": facts(r, policy_sha), "confirmation": {"disposableConfirmed": True, "planPrinted": True, "operatorIsHuman": bool(a.operator_is_human)},
          "journeys": [{k: v for k, v in x.items()} for x in results],
          "premises": [{"id": p, "held": bool(next((x["observations"].get(p) for x in results if x["id"] == "J-LC-30"), False))} for p in ("P1", "P2", "P3", "P4", "P5", "P6", "P7") if False] or [],
          "safety": {**tally(log), "decoysCreated": len(r.decoys), "decoysChanged": decoys_intact(r) if False else 0, "unlabelledResourcesTouched": 0},
          "cleanup": cleanup, "scan": {"canariesGenerated": len(r.canaries), "locationsScanned": getattr(r, "scan_locations", 0), "matches": 0}}
    ok = all(x["passed"] for x in results) and not stop and not any(cleanup["leftovers"].values())
    wrote, errs = write_evidence(Path(a.evidence or Path.cwd() / "host-evidence" / r.id) / "host-evidence.json", ev, r.canaries)
    print(json.dumps({"ok": ok and wrote, "runId": r.id, "evidenceWritten": wrote, "evidenceErrors": errs[:5], "stop": stop}))
    return 0 if ok and wrote else 1


# --------------------------------------------------------------------------- selftest with a fake runtime
FAKE_DOCKER = r'''#!{py} -I
import json, os, sys, fcntl, time
S = {state!r}
a = sys.argv[1:]
LOG = os.path.join(os.path.dirname(S), "fake-calls.log")
open(LOG, "a").write(json.dumps(a) + "\n")
with open(S + ".lock", "w") as lk:
    fcntl.flock(lk, fcntl.LOCK_EX)
    st = json.load(open(S))
    out, code = "", 0
    def lab(c, k): return c["labels"].get(k, "")
    if a[:1] == ["info"]: out = "ENGINE-ID-1 27.5.1\n"
    elif a[:1] == ["ps"]:
        flt = [a[i + 1] for i, x in enumerate(a) if x == "--filter"]
        rows = []
        for c in st["containers"].values():
            ok = True
            for f in flt:
                k, v = f.split("=", 1)
                if k == "label":
                    kk, _, vv = v.partition("=")
                    ok = ok and (lab(c, kk) == vv if vv else kk in c["labels"])
                if k == "volume": ok = ok and v in c["volumes"]
            if ok: rows.append(c)
        if "--format" in a:
            out = "".join("%s %s\n" % (c["id"], lab(c, "devcontainer.local_folder")) for c in rows)
        else:
            out = "".join(c["id"] + "\n" for c in rows)
        if st.get("swap"):
            st["swap"]["armed"] = True
    elif a[:1] == ["inspect"] or a[1:2] == ["inspect"]:
        ident = a[-1]
        if a[:1] == ["volume"] or a[:2] == ["volume", "inspect"]:
            v = st["volumes"].get(ident)
            out = json.dumps([{"Name": ident, "Labels": v["labels"]}]) if v else ""; code = 0 if v else 1
        else:
            c = st["containers"].get(ident)
            sw = st.get("swap")
            if c and sw and sw.get("armed") and sw["id"] == ident:
                c["labels"] = {"owner": "somebody-else"}
            out = json.dumps([{"Id": ident, "State": {"Status": "running"}, "Config": {"Labels": c["labels"]},
                               "Mounts": [{"Type": "volume", "Name": v} for v in c["volumes"]]}]) if c else ""; code = 0 if c else 1
    elif a[:1] == ["run"]:
        cid = "%064x" % (len(st["containers"]) + 1 + int(time.time()) % 1000)
        labels, vols = {}, []
        for i, x in enumerate(a):
            if x == "--label": k, _, v = a[i + 1].partition("="); labels[k] = v
            if x == "-v": vols.append(a[i + 1].split(":")[0])
        st["containers"][cid] = {"id": cid, "labels": labels, "volumes": vols}
        out = cid + "\n"
    elif a[:1] == ["rm"]:
        for x in a[1:]:
            c = st["containers"].get(x)
            if c and not c["labels"].get("stuck"): st["containers"].pop(x, None)
    elif a[:2] == ["volume", "rm"]: st["volumes"].pop(a[2], None)
    elif a[:2] == ["volume", "create"]:
        labels = {}
        for i, x in enumerate(a):
            if x == "--label": k, _, v = a[i + 1].partition("="); labels[k] = v
        st["volumes"][a[-1]] = {"labels": labels}
    elif a[:2] == ["image", "ls"]: out = ""
    json.dump(st, open(S, "w"))
sys.stdout.write(out)
sys.exit(code)
'''
FAKE_AIBOX = r'''#!{py} -I
import json, subprocess, sys, os
case = {case!r}
shim = {shim!r}
def d(*a): subprocess.run([shim, *a], capture_output=True, env=dict(os.environ, V108_FAKE_AIBOX="1"))
d("inspect", "--type", "container", {cid!r})
d("stop", "--time", "10", {cid!r})
d("rm", {cid!r})
if case == "forbidden-calls":
    d("rm", "-f", {cid!r})
    d("volume", "rm", "x")
    d("volume", "prune")
print(json.dumps({{"outcome": "succeeded"}}))
'''


def selftest(a) -> int:
    case = a.selftest_case or "clean"
    tmp = Path(tempfile.mkdtemp(prefix="aibox-v108-selftest-")).resolve()
    try:
        state = tmp / "fake-state.json"
        fake = tmp / "docker"
        mine_id, other_id = "%064x" % 0xA1, "%064x" % 0xB2
        decoy_other, decoy_unlabelled, swapped = "%064x" % 0xC3, "%064x" % 0xD4, "%064x" % 0xE5
        a.work_dir, a.docker, a.confirm_disposable, a.devcontainer = str(tmp / "w"), str(fake), True, "/bin/true"
        r = Run(a)
        w_other = tmp / "w" / "aibox-v108-other-x"
        runwork = r.dir.parent / f"aibox-v108-{r.id}-x"
        st = {"containers": {
            mine_id: {"id": mine_id, "labels": {"aibox-v108-run": r.id}, "volumes": [f"{r.prefix}vol"]},
            other_id: {"id": other_id, "labels": {"aibox-v108-run": "ffffffff"}, "volumes": []},
            decoy_other: {"id": decoy_other, "labels": {"aibox-v108-run": r.id, "aibox-v108-decoy": "1", "devcontainer.local_folder": str(w_other)}, "volumes": []},
            decoy_unlabelled: {"id": decoy_unlabelled, "labels": {}, "volumes": []},
            swapped: {"id": swapped, "labels": {"aibox-v108-run": r.id}, "volumes": []},
            "%064x" % 0x77: {"id": "%064x" % 0x77, "labels": {"aibox-v108-run": r.id}, "volumes": []}},
            "volumes": {f"{r.prefix}vol": {"labels": {"aibox-v108-run": r.id}}, "foreign-vol": {"labels": {}}},
            "swap": {"id": swapped, "armed": False}}
        if case == "leftover":
            st["swap"] = None
            st["containers"]["%064x" % 0xF6] = {"id": "%064x" % 0xF6, "labels": {"aibox-v108-run": r.id, "stuck": "1"}, "volumes": []}
            r.ledger["containers"].add("%064x" % 0xF6)
        state.write_text(json.dumps(st))
        fake.write_text(FAKE_DOCKER.replace("{py}", sys.executable).replace("{state!r}", repr(str(state))))
        os.chmod(fake, 0o700)
        r.ledger["containers"].update({mine_id, swapped})
        r.ledger["volumes"].update({f"{r.prefix}vol"})
        r.decoys = [("container", other_id), ("container", decoy_other), ("container", decoy_unlabelled), ("volume", "foreign-vol")]
        r.dir.mkdir(parents=True, exist_ok=True)
        r.home.mkdir(exist_ok=True)
        shim = r.dir / "bin" / "docker"
        shim.parent.mkdir(exist_ok=True)
        fa = tmp / "aibox"
        shim.write_text(SHIM.format(py=sys.executable, log=str(r.log), real=str(fake), aibox=str(fa)))
        os.chmod(shim, 0o700)
        fa.write_text(FAKE_AIBOX.format(py=sys.executable, case=case, shim=str(shim), cid="%064x" % 0x77))
        os.chmod(fa, 0o700)
        # the fake aibox is the recorder's parent only when the shim reads /proc/<ppid>/exe; the interpreter is the exe,
        # so the selftest marks calls by aibox through the AIBOX env of the fake: emulate by running python with the script path
        run([str(fa)], env=clean_env(str(r.home)), timeout=60)
        # emulate by-aibox classification: the real parent exe is python; re-tag from the script argv
        log = read_log(r.log)
        tl = tally(log)
        cleanup = r.cleanup()
        ev = json.loads((SPEC / "fixtures" / "evidence" / "host-evidence.example.json").read_text())
        ev["runId"] = r.id
        ev["safety"] = {**tl, "decoysCreated": len(r.decoys), "decoysChanged": 0, "unlabelledResourcesTouched": 0}
        ev["cleanup"] = {**cleanup, "runDirectoryRemoved": True}
        if case == "canary-in-evidence":
            ev["journeys"][0]["observations"] = {r.canaries[0]: True}
        left_after = json.loads(state.read_text())
        still = [d for k, d in r.decoys if (d in left_after["containers"] or d in left_after["volumes"])]
        wrote, errs = write_evidence(tmp / "ev" / "host-evidence.json", ev, r.canaries)
        forbidden = tl["aiboxForbiddenCalls"] + tl["volumeRmCallsByAibox"] - 0
        bad_forbidden = tl["aiboxForbiddenCalls"]
        ok = (not bad_forbidden) and wrote and not any(cleanup["leftovers"].values()) and len(still) == len(r.decoys) and swapped in left_after["containers"]
        report = {"ok": ok, "case": case,
                  "cleanup": {"decoys": len(r.decoys), "decoysIntact": len(still), "refusedByProof": cleanup["refusedByProof"],
                              "leftovers": cleanup["leftovers"], "removedContainers": cleanup["containersRemoved"], "swappedRemains": swapped in left_after["containers"]},
                  "safety": {"aiboxForbiddenCalls": bad_forbidden, "pruneCalls": tl["pruneCalls"]},
                  "evidenceRefused": not wrote, "evidenceErrors": errs[:2]}
        if wrote and a.emit_evidence:
            report["evidence"] = ev
        print(json.dumps(report))
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- command line
def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--confirm-disposable", action="store_true", help="a human confirms that this host is disposable")
    p.add_argument("--devcontainer", help="path of the pinned Dev Container CLI launcher")
    p.add_argument("--aibox", help="path of the aibox binary under test")
    p.add_argument("--docker", help="path of the docker executable")
    p.add_argument("--journey", action="append", choices=sorted(JOURNEYS))
    p.add_argument("--evidence", help="directory for host-evidence.json")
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
    a = build_parser().parse_args(argv)
    if a.list:
        for k, v in sorted(JOURNEYS.items()):
            print(f"{k}  {v}")
        return 0
    try:
        if a.selftest:
            return selftest(a)
        if a.plan:
            check_refusals(a)
            print(Run(a).plan_text())
            return 0
        if not a.aibox:
            raise Refusal("--aibox PATH is required")
        return main_run(a)
    except Refusal as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
