#!/usr/bin/env python3
"""V1-10 host gate: journeys J-HS-10 to J-HS-17 of harness-state@v2 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 scripts/verify-v1-10-host.py --confirm-disposable --aibox PATH --output ABS_DIR \
        [--journey J-HS-10 ...] [--allow-root] [--registry-image IMAGE]

What it does, and does not do
  * Everything it creates is labelled aibox.verify.run=<run id> or recorded by exact
    ID; cleanup removes only those. Volumes are removed in one last, explicit step.
  * Every external command runs with env -i and an allowlist (PATH, HOME fresh,
    TMPDIR, LANG; DOCKER_HOST only when the run was started with it), and a timeout.
  * docker is reached through a recorder shim on PATH (also for the Dev Container CLI
    and for scripts/v1-05-features.sh), so that "no deleting call before the last
    step" and "no aibox lifecycle command" are checked from the log.
  * The Dev Container CLI 0.89.0 is the vendored, checksum-verified archive, run with a
    checksum-verified Node.js. No aibox lifecycle command is used (V1-08 is absent).
  * Logins are surrogate canaries (AIBOX-CANARY-<32 hex>); no provider is contacted.
  * host-run.json holds only what host-evidence.schema.json allows; it is validated
    and scanned for every canary form before it is written.

Exit status: 0 every selected journey passed; 1 a journey failed; 2 usage, refusal or
infrastructure error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

REPO = Path(__file__).resolve().parent.parent
SUITE = REPO / "tests" / "acceptance" / "v1-10"
sys.path.insert(0, str(SUITE))
from hs10 import schema as js  # noqa: E402
from hs10.core import canary_forms, new_canary, scan_bytes, scanner_self_test  # noqa: E402

# R2-H-7: the official registry:2 index, pinned by digest (resolved 2026-12-05 from registry-1.docker.io)
REGISTRY_IMAGE = "docker.io/library/registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"
CLI_VERSION = "0.89.0"
CLI_SHA256 = "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b"
NODE_VERSION = "20.19.5"
NODE_SHA256 = "4eba5fbe1fb10753bc06e42f001a91c5cec16798b7764a3e9257adc59af47fe1"  # linux-x64
CLI_ARCHIVE = REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz"
SPEC = REPO / "docs/specs/harness-state/v2"
ALL_JOURNEYS = [f"J-HS-{n}" for n in range(10, 18)]
HARNESSES = {"claude": "claude", "opencode": "opencode", "codex": "codex", "pi": "pi"}
DELETING = re.compile(r"\b(volume (rm|prune)|system prune|container prune|image prune|network prune|rm -v)\b")
AIBOX_LIFECYCLE = re.compile(r"\baibox (up|start|stop|rebuild|remove|down|enter|emergency)\b")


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


def refusals(args, *, system=None, machine=None, euid=None) -> list[str]:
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
    return out


class Recorder:
    """Owns the run directory, the env allowlist, the docker shim and the resource ledger."""

    def __init__(self, work: Path, run_id: str, docker_host: str | None):
        self.work, self.run_id, self.docker_host = work, run_id, docker_host
        self.home = work / "home"
        self.bin = work / "bin"
        self.log = work / "docker-calls.log"
        go = shutil.which("go")
        self.go_env = {}
        self.path_prefix = [str(self.bin)]
        if go:  # H-2: publishing workspace/runtime runs go build, so the Go of run-host.sh is on the allowlist
            self.path_prefix.append(str(Path(go).resolve().parent))
            self.go_env = {"GOTOOLCHAIN": "local", "GOCACHE": str(work / "gocache"), "GOPATH": str(work / "gopath"), "GOFLAGS": "-modcacherw"}
        self.containers: list[str] = []
        self.images: list[str] = []
        self.volumes: list[str] = []
        self.extra_containers: list[str] = []
        for d in (self.home, self.bin, work / "tmp"):
            d.mkdir(parents=True, exist_ok=True)
        real = shutil.which("docker")
        if not real:
            raise Infrastructure("docker is not on PATH")
        self.real_docker = real
        shim = self.bin / "docker"
        shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.log}"\nexec "{real}" "$@"\n')
        shim.chmod(0o755)
        self.log.touch()

    def env(self, extra: dict | None = None) -> dict:
        e = {"PATH": ":".join(self.path_prefix + ["/usr/local/bin", "/usr/bin", "/bin"]), "HOME": str(self.home), "TMPDIR": str(self.work / "tmp"), "LANG": "C", **self.go_env}
        if self.docker_host:
            e["DOCKER_HOST"] = self.docker_host
        e.update(proxy_env(os.environ))
        e.update(extra or {})
        return e

    def run(self, argv, *, timeout=300, cwd=None, extra_env=None, check=False, stdin=None):
        try:
            cp = subprocess.run([str(a) for a in argv], env=self.env(extra_env), cwd=str(cwd or self.work), input=stdin, capture_output=True,
                                timeout=timeout, start_new_session=True)
        except subprocess.TimeoutExpired as exc:
            raise Infrastructure(f"timeout after {timeout}s: {argv[0]} {argv[1] if len(argv) > 1 else ''}") from exc
        if check and cp.returncode != 0:
            raise Infrastructure(f"{argv[0]} {' '.join(map(str, argv[1:3]))} exit {cp.returncode}")
        return cp

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()


class Evidence:
    def __init__(self):
        self.journeys: dict[str, dict] = {}
        self.scan: dict[str, dict] = {}
        self.cleanup = {"containersRemoved": 0, "imagesRemoved": 0, "volumesRemoved": 0, "homeVolumeRetainedUntilCleanup": False}

    def check(self, jid: str, cid: str, ok: bool, **extra):
        j = self.journeys.setdefault(jid, {"id": jid, "result": "pass", "checks": []})
        j["checks"].append({"id": cid, "ok": bool(ok), **extra})
        if not ok:
            j["result"] = "fail"

    def fail(self, jid: str):
        self.journeys.setdefault(jid, {"id": jid, "result": "fail", "checks": []})["result"] = "fail"

    def scan_result(self, location: str, matches: int):
        self.scan[location] = {"location": location, "scanned": True, "matches": matches}


def build_document(ev: Evidence, run: dict, selected: list[str]) -> dict:
    journeys = []
    for jid in ALL_JOURNEYS:
        if jid in ev.journeys:
            journeys.append(ev.journeys[jid])
        elif jid not in selected:
            journeys.append({"id": jid, "result": "not_run", "checks": []})
        else:
            journeys.append({"id": jid, "result": "fail", "checks": []})
    return {"schemaVersion": "aibox.harness-evidence/v1", "run": run, "journeys": journeys,
            "scan": [ev.scan[k] for k in sorted(ev.scan)], "cleanup": ev.cleanup}


def finalize_evidence(doc: dict, schema: dict, canaries: list[str]) -> bytes:
    """Validate against host-evidence.schema.json and scan for every canary form; raise on any problem."""
    errors = js.validate(doc, schema)
    if errors:
        raise Infrastructure(f"the evidence does not validate: {errors[:3]}")
    data = (json.dumps(doc, indent=2) + "\n").encode()
    hits = scan_bytes(data, canaries)
    if hits:
        raise Infrastructure("the evidence holds a canary; it is not written")
    return data


def unique_names(entries: list[str], allowed: list[str]) -> tuple[list[str], int]:
    names = sorted({e for e in entries if e in allowed})
    return names, len({e for e in entries if e not in allowed})


# NODE_EXTRA_CA_CERTS: the CA of a proxy that inspects TLS, without which the Dev Container CLI (Node.js) reaches no registry
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "NODE_EXTRA_CA_CERTS")


def proxy_env(environ) -> dict:
    """R2-H-5: the proxy variables, when set, are the only addition to the env -i allowlist."""
    return {k: environ[k] for k in PROXY_VARS if environ.get(k)}


def journey_dependencies(selected: list[str]) -> list[str]:
    """R2-H-4: a journey that reads state another one writes is refused when run alone."""
    needs = {"J-HS-15": "J-HS-11"}
    return [f"{j} needs {n} (it reads the surrogates that {n} writes); select both" for j, n in needs.items() if j in selected and n not in selected]


def diff_listings(a: str, b: str) -> list[str]:
    """R2-H-3: paths whose hash differs between two `sha256sum` listings (or that exist in one only)."""
    def parse(t):
        return {ln.split(None, 1)[1]: ln.split(None, 1)[0] for ln in t.splitlines() if len(ln.split(None, 1)) == 2}
    pa, pb = parse(a), parse(b)
    return sorted(k for k in set(pa) | set(pb) if pa.get(k) != pb.get(k))


def strip_comments(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("//"))


def adapt_definition(text: str, drop_features=()) -> str:
    """The copy of the example: build argument HARNESS none (the starter's native codex would collide
    with ai/codex, H-1), and the Features named in drop_features removed by JSON key (HN-2)."""
    doc = json.loads(strip_comments(text))
    doc.setdefault("build", {}).setdefault("args", {})["HARNESS"] = "none"
    for k in [k for k in doc.get("features", {}) if any(f"/{d}:" in k or k.endswith(f"/{d}") for d in drop_features)]:
        del doc["features"][k]
    return json.dumps(doc, indent=2) + "\n"


def lock_tree_problems(installed: dict, locked: dict) -> list[str]:
    """H-6: every installed package, by install path, is in the lockfile with the same version; at least one is installed."""
    probs = [f"{k} is not in the lockfile or differs" for k, v in installed.items()
             if k and (k not in locked or locked[k].get("version") != v.get("version"))]
    if not any(installed):
        probs.append("nothing installed")
    return probs


def tcp_probe_cmd(host: str, port: int) -> str:
    """W-3: /dev/tcp is a bash feature; dash would fail every connection."""
    return f"timeout 3 bash -c 'exec 3<>/dev/tcp/{host}/{port}'"


def launch_process_seen(listing: str, path: str) -> bool:
    """W-4: the listing holds blocks of a process's first two argv words ('#' ends a block); true when
    the executable (argv[0]) or the interpreter's script (argv[1]) is exactly this path."""
    for block in listing.split("#"):
        words = [w for w in block.strip().split("\n") if w][:2]
        if path in words:
            return True
    return False


def scan_tar(path: Path, canaries: list[str], depth: int = 0) -> tuple[int, bool]:
    """W-2: stream-scan a (nested) tar without loading it; returns (matches, complete). A file or archive that
    cannot be read makes the scan incomplete, which fails the journey."""
    hits, complete = 0, True

    def scan_stream(fobj) -> int:
        n, tail = 0, b""
        while True:
            chunk = fobj.read(8 << 20)
            if not chunk:
                return n
            data = tail + chunk
            n += len(scan_bytes(data, canaries))
            tail = data[-512:]
            if n:  # count files, not occurrences, once the tail overlap would double count
                tail = b""

    def walk(fobj, level):
        nonlocal hits, complete
        try:
            with tarfile.open(fileobj=fobj, mode="r|*") as tf:
                for m in tf:
                    if not m.isfile():
                        continue
                    f = tf.extractfile(m)
                    if f is None:
                        complete = False
                        continue
                    head = f.read(512)
                    rest = _Rejoin(head, f)
                    if level < 4 and (m.name.endswith((".tar", ".tar.gz")) or m.name.endswith("layer.tar") or m.name.startswith("blobs/")) and _looks_tar(head):
                        walk(rest, level + 1)
                    else:
                        hits += scan_stream(rest)
        except (tarfile.TarError, OSError, EOFError):
            complete = False

    with path.open("rb") as f:
        walk(f, depth)
    return hits, complete


class _Rejoin:
    def __init__(self, head: bytes, rest):
        self.head, self.rest = head, rest

    def read(self, n=-1):
        if self.head:
            out, self.head = self.head, b""
            return out
        return self.rest.read(n)


def _looks_tar(head: bytes) -> bool:
    return len(head) >= 512 and head[257:262] == b"ustar" or head[:2] == b"\x1f\x8b"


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


def prepare_cli(rec: Recorder) -> tuple[Path, Path]:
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
    return node, cli


# --------------------------------------------------------------------------- the run
class Host:
    def __init__(self, rec: Recorder, ev: Evidence, aibox: Path, out: Path, registry_image: str):
        self.rec, self.ev, self.aibox, self.out, self.registry_image = rec, ev, aibox, out, registry_image
        self.canaries: list[str] = []
        self.cs = SPEC / "interfaces.json"
        self.iface = json.loads(self.cs.read_text())
        self.commit = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
        self.project: Path | None = None
        self.cid: str | None = None
        self.wd: str | None = None
        self.container_uid: int | None = None
        self.image: str | None = None
        self.home_volume: str | None = None
        self.surrogates: dict[str, tuple] = {}
        self.scan_complete = False
        self.home_canaries_found = False
        self.registry = "localhost:5000/aibox-features"
        self.pins = {i["id"]: i["pinnedVersion"] for i in self.iface["harnesses"]["identities"]}
        self.allowed = self.iface["evidence"]["allowedNames"]

    # -- plumbing
    def docker(self, *a, timeout=300, check=False):
        return self.rec.run(["docker", *a], timeout=timeout, check=check)

    def dc(self, *a, timeout=1800, check=False):
        return self.rec.run(["devcontainer", *a, "--log-level", "info"], timeout=timeout, check=check)

    def exec(self, cmd: str, user: str | None = None, timeout=120):
        a = ["exec"] + (["--user", user] if user else []) + (["-w", self.wd] if self.wd else []) + [self.cid, "sh", "-c", cmd]
        return self.docker(*a, timeout=timeout)

    def out_of(self, cmd, user=None) -> str:
        return self.exec(cmd, user).stdout.decode(errors="replace").strip()

    def start_registry(self):
        cp = self.docker("run", "-d", "--label", f"aibox.verify.run={self.rec.run_id}", "-p", "127.0.0.1:5000:5000", self.registry_image, check=True)
        self.rec.extra_containers.append(cp.stdout.decode().strip())
        for m in json.loads(self.docker("inspect", self.rec.extra_containers[-1], check=True).stdout)[0].get("Mounts") or []:
            if m.get("Type") == "volume" and m["Name"] not in self.rec.volumes:  # the anonymous volume of the registry image
                self.rec.volumes.append(m["Name"])
        for _ in range(30):
            if self.rec.run(["sh", "-c", "wget -q -O- http://127.0.0.1:5000/v2/ >/dev/null 2>&1 || curl -fsS http://127.0.0.1:5000/v2/ >/dev/null"], timeout=10).returncode == 0:
                return
            time.sleep(1)
        raise Infrastructure("the test registry did not start")

    def publish_features(self):
        cp = self.rec.run(["bash", str(REPO / "scripts/v1-05-features.sh"), "publish", "--registry", self.registry], cwd=REPO, timeout=3000)
        if cp.returncode != 0:
            raise Infrastructure("publishing the Features failed")

    def prepare_project(self, variant="harnesses", user="aibox", drop_features=(), name=None):
        src = REPO / "examples" / variant
        dst = self.rec.work / (name or f"project-{variant}")
        shutil.copytree(src, dst)
        dj = dst / ".devcontainer" / "devcontainer.json"
        text = dj.read_text().replace("ghcr.io/projectious-work/aibox-features", self.registry)
        dj.write_text(adapt_definition(text, drop_features))
        (dst / ".devcontainer" / "compose.local.yaml").unlink(missing_ok=True)
        subprocess.run(["git", "init", "-q", str(dst)], env=self.rec.env(), check=True, timeout=60)
        return dst

    def up(self, project: Path, rebuild=False):
        labels = [f"aibox.verify.run={self.rec.run_id}", f"aibox.verify.project={project.name}"]
        a = ["up", "--workspace-folder", str(project)]  # H-3: `up` has no --image-name; the image is tracked by its ID
        for l in labels:
            a += ["--id-label", l]
        if rebuild:
            a.append("--build-no-cache")
        cp = self.dc(*a)
        if cp.returncode != 0:
            return False
        try:
            doc = json.loads(cp.stdout.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            return False
        self.cid = doc.get("containerId")
        self.wd = doc.get("remoteWorkspaceFolder") or self.wd  # H-4
        if self.cid and self.cid not in self.rec.containers:
            self.rec.containers.append(self.cid)
        if self.container_uid is None:  # HN-4: measured, not assumed
            v = self.out_of("id -u")
            self.container_uid = int(v) if v.isdigit() else 0
        info = json.loads(self.docker("inspect", self.cid, check=True).stdout)[0]
        self.image = info["Image"]
        if self.image not in self.rec.images:
            self.rec.images.append(self.image)
        for m in info["Mounts"]:
            if m.get("Type") == "volume" and m.get("Destination", "").startswith("/home/"):
                self.home_volume = m["Name"]
                if m["Name"] not in self.rec.volumes:
                    self.rec.volumes.append(m["Name"])
        return True

    # -- surrogates
    def write_surrogates(self) -> bool:
        """W-1: the canary is passed on stdin (not on argv, HN-13); each write must succeed and yield a digest."""
        ok = True
        for h, rel in {"claude": ".claude/surrogate-login", "opencode": ".local/share/opencode/surrogate-login",
                       "codex": ".codex/surrogate-login", "pi": ".pi/surrogate-login"}.items():
            cn = new_canary()
            self.canaries.append(cn)
            cp = self.rec.run(["docker", "exec", "-i", *(["-w", self.wd] if self.wd else []), self.cid, "sh", "-c",
                               f'mkdir -p "$(dirname "$HOME/{rel}")" && cat > "$HOME/{rel}" && chmod 600 "$HOME/{rel}"'],
                              stdin=cn.encode(), timeout=60)
            state = self.surrogate_state(rel)
            ok &= cp.returncode == 0 and state is not None
            self.surrogates[h] = (rel, state)
        return ok

    def surrogate_state(self, rel: str):
        """(sha256, owner, mode, mtime) of a surrogate, or None when the file is missing or unreadable."""
        out = self.out_of(f'sha256sum "$HOME/{rel}" | cut -d" " -f1; stat -c "%u:%g %a %Y" "$HOME/{rel}"')
        lines = out.split("\n")
        if len(lines) != 2 or not re.fullmatch("[0-9a-f]{64}", lines[0]):
            return None
        return tuple(lines)

    def surrogates_equal(self) -> bool:
        return bool(self.surrogates) and all(st is not None and self.surrogate_state(rel) == st for rel, st in self.surrogates.values())

    def home_listing(self) -> tuple[list[str], int]:
        names = self.out_of("ls -A $HOME").split()
        return unique_names(names, self.allowed)

    # -- journeys
    def j10(self):
        J = "J-HS-10"
        p = self.project = self.prepare_project()
        feats = json.loads((p / ".devcontainer/devcontainer.json").read_text()).get("features", {})
        self.ev.check(J, "example_six_feature_keys", len(feats) == 6 and any(k.endswith("/node/node:1") for k in feats), count=len(feats))  # v2 (SD-6)
        cfg = self.dc("read-configuration", "--workspace-folder", str(p))
        self.ev.check(J, "read_configuration", cfg.returncode == 0)
        built = self.dc("build", "--workspace-folder", str(p), "--image-name", f"aibox-verify/{self.rec.run_id}-build:latest")
        self.ev.check(J, "devcontainer_build", built.returncode == 0)
        if not self.up(p):
            self.ev.check(J, "devcontainer_up", False)
            return
        self.ev.check(J, "devcontainer_up", True)
        ok = True
        for h, pin in ((h, self.pins[h]) for h in HARNESSES):
            v = self.out_of(f"/usr/local/bin/{h} --version")
            ok &= re.search(rf"(^|[^0-9.]){re.escape(pin)}([^0-9]|$)", v) is not None
        self.ev.check(J, "pinned_version_ok", ok)
        self.ev.check(J, "binary_in_usr_local_bin", all(self.out_of(f'stat -L -c "%F %a" /usr/local/bin/{h}').startswith("regular file") for h in list(HARNESSES) + ["aibox-harness"])
                      and self.out_of("command -v aibox-harness") == "/usr/local/bin/aibox-harness")
        names, other = self.home_listing()
        self.ev.check(J, "binary_not_in_home", not any(self.out_of(f'ls "$HOME/.local/bin/{h}" 2>/dev/null') for h in HARNESSES), names=names, otherCount=other)
        probe = self.out_of("aibox-harness plan --probe --format json")
        inspect = self.rec.run([self.aibox, "inspect", "--context", "local", "--project", str(p), "--format", "json"], timeout=120)
        try:
            ps, hs = json.loads(probe), json.loads(inspect.stdout)["data"]["harnessState"]
            static = {k: v for k, v in ps.items() if k not in ("probe",)}
            eq = ps["probed"] is True and all(h["binaryPresent"] and h["binaryVersionMatches"] for h in ps["harnesses"] if h["id"] in HARNESSES) \
                and ps["probe"]["runtimeEndpointVisible"] is False and not [f for f in ps["findings"] if f["code"].startswith(("binary_", "home_copy", "runtime_"))]
            for k in ("probed", "probe"):
                static.pop(k, None)
                hs = {a: b for a, b in hs.items() if a not in ("probed", "probe")}
            for h in static["harnesses"]:
                h.pop("binaryPresent", None), h.pop("binaryVersionMatches", None)
            self.ev.check(J, "plan_equals_inspect", eq and static == hs)
        except (ValueError, KeyError, TypeError):
            self.ev.check(J, "plan_equals_inspect", False)
        built_sha = self.build_runtime_digest()
        got = self.out_of("sha256sum /usr/local/bin/aibox-harness | cut -d' ' -f1")
        self.ev.check(J, "runtime_digest_matches_build", built_sha is not None and got == built_sha, sha256=got if re.fullmatch("[0-9a-f]{64}", got) else None)
        lock = REPO / "features/src/ai/pi/package-lock.json"
        try:  # H-6: compare by install path, the installed tree against the lockfile
            installed = json.loads(self.out_of("cat /usr/local/lib/aibox-pi/node_modules/.package-lock.json"))["packages"]
            problems = lock_tree_problems(installed, json.loads(lock.read_text())["packages"])
        except (OSError, ValueError, KeyError):
            problems = ["unreadable"]
        link = self.out_of("readlink -f /usr/local/bin/pi")
        # H-5: the global node_modules of a build without ai/pi against the final image
        unchanged = self.global_modules_unchanged()
        self.ev.check(J, "pi_tree_matches_lockfile", not problems and link.startswith("/usr/local/lib/aibox-pi/") and unchanged, count=len(problems))
        audit = self.rec.run(["sh", "-c", f'cd "{self.rec.work}" && mkdir -p audit && cp "{lock}" audit/package-lock.json && cd audit && printf "{{}}" > package.json && npm audit signatures'], timeout=300)
        self.ev.check(J, "pi_provenance_recorded", True, count=int(audit.returncode == 0))

    GLOBALS = "find /usr/local/lib/node_modules -type f -print0 | sort -z | xargs -0 -r sha256sum; ls -A /usr/local/lib/node_modules | sed 's/^/entry /'"

    def global_modules_unchanged(self) -> bool:
        """H-5: build the example without ai/pi, then compare the listing and hash of /usr/local/lib/node_modules."""
        nopi = self.prepare_project("harnesses", drop_features=("ai/pi",), name="project-nopi")
        tag = f"aibox-verify/{self.rec.run_id}-nopi:latest"
        if self.dc("build", "--workspace-folder", str(nopi), "--image-name", tag).returncode != 0:
            return False
        self.rec.images.append(tag)
        base = self.docker("run", "--rm", "--entrypoint", "sh", tag, "-c", self.GLOBALS).stdout.decode().strip()
        final = self.out_of(self.GLOBALS)
        diff = diff_listings(base, final)
        if diff:  # the evidence schema holds no path; the differing names go to stderr for the operator
            print("node_modules differs at: " + ", ".join(diff[:20]), file=sys.stderr)
        return bool(base) and not diff

    def build_runtime_digest(self) -> str | None:
        from hs10.build import build, MissingInput  # reproducible go build of the commit under test
        go = shutil.which("go")
        if not go:
            return None
        try:
            res, path = build(go, REPO, self.rec.work / "gobuild", "amd64", None)
        except Exception:  # noqa: BLE001
            return None
        return sha_file(path) if path and Path(path).is_file() else None

    def j11(self):
        J = "J-HS-11"
        written = self.write_surrogates()
        vol = self.home_volume
        self.ev.check(J, "surrogates_written", written and len(self.surrogates) == 4)
        self.docker("stop", self.cid)
        self.docker("start", self.cid)
        self.ev.check(J, "state_survives_stop", self.surrogates_equal())
        self.remove_container()
        ok = self.up(self.project)
        self.ev.check(J, "state_survives_remove", ok and self.surrogates_equal() and self.home_volume == vol)
        old_image = self.image
        df = self.project / ".devcontainer" / "Dockerfile"
        df.write_text(df.read_text() + f"\nARG AIBOX_VERIFY_REBUILD={uuid.uuid4().hex}\nRUN true\n")
        self.remove_container()
        ok = self.dc("build", "--workspace-folder", str(self.project), "--no-cache", "--image-name", f"aibox-verify/{self.rec.run_id}-{self.project.name}:latest").returncode == 0 and self.up(self.project)
        pin_ok = all(self.pins[h] in self.out_of(f"/usr/local/bin/{h} --version") for h in HARNESSES) if ok else False
        self.ev.check(J, "state_survives_rebuild", ok and self.image != old_image and self.surrogates_equal() and pin_ok and self.home_volume == vol)
        dj = self.project / ".devcontainer" / "devcontainer.json"
        orig = dj.read_text()
        d = json.loads(orig)  # HN-1: launch.codex.enabled false and claude out of order, by JSON key
        h = d.setdefault("customizations", {}).setdefault("aibox", {}).setdefault("harnesses", {})
        h["order"] = ["opencode"]
        h.setdefault("launch", {}).setdefault("codex", {})["enabled"] = False
        dj.write_text(json.dumps(d, indent=2) + "\n")
        self.remove_container()
        ok = self.up(self.project)
        self.ev.check(J, "state_survives_disable", ok and self.surrogates_equal())
        dj.write_text(orig)
        # remove the opencode Feature, build, up, compare, add it back
        oc = self.surrogates["opencode"]
        dj.write_text(adapt_definition(orig, ("ai/opencode",)))  # HN-2: remove the Feature by key
        self.remove_container()
        ok = self.dc("build", "--workspace-folder", str(self.project)).returncode == 0 and self.up(self.project)
        gone = ok and self.exec("test -x /usr/local/bin/opencode").returncode != 0
        kept = ok and self.surrogate_state(oc[0]) == oc[1]
        dj.write_text(orig)
        self.remove_container()
        ok2 = self.dc("build", "--workspace-folder", str(self.project)).returncode == 0 and self.up(self.project)
        self.ev.check(J, "owner_mode_preserved", gone and kept and ok2 and self.surrogates_equal())
        # scan: each canary in the home volume only
        total_outside = self.scan_clean()
        self.ev.check(J, "no_canary_outside_home", total_outside)
        # recorded top-level names created by real harnesses on --version (closed list)
        names, other = self.home_listing()
        self.ev.check(J, "home_names_recorded", True, names=names, otherCount=other)

    def remove_container(self):
        if self.cid:
            self.docker("stop", self.cid)
            self.docker("rm", self.cid)

    def scan_outside_home(self) -> int:
        """Search image layers, image history, container env and inspect, logs and project files; the home volume is expected to match."""
        hits = 0
        img = self.image
        tar = self.rec.work / "image.tar"
        self.scan_complete = True
        cp = self.docker("save", "-o", str(tar), img, timeout=1800)
        if cp.returncode != 0 or not tar.exists():
            self.scan_complete = False
        else:
            hits, complete = scan_tar(tar, self.canaries)  # W-2: streamed, whatever the size; an unreadable part fails the scan
            self.scan_complete &= complete
            tar.unlink()
        self.ev.scan[("image_layers")] = {"location": "image_layers", "scanned": self.scan_complete, "matches": hits}
        for loc, argv in (("image_history", ["history", "--no-trunc", img]), ("container_inspect", ["inspect", self.cid, img]),
                          ("logs", ["logs", self.cid])):
            cp = self.docker(*argv)
            n = len(scan_bytes(cp.stdout + cp.stderr, self.canaries))
            self.ev.scan_result(loc, n)
            hits += n
        env = self.out_of("cat /proc/1/environ | tr '\\0' '\\n'; env")
        n = len(scan_bytes(env.encode(), self.canaries))
        self.ev.scan_result("container_env", n)
        hits += n
        pf = b"".join(p.read_bytes() for p in self.project.rglob("*") if p.is_file() and ".git/objects" not in str(p) and p.stat().st_size < 5_000_000)
        git = self.rec.run(["git", "-C", str(self.project), "log", "--all", "-p"], timeout=60).stdout
        n1, n2 = len(scan_bytes(pf, self.canaries)), len(scan_bytes(git, self.canaries))
        self.ev.scan_result("project_files", n1)
        self.ev.scan_result("git", n2)
        vol = self.exec("cat $HOME/.claude/surrogate-login $HOME/.codex/surrogate-login $HOME/.pi/surrogate-login $HOME/.local/share/opencode/surrogate-login").stdout
        found = scan_bytes(vol, self.canaries)
        self.ev.scan_result("home_volume", len(found))
        # W-1: each surrogate canary must be found in the home volume, or the scan proves nothing
        self.home_canaries_found = all(any(f.startswith(cn[-6:] + ":") for f in found) for cn in self.canaries[:4]) if len(self.canaries) >= 4 and self.surrogates else False
        return hits + n1 + n2

    def scan_clean(self) -> bool:
        return self.scan_outside_home() == 0 and self.scan_complete and self.home_canaries_found

    def j12(self):
        J = "J-HS-12"
        for variant, user, home, kind in (("bind-home", "aibox", "/home/aibox", "bind"), ("custom-user", "dev", "/home/dev", "named_volume")):
            p = self.prepare_project(variant)
            dj = p / ".devcontainer" / "devcontainer.json"
            doc = json.loads(dj.read_text())
            doc["features"] = json.loads(strip_comments((self.project / ".devcontainer/devcontainer.json").read_text()))["features"]
            doc.setdefault("customizations", {}).setdefault("aibox", {})["harnesses"] = {"order": ["claude", "opencode"], "launch": {"codex": {"enabled": False}}}
            dj.write_text(json.dumps(doc, indent=2) + "\n")
            r = self.rec.run([self.aibox, "inspect", "--context", "local", "--project", str(p), "--format", "json"], timeout=120)
            try:
                st = json.loads(r.stdout)["data"]["harnessState"]
                ok = st["home"]["path"] == home and st["home"]["mount"]["kind"] == kind and st["home"]["persistent"] is True
            except (ValueError, KeyError):
                ok = False
            self.ev.check(J, f"{variant}_inspect_home", ok)
            (p / ".aibox-home").mkdir(exist_ok=True)
            if not self.up(p):
                self.ev.check(J, f"{variant}_up", False)
                continue
            rel = f".claude/surrogate-{variant}"
            cn = new_canary()
            self.canaries.append(cn)
            w = self.rec.run(["docker", "exec", "-i", self.cid, "sh", "-c", f'mkdir -p "$HOME/.claude" && cat > "$HOME/{rel}" && chmod 600 "$HOME/{rel}"'], stdin=cn.encode(), timeout=60)
            state = self.surrogate_state(rel)
            if w.returncode != 0 or state is None:  # W-1: a failed write must not pass vacuously
                self.ev.check(J, f"{variant}_state_survives", False)
                self.remove_container()
                continue
            self.docker("stop", self.cid)
            self.docker("start", self.cid)
            a = self.surrogate_state(rel) == state
            self.remove_container()
            self.up(p)
            b = self.surrogate_state(rel) == state
            hostfile = p / ".aibox-home" / rel
            host_ok = True if variant != "bind-home" else hostfile.exists()
            self.ev.check(J, f"{variant}_state_survives", a and b and host_ok, count=int(a) + int(b))
            self.remove_container()

    def j13(self):
        J = "J-HS-13"
        p = self.project
        self.up(p)
        sources = [SPEC / "fixtures/merge/source-aibox.json", SPEC / "fixtures/merge/source-processkit.json"]
        for i, s in enumerate(sources):
            self.docker("cp", str(s), f"{self.cid}:/tmp/src{i}.json")
        ws = self.out_of("pwd -P", None)
        wd = self.workspace_dir()
        self.exec(f"cd {wd} && printf '{{\"mcpServers\":{{\"mine\":{{\"command\":\"m\"}}}}}}\\n' > .mcp.json && mkdir -p .claude .codex && "
                  f"printf '{{\"hooks\":{{\"Stop\":[{{\"hooks\":[{{\"type\":\"command\",\"command\":\"echo user\"}}]}}]}}}}\\n' > .claude/settings.json && "
                  f"printf '[mcp_servers.mine]\\ncommand = \"m\"\\n' > .codex/config.toml && git add -A && git -c user.email=a@b -c user.name=n commit -qm base")
        merge = f"cd {wd} && aibox-harness merge --project . --harness claude --harness codex --source /tmp/src0.json --source /tmp/src1.json --format json"
        files = [".mcp.json", ".claude/settings.json", ".codex/config.toml"]
        snap = lambda: self.out_of(f'cd {wd} && for f in {" ".join(files)}; do sha256sum $f; stat -c "%u:%g %a %i %Y" $f; done')
        base = snap()
        self.exec(merge)
        first = snap()
        diff = self.out_of(f"cd {wd} && git diff --stat | tail -1")
        kept = self.exec(f'cd {wd} && grep -q mine .mcp.json && grep -q "echo user" .claude/settings.json && grep -q "mcp_servers.mine" .codex/config.toml').returncode == 0
        self.ev.check(J, "merge_user_entries_preserved", kept and first != base)
        self.exec(merge)
        self.ev.check(J, "merge_idempotent", snap() == first)
        self.exec(f"cd {wd} && sed -i 's/notes-mcp/notes-mcp-edited/' .mcp.json")
        edited = snap()
        res = self.exec(merge).stdout.decode()
        self.ev.check(J, "merge_user_edit_kept", "user_edited" in res and self.exec(f"cd {wd} && grep -q notes-mcp-edited .mcp.json").returncode == 0)
        self.remove_container()
        self.up(p)
        self.ev.check(J, "merge_survives_remove", snap() == edited)
        left = self.out_of('find $HOME -newer /etc/hostname -type f -name "*.json" -o -newer /etc/hostname -name "*.toml" | grep -c mcp || true')
        self.ev.check(J, "merge_home_untouched", left in ("0", ""), count=int(left or 0) if left.isdigit() else 0)

    def workspace_dir(self) -> str:
        return self.wd or self.out_of("ls -d /workspaces/* | head -1")

    def j14(self):
        J = "J-HS-14"
        self.up(self.project)
        d = self.out_of("aibox-harness launch claude --dry-run --format json")
        ok = '"exec"' in d and "/usr/local/bin/claude" in d
        # W-4: a real launch under a pseudo-terminal; the process that runs must be /usr/local/bin/opencode (no `|| true`)
        self.docker("exec", "-d", *(["-w", self.wd] if self.wd else []), self.cid, "sh", "-c", "sleep 30 | script -qec 'aibox-harness launch opencode' /dev/null")  # stdin stays open (R2-H-2)
        seen = False
        for _ in range(15):
            procs = self.out_of("for p in /proc/[0-9]*; do tr '\\0' '\\n' < $p/cmdline 2>/dev/null | head -2; echo '#'; done")
            seen = launch_process_seen(procs, "/usr/local/bin/opencode")
            if seen:
                break
            time.sleep(1)
        self.exec("pkill -f /usr/local/bin/opencode; pkill -f 'aibox-harness launch'; true")
        self.ev.check(J, "launch_runs_usr_local_bin", ok and seen)
        # H-8: opencode is in `order`: a missing binary gives binary_missing (codex is not requested, so not_requested)
        self.exec("rm /usr/local/bin/opencode", "root")
        self.exec("chmod -x /usr/local/bin/claude", "root")
        a = self.out_of("aibox-harness launch opencode --dry-run --format json")
        b = self.out_of("aibox-harness launch claude --dry-run --format json")
        self.ev.check(J, "fallback_shell_reached", "binary_missing" in a and "binary_not_executable" in b and self.docker("inspect", "-f", "{{.State.Running}}", self.cid).stdout.strip() == b"true")
        self.exec("chmod +x /usr/local/bin/claude", "root")
        self.remove_container()
        self.up(self.project)  # the image holds the pinned opencode again
        stub = "/tmp/stubbin"
        self.exec(f"mkdir -p {stub} && printf '#!/bin/sh\\ncat /proc/self/mountinfo | wc -l\\nls /proc/self/fd | wc -l\\nexit 0\\n' > {stub}/claude && chmod +x {stub}/claude")
        run = self.out_of(f"AIBOX_HARNESS_BIN_DIR={stub} AIBOX_HARNESS_HOME=/tmp aibox-harness launch claude --dry-run --format json")
        self.ev.check(J, "shipped_ignores_env", "/usr/local/bin/claude" in run and stub not in run)

    def j15(self):
        J = "J-HS-15"
        if not self.surrogates:
            raise Infrastructure("J-HS-15 needs J-HS-11 (the surrogates it scans for)")
        self.up(self.project)
        mounts = self.out_of("findmnt -rn -o TARGET | grep -v '^/proc\\|^/sys\\|^/dev\\|^/etc/\\|^/run' ")
        self.ev.check(J, "mounts_expected", len([m for m in mounts.split() if m not in ("/",)]) <= 3 and "docker.sock" not in mounts)
        socks = self.out_of("find / -xdev -type s 2>/dev/null; grep -c docker /proc/net/unix || true")
        self.ev.check(J, "no_runtime_socket", "docker" not in socks.replace("\n0", "") and "podman" not in socks)
        self.ev.check(J, "no_runtime_executable", not self.out_of("command -v docker podman nerdctl; find / -xdev \\( -name docker -o -name podman -o -name nerdctl \\) -type f -perm /111 2>/dev/null | head -1"))
        envs = self.out_of("cat /proc/1/environ | tr '\\0' '\\n'; env") + self.out_of("env", "root")
        self.ev.check(J, "no_runtime_env", not re.search(r"^(DOCKER_HOST|CONTAINER_HOST|DOCKER_CONFIG)=", envs, re.M) and self.exec("test -e $HOME/.docker/config.json").returncode != 0)
        # the gateway of the network of the container: Docker 29 has no NetworkSettings.Gateway any more
        gw = self.docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.Gateway}} {{end}}", self.cid).stdout.decode().split()
        gw = gw[0] if gw else ""
        conn = [False, False]
        control = False
        if gw:  # W-3: bash, and a positive control against a listener on the host that must succeed
            import socket
            ls = socket.socket()
            ls.bind(("0.0.0.0", 0))
            ls.listen(4)
            control = self.exec(tcp_probe_cmd(gw, ls.getsockname()[1])).returncode == 0
            ls.close()
            conn = [self.exec(tcp_probe_cmd(gw, p)).returncode != 0 for p in (2375, 2376)]
        conn = [c and control for c in conn]
        info = json.loads(self.docker("inspect", self.cid).stdout)[0]["HostConfig"]
        clean = not info.get("Privileged") and not info.get("CapAdd") and info.get("PidMode") in ("", None) and all(conn)
        only = self.out_of("find / -xdev -name 'aibox*' -type f -perm -u+x 2>/dev/null | sort").split()
        self.ev.check(J, "no_aibox_lifecycle", clean and only == ["/usr/local/bin/aibox-harness"])
        self.ev.check(J, "no_canary_outside_home_j15", self.scan_clean())

    def j16(self):
        J = "J-HS-16"
        p = self.project
        dj = p / ".devcontainer" / "devcontainer.json"
        orig = dj.read_text()
        self.up(p)
        before = self.surrogates_equal() if self.surrogates else True
        for feature, version in (("ai/codex", "0.0.1"), ("ai/pi", "1.7.0")):
            text = re.sub(rf'("{re.escape(self.registry)}/{feature}:[^"]*"\s*:\s*)\{{[^}}]*\}}', rf'\1{{"version": "{version}"}}', orig)
            if text == orig:
                text = orig.replace(f'/{feature}:1": {{}}', f'/{feature}:1": {{"version": "{version}"}}')
            dj.write_text(text)
            cp = self.dc("build", "--workspace-folder", str(p), "--image-name", f"aibox-verify/{self.rec.run_id}-bad:latest")
            blob = cp.stdout + cp.stderr
            self.ev.check(J, f"unsupported_version_{feature.split('/')[1]}", cp.returncode != 0 and b"AIBOX_FEATURE_UNSUPPORTED_VERSION" in blob)
            self.ev.check(J, f"no_bad_image_{feature.split('/')[1]}", self.docker("image", "inspect", f"aibox-verify/{self.rec.run_id}-bad:latest").returncode != 0)
        dj.write_text(orig)
        self.ev.check(J, "volume_state_after_failed_build", before and (not self.surrogates or self.surrogates_equal()))
        self.exec("mkdir -p $HOME/.local/bin && printf '#!/bin/sh\\necho 0.0.1\\n' > $HOME/.local/bin/claude && chmod +x $HOME/.local/bin/claude")
        probe = self.out_of("aibox-harness plan --probe --format json")
        dry = self.out_of("aibox-harness launch claude --dry-run --format json")
        self.ev.check(J, "home_copy_present_not_used", "home_copy_present" in probe and "/usr/local/bin/claude" in dry and ".local/bin" not in dry)
        self.exec("printf '#!/bin/sh\\necho 0.0.1\\n' > /usr/local/bin/opencode", "root")
        probe = self.out_of("aibox-harness plan --probe --format json")
        self.ev.check(J, "binary_version_mismatch_reported", "binary_version_mismatch" in probe)
        self.remove_container()
        self.up(p)
        self.ev.check(J, "pinned_executable_after_recreate", self.pins["opencode"] in self.out_of("/usr/local/bin/opencode --version"))

    def j17(self):
        J = "J-HS-17"
        p = self.project
        if not self.up(p):
            self.ev.fail(J)
            return
        cli = self.rec.run([self.aibox, "inspect", "--context", "local", "--project", str(p), "--format", "json"], timeout=120)
        mcp = self.mcp_inspect(p)
        probe = self.out_of("aibox-harness plan --probe --format json")
        try:
            a, b, c = json.loads(cli.stdout)["data"]["harnessState"], mcp, json.loads(probe)
            static = lambda s: {k: v for k, v in s.items() if k not in ("probe",)} if False else json.dumps({k: s[k] for k in ("panes", "home", "authority")}, sort_keys=True)
            ok = a == b and a["panes"] == ["claude", "opencode"] and a["home"]["mount"]["kind"] == "named_volume" and a["home"]["persistent"] is True \
                and a["authority"]["sensitiveRequestCount"] == 0 and static(a) == static(c) and {h["id"]: h["status"] for h in a["harnesses"]}["codex"] == "installed_not_launched"
        except (ValueError, KeyError, TypeError):
            ok = False
        self.ev.check(J, "plan_equals_inspect", ok)
        vol = self.home_volume
        self.remove_container()
        self.docker("rmi", self.image)
        left = self.docker("ps", "-a", "--filter", f"label=aibox.verify.run={self.rec.run_id}", "-q", "--no-trunc").stdout.split()
        vols = self.docker("volume", "ls", "-q").stdout.decode().split()
        self.ev.check(J, "volume_retained", vol in vols and not [x for x in left if x.decode() not in self.rec.extra_containers])
        self.ev.cleanup["homeVolumeRetainedUntilCleanup"] = vol in vols
        calls = self.rec.calls()
        self.ev.check(J, "recorder_clean", not any(DELETING.search(c) for c in calls) and not any(AIBOX_LIFECYCLE.search(c) for c in calls) and bool(calls))

    def mcp_inspect(self, project: Path):
        req = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "v1-10", "version": "1"}}},
               {"jsonrpc": "2.0", "method": "notifications/initialized"},
               {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "inspect_workspace", "arguments": {"requestId": "v110", "projectRoot": str(project), "effectiveConfig": False}}}]
        # standard input stays open until the answer is there: the server cancels a running call when its input ends
        p = subprocess.Popen([str(self.aibox), "mcp", "serve", "--context", "local"], env=self.rec.env(), cwd=str(self.rec.work),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        timer = threading.Timer(60, p.kill)
        timer.start()
        try:
            p.stdin.write(("\n".join(json.dumps(r) for r in req) + "\n").encode())
            p.stdin.flush()
            for ln in p.stdout:
                try:
                    m = json.loads(ln)
                except ValueError:
                    continue
                if m.get("id") == 2:
                    return (((m.get("result") or {}).get("structuredContent") or {}).get("data") or {}).get("harnessState")
        finally:
            timer.cancel()
            p.stdin.close()
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        return None

    # -- cleanup of exactly this run's resources
    def cleanup(self):
        for c in list(dict.fromkeys(self.rec.containers + self.rec.extra_containers)):
            if self.docker("rm", "-f", c).returncode == 0:
                self.ev.cleanup["containersRemoved"] += 1
        for i in self.rec.images:
            if self.docker("rmi", "-f", i).returncode == 0:
                self.ev.cleanup["imagesRemoved"] += 1
        for q in self.docker("image", "ls", "-q", "--filter", f"reference=aibox-verify/{self.rec.run_id}-*").stdout.decode().split():
            self.docker("rmi", "-f", q)
        for v in self.rec.volumes:  # the explicit, last step
            if self.docker("volume", "rm", v).returncode == 0:
                self.ev.cleanup["volumesRemoved"] += 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--allow-root", action="store_true")
    ap.add_argument("--aibox", required=True, help="the built host aibox executable (inspect, mcp serve)")
    ap.add_argument("--output", help="new absolute evidence directory")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--registry-image", default=REGISTRY_IMAGE)
    args = ap.parse_args(argv)
    problems = refusals(args)
    if problems:
        for p in problems:
            print(f"verify-v1-10-host: {p}", file=sys.stderr)
        return 2
    unknown = [j for j in args.journey if j not in ALL_JOURNEYS]
    if unknown:
        print(f"verify-v1-10-host: unknown journeys {unknown}", file=sys.stderr)
        return 2
    selected = args.journey or ALL_JOURNEYS
    deps = journey_dependencies(selected)
    if deps:
        for d in deps:
            print(f"verify-v1-10-host: {d}", file=sys.stderr)
        return 2
    import signal
    signal.signal(signal.SIGINT, signal.default_int_handler)  # a background job inherits SIG_IGN; cleanup must run on INT and TERM
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    aibox = Path(args.aibox).resolve()
    if not os.access(aibox, os.X_OK):
        print("verify-v1-10-host: --aibox is not an executable file", file=sys.stderr)
        return 2
    if scanner_self_test():
        print("verify-v1-10-host: the canary scanner self-test failed", file=sys.stderr)
        return 2
    out = Path(args.output)
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-10-host-")).resolve()
    ev, host, rec = Evidence(), None, None
    code = 1
    try:
        rec = Recorder(work, uuid.uuid4().hex[:12], os.environ.get("DOCKER_HOST"))
        info = json.loads(rec.run(["docker", "info", "--format", "{{json .}}"], timeout=60, check=True).stdout)
        if info.get("OSType") != "linux" or info.get("Architecture") not in ("x86_64", "amd64"):
            raise Refusal("the Docker server is not linux/amd64")
        prepare_cli(rec)
        host = Host(rec, ev, aibox, out, args.registry_image)
        host.start_registry()
        host.publish_features()
        for jid in ALL_JOURNEYS:
            if jid not in selected:
                continue
            try:
                getattr(host, jid.lower().replace("j-hs-", "j"))()
            except Infrastructure as exc:
                print(f"{jid}: infrastructure: {exc}", file=sys.stderr)
                ev.fail(jid)
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                ev.fail(jid)
        code = 0 if all(ev.journeys.get(j, {}).get("result") == "pass" for j in selected) else 1
    except (Infrastructure, Refusal) as exc:
        print(f"verify-v1-10-host: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("verify-v1-10-host: interrupted; cleaning up", file=sys.stderr)
        code = 2
    finally:
        if host:
            try:
                host.cleanup()
            except Exception as exc:  # noqa: BLE001
                print(f"cleanup: {exc}", file=sys.stderr)
        try:
            container_uid = host.container_uid if host else 0
            run_info = {"commit": host.commit if host else "0" * 40, "target": "linux/amd64+docker", "engineKind": "docker",
                        "engineVersion": re.sub(r"[^0-9A-Za-z.+-]", "", str(info.get("ServerVersion", "0")))[:31] if rec and "info" in dir() else "0",
                        "rootless": bool(rec and "info" in dir() and "rootless" in ",".join(info.get("SecurityOptions") or [])),
                        "devcontainerCliVersion": CLI_VERSION, "hostUid": os.getuid(), "containerUid": container_uid or 0}
            schema = json.loads((SPEC / "schemas/host-evidence.schema.json").read_text())
            data = finalize_evidence(build_document(ev, run_info, selected), schema, host.canaries if host else [])
            out.mkdir(parents=True, mode=0o700)
            (out / "host-run.json").write_bytes(data)
            print(f"evidence: {out / 'host-run.json'}")
        except Exception as exc:  # noqa: BLE001
            print(f"verify-v1-10-host: evidence not written: {exc}", file=sys.stderr)
            code = 2
        shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
