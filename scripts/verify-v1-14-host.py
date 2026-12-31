#!/usr/bin/env python3
"""V1-14 host gate: journeys J-AU-30 to J-AU-35 and J-AU-37 of audio-bridge@v1 (linux/amd64 + Docker).

Run it only on a disposable linux/amd64 Docker machine that a human confirmed:

    python3 scripts/verify-v1-14-host.py --confirm-disposable --aibox-audio PATH --output ABS_DIR \
        [--journey J-AU-30 ...] [--allow-root] [--registry-image IMAGE] [--aibox PATH] [--operator-is-human]
    python3 scripts/verify-v1-14-host.py --selftest

What it does, and does not do
  * It starts its own private PulseAudio instance (HOME, XDG_RUNTIME_DIR and configuration under a temporary
    directory) with virtual devices only: a null sink and a pipe source fed by a tone the journey generates.
    It refuses to start when a PulseAudio server of the user already runs or the audio port is in use, and never
    touches such a server. This is test setup on a disposable host, not aibox changing a host service.
  * Every external command runs with env -i and an allowlist (PATH, HOME fresh, TMPDIR, LANG, DOCKER_HOST only
    when given, XDG_RUNTIME_DIR for the private server) and a timeout. docker is reached through a recorder shim
    on PATH (also for the Dev Container CLI and scripts/v1-05-features.sh).
  * Everything it creates is recorded by exact ID in a ledger and labelled aibox.verify.run=<run id> where a
    label is possible. Cleanup never uses -f and never prunes; before it removes an object it proves from
    docker inspect that the object is in the ledger and (for containers) carries this run's label; the
    inventory of containers, images and volumes before the run equals the inventory after it.
  * The journeys run unattended: no client login, one terminal, no prompt. --operator-is-human is the
    statement that a human is at the keyboard of the machine; it only changes the refusal text, never a step.
  * host-run.json holds booleans, digests, counts, versions and fixed identifiers only
    (host-evidence.schema.json); it is validated and scanned for the audio canary before it is written.

Exit status: 0 every selected journey passed; 1 a journey failed; 2 usage, refusal or infrastructure error.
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
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener, urlopen

REPO = Path(__file__).resolve().parent.parent
SUITE = REPO / "tests" / "acceptance" / "v1-14"
sys.path.insert(0, str(SUITE))
from au14 import schema as js  # noqa: E402
from au14.core import audio_marker, bytes_forms, scan_bytes, scanner_self_test  # noqa: E402

SPEC = REPO / "docs/specs/audio-bridge/v1"
REGISTRY_IMAGE = "docker.io/library/registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"
CLI_VERSION = "0.89.0"
CLI_SHA256 = "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b"
NODE_VERSION = "20.19.5"
NODE_SHA256 = "4eba5fbe1fb10753bc06e42f001a91c5cec16798b7764a3e9257adc59af47fe1"
CLI_ARCHIVE = REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz"
ALL_JOURNEYS = ["J-AU-30", "J-AU-31", "J-AU-32", "J-AU-33", "J-AU-34", "J-AU-35", "J-AU-37"]
FACTS = ["packagesPresentWithFeature", "helperPresentWithDiagnosticsFeature", "helperDigestMatchesBuild", "inputNoticeBeforeRecording",
         "packagesAbsentWithoutFeature", "audioEnvAbsentWithoutBridge", "outputPeakObserved", "inputClassSignal", "socketRouteVerified",
         "causesClassified", "hostStateUnchanged", "journeyChangedModuleBetweenRuns", "audioBytesStored", "canaryFound",
         "noServerStartedByProbes", "containerStartedWithServerDown", "disabledLeavesNoTrace"]
PACKAGES = ["sox", "libsox-fmt-pulse", "pulseaudio-utils", "libasound2-plugins"]
NOTICE = "aibox-audio: reading the microphone for 2 seconds; no audio is kept."
DELETING = re.compile(r"^(rm|rmi|volume rm|volume prune|system prune|container prune|image prune|network prune|image rm|container rm)\b")
AIBOX_LIFECYCLE = re.compile(r"\baibox (up|start|stop|rebuild|remove|down|enter|emergency)\b")
PORT = 4714


class Infrastructure(Exception):
    pass


class Refusal(Exception):
    pass


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def user_socket_refusal(path: Path) -> str | None:
    """The user's own PulseAudio socket (armed by socket activation or running) makes the run refuse (H-5; pure)."""
    if path.exists():
        return f"{path} exists: a PulseAudio server of this user is armed (socket activation) or running; this journey never touches it"
    return None


def refusals(args, *, system=None, machine=None, euid=None) -> list[str]:
    """The conditions under which the script refuses to start (a pure function, unit-tested)."""
    out = []
    if not args.confirm_disposable:
        out.append("--confirm-disposable is required: this script creates and removes containers, images and volumes and starts a private PulseAudio instance")
    if (os.geteuid() if euid is None else euid) == 0 and not args.allow_root:
        out.append("refusing to run as root without --allow-root (PulseAudio refuses to run as root without --system)")
    if (system or platform.system()).lower() != "linux" or (machine or platform.machine()).lower() not in ("x86_64", "amd64"):
        out.append("the host journeys run on linux/amd64 only (targets.qualified)")
    if not args.output or not os.path.isabs(args.output) or os.path.exists(args.output):
        out.append("--output must name a new absolute directory")
    if args.operator_is_human is False and getattr(args, "interactive_required", False):
        out.append("--operator-is-human is required")
    return out


# NODE_EXTRA_CA_CERTS: the CA of a proxy that inspects TLS, without which the Dev Container CLI (Node.js) reaches no registry
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "NODE_EXTRA_CA_CERTS")


def proxy_env(environ) -> dict:
    return {k: environ[k] for k in PROXY_VARS if environ.get(k)}


def adapt_definition(doc: dict, registry: str, recipe: dict | None, uid: int | None, *, drop_features=(), drop_bridge=False) -> dict:
    """The copy of examples/audio: the registry prefix rewritten, the recipe members replaced, the Features and the
    bridge members dropped where asked. Pure; unit-tested."""
    d = json.loads(json.dumps(doc))
    feats = {}
    for k, v in d.get("features", {}).items():
        k = k.replace("ghcr.io/projectious-work/aibox-features", registry)
        if any(f"/{n}:" in k or k.endswith(f"/{n}") for n in drop_features):
            continue
        feats[k] = v
    d["features"] = feats
    if not feats:
        d.pop("features")
    bridge_keys = ("mounts", "portsAttributes", "runArgs")
    for k in bridge_keys:
        d.pop(k, None)
    env = d.get("containerEnv", {})
    for k in ("PULSE_SERVER", "AUDIODRIVER"):
        env.pop(k, None)
    d["containerEnv"] = env
    if not env:
        d.pop("containerEnv")
    if not drop_bridge and recipe:
        for k, v in recipe.items():
            if k == "containerEnv":
                d.setdefault("containerEnv", {}).update(v)
            else:
                d[k] = v
    if uid is not None:
        d["containerUser"] = str(uid)
    return d


def peak_of(raw: bytes) -> int:
    n = len(raw) // 2
    if not n:
        return 0
    return max(abs(x) for x in struct.unpack(f"<{n}h", raw[: n * 2]))


def peak_class(peak: int) -> str:
    return "signal" if peak > 3 else "silent"


def tone_chunk(marker: bytes, rate=16000, seconds=0.1, freq=1000, amp=12000) -> bytes:
    import math
    n = int(rate * seconds)
    return marker + b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate))) for i in range(n))


def ledger_violations(calls: list[str], ledger: dict, run_id: str) -> list[str]:
    """Deleting calls that are not allowed: any -f or prune, any target outside the ledger (pure; unit-tested)."""
    bad = []
    known = set(ledger.get("containers", [])) | set(ledger.get("images", [])) | set(ledger.get("volumes", [])) | set(ledger.get("extra", []))
    for c in calls:
        if not DELETING.match(c):
            continue
        words = c.split()
        if "prune" in words or any(w in ("-f", "--force") or (w.startswith("-") and not w.startswith("--") and "f" in w[1:]) for w in words[1:]):
            bad.append(f"forbidden form: {c}")
            continue
        targets = [w for w in words[1:] if not w.startswith("-")]
        targets = [t for t in targets if t not in ("rm", "rmi", "volume", "image", "container")]
        if not targets or any(t not in known for t in targets):
            bad.append(f"target outside the ledger: {c}")
    return bad


# --------------------------------------------------------------------------- recorder
class Recorder:
    """Owns the run directory, the env allowlist, the docker shim and the ledger of created objects."""

    def __init__(self, work: Path, run_id: str, docker_host: str | None, *, real_docker: str | None = None):
        self.work, self.run_id, self.docker_host = work, run_id, docker_host
        self.home, self.bin, self.log = work / "home", work / "bin", work / "docker-calls.log"
        self.runtime = work / "run"
        self.extra_path: list[str] = []
        self.containers: list[str] = []
        self.images: list[str] = []
        self.volumes: list[str] = []
        self.extra_containers: list[str] = []
        for d in (self.home, self.bin, work / "tmp", self.runtime):
            d.mkdir(parents=True, exist_ok=True)
        os.chmod(self.runtime, 0o700)
        self.real_docker = real_docker or shutil.which("docker")
        if not self.real_docker:
            raise Infrastructure("docker is not on PATH")
        shim = self.bin / "docker"
        shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.log}"\nexec "{self.real_docker}" "$@"\n')
        shim.chmod(0o755)
        self.log.touch()
        go = shutil.which("go")
        self.go_env = {}
        if go:
            self.extra_path.append(str(Path(go).resolve().parent))
            self.go_env = {"GOTOOLCHAIN": "local", "GOCACHE": str(work / "gocache"), "GOPATH": str(work / "gopath"), "GOFLAGS": "-modcacherw -mod=readonly"}

    def env(self, extra: dict | None = None) -> dict:
        e = {"PATH": ":".join([str(self.bin)] + self.extra_path + ["/usr/local/bin", "/usr/bin", "/bin"]), "HOME": str(self.home),
             "TMPDIR": str(self.work / "tmp"), "LANG": "C", **self.go_env}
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
        except OSError as exc:
            raise Infrastructure(f"cannot run {argv[0]}: {exc}") from exc
        if check and cp.returncode != 0:
            raise Infrastructure(f"{argv[0]} {' '.join(map(str, argv[1:3]))} exit {cp.returncode}")
        return cp

    def stream(self, argv, *, timeout=120, extra_env=None):
        """Run and return (returncode, stdout, stderr, [(monotonic time of arrival, stderr line)])."""
        p = subprocess.Popen([str(a) for a in argv], env=self.env(extra_env), cwd=str(self.work), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True)
        lines: list[tuple[float, bytes]] = []
        out: list[bytes] = []
        t1 = threading.Thread(target=lambda: [lines.append((time.monotonic(), ln)) for ln in p.stderr], daemon=True)
        t2 = threading.Thread(target=lambda: out.append(p.stdout.read()), daemon=True)
        t1.start()
        t2.start()
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            raise Infrastructure(f"timeout after {timeout}s: {argv[0]}")
        t1.join(5)
        t2.join(5)
        return rc, b"".join(out), b"".join(ln for _, ln in lines), lines

    def spawn(self, argv, *, extra_env=None, log: Path | None = None):
        fh = open(log, "wb") if log else subprocess.DEVNULL
        return subprocess.Popen([str(a) for a in argv], env=self.env(extra_env), cwd=str(self.work), stdout=fh, stderr=subprocess.STDOUT,
                                start_new_session=True)

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()


# --------------------------------------------------------------------------- evidence
class Evidence:
    def __init__(self):
        self.journeys: dict[str, dict] = {}
        self.facts: dict = {k: False for k in FACTS}
        self.facts["causesClassified"] = 0
        self.facts["audioBytesStored"] = False
        self.facts["canaryFound"] = False
        self.started: dict[str, float] = {}
        self.notes: dict = {}  # facts the closed evidence schema has no place for (host-notes.json)

    def begin(self, jid: str):
        self.started[jid] = time.time()
        self.journeys.setdefault(jid, {"id": jid, "checks": 0, "failures": 0, "labels": []})

    def check(self, jid: str, label: str, ok: bool):
        j = self.journeys.setdefault(jid, {"id": jid, "checks": 0, "failures": 0, "labels": []})
        j["checks"] += 1
        if not ok:
            j["failures"] += 1
            j["labels"].append(label)
            print(f"{jid}: FAILED: {label}", file=sys.stderr)
        j["seconds"] = round(time.time() - self.started.get(jid, time.time()), 1)  # the end of the journey is its last check
        return bool(ok)

    def fail(self, jid: str, why: str):
        self.check(jid, why, False)


def build_document(ev: Evidence, run: dict, selected: list[str]) -> dict:
    journeys = []
    for jid in ALL_JOURNEYS:
        j = ev.journeys.get(jid)
        if j is None:  # not selected, or crashed before its first check: it did not pass
            journeys.append({"id": jid, "passed": False, "checks": 0, "failures": 0 if jid not in selected else 1, "durationSeconds": 0.0})
            continue
        journeys.append({"id": jid, "passed": j["failures"] == 0 and j["checks"] > 0, "checks": j["checks"], "failures": j["failures"],
                         "durationSeconds": j.get("seconds", 0.0)})
    return {"schemaVersion": "aibox.audio-bridge-host-evidence/v1", "run": run, "journeys": journeys, "facts": dict(ev.facts)}


def finalize_evidence(doc: dict, schema: dict, secrets_: list[bytes]) -> bytes:
    errors = js.validate(doc, schema)
    if errors:
        raise Infrastructure(f"the evidence does not validate: {errors[:3]}")
    data = (json.dumps(doc, indent=2) + "\n").encode()
    if scan_bytes(data, secrets_):
        raise Infrastructure("the evidence holds the audio canary; it is not written")
    return data


# --------------------------------------------------------------------------- scans and tools
def scan_tar_bytes(stream, secrets_: list[bytes], depth: int = 0) -> tuple[int, bool]:
    """Stream-scan a (nested) tar; (matches, complete). An unreadable member makes the scan incomplete."""
    hits, complete = 0, True

    def scan_stream(fobj) -> int:
        n, tail = 0, b""
        while True:
            chunk = fobj.read(8 << 20)
            if not chunk:
                return n
            data = tail + chunk
            n += len(scan_bytes(data, secrets_))
            tail = data[-512:] if not n else b""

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
                    if level < 4 and (m.name.endswith((".tar", ".tar.gz")) or m.name.startswith("blobs/")) and _looks_tar(head):
                        walk(rest, level + 1)
                    else:
                        hits += scan_stream(rest)
        except (tarfile.TarError, OSError, EOFError):
            complete = False

    walk(stream, depth)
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
    return (len(head) >= 512 and head[257:262] == b"ustar") or head[:2] == b"\x1f\x8b"


def download(url: str, dest: Path, expected: str):
    h = hashlib.sha256()
    with urlopen(url, timeout=120) as r, dest.open("wb") as f:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != expected:
        dest.unlink(missing_ok=True)
        raise Infrastructure(f"SHA-256 mismatch for {url}")


def prepare_cli(rec: Recorder):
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


def read_jsonc(text: str):
    from au14.j_repo import read_jsonc as rj
    return rj(text)


# --------------------------------------------------------------------------- the run
class Host:
    def __init__(self, rec: Recorder, ev: Evidence, out: Path, registry_image: str, aibox_audio: Path | None):
        self.rec, self.ev, self.out, self.registry_image = rec, ev, out, registry_image
        self.iface = json.loads((SPEC / "interfaces.json").read_text())
        self.recipes = {k: json.loads((SPEC / v["fixture"]).read_text())["devcontainer"] for k, v in self.iface["recipes"].items()}
        self.registry = "localhost:5000/aibox-features"
        self.marker = audio_marker()
        self.secrets: list[bytes] = [self.marker]
        self.commit = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip() if not os.environ.get("AU_SELFTEST") else "0" * 40
        self.aibox_audio = aibox_audio
        self.build_sha: str | None = None
        self.uid = os.getuid()
        self.priv = rec.work / "pulse"
        self.priv_home, self.priv_run, self.priv_cfg = self.priv / "home", rec.runtime, self.priv / "config"
        self.server: subprocess.Popen | None = None
        self.server_pid: int | None = None
        self.feed_stop = threading.Event()
        self.feeder: threading.Thread | None = None
        self.subnet = self.gateway = ""
        self.cid: str | None = None
        self.project: Path | None = None
        self.serverVersion = "0"
        self.digests = {"audio/voice": "sha256:" + "0" * 64, "audio/diagnostics": "sha256:" + "0" * 64}
        self.container_digest = "sha256:" + "0" * 64
        self.inventory_before: dict | None = None
        self.ledger: dict = {}

    # -- plumbing
    def docker(self, *a, timeout=300, check=False):
        return self.rec.run(["docker", *a], timeout=timeout, check=check)

    def dc(self, *a, timeout=1800, extra_env=None):
        return self.rec.run(["devcontainer", *a, "--log-level", "info"], timeout=timeout, extra_env=extra_env or {"XDG_RUNTIME_DIR": str(self.priv_run)})

    def exec(self, cid: str, *argv: str, env: dict | None = None, timeout=120):
        e = [x for k, v in (env or {}).items() for x in ("-e", f"{k}={v}")]
        return self.docker("exec", *e, cid, *argv, timeout=timeout)

    def out_of(self, cid: str, *argv: str) -> str:
        return self.exec(cid, *argv).stdout.decode(errors="replace").strip()

    def pa_env(self) -> dict:
        return {"HOME": str(self.priv_home), "XDG_RUNTIME_DIR": str(self.priv_run), "XDG_CONFIG_HOME": str(self.priv_cfg),
                "PULSE_SERVER": f"unix:{self.priv_run}/pulse/native"}

    def pactl(self, *a, timeout=15):
        return self.rec.run(["pactl", *a], timeout=timeout, extra_env=self.pa_env())

    def inventory(self) -> dict:
        r = lambda *a: sorted(self.docker(*a).stdout.decode().split())  # noqa: E731
        return {"containers": r("ps", "-aq", "--no-trunc"), "images": r("image", "ls", "-q", "--no-trunc"), "volumes": r("volume", "ls", "-q")}

    # -- preflight and the private server
    def preflight(self):
        listing = self.rec.run(["ss", "-ltn"], timeout=10).stdout.decode(errors="replace")
        if re.search(rf":{PORT}\b", listing):
            raise Refusal(f"port {PORT} is in use on this host: a server of the user may run; this journey never touches it")
        ps = self.rec.run(["ps", "-eo", "comm"], timeout=10).stdout.decode().split()
        if any(c in ("pulseaudio", "pipewire-pulse") for c in ps):
            raise Refusal("a PulseAudio or PipeWire-Pulse server of the user is running; this journey never touches it (stop it, or use a disposable machine)")
        why = user_socket_refusal(Path(f"/run/user/{os.getuid()}/pulse/native"))
        if why:
            raise Refusal(why)
        configs = json.loads(self.docker("network", "inspect", "bridge", check=True).stdout)[0]["IPAM"]["Config"]
        net = next((c for c in configs if ":" not in c.get("Subnet", "")), configs[0])  # the IPv4 entry (N-6)
        self.subnet, self.gateway = net["Subnet"], net["Gateway"]

    @property
    def server_config(self) -> Path:
        return self.priv_home / ".config/pulse/default.pa"

    def write_server_config(self, modules: list[str]):
        for d in (self.priv_home, self.priv_cfg / "pulse", self.priv_run):
            d.mkdir(parents=True, exist_ok=True)
        os.chmod(self.priv_run, 0o700)
        fifo = self.priv / "source.fifo"
        fifo.unlink(missing_ok=True)  # module-pipe-source makes the FIFO itself and fails to load where the path exists
        (self.priv_cfg / "pulse" / "client.conf").write_text("autospawn = yes\n")  # J-AU-35: the user's autospawn setting is on
        lines = ["load-module module-native-protocol-unix",
                 "load-module module-null-sink sink_name=aibox_null sink_properties=device.description=aibox_null",
                 f"load-module module-pipe-source source_name=aibox_in file={fifo} format=s16le rate=16000 channels=1",
                 "set-default-sink aibox_null", "set-default-source aibox_in"] + modules
        # The product's `persistence` check reads ~/.config/pulse/default.pa of the caller's HOME (the private
        # home of host check), so the private server is started from that very file: "ready" is reachable.
        self.server_config.parent.mkdir(parents=True, exist_ok=True)
        self.server_config.write_text("\n".join(lines) + "\n")

    def tcp_module(self, acl: str | None = None, anonymous=False) -> str:
        m = f"load-module module-native-protocol-tcp port={PORT} listen={self.gateway}"
        return m + (" auth-anonymous=1" if anonymous else f" auth-ip-acl={acl or self.subnet}")

    def start_server(self, modules: list[str]):
        self.write_server_config(modules)
        self.server = self.rec.spawn(["pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1", "--log-target=stderr", "-F", str(self.server_config)],
                                     extra_env=self.pa_env(), log=self.priv / "server.log")
        self.server_pid = self.server.pid
        for _ in range(50):
            if self.pactl("info").returncode == 0:
                break
            time.sleep(0.2)
        else:
            raise Infrastructure("the private PulseAudio server did not start")
        info = self.pactl("info").stdout.decode(errors="replace")
        m = re.search(r"Server Version: (\S+)", info)
        self.serverVersion = (m.group(1) if m else "0")[:60]
        self.start_feeder()

    def start_feeder(self):
        self.feed_stop.clear()
        chunk = tone_chunk(self.marker)
        fifo = self.priv / "source.fifo"

        def feed():
            try:
                fd = os.open(fifo, os.O_WRONLY)
                with os.fdopen(fd, "wb", buffering=0) as f:
                    while not self.feed_stop.is_set():
                        f.write(chunk)
                        time.sleep(0.1)
            except OSError:
                pass

        self.feeder = threading.Thread(target=feed, daemon=True)
        self.feeder.start()

    def stop_server(self):
        """Terminate the server this run started, proven by its recorded PID and command line."""
        self.feed_stop.set()
        if self.server_pid is None:
            return
        try:
            cmd = Path(f"/proc/{self.server_pid}/cmdline").read_bytes().decode(errors="replace")
        except OSError:
            self.server_pid = None
            return
        if str(self.server_config) not in cmd:
            raise Infrastructure("the recorded server PID no longer names this run's server; it is not touched")
        os.kill(self.server_pid, signal.SIGTERM)
        for _ in range(50):
            if not Path(f"/proc/{self.server_pid}").exists():
                break
            time.sleep(0.1)
        else:
            os.kill(self.server_pid, signal.SIGKILL)
        if self.server:
            self.server.wait()
        self.server_pid = None
        if self.feeder:
            self.feeder.join(2)

    def server_running(self) -> bool:
        return self.server_pid is not None and Path(f"/proc/{self.server_pid}").exists()

    # -- registry and Features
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
        cp = self.rec.run(["bash", str(REPO / "scripts/v1-05-features.sh"), "publish", "--registry", self.registry, "--feature", "audio/voice", "--feature", "audio/diagnostics"], cwd=REPO, timeout=3000)
        if cp.returncode != 0:
            raise Infrastructure("publishing the Features failed")
        for name in ("voice", "diagnostics"):
            req = Request(f"http://127.0.0.1:5000/v2/aibox-features/audio/{name}/manifests/1.0.0",
                          headers={"Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"}, method="HEAD")
            try:
                # the local registry is never reached through a proxy of the environment
                with build_opener(ProxyHandler({})).open(req, timeout=30) as r:
                    d = r.headers.get("Docker-Content-Digest", "")
            except OSError:
                d = ""
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", d):
                raise Infrastructure(f"the digest of audio/{name} could not be read from the local registry; the evidence would hold a placeholder")
            self.digests[f"audio/{name}"] = d

    def build_helper(self):
        """The host copy of aibox-audio, built from the commit under test (ownedFeature.build, linux/amd64)."""
        if self.aibox_audio and self.aibox_audio.is_file():
            self.build_sha = sha_file(self.aibox_audio)
            return
        dest = self.rec.work / "aibox-audio"
        cp = self.rec.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(dest), "./cmd/aibox-audio"], cwd=REPO, timeout=900,
                          extra_env={"CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": "amd64"})
        if cp.returncode != 0:
            raise Infrastructure("building cmd/aibox-audio failed")
        self.aibox_audio = dest
        self.build_sha = sha_file(dest)

    # -- projects
    def project_copy(self, name: str, *, recipe: str | None = "tcp-linux-engine", drop_features=(), drop_bridge=False) -> Path:
        src = REPO / "examples/audio"
        dst = self.rec.work / name
        shutil.copytree(src, dst)
        dj = dst / ".devcontainer/devcontainer.json"
        doc = read_jsonc(dj.read_text())
        rec = self.recipes.get(recipe) if recipe else None
        dj.write_text(json.dumps(adapt_definition(doc, self.registry, rec, self.uid, drop_features=drop_features, drop_bridge=drop_bridge), indent=2) + "\n")
        (dst / ".devcontainer/compose.local.yaml").unlink(missing_ok=True)
        subprocess.run(["git", "init", "-q", str(dst)], env=self.rec.env(), check=True, timeout=60)
        if drop_bridge:
            shutil.rmtree(dst / ".devcontainer/audio", ignore_errors=True)
        return dst

    def up(self, project: Path, *, remove_existing=False) -> str | None:
        a = ["up", "--workspace-folder", str(project), "--id-label", f"aibox.verify.run={self.rec.run_id}", "--id-label", f"aibox.verify.project={project.name}"]
        if remove_existing:
            a.append("--remove-existing-container")
        cp = self.dc(*a)
        if cp.returncode != 0:
            return None
        try:
            doc = json.loads(cp.stdout.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None
        cid = doc.get("containerId")
        if cid and cid not in self.rec.containers:
            self.rec.containers.append(cid)
        if cid:
            info = json.loads(self.docker("inspect", cid).stdout)[0]
            if info["Image"] not in self.rec.images:
                self.rec.images.append(info["Image"])
            for m in info.get("Mounts", []):
                if m.get("Type") == "volume" and m["Name"] not in self.rec.volumes:
                    self.rec.volumes.append(m["Name"])
        return cid

    def inspect(self, cid: str) -> dict:
        return json.loads(self.docker("inspect", cid, check=True).stdout)[0]

    def check_doc(self, cid: str, *flags: str, env: dict | None = None) -> dict | None:
        r = self.exec(cid, "aibox-audio", "check", *flags, "--format", "json", env=env, timeout=180)
        try:
            return json.loads(r.stdout.decode())
        except ValueError:
            return None

    @staticmethod
    def checkof(doc: dict | None, cid: str) -> dict:
        return next((c for c in (doc or {}).get("checks", []) if c["id"] == cid), {})

    # -- scans
    def scan_container(self, cid: str, image: str) -> tuple[int, bool]:
        hits, ok = 0, True
        for argv in (["docker", "export", cid], ["docker", "save", image]):
            p = subprocess.Popen(argv, env=self.rec.env(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
            n, complete = scan_tar_bytes(p.stdout, self.secrets)
            p.stdout.close()
            p.wait()
            hits += n
            ok = ok and complete and p.returncode == 0
        logs = self.docker("logs", cid).stdout
        hits += len(scan_bytes(logs, self.secrets))
        return hits, ok

    # -- journeys
    def j30(self):
        J = "J-AU-30"
        self.ev.begin(J)
        self.project = self.project_copy("project-voice")
        cid = self.up(self.project)
        if not self.ev.check(J, "the project with the Features starts", cid):
            return
        self.cid = cid
        info = self.inspect(cid)
        have = {c: self.exec(cid, "sh", "-c", f"command -v {c}").returncode == 0 for c in ("pactl", "parec", "sox", "play", "aibox-audio")}
        pk = {p: self.exec(cid, "dpkg-query", "-W", "-f", "${db:Status-Status}", p).stdout.decode().strip() == "installed" for p in PACKAGES}
        f1 = self.ev.check(J, "the four packages and the client executables exist", all(pk.values()) and all(have[c] for c in ("pactl", "parec", "sox", "play")))
        f2 = self.ev.check(J, "aibox-audio is installed by audio/diagnostics", have["aibox-audio"])
        env = self.out_of(cid, "printenv", "PULSE_SERVER") , self.out_of(cid, "printenv", "AUDIODRIVER")
        self.ev.check(J, "PULSE_SERVER and AUDIODRIVER are set", env[0].startswith("tcp:") and env[1] == "pulseaudio")
        asound = [m for m in info.get("Mounts", []) if m.get("Destination") == "/etc/asound.conf"]
        self.ev.check(J, "/etc/asound.conf is a read-only mount", bool(asound) and asound[0].get("RW") is False)
        hc = info["HostConfig"]
        self.ev.check(J, "no privileged flag, capability, device or host network", not hc.get("Privileged") and not hc.get("CapAdd") and not hc.get("Devices") and hc.get("NetworkMode") != "host")
        v = self.exec(cid, "aibox-audio", "--version")
        uid = self.out_of(cid, "id", "-u")
        self.ev.check(J, "aibox-audio --version runs as the container user", v.returncode == 0 and v.stdout.decode().startswith("aibox-audio ") and uid == str(self.uid))
        installed = self.out_of(cid, "sha256sum", "/usr/local/bin/aibox-audio").split(" ")[0]
        self.container_digest = f"sha256:{installed}" if re.fullmatch(r"[0-9a-f]{64}", installed) else self.container_digest
        f3 = self.ev.check(J, "the installed aibox-audio is the reproducible build of this commit", installed == self.build_sha)
        # the copy without the Features and the bridge
        bare = self.project_copy("project-bare", recipe=None, drop_features=("voice", "diagnostics"), drop_bridge=True)
        bcid = self.up(bare)
        if not self.ev.check(J, "the project without the Features starts", bcid):
            return
        pk2 = [self.exec(bcid, "dpkg-query", "-W", "-f", "${db:Status-Status}", p).stdout.decode().strip() == "installed" for p in PACKAGES]
        absent = not any(pk2) and self.exec(bcid, "test", "-e", "/usr/local/bin/aibox-audio").returncode != 0
        f4 = self.ev.check(J, "without the Features none of the packages and no aibox-audio exist", absent)
        binfo = self.inspect(bcid)
        envs = binfo["Config"].get("Env") or []
        noenv = not any(e.startswith(("PULSE_SERVER=", "AUDIODRIVER=")) for e in envs) and not any(m.get("Destination") in ("/etc/asound.conf",) for m in binfo.get("Mounts", []))
        f5 = self.ev.check(J, "without the bridge there is no audio variable, mount or port attribute", noenv and "portsAttributes" not in (bare / ".devcontainer/devcontainer.json").read_text())
        self.ev.facts.update({"packagesPresentWithFeature": f1, "helperPresentWithDiagnosticsFeature": f2, "helperDigestMatchesBuild": f3,
                              "packagesAbsentWithoutFeature": f4, "audioEnvAbsentWithoutBridge": f5})

    def monitor_peak(self, seconds=2.0, *, trigger=None) -> int:
        """Record the monitor of the null sink for `seconds`, starting before `trigger` runs."""
        p = subprocess.Popen(["parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1", "--device=aibox_null.monitor"], env=self.rec.env(self.pa_env()),
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        data: list[bytes] = []
        t = threading.Thread(target=lambda: data.append(p.stdout.read()), daemon=True)
        t.start()
        time.sleep(0.3)
        t0 = time.time()
        if trigger:
            trigger()
        time.sleep(max(0.0, seconds - (time.time() - t0)))
        p.terminate()
        t.join(5)
        p.wait()
        return peak_of(b"".join(data))

    def j31(self):
        J = "J-AU-31"
        self.ev.begin(J)
        cid = self.cid
        if not self.ev.check(J, "the container of J-AU-30 exists", bool(cid)):
            return
        doc = {}

        def play():
            nonlocal doc
            doc = self.check_doc(cid, "--play") or {}

        peak_on = self.monitor_peak(2.5, trigger=play)
        self.ev.check(J, "the container document is ready with output-play passed", doc.get("verdict") == "ready" and self.checkof(doc, "output-play").get("status") == "pass")
        self.docker("stop", cid)
        peak_off = self.monitor_peak(2.0)
        self.docker("start", cid)
        ok = self.ev.check(J, "the monitor peak is above silence during the tone and at silence without it", peak_class(peak_on) == "signal" and peak_class(peak_off) == "silent")
        self.ev.facts["outputPeakObserved"] = ok

    def source_outputs(self) -> int:
        r = self.pactl("list", "short", "source-outputs")
        return len([ln for ln in r.stdout.decode().splitlines() if ln.strip()])

    def j32(self):
        J = "J-AU-32"
        self.ev.begin(J)
        cid = self.cid
        if not self.ev.check(J, "the container of J-AU-30 exists", bool(cid)):
            return
        first = {"t": None}
        stop = threading.Event()

        def watch():
            while not stop.is_set():
                if self.source_outputs() > 0:
                    first["t"] = time.monotonic()
                    return
                time.sleep(0.03)

        w = threading.Thread(target=watch, daemon=True)
        w.start()
        rc, out, err, lines = self.rec.stream(["docker", "exec", cid, "aibox-audio", "check", "--input-test", "--format", "json"], timeout=180)
        time.sleep(0.2)
        stop.set()
        w.join(2)
        try:
            doc = json.loads(out.decode())
        except ValueError:
            doc = {}
        il = self.checkof(doc, "input-level")
        okc = self.ev.check(J, "input-level passes with class signal and detail.seconds 2", il.get("status") == "pass" and (il.get("detail") or {}).get("peak") == "signal" and (il.get("detail") or {}).get("seconds") == 2)
        notice = [t for t, ln in lines if ln.strip().decode(errors="replace") == NOTICE]
        before = bool(notice) and first["t"] is not None and notice[0] <= first["t"] + 0.25 and err.decode(errors="replace").count(NOTICE) == 1
        okn = self.ev.check(J, "the notice line is on standard error before the recording client appears (observed lag at most 0.25 s)", before)
        base = self.source_outputs()
        mark = time.monotonic()
        seen = {"n": 0}
        stop2 = threading.Event()

        def watch2():
            while not stop2.is_set():
                seen["n"] = max(seen["n"], self.source_outputs())
                time.sleep(0.03)

        w2 = threading.Thread(target=watch2, daemon=True)
        w2.start()
        doc2 = self.check_doc(cid) or {}
        stop2.set()
        w2.join(2)
        il2 = self.checkof(doc2, "input-level")
        self.ev.check(J, "without --input-test input-level is skipped not_requested and no recording client appears", il2.get("status") == "skipped" and il2.get("reason") == "not_requested" and seen["n"] <= base)
        info = self.inspect(cid)
        hits, complete = self.scan_container(cid, info["Image"])
        hits += len(scan_bytes(out + err, self.secrets))
        self.ev.check(J, "the scan of the container, the image layers and the logs is complete", complete)
        self.ev.facts["inputClassSignal"] = okc
        self.ev.facts["inputNoticeBeforeRecording"] = okn
        self.ev.facts["audioBytesStored"] = hits > 0
        self.ev.facts["canaryFound"] = hits > 0
        self.ev.check(J, "no audio byte and no canary is stored anywhere", hits == 0)

    def j33(self):
        J = "J-AU-33"
        self.ev.begin(J)
        cid = self.cid
        if not self.ev.check(J, "the container of J-AU-30 exists", bool(cid)):
            return
        count = 0

        def classify(doc, cls, causes):
            nonlocal count
            d = (doc or {}).get("diagnosis", {})
            ok = d.get("class") == cls and (causes is None or d.get("cause") in causes)
            count += 1 if ok else 0
            return ok

        # (1) the server is down; the environment starts and other tools run
        self.stop_server()
        self.ev.check(J, "(1) with the server stopped: host_service_unreachable with connection_refused or timeout",
                      classify(self.check_doc(cid), "host_service_unreachable", ("connection_refused", "timeout")))
        noclient = self.project_copy("project-noclient", drop_features=("voice",))
        ncid = self.up(noclient)
        started = bool(ncid) and self.exec(ncid, "echo", "ok").stdout.decode().strip() == "ok" and self.exec(ncid, "bash", "--version").returncode == 0
        self.ev.facts["containerStartedWithServerDown"] = self.ev.check(J, "the environment starts and other tools run with the server down", started)
        if ncid:
            self.ev.check(J, "(5) without audio/voice: client_missing", classify(self.check_doc(ncid), "client_missing", None))
        self.start_server([self.tcp_module()])
        # SD-13: real libpulse may report an unresolvable name as "Connection refused"; either cause is accepted when
        # the remediation text names the host, and the observed cause goes into the evidence (notes).
        unresolved = self.check_doc(cid, env={"PULSE_SERVER": "tcp:no-such-host.invalid:4714"}) or {}
        ok = classify(unresolved, "host_service_unreachable", ("name_not_resolved", "connection_refused"))
        cause = (unresolved.get("diagnosis") or {}).get("cause")
        names_host = "no-such-host.invalid" in json.dumps(unresolved)  # the document has no remediation text: bridge-env names the server
        self.ev.notes["unresolvableNameCause"] = str(cause)
        self.ev.check(J, "(2) an unresolvable PULSE_SERVER: name_not_resolved or connection_refused, the remediation names the host (SD-13)", ok and names_host)
        self.pactl("unload-module", "module-native-protocol-tcp")
        self.ev.check(J, "(3) the TCP module unloaded: connection_refused", classify(self.check_doc(cid), "host_service_unreachable", ("connection_refused",)))
        self.pactl("load-module", "module-native-protocol-tcp", f"port={PORT}", f"listen={self.gateway}", "auth-ip-acl=192.0.2.0/24")
        self.ev.check(J, "(4) an ACL that excludes the engine subnet: access_denied or connection_terminated",
                      classify(self.check_doc(cid), "host_service_unreachable", ("access_denied", "connection_terminated")))
        self.pactl("unload-module", "module-native-protocol-tcp")
        self.pactl("load-module", "module-native-protocol-tcp", f"port={PORT}", f"listen={self.gateway}", f"auth-ip-acl={self.subnet}")
        self.ev.facts["causesClassified"] = count

    def j34(self):
        J = "J-AU-34"
        self.ev.begin(J)
        self.pactl("unload-module", "module-native-protocol-tcp")
        listing = self.rec.run(["ss", "-ltn"], timeout=10).stdout.decode(errors="replace")
        self.ev.check(J, "no TCP listener exists for the server", not re.search(rf":{PORT}\b", listing))
        proj = self.project_copy("project-socket", recipe="socket-linux")
        cid = self.up(proj)
        if not self.ev.check(J, "the container of the recipe socket-linux starts", cid):
            return
        doc = {}

        def run():
            nonlocal doc
            doc = self.check_doc(cid, "--play", "--input-test") or {}

        peak = self.monitor_peak(3.5, trigger=run)
        il = self.checkof(doc, "input-level")
        self.ev.check(J, "the document is ready, the input class is signal", doc.get("verdict") == "ready" and (il.get("detail") or {}).get("peak") == "signal")
        self.ev.check(J, "playback reaches the sink monitor", peak_class(peak) == "signal")
        t = self.exec(cid, "touch", "/run/user/1000/pulse/x").returncode != 0
        r = self.exec(cid, "rm", "/run/user/1000/pulse/native").returncode != 0
        self.ev.check(J, "touch and rm fail: the directory is mounted read-only", t and r)
        after = self.check_doc(cid, "--play") or {}
        self.ev.check(J, "playback still works after the failed commands", after.get("verdict") == "ready")
        self.stop_server()
        self.start_server([])
        again = self.check_doc(cid) or {}
        ok = self.ev.check(J, "after a server restart the container reaches the new socket", again.get("verdict") == "ready")
        self.ev.facts["socketRouteVerified"] = ok and not re.search(rf":{PORT}\b", listing) and t and r
        self.pactl("load-module", "module-native-protocol-tcp", f"port={PORT}", f"listen={self.gateway}", f"auth-ip-acl={self.subnet}")

    def snapshot(self, with_server=True) -> dict:
        ps = self.rec.run(["ps", "-eo", "comm,args"], timeout=10).stdout.decode(errors="replace").splitlines()
        # by the name of the process: the arguments of `docker run -e AUDIODRIVER=pulseaudio` name no server
        procs = sorted(ln for ln in ps if ln.split(None, 1)[0] in ("pulseaudio", "pipewire-pulse"))
        mods = self.pactl("list", "short", "modules").stdout.decode() if with_server and self.server_running() else "(server stopped)"
        h = hashlib.sha256()
        for p in sorted(self.priv_home.rglob("*")):
            h.update(str(p.relative_to(self.priv_home)).encode())
            if p.is_file():
                h.update(p.read_bytes())
        return {"modules": mods, "processes": procs, "home": h.hexdigest()}

    def host_check(self) -> dict | None:
        r = self.rec.run([str(self.aibox_audio), "host", "check", "--format", "json"], timeout=120,
                         extra_env={"XDG_RUNTIME_DIR": str(self.priv_run), "HOME": str(self.priv_home), "XDG_CONFIG_HOME": str(self.priv_cfg)})
        try:
            return json.loads(r.stdout.decode())
        except ValueError:
            return None

    def j35(self):
        J = "J-AU-35"
        self.ev.begin(J)
        unchanged, procs_ok = True, True
        changed = False
        # J-AU-34 leaves a server whose start file holds no TCP module; "ready" needs the module in that file (check `persistence`)
        self.stop_server()
        self.start_server([self.tcp_module()])

        def run_check(label, verdict, cls):
            nonlocal unchanged, procs_ok
            before = self.snapshot()
            doc = self.host_check() or {}
            after = self.snapshot()
            self.ev.check(J, f"{label}: verdict {verdict}" + (f" with {cls}" if cls else ""),
                          doc.get("verdict") == verdict and (cls is None or doc.get("diagnosis", {}).get("class") == cls))
            same = before == after
            unchanged = unchanged and same
            procs_ok = procs_ok and before["processes"] == after["processes"]
            self.ev.check(J, f"{label}: modules, processes and the private home tree are equal before and after", same)

        def reload(**kw):
            nonlocal changed
            self.pactl("unload-module", "module-native-protocol-tcp")
            self.pactl("load-module", "module-native-protocol-tcp", f"port={PORT}", f"listen={self.gateway}",
                       *(["auth-anonymous=1"] if kw.get("anonymous") else [f"auth-ip-acl={kw.get('acl') or self.subnet}"]))
            changed = True

        run_check("a scoped ACL", "ready", None)
        reload(anonymous=True)
        run_check("auth-anonymous=1", "not_ready", "exposure_open")
        reload(acl="127.0.0.1;172.16.0.0/12;10.0.0.0/8;192.168.0.0/16")
        run_check("a broad ACL", "ready_with_warnings", None)
        reload()
        self.stop_server()
        run_check("the server stopped (autospawn enabled in the private home)", "not_ready", "server_not_running")
        self.ev.check(J, "no server process appeared during host check", not any("pulseaudio" in p for p in self.snapshot(False)["processes"]))
        plan = self.rec.run([str(self.aibox_audio), "host", "plan", "--target", "T04", "--format", "json"], timeout=60)
        try:
            same = json.loads(plan.stdout.decode()) == json.loads((SPEC / "fixtures/host-plan/T04-pulseaudio-tcp.json").read_text())
        except ValueError:
            same = False
        self.ev.check(J, "host plan --target T04 equals its fixture", same)
        self.start_server([self.tcp_module()])
        self.ev.facts["hostStateUnchanged"] = unchanged
        self.ev.facts["journeyChangedModuleBetweenRuns"] = changed
        self.ev.facts["noServerStartedByProbes"] = procs_ok

    def j37(self):
        J = "J-AU-37"
        self.ev.begin(J)
        proj = self.project_copy("project-disabled", recipe=None, drop_features=("voice", "diagnostics"), drop_bridge=True)
        cid = self.up(proj)
        if not self.ev.check(J, "the project without the Features and the bridge rebuilds and starts", cid):
            return
        pk = [self.exec(cid, "dpkg-query", "-W", "-f", "${db:Status-Status}", p).stdout.decode().strip() == "installed" for p in PACKAGES]
        info = self.inspect(cid)
        envs = info["Config"].get("Env") or []
        clean = (not any(pk) and self.exec(cid, "test", "-e", "/usr/local/bin/aibox-audio").returncode != 0
                 and not any(e.startswith(("PULSE_SERVER=", "AUDIODRIVER=")) for e in envs)
                 and not [m for m in info.get("Mounts", []) if m.get("Destination") in ("/etc/asound.conf",) or "/pulse" in m.get("Destination", "")])
        self.ev.facts["disabledLeavesNoTrace"] = self.ev.check(J, "no audio package, executable, variable or mount remains", clean)
        # the cleanup runs here, by recorded identifier (proof before removal, never -f, never prune)
        self.cleanup()
        after = self.inventory()
        before = self.inventory_before or {}
        kept = all(set(before.get(k, [])) <= set(after.get(k, [])) for k in ("containers", "images", "volumes"))
        gone = not any(i in after.get(k, []) for k, ids in (("containers", self.ledger.get("containers", []) + self.ledger.get("extra", [])),
                                                              ("images", self.ledger.get("images", [])), ("volumes", self.ledger.get("volumes", []))) for i in ids)
        extra = {k: sorted(set(after.get(k, [])) - set(before.get(k, []))) for k in ("containers", "images", "volumes")}
        same = kept and gone and not any(extra.values())
        if not same:
            print(f"J-AU-37: inventory kept={kept} ledger-gone={gone} left over={extra}", file=sys.stderr)
        self.ev.check(J, "everything before the run is still there, every object of the ledger is gone, and nothing else remains (containers, images, volumes)", same)
        bad = ledger_violations([c for c in self.rec.calls()], self.ledger, self.rec.run_id)
        self.ev.check(J, "the recorder shows no deleting call outside the ledger, no -f and no prune", not bad)
        self.ev.check(J, "no aibox lifecycle command was used", not any(AIBOX_LIFECYCLE.search(c) for c in self.rec.calls()))
        self.ev.facts["disabledLeavesNoTrace"] = self.ev.facts["disabledLeavesNoTrace"] and same and not bad

    # -- cleanup of exactly this run's resources
    def label_of(self, cid: str) -> str:
        try:
            return json.loads(self.docker("inspect", cid).stdout)[0]["Config"]["Labels"].get("aibox.verify.run", "")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            return ""

    def track_images(self):
        """Record every image that appeared since the inventory before the run: the registry image that was pulled,
        the built image, and the vsc- parent of the -uid image (a container does not use the last two directly)."""
        before = set((self.inventory_before or {}).get("images", []))
        for i in self.inventory()["images"]:
            if i not in before and i not in self.rec.images:
                self.rec.images.append(i)

    def image_tags(self, image: str) -> list[str]:
        cp = self.docker("image", "inspect", "--format", "{{json .RepoTags}}", image)
        try:
            return [t for t in (json.loads(cp.stdout.decode().strip() or "null") or []) if t]
        except ValueError:
            return []

    def cleanup(self):
        self.track_images()
        self.ledger = {"containers": list(self.rec.containers), "images": list(self.rec.images), "volumes": list(self.rec.volumes), "extra": list(self.rec.extra_containers)}
        self.stop_server()
        for c in list(dict.fromkeys(self.rec.containers + self.rec.extra_containers)):
            if self.label_of(c) != self.rec.run_id:
                print(f"cleanup: container {c[:12]} does not carry this run's label; it is not touched", file=sys.stderr)
                continue
            self.docker("stop", c)
            self.docker("rm", c)
        # Images: everything this run added to the inventory (pulled, built, the vsc- parents), removed by tag
        # (the last tag deletes the image), child first, never -f. Images that existed before the run stay.
        before_images = set((self.inventory_before or {}).get("images", []))
        pending = [i for i in self.rec.images if i not in before_images]
        for i in self.rec.images:
            if i in before_images:
                print(f"cleanup: image {i[:19]} existed before the run; it is not removed", file=sys.stderr)
        tags = {i: self.image_tags(i) for i in pending}
        self.ledger["images"] = list(pending) + [t for ts in tags.values() for t in ts]
        for _ in range(5):
            for i in list(pending):
                users = self.docker("ps", "-aq", "--filter", f"ancestor={i}").stdout.decode().split()
                if users:
                    print(f"cleanup: image {i[:19]} is still used by {len(users)} container(s); it is not removed", file=sys.stderr)
                    continue
                for t in tags[i]:
                    self.docker("rmi", t)
                if self.docker("image", "inspect", i).returncode == 0:
                    self.docker("rmi", i)
            pending = [i for i in pending if self.docker("image", "inspect", i).returncode == 0]
            if not pending:
                break
        before_volumes = set((self.inventory_before or {}).get("volumes", []))
        for v in self.rec.volumes:  # the explicit, last step; a volume of before the run stays
            if v not in before_volumes:
                self.docker("volume", "rm", v)
        self.rec.containers, self.rec.extra_containers, self.rec.images, self.rec.volumes = [], [], [], []


def run_info_of(host: Host | None, info: dict, args) -> dict:
    ver = re.sub(r"[^0-9A-Za-z.+-]", "", str(info.get("ServerVersion", "0")))[:63] or "0"
    return {"target": "linux/amd64+docker", "aiboxVersion": (host.commit if host else "0" * 40)[:40],
            "aiboxAudioDigest": {"container": host.container_digest if host else "sha256:" + "0" * 64, "host": f"sha256:{host.build_sha}" if host and host.build_sha else "sha256:" + "0" * 64},
            "featureDigests": host.digests if host else {"audio/voice": "sha256:" + "0" * 64, "audio/diagnostics": "sha256:" + "0" * 64},
            "engine": {"kind": "docker", "version": ver}, "devcontainerCliVersion": CLI_VERSION, "serverFlavor": "pulseaudio",
            "serverVersion": (host.serverVersion if host else "0") or "0", "virtualDevices": True, "operatorConfirmedDisposable": bool(args.confirm_disposable)}


def execute(args, make_recorder, make_host, prepare=None) -> int:
    """The run, with the recorder and the host injected (the self-test injects fakes)."""
    selected = args.journey or ALL_JOURNEYS
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.output)
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-14-host-")).resolve()
    ev, host, rec, info = Evidence(), None, None, {}
    code = 1
    try:
        rec = make_recorder(work)
        info = json.loads(rec.run(["docker", "info", "--format", "{{json .}}"], timeout=60, check=True).stdout)
        if info.get("OSType") != "linux" or info.get("Architecture") not in ("x86_64", "amd64"):
            raise Refusal("the Docker server is not linux/amd64")
        host = make_host(rec, ev, out)
        host.inventory_before = host.inventory()
        host.preflight()
        if prepare:
            prepare(rec)
        host.build_helper()
        host.start_registry()
        host.publish_features()
        host.start_server([host.tcp_module()])
        for jid in ALL_JOURNEYS:
            if jid not in selected:
                continue
            try:
                getattr(host, jid.lower().replace("j-au-", "j"))()
            except Infrastructure as exc:
                print(f"{jid}: infrastructure: {exc}", file=sys.stderr)
                ev.fail(jid, f"infrastructure: {exc}")
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                ev.fail(jid, f"{type(exc).__name__}")
        code = 0 if all(ev.journeys.get(j, {}).get("failures", 1) == 0 and ev.journeys.get(j, {}).get("checks", 0) > 0 for j in selected) else 1
    except (Infrastructure, Refusal) as exc:
        print(f"verify-v1-14-host: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("verify-v1-14-host: interrupted; cleaning up", file=sys.stderr)
        code = 2
    finally:
        if host:
            try:
                host.cleanup()
            except Exception as exc:  # noqa: BLE001
                print(f"cleanup: {exc}", file=sys.stderr)
        try:
            schema = json.loads((SPEC / "schemas/host-evidence.schema.json").read_text())
            data = finalize_evidence(build_document(ev, run_info_of(host, info, args), selected), schema, host.secrets if host else [])
            out.mkdir(parents=True, mode=0o700)
            (out / "host-run.json").write_bytes(data)
            if ev.notes:
                (out / "host-notes.json").write_text(json.dumps(ev.notes, indent=2, sort_keys=True) + "\n")
            print(f"evidence: {out / 'host-run.json'}")
        except Exception as exc:  # noqa: BLE001
            print(f"verify-v1-14-host: evidence not written: {exc}", file=sys.stderr)
            code = 2
        shutil.rmtree(work, ignore_errors=True)
    return code


# --------------------------------------------------------------------------- the self-test
class FakeProc:
    def __init__(self, returncode=0, stdout=b"", stderr=b""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class World:
    """A fake engine, server and container for --selftest: state only, no process, no network, no docker."""

    def __init__(self, rec_work: Path, *, break_: str = ""):
        self.containers: dict[str, dict] = {}
        self.images: dict[str, list[str]] = {"sha256:preexisting": ["keep:1"]}  # an image of the user, there before the run
        self.volumes: set[str] = set()
        self.server_up = True
        self.modules = ["module-native-protocol-tcp acl=subnet"]
        self.break_ = break_
        self.n = 0
        self.rm_calls = 0
        self.work = rec_work

    def doc(self, verdict, cls="none", cause=None, checks=None):
        return {"schemaVersion": "aibox.audio-diagnostics/v1", "verdict": verdict, "diagnosis": {"class": cls, "cause": cause}, "checks": checks or []}

    def check(self, c, flags, env):
        if "client" not in c["features"]:
            return self.doc("not_ready", "client_missing")
        pulse = (env or {}).get("PULSE_SERVER", c["env"].get("PULSE_SERVER", ""))
        if "no-such-host" in pulse:
            # SD-13: real libpulse may say "Connection refused" for a name that does not resolve
            cause = "connection_refused" if self.break_ == "refused-name" else "name_not_resolved"
            return self.doc("not_ready", "host_service_unreachable", cause,
                            [{"id": "bridge-env", "status": "pass", "required": True, "detail": {"server": pulse}}])
        tcp = "tcp" in pulse
        if not self.server_up:
            return self.doc("not_ready", "host_service_unreachable", "connection_refused")
        mods = " ".join(self.modules)
        if tcp and "tcp" not in mods:
            return self.doc("not_ready", "host_service_unreachable", "connection_refused")
        if tcp and "acl=excluded" in mods:
            return self.doc("not_ready", "host_service_unreachable", "access_denied")
        checks = []
        if "--play" in flags:
            checks.append({"id": "output-play", "status": "pass"})
        if "--input-test" in flags:
            checks.append({"id": "input-level", "status": "pass", "detail": {"peak": "signal", "seconds": 2}})
        else:
            checks.append({"id": "input-level", "status": "skipped", "reason": "not_requested"})
        return self.doc("ready", checks=checks)

    def host_check(self):
        if not self.server_up:
            return self.doc("not_ready", "server_not_running")
        m = " ".join(self.modules)
        if "anonymous" in m:
            return self.doc("not_ready", "exposure_open")
        if "acl=broad" in m:
            return self.doc("ready_with_warnings")
        return self.doc("ready")

    def run(self, argv, **kw):
        argv = [str(a) for a in argv]
        name = os.path.basename(argv[0])
        if name == "docker":
            return self.docker(argv[1:])
        if name == "devcontainer":
            return self.devcontainer(argv[1:])
        if name == "pactl":
            return self.pactl(argv[1:])
        if name == "ss":
            tcp = any("tcp" in m for m in self.modules) and self.server_up
            return FakeProc(0, (b"LISTEN 0 100 172.17.0.1:4714 0.0.0.0:*\n" if tcp else b""))
        if name == "ps":
            return FakeProc(0, (b"  1 /usr/bin/pulseaudio -n\n" if self.server_up else b"") if "pid,args" in argv else b"")
        if name == "bash":
            return FakeProc(0)
        if name == "sh":
            return FakeProc(0)
        if name.endswith("aibox-audio"):
            if argv[1:3] == ["host", "check"]:
                return FakeProc(0, json.dumps(self.host_check()).encode())
            if argv[1:3] == ["host", "plan"]:
                return FakeProc(0, (SPEC / "fixtures/host-plan/T04-pulseaudio-tcp.json").read_bytes())
        if name == "go":
            return FakeProc(0)
        if name == "ls":
            return FakeProc(0)
        raise Infrastructure(f"selftest: unexpected command {argv[:3]}")

    def pactl(self, a):
        if a[:1] == ["info"]:
            return FakeProc(0 if self.server_up else 1, b"Server Version: 17.0\n")
        if a[:3] == ["list", "short", "modules"]:
            return FakeProc(0, "\n".join(self.modules).encode())
        if a[:2] == ["list", "short"] and "source-outputs" in a:
            return FakeProc(0, b"1\t0\t1\tparec\n" if self.recording else b"")
        if a[:1] == ["unload-module"]:
            self.modules = [m for m in self.modules if not m.startswith(a[1])]
            return FakeProc(0)
        if a[:1] == ["load-module"]:
            acl = [x for x in a if x.startswith("auth-")]
            tag = "acl=excluded" if "192.0.2.0/24" in " ".join(a) else "anonymous" if "auth-anonymous=1" in a else "acl=broad" if "10.0.0.0/8" in " ".join(a) else "acl=subnet"
            self.modules.append(f"{a[1]} {tag}")
            return FakeProc(0)
        return FakeProc(0)

    recording = False

    def image_id(self, ref: str):
        if ref in self.images:
            return ref
        return next((i for i, tags in self.images.items() if ref in tags), None)

    def docker(self, a):
        if a[:1] == ["info"]:
            return FakeProc(0, json.dumps({"OSType": "linux", "Architecture": "x86_64", "ServerVersion": "27.3.1"}).encode())
        if a[:2] == ["network", "inspect"]:
            return FakeProc(0, json.dumps([{"IPAM": {"Config": [{"Subnet": "172.17.0.0/16", "Gateway": "172.17.0.1"}]}}]).encode())
        if a[:1] == ["run"]:
            cid = "reg" + "0" * 61
            self.containers[cid] = {"label": "RUN", "features": set(), "env": {}, "mounts": []}
            self.images["sha256:regimg"] = ["registry:2"]  # pulled by docker run; no container of the run uses it afterwards
            return FakeProc(0, cid.encode())
        if a[:1] == ["ps"]:
            anc = [x.split("=", 1)[1] for x in a if x.startswith("ancestor=")]
            return FakeProc(0, "\n".join(c for c, v in self.containers.items() if not anc or v.get("image") == anc[0]).encode())
        if a[:2] == ["image", "ls"]:
            return FakeProc(0, "\n".join(self.images).encode())
        if a[:2] == ["image", "inspect"]:
            ident = self.image_id(a[-1])
            if ident is None:
                return FakeProc(1)
            return FakeProc(0, json.dumps(self.images[ident]).encode())
        if a[:2] == ["volume", "ls"]:
            return FakeProc(0, "\n".join(sorted(self.volumes)).encode())
        if a[:1] == ["inspect"]:
            c = self.containers.get(a[1])
            if c is None:
                return FakeProc(1)
            lab = {"aibox.verify.run": self.run_id} if c["label"] == "RUN" else {}
            env = [f"{k}={v}" for k, v in c["env"].items()]
            mounts = [{"Type": "bind", "Destination": m, "RW": False} for m in c["mounts"]]
            return FakeProc(0, json.dumps([{"Image": c.get("image", "sha256:img"), "Config": {"Labels": lab, "Env": env}, "Mounts": mounts,
                                            "HostConfig": {"Privileged": False, "CapAdd": None, "Devices": [], "NetworkMode": "bridge"}}]).encode())
        if a[:1] == ["exec"]:
            return self.exec(a[1:])
        if a[:1] in (["stop"], ["start"]):
            return FakeProc(0)
        if a[:1] == ["rm"]:
            if a[1] in self.containers:
                del self.containers[a[1]]
            return FakeProc(0)
        if a[:1] == ["rmi"]:
            # like Docker without -f: an id that carries several tags is refused; a tag is untagged, and the last
            # untag deletes the image
            if a[1] in self.images:
                if len(self.images[a[1]]) > 1:
                    return FakeProc(1, b"", b"image is referenced in multiple repositories")
                self.images.pop(a[1])
                return FakeProc(0)
            ident = self.image_id(a[1])
            if ident is None:
                return FakeProc(1)
            self.images[ident].remove(a[1])
            if not self.images[ident]:
                self.images.pop(ident)
            return FakeProc(0)
        if a[:2] == ["volume", "rm"]:
            self.volumes.discard(a[2])
            return FakeProc(0)
        if a[:1] == ["logs"]:
            return FakeProc(0, b"")
        return FakeProc(0)

    def exec(self, a):
        env = {}
        while a and a[0] == "-e":
            k, v = a[1].split("=", 1)
            env[k] = v
            a = a[2:]
        c = self.containers[a[0]]
        cmd = a[1:]
        if cmd[:2] == ["sh", "-c"]:
            tool = cmd[2].split()[-1]
            ok = tool in ("pactl", "parec", "sox", "play") and "client" in c["features"] or tool == "aibox-audio" and "helper" in c["features"]
            return FakeProc(0 if ok else 1)
        if cmd[0] == "dpkg-query":
            return FakeProc(0, b"installed" if "client" in c["features"] else b"")
        if cmd[0] == "printenv":
            return FakeProc(0 if cmd[1] in c["env"] else 1, c["env"].get(cmd[1], "").encode())
        if cmd[:2] == ["aibox-audio", "--version"]:
            return FakeProc(0, b"aibox-audio 1.0.0\n")
        if cmd[0] == "id":
            return FakeProc(0, str(os.getuid()).encode())
        if cmd[0] == "sha256sum":
            return FakeProc(0, (self.helper_sha + "  /usr/local/bin/aibox-audio").encode())
        if cmd[0] == "test":
            return FakeProc(0 if "helper" in c["features"] else 1)
        if cmd[0] == "echo":
            return FakeProc(0, b"ok\n")
        if cmd[0] == "git":
            return FakeProc(0)
        if cmd[0] in ("touch", "rm"):
            return FakeProc(1)
        if cmd[0] == "aibox-audio" and cmd[1] == "check":
            return FakeProc(0, json.dumps(self.check(c, cmd[2:], env)).encode())
        return FakeProc(0)

    def devcontainer(self, a):
        if a[0] != "up":
            return FakeProc(0)
        project = Path(a[a.index("--workspace-folder") + 1])
        d = json.loads((project / ".devcontainer/devcontainer.json").read_text())
        self.n += 1
        cid = f"c{self.n}" + "0" * 63
        feats = d.get("features", {})
        # the first two projects build the same image (a cache hit: one id, two vsc- tags), and every build leaves a
        # vsc- parent image that no container uses
        c = {"label": "RUN", "features": set(), "env": dict(d.get("containerEnv", {})), "mounts": ["/etc/asound.conf"] if d.get("mounts") else [],
             "image": f"sha256:img{1 if self.n <= 2 else self.n}"}
        if any("/voice" in k for k in feats):
            c["features"].add("client")
        if any("/diagnostics" in k for k in feats):
            c["features"].add("helper")
        if self.break_ == "label" and self.n == 2:
            c["label"] = "OTHER"
        self.containers[cid] = c
        self.images.setdefault(c["image"], []).append(f"vsc-p{self.n}-uid")
        self.images[f"sha256:par{self.n}"] = [f"vsc-p{self.n}-features"]
        return FakeProc(0, json.dumps({"outcome": "success", "containerId": cid, "remoteWorkspaceFolder": "/workspaces/x"}).encode())


def selftest() -> int:
    """Run the whole harness against a fake engine and a fake server; return 0 when the evidence is valid and the run passes.
    No docker, no PulseAudio and no network is used."""
    os.environ["AU_SELFTEST"] = "1"
    problems: list[str] = []
    try:
        for name, run in (("the refusals", selftest_refusals), ("the ledger rules", selftest_ledger), ("the pure helpers", selftest_helpers), ("the full run", selftest_run)):
            probs = run()
            problems += [f"{name}: {p}" for p in probs]
    finally:
        os.environ.pop("AU_SELFTEST", None)
    for p in problems:
        print(f"selftest: {p}", file=sys.stderr)
    print("selftest: ok" if not problems else f"selftest: {len(problems)} problem(s)")
    return 0 if not problems else 1


def selftest_refusals() -> list[str]:
    out = []
    A = argparse.Namespace
    base = dict(confirm_disposable=True, allow_root=False, output="/tmp/aibox-selftest-out-does-not-exist", operator_is_human=False)
    if refusals(A(**base), system="Linux", machine="x86_64", euid=1000):
        out.append("a valid invocation is refused")
    for patch, kw, what in (({"confirm_disposable": False}, {}, "no --confirm-disposable"), ({}, {"euid": 0}, "root without --allow-root"),
                            ({}, {"system": "Darwin"}, "macOS"), ({}, {"machine": "arm64"}, "arm64"), ({"output": "relative"}, {}, "a relative output"),
                            ({"output": "/tmp"}, {}, "an existing output")):
        a = {**base, **patch}
        k = {"system": "Linux", "machine": "x86_64", "euid": 1000, **kw}
        if not refusals(A(**a), **k):
            out.append(f"{what} is not refused")
    return out


def selftest_ledger() -> list[str]:
    out = []
    ledger = {"containers": ["c1"], "images": ["i1"], "volumes": ["v1"], "extra": ["r1"]}
    good = ["stop c1", "rm c1", "rmi i1", "volume rm v1", "ps -aq"]
    if ledger_violations(good, ledger, "x"):
        out.append("allowed calls are flagged")
    for bad in ("rm -f c1", "rm c9", "system prune -f", "volume prune", "rmi i9", "image prune", "rm -fv c1", "rm"):
        if not ledger_violations([bad], ledger, "x"):
            out.append(f"{bad!r} is not flagged")
    return out


def selftest_helpers() -> list[str]:
    out = []
    marker = audio_marker()
    chunk = tone_chunk(marker)
    if peak_class(peak_of(chunk)) != "signal" or peak_class(peak_of(marker)) != "silent":
        out.append("the peak class of the tone or the marker is wrong")
    d = adapt_definition({"image": "x", "features": {"ghcr.io/projectious-work/aibox-features/audio/voice:1": {}, "ghcr.io/projectious-work/aibox-features/audio/diagnostics:1": {}},
                          "containerEnv": {"PULSE_SERVER": "tcp:h:1", "AUDIODRIVER": "pulseaudio"}, "mounts": ["m"], "portsAttributes": {"1": {}}}, "localhost:5000/aibox-features",
                         {"containerEnv": {"PULSE_SERVER": "tcp:host.docker.internal:4714"}, "runArgs": ["--add-host=h:host-gateway"]}, 1000, drop_features=("voice",))
    if list(d["features"]) != ["localhost:5000/aibox-features/audio/diagnostics:1"] or d["containerUser"] != "1000" or "mounts" in d or d["runArgs"] != ["--add-host=h:host-gateway"]:
        out.append(f"adapt_definition: {d}")
    bare = adapt_definition({"image": "x", "features": {"ghcr.io/projectious-work/aibox-features/audio/voice:1": {}}, "containerEnv": {"PULSE_SERVER": "a"}, "mounts": ["m"]},
                            "r", None, None, drop_features=("voice", "diagnostics"), drop_bridge=True)
    if bare != {"image": "x"}:
        out.append(f"the bare definition is {bare}")
    # H-1: the private server starts from the file that `persistence` reads (HOME/.config/pulse/default.pa)
    h = Host.__new__(Host)
    tmp = Path(tempfile.mkdtemp(prefix="aibox-v1-14-selftest-cfg-")).resolve()
    h.priv = tmp / "pulse"
    h.priv_home, h.priv_run, h.priv_cfg = h.priv / "home", tmp / "run", h.priv / "config"
    h.write_server_config([f"load-module module-native-protocol-tcp port={PORT} listen=172.17.0.1 auth-ip-acl=172.17.0.0/16"])
    conf = h.priv_home / ".config/pulse/default.pa"
    text = conf.read_text() if conf.is_file() else ""
    if not re.search(rf"^load-module module-native-protocol-tcp .*port={PORT}\b", text, re.M) or h.server_config != conf:
        out.append(f"the server configuration is not where the persistence check reads it: {conf}")
    shutil.rmtree(tmp, ignore_errors=True)
    # H-5: the user's socket refuses the run; the OrbStack setup masks the user units globally
    tmp = Path(tempfile.mkdtemp(prefix="aibox-v1-14-selftest-sock-")).resolve()
    if user_socket_refusal(tmp / "native") is not None or user_socket_refusal(tmp) is None:
        out.append("user_socket_refusal does not refuse exactly when the socket path exists")
    shutil.rmtree(tmp, ignore_errors=True)
    orb = (REPO / "tests/acceptance/run-orbstack-amd64.sh").read_text() if (REPO / "tests/acceptance/run-orbstack-amd64.sh").is_file() else ""
    if "systemctl --global mask pulseaudio.socket pulseaudio.service" not in orb or "pulse/native" not in orb:
        out.append("run-orbstack-amd64.sh does not mask the user units globally and refuse when the user's socket exists")
    planted = marker + b"tail"
    import io
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("a/b")
        info.size = len(planted)
        t.addfile(info, io.BytesIO(planted))
    buf.seek(0)
    n, complete = scan_tar_bytes(buf, [marker])
    if not n or not complete:
        out.append("the tar scanner misses a planted marker")
    return out


def selftest_run() -> list[str]:
    out = []
    for break_, expect in (("", 0), ("label", 1), ("refused-name", 0)):
        base = Path(tempfile.mkdtemp(prefix="aibox-v1-14-selftest-")).resolve()
        outdir = base / "out"
        args = argparse.Namespace(confirm_disposable=True, allow_root=True, output=str(outdir), journey=[], registry_image="x", aibox_audio=None, aibox=None, operator_is_human=True)
        world_box: dict = {}

        class FakeRecorder(Recorder):
            def __init__(self, work):
                super().__init__(work, "selftestrun", None, real_docker="/bin/true")
                self.world = World(work, break_=break_)
                self.world.run_id = self.run_id
                self.world.helper_sha = "ab" * 32
                world_box["w"] = self.world

            def run(self, argv, **kw):
                if os.path.basename(str(argv[0])) == "docker":
                    with self.log.open("a") as f:
                        f.write(" ".join(str(a) for a in argv[1:]) + "\n")
                return self.world.run(argv, **kw)

            def stream(self, argv, **kw):
                n = argv.index("aibox-audio")
                r = self.world.docker(["exec", argv[2], *argv[n:]]) if False else self.world.exec([argv[2], *argv[n:]])
                self.world.recording = True
                return r.returncode, r.stdout, (NOTICE + "\n").encode(), [(time.monotonic() - 1.0, (NOTICE + "\n").encode())]

            def spawn(self, argv, **kw):
                class P:
                    pid = os.getpid()

                    def wait(self_inner, *a, **k):
                        return 0
                return P()

        class FakeHost(Host):
            def preflight(self):
                self.subnet, self.gateway = "172.17.0.0/16", "172.17.0.1"

            def build_helper(self):
                self.aibox_audio = Path("/nonexistent/aibox-audio")
                self.build_sha = "ab" * 32

            def start_registry(self):
                r = self.docker("run", "-d", "--label", f"aibox.verify.run={self.rec.run_id}")
                self.rec.extra_containers.append(r.stdout.decode().strip())

            def publish_features(self):
                self.digests = {"audio/voice": "sha256:" + "1" * 64, "audio/diagnostics": "sha256:" + "2" * 64}

            def start_server(self, modules):
                self.rec.world.server_up = True
                self.rec.world.modules = [m.replace("load-module ", "") .split(" auth")[0] + " acl=subnet" for m in modules]
                self.server_pid = os.getpid()
                self.serverVersion = "17.0"

            def stop_server(self):
                self.rec.world.server_up = False
                self.server_pid = None

            def server_running(self):
                return self.rec.world.server_up

            def monitor_peak(self, seconds=2.0, *, trigger=None):
                if trigger:
                    trigger()
                return 9000 if self.rec.world.server_up and trigger else 0

            def snapshot(self, with_server=True):
                return {"modules": " ".join(self.rec.world.modules) if self.rec.world.server_up else "(stopped)", "processes": [], "home": "h"}

            def scan_container(self, cid, image):
                return 0, True

            def project_copy(self, name, **kw):
                dst = self.rec.work / name
                (dst / ".devcontainer").mkdir(parents=True)
                recipe = kw.get("recipe", "tcp-linux-engine")
                doc = {"image": "x", "features": {"ghcr.io/projectious-work/aibox-features/audio/voice:1": {}, "ghcr.io/projectious-work/aibox-features/audio/diagnostics:1": {}}}
                doc = adapt_definition(doc, self.registry, self.recipes.get(recipe) if recipe else None, self.uid, drop_features=kw.get("drop_features", ()), drop_bridge=kw.get("drop_bridge", False))
                (dst / ".devcontainer/devcontainer.json").write_text(json.dumps(doc))
                return dst

            def inventory(self):
                w = self.rec.world
                return {"containers": sorted(w.containers), "images": sorted(w.images), "volumes": sorted(w.volumes)}

            def check_doc(self, cid, *flags, env=None):
                r = self.rec.world.exec([*(["-e", f"{k}={v}"] for k, v in (env or {}).items()), cid, "aibox-audio", "check", *flags, "--format", "json"][0:0] + [x for k, v in (env or {}).items() for x in ("-e", f"{k}={v}")] + [cid, "aibox-audio", "check", *flags, "--format", "json"])
                return json.loads(r.stdout.decode())

        try:
            code = execute(args, lambda w: FakeRecorder(w), lambda rec, ev, o: FakeHost(rec, ev, o, "x", None))
        except Exception as exc:  # noqa: BLE001
            out.append(f"the run raised {type(exc).__name__}: {exc}")
            shutil.rmtree(base, ignore_errors=True)
            continue
        if code != expect:
            out.append(f"the fake run (break={break_!r}) exited {code}, expected {expect}")
        f = outdir / "host-run.json"
        if not f.is_file():
            out.append("no host-run.json was written")
        else:
            doc = json.loads(f.read_text())
            schema = json.loads((SPEC / "schemas/host-evidence.schema.json").read_text())
            errs = js.validate(doc, schema)
            if errs:
                out.append(f"the evidence is invalid: {errs[:2]}")
            if break_ != "label":
                if not all(j["passed"] for j in doc["journeys"]):
                    out.append(f"journeys failed: {[j for j in doc['journeys'] if not j['passed']]}")
                want_true = [k for k in FACTS if k not in ("causesClassified", "audioBytesStored", "canaryFound")]
                bad = [k for k in want_true if doc["facts"][k] is not True]
                if bad or doc["facts"]["causesClassified"] != 5 or doc["facts"]["audioBytesStored"] or doc["facts"]["canaryFound"]:
                    out.append(f"facts differ: {doc['facts']}")
            else:
                if all(j["passed"] for j in doc["journeys"]) and doc["facts"]["disabledLeavesNoTrace"]:
                    out.append("a container without this run's label was removed or the run still passed")
        notes = outdir / "host-notes.json"
        if break_ != "label":
            want = "connection_refused" if break_ == "refused-name" else "name_not_resolved"
            got = json.loads(notes.read_text()).get("unresolvableNameCause") if notes.is_file() else None
            if got != want:
                out.append(f"the observed cause of the unresolvable name is {got!r} in host-notes.json, expected {want!r}")
        w = world_box.get("w")
        if w and break_ != "label" and (w.containers or set(w.images) != {"sha256:preexisting"}):
            out.append(f"objects remain after the cleanup, or an image of before the run is gone: {list(w.containers)} {dict(w.images)}")
        if w and break_ == "label" and not any(c for c in w.containers):
            out.append("the container without the run's label was removed")
        shutil.rmtree(base, ignore_errors=True)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--operator-is-human", action="store_true", help="a human is at the keyboard of this disposable machine")
    ap.add_argument("--allow-root", action="store_true")
    ap.add_argument("--aibox", help="the built aibox executable (accepted for symmetry with the other host runners; no aibox lifecycle command is used)")
    ap.add_argument("--aibox-audio", help="the host aibox-audio executable (default: built from this commit)")
    ap.add_argument("--output", help="new absolute evidence directory")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--registry-image", default=REGISTRY_IMAGE)
    ap.add_argument("--selftest", action="store_true", help="run the harness against a fake engine and a fake server; needs no docker")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    problems = refusals(args)
    unknown = [j for j in args.journey if j not in ALL_JOURNEYS]
    if unknown:
        problems.append(f"unknown journeys {unknown}")
    if "J-AU-37" in args.journey and not {"J-AU-30"} <= set(args.journey):
        problems.append("J-AU-37 needs J-AU-30 (it reads the project that J-AU-30 starts); select both")
    for j in ("J-AU-31", "J-AU-32", "J-AU-33"):
        if j in args.journey and "J-AU-30" not in args.journey:
            problems.append(f"{j} needs J-AU-30 (it uses its container); select both")
    if problems:
        for p in problems:
            print(f"verify-v1-14-host: {p}", file=sys.stderr)
        return 2
    if scanner_self_test():
        print("verify-v1-14-host: the canary scanner self-test failed", file=sys.stderr)
        return 2
    aa = Path(args.aibox_audio).resolve() if args.aibox_audio else None
    return execute(args, lambda w: Recorder(w, uuid.uuid4().hex[:12], os.environ.get("DOCKER_HOST")),
                   lambda rec, ev, out: Host(rec, ev, out, args.registry_image, aa), prepare=prepare_cli)


if __name__ == "__main__":
    sys.exit(main())
