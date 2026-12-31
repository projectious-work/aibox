#!/usr/bin/env python3
"""V1-15 host gate: journeys J-PK-06 and J-PK-07 of processkit-integration@v1 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 -I scripts/verify-v1-15-host.py --confirm-disposable --aibox PATH --output ABS_DIR \\
        [--journey J-PK-06 ...] [--allow-root] [--registry-image IMAGE]
    python3 -I scripts/verify-v1-15-host.py --selftest [--selftest-case clean|forbidden-calls|leftover|canary|rmi-by-id|publish-all]

What it does, and does not do
  * It builds the fixture projects of docs/specs/processkit-integration/v1/fixtures with the pinned Dev Container
    CLI (0.89.0): `read-configuration`, `build`, `up`, and native `docker exec`. No aibox lifecycle command is
    used (V1-08 is absent). The aibox-owned Features are published to a local test registry first.
  * Cleanup removes only resources that this run created and can prove: a container whose full ID is in the
    ledger and whose labels carry this run's ID is stopped and then removed with `docker rm`; an image only if it
    was absent before the run and no container uses it (`docker rmi` by ID); a volume only if it was absent before
    the run, came from a ledger container's mounts and no container uses it (`docker volume rm`, last). It never
    uses -f or --force, -v or --volumes, never prunes, and removes nothing by name pattern. What it cannot prove
    it leaves and reports (exit 1).
  * Every external command runs under env -i with an allowlist (PATH, a fresh HOME, TMPDIR, LANG, the proxy
    variables, DOCKER_HOST only for a unix socket) and a timeout. docker is reached through a recorder shim
    (also for the Dev Container CLI and for scripts/v1-05-features.sh) that logs every call and refuses the
    forbidden calls of this script.
  * A canary (AIBOX-CANARY-<32 hex>) is the value of PKFIX_TOKEN in the register run; no file of the project,
    the recorder log or the evidence may hold it, in any form (the scanner proves itself first).
  * host-run.json holds only what schemas/host-evidence.schema.json allows; it is validated and scanned before
    it is written. --selftest runs the whole flow against a fake engine and fake Dev Container CLI: no Docker.

Exit status: 0 every selected journey passed; 1 a journey failed or the cleanup left a resource; 2 usage,
refusal or infrastructure error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

REPO = Path(__file__).resolve().parent.parent
SUITE = REPO / "tests" / "acceptance" / "v1-15"
sys.path.insert(0, str(SUITE))
from pk15 import schema as js  # noqa: E402
from pk15.canary import new_canary, scan_bytes, scanner_self_test  # noqa: E402
from pk15.j_merge import markers  # noqa: E402

SPEC = REPO / "docs" / "specs" / "processkit-integration" / "v1"
FIX = SPEC / "fixtures"
ALL_JOURNEYS = ["J-PK-06", "J-PK-07"]
CLI_VERSION = "0.89.0"
CLI_SHA256 = "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b"
CLI_ARCHIVE = REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz"
NODE_VERSION = "20.19.5"
NODE_SHA256 = "4eba5fbe1fb10753bc06e42f001a91c5cec16798b7764a3e9257adc59af47fe1"  # linux-x64
REGISTRY_IMAGE = "docker.io/library/registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"
REGISTRY = "localhost:5000/aibox-features"
LABEL_KEY = "aibox.verify.run"
OWNER_PREFIX = "ghcr.io/projectious-work/aibox-features"
NATIVE = [".mcp.json", ".claude/settings.json", ".codex/config.toml", ".codex/hooks.json", ".cursor/mcp.json", ".cursor/hooks.json"]
CONTENT = ["AGENTS.md", "context/NOTES.md"]
PKFIX_HOME = "/usr/local/share/pkfix"
REFUSAL_LINE = "pkfix: aibox-harness merge exited"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
# NODE_EXTRA_CA_CERTS: the CA of a proxy that inspects TLS, without which the Dev Container CLI (Node.js) reaches no registry
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "NODE_EXTRA_CA_CERTS")
SELFTEST_ENV = ("V115_FAKE_STATE", "V115_FAKE_CASE", "V115_FAKE_REPO", "V115_FAKE_PY")
# calls that are never made by this script, or by anything on this run, outside the final cleanup (the evidence list)
FORBIDDEN_ANY = re.compile(r"\b(volume prune|system prune|container prune|image prune|network prune|builder prune|buildx prune)\b|\brm\b.*\s(-[a-z]*v[a-z]*|--volumes)(\s|$)")


class Infrastructure(Exception):
    pass


class Refusal(Exception):
    pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def refusals(args, *, system=None, machine=None, euid=None, docker_host=None) -> list[str]:
    """The conditions under which the script refuses to start (a pure function, unit-tested)."""
    out = []
    if not args.confirm_disposable:
        out.append("--confirm-disposable is required: this script creates and removes containers, images and volumes")
    if (os.geteuid() if euid is None else euid) == 0 and not args.allow_root:
        out.append("refusing to run as root without --allow-root")
    if (system or platform.system()).lower() != "linux" or (machine or platform.machine()).lower() not in ("x86_64", "amd64"):
        out.append("the host journeys run on linux/amd64 only (targets.hostRuns)")
    if not args.output or not os.path.isabs(args.output) or os.path.exists(args.output):
        out.append("--output must name a new absolute directory")
    dh = os.environ.get("DOCKER_HOST") if docker_host is None else docker_host
    if dh and not dh.startswith("unix://"):
        out.append("a remote Docker endpoint is refused (targets.untestedUntilV1-22): DOCKER_HOST must be a unix socket")
    return out


# --------------------------------------------------------------------------- the recorder shim and the allowlisted runs
SHIM = r'''#!{py}
import os, sys
log, real = {log!r}, {real!r}
caller = os.environ.get("V115_CALLER", "other")
phase = os.environ.get("V115_PHASE", "run")
a = sys.argv[1:]
with open(log, "a") as f:
    f.write("%s\t%s\t%s\n" % (caller, phase, " ".join(a)))
if caller == "host":
    force = any(x in ("-f", "--force") for x in a) and a[:1] in (["rm"], ["rmi"], ["stop"], ["kill"]) or a[:2] in (["volume", "rm"], ["image", "rm"]) and any(x in ("-f", "--force") for x in a)
    bad = ("prune" in a) or force or (a[:1] == ["rm"] and any(x in ("-v", "--volumes") for x in a))
    if bad:
        with open(log, "a") as f:
            f.write("BLOCKED\t%s\t%s\n" % (phase, " ".join(a)))
        sys.stderr.write("recorder: refused a forbidden call of this script\n")
        sys.exit(126)
os.execv(real, [real] + a)
'''


def proxy_env(environ) -> dict:
    return {k: environ[k] for k in PROXY_VARS if environ.get(k)}


class Recorder:
    """Owns the run directory, the env allowlist, the docker shim and the resource ledger."""

    def __init__(self, work: Path, run_id: str, docker_host: str | None, *, fake: dict | None = None):
        self.work, self.run_id, self.docker_host = work, run_id, docker_host
        self.fake = fake or {}
        self.home = work / "home"
        self.bin = work / "bin"
        self.log = work / "docker-calls.log"
        self.path_prefix = [str(self.bin)]
        go = shutil.which("go")
        self.go_env: dict = {}
        if go and not fake:  # publishing workspace/runtime runs go build
            self.path_prefix.append(str(Path(go).resolve().parent))
            self.go_env = {"GOTOOLCHAIN": "local", "GOCACHE": str(work / "gocache"), "GOPATH": str(work / "gopath"), "GOFLAGS": "-modcacherw"}
        self.phase = "run"
        self.containers: list[str] = []
        self.images: list[str] = []
        self.volumes: list[str] = []
        self.extra_containers: list[str] = []
        self.before: dict[str, set] = {}
        for d in (self.home, self.bin, work / "tmp"):
            d.mkdir(parents=True, exist_ok=True)
        real = self.fake.get("docker") or shutil.which("docker")
        if not real:
            raise Infrastructure("docker is not on PATH")
        self.real_docker = os.path.realpath(real)
        shim = self.bin / "docker"
        shim.write_text(SHIM.format(py=sys.executable, log=str(self.log), real=self.real_docker))
        shim.chmod(0o755)
        self.log.touch()

    def env(self, extra: dict | None = None, caller: str = "other") -> dict:
        e = {"PATH": ":".join(self.path_prefix + ["/usr/local/bin", "/usr/bin", "/bin"]), "HOME": str(self.home), "TMPDIR": str(self.work / "tmp"), "LANG": "C",
             "V115_CALLER": caller, "V115_PHASE": self.phase, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", **self.go_env}
        if self.docker_host:
            e["DOCKER_HOST"] = self.docker_host
        e.update(proxy_env(os.environ))
        for k in SELFTEST_ENV:
            if self.fake and k in os.environ:
                e[k] = os.environ[k]
        e.update(extra or {})
        return e

    def run(self, argv, *, timeout=300, cwd=None, extra_env=None, check=False, stdin=None, caller="other"):
        try:
            cp = subprocess.run([str(a) for a in argv], env=self.env(extra_env, caller), cwd=str(cwd or self.work), input=stdin, capture_output=True,
                                timeout=timeout, start_new_session=True)
        except subprocess.TimeoutExpired as exc:
            raise Infrastructure(f"timeout after {timeout}s: {argv[0]} {argv[1] if len(argv) > 1 else ''}") from exc
        if check and cp.returncode != 0:
            raise Infrastructure(f"{argv[0]} {' '.join(map(str, argv[1:3]))} exit {cp.returncode}")
        return cp

    def calls(self) -> list[tuple[str, str, str]]:
        out = []
        for ln in self.log.read_text().splitlines():
            parts = ln.split("\t", 2)
            if len(parts) == 3:
                out.append((parts[0], parts[1], parts[2]))
        return out


FIXTURE_FEATURES = ["ai/claude", "ai/codex", "node/node", "workspace/runtime"]


def classify(calls, ledger_images: list[str]) -> tuple[int, list[str]]:
    """(forbidden count, the forbidden calls): prune of any kind, rm -v, a blocked own call, `volume rm` outside the cleanup
    phase, and `rmi` of an image that is not the run's own (R-PK-H3)."""
    bad = []
    for caller, phase, a in calls:
        if caller == "BLOCKED":
            bad.append(f"blocked: {a}")
        elif FORBIDDEN_ANY.search(a):
            bad.append(a)
        elif re.match(r"^volume rm\b", a) and phase != "cleanup":
            bad.append(a)
        elif re.match(r"^(rmi|image rm)\b", a):
            ids = [x for x in a.split()[1:] if not x.startswith("-")]
            if not ids or any(i not in ledger_images and f"sha256:{i}" not in ledger_images and not any(l.startswith(i) or l.split(":")[-1].startswith(i) for l in ledger_images) for i in ids):
                bad.append(a)
        elif caller == "host" and re.search(r"(^|\s)(-f|--force)(\s|$)", a) and re.match(r"^(rm|rmi|stop|kill)\b", a):
            bad.append(a)
    return len(bad), bad


class Evidence:
    def __init__(self):
        self.journeys: dict[str, dict] = {}

    def check(self, jid: str, cid: str, ok: bool, **extra):
        j = self.journeys.setdefault(jid, {"id": jid, "passed": True, "checks": []})
        j["checks"].append({"id": cid, "passed": bool(ok), **extra})
        if not ok and not extra.get("recordOnly"):
            j["passed"] = False

    def fail(self, jid: str):
        self.journeys.setdefault(jid, {"id": jid, "passed": False, "checks": []})["passed"] = False


def build_document(ev: Evidence, run: dict, selected: list[str], recorder: dict) -> dict:
    journeys = []
    for jid in ALL_JOURNEYS:
        if jid in ev.journeys:
            j = dict(ev.journeys[jid])
            if jid in selected and not j["checks"]:
                j["passed"] = False
            journeys.append(j)
        elif jid in selected:
            journeys.append({"id": jid, "passed": False, "checks": []})
    return {"schemaVersion": "aibox.processkit-host-evidence/v1", "run": run, "journeys": journeys, "recorder": recorder}


def finalize_evidence(doc: dict, schema: dict, canaries: list[str]) -> bytes:
    """Validate against host-evidence.schema.json and scan for every canary form; raise on any problem."""
    errors = js.validate(doc, schema)
    if errors:
        raise Infrastructure(f"the evidence does not validate: {errors[:3]}")
    data = (json.dumps(doc, indent=2) + "\n").encode()
    if scan_bytes(data, canaries):
        raise Infrastructure("the evidence holds a canary; it is not written")
    return data


def journey_dependencies(selected: list[str]) -> list[str]:
    """J-PK-07 continues in the container and the project copy of J-PK-06: it is refused when run alone."""
    return [f"J-PK-07 needs J-PK-06 (it detaches in that container and rebuilds that copy); select both"] if "J-PK-07" in selected and "J-PK-06" not in selected else []


# --------------------------------------------------------------------------- tools
def download(url: str, dest: Path, expected: str):
    h = hashlib.sha256()
    with urlopen(url, timeout=120) as r, dest.open("wb") as f:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != expected:
        dest.unlink(missing_ok=True)
        raise Infrastructure(f"SHA-256 mismatch for {url}")


def prepare_cli(rec: Recorder) -> None:
    if sha_file(CLI_ARCHIVE) != CLI_SHA256:
        raise Infrastructure("the vendored Dev Container CLI archive does not match its pinned digest")
    name = f"node-v{NODE_VERSION}-linux-x64.tar.gz"
    arc = rec.work / name
    download(f"https://nodejs.org/dist/v{NODE_VERSION}/{name}", arc, NODE_SHA256)
    node = rec.bin / "node"
    with tarfile.open(arc, "r:gz") as t:
        m = t.getmember(f"node-v{NODE_VERSION}-linux-x64/bin/node")
        if not m.isfile():
            raise Infrastructure("the Node archive holds no regular bin/node")
        with node.open("wb") as f:
            shutil.copyfileobj(t.extractfile(m), f)
    node.chmod(0o755)
    cli_dir = rec.work / "cli"
    with tarfile.open(CLI_ARCHIVE, "r:gz") as t:
        for m in t:
            if m.isfile() and (".." in m.name or m.name.startswith("/")):
                raise Infrastructure("unsafe entry in the CLI archive")
        t.extractall(cli_dir, filter="data")
    cli = cli_dir / "package" / "devcontainer.js"
    version = rec.run([node, cli, "--version"], timeout=60).stdout.decode().strip()
    if version != CLI_VERSION:
        raise Infrastructure(f"Dev Container CLI {version} is not the pinned {CLI_VERSION}")
    shim = rec.bin / "devcontainer"
    shim.write_text(f'#!/bin/sh\nexec "{node}" "{cli}" "$@"\n')
    shim.chmod(0o755)


# --------------------------------------------------------------------------- the pure helpers (unit-tested)
def prefix_replaced(text: str, registry: str = REGISTRY) -> str:
    return text.replace(OWNER_PREFIX, registry)


def without_feature(text: str, feature: str = "./pkfix") -> str:
    """The definition without the project-local Feature (by JSON key; the file is JSONC with full-line comments)."""
    head = "\n".join(ln for ln in text.splitlines() if ln.lstrip().startswith("//"))
    doc = json.loads("\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("//")))
    doc["features"].pop(feature, None)
    return (head + "\n" if head else "") + json.dumps(doc, indent=2) + "\n"


def personal_files() -> dict[str, str]:
    """The user's files of J-PK-06: personal entries, a personal pkfix-alpha without marker, a personal hook, a permissions member."""
    return {
        ".mcp.json": json.dumps({"mcpServers": {"mine": {"command": "/usr/bin/mine"}, "pkfix-alpha": {"command": "/usr/bin/personal-alpha"}}}, indent=2) + "\n",
        ".claude/settings.json": json.dumps({"permissions": {"allow": ["Bash(ls)"]},
                                              "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "/usr/bin/personal-hook"}]}]}}, indent=2) + "\n",
        ".cursor/mcp.json": json.dumps({"mcpServers": {"mine": {"command": "/usr/bin/mine"}}}, indent=2) + "\n",
    }


def mcp_state(files: dict[str, str | None]) -> dict:
    """What the journeys read from the harness files (pure; None is an absent file)."""
    out: dict = {"owned": {}, "mine": None, "alpha": None, "hook": False, "permissions": None, "cursor_marked": False}
    mcp = files.get(".mcp.json")
    if mcp:
        try:
            servers = json.loads(mcp).get("mcpServers", {})
        except ValueError:
            servers = {}
        out["mine"] = servers.get("mine")
        out["alpha"] = servers.get("pkfix-alpha")
    settings = files.get(".claude/settings.json")
    if settings:
        try:
            d = json.loads(settings)
            out["permissions"] = d.get("permissions")
            out["hook"] = "/usr/bin/personal-hook" in json.dumps(d.get("hooks", {}))
        except ValueError:
            pass
    for p in (".mcp.json", ".claude/settings.json", ".codex/config.toml", ".codex/hooks.json"):
        if files.get(p):
            out["owned"][p] = sorted(markers(p, files[p], "pkfix"))
    for p in (".cursor/mcp.json", ".cursor/hooks.json"):
        if files.get(p) and "_aibox_managed" in files[p]:
            out["cursor_marked"] = True
    return out


def tree_digest(files: dict[str, str | None]) -> str:
    h = hashlib.sha256()
    for k in sorted(files):
        h.update(f"{k}\0{files[k] if files[k] is not None else '<absent>'}\0".encode())
    return h.hexdigest()


def engine_version(raw: str) -> str:
    m = re.match(r"^(\d+\.\d+(?:\.\d+)?)", raw or "")
    return m.group(1) if m else "0.0"


# --------------------------------------------------------------------------- the run
class Host:
    def __init__(self, rec: Recorder, ev: Evidence, aibox: Path | None, registry_image: str, *, fake: bool = False):
        self.rec, self.ev, self.aibox, self.registry_image, self.fake = rec, ev, aibox, registry_image, fake
        self.canaries: list[str] = []
        self.commit = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
        self.engine_raw = "0"
        self.cid: str | None = None
        self.wd: str | None = None
        self.projects: dict[str, Path] = {}
        self.originals: dict[str, str] = {}
        self.cleanup_report: dict = {"removed": {"containers": 0, "images": 0, "volumes": 0}, "refused": [], "leftover": []}

    # -- plumbing
    def docker(self, *a, timeout=300, check=False, stdin=None):
        return self.rec.run(["docker", *a], timeout=timeout, check=check, stdin=stdin, caller="host")

    def dc(self, *a, timeout=1800, check=False):
        return self.rec.run(["devcontainer", *a, "--log-level", "info"], timeout=timeout, check=check)

    def exec(self, cmd: str, timeout=120, stdin=None, cid=None, workdir=True):
        a = ["exec"] + (["-i"] if stdin is not None else []) + (["-w", self.wd] if self.wd and workdir else []) + [cid or self.cid, "sh", "-c", cmd]
        return self.docker(*a, timeout=timeout, stdin=stdin)

    def out_of(self, cmd, **kw) -> str:
        return self.exec(cmd, **kw).stdout.decode(errors="replace").strip()

    def inventory(self) -> dict[str, set]:
        return {"containers": set(self.docker("ps", "-a", "-q", "--no-trunc").stdout.decode().split()),
                "images": set(self.docker("image", "ls", "-q", "--no-trunc").stdout.decode().split()),
                "volumes": set(self.docker("volume", "ls", "-q").stdout.decode().split())}

    def start_registry(self):
        cp = self.docker("run", "-d", "--label", f"{LABEL_KEY}={self.rec.run_id}", "-p", "127.0.0.1:5000:5000", self.registry_image, check=True)
        cid = cp.stdout.decode().strip()
        if HEX64.match(cid):
            self.rec.extra_containers.append(cid)
        info = self.inspect(cid)
        if info and info.get("Image") and info["Image"] not in self.rec.images:
            self.rec.images.append(info["Image"])
        for m in (info or {}).get("Mounts") or []:  # the anonymous volume of the registry image
            if m.get("Type") == "volume" and m.get("Name") and m["Name"] not in self.rec.volumes:
                self.rec.volumes.append(m["Name"])
        if self.fake:
            return
        for _ in range(30):
            if self.rec.run(["sh", "-c", "wget -q -O- http://127.0.0.1:5000/v2/ >/dev/null 2>&1 || curl -fsS http://127.0.0.1:5000/v2/ >/dev/null"], timeout=10).returncode == 0:
                return
            time.sleep(1)
        raise Infrastructure("the test registry did not start")

    def publish_argv(self) -> list[str]:
        """Only the Features that the fixture needs (H-2); the whole catalog would build every Go binary on a translated host."""
        argv = ["bash", str(REPO / "scripts/v1-05-features.sh"), "publish", "--registry", REGISTRY]
        if os.environ.get("V115_REGRESSION") != "publish-all":
            for f in FIXTURE_FEATURES:
                argv += ["--feature", f]
        return argv

    def publish_features(self):
        argv = self.publish_argv()
        given = [argv[i + 1] for i, x in enumerate(argv) if x == "--feature" and i + 1 < len(argv)]
        if sorted(given) != sorted(FIXTURE_FEATURES):
            raise Infrastructure(f"publish would build {given or 'the whole catalog'}, not exactly {FIXTURE_FEATURES}")
        if self.fake:
            return
        cp = self.rec.run(argv, cwd=REPO, timeout=3000)
        if cp.returncode != 0:
            raise Infrastructure("publishing the aibox-owned Features failed (exit %d, or the 3000 s limit)" % cp.returncode)

    def inspect(self, ident: str):
        cp = self.docker("inspect", ident)
        try:
            return json.loads(cp.stdout)[0] if cp.returncode == 0 else None
        except (ValueError, IndexError):
            return None

    def track(self, info: dict) -> None:
        """Ledger a container (by full ID) with its image and the volumes it mounts, after the proof that it is this run's."""
        cid = info.get("Id", "")
        if not HEX64.match(cid) or (info.get("Config", {}).get("Labels") or {}).get(LABEL_KEY) != self.rec.run_id:
            return
        if cid not in self.rec.containers:
            self.rec.containers.append(cid)
        if info.get("Image") and info["Image"] not in self.rec.images:
            self.rec.images.append(info["Image"])
        for m in info.get("Mounts") or []:
            if m.get("Type") == "volume" and m.get("Name") and m["Name"] not in self.rec.volumes:
                self.rec.volumes.append(m["Name"])

    def sweep(self):
        for cid in self.docker("ps", "-a", "-q", "--no-trunc", "--filter", f"label={LABEL_KEY}={self.rec.run_id}").stdout.decode().split():
            info = self.inspect(cid)
            if info:
                self.track(info)

    def prepare_project(self, name: str, with_feature=True) -> Path:
        dst = self.rec.work / name
        shutil.copytree(FIX / ("project" if with_feature else "project-harness-only"), dst)
        dj = dst / ".devcontainer" / "devcontainer.json"
        dj.write_text(prefix_replaced(dj.read_text()))
        feature = dst / ".devcontainer" / "pkfix" / "devcontainer-feature.json"
        if feature.is_file():  # its installsAfter names an aibox Feature; the CLI resolves that reference too
            feature.write_text(prefix_replaced(feature.read_text()))
        self.projects[name] = dst
        return dst

    def git_commit(self, project: Path):
        env = {"GIT_AUTHOR_NAME": "v115", "GIT_AUTHOR_EMAIL": "v115@example.invalid", "GIT_COMMITTER_NAME": "v115", "GIT_COMMITTER_EMAIL": "v115@example.invalid"}
        for argv in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "fixture"]):
            self.rec.run(argv, cwd=project, extra_env=env, check=True, timeout=60)

    def open_up(self, project: Path, rebuild=False) -> tuple[bool, str]:
        """`devcontainer up`; returns (success, stderr+stdout text). The id labels carry the run ID."""
        a = ["up", "--workspace-folder", str(project), "--id-label", f"{LABEL_KEY}={self.rec.run_id}", "--id-label", f"aibox.verify.project={project.name}"]
        if rebuild:
            a += ["--remove-existing-container", "--build-no-cache"]
        cp = self.dc(*a)
        text = cp.stderr.decode(errors="replace") + cp.stdout.decode(errors="replace")
        if cp.returncode != 0:
            return False, text
        try:
            doc = json.loads(cp.stdout.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            return False, text
        if doc.get("outcome") != "success":
            return False, text
        self.cid = doc.get("containerId")
        self.wd = doc.get("remoteWorkspaceFolder") or self.wd
        if self.cid:
            info = self.inspect(self.cid)
            if info:
                self.track(info)
        self.sweep()
        return True, text

    def read_files(self, paths=NATIVE + CONTENT) -> dict[str, str | None]:
        out = {}
        for p in paths:
            r = self.exec(f'if [ -f "{p}" ]; then cat "{p}"; else echo __ABSENT__ >&2; exit 3; fi')
            out[p] = r.stdout.decode(errors="replace") if r.returncode == 0 else None
        return out

    def no_runtime_socket(self) -> bool:
        info = self.inspect(self.cid) or {}
        mounts = json.dumps(info.get("Mounts") or []) + json.dumps((info.get("HostConfig") or {}).get("Binds") or [])
        hc = info.get("HostConfig") or {}
        sock = self.exec("ls /var/run/docker.sock /run/docker.sock /var/run/podman/podman.sock /run/podman/podman.sock 2>/dev/null; true").stdout.decode().strip()
        return "docker.sock" not in mounts and "podman.sock" not in mounts and not sock and not hc.get("Privileged") and not hc.get("CapAdd")

    def scan_text(self, texts: list[str]) -> int:
        return len(scan_bytes("\n".join(texts).encode(), self.canaries))

    def recorder_clean(self) -> bool:
        n, bad = classify(self.rec.calls(), self.rec.images)
        if bad:
            print("recorder: forbidden calls: " + "; ".join(bad[:5]), file=sys.stderr)
        return n == 0 and bool(self.rec.calls())

    # -- journeys
    def j06(self):
        J = "J-PK-06"
        canary = new_canary()
        self.canaries.append(canary)
        a = self.prepare_project("project-a")
        for rel, text in personal_files().items():
            (a / rel).parent.mkdir(parents=True, exist_ok=True)
            (a / rel).write_text(text)
        self.git_commit(a)
        b = self.rec.work / "project-b"
        shutil.copytree(a, b)
        self.projects["project-b"] = b
        (b / ".mcp.json").write_text("{ this is not json\n")
        self.git_commit_amend(b)
        for p in (a, b):
            self.world_writable(p)
        self.originals = {k: v for k, v in personal_files().items()}
        for rel in CONTENT:
            self.originals[rel] = (a / rel).read_text()
        cfg = self.dc("read-configuration", "--workspace-folder", str(a))
        built = self.dc("build", "--workspace-folder", str(a), "--image-name", f"aibox-verify/{self.rec.run_id}-a:latest")
        opened, up_text = self.open_up(a)
        self.ev.check(J, "project_builds", cfg.returncode == 0 and built.returncode == 0 and opened)
        if not opened:
            self.ev.fail(J)
            return
        # state straight after `up`: what the Feature's postCreateCommand did
        first = self.read_files()
        st = mcp_state(first)
        owned_n = sum(len(v) for v in st["owned"].values())
        feature_ok = self.exec(f"test -x {PKFIX_HOME}/pkfix-merge.sh && command -v aibox-harness").returncode == 0
        self.ev.check(J, "feature_installed", feature_ok)
        owned_ok = st["owned"].get(".mcp.json") == ["pkfix-beta", "pkfix-gamma"] and st["owned"].get(".claude/settings.json") == ["pkfix-gate"]
        self.ev.check(J, "postcreate_ran_merge", owned_ok)
        elsewhere = self.out_of("ls / $HOME /tmp 2>/dev/null | grep -c '^.mcp.json$' || true")
        self.ev.check(J, "postcreate_project_is_workspace", owned_ok and elsewhere in ("", "0"))
        status_git = self.out_of("git -c safe.directory='*' status --porcelain")
        in_git = ".mcp.json" in status_git and ".claude/settings.json" in status_git
        self.ev.check(J, "entries_marked_owner", owned_ok and st["cursor_marked"] is False and in_git, count=owned_n)
        self.ev.check(J, "personal_mcp_preserved", st["mine"] == {"command": "/usr/bin/mine"} and st["alpha"] == {"command": "/usr/bin/personal-alpha"})
        self.ev.check(J, "personal_hook_preserved", st["hook"] and st["permissions"] == {"allow": ["Bash(ls)"]})
        self.ev.check(J, "cursor_not_written", first.get(".cursor/mcp.json") == self.originals[".cursor/mcp.json"] and first.get(".cursor/hooks.json") is None)
        self.ev.check(J, "content_files_untouched", all(first.get(r) == self.originals[r] for r in CONTENT), digest=tree_digest({r: first.get(r) for r in CONTENT}))
        # the second run, with the canary as the value of PKFIX_TOKEN (never on an argument list)
        reg = self.exec(f"PKFIX_TOKEN=\"$(cat)\" {PKFIX_HOME}/pkfix-merge.sh register", stdin=canary.encode())
        second = self.read_files()
        stat_ = self.exec(f"{PKFIX_HOME}/pkfix-merge.sh status")
        third = self.read_files()
        unchanged = reg.returncode == 0 and stat_.returncode == 0 and second == first and third == first
        self.ev.check(J, "second_run_unchanged", unchanged, digest=tree_digest(second), count=len(second))
        listed = all(n in stat_.stdout.decode(errors="replace") for n in ("pkfix-beta", "pkfix-gamma", "pkfix-gate"))
        self.ev.check(J, "second_run_unchanged", listed, recordOnly=True)  # status lists the entries (R-PK-H4: the JSON output of the merge is the list)
        self.ev.check(J, "no_runtime_socket", self.no_runtime_socket())
        # the second copy: a refused file never fails the container creation
        opened_b, text_b = self.open_up_other(b)
        refusal_lines = [ln for ln in text_b.splitlines() if REFUSAL_LINE in ln]
        b_after = (b / ".mcp.json").read_text()
        self.ev.check(J, "postcreate_exit_nonfatal", opened_b and b_after == "{ this is not json\n" and len(refusal_lines) == 1, count=len(refusal_lines))
        leaked = self.scan_text([t for t in first.values() if t] + [t for t in second.values() if t] + [b_after, up_text, text_b]) \
            + len(scan_bytes(self.rec.log.read_bytes(), self.canaries))
        self.ev.check(J, "recorder_clean", self.recorder_clean() and leaked == 0)

    def open_up_other(self, project: Path) -> tuple[bool, str]:
        """`up` of another copy: the shell of the first container stays the current one."""
        keep = (self.cid, self.wd)
        ok, text = self.open_up(project)
        self.cid, self.wd = keep
        return ok, text

    def git_commit_amend(self, project: Path):
        env = {"GIT_AUTHOR_NAME": "v115", "GIT_AUTHOR_EMAIL": "v115@example.invalid", "GIT_COMMITTER_NAME": "v115", "GIT_COMMITTER_EMAIL": "v115@example.invalid"}
        self.rec.run(["git", "add", "-A"], cwd=project, extra_env=env, check=True, timeout=60)
        self.rec.run(["git", "commit", "-q", "-m", "invalid mcp file"], cwd=project, extra_env=env, check=True, timeout=60)

    def world_writable(self, project: Path):
        """The container user is uid 1000; the disposable copy may belong to another host uid (R-PK-H1)."""
        for dirpath, dirs, files in os.walk(project):
            for n in dirs + files:
                p = Path(dirpath) / n
                if not p.is_symlink():
                    p.chmod(p.stat().st_mode | 0o666 | (0o111 if p.is_dir() else 0))
        project.chmod(0o777)

    def j07(self):
        J = "J-PK-07"
        a = self.projects["project-a"]
        if not self.cid:
            self.ev.fail(J)
            return
        # (a) detach in the container of J-PK-06, then remove ./pkfix, rebuild and up
        before = self.read_files()
        det = self.exec(f"{PKFIX_HOME}/pkfix-merge.sh detach")
        after = self.read_files()
        st = mcp_state(after)
        removed = det.returncode == 0 and not any(st["owned"].values())
        self.ev.check(J, "detach_removes_owned_only", removed and st["alpha"] == {"command": "/usr/bin/personal-alpha"}, count=sum(len(v) for v in mcp_state(before)["owned"].values()))
        self.ev.check(J, "detach_keeps_personal", st["mine"] == {"command": "/usr/bin/mine"} and st["hook"] and st["permissions"] == {"allow": ["Bash(ls)"]}
                      and after.get(".cursor/mcp.json") == self.originals[".cursor/mcp.json"])
        dj = a / ".devcontainer" / "devcontainer.json"
        dj.write_text(without_feature(dj.read_text()))
        built = self.dc("build", "--workspace-folder", str(a), "--image-name", f"aibox-verify/{self.rec.run_id}-a2:latest")
        opened, _ = self.open_up(a, rebuild=True)
        gone_a = opened and self.exec(f"test ! -e {PKFIX_HOME} && ! command -v pkfix-merge.sh").returncode == 0
        files_a = self.read_files() if opened else {}
        # (b) the harness-only copy
        c = self.prepare_project("project-c", with_feature=False)
        for rel, text in personal_files().items():
            (c / rel).parent.mkdir(parents=True, exist_ok=True)
            (c / rel).write_text(text)
        self.git_commit(c)
        self.world_writable(c)
        built_c = self.dc("build", "--workspace-folder", str(c), "--image-name", f"aibox-verify/{self.rec.run_id}-c:latest")
        opened_c, _ = self.open_up(c)
        self.ev.check(J, "project_builds", bool(opened and opened_c and built.returncode == 0 and built_c.returncode == 0))
        if not opened_c:
            self.ev.fail(J)
            return
        probes = [
            f"test ! -e {PKFIX_HOME}", "test -z \"$(command -v pkfix-merge.sh)\"",
            "! ls /usr/local/share | grep -qi pkfix", "! ls /usr/local/bin | grep -qi pkfix",
            "! ps -eo args | grep -i '[p]kfix'", "! ps -eo args | grep -i '[p]rocesskit'",
            "! env | grep -i '^PKFIX_\\|processkit'", "! cat /proc/self/mountinfo | grep -qi 'pkfix\\|processkit'",
            "[ -z \"$(find /usr/local/ /opt/ /etc/ -xdev \\( -iname '*processkit*' -o -iname '*pkfix*' \\) 2>/dev/null | head -1)\" ]",
        ]
        results = [self.exec(p).returncode == 0 for p in probes]
        self.ev.check(J, "harness_only_has_no_content_parts", gone_a and all(results) and files_a.get(".mcp.json") is not None, count=len(probes) + 1)
        plan = self.exec("aibox-harness plan --format json")
        try:
            plan_ok = plan.returncode == 0 and any(h.get("id") == "claude" for h in json.loads(plan.stdout).get("harnesses", []))
        except ValueError:
            plan_ok = False
        dry = self.exec("aibox-harness launch claude --dry-run --format json")
        pty = self.exec("command -v script >/dev/null || exit 127; printf 'exit\\n' | timeout 30 script -qec 'aibox-harness launch claude' /dev/null", timeout=90)
        states = self.inspect_equal(a, c)
        self.ev.check(J, "harness_only_harnesses_work", plan_ok and dry.returncode == 0 and pty.returncode not in (2, 126, 127) and states)
        self.ev.check(J, "content_files_untouched", all(files_a.get(r) == self.originals[r] for r in CONTENT), digest=tree_digest({r: files_a.get(r) for r in CONTENT}))
        self.ev.check(J, "no_runtime_socket", self.no_runtime_socket())
        self.ev.check(J, "recorder_clean", self.recorder_clean())

    def inspect_equal(self, with_feature_project: Path, harness_only: Path) -> bool:
        """aibox inspect on the host for both projects: data.harnessState is equal (the first project has had its Feature removed again, so the
        original fixture is inspected from the specification)."""
        if not self.aibox:
            return False
        states = []
        for proj in (FIX / "project", FIX / "project-harness-only"):
            cp = self.rec.run([self.aibox, "inspect", "--context", "local", "--project", str(proj), "--format", "json"], timeout=120)
            try:
                states.append(json.loads(cp.stdout)["data"]["harnessState"])
            except (ValueError, KeyError, TypeError):
                return False
        return states[0] == states[1]

    def image_proof(self, img: str) -> str | None:
        """Why an image that appeared during the run is this run's (R-PK-H3), or None. Only an image that was absent before the run counts."""
        if img in self.rec.before.get("images", set()):
            return None
        cp = self.docker("image", "inspect", img)
        try:
            info = json.loads(cp.stdout)[0]
        except (ValueError, IndexError):
            return None
        tags = info.get("RepoTags") or []
        if any(t.startswith(f"aibox-verify/{self.rec.run_id}-") for t in tags):
            return "named for this run"
        base = re.search(r"^FROM\s+\S+@(sha256:[0-9a-f]{64})", (FIX / "project/.devcontainer/Dockerfile").read_text(), re.M)
        if base and any(d.endswith(base.group(1)) for d in info.get("RepoDigests") or []):
            return "the pinned base image of the fixture Dockerfile"
        if "devcontainer.metadata" in ((info.get("Config") or {}).get("Labels") or {}) or any(t.startswith("vsc-") for t in tags):
            return "built by the Dev Container CLI"
        return None

    def image_tags(self, image: str) -> list[str]:
        cp = self.docker("image", "inspect", image)
        try:
            return [t for t in (json.loads(cp.stdout)[0].get("RepoTags") or []) if t and t != "<none>:<none>"]
        except (ValueError, IndexError):
            return []

    # -- cleanup of exactly this run's resources (proof first, no -f, no prune)
    def cleanup(self):
        self.rec.phase = "cleanup"
        rep = self.cleanup_report
        d = lambda *a: self.docker(*a, timeout=120)  # noqa: E731
        for cid in list(dict.fromkeys(self.rec.containers + self.rec.extra_containers)):
            info = self.inspect(cid)
            if info is None:
                continue
            if info.get("Id") != cid or (info.get("Config", {}).get("Labels") or {}).get(LABEL_KEY) != self.rec.run_id:
                rep["refused"].append(f"container {cid[:12]}: the proof failed")
                continue
            if (info.get("State") or {}).get("Status") in ("running", "restarting", "paused"):
                d("stop", cid)
            if d("rm", cid).returncode == 0 and self.inspect(cid) is None:
                rep["removed"]["containers"] += 1
            else:
                rep["leftover"].append(f"container {cid[:12]}")
        # Images: everything this run added to the inventory since the before-inventory (pulled, built, the vsc- parents),
        # removed by tag (the last untag deletes the image), children first, never -f (H-1). An image that carries
        # several tags is refused by `rmi <id>`, so an id is used only for an image without tags.
        before_images = self.rec.before.get("images", set())
        for i in self.docker("image", "ls", "-q", "--no-trunc").stdout.decode().split():
            if i not in before_images and i not in self.rec.images:
                self.rec.images.append(i)
        pending = [i for i in self.rec.images if i not in before_images]
        tags = {i: self.image_tags(i) for i in pending}
        for ts in tags.values():
            for t in ts:
                if t not in self.rec.images:
                    self.rec.images.append(t)
        by_id = os.environ.get("V115_REGRESSION") == "rmi-by-id"
        for _ in range(6):
            for i in list(pending):
                if self.docker("image", "inspect", i).returncode != 0:
                    pending.remove(i)
                    continue
                if d("ps", "-a", "-q", "--filter", f"ancestor={i}").stdout.decode().strip():
                    continue
                for t in ([] if by_id else self.image_tags(i)):
                    d("rmi", t)
                if self.docker("image", "inspect", i).returncode == 0:
                    d("rmi", i)
                if self.docker("image", "inspect", i).returncode != 0:
                    pending.remove(i)
                    rep["removed"]["images"] += 1
            if not pending:
                break
        for i in pending:
            if d("ps", "-a", "-q", "--filter", f"ancestor={i}").stdout.decode().strip():
                rep["refused"].append(f"image {i[:19]}: a container uses it")
            else:
                rep["leftover"].append(f"image {i[:19]}")
        for v in self.rec.volumes:  # the explicit, last step
            if v in self.rec.before.get("volumes", set()):
                continue
            if d("ps", "-a", "-q", "--filter", f"volume={v}").stdout.decode().strip():
                rep["refused"].append(f"volume {v}: a container uses it")
                continue
            if d("volume", "rm", v).returncode == 0:
                rep["removed"]["volumes"] += 1
            else:
                rep["leftover"].append(f"volume {v}")
        after = self.inventory()
        extra = {k: sorted(after[k] - self.rec.before.get(k, set())) for k in after}
        for k, names in extra.items():
            for n in names:
                tag = f"{k[:-1]} {n[:19]}"
                if tag not in rep["leftover"] and not any(tag in x for x in rep["refused"]):
                    rep["leftover"].append(tag)


# --------------------------------------------------------------------------- the fake engine of the selftest
FAKE_ENGINE = r'''#!{py}
"""A fake Docker engine and a fake Dev Container CLI for `verify-v1-15-host.py --selftest` (no Docker)."""
import hashlib, json, os, re, shutil, subprocess, sys, uuid
from pathlib import Path
S = Path(os.environ["V115_FAKE_STATE"])
CASE = os.environ.get("V115_FAKE_CASE", "clean")
REPO = Path(os.environ["V115_FAKE_REPO"])
PY = os.environ["V115_FAKE_PY"]
state = json.loads(S.read_text()) if S.exists() else {"containers": {}, "images": {}, "volumes": {"preexisting-volume": {}}, "n": 0}
state["images"].setdefault("sha256:" + "ab" * 32, {"pre": True})
who = os.path.basename(sys.argv[0])
a = sys.argv[1:]

def save():
    S.write_text(json.dumps(state))

def hid():
    state["n"] += 1
    return hashlib.sha256(("c%d" % state["n"]).encode()).hexdigest()

def labels(args):
    out = {}
    for i, x in enumerate(args):
        if x in ("--label", "--id-label") and i + 1 < len(args):
            k, _, v = args[i + 1].partition("=")
            out[k] = v
    return out

def root(cid):
    return Path(state["containers"][cid]["root"])

def sub(cmd, cid):
    c = state["containers"][cid]
    r = c["root"]
    cmd = cmd.replace("/usr/local/", r + "/usr/local/").replace(c["wd"], c["project"])
    # a container has its own /run: without this, the runtime socket of this machine fails no_runtime_socket
    cmd = cmd.replace(" /var/run/", " " + r + "/var/run/").replace(" /run/", " " + r + "/run/")
    return cmd

def docker():
    global a
    if a[:1] == ["info"]:
        print(json.dumps({"OSType": "linux", "Architecture": "x86_64", "ServerVersion": "27.3.1"})); return 0
    if a[:1] == ["version"]:
        print("27.3.1"); return 0
    if a[:1] == ["run"]:
        cid = hid()
        img = "sha256:" + hashlib.sha256(a[-1].encode()).hexdigest()
        state["images"].setdefault(img, {})["tags"] = [a[-1]]
        state["containers"][cid] = {"labels": labels(a), "image": img, "status": "running", "root": "", "wd": "", "project": "", "mounts": []}
        save(); print(cid); return 0
    if a[:1] == ["ps"]:
        ids = list(state["containers"])
        for i, x in enumerate(a):
            if x == "--filter":
                f = a[i + 1]
                if f.startswith("label="):
                    k, _, v = f[6:].partition("=")
                    ids = [c for c in ids if state["containers"][c]["labels"].get(k) == v]
                elif f.startswith("volume="):
                    ids = [c for c in ids if f[7:] in [m["Name"] for m in state["containers"][c]["mounts"]]]
                elif f.startswith("ancestor="):
                    ids = [c for c in ids if state["containers"][c]["image"] == f[9:]]
        print("\n".join(ids)); return 0
    if a[:1] == ["inspect"]:
        c = state["containers"].get(a[-1])
        if c is None:
            sys.stderr.write("No such object\n"); return 1
        print(json.dumps([{"Id": a[-1], "Image": c["image"], "Config": {"Labels": c["labels"]}, "State": {"Status": c["status"]},
                           "HostConfig": {"Privileged": False, "CapAdd": None, "PidMode": ""}, "Mounts": c["mounts"]}])); return 0
    if a[:1] == ["exec"]:
        i = a.index("sh")
        cid, cmd = a[i - 1], a[i + 2]
        c = state["containers"].get(cid)
        if c is None or c["status"] != "running":
            return 1
        env = {"PATH": c["root"] + "/usr/local/bin:/usr/bin:/bin", "HOME": c["root"] + "/home", "LANG": "C", "PKFIX_HOME": c["root"] + "/usr/local/share/pkfix"}
        if "PKFIX_HOME" in env and not Path(env["PKFIX_HOME"]).exists():
            env.pop("PKFIX_HOME")
        # a container has its own process list: without this, a process of this machine that names the product fails the selftest
        r = subprocess.run(["sh", "-c", "ps() { printf 'COMMAND\\nsleep infinity\\n'; }\n" + sub(cmd, cid)], cwd=c["project"], env=env, stdin=sys.stdin if "-i" in a[:i] else subprocess.DEVNULL)
        return r.returncode
    if a[:1] == ["stop"]:
        c = state["containers"].get(a[-1])
        if c is None: return 1
        c["status"] = "exited"; save(); return 0
    if a[:1] == ["rm"]:
        c = state["containers"].get(a[-1])
        if c is None: return 1
        if c["status"] == "running" and "-f" not in a:
            sys.stderr.write("cannot remove a running container\n"); return 1
        if CASE == "leftover" and c["labels"].get("aibox.verify.project") == "project-b":
            return 1
        state["containers"].pop(a[-1]); save(); return 0
    if a[:1] == ["rmi"]:
        ref = a[-1]
        if ref in state["images"]:
            im = state["images"][ref]
            if len(im.get("tags", [])) > 1:
                sys.stderr.write("image is referenced in multiple repositories\n"); return 1
            ident = ref
        else:
            ident = next((i for i, im in state["images"].items() if ref in im.get("tags", [])), None)
            if ident is None:
                return 1
            state["images"][ident]["tags"].remove(ref)
            if state["images"][ident]["tags"]:
                save(); return 0
        if any(c["image"] == ident for c in state["containers"].values()):
            return 1
        state["images"].pop(ident, None); save(); return 0
    if a[:2] == ["image", "inspect"]:
        if a[-1] not in state["images"]:
            return 1
        im = state["images"][a[-1]]
        print(json.dumps([{"Id": a[-1], "RepoTags": im.get("tags", []), "RepoDigests": [], "Config": {"Labels": im.get("labels", {})}}])); return 0
    if a[:2] == ["image", "ls"]:
        print("\n".join(state["images"])); return 0
    if a[:2] == ["volume", "ls"]:
        print("\n".join(state["volumes"])); return 0
    if a[:2] == ["volume", "rm"]:
        state["volumes"].pop(a[2], None); save(); return 0
    sys.stderr.write("fake docker: unsupported " + " ".join(a) + "\n"); return 1

def feature_json(project):
    t = (project / ".devcontainer" / "devcontainer.json").read_text()
    return json.loads("\n".join(l for l in t.splitlines() if not l.lstrip().startswith("//")))

def up(project, idl):
    doc = feature_json(project)
    key = hashlib.sha256((str(project) + str(sorted(idl.items()))).encode()).hexdigest()[:12]
    old = [c for c, v in state["containers"].items() if v["project"] == str(project)]
    for c in old:
        subprocess.run(["docker", "rm", "-f", c], capture_output=True)   # the CLI's own removal, through the recorder shim
        state["containers"].pop(c, None)
    cid = hid()
    img = "sha256:" + hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()
    im = state["images"].setdefault(img, {"labels": {"devcontainer.metadata": "[]"}})
    im.setdefault("tags", [])
    if f"vsc-{project.name}-{key}-features" not in im["tags"]:
        im["tags"].append(f"vsc-{project.name}-{key}-features")   # identical inputs share one ID under several tags, as BuildKit does
    state["multi_tag_seen"] = max(state.get("multi_tag_seen", 0), len(im["tags"]))
    root_dir = S.parent / ("root-" + cid[:12])
    (root_dir / "usr/local/bin").mkdir(parents=True)
    (root_dir / "home").mkdir()
    vol = "aibox-home-" + key
    state["volumes"].setdefault(vol, {})
    wd = "/workspaces/" + project.name
    state["containers"][cid] = {"labels": idl, "image": img, "status": "running", "root": str(root_dir), "wd": wd, "project": str(project),
                                "mounts": [{"Type": "volume", "Name": vol, "Destination": "/home/aibox"}]}
    feats = list(doc.get("features", {}))
    if any(f.endswith("workspace/runtime:1") for f in feats):
        w = root_dir / "usr/local/bin/aibox-harness"
        w.write_text('#!/bin/sh\nexec %s %s %s harness %s "$@"\n' % (PY, REPO / "tests/acceptance/v1-15/unit/fakes/fake_product.py", str(REPO), "merge_writes_env_value" if CASE == "canary" else "-"))
        w.chmod(0o755)
    save()
    log = []
    if "./pkfix" in feats:
        home = root_dir / "usr/local/share/pkfix"
        home.mkdir(parents=True)
        for n in ("managed-entries.json", "empty-entries.json", "pkfix-merge.sh"):
            shutil.copy2(project / ".devcontainer/pkfix" / n, home / n)
        env = {"PATH": str(root_dir / "usr/local/bin") + ":/usr/bin:/bin", "PKFIX_HOME": str(home), "HOME": str(root_dir / "home")}
        r = subprocess.run(["sh", str(home / "pkfix-merge.sh"), "postcreate"], cwd=str(project), env=env, capture_output=True, text=True)
        sys.stderr.write(r.stderr)
        if CASE == "forbidden-calls":
            subprocess.run(["docker", "volume", "prune", "--force"], capture_output=True)
    print(json.dumps({"outcome": "success", "containerId": cid, "remoteUser": "aibox", "remoteWorkspaceFolder": wd}))
    return 0

def devcontainer():
    if a[:1] == ["--version"]:
        print("0.89.0"); return 0
    ws = Path(a[a.index("--workspace-folder") + 1]) if "--workspace-folder" in a else None
    if a[0] == "read-configuration":
        print(json.dumps({"configuration": feature_json(ws)})); return 0
    if a[0] == "build":
        img = "sha256:" + hashlib.sha256(json.dumps(feature_json(ws), sort_keys=True).encode()).hexdigest()
        tg = state["images"].setdefault(img, {}).setdefault("tags", [])
        tg.append(a[a.index("--image-name") + 1]); save()
        print(json.dumps({"outcome": "success", "imageName": [a[a.index("--image-name") + 1]]})); return 0
    if a[0] == "up":
        return up(ws, labels(a))
    return 1

sys.exit(devcontainer() if who == "devcontainer" else docker())
'''


def fake_toolchain(tmp: Path, case: str) -> dict:
    """The fake docker and devcontainer executables and the env of the selftest."""
    d = tmp / "fake"
    d.mkdir()
    engine = FAKE_ENGINE.replace("{py}", sys.executable)
    for n in ("docker", "devcontainer"):
        (d / n).write_text(engine.replace("who = os.path.basename(sys.argv[0])", f"who = {n!r}"))
        (d / n).chmod(0o755)
    os.environ.update({"V115_FAKE_STATE": str(d / "state.json"), "V115_FAKE_CASE": case, "V115_FAKE_REPO": str(REPO), "V115_FAKE_PY": sys.executable})
    return {"docker": str(d / "docker"), "devcontainer": str(d / "devcontainer")}


# --------------------------------------------------------------------------- main
def run_all(args, *, fake: dict | None = None) -> tuple[int, dict]:
    selected = args.journey or ALL_JOURNEYS
    aibox = Path(args.aibox).resolve() if args.aibox else None
    out = Path(args.output)
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-15-host-")).resolve()
    ev, host, rec = Evidence(), None, None
    info: dict = {}
    code = 1
    report: dict = {}
    try:
        rec = Recorder(work, uuid.uuid4().hex[:12], os.environ.get("DOCKER_HOST"), fake=fake)
        info = json.loads(rec.run(["docker", "info", "--format", "{{json .}}"], timeout=60, check=True, caller="host").stdout)
        if info.get("OSType") != "linux" or info.get("Architecture") not in ("x86_64", "amd64"):
            raise Refusal("the Docker server is not linux/amd64")
        if fake:
            shim = rec.bin / "devcontainer"
            shim.write_text(Path(fake["devcontainer"]).read_text())
            shim.chmod(0o755)
        else:
            prepare_cli(rec)
        host = Host(rec, ev, aibox, args.registry_image or REGISTRY_IMAGE, fake=bool(fake))
        host.engine_raw = str(info.get("ServerVersion", "0"))
        rec.before = host.inventory()
        host.start_registry()
        host.publish_features()
        for jid in ALL_JOURNEYS:
            if jid not in selected:
                continue
            try:
                {"J-PK-06": host.j06, "J-PK-07": host.j07}[jid]()
            except Infrastructure as exc:
                print(f"{jid}: infrastructure: {exc}", file=sys.stderr)
                ev.fail(jid)
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                ev.fail(jid)
        code = 0 if all(ev.journeys.get(j, {}).get("passed") for j in selected) else 1
    except (Infrastructure, Refusal) as exc:
        print(f"verify-v1-15-host: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("verify-v1-15-host: interrupted; cleaning up", file=sys.stderr)
        code = 2
    finally:
        if host:
            try:
                host.cleanup()
                report = host.cleanup_report
            except Exception as exc:  # noqa: BLE001
                print(f"cleanup: {exc}", file=sys.stderr)
                report = {"leftover": [f"cleanup failed: {exc}"], "refused": [], "removed": {}}
            if report.get("leftover") or report.get("refused"):
                print("cleanup left resources that it could not prove or remove: " + "; ".join(report["leftover"] + report["refused"]), file=sys.stderr)
                code = max(code, 1)
        try:
            calls = rec.calls() if rec else []
            n_forbidden, bad = classify(calls, rec.images if rec else [])
            run_info = {"commit": host.commit if host else "0" * 40, "target": "linux/amd64+docker", "engineKind": "docker",
                        "devcontainerCliVersion": CLI_VERSION, "engineVersion": engine_version(str(info.get("ServerVersion", "0")))}
            doc = build_document(ev, run_info, selected, {"calls": max(len(calls), 1), "forbiddenCalls": n_forbidden})
            schema = json.loads((SPEC / "schemas/host-evidence.schema.json").read_text())
            data = finalize_evidence(doc, schema, host.canaries if host else [])
            out.mkdir(parents=True, mode=0o700)
            (out / "host-run.json").write_bytes(data)
            print(f"evidence: {out / 'host-run.json'}")
        except Exception as exc:  # noqa: BLE001
            print(f"verify-v1-15-host: evidence not written: {exc}", file=sys.stderr)
            code = 2
        shutil.rmtree(work, ignore_errors=True)
    return code, report


def selftest(args) -> int:
    """The whole flow against a fake engine and a fake Dev Container CLI; the cases break one safety rule each."""
    case = args.selftest_case or "clean"
    tmp = Path(tempfile.mkdtemp(prefix="aibox-v115-selftest-")).resolve()
    os.environ.pop("V115_REGRESSION", None)
    if case in ("rmi-by-id", "publish-all"):
        os.environ["V115_REGRESSION"] = case   # a planted regression of the harness itself: the selftest must catch it
    try:
        if scanner_self_test():
            print("selftest: the canary scanner self-test failed", file=sys.stderr)
            return 2
        fake = fake_toolchain(tmp, case)
        fa = tmp / "aibox"
        fa.write_text('#!/bin/sh\nexec %s %s %s aibox - "$@"\n' % (sys.executable, SUITE / "unit/fakes/fake_product.py", REPO))
        fa.chmod(0o755)
        ns = argparse.Namespace(journey=[], aibox=str(fa), output=str(tmp / "evidence"), registry_image=None)
        code, report = run_all(ns, fake=fake)
        os.environ.pop("V115_REGRESSION", None)
        st = json.loads((tmp / "fake" / "state.json").read_text())
        leftovers_in_engine = {"containers": sorted(st["containers"]), "volumes": sorted(v for v in st["volumes"] if v != "preexisting-volume")}
        multi_tag = st.get("multi_tag_seen", 0)
        evidence_ok = (tmp / "evidence" / "host-run.json").is_file()
        doc = json.loads((tmp / "evidence" / "host-run.json").read_text()) if evidence_ok else {}
        print(json.dumps({"case": case, "exit": code, "evidenceWritten": evidence_ok, "journeys": {j["id"]: j["passed"] for j in doc.get("journeys", [])},
                          "failedChecks": [f'{j["id"]}:{c["id"]}' for j in doc.get("journeys", []) for c in j["checks"] if not c["passed"]],
                          "cleanup": report, "engineLeftovers": leftovers_in_engine, "imagesLeft": sorted(i[:19] for i, im in st["images"].items() if not im.get("pre")), "maxTagsOnOneImage": multi_tag}))
        if case == "clean":
            ok = code == 0 and evidence_ok and all(j["passed"] for j in doc["journeys"]) and not any(leftovers_in_engine.values()) and not report.get("leftover") \
                and multi_tag > 1 and not [i for i, im in st["images"].items() if not im.get("pre")]  # an image with several tags was removed by tag
        elif case == "forbidden-calls":
            ok = code != 0 and not evidence_ok  # a forbidden call makes the evidence invalid (forbiddenCalls const 0): nothing is written
        elif case == "leftover":
            ok = code == 1 and bool(report.get("leftover"))
        elif case == "canary":
            ok = code != 0
        elif case == "rmi-by-id":
            ok = code == 1 and bool(report.get("leftover")) and any(not im.get("pre") for im in st["images"].values())   # `rmi <id>` of a multi-tagged image is refused
        elif case == "publish-all":
            ok = code == 2
        else:
            ok = False
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--allow-root", action="store_true")
    ap.add_argument("--aibox", help="the built host aibox executable (inspect)")
    ap.add_argument("--output", help="new absolute evidence directory (receives host-run.json)")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--registry-image", default=REGISTRY_IMAGE)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-case", choices=["clean", "forbidden-calls", "leftover", "canary", "rmi-by-id", "publish-all"])
    ap.add_argument("--list", action="store_true")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.list:
        for j in ALL_JOURNEYS:
            print(j)
        return 0
    if args.selftest:
        return selftest(args)
    problems = refusals(args)
    if problems:
        for p in problems:
            print(f"verify-v1-15-host: {p}", file=sys.stderr)
        return 2
    unknown = [j for j in args.journey if j not in ALL_JOURNEYS]
    if unknown:
        print(f"verify-v1-15-host: unknown journeys {unknown}", file=sys.stderr)
        return 2
    deps = journey_dependencies(args.journey or ALL_JOURNEYS)
    if deps:
        print(f"verify-v1-15-host: {deps[0]}", file=sys.stderr)
        return 2
    if not args.aibox:
        print("verify-v1-15-host: missing input: --aibox PATH (the built host aibox executable)", file=sys.stderr)
        return 2
    if not os.access(args.aibox, os.X_OK) or not os.path.isfile(args.aibox):
        print(f"verify-v1-15-host: missing input: --aibox {args.aibox} is not an executable file", file=sys.stderr)
        return 2
    if scanner_self_test():
        print("verify-v1-15-host: the canary scanner self-test failed", file=sys.stderr)
        return 2
    signal.signal(signal.SIGINT, signal.default_int_handler)  # a background job inherits SIG_IGN; cleanup must run on INT and TERM
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    code, _report = run_all(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
