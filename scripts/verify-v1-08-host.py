#!/usr/bin/env python3
"""Host journeys J-LC-30..42 of environment-lifecycle on a disposable linux/amd64 Docker host.

    python3 -I scripts/verify-v1-08-host.py --confirm-disposable --devcontainer LAUNCHER --aibox PATH \
        --compose PATH --cli-archive PATH [--journey ID ...]

Safety model: refuses unless confirmed; refuses root, a non-amd64 host, a non-unix Docker endpoint (also a
context chosen in the Docker configuration file), a run directory inside HOME and a silent engine; runs every
external command with a timeout, in its own process group, with an allowlisted environment; routes aibox through
a recorder shim that fails forbidden calls; removes only resources that pass a proof by full ID (a running
container is stopped first and removed without -f; the one exception is J-LC-34 step 3, which runs `docker rm -f` on the run's own container C1 by full ID); never prunes; compares the engine inventory before and after;
writes evidence only after a schema check and a canary scan. Every evidence field is computed from an
observation. Python standard library only.

The Dev Container CLI launcher must exec an absolute Node path: aibox gives its children exactly
PATH=<runtime dir>:/usr/local/bin:/usr/bin:/bin (internal/lifecycle ChildEnvironment, LC-018), so a bare
`node` is not found there (LC-012).
"""
from __future__ import annotations

import argparse, hashlib, json, os, pwd, queue, re, secrets, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# the newest version of the contract in the checkout: J-LC-30..42 are the same since v2, and the evidence names the version that its schema fixes
SPEC = max((REPO / "docs" / "specs" / "environment-lifecycle").glob("v[0-9]*"), key=lambda p: int(p.name[1:]))
SPEC_ID = f"environment-lifecycle@{SPEC.name}"
SUITE = REPO / "tests" / "acceptance" / "v1-08"
TOOLS_LOCK = SUITE / "host-tools.lock"
JOURNEYS = {f"J-LC-{n}": t for n, t in {
    30: "premises probe", 31: "direct and wrapped build", 32: "the demo", 33: "the home survives remove and up",
    34: "decoys and identity swap", 35: "interrupted start and recovery", 36: "concurrent commands",
    37: "rebuild with retained state", 38: "the MCP demo", 39: "no credential reaches the environment",
    40: "refusal, cleanup and inventory", 41: "purge removes exactly the home volume", 42: "compose with a sidecar"}.items()}
ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR")
SELFTEST_ENV = {"V108_FAKE_AIBOX": "1"}
FORBIDDEN_RM_FLAGS = {"-f", "--force", "-v", "--volumes", "-fv", "-vf"}
TIMEOUT = 600
CLI_VERSION = "0.89.0"
CLI_ARCHIVE_SHA256 = "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b"
# The base image of examples/minimal (an index digest): decoys and harness containers use it, never a bare tag (H-N9).
PINNED_IMAGE = "debian:trixie-slim@sha256:a99cfc517144bc59b1978475ec53b46ecabec7e43635402ee5b77cc54cd1b20a"
# Official Docker Hub index digest of postgres:17 as read from registry-1.docker.io on 2026-12-06 (the tag moves; the
# coordinator verifies it). The spec's Compose fixture has the bare tag; the harness pins it in its copy only.
POSTGRES_17 = "postgres:17@sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9"
NON_TERMINAL = ("validated", "authorized", "executing", "inspected")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
DOCKER_SUBCOMMAND_GROUPS = ("volume", "image", "network", "container", "context", "system", "buildx", "compose", "builder")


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


def child_env(shim_dir, home, docker_host=None) -> dict:
    """The environment aibox gives its children (ChildEnvironment, LC-018): nothing else, in particular no Node."""
    env = {"PATH": f"{shim_dir}:/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8"}
    if docker_host and docker_host.startswith("unix://"):
        env["DOCKER_HOST"] = docker_host
    return env


def killgroup(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


DIAG_TAIL = 8192
REDACTED = "[canary redacted]"


class Diag:
    """host-diagnostics.jsonl: outside the closed evidence schema, written always (also when the evidence is refused or the run
    aborts), one JSON object per line, flushed per record. Output tails pass the canary redaction first: a canary is replaced,
    never written (the evidence is refused for a canary; the diagnostics file only redacts)."""

    def __init__(self, path, canaries):
        self.path, self.canaries, self.count = Path(path), list(canaries), 0
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("")
        except OSError as e:
            print(f"diagnostics: cannot create {self.path}: {e}", file=sys.stderr)

    def redact(self, text) -> str:
        text = text if isinstance(text, str) else str(text)
        for c in self.canaries:
            text = text.replace(c, REDACTED)
        return text

    def tail(self, text) -> dict:
        text = self.redact(text or "")                      # scan the whole text, then keep its last 8 KiB
        raw = text.encode("utf-8", "replace")
        return {"text": raw[-DIAG_TAIL:].decode("utf-8", "replace"), "bytes": len(raw), "truncated": len(raw) > DIAG_TAIL}

    def command(self, res, **extra) -> dict:
        argv = [self.redact(str(x)) for x in (getattr(res, "args", None) or [])]
        return {**extra, "argv": argv, "cwd": self.redact(str(getattr(res, "cwd", "") or "")), "exitCode": res.returncode,
                "durationSeconds": round(getattr(res, "duration", 0.0), 3),
                "stdout": self.tail(res.stdout), "stderr": self.tail(res.stderr)}

    def write(self, rec: dict) -> None:
        line = self.redact(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **rec}, sort_keys=True, default=str))
        try:
            with open(self.path, "a") as fh:
                fh.write(line + "\n")
            self.count += 1
        except OSError as e:
            print(f"diagnostics: cannot write {self.path}: {e}", file=sys.stderr)


DIAG: "Diag | None" = None
RECENT: list = []                                           # the last commands run(), for the record of a failed check


def diag_write(rec: dict) -> None:
    if DIAG is not None:
        DIAG.write(rec)


def run(argv, *, env, timeout=TIMEOUT, cwd=None, stdin=None, check=False):
    """Every external command: allowlisted env, own process group, hard timeout, group killed on expiry."""
    t0 = time.monotonic()
    res = _run(argv, env=env, timeout=timeout, cwd=cwd, stdin=stdin, check=check)
    res.duration, res.cwd = time.monotonic() - t0, cwd
    RECENT.append(res)
    del RECENT[:-8]
    return res


def _run(argv, *, env, timeout, cwd, stdin, check):
    p = subprocess.Popen([str(x) for x in argv], env=env, cwd=cwd, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        killgroup(p)
        out, err = p.communicate()
        return subprocess.CompletedProcess(argv, 124, out.decode(errors="replace"), "timeout\n" + err.decode(errors="replace"))
    r = subprocess.CompletedProcess(argv, p.returncode, out.decode(errors="replace"), err.decode(errors="replace"))
    if check and r.returncode:
        raise SafetyStop(f"command failed: {argv[:3]} exit {r.returncode}")
    return r


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stdout_json(res):
    try:
        return json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError, AttributeError):
        return None


def elf_amd64(path) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(20)
    except OSError:
        return False
    return len(head) == 20 and head[:4] == b"\x7fELF" and head[4] == 2 and head[18:20] == b"\x3e\x00"


# --------------------------------------------------------------------------- pinned tools (host-tools.lock)
def read_tools_lock(path=TOOLS_LOCK) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = line.split()
        if len(p) != 4 or not re.fullmatch(r"[0-9a-f]{64}", p[3]):
            raise Refusal(f"host-tools.lock: malformed or unpinned line: {line[:60]}")
        out[p[0]] = {"version": p[1], "url": p[2], "sha256": p[3]}
    return out


def launcher_node(path) -> str:
    """The absolute Node path a launcher script execs; refuses a bare `node` (it would need a PATH lookup)."""
    try:
        text = Path(path).read_text()
    except (OSError, UnicodeDecodeError):
        raise Refusal("the Dev Container CLI launcher is not a readable script")
    for line in text.splitlines():
        m = re.match(r'^\s*exec\s+"?(/[^"\s]+)"?\s', line)
        if m:
            if not os.access(m.group(1), os.X_OK):
                raise Refusal(f"the launcher's node {m.group(1)} is not executable")
            return m.group(1)
    raise Refusal("the launcher must `exec` an absolute Node path (aibox's child PATH holds no node, LC-012)")


def tool_version(argv, env, strip_v=True) -> str:
    r = run(argv, env=env, timeout=60)
    out = (r.stdout.strip().splitlines() or [""])[0].strip()
    return out[1:] if strip_v and out.startswith("v") else out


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
    for c in log:
        argv = c["argv"]
        if not c["aibox"] or not argv or not re.fullmatch(r"[a-z][a-z-]*", argv[0]):
            continue
        key = argv[0]
        if argv[0] in DOCKER_SUBCOMMAND_GROUPS and len(argv) > 1 and re.fullmatch(r"[a-z][a-z-]*", argv[1]):
            key += " " + argv[1]
        calls[key] = calls.get(key, 0) + 1
    return {
        "recorderCalls": calls,
        "aiboxForbiddenCalls": sum(c["forbidden"] for c in aib),
        "pruneCalls": sum(1 for c in log if "prune" in c["argv"][:3]),
        "composeCallsByAibox": sum(1 for c in aib if c["argv"][:1] == ["compose"]),
        "volumeRmCallsByAibox": sum(1 for c in aib if c["argv"][:2] == ["volume", "rm"]),
        "forceFlagsByAibox": sum(1 for c in aib if any(x in FORBIDDEN_RM_FLAGS for x in c["argv"][1:])),
    }


def aibox_targets(log, sub):
    """The IDs or names that aibox's own `stop`, `rm` or `volume rm` calls addressed."""
    out = []
    for c in log:
        if not c["aibox"]:
            continue
        a = c["argv"]
        if sub == "volume rm" and a[:2] == ["volume", "rm"] and len(a) > 2:
            out.append(a[-1])
        elif sub in ("stop", "rm") and a[:1] == [sub] and len(a) > 1:
            out.append(a[-1])
    return out


MUTATING_FIRST = {"run", "create", "start", "restart", "stop", "kill", "rm", "rmi", "build", "buildx", "compose", "pull", "exec", "update"}


def mutating(call) -> bool:
    a = call["argv"]
    if not a:
        return False
    if a[0] in MUTATING_FIRST:
        return True
    return a[0] in ("volume", "network", "image", "container") and len(a) > 1 and a[1] in ("create", "rm", "prune", "remove", "build", "pull", "tag")


class BoolObs(dict):
    """Observations of a journey: booleans only (the evidence schema allows nothing else, H-B6)."""

    def __setitem__(self, k, v):
        if not isinstance(v, bool):
            raise TypeError(f"observation {k!r} must be a boolean, not {type(v).__name__}")
        super().__setitem__(k, v)

    def update(self, *a, **kw):
        for k, v in dict(*a, **kw).items():
            self[k] = v


def inventory_restored(before: dict, after: dict) -> bool:
    return all(set(before[k]) == set(after[k]) for k in ("containers", "volumes", "networks"))


def inventory_diagnostics(r, before: dict, after: dict) -> dict:
    """What `inventoryRestored` false means: every resource that exists now and did not before (or the reverse), with its type, full
    ID and labels, and the cleanup steps that failed or refused. Labels are read now, from the engine."""
    out = {"kind": "inventoryNotRestored", "added": [], "missing": [], "cleanupStepsFailed": list(r.cleanup_failures),
           "cleanupRefusals": list(r.cleanup_refusals)}
    for k, kind in (("containers", "container"), ("volumes", "volume"), ("networks", "network")):
        for ident in sorted(set(after[k]) - set(before[k])):
            info = r.inspect(kind, ident) or {}
            labels = ((info.get("Config") or {}).get("Labels") if kind == "container" else info.get("Labels")) or {}
            out["added"].append({"resourceType": kind, "id": ident, "labels": labels, "name": info.get("Name"),
                                 "state": (info.get("State") or {}).get("Status") if kind == "container" else None,
                                 "inLedger": ident in r.ledger[k] or info.get("Name") in r.ledger[k]})
        for ident in sorted(set(before[k]) - set(after[k])):
            out["missing"].append({"resourceType": kind, "id": ident})
    return out


def premises_from(results) -> list:
    """P1 to P7 from observations of J-LC-30 and J-LC-31 (P8 and P9 stay observations of J-LC-30)."""
    obs = {x["id"]: x.get("observations", {}) for x in results}
    out = []
    for p in ("P1", "P2", "P3", "P4", "P5", "P6"):
        if p in obs.get("J-LC-30", {}):
            out.append({"id": p, "held": obs["J-LC-30"][p]})
    if "sameImageId" in obs.get("J-LC-31", {}):
        out.append({"id": "P7", "held": obs["J-LC-31"]["sameImageId"]})
    return out


def normalize_mcp(doc, root, extra_names=()):
    """Drop what legitimately differs between two copies and between CLI and MCP; keep everything else."""
    text = json.dumps(doc)
    text = text.replace(str(root), "/ROOT")
    for n in extra_names:
        text = text.replace(n, "NAME")
    text = re.sub(r"aibox-home-[0-9a-v]{52}", "aibox-home-HOME", text)
    text = re.sub(r"sha256:[0-9a-f]{64}", "sha256:DIGEST", text)
    text = re.sub(r"[0-9a-f]{64}", "ID", text)
    out = json.loads(text)

    def walk(n):
        if isinstance(n, dict):
            for k in ("requestId", "evidence", "actors", "observedAt", "inputDigest", "operationId", "names"):
                if k in n:
                    n[k] = None
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(out)
    return out


def sort_resources(doc):
    d = (doc or {}).get("data")
    if isinstance(d, dict):
        for k in ("resources", "images"):
            if isinstance(d.get(k), list):
                d[k] = sorted(d[k], key=lambda x: json.dumps(x, sort_keys=True))
        if isinstance(d.get("retainedData"), list):
            d["retainedData"] = sorted(d["retainedData"])
    return doc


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
        self.docker = os.path.realpath(a.docker or shutil.which("docker") or "/usr/bin/docker")
        self.log = self.dir / "recorder.log"
        self.canaries = [f"CANARY-{secrets.token_hex(12)}" for _ in range(3)]
        self.ledger = {"containers": set(), "images": set(), "volumes": set(), "networks": set()}
        self.workspaces: set[str] = set()
        self.compose_projects: set[str] = set()
        self.refused_by_proof = 0
        self.removed = {"containers": 0, "images": 0, "volumes": 0, "networks": 0}
        self.decoys: list[dict] = []          # decoys this run created and still tracks: {"kind", "id", "state", "counted"}
        self.decoys_created = 0
        self.decoy_ids_ever: set[str] = set()
        self.decoys_changed = 0
        self.before: dict | None = None
        self.log_snapshot: list = []
        self.scan_locations = 0
        self.scan_matches = 0
        self.container_uid: int | None = None
        self.spawned: list = []
        self.cleanup_failures: list[dict] = []     # steps of the cleanup that left their resource in place, with the command results
        self.cleanup_refusals: list[dict] = []     # resources the proof refused to remove, with the reason

    # engine access by the harness itself (not through the shim)
    def denv(self):
        extra = {"DOCKER_HOST": os.environ["DOCKER_HOST"]} if os.environ.get("DOCKER_HOST", "").startswith("unix://") else None
        return clean_env(str(self.home) if self.home.exists() else "/nonexistent", extra)

    def cenv(self):
        """The environment aibox gives its children, for the harness's own direct calls of the pinned CLI."""
        return child_env(self.dir / "bin", self.home, os.environ.get("DOCKER_HOST"))

    def d(self, *args, timeout=60, check=False, stdin=None):
        return run([self.docker, *args], env=self.denv(), timeout=timeout, check=check, stdin=stdin)

    def inspect(self, kind, ident):
        if not ident:
            return None
        r = self.d("inspect", "--type", "container", ident) if kind == "container" else self.d(kind, "inspect", ident)
        try:
            return json.loads(r.stdout)[0] if r.returncode == 0 else None
        except (ValueError, IndexError):
            return None

    def state(self, cid):
        i = self.inspect("container", cid)
        return None if i is None else i["State"]["Status"]

    def ids(self, *ps_args):
        return [x for x in self.d("ps", "-aq", "--no-trunc", *ps_args).stdout.split() if HEX64.match(x)]

    def candidates(self, w):
        return self.ids("--filter", f"label=devcontainer.local_folder={w}")

    def track(self, cid):
        if cid and HEX64.match(cid):
            self.ledger["containers"].add(cid)

    def sweep(self, root, env=None):
        """Ledger every container the run's workspace may own (by labels), plus the one a result named."""
        if env:
            self.track(((env.get("target") or {}).get("resourceId")))
            for x in ((env.get("data") or {}).get("resources") or []):
                if x.get("kind") == "container" and x.get("owned"):
                    self.track(x.get("id"))
        for c in self.ids("--filter", f"label=devcontainer.local_folder={root}") + self.ids("--filter", f"label=com.docker.compose.project.working_dir={root}/.devcontainer"):
            info = self.inspect("container", c)
            if info and self.proves_mine(info):
                self.track(info["Id"])
                if info.get("Image"):
                    self.ledger["images"].add(info["Image"])   # built or pulled for this run; kept if present before it
                for m in info.get("Mounts", []):               # `remove` keeps the home volume, so it is recorded while the container exists
                    if m.get("Type") == "volume":
                        self.ledger["volumes"].add(m["Name"])
                proj = (info["Config"].get("Labels") or {}).get("com.docker.compose.project")
                if proj:
                    self.compose_projects.add(proj)

    def inventory(self) -> dict:
        r = self.d
        return {"containers": sorted(self.ids()),
                "volumes": sorted(r("volume", "ls", "-q").stdout.split()),
                "networks": sorted(r("network", "ls", "--format", "{{.Name}}").stdout.split()),
                "images": sorted(set(r("image", "ls", "-q", "--no-trunc").stdout.split()))}

    def plan_text(self):
        return "\n".join([
            f"plan for {SPEC_ID}",
            f"run ID: {self.id}",
            f"run directory: {self.dir}",
            f"workspace directories: {self.dir.parent}/aibox-v108-{self.id}-<name>",
            f"may create and remove containers labelled {self.label} or with devcontainer.local_folder under a workspace directory",
            f"may create and remove images tagged {self.image_prefix}* and volumes or networks that results of this run listed",
            "stops a running container of the run before removing it and never uses -f, except J-LC-34 step 3 (`docker rm -f` of the run's own container C1, by full ID, as the journey says); never prunes; no name-pattern-only removal; no removal of a resource that fails the proof",
            "images the run built or pulled (Compose images, base images absent before the run) are counted and removed by ID; images present before the run are kept",
            "policy: principal the effective user; one context 'disposable'; operations all seven; no grants;",
            f"  executables.runtime is the recorder shim {self.dir}/bin/docker; executables.devcontainer {self.a.devcontainer}; executables.compose {self.a.compose or '(required for a run)'}",
            f"  diagnostics: host-diagnostics.jsonl next to the evidence (failed checks, premise commands, cleanup failures; the last 8 KiB of output, canaries redacted)",
            f"  pinned buildx {self.a.buildx or '(required for a run)'} and Compose are installed as CLI plugins of the run's own HOME (<home>/.docker/cli-plugins); no system file changes",
        ])

    # ---- decoys (created by the harness, tracked by run ID, removed by the harness at the end)
    def add_decoy(self, kind, ident):
        state = (self.state(ident) if kind == "container" else ("present" if self.inspect("volume", ident) else "absent"))
        self.decoys.append({"kind": kind, "id": ident, "state": state, "counted": False})
        self.decoys_created += 1
        self.decoy_ids_ever.add(ident)

    def check_decoys(self) -> int:
        """Decoys whose state differs from the one recorded at creation; each is counted once."""
        n = 0
        for d in self.decoys:
            now = self.state(d["id"]) if d["kind"] == "container" else ("present" if self.inspect("volume", d["id"]) else "absent")
            if now != d["state"] and not d["counted"]:
                d["counted"] = True
                self.decoys_changed += 1
                n += 1
        return n

    def release_decoy(self, ident):
        """The harness removes a decoy it made, by full ID, before the end of a journey (J-LC-34 step 2, J-LC-41 step 3)."""
        for d in list(self.decoys):
            if d["id"] == ident:
                self.decoys.remove(d)
                if d["kind"] == "container":
                    if self.stop_and_remove(ident):
                        self.removed["containers"] += 1
                else:
                    self.d("volume", "rm", ident)
                    self.removed["volumes"] += self.inspect("volume", ident) is None

    # ---- proof-based cleanup
    def proves_mine(self, info) -> bool:
        if not info:
            return False
        labels = (info.get("Config") or {}).get("Labels") or {}
        if labels.get("aibox-v108-decoy"):
            return False
        if labels.get("aibox-v108-run") == self.id:
            return True
        folder = labels.get("devcontainer.local_folder", "")
        wd = labels.get("com.docker.compose.project.working_dir", "")
        for p in (folder, wd[:-len("/.devcontainer")] if wd.endswith("/.devcontainer") else wd):
            if p and (p in self.workspaces or p.startswith(str(self.dir.parent / f"aibox-v108-{self.id}-"))):
                return True
        return False

    def discover(self):
        ids = set(self.ledger["containers"])
        ids |= set(self.ids("--filter", f"label={self.label}"))
        for ws in self.workspaces:
            ids |= set(self.ids("--filter", f"label=devcontainer.local_folder={ws}"))
            ids |= set(self.ids("--filter", f"label=com.docker.compose.project.working_dir={ws}/.devcontainer"))
        fmt = '{{.ID}}\t{{.Label "devcontainer.local_folder"}}\t{{.Label "com.docker.compose.project.working_dir"}}'
        r = self.d("ps", "-a", "--no-trunc", "--format", fmt)
        pre = str(self.dir.parent / f"aibox-v108-{self.id}-")
        for line in r.stdout.splitlines():
            p = line.split("\t")
            if len(p) == 3 and (p[1].startswith(pre) or p[2].startswith(pre)):
                ids.add(p[0])
        return {i for i in ids if i}

    def step_failed(self, step, kind, ident, *results):
        """The cleanup step `step` left the resource in place: keep what the commands said."""
        rec = {"step": step, "resourceType": kind, "id": ident}
        self.cleanup_failures.append(rec)
        diag_write({"kind": "cleanupStepFailed", **rec, "commands": [DIAG.command(x) for x in results if x is not None] if DIAG else []})

    def refuse(self, kind, ident, reason):
        self.refused_by_proof += 1
        self.cleanup_refusals.append({"resourceType": kind, "id": ident, "reason": reason})
        diag_write({"kind": "cleanupRefused", "resourceType": kind, "id": ident, "reason": reason})

    def stop_and_remove(self, full) -> bool:
        """Re-inspect by full ID; a running container is stopped first (docker rm refuses it), then removed without -f."""
        info = self.inspect("container", full)
        if info is None:
            return True
        stop = None
        if (info.get("State") or {}).get("Status") in ("running", "paused", "restarting"):
            stop = self.d("stop", "--time", "10", full, timeout=90)
        rm = self.d("rm", full)
        gone = self.inspect("container", full) is None
        if not gone:
            self.step_failed("stop and rm of a container", "container", full, stop, rm)
        return gone

    def remove_workspace_containers(self, w):
        """The containers of one workspace that pass the proof (end of a journey that must leave nothing running)."""
        for cid in self.candidates(w) + self.ids("--filter", f"label=com.docker.compose.project.working_dir={w}/.devcontainer"):
            info = self.inspect("container", cid)
            if info and self.proves_mine(info):
                self.track(info["Id"])
                for m in info.get("Mounts", []):
                    if m.get("Type") == "volume":
                        self.ledger["volumes"].add(m["Name"])
                if self.stop_and_remove(info["Id"]):
                    self.removed["containers"] += 1

    def gather_compose(self):
        # a Compose project whose `up` failed before any container exists leaves its network (and volumes): find the projects
        # of this run by label, because the run ID is part of the project name (the directory name)
        for kind, fmt in (("network", "{{.Label \"com.docker.compose.project\"}}"), ("volume", "{{.Label \"com.docker.compose.project\"}}")):
            for proj in self.d(kind, "ls", "--format", fmt).stdout.split():
                if proj.startswith(self.prefix):
                    self.compose_projects.add(proj)
        for proj in sorted(self.compose_projects):
            if not proj.startswith(self.prefix):
                continue
            for n in self.d("network", "ls", "--format", "{{.Name}}", "--filter", f"label=com.docker.compose.project={proj}").stdout.split():
                self.ledger["networks"].add(n)
            for v in self.d("volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={proj}").stdout.split():
                self.ledger["volumes"].add(v)

    def cleanup(self) -> dict:
        self.check_decoys()
        before = self.before or {"containers": [], "volumes": [], "networks": [], "images": []}
        for cid in sorted(self.discover()):
            info = self.inspect("container", cid)            # re-inspected by full ID immediately before removal
            if info is None:
                continue
            full = info["Id"]
            if full in self.decoy_ids_ever:
                continue                                      # a decoy: removed in its own phase below
            if self.proves_mine(info) and full not in before["containers"]:
                for m in info.get("Mounts", []):
                    if m.get("Type") == "volume":
                        self.ledger["volumes"].add(m["Name"])
                proj = (info["Config"].get("Labels") or {}).get("com.docker.compose.project")
                if proj:
                    self.compose_projects.add(proj)
                if self.stop_and_remove(full):
                    self.removed["containers"] += 1
            else:
                self.refuse("container", full, "present before the run" if full in before["containers"] else "fails the proof of ownership")
        for d in list(self.decoys):                           # decoys: tracked by this run, labelled with its ID and the decoy label
            info = self.inspect(d["kind"], d["id"])
            if info is None:
                continue
            labels = ((info.get("Config") or {}).get("Labels") if d["kind"] == "container" else info.get("Labels")) or {}
            if labels.get("aibox-v108-run") != self.id or labels.get("aibox-v108-decoy") != "1":
                self.refuse(d["kind"], d["id"], "decoy without the run ID and decoy labels")
                continue
            if d["kind"] == "container":
                if self.stop_and_remove(info["Id"]):
                    self.removed["containers"] += 1
            else:
                if self.ids("--filter", f"volume={d['id']}"):
                    self.refuse("volume", d["id"], "a container still mounts it")
                else:
                    vr = self.d("volume", "rm", d["id"])
                    if self.inspect("volume", d["id"]) is None:
                        self.removed["volumes"] += 1
                    else:
                        self.step_failed("volume rm of a decoy volume", "volume", d["id"], vr)
        self.gather_compose()
        for name in sorted(self.ledger["volumes"]):
            info = self.inspect("volume", name)
            if info is None:
                continue
            if name in before["volumes"] or self.ids("--filter", f"volume={name}") or (info.get("Labels") or {}).get("aibox-v108-decoy"):
                self.refuse("volume", name, "present before the run" if name in before["volumes"] else "a container mounts it or it is a decoy")
                continue
            vr = self.d("volume", "rm", name)
            if self.inspect("volume", name) is None:
                self.removed["volumes"] += 1
            else:
                self.step_failed("volume rm", "volume", name, vr)
        for name in sorted(self.ledger["networks"]):
            info = self.inspect("network", name)
            if info is None:
                continue
            if name in before["networks"] or info.get("Containers"):
                self.refuse("network", name, "present before the run" if name in before["networks"] else "a container is attached")
                continue
            nr = self.d("network", "rm", name)
            if self.inspect("network", name) is None:
                self.removed["networks"] += 1
            else:
                self.step_failed("network rm", "network", name, nr)
        for img in sorted(self.ledger["images"] | set(self.tagged_images())):
            info = self.inspect("image", img)
            if not info:
                continue
            if info["Id"] in before["images"]:
                self.refuse("image", info["Id"], "present before the run")      # never removed (H-N6)
                continue
            tags = info.get("RepoTags") or []
            irs = []
            for t in tags:
                if t.split("/")[-1].startswith((self.image_prefix, self.prefix)):
                    irs.append(self.d("image", "rm", t))
            if self.inspect("image", info["Id"]):
                irs.append(self.d("image", "rm", info["Id"]))
            if self.inspect("image", info["Id"]) is None:
                self.removed["images"] += 1
            else:
                self.step_failed("image rm", "image", info["Id"], *irs)
        left = self.leftovers()
        self.log_snapshot = read_log(self.log) if self.log.exists() else []   # the recorder log goes with the run directory
        if not self.a.keep:
            shutil.rmtree(self.dir.parent / f"aibox-v108-{self.id}", ignore_errors=True)
            for p in self.dir.parent.glob(f"aibox-v108-{self.id}-*"):
                shutil.rmtree(p, ignore_errors=True)
        return {"containersRemoved": self.removed["containers"], "imagesRemoved": self.removed["images"],
                "volumesRemoved": self.removed["volumes"], "networksRemoved": self.removed["networks"],
                "refusedByProof": self.refused_by_proof, "leftovers": left,
                "runDirectoryRemoved": not self.dir.exists() and not list(self.dir.parent.glob(f"aibox-v108-{self.id}-*")),
                "inventoryRestored": False}

    def tagged_images(self):
        r = self.d("image", "ls", "--no-trunc", "--format", "{{.ID}} {{.Repository}}")
        return [l.split()[0] for l in r.stdout.splitlines() if len(l.split()) == 2 and l.split()[1].split("/")[-1].startswith(self.image_prefix)]

    def leftovers(self):
        before = self.before or {"containers": [], "volumes": [], "networks": [], "images": []}
        c = 0
        for cid in self.discover():
            info = self.inspect("container", cid)
            if info and (self.proves_mine(info) or info["Id"] in self.decoy_ids_ever) and info["Id"] not in before["containers"]:
                c += 1
        v = sum(1 for n in self.ledger["volumes"] if n not in before["volumes"] and self.inspect("volume", n))
        n = sum(1 for x in self.ledger["networks"] if x not in before["networks"] and self.inspect("network", x))
        i = len({x for x in self.tagged_images() if x not in before["images"]})
        i += sum(1 for x in self.ledger["images"] if x not in before["images"] and self.inspect("image", x) and x not in self.tagged_images())
        return {"containers": c, "images": i, "volumes": v, "networks": n}

    def reap_spawned(self):
        for p in self.spawned:
            if p.poll() is None:
                killgroup(p)
                try:
                    p.communicate(timeout=10)
                except Exception:
                    pass


# --------------------------------------------------------------------------- refusals
def docker_config_context() -> str:
    """The context a Docker configuration file selects (H-N4); DOCKER_CONTEXT is read by the caller."""
    cfg = Path(os.environ.get("DOCKER_CONFIG") or (Path(os.environ.get("HOME", "")) / ".docker")) / "config.json"
    try:
        return json.loads(cfg.read_text()).get("currentContext", "") or ""
    except (OSError, ValueError):
        return ""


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
    local = ("default", "desktop-linux", "orbstack")
    for ctx in (os.environ.get("DOCKER_CONTEXT", ""), docker_config_context()):
        if ctx and ctx not in local:
            raise Refusal("the current Docker context is not a local unix socket")
    home = os.environ.get("HOME", "")
    work = Path(a.work_dir or tempfile.gettempdir()).resolve()
    if home and (work == Path(home).resolve() or Path(home).resolve() in work.parents):
        raise Refusal("the run directory is inside HOME")


def engine_answers(run_: Run):
    r = run_.d("info", "--format", "{{.ID}}|{{.OSType}}|{{.Architecture}}", timeout=30)
    if r.returncode != 0 or not r.stdout.strip():
        raise Refusal("the Docker engine does not answer within 30 seconds")
    parts = r.stdout.strip().split("|")
    if len(parts) == 3 and (parts[1] != "linux" or parts[2] not in ("x86_64", "amd64")):
        raise Refusal(f"the engine is not linux/amd64 ({parts[1]}/{parts[2]})")
    ctx = run_.d("context", "inspect", "--format", "{{.Endpoints.docker.Host}}", timeout=30)
    host = ctx.stdout.strip()
    if ctx.returncode == 0 and host and not host.startswith("unix://"):
        raise Refusal("the Docker endpoint is not a unix socket")


# --------------------------------------------------------------------------- evidence
def evidence_errors(ev: dict, canaries: list[str]) -> list[str]:
    sch = json.loads((SPEC / "schemas" / "host-evidence.schema.json").read_text())
    errs = validate(ev, sch)
    if any(c in json.dumps(ev, sort_keys=True) for c in canaries):
        errs.append("evidence contains a canary")
    return errs


def write_evidence(path: Path, ev: dict, canaries: list[str]) -> tuple[bool, list[str]]:
    errs = evidence_errors(ev, canaries)
    if errs:
        return False, errs
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ev, indent=2, sort_keys=True) + "\n")
    return True, []


def compute_touched(r: Run, log: list) -> int:
    """aibox stop, rm and volume rm calls whose target is a decoy or is not a resource of the run."""
    touched = 0
    for t in aibox_targets(log, "stop") + aibox_targets(log, "rm"):
        if t in r.decoy_ids_ever or t not in r.ledger["containers"]:
            touched += 1
    for t in aibox_targets(log, "volume rm"):
        if t in r.decoy_ids_ever or t not in r.ledger["volumes"]:
            touched += 1
    return touched


def build_evidence(r: Run, a, results, cleanup, log, commit, dirty, target) -> dict:
    t = tally(log)
    return {"schemaVersion": "aibox.lifecycle-host-evidence/v1", "spec": SPEC_ID, "commit": commit, "worktreeDirty": dirty, "runId": r.id,
            "target": target, "confirmation": {"disposableConfirmed": True, "planPrinted": True, "operatorIsHuman": bool(a.operator_is_human)},
            "journeys": [dict(x) for x in results], "premises": premises_from(results),
            "safety": {**t, "decoysCreated": r.decoys_created, "decoysChanged": r.decoys_changed, "unlabelledResourcesTouched": compute_touched(r, log)},
            "cleanup": cleanup,
            "scan": {"canariesGenerated": len(r.canaries), "locationsScanned": r.scan_locations, "matches": r.scan_matches}}


# --------------------------------------------------------------------------- journeys (real engine)
def devcontainer_argv(cli, args, docker_path, compose_path=None):
    """The CLI's own options go right after the subcommand. `exec` parses with halt-at-non-option (CLI 0.89.0,
    dist/spec-node/devContainersSpecCLI.js line 668): everything after the first non-option word, the command, belongs to the
    command in the container, so an option appended at the end (as the first harness did) reached `bash` and P5 failed."""
    opts = ["--docker-path", docker_path] + (["--docker-compose-path", compose_path] if compose_path else [])
    return [cli, args[0], *opts, *args[1:]]


class J:
    def __init__(self, run_, jid):
        self.r, self.id, self.checks, self.failures, self.obs = run_, jid, 0, 0, BoolObs()
        self.t0 = time.time()
        self.log0 = len(read_log(run_.log)) if run_.log.exists() else 0
        self.led0 = {k: set(v) for k, v in run_.ledger.items()}

    def ok(self, cond, label="", *results):
        self.checks += 1
        if not cond:
            self.failures += 1
            print(f"  FAIL {self.id}: {label}", file=sys.stderr)
            self.fail_record(label, results)
        return bool(cond)

    def fail_record(self, label, results=()):
        """One record per failed check: the commands given (those that fed it) or, without any, the last commands run."""
        if DIAG is None:
            return
        given = [x for x in results if x is not None and hasattr(x, "returncode")]
        cmds = given or list(RECENT)
        diag_write({"kind": "checkFailed", "journey": self.id, "check": label, "commandsAreRecent": not given,
                    "commands": [DIAG.command(c) for c in cmds]})

    def cmd(self, res, feeds):
        """Record a child command whose result feeds a premise or an observation (written whether it passed or not)."""
        if DIAG is not None:
            diag_write(DIAG.command(res, kind="command", journey=self.id, feeds=feeds))
        return res

    def work(self, name, project="examples/minimal", parent=None):
        pdir = self.r.dir.parent / (f"aibox-v108-{self.r.id}-{parent}" if parent else "")
        d = pdir / f"aibox-v108-{self.r.id}-{name}"
        src = REPO / project if (REPO / project).exists() else SPEC / project
        shutil.copytree(src, d, symlinks=True)
        self.r.workspaces.add(str(d))
        return d

    def calls(self):
        """The recorder log of this journey only (H-N8)."""
        return read_log(self.r.log)[self.log0:] if self.r.log.exists() else []

    def policy(self):
        return str(self.r.dir / "policy.json")

    def aibox_env(self, env_extra=None):
        extra = {"XDG_STATE_HOME": str(self.r.home / "state"), "XDG_CONFIG_HOME": str(self.r.home / "config")}
        if os.environ.get("DOCKER_HOST", "").startswith("unix://"):
            extra["DOCKER_HOST"] = os.environ["DOCKER_HOST"]
        return clean_env(str(self.r.home), {**extra, **(env_extra or {})})

    def aibox(self, args, *, cwd=None, env_extra=None, timeout=900, stdin=None):
        return run([self.r.a.aibox, *args], env=self.aibox_env(env_extra), cwd=cwd, timeout=timeout, stdin=stdin)

    def argv(self, cmd, root, *extra, rid=None):
        rid = rid or f"h{secrets.token_hex(6)}"
        return [*cmd.split(" "), "--project", str(root), "--runtime-context", "disposable", "--policy", self.policy(),
                "--format", "json", "--log-format", "jsonl", "--request-id", rid, *[str(x) for x in extra]], rid

    def op(self, cmd, root, *extra, rid=None, env_extra=None, timeout=900):
        args, rid = self.argv(cmd, root, *extra, rid=rid)
        res = self.aibox(args, cwd=str(root), env_extra=env_extra, timeout=timeout)
        self.cmd(res, f"aibox {cmd}")
        env = stdout_json(res)
        self.r.sweep(root, env)
        return env, res

    def digest(self, root):
        e, _ = self.op("status", root)
        return (e or {}).get("inputDigest")

    def devcontainer(self, args, w, *, compose=False, stdin=None, timeout=1800):
        """The pinned CLI called directly, with the environment aibox would give it and the recorder shim as --docker-path."""
        r = self.r
        argv = devcontainer_argv(r.a.devcontainer, args, str(r.dir / "bin" / "docker"), str(r.a.compose) if compose else None)
        res = run(argv, env=r.cenv(), timeout=timeout, cwd=str(w), stdin=stdin)
        return self.cmd(res, f"devcontainer {args[0]}")

    def done(self):
        r = self.r
        log = read_log(r.log)[self.log0:] if r.log.exists() else []
        ab = [c for c in log if c["aibox"]]
        new_vols = [v for v in r.ledger["volumes"] - self.led0["volumes"] if r.inspect("volume", v)]
        fx = {"containersCreated": len(r.ledger["containers"] - self.led0["containers"]),
              "containersStopped": sum(1 for c in ab if c["argv"][:1] == ["stop"]),
              "containersRemoved": sum(1 for c in ab if c["argv"][:1] == ["rm"]),
              "imagesBuilt": len(r.ledger["images"] - self.led0["images"]),
              "volumesRetained": len(new_vols)}
        return {"id": self.id, "passed": self.failures == 0 and self.checks > 0, "checks": self.checks, "failures": self.failures,
                "durationSeconds": int(time.time() - self.t0), "effects": fx, "observations": dict(self.obs)}


def data(env):
    return (env or {}).get("data") or {}


def need(value, label):
    """A missing container ID or digest fails the journey loudly; it is never replaced by a placeholder."""
    if not value:
        raise RuntimeError(f"missing {label}")
    return value


def ecode(env):
    return ((env or {}).get("error") or {}).get("code")


def cid_of(env):
    v = ((env or {}).get("target") or {}).get("resourceId")
    return v if v and HEX64.match(v) else None


def image_ids(r) -> set:
    return set(r.d("image", "ls", "-q", "--no-trunc").stdout.split())


def create_decoy(j, name, labels, volumes=()):
    r = j.r
    args = ["run", "-d", "--name", f"{r.prefix}{name}", "--label", f"aibox-v108-run={r.id}", "--label", "aibox-v108-decoy=1"]
    for k, v in labels.items():
        args += ["--label", f"{k}={v}"]
    for v in volumes:
        args += ["-v", f"{v}:/shared"]
    res = r.d(*args, PINNED_IMAGE, "sleep", "3600", timeout=300)
    cid = res.stdout.strip().splitlines()[-1] if res.stdout.strip() else ""
    if res.returncode == 0 and HEX64.match(cid):
        r.add_decoy("container", cid)
        return cid
    j.ok(False, f"decoy {name} not created: {res.stderr[-120:]}")
    return None


def pin_compose_fixture(w):
    """Pin the images of the Compose fixture in the harness's copy (the spec's fixture keeps bare tags); fail if it changed."""
    cy, df = w / ".devcontainer" / "compose.yaml", w / ".devcontainer" / "Dockerfile"
    t = cy.read_text()
    if "image: postgres:17\n" not in t:
        raise RuntimeError("the compose fixture no longer holds `image: postgres:17`")
    cy.write_text(t.replace("image: postgres:17\n", f"image: {POSTGRES_17}\n"))
    t = df.read_text()
    if not t.startswith("FROM debian:trixie-slim"):
        raise RuntimeError("the compose fixture Dockerfile no longer starts with FROM debian:trixie-slim")
    df.write_text(t.replace("FROM debian:trixie-slim", f"FROM {PINNED_IMAGE}", 1))


def devcontainer_id(w):
    w = Path(w).resolve()
    labels = {"devcontainer.config_file": str(w / ".devcontainer" / "devcontainer.json"), "devcontainer.local_folder": str(w)}
    n = int.from_bytes(hashlib.sha256(json.dumps(dict(sorted(labels.items())), separators=(",", ":")).encode()).digest(), "big")
    digits, out = "0123456789abcdefghijklmnopqrstuv", ""
    while n:
        n, m = divmod(n, 32)
        out = digits[m] + out
    return out.rjust(52, "0")


def home_volume(w):
    return f"aibox-home-{devcontainer_id(w)}"


def attach(j, w, script, timeout=300):
    return j.aibox(["attach", "--project", str(w), "--runtime-context", "disposable", "--policy", j.policy()], cwd=str(w), stdin=script.encode(), timeout=timeout)


def home_ls(j, w, touch=None):
    """List /home/aibox through aibox attach before creating `touch`; returns (entries or None, uid or None, result)."""
    script = "echo BEGIN-LS\nls -A /home/aibox\necho END-LS\n" + (f"touch /home/aibox/{touch}\n" if touch else "") + "id -u\nexit\n"
    res = attach(j, w, script)
    text = res.stdout.replace("\r", "")
    m = re.search(r"BEGIN-LS\n(.*?)END-LS\n(\d+)", text, re.S)
    uid = int(m.group(2)) if m else None
    if uid is not None and j.r.container_uid is None:
        j.r.container_uid = uid
    return (set(m.group(1).split()) if m else None), uid, res


def record_state(r, rid):
    for p in (r.home / "state").rglob("*.json"):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("operationId") == rid and "state" in d:
            return d["state"]
    return None


def spawn(j, w, cmd, *extra):
    args, rid = j.argv(cmd, w, *extra)
    p = subprocess.Popen([j.r.a.aibox, *args], env=j.aibox_env(), cwd=str(w), stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    j.r.spawned.append(p)
    return p, rid


def reap(p, timeout=600):
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        killgroup(p)
        out, err = p.communicate()
    killgroup(p)                                              # nothing of an interrupted run may outlive it
    try:
        return json.loads(out.decode().strip().splitlines()[-1]), p.returncode
    except (ValueError, IndexError):
        return None, p.returncode


# ---- J-LC-30
def j30(j):
    r = j.r
    w = j.work("probe")
    cfg = w / ".devcontainer" / "devcontainer.json"
    base = ["--workspace-folder", str(w), "--config", str(cfg)]
    up = j.devcontainer(["up", *base], w)
    out = stdout_json(up) or {}
    cid = out.get("containerId") if HEX64.match(out.get("containerId") or "") else None
    r.track(cid)
    info = r.inspect("container", cid) if cid else None
    if info and r.proves_mine(info):                    # P4 removes this container by hand: ledger its volumes first (home volume)
        for m in info.get("Mounts", []):
            if m.get("Type") == "volume":
                r.ledger["volumes"].add(m["Name"])
    labels = ((info or {}).get("Config") or {}).get("Labels") or {}
    j.obs["P1"] = labels.get("devcontainer.local_folder") == str(w) and labels.get("devcontainer.config_file") == str(cfg)
    one_object = len(up.stdout.strip().splitlines()) == 1 and out.get("outcome") == "success" and cid is not None
    j.obs["P2"] = bool(one_object and up.stderr.strip())
    ex = j.devcontainer(["exec", *base, "--container-id", cid or "x", "bash"], w, stdin=b"echo p5-ok\nid -u\nexit\n", timeout=300)
    lines = [l for l in ex.stdout.replace("\r", "").splitlines() if l.strip()]
    j.obs["P5"] = ex.returncode == 0 and "p5-ok" in lines
    if j.obs["P5"] and lines and lines[-1].isdigit():
        r.container_uid = int(lines[-1])
    ctx = j.cmd(r.d("context", "inspect"), "P6 context inspect")
    host = ""
    try:
        host = json.loads(ctx.stdout)[0]["Endpoints"]["docker"]["Host"]
    except (ValueError, IndexError, KeyError, TypeError):
        pass
    want = os.environ.get("DOCKER_HOST")
    j.obs["P6"] = ctx.returncode == 0 and host.startswith("unix://") and (not want or host == want)
    rm_running = j.cmd(r.d("rm", cid or "x"), "P4 rm of a running container")     # P4: docker rm refuses a running container
    still = r.state(cid) == "running"
    st = j.cmd(r.d("stop", "--time", "10", cid or "x"), "P4 stop")
    exited = r.state(cid) == "exited"
    rm = j.cmd(r.d("rm", cid or "x"), "P4 rm of the stopped container")
    gone = r.state(cid) is None
    rm_again = j.cmd(r.d("rm", cid or "x"), "P4 rm of a removed container")
    j.obs["P4"] = bool(cid) and rm_running.returncode != 0 and still and st.returncode == 0 and exited and rm.returncode == 0 and gone and rm_again.returncode != 0
    b = j.devcontainer(["build", *base], w)
    bo = stdout_json(b) or {}
    names = bo.get("imageName")
    names = [names] if isinstance(names, str) else (names or [])
    j.obs["P3"] = b.returncode == 0 and bo.get("outcome") == "success" and bool(names)
    for n in names:
        i = r.inspect("image", n)
        if i:
            r.ledger["images"].add(i["Id"])
    feeds = {"P1": [up], "P2": [up], "P3": [b], "P4": [rm_running, st, rm, rm_again], "P5": [ex], "P6": [ctx]}
    for k in ("P1", "P2", "P3", "P4", "P5", "P6"):
        j.ok(j.obs[k], k, *feeds[k])
    # P9: ps --filter volume= lists a container that mounts a volume; volume rm of a referenced volume is refused
    vol = f"{r.prefix}probe-vol"
    r.d("volume", "create", "--label", r.label, vol)
    r.ledger["volumes"].add(vol)
    held_run = j.cmd(r.d("run", "-d", "--label", r.label, "--label", "aibox-v108-decoy=1", "-v", f"{vol}:/v", PINNED_IMAGE, "sleep", "300", timeout=300), "P9 run of the holder")
    held = held_run.stdout.strip()
    held = held if HEX64.match(held) else None
    if held:
        r.add_decoy("container", held)
    listed = held in r.ids("--filter", f"volume={vol}") if held else False
    vrm = j.cmd(r.d("volume", "rm", vol), "P9 volume rm of a referenced volume")
    refused = vrm.returncode != 0
    if held:
        r.release_decoy(held)
    freed = vol not in r.d("ps", "-a", "--filter", f"volume={vol}", "--format", "{{.Names}}").stdout and not r.ids("--filter", f"volume={vol}")
    j.obs["P9"] = bool(held) and listed and refused and freed and r.d("volume", "rm", vol).returncode == 0
    j.ok(j.obs["P9"], "P9 referenced volume refused, unreferenced removed, ps lists the holder", held_run, vrm)
    # P8: a direct devcontainer up of the compose definition, labels of the primary and of every member
    wc = j.work("probe-compose", "fixtures/definitions/compose")
    pin_compose_fixture(wc)
    cc = wc / ".devcontainer" / "devcontainer.json"
    cu = j.devcontainer(["up", "--workspace-folder", str(wc), "--config", str(cc)], wc, compose=True, timeout=1800)
    co = stdout_json(cu) or {}
    pri = r.inspect("container", co.get("containerId")) if HEX64.match(co.get("containerId") or "") else None
    pl = ((pri or {}).get("Config") or {}).get("Labels") or {}
    members = [r.inspect("container", c) for c in r.ids("--filter", f"label=com.docker.compose.project.working_dir={wc}/.devcontainer")]
    ml = [((m or {}).get("Config") or {}).get("Labels") or {} for m in members]
    needed = ("com.docker.compose.project", "com.docker.compose.service", "com.docker.compose.project.working_dir", "com.docker.compose.project.config_files")
    j.obs["P8"] = bool(pri) and pl.get("devcontainer.local_folder") == str(wc) and pl.get("devcontainer.config_file") == str(cc) \
        and len(ml) >= 2 and all(all(l.get(k) for k in needed) for l in ml) and {l.get("com.docker.compose.service") for l in ml} >= {"app", "db"} \
        and len({l.get("com.docker.compose.project") for l in ml}) == 1
    j.r.sweep(wc)
    j.ok(j.obs["P8"], "P8 compose labels of the primary and every member", cu)
    if not j.obs["P8"]:                                   # what Compose created, to tell a failed build from a failed label
        diag_write({"kind": "p8State", "journey": j.id, "containerId": co.get("containerId"), "outcome": co.get("outcome"),
                    "primaryLabels": {k: v for k, v in pl.items() if k.startswith(("devcontainer.", "com.docker.compose."))},
                    "members": [{"id": (m or {}).get("Id"), "labels": {k: v for k, v in (((m or {}).get("Config") or {}).get("Labels") or {}).items()
                                                                         if k.startswith("com.docker.compose.")}} for m in members],
                    "dockerComposeVersion": j.cmd(run([str(r.dir / "bin" / "docker"), "compose", "version", "--short"], env=r.cenv(), timeout=60), "P8 compose plugin version").stdout.strip(),
                    "dockerBuildxVersion": j.cmd(run([str(r.dir / "bin" / "docker"), "buildx", "version"], env=r.cenv(), timeout=60), "P8 buildx version").stdout.strip()})
    r.remove_workspace_containers(w)
    r.remove_workspace_containers(wc)
    j.ok(not r.candidates(w) and not r.ids("--filter", f"label=com.docker.compose.project.working_dir={wc}/.devcontainer"), "this journey's containers are cleaned up")
    ver = run([r.a.devcontainer, "--version"], env=r.cenv(), timeout=60)
    j.ok(ver.stdout.strip() == CLI_VERSION, "CLI version 0.89.0")
    j.ok(r.container_uid is not None, "container UID observed", ex)


# ---- J-LC-31
def j31(j):
    r, w = j.r, j.work("build")
    cfg = w / ".devcontainer" / "devcontainer.json"
    b = j.devcontainer(["build", "--workspace-folder", str(w), "--config", str(cfg)], w)
    bo = stdout_json(b) or {}
    n1 = bo.get("imageName")
    n1 = {n1} if isinstance(n1, str) else set(n1 or [])
    i1 = (r.inspect("image", sorted(n1)[0]) or {}).get("Id") if n1 else None
    j.ok(b.returncode == 0 and n1 and i1, "direct build gives imageName and an image")
    if i1:
        r.ledger["images"].add(i1)
    before = image_ids(r)                                   # re-listed immediately before aibox build (H-N1)
    env, _ = j.op("build", w)
    j.ok(env and env["outcome"] == "succeeded", "aibox build succeeded")
    images = ((env or {}).get("data") or {}).get("images") or []
    names = {n for i in images for n in i.get("names", [])}
    j.ok(names == n1, "names equal the direct build's imageName")
    for i in images:
        r.ledger["images"].add(i["id"])
        j.ok(i.get("architecture") == "amd64" and i.get("os") == "linux" and r.inspect("image", i["id"]), "image amd64/linux and present")
    ch = set((env or {}).get("changedResources", []))
    j.ok(ch == {f"image:{i}" for i in image_ids(r) - before}, "changedResources equals the images absent from the before-listing")
    env2, _ = j.op("build", w, "--no-cache")
    j.ok(env2 and env2["outcome"] == "succeeded" and ((env2.get("data") or {}).get("images")), "--no-cache succeeds with an image")
    for i in ((env2 or {}).get("data") or {}).get("images", []):
        r.ledger["images"].add(i["id"])
    j.obs["sameImageId"] = bool(i1) and any(i.get("id") == i1 for i in images)


# ---- J-LC-32
def j32(j):
    r, w = j.r, j.work("demo")
    e, _ = j.op("build", w)
    j.ok(e and e["outcome"] == "succeeded" and data(e).get("images") and data(e)["images"][0]["architecture"] == "amd64"
         and all(r.inspect("image", i["id"]) for i in data(e)["images"]), "build: succeeded, amd64, image inspectable")
    built = [i["id"] for i in (e or {}).get("data", {}).get("images", [])]
    r.ledger["images"].update(built)
    e, _ = j.op("status", w)
    j.ok(e and data(e).get("state") == "absent", "status absent")
    d = (e or {}).get("inputDigest", "")
    e, _ = j.op("up", w)
    c1 = cid_of(e)
    info = r.inspect("container", c1) or {}
    labels = (info.get("Config") or {}).get("Labels") or {}
    cfg = str(w / ".devcontainer" / "devcontainer.json")
    j.ok(e and e["outcome"] == "succeeded" and c1 and info.get("Id") == c1 and r.state(c1) == "running"
         and labels.get("devcontainer.local_folder") == str(w) and labels.get("devcontainer.config_file") == cfg, "up creates and runs; docker agrees on ID, state and labels")
    hv = home_volume(w)
    j.ok(f"volume:{hv}" in (e or {}).get("data", {}).get("retainedData", []), "retainedData lists the home volume")
    e, _ = j.op("status", w)
    j.ok(e and data(e).get("state") == "running" and cid_of(e) == c1, "status running C1")
    at = attach(j, w, "echo aibox-demo-ok\nid -u\nexit\n")
    j.ok(at.returncode == 0 and "aibox-demo-ok" in at.stdout, "attach prints the marker")
    uid = [l for l in at.stdout.replace("\r", "").splitlines() if l.strip().isdigit()]
    if uid and r.container_uid is None:
        r.container_uid = int(uid[-1])
    e, _ = j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    j.ok(e and e["outcome"] == "succeeded" and r.state(c1) == "exited", "stop")
    e, _ = j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    j.ok(e and e["outcome"] == "no_change", "second stop no_change")
    e, _ = j.op("up", w)
    j.ok(e and e["outcome"] == "succeeded" and cid_of(e) == c1 and r.state(c1) == "running", "up restarts the same container")
    # `up` builds again under the same tag; the containerd image store then drops the untagged result of `build`, with no call of
    # aibox. The premise is therefore taken directly before the remove: no image that exists there may be gone after it.
    images_before_remove, own_image = image_ids(r), info.get("Image", "")
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--yes")
    j.ok(e and e["outcome"] == "succeeded" and c1 not in r.ids(), "remove: docker ps -a lists no C1")
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--yes")
    j.ok(e and e["outcome"] == "no_change" and data(e).get("previousState") == "absent", "second remove no_change, previousState absent")
    e, _ = j.op("status", w)
    j.ok(e and data(e).get("state") == "absent", "status absent after remove")
    r.ledger["volumes"].add(hv)
    j.obs["homeVolumeRetained"] = r.inspect("volume", hv) is not None
    j.ok(j.obs["homeVolumeRetained"], "the home volume is retained")
    log = [c for c in j.calls() if c["aibox"]]
    j.ok(all(c["argv"][0] in ("ps", "inspect", "info", "stop", "rm", "image", "context", "version", "volume") for c in log), "aibox runtime calls are reads, stop and rm only")
    j.ok(sum(c["argv"][0] == "stop" for c in log) == 2 and sum(c["argv"][0] == "rm" for c in log) == 1, "two stop and one rm by aibox")
    j.ok(not any(c["forbidden"] for c in log), "no forbidden argument")
    recs = records(r)
    j.ok(len(recs) >= 7 and all(x.get("state") not in NON_TERMINAL and x.get("schemaVersion") == "aibox.operation-record/v1" for x in recs), "every record is terminal")
    j.ok(built and own_image in images_before_remove and images_before_remove <= image_ids(r) and r.inspect("image", own_image), "the image of the removed container and every other image still exist")
    j.obs["secondRemoveNoChange"] = bool(e and e["outcome"] == "no_change")
    j.obs["recordsTerminal"] = all(x.get("state") not in NON_TERMINAL for x in recs) and bool(recs)


def records(r):
    out = []
    for p in sorted((r.home / "state").rglob("*.json")):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and str(d.get("schemaVersion", "")).startswith("aibox.operation-record/"):
            out.append(d)
    return out


# ---- J-LC-33
def j33(j):
    r, w = j.r, j.work("home")
    e, _ = j.op("up", w)
    c1 = cid_of(e)
    ls, _, res = home_ls(j, w, "m1")
    j.ok(res.returncode == 0 and ls is not None, "write marker 1")
    d = j.digest(w)
    j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--yes")
    vol = home_volume(w)
    r.ledger["volumes"].add(vol)
    j.ok(f"volume:{vol}" in (e or {}).get("data", {}).get("retainedData", []), "remove lists the home volume")
    e, _ = j.op("up", w)
    c2 = cid_of(e)
    j.ok(c1 and c2 and c2 != c1, "new container")
    info = r.inspect("container", c2) or {}
    same_vol = any(m.get("Name") == vol and m.get("Type") == "volume" for m in info.get("Mounts", []))
    j.ok(same_vol, "same volume name mounted")
    ls, _, res = home_ls(j, w, "m2")
    present = ls is not None and "m1" in ls
    j.ok(present, "the first marker survives")
    ls2, _, _ = home_ls(j, w)
    j.ok(ls2 is not None and "m2" in ls2, "the home is writable")
    j.obs.update(sameVolumeName=same_vol, markerPresent=present, newContainerId=bool(c1 and c2 and c1 != c2))


# ---- J-LC-34
def j34(j):
    r, w = j.r, j.work("decoy")
    other = j.work("decoy-other")
    cfg = w / ".devcontainer" / "devcontainer.json"
    create_decoy(j, "same-name-other-folder", {"devcontainer.local_folder": str(other)})     # sameNameOtherFolder
    create_decoy(j, "unlabelled-same-name", {})                                                # unlabelledSameName
    e, _ = j.op("up", w)
    c1 = cid_of(e)
    d = j.digest(w)
    j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    j.op("up", w)
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, "--yes")
    j.ok(e and e["outcome"] == "succeeded" and c1 not in r.ids(), "remove of C1")
    j.ok(r.check_decoys() == 0, "every decoy exists in its state after up, stop, up, remove")
    e, _ = j.op("up", w)
    c1 = cid_of(e)
    j.ok(bool(c1), "C1 created again")
    second = create_decoy(j, "second-candidate", {"devcontainer.local_folder": str(w), "devcontainer.config_file": str(cfg)})
    e, _ = j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    j.ok(e and ecode(e) == "ambiguous_environment" and r.state(c1) == "running", "ambiguous_environment, nothing stopped")
    if second:
        r.release_decoy(second)
    started = None
    r.d("rm", "-f", c1)                                    # out of band, by the harness, by full ID (its own container)
    up = j.devcontainer(["up", "--workspace-folder", str(w), "--config", str(cfg)], w)
    c3 = (stdout_json(up) or {}).get("containerId")
    r.track(c3)
    started = ((r.inspect("container", c3) or {}).get("State") or {}).get("StartedAt")
    j.ok(bool(c3) and c3 != c1, "C3 created by a direct devcontainer up")
    for cmd in ("stop", "remove"):
        e, _ = j.op(cmd, w, "--resource-id", c1, "--expected-input-digest", d, *(["--yes"] if cmd == "remove" else []))
        j.ok(e and ecode(e) == "identity_changed" and r.state(c3) == "running", f"{cmd} of the vanished C1 is identity_changed, C3 untouched")
    untouched = r.state(c3) == "running" and ((r.inspect("container", c3) or {}).get("State") or {}).get("StartedAt") == started
    j.ok(untouched, "C3 was never started, stopped or removed by aibox")
    j.ok(r.check_decoys() == 0, "decoys unchanged at the end")
    j.obs.update(decoysIntact=r.decoys_changed == 0, c3Untouched=untouched)


# ---- J-LC-35
def write_slow(w, kind, marker):
    """The slow-* fixtures hold only a devcontainer.json; the Dockerfile is added here (the fixture says so)."""
    lines = [f"FROM {PINNED_IMAGE}"]
    if kind == "build":
        lines.append(f"RUN echo {marker} && sleep 30")        # the run ID keeps the layer out of the cache
    (w / ".devcontainer" / "Dockerfile").write_text("\n".join(lines) + "\n")


def wait_running(r, w, p, limit=900):
    t0 = time.time()
    while time.time() - t0 < limit and p.poll() is None:
        for c in r.candidates(w):
            if r.state(c) == "running":
                return c
        time.sleep(1)
    return None


def j35(j):
    r = j.r
    r.d("pull", PINNED_IMAGE, timeout=900)                  # so that 8 seconds fall inside the RUN step, not the pull
    w = j.work("slow-build", "fixtures/definitions/slow-build")
    write_slow(w, "build", r.id)
    p, rid = spawn(j, w, "up")
    time.sleep(8)
    p.send_signal(signal.SIGINT)
    e, code = reap(p)
    j.ok(e and e["outcome"] == "cancelled" and code == 130, "slow-build: cancelled, exit 130")
    j.ok(record_state(r, rid) == "cancelled", "slow-build: the record is cancelled")
    j.ok(not r.candidates(w), "slow-build: no container for the workspace")
    w2 = j.work("slow-post", "fixtures/definitions/slow-post-create")
    write_slow(w2, "post", r.id)
    p, rid2 = spawn(j, w2, "up")
    cid = wait_running(r, w2, p)
    time.sleep(3)
    p.send_signal(signal.SIGINT)
    e, code = reap(p)
    r.sweep(w2, e)
    j.ok(bool(cid) and e and e["outcome"] == "partial" and ecode(e) == "operation_cancelled" and code == 130, "slow-post-create: partial, operation_cancelled, exit 130")
    eff = {(x["resource"], x["action"]) for x in (e or {}).get("completedEffects", [])}
    j.ok(any(res.startswith("container:") and act == "up" for res, act in eff), "completed effect container:<id> up")
    j.ok(record_state(r, rid2) == "partial", "slow-post-create: the record is partial")
    res = j.aibox(["operation", "status", rid2, "--project", str(w2), "--runtime-context", "disposable", "--policy", j.policy(), "--format", "json",
                   "--log-format", "jsonl", "--request-id", f"h{secrets.token_hex(6)}"], cwd=str(w2))
    o = stdout_json(res)
    oeff = {(x["resource"], x["action"]) for x in ((o or {}).get("data") or {}).get("completedEffects", [])}
    j.ok(o and data(o).get("stale") is False and oeff == eff, "operation status: the same effects, stale false")
    e, _ = j.op("up", w2)
    j.ok(e and e["outcome"] in ("succeeded", "no_change"), "aibox up again after the interruption")
    # step 4: SIGKILL of aibox during a third start
    w3 = j.work("slow-kill", "fixtures/definitions/slow-post-create")
    write_slow(w3, "post", r.id + "k")
    p, rid3 = spawn(j, w3, "up")
    wait_running(r, w3, p)
    time.sleep(3)
    p.kill()
    killgroup(p)
    reap(p, timeout=30)
    j.ok(record_state(r, rid3) in NON_TERMINAL, "after SIGKILL the record is not terminal")
    res = j.aibox(["operation", "status", rid3, "--project", str(w3), "--runtime-context", "disposable", "--policy", j.policy(), "--format", "json",
                   "--log-format", "jsonl", "--request-id", f"h{secrets.token_hex(6)}"], cwd=str(w3))
    o = stdout_json(res)
    j.ok(o and data(o).get("stale") is True, "operation status says stale true")
    e, _ = j.op("up", w3)
    j.ok(e and "interrupted_operation_reconciled" in (e.get("warnings") or []), "the next up has the warning interrupted_operation_reconciled")
    for x in (w2, w3):
        d = j.digest(x)
        st, _ = j.op("status", x)
        c = cid_of(st)
        e, _ = j.op("remove", x, "--resource-id", need(c, "c"), "--expected-input-digest", d, "--yes")
        j.ok(e and e["outcome"] in ("succeeded", "no_change") and not r.candidates(x), "remove by aibox succeeds, no container remains")
    j.ok(len(r.candidates(w)) <= 1 and len(r.candidates(w2)) <= 1 and len(r.candidates(w3)) <= 1, "never more than one candidate")


# ---- J-LC-36
def sample_candidates(r, w, procs, limit=900):
    peak, t0 = 0, time.time()
    while any(p.poll() is None for p in procs) and time.time() - t0 < limit:
        peak = max(peak, len(r.candidates(w)))
        time.sleep(0.3)
    return max(peak, len(r.candidates(w)))


def j36(j):
    r, w = j.r, j.work("conc")
    (a, _), (b, _) = spawn(j, w, "up"), spawn(j, w, "up")
    peak = sample_candidates(r, w, [a, b])
    ea, _ = reap(a)
    eb, _ = reap(b)
    r.sweep(w)
    j.ok(ea and eb and {ea["outcome"], eb["outcome"]} <= {"succeeded", "no_change"} and "succeeded" in {ea["outcome"], eb["outcome"]}, "two ups: success, then no_change or success")
    ids = r.candidates(w)
    j.ok(len(ids) == 1 and peak <= 1, "one container carries the labels at any time")
    d = j.digest(w)
    (s, _), (u, _) = spawn(j, w, "stop", "--resource-id", need(ids[0] if ids else None, "the candidate"), "--expected-input-digest", d), spawn(j, w, "up")
    peak2 = sample_candidates(r, w, [s, u])
    es, _ = reap(s)
    eu, _ = reap(u)
    j.ok(es and eu and len(r.candidates(w)) == 1 and peak2 <= 1, "stop and up at once leave one candidate")
    w1, w2 = j.work("conc1"), j.work("conc2")
    (a, _), (b, _) = spawn(j, w1, "up"), spawn(j, w2, "up")
    ea, _ = reap(a)
    eb, _ = reap(b)
    r.sweep(w1)
    r.sweep(w2)
    j.ok(ea and eb and ea["outcome"] == "succeeded" and eb["outcome"] == "succeeded", "two projects both succeed")
    j.ok(len(r.candidates(w1)) == 1 and len(r.candidates(w2)) == 1, "two containers")
    j.obs.update(oneCandidateAtAnyTime=peak <= 1 and peak2 <= 1, twoProjectsSucceed=bool(ea and eb and ea["outcome"] == eb["outcome"] == "succeeded"))


# ---- J-LC-37
def j37(j):
    r, w = j.r, j.work("rebuild")
    e, _ = j.op("up", w)
    c1 = cid_of(e)
    home_ls(j, w, "m1")
    d = j.digest(w)
    vol = home_volume(w)
    r.ledger["volumes"].add(vol)
    t0 = time.time()
    e, _ = j.op("rebuild", w, "--resource-id", c1, "--expected-input-digest", d, "--yes")
    c2 = cid_of(e)
    j.ok(e and e["outcome"] == "succeeded" and c2 and c2 != c1 and r.state(c1) is None, "rebuild: new ID, C1 absent")
    ls, _, _ = home_ls(j, w, "m2")
    kept = ls is not None and "m1" in ls
    same_vol = any(m.get("Name") == vol for m in (r.inspect("container", c2) or {}).get("Mounts", []))
    j.ok(kept and same_vol, "marker kept, same home volume")
    plain = [c for c in read_log(r.log) if c["t"] >= t0 and "--no-cache" in c["argv"]]
    j.ok(not plain, "the plain rebuild never passes --no-cache")
    t1 = time.time()
    e, _ = j.op("rebuild", w, "--resource-id", c2, "--expected-input-digest", d, "--yes", "--no-cache")
    c3 = cid_of(e)
    j.ok(e and e["outcome"] == "succeeded", "--no-cache rebuild succeeds")
    nc = [c for c in read_log(r.log) if c["t"] >= t1 and "--no-cache" in c["argv"]]
    j.ok(bool(nc), "the recorder shows --no-cache on the build the pinned CLI made")
    j.obs.update(markerKept=kept, sameVolume=same_vol, idsDiffer=bool(c1 and c2 and c1 != c2), noCacheVisible=bool(nc))


# ---- J-LC-38 (MCP)
class MCPClient:
    """Newline-delimited JSON-RPC 2.0 over stdio, enough for initialize and tools/call."""

    def __init__(self, argv, env, cwd):
        self.p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.q: queue.Queue = queue.Queue()
        self.n = 0
        self.err = []
        threading.Thread(target=self._rd, daemon=True).start()
        threading.Thread(target=lambda: self.err.append(self.p.stderr.read()), daemon=True).start()

    def _rd(self):
        for line in self.p.stdout:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                pass
        self.q.put(None)

    def send(self, m):
        try:
            self.p.stdin.write((json.dumps(m) + "\n").encode())
            self.p.stdin.flush()
        except (BrokenPipeError, ValueError, OSError):
            self.q.put(None)                                  # the server is gone: requests answer None

    def request(self, method, params, timeout=900):
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                m = self.q.get(timeout=1)
            except queue.Empty:
                continue
            if m is None:
                return None
            if m.get("id") == self.n:
                return m
        return None

    def start(self):
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "aibox-v108-host", "version": "1"}}, 60)
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(self, name, args):
        return self.request("tools/call", {"name": name, "arguments": args})

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=30)
        except Exception:
            killgroup(self.p)


def mcp_result(resp):
    res = (resp or {}).get("result")
    if not isinstance(res, dict):
        return None, True
    doc = res.get("structuredContent")
    if not isinstance(doc, dict):
        for item in res.get("content") or []:
            try:
                d = json.loads(item.get("text", ""))
            except ValueError:
                continue
            if isinstance(d, dict) and "schemaVersion" in d:
                doc = d
                break
    return doc, bool(res.get("isError"))


def mcp_policy(j, w, grants):
    doc = json.loads((j.r.dir / "policy.json").read_text())
    base = {"requester": "host-agent", "projectRoot": str(w), "configPath": str(w / ".devcontainer" / "devcontainer.json"),
            "runtimeContext": "disposable", "expiresAt": "2099-01-01T00:00:00Z"}
    doc["grants"] = [{**base, **g} for g in grants]
    p = j.r.dir / f"mcp-policy-{secrets.token_hex(3)}.json"
    p.write_text(json.dumps(doc, indent=2))
    os.chmod(p, 0o600)
    return str(p)


def mcp_call(j, w, tool, args, grants):
    pol = mcp_policy(j, w, grants)
    c = MCPClient([j.r.a.aibox, "mcp", "serve", "--context", "operator", "--policy", pol, "--requester", "host-agent"], j.aibox_env(), str(w))
    try:
        c.start()
        resp = c.call(tool, {"requestId": f"h{secrets.token_hex(6)}", "projectRoot": str(w), "runtimeContext": "disposable", **args})
    finally:
        c.close()
    return mcp_result(resp)


def j38(j):
    r = j.r
    w1, w2, w3 = j.work("mcp1"), j.work("mcp2"), j.work("mcp3")
    names = [w1.name, w2.name]
    for w in (w1, w2, w3):                          # one image per workspace: W2's build must not reuse W1's image
        df = w / ".devcontainer" / "Dockerfile"
        if df.exists():
            df.write_text(df.read_text().rstrip("\n") + f"\nLABEL aibox.acceptance.workspace={w.name}\n")
    steps, diffs = 0, 0

    def compare(label, mcp_env, cli_env, same_effect):
        nonlocal steps, diffs
        steps += 1
        a = sort_resources(normalize_mcp(mcp_env, w1, names)) if mcp_env else None
        b = sort_resources(normalize_mcp(cli_env, w2, names)) if cli_env else None
        same = a is not None and a == b
        diffs += 0 if same else 1
        j.ok(same and same_effect, f"{label}: the MCP result equals the CLI result on W2 after normalization, with the same engine effect")
        if not same:
            print(f"    mcp={json.dumps(a)[:400]}\n    cli={json.dumps(b)[:400]}", file=sys.stderr)

    d1 = j.digest(w1)
    d2 = j.digest(w2)
    m, _ = mcp_call(j, w1, "inspect_environment", {}, [])
    c, _ = j.op("status", w2)
    compare("inspect_environment", m, c, True)
    m, err = mcp_call(j, w1, "build_environment", {"expectedInputDigest": d1}, [{"id": "g-build", "operation": "build_environment", "inputDigest": d1}])
    c, _ = j.op("build", w2)
    for x in ((m or {}).get("data") or {}).get("images", []):
        r.ledger["images"].add(x["id"])
    compare("build_environment", m, c, (m or {}).get("outcome") == (c or {}).get("outcome") and not err)
    m, err = mcp_call(j, w1, "start_environment", {"expectedInputDigest": d1}, [{"id": "g-start", "operation": "start_environment", "inputDigest": d1}])
    c, _ = j.op("up", w2)
    r.sweep(w1, m)
    k1, k2 = cid_of(m), cid_of(c)
    compare("start_environment", m, c, bool(k1 and k2 and r.state(k1) == r.state(k2) == "running" and not err))
    m, _ = mcp_call(j, w1, "inspect_environment", {"resourceId": k1} if k1 else {}, [])
    c, _ = j.op("status", w2)
    compare("inspect_environment (running)", m, c, True)
    m, err = mcp_call(j, w1, "stop_environment", {"expectedInputDigest": d1, "resourceId": need(k1, "k1")},
                      [{"id": "g-stop", "operation": "stop_environment", "inputDigest": d1, "resourceId": need(k1, "k1")}])
    c, _ = j.op("stop", w2, "--resource-id", need(k2, "k2"), "--expected-input-digest", d2)
    compare("stop_environment", m, c, bool(k1 and k2 and r.state(k1) == r.state(k2) == "exited" and not err))
    m, err = mcp_call(j, w1, "remove_environment", {"expectedInputDigest": d1, "resourceId": need(k1, "k1"), "acknowledgeDisruption": True},
                      [{"id": "g-rm", "operation": "remove_environment", "inputDigest": d1, "resourceId": need(k1, "k1")}])
    c, _ = j.op("remove", w2, "--resource-id", need(k2, "k2"), "--expected-input-digest", d2, "--yes")
    compare("remove_environment", m, c, bool(k1 and k2 and r.state(k1) is None and r.state(k2) is None and not err))
    # step 2: no grant
    d3 = j.digest(w3)
    n0 = len(read_log(r.log))
    m, err = mcp_call(j, w3, "build_environment", {"expectedInputDigest": d3}, [])
    new = read_log(r.log)[n0:]
    refused = bool(err and m and m.get("outcome") == "refused" and (m.get("error") or {}).get("code") == "not_authorized")
    j.ok(refused, "build_environment without a grant: isError, not_authorized")
    quiet = not any(mutating(c) for c in new)
    j.ok(quiet, "the recorder shows no mutating call for the refused request")
    j.obs.update(comparedSteps=steps == 6, differences0=diffs == 0, noGrantRefused=refused, refusalMadeNoMutatingCall=quiet)


# ---- J-LC-39
def j39(j):
    r, w = j.r, j.work("secrets")
    (r.home / "canary-file").write_text(r.canaries[2])
    logdir = r.home / "state" / "aibox" / "logs"
    logdir.mkdir(parents=True, exist_ok=True, mode=0o700)
    logfile = logdir / "j39.log"                              # LOG-014: --log-file stays under $XDG_STATE_HOME/aibox/logs
    ex = {"GH_TOKEN": r.canaries[0], "FOO_SECRET": r.canaries[1]}
    outs = []

    def op(cmd, *extra):
        args, _ = j.argv(cmd, w, *extra)
        res = j.aibox([*args, "--log-file", str(logfile)], cwd=str(w), env_extra=ex)
        outs.append(res.stdout + res.stderr)
        e = stdout_json(res)
        r.sweep(w, e)
        return e

    e = op("up")
    c1 = cid_of(e)
    j.ok(e and e["outcome"] == "succeeded" and c1, "up succeeded with canaries in the environment of aibox")
    st = op("status")
    d = (st or {}).get("inputDigest")
    info = r.d("inspect", "--type", "container", need(c1, "c1")).stdout
    insp = r.inspect("container", c1) or {}
    img = insp.get("Image") or "x"
    hist = r.d("history", "--no-trunc", img).stdout + r.d("inspect", "--type", "image", img).stdout
    op("stop", "--resource-id", need(c1, "c1"), "--expected-input-digest", need(d, "d"))
    e = op("remove", "--resource-id", need(c1, "c1"), "--expected-input-digest", need(d, "d"), "--yes")
    j.ok(e and e["outcome"] == "succeeded", "remove succeeded")
    streams = "".join(outs)
    records_text = "".join(p.read_text(errors="replace") for p in (r.home / "state").rglob("*") if p.is_file() and logdir not in p.parents)
    texts = {"inspect": info, "history": hist, "streams": streams, "log": logfile.read_text(errors="replace") if logfile.exists() else "",
             "records": records_text, "recorder": r.log.read_text() if r.log.exists() else ""}
    j.ok(bool(texts["log"]) and bool(texts["records"]) and bool(info), "every scanned location is non-empty")
    matches = 0
    for name, t in texts.items():
        n = sum(t.count(c) for c in r.canaries)
        matches += n
        j.ok(n == 0, f"no canary in {name}")
    r.scan_locations += len(texts)
    r.scan_matches += matches
    mounts = insp.get("Mounts", [])
    vol = home_volume(w)
    # the workspaces are siblings of r.dir with its name as a prefix (`<r.dir>-<name>`), so a path is compared by its components
    inside_run = lambda src: bool(src) and (Path(src) == r.dir or r.dir in Path(src).parents)
    only = bool(mounts) and all((m.get("Type") == "bind" and m.get("Source") == str(w)) or (m.get("Type") == "volume" and m.get("Name") == vol) for m in mounts) \
        and not any("docker.sock" in (m.get("Source") or "") or inside_run(m.get("Source")) or "operations" in (m.get("Source") or "") for m in mounts)
    j.ok(only, "only the workspace bind and the home volume")
    j.obs.update(noCanaryMatches=matches == 0, onlyWorkspaceAndHomeMounts=only, noRuntimeSocketMount=not any("docker.sock" in (m.get("Source") or "") for m in mounts))


# ---- J-LC-40 (step 1 here; steps 2 to 4 are checked after the cleanup, see finish_j40)
def j40(j):
    r = j.r
    n0 = len(read_log(r.log))
    res = run([sys.executable, "-I", __file__, "--devcontainer", str(r.a.devcontainer), "--plan"], env=clean_env(str(r.home)), timeout=60)
    j.ok(res.returncode == 2, "the harness without --confirm-disposable exits 2")
    j.ok(len(read_log(r.log)) == n0, "the refused run made no call through the recorder")
    j.obs["refusedWithoutConfirmation"] = res.returncode == 2


def finish_j40(j, r, cleanup, log, evidence_check):
    """Steps 2 to 4 of J-LC-40, after the cleanup: removal by kind, leftovers, inventory, no prune, evidence valid and canary-free."""
    left = cleanup["leftovers"]
    j.ok(not any(left.values()), "leftovers are zero")
    j.ok(cleanup["runDirectoryRemoved"], "the run directory is removed")
    j.ok(cleanup["containersRemoved"] >= 1, "containers of the run were removed by full ID")
    j.ok(cleanup["inventoryRestored"], "the engine inventory outside the run is unchanged (containers, volumes, networks)")
    j.ok(tally(log)["pruneCalls"] == 0, "no prune in the recorder")
    errs = evidence_check()
    j.ok(not errs, "the evidence is valid against the schema and holds no canary: " + "; ".join(errs[:3]))
    j.obs.update(leftoversZero=not any(left.values()), inventoryUnchanged=bool(cleanup["inventoryRestored"]), noPrune=tally(log)["pruneCalls"] == 0,
                 evidenceValid=not errs)


# ---- J-LC-41
def purge_args(w, vol):
    return ["--purge-home", "--home-volume", vol, "--yes"]


def with_mount(w, source):
    """Rewrite the home mount of a copy so that it uses the volume `source` (an environment whose record lists another's volume)."""
    p = w / ".devcontainer" / "devcontainer.json"
    text = p.read_text()
    text = re.sub(r'"mounts"\s*:\s*\[[^\]]*\]', f'"mounts": ["source={source},target=/home/aibox,type=volume"]', text)
    p.write_text(text)


def j41(j):
    r, w = j.r, j.work("purge")
    canary, decoyv = f"{r.prefix}canary-vol", f"{r.prefix}decoy-vol"
    for v in (canary, decoyv):
        r.d("volume", "create", "--label", f"aibox-v108-run={r.id}", "--label", "aibox-v108-decoy=1", v)
        r.add_decoy("volume", v)
    e, _ = j.op("up", w)
    c1 = cid_of(e)
    vol = home_volume(w)
    r.ledger["volumes"].add(vol)
    home_ls(j, w, "gone")
    d = j.digest(w)
    j.op("stop", w, "--resource-id", c1, "--expected-input-digest", d)
    e, _ = j.op("remove", w, "--resource-id", c1, "--expected-input-digest", d, *purge_args(w, vol))
    absent = r.inspect("volume", vol) is None
    j.ok(e and e["outcome"] == "succeeded" and absent and f"volume:{vol}" in data(e).get("purged", []) and data(e).get("purged") == [f"volume:{vol}"], "purge removed exactly the home volume")
    j.ok(r.check_decoys() == 0 and r.inspect("volume", canary) and r.inspect("volume", decoyv), "the canary volume and the decoy volume survive")
    e, _ = j.op("up", w)
    c2 = cid_of(e)
    ls, _, _ = home_ls(j, w)
    gone = ls is not None and "gone" not in ls
    j.ok(c2 and c2 != c1 and r.inspect("volume", vol) is not None and gone, "a new container and a new home volume of the same name; the marker is gone")
    j.op("stop", w, "--resource-id", c2, "--expected-input-digest", d)
    d1 = create_decoy(j, "shared-volume", {}, volumes=(vol,))
    e, _ = j.op("remove", w, "--resource-id", c2, "--expected-input-digest", d, *purge_args(w, vol))
    refused3 = bool(e and e["outcome"] == "refused" and ecode(e) == "volume_not_proven")
    j.ok(refused3 and r.state(c2) is not None and r.inspect("volume", vol) is not None, "shared with D1: volume_not_proven, C1 and the volume still present")
    if d1:
        r.release_decoy(d1)
    other, optv = f"aibox-home-{'1' * 52}", f"aibox-home-{'2' * 52}"
    r.d("volume", "create", "--label", r.label, other)
    r.d("volume", "create", "--label", r.label, "--opt", "type=none", "--opt", "o=bind", "--opt", f"device={w}", optv)
    r.ledger["volumes"].update({other, optv})
    refused4 = 0
    for v in (other, optv):
        e, _ = j.op("remove", w, "--resource-id", c2, "--expected-input-digest", d, *purge_args(w, v))
        refused4 += bool(e and e["outcome"] == "refused" and ecode(e) == "volume_not_proven")
        j.ok(r.inspect("volume", v) is not None, "that volume is present")
    j.ok(refused4 == 2, "the volume of another origin and the one with a volume option are both volume_not_proven")
    # step 5: a definition that hard-codes aibox-home-shared; a second environment that mounts the first one's home volume
    shared = "aibox-home-shared"
    pre_existing = shared in (r.before or {}).get("volumes", [])
    ws = j.work("purge-shared")
    with_mount(ws, shared)
    es, _ = j.op("up", ws)
    if not pre_existing:
        r.ledger["volumes"].add(shared)
    cs = cid_of(es)
    ds = j.digest(ws)
    j.op("stop", ws, "--resource-id", need(cs, "cs"), "--expected-input-digest", need(ds, "ds"))
    own = home_volume(ws)
    e, _ = j.op("remove", ws, "--resource-id", need(cs, "cs"), "--expected-input-digest", need(ds, "ds"), *purge_args(ws, own))
    r5a = bool(e and e["outcome"] == "refused" and ecode(e) == "volume_not_proven")
    e, _ = j.op("remove", ws, "--resource-id", need(cs, "cs"), "--expected-input-digest", need(ds, "ds"), *purge_args(ws, shared))
    # that name is not `aibox-home-` and 52 characters: the closed request schema (LC-318) rejects it before any proof of LC-312
    r5a = r5a and bool(e and e["outcome"] == "failed" and ecode(e) == "invalid_input")
    j.ok(r5a and r.inspect("volume", shared) is not None and r.state(cs) is not None, "hard-coded aibox-home-shared: refused, the volume is present")
    wb = j.work("purge-second")
    with_mount(wb, vol)
    db = j.digest(wb)
    # the home volume of another environment is a sensitive entry (LC-073), so this `up` needs the approval
    eb, _ = j.op("up", wb, "--yes", "--expected-input-digest", need(db, "db"))
    cb = cid_of(eb)
    j.op("stop", wb, "--resource-id", need(cb, "cb"), "--expected-input-digest", need(db, "db"))
    e, _ = j.op("remove", wb, "--resource-id", need(cb, "cb"), "--expected-input-digest", need(db, "db"), *purge_args(wb, vol))
    r5b = bool(e and e["outcome"] == "refused" and ecode(e) == "volume_not_proven")
    j.ok(r5b and r.inspect("volume", vol) is not None, "a second environment mounting the first one's home volume: refused, the volume is present")
    log = [c for c in j.calls() if c["aibox"]]
    vr = [c for c in log if c["argv"][:2] == ["volume", "rm"]]
    j.ok(len(vr) == 1 and vr[0]["argv"][2:] == [f"aibox-home-{devcontainer_id(w)}"], "volume rm was called once by aibox, with the exact name")
    j.ok(all(c["argv"][1] in ("inspect", "rm") for c in log if c["argv"][0] == "volume") and not any("prune" in c["argv"] for c in log), "no volume prune; no volume subcommand besides inspect and rm")
    j.obs.update(volumeAbsentAfterPurge=absent, decoysPresent=r.check_decoys() == 0 and bool(r.inspect("volume", canary)), refusedSharedWithD1=refused3,
                 refusedForeignAndOptVolumes=refused4 == 2, refusedHardCodedAndSecondEnv=bool(r5a and r5b), volumeRmCalledOnce=len(vr) == 1)


# ---- J-LC-42
def compose_members(r, w):
    out = []
    for c in r.ids("--filter", f"label=com.docker.compose.project.working_dir={w}/.devcontainer"):
        i = r.inspect("container", c)
        if i and not (i["Config"].get("Labels") or {}).get("aibox-v108-decoy"):
            out.append(i)
    return out


def aibox_calls_since(r, n0, sub):
    return [c for c in read_log(r.log)[n0:] if c["aibox"] and c["argv"][:1] == [sub]]


def j42(j):
    r, w = j.r, j.work("compose", "fixtures/definitions/compose")
    pin_compose_fixture(w)
    appr = lambda d: ["--yes", "--expected-input-digest", d]
    d = j.digest(w)
    e, _ = j.op("build", w, *appr(d))
    j.ok(e and e["outcome"] == "succeeded", "compose build (with approval for the fixture's sensitive name)")
    e, _ = j.op("up", w, *appr(d))
    j.ok(e and e["outcome"] == "succeeded", "compose up")
    mem = compose_members(r, w)
    svc = {(m["Config"]["Labels"] or {}).get("com.docker.compose.service"): m for m in mem}
    owned = {x["id"]: x for x in ((e or {}).get("data") or {}).get("resources", []) if x.get("kind") == "container" and x.get("owned")}
    proj = {(m["Config"]["Labels"] or {}).get("com.docker.compose.project") for m in mem}
    primary = svc.get("app")
    plabels = (primary or {}).get("Config", {}).get("Labels") or {}
    j.ok(len(mem) == 2 and set(svc) == {"app", "db"} and set(owned) == {m["Id"] for m in mem} and len(proj) == 1, "two containers; docker agrees with the result on services and IDs")
    j.ok(plabels.get("devcontainer.local_folder") == str(w) and plabels.get("devcontainer.config_file") == str(w / ".devcontainer" / "devcontainer.json"), "the primary carries the labels of P1 and P8")
    project = next(iter(proj)) if proj else ""
    r.compose_projects.add(project)
    app, db = (primary or {}).get("Id"), (svc.get("db") or {}).get("Id")
    ids0 = {m["Id"]: m["State"]["StartedAt"] for m in mem}
    # step 2: decoys, a same-project orphan service and another project's sidecar
    wd = f"{w}/.devcontainer"
    orphan = create_decoy(j, "orphan", {"com.docker.compose.project": project, "com.docker.compose.service": "old", "com.docker.compose.project.working_dir": wd})
    foreign = create_decoy(j, "foreign-sidecar", {"com.docker.compose.project": f"{r.prefix}other", "com.docker.compose.service": "db",
                                                  "com.docker.compose.project.working_dir": str(r.dir / "elsewhere")})
    st, _ = j.op("status", w)
    res = ((st or {}).get("data") or {}).get("resources", [])
    j.ok(not any(x.get("id") in (orphan, foreign) and x.get("owned") for x in res) and not any(x.get("id") == foreign for x in res), "decoys are orphans or absent in status, never owned")
    # step 3
    n0 = len(read_log(r.log))
    e, _ = j.op("stop", w, "--resource-id", app, "--expected-input-digest", d)
    stopped_ok = bool(e and e["outcome"] == "succeeded" and r.state(app) == "exited" and r.state(db) == "exited")
    two_stops = len(aibox_calls_since(r, n0, "stop")) == 2
    j.ok(stopped_ok and r.check_decoys() == 0, "stop: both members exited, both decoys unchanged")
    j.ok(two_stops, "the recorder shows two stop calls by aibox")
    # step 4
    e, _ = j.op("up", w, *appr(d))
    now = {m["Id"] for m in compose_members(r, w)}
    j.ok(e and e["outcome"] == "succeeded" and now == set(ids0) and all(r.state(i) == "running" for i in ids0), "up: the same two container IDs running")
    # step 5
    n0 = len(read_log(r.log))
    e, _ = j.op("remove", w, "--resource-id", app, "--expected-input-digest", d, "--yes")
    retained = ((e or {}).get("data") or {}).get("retainedData", [])
    nets = [x.split(":", 1)[1] for x in retained if x.startswith("network:")]
    vols = [x.split(":", 1)[1] for x in retained if x.startswith("volume:")]
    r.ledger["networks"].update(nets)
    r.ledger["volumes"].update(vols)
    removed_ok = bool(e and e["outcome"] == "succeeded" and r.state(app) is None and r.state(db) is None)
    j.ok(removed_ok and r.check_decoys() == 0, "remove: both members absent, both decoys unchanged")
    j.ok(bool(nets) and bool(vols) and all(r.inspect("network", n) for n in nets) and all(r.inspect("volume", v) for v in vols), "the network and the volumes exist and are in retainedData")
    two_rm = len(aibox_calls_since(r, n0, "rm")) == 2 and not aibox_calls_since(r, n0, "compose")
    j.ok(two_rm, "two rm and no compose call by aibox")
    # The orphan decoy of step 2 keeps the project label; with no member left, the step-6 up would (correctly) refuse
    # ambiguous_environment (LC-350). The frozen journey puts the two in conflict (for v2): the harness removes the decoy,
    # by full ID with the run-ID proof, once steps 3 to 5 have checked it.
    if orphan:
        r.release_decoy(orphan)
    # step 6
    e, _ = j.op("up", w, *appr(d))
    up6 = bool(e and e["outcome"] in ("succeeded", "no_change"))
    j.ok(up6, f"step 6: up after the remove succeeds ({ecode(e)})")
    mem2 = compose_members(r, w)
    n1 = {m["Id"]: m["State"]["StartedAt"] for m in mem2}
    j.ok(len(n1) == 2, "step 6: two members run again")
    app2 = next((m["Id"] for m in mem2 if m["Config"]["Labels"].get("com.docker.compose.service") == "app"), None)
    need(app2 and up6, "the primary container after the step-6 up")
    e, _ = j.op("remove", w, "--resource-id", need(app2, "app2"), "--expected-input-digest", d, "--purge-home", "--home-volume", f"aibox-home-{'3' * 52}", "--yes")
    purge_ok = bool(e and e["outcome"] == "refused" and ecode(e) == "purge_not_supported" and n1 and all(r.state(i) == "running" for i in n1) and all(r.inspect("volume", v) for v in vols))
    j.ok(purge_ok, "purge_not_supported for Compose; nothing removed, the volumes exist")
    # step 7: a second copy with the same directory name under another parent
    w2 = j.work("compose", "fixtures/definitions/compose", parent="parent2")
    pin_compose_fixture(w2)
    n2 = len(read_log(r.log))
    d2 = j.digest(w2)
    e, _ = j.op("up", w2, *appr(d2))
    after = {m["Id"]: m["State"]["StartedAt"] for m in compose_members(r, w)}
    j.ok(bool(n1) and bool(after), "step 7: the first environment's containers exist (non-empty before and after)")
    j.ok(e and e["outcome"] == "refused" and ecode(e) == "ambiguous_environment", "the same-named copy is refused ambiguous_environment")
    j.ok(bool(n1) and after == n1, "the first environment's containers are unchanged (IDs and start times)")
    j.ok(not any(mutating(c) for c in read_log(r.log)[n2:]) and not compose_members(r, w2), "the recorder shows no mutating call for the second copy and no container was created for it")
    # step 8 and 9: refusals, no container created
    refusals = []
    for name, path, codes_plain, codes_yes in (("sock", "fixtures/definitions/compose-sensitive", ("sensitive_request_refused", "not_authorized"), ("sensitive_request_refused",)),
                                               ("include", "fixtures/definitions/compose-include", ("unsupported_definition",), ("unsupported_definition",))):
        x = j.work(f"c-{name}", path)
        dx = j.digest(x)
        variants = [("build", [], codes_plain), ("up", [], codes_plain)]
        if name == "sock":
            variants += [("build", appr(dx), codes_yes), ("up", appr(dx), codes_yes)]
        for cmd, extra, codes in variants:
            e, _ = j.op(cmd, x, *extra)
            okc = bool(e and e["outcome"] == "refused" and ecode(e) in codes)
            refusals.append(okc)
            j.ok(okc and not j.r.candidates(x) and not compose_members(r, x), f"{name} {cmd} {'with --yes ' if extra else ''}is refused and creates no container")
    j.ok(tally(j.calls())["composeCallsByAibox"] == 0, "no compose call by aibox")
    j.obs.update(bothMembers=len(mem) == 2, stoppedExactlyTwo=stopped_ok and two_stops, removedExactlyTwo=removed_ok and two_rm, purgeNotSupported=purge_ok,
                 sameNameRefused=bool(n1) and after == n1, refusalsAll=bool(refusals) and all(refusals))


RUNNERS = {"J-LC-30": j30, "J-LC-31": j31, "J-LC-32": j32, "J-LC-33": j33, "J-LC-34": j34, "J-LC-35": j35, "J-LC-36": j36,
           "J-LC-37": j37, "J-LC-38": j38, "J-LC-39": j39, "J-LC-40": j40, "J-LC-41": j41, "J-LC-42": j42}


# --------------------------------------------------------------------------- tools, policy and shim
def verify_tools(r: Run):
    """H-B1, H-N5: the launcher execs an absolute Node; Node, Compose and the CLI match host-tools.lock and the pins."""
    a = r.a
    lock = read_tools_lock()
    cenv = r.cenv()
    node = launcher_node(a.devcontainer)
    nv = tool_version([node, "--version"], cenv)
    if nv != lock["node"]["version"]:
        raise Refusal(f"Node {nv} is not the pinned {lock['node']['version']} (host-tools.lock)")
    cv = tool_version([a.devcontainer, "--version"], cenv, strip_v=False)
    if cv != CLI_VERSION:
        raise Refusal(f"`{a.devcontainer} --version` on aibox's child environment answers {cv!r}, not {CLI_VERSION} (LC-012)")
    if not a.compose or not os.path.isabs(a.compose) or not os.access(a.compose, os.X_OK):
        raise Refusal("--compose must be the absolute path of the pinned docker-compose executable")
    if a.buildx:
        if not os.path.isabs(a.buildx) or not os.access(a.buildx, os.X_OK):
            raise Refusal("--buildx must be the absolute path of the pinned docker-buildx executable")
        if sha256_file(a.buildx) != lock["docker-buildx"]["sha256"]:
            raise Refusal("--buildx is not the pinned docker-buildx binary (host-tools.lock)")
    kv = tool_version([a.compose, "version", "--short"], cenv)
    if kv != lock["docker-compose"]["version"]:
        raise Refusal(f"Docker Compose {kv} is not the pinned {lock['docker-compose']['version']} (host-tools.lock)")
    if not a.cli_archive or sha256_file(a.cli_archive) != CLI_ARCHIVE_SHA256:
        raise Refusal("--cli-archive is missing or is not the pinned Dev Container CLI archive")
    if not a.aibox or not os.path.isabs(a.aibox) or not os.access(a.aibox, os.X_OK) or not elf_amd64(a.aibox):
        raise Refusal("--aibox must be the absolute path of a linux/amd64 executable (an ELF x86-64 binary)")
    return {"node": nv, "compose": kv, "cli": cv}


def install_compose_plugin(r: Run):
    """The pinned CLI first runs `<runtime> compose version --short` and only falls back to `--docker-compose-path` when that fails
    (CLI 0.89.0, dist/spec-node/devContainersSpecCLI.js line 467, function lg): the pinned Compose must be the `docker compose` plugin.
    Docker searches the user's `cli-plugins` directory before the system ones; the run's HOME is its own, so no system file changes.
    Compose 5 builds through buildx (bake is the default builder since Compose 2.37.0), so the pinned buildx goes into the same directory."""
    d = r.home / ".docker" / "cli-plugins"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    shutil.copy2(r.a.compose, d / "docker-compose")
    os.chmod(d / "docker-compose", 0o755)
    shim = str(r.dir / "bin" / "docker")
    v = tool_version([shim, "compose", "version", "--short"], r.cenv())
    if v != read_tools_lock()["docker-compose"]["version"]:
        raise Refusal(f"`docker compose version --short` through the shim answers {v!r}, not the pinned Compose")
    if r.a.buildx:
        want = read_tools_lock()["docker-buildx"]["version"]
        shutil.copy2(r.a.buildx, d / "docker-buildx")
        os.chmod(d / "docker-buildx", 0o755)
        out = run([shim, "buildx", "version"], env=r.cenv(), timeout=60).stdout.strip()
        if not re.search(rf"\bv?{re.escape(want)}\b", out):
            raise Refusal(f"`docker buildx version` through the shim answers {out[:80]!r}, not the pinned buildx {want}")
    plugins = run([shim, "version", "--format", "{{.Client.Version}}"], env=r.cenv(), timeout=60)
    bx = run([shim, "buildx", "version"], env=r.cenv(), timeout=60)
    diag_write({"kind": "toolFacts", "dockerClient": plugins.stdout.strip(), "composeVersion": v, "buildxVersion": bx.stdout.strip(),
                "buildxPinned": bool(r.a.buildx), "cliPluginsDir": str(d)})


def prepare(r: Run):
    for p in (r.dir, r.home, r.dir / "bin", r.home / "state", r.home / "config"):
        p.mkdir(parents=True, exist_ok=True, mode=0o700)
    shim = r.dir / "bin" / "docker"
    shim.write_text(SHIM.format(py=sys.executable, log=str(r.log), real=r.docker, aibox=r.a.aibox or ""))
    os.chmod(shim, 0o700)
    tools = verify_tools(r)
    install_compose_plugin(r)
    eng = run([str(shim), "info", "--format", "{{.ID}}"], env=r.denv(), timeout=30).stdout.strip()
    if not eng:
        raise Refusal("the engine ID is empty")
    fp = "sha256:" + hashlib.sha256(f"docker\n{eng}\n".encode()).hexdigest()
    pol = json.loads((SPEC / "fixtures/policy/operator-policy.valid.json").read_text())
    pol.update(principal=pwd.getpwuid(os.geteuid()).pw_name, allowedRoots=[str(r.dir.parent)],
               executables={"devcontainer": str(Path(r.a.devcontainer).resolve()), "runtime": str(shim), "compose": str(Path(r.a.compose).resolve())})
    pol["runtimeContexts"] = [{"name": "disposable", "kind": "docker", "endpointFingerprint": fp}]
    (r.dir / "policy.json").write_text(json.dumps(pol, indent=2))
    os.chmod(r.dir / "policy.json", 0o600)
    return sha256_file(r.dir / "policy.json"), tools


def facts(r, policy_sha):
    """Every field of `target` is observed: engine, versions and digests are read, not written down."""
    fmt = "{{.ServerVersion}}|{{json .SecurityOptions}}|{{.Architecture}}|{{.OSType}}"
    info = r.d("info", "--format", fmt).stdout.strip().split("|")
    if len(info) != 4 or not re.match(r"^[0-9][0-9A-Za-z.+~-]*$", info[0]):
        raise SafetyStop("the engine facts could not be read")
    if info[3] != "linux" or info[2] not in ("x86_64", "amd64"):
        raise SafetyStop("the engine is not linux/amd64")
    cli = tool_version([r.a.devcontainer, "--version"], r.cenv(), strip_v=False)
    t = {"os": "linux", "arch": "amd64", "engine": "docker", "engineVersion": info[0], "rootless": "rootless" in info[1],
         "devcontainerCliVersion": cli, "devcontainerCliArchiveSha256": sha256_file(r.a.cli_archive),
         "aiboxBinarySha256": sha256_file(r.a.aibox), "policySha256": policy_sha, "hostUid": os.getuid()}
    if r.container_uid is not None:
        t["containerUid"] = r.container_uid
    return t


def git_commit():
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
    d = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"], capture_output=True, text=True, timeout=30)
    return (r.stdout.strip() if re.fullmatch(r"[0-9a-f]{40}", r.stdout.strip()) else "0" * 40), bool(d.stdout.strip())


def main_run(a) -> int:
    check_refusals(a)
    for flag in ("aibox", "compose", "buildx", "cli_archive"):
        if not getattr(a, flag):
            raise Refusal(f"--{flag.replace('_', '-')} is required for a run")
    r = Run(a)
    global DIAG
    evidence_path = Path(a.evidence or Path.cwd() / "host-evidence" / r.id) / "host-evidence.json"
    DIAG = Diag(evidence_path.parent / "host-diagnostics.jsonl", r.canaries)
    DIAG.write({"kind": "start", "runId": r.id, "specId": SPEC_ID, "argv": sys.argv[1:], "journeys": a.journey or sorted(RUNNERS)})
    try:
        return _main_run(a, r, evidence_path)
    except BaseException as e:                       # a refusal or a crash before or between journeys: the file says why
        import traceback
        DIAG.write({"kind": "abort", "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-4000:]})
        raise
    finally:
        print(f"diagnostics: {DIAG.path} ({DIAG.count} records)", flush=True)


def _main_run(a, r, evidence_path) -> int:
    engine_answers(r)
    policy_sha, tools = prepare(r)
    r.before = r.inventory()
    print(r.plan_text())
    sys.stdout.flush()

    def on_term(signum, frame):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, on_term)
    results, stop, j40_obj, target = [], None, None, None
    cleanup = after = None
    try:
        for jid in (a.journey or sorted(RUNNERS)):
            j = J(r, jid)
            print(f"== {jid} {JOURNEYS[jid]}")
            sys.stdout.flush()
            try:
                RUNNERS[jid](j)
            except KeyboardInterrupt:
                raise
            except Exception as e:  # a journey crash is a failure, not a harness stop
                import traceback
                diag_write({"kind": "journeyCrashed", "journey": jid, "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-4000:]})
                j.ok(False, f"journey crashed: {type(e).__name__}: {str(e)[:160]}")
            r.check_decoys()
            if any(c["forbidden"] for c in read_log(r.log) if c["aibox"]):
                stop = "a forbidden call was made by aibox"
            if jid == "J-LC-40":
                j40_obj = j
                results.append(None)
            else:
                results.append(j.done())
            if stop:
                break
        target = facts(r, policy_sha)
    except KeyboardInterrupt:
        stop = "interrupted"
    finally:
        r.reap_spawned()
        cleanup = r.cleanup()
        after = r.inventory()
    cleanup["inventoryRestored"] = inventory_restored(r.before, after)
    if not cleanup["inventoryRestored"]:
        diag_write(inventory_diagnostics(r, r.before, after))
    if any(cleanup["leftovers"].values()):
        diag_write({"kind": "leftovers", "counts": cleanup["leftovers"], "cleanupStepsFailed": list(r.cleanup_failures)})
    log = r.log_snapshot
    commit, dirty = git_commit()
    if target is None:
        target = {"os": "linux", "arch": "amd64", "engine": "docker"}

    def evidence(res):
        return build_evidence(r, a, [x for x in res if x], cleanup, log, commit, dirty, target)
    if j40_obj is not None:
        idx = results.index(None)
        results[idx] = j40_obj.done()
        finish_j40(j40_obj, r, cleanup, log, lambda: evidence_errors(evidence(results), r.canaries))
        results[idx] = j40_obj.done()
    ev = evidence(results)
    ok = all(x["passed"] for x in results if x) and not stop and not any(cleanup["leftovers"].values()) and cleanup["inventoryRestored"]
    wrote, errs = write_evidence(evidence_path, ev, r.canaries)
    diag_write({"kind": "end", "ok": bool(ok and wrote), "evidenceWritten": wrote, "evidenceErrors": errs, "stop": stop,
                "journeys": [{"id": x["id"], "passed": x["passed"], "checks": x["checks"], "failures": x["failures"]} for x in results if x]})
    print(json.dumps({"ok": ok and wrote, "runId": r.id, "evidenceWritten": wrote, "evidenceErrors": errs[:5], "stop": stop}))
    return 0 if ok and wrote else 1


# --------------------------------------------------------------------------- selftest with a fake runtime
FAKE_DOCKER = r'''#!{py} -I
import json, os, re, sys, fcntl, time
S = {state!r}
a = sys.argv[1:]
LOG = os.path.join(os.path.dirname(S), "fake-calls.log")
open(LOG, "a").write(json.dumps(a) + "\n")
with open(S + ".lock", "w") as lk:
    fcntl.flock(lk, fcntl.LOCK_EX)
    st = json.load(open(S))
    out, code = "", 0
    def lab(c, k): return c["labels"].get(k, "")
    def flt(a, name): return [a[i + 1] for i, x in enumerate(a) if x == name]
    def labels_of(a):
        labels = {{}}
        for i, x in enumerate(a):
            if x == "--label": k, _, v = a[i + 1].partition("="); labels[k] = v
        return labels
    if a[:1] == ["info"]: out = "ENGINE-ID-1|linux|x86_64|27.5.1\n"
    elif a[:1] == ["ps"]:
        rows = []
        for c in st["containers"].values():
            ok = True
            for f in flt(a, "--filter"):
                k, v = f.split("=", 1)
                if k == "label":
                    kk, _, vv = v.partition("=")
                    ok = ok and (lab(c, kk) == vv if vv else kk in c["labels"])
                if k == "volume": ok = ok and v in c["volumes"]
            if ok: rows.append(c)
        if "--format" in a:
            out = "".join("%s\t%s\t%s\n" % (c["id"], lab(c, "devcontainer.local_folder"), lab(c, "com.docker.compose.project.working_dir")) for c in rows)
        else:
            out = "".join(c["id"] + "\n" for c in rows)
        if st.get("swap"):
            st["swap"]["armed"] = True
    elif a[:2] in (["volume", "ls"], ["network", "ls"]):
        objs = st["volumes" if a[0] == "volume" else "networks"]
        want = [x.split("=", 1) for x in flt(a, "--filter") if x.startswith("label=")]
        fmt = (flt(a, "--format") or [""])[0]
        for n, o in objs.items():
            if all(len(w) == 2 and o.get("labels", {{}}).get(w[0]) == w[1] for w in want):
                m = re.search(r'Label "([^"]+)"', fmt)
                out += (o.get("labels", {{}}).get(m.group(1), "") if m else n) + "\n"
    elif a[:2] == ["image", "ls"]: out = ""
    elif a[:2] == ["volume", "inspect"] or a[:2] == ["network", "inspect"] or a[:2] == ["image", "inspect"]:
        kind, ident = a[0], a[-1]
        v = st[kind + "s"].get(ident) if kind != "image" else None
        if v is None: code = 1
        elif kind == "volume": out = json.dumps([{{"Name": ident, "Labels": v["labels"]}}])
        else: out = json.dumps([{{"Name": ident, "Labels": v["labels"], "Containers": {{}}}}])
    elif a[:1] == ["inspect"]:
        ident = a[-1]
        c = st["containers"].get(ident)
        sw = st.get("swap")
        if c and sw and sw.get("armed") and sw["id"] == ident:
            c["labels"] = {{"owner": "somebody-else"}}
        out = json.dumps([{{"Id": ident, "State": {{"Status": c.get("status", "running")}}, "Config": {{"Labels": c["labels"]}},
                           "Mounts": [{{"Type": "volume", "Name": v}} for v in c["volumes"]]}}]) if c else ""
        code = 0 if c else 1
    elif a[:1] == ["run"]:
        cid = "%064x" % (len(st["containers"]) + 1 + int(time.time()) % 1000)
        vols = [a[i + 1].split(":")[0] for i, x in enumerate(a) if x == "-v"]
        st["containers"][cid] = {{"id": cid, "labels": labels_of(a), "volumes": vols, "status": "running"}}
        out = cid + "\n"
    elif a[:1] == ["stop"]:
        c = st["containers"].get(a[-1])
        if c: c["status"] = "exited"
        else: code = 1
    elif a[:1] == ["rm"]:
        c = st["containers"].get(a[-1])
        if c is None: code = 1
        elif c.get("status", "running") == "running" and "-f" not in a: code = 1; sys.stderr.write("cannot remove a running container\n")
        elif not c["labels"].get("stuck"): st["containers"].pop(a[-1], None)
    elif a[:2] == ["volume", "rm"]: st["volumes"].pop(a[2], None)
    elif a[:2] == ["network", "rm"]: st["networks"].pop(a[2], None)
    elif a[:2] == ["volume", "create"]: st["volumes"][a[-1]] = {{"labels": labels_of(a)}}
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


def fake_results():
    """A complete set of journey results, as a run would produce them, for the evidence writer in the selftest and the unit tests."""
    obs = {"J-LC-30": {f"P{i}": True for i in range(1, 10)}, "J-LC-31": {"sameImageId": False}, "J-LC-32": {"homeVolumeRetained": True, "secondRemoveNoChange": True, "recordsTerminal": True},
           "J-LC-33": {"sameVolumeName": True, "markerPresent": True, "newContainerId": True}, "J-LC-34": {"decoysIntact": True, "c3Untouched": True},
           "J-LC-36": {"oneCandidateAtAnyTime": True, "twoProjectsSucceed": True}, "J-LC-37": {"markerKept": True, "sameVolume": True, "idsDiffer": True, "noCacheVisible": True},
           "J-LC-38": {"comparedSteps": True, "differences0": True, "noGrantRefused": True, "refusalMadeNoMutatingCall": True},
           "J-LC-39": {"noCanaryMatches": True, "onlyWorkspaceAndHomeMounts": True, "noRuntimeSocketMount": True},
           "J-LC-40": {"refusedWithoutConfirmation": True, "leftoversZero": True, "inventoryUnchanged": True, "noPrune": True, "evidenceValid": True},
           "J-LC-41": {"volumeAbsentAfterPurge": True, "decoysPresent": True, "refusedSharedWithD1": True, "refusedForeignAndOptVolumes": True,
                       "refusedHardCodedAndSecondEnv": True, "volumeRmCalledOnce": True},
           "J-LC-42": {"bothMembers": True, "stoppedExactlyTwo": True, "removedExactlyTwo": True, "purgeNotSupported": True, "sameNameRefused": True, "refusalsAll": True}}
    out = []
    for jid in sorted(JOURNEYS):
        o = BoolObs()
        o.update(obs.get(jid, {}))
        out.append({"id": jid, "passed": True, "checks": 3, "failures": 0, "durationSeconds": 1,
                    "effects": {"containersCreated": 1, "containersStopped": 1, "containersRemoved": 1, "imagesBuilt": 0, "volumesRetained": 1}, "observations": dict(o)})
    return out


def selftest(a) -> int:
    case = a.selftest_case or "clean"
    tmp = Path(tempfile.mkdtemp(prefix="aibox-v108-selftest-")).resolve()
    try:
        state = tmp / "fake-state.json"
        fake = tmp / "docker"
        mine_id, other_id, tracked_id = "%064x" % 0xA1, "%064x" % 0xB2, "%064x" % 0xA7
        decoy_other, decoy_unlabelled, swapped = "%064x" % 0xC3, "%064x" % 0xD4, "%064x" % 0xE5
        a.work_dir, a.docker, a.confirm_disposable, a.devcontainer, a.keep = str(tmp / "w"), str(fake), True, "/bin/true", False
        r = Run(a)
        r.docker = str(fake)
        w_other = tmp / "w" / "aibox-v108-other-x"
        foreign = {"containers": {
            other_id: {"id": other_id, "labels": {"aibox-v108-run": "ffffffff"}, "volumes": [], "status": "running"},
            decoy_other: {"id": decoy_other, "labels": {"aibox-v108-run": r.id, "aibox-v108-decoy": "1", "devcontainer.local_folder": str(w_other)}, "volumes": [], "status": "running"},
            decoy_unlabelled: {"id": decoy_unlabelled, "labels": {}, "volumes": [], "status": "running"},
            swapped: {"id": swapped, "labels": {"aibox-v108-run": r.id}, "volumes": [], "status": "running"}},
            "volumes": {"foreign-vol": {"labels": {}}}, "networks": {"foreign-net": {"labels": {}}}, "swap": {"id": swapped, "armed": False}}
        if case == "leftover":
            foreign["swap"] = None
        state.write_text(json.dumps(foreign))
        fake.write_text(FAKE_DOCKER.replace("{py}", sys.executable).replace("{state!r}", repr(str(state))).replace("{{", "{").replace("}}", "}"))
        os.chmod(fake, 0o700)
        r.dir.mkdir(parents=True, exist_ok=True)
        r.home.mkdir(exist_ok=True)
        r.before = r.inventory()                       # the engine inventory before the run's own resources exist
        st = json.loads(state.read_text())
        st["containers"][mine_id] = {"id": mine_id, "labels": {"aibox-v108-run": r.id}, "volumes": [f"{r.prefix}vol"], "status": "running"}
        st["containers"][tracked_id] = {"id": tracked_id, "labels": {"aibox-v108-run": r.id, "aibox-v108-decoy": "1"}, "volumes": [], "status": "running"}
        st["containers"]["%064x" % 0x77] = {"id": "%064x" % 0x77, "labels": {"aibox-v108-run": r.id}, "volumes": [], "status": "running"}
        st["volumes"][f"{r.prefix}vol"] = {"labels": {"aibox-v108-run": r.id}}
        st["volumes"][f"{r.prefix}decoy-vol"] = {"labels": {"aibox-v108-run": r.id, "aibox-v108-decoy": "1"}}
        st["networks"][f"{r.prefix}compose_default"] = {"labels": {"aibox-v108-run": r.id}}
        if case == "leftover":
            st["containers"]["%064x" % 0xF6] = {"id": "%064x" % 0xF6, "labels": {"aibox-v108-run": r.id, "stuck": "1"}, "volumes": [], "status": "exited"}
            r.ledger["containers"].add("%064x" % 0xF6)
        state.write_text(json.dumps(st))
        r.ledger["containers"].update({mine_id, swapped, "%064x" % 0x77})
        r.ledger["volumes"].add(f"{r.prefix}vol")
        r.ledger["networks"].add(f"{r.prefix}compose_default")
        r.decoys = [{"kind": "container", "id": tracked_id, "state": "running", "counted": False}, {"kind": "volume", "id": f"{r.prefix}decoy-vol", "state": "present", "counted": False}]
        r.decoy_ids_ever = {tracked_id, f"{r.prefix}decoy-vol"}
        r.decoys_created = 2
        untouched = [("container", other_id), ("container", decoy_other), ("container", decoy_unlabelled), ("volume", "foreign-vol")]
        shim = r.dir / "bin" / "docker"
        shim.parent.mkdir(exist_ok=True)
        fa = tmp / "aibox"
        shim.write_text(SHIM.format(py=sys.executable, log=str(r.log), real=str(fake), aibox=str(fa)))
        os.chmod(shim, 0o700)
        fa.write_text(FAKE_AIBOX.format(py=sys.executable, case=case, shim=str(shim), cid="%064x" % 0x77))
        os.chmod(fa, 0o700)
        run([str(fa)], env=clean_env(str(r.home)), timeout=60)
        log = read_log(r.log)
        tl = tally(log)
        decoys_changed_before = r.check_decoys()
        cleanup = r.cleanup()
        after = r.inventory()
        cleanup["inventoryRestored"] = inventory_restored(r.before, after)
        ev = build_evidence(r, a, fake_results(), cleanup, log, "0" * 40, False,
                            {"os": "linux", "arch": "amd64", "engine": "docker", "engineVersion": "27.5.1", "rootless": False, "devcontainerCliVersion": CLI_VERSION,
                             "devcontainerCliArchiveSha256": CLI_ARCHIVE_SHA256, "aiboxBinarySha256": "0" * 64, "policySha256": "1" * 64, "hostUid": 1000, "containerUid": 1000})
        if case == "canary-in-evidence":
            ev["journeys"][0]["observations"] = {r.canaries[0]: True}
        left_after = json.loads(state.read_text())
        still = [d for k, d in untouched if (d in left_after["containers"] or d in left_after["volumes"])]
        calls = [json.loads(l) for l in (tmp / "fake-calls.log").read_text().splitlines()]
        order_ok = True
        for i, c in enumerate(calls):
            if c[:1] == ["rm"] and c[-1] in (mine_id, tracked_id):
                order_ok = order_ok and any(x[:1] == ["stop"] and x[-1] == c[-1] for x in calls[:i])
        wrote, errs = write_evidence(tmp / "ev" / "host-evidence.json", ev, r.canaries)
        bad_forbidden = tl["aiboxForbiddenCalls"]
        removed_all = mine_id not in left_after["containers"] and tracked_id not in left_after["containers"] and f"{r.prefix}vol" not in left_after["volumes"] \
            and f"{r.prefix}decoy-vol" not in left_after["volumes"] and f"{r.prefix}compose_default" not in left_after["networks"]
        ok = (not bad_forbidden) and wrote and not any(cleanup["leftovers"].values()) and len(still) == len(untouched) and swapped in left_after["containers"] \
            and order_ok and removed_all and cleanup["inventoryRestored"]
        report = {"ok": ok, "case": case,
                  "cleanup": {"decoys": len(untouched), "decoysIntact": len(still), "refusedByProof": cleanup["refusedByProof"],
                              "leftovers": cleanup["leftovers"], "removedContainers": cleanup["containersRemoved"], "swappedRemains": swapped in left_after["containers"],
                              "stopBeforeRm": order_ok, "trackedResourcesRemoved": removed_all, "inventoryRestored": cleanup["inventoryRestored"],
                              "trackedDecoysChangedBeforeCleanup": decoys_changed_before},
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
    p.add_argument("--devcontainer", help="path of the pinned Dev Container CLI launcher (it must exec an absolute Node path)")
    p.add_argument("--aibox", help="absolute path of the linux/amd64 aibox binary under test")
    p.add_argument("--compose", help="absolute path of the pinned docker-compose executable (executables.compose of the policy)")
    p.add_argument("--buildx", help="absolute path of the pinned docker-buildx binary; installed as a CLI plugin of the run's own HOME")
    p.add_argument("--cli-archive", help="path of the vendored Dev Container CLI archive (its SHA-256 is checked and recorded)")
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
        return main_run(a)
    except Refusal as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except SafetyStop as e:
        print(f"stopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
