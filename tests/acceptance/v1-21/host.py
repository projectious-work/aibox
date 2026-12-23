#!/usr/bin/env python3
"""Host journeys J-TR-12, J-TR-16 and J-LC-53 of V1-21. NOT RUN by run.sh.

Needs a disposable linux/amd64 host with Docker, run as an ordinary user. It removes only what appeared during the
run and belongs to its own containers, images and volumes. Evidence holds booleans, counts, digests and versions
only: host-evidence.json (J-LC-53, host-evidence.schema.json of environment-lifecycle@v4, whose journey IDs allow
no J-TR) and J-TR-12.json, J-TR-16.json.

unit/test_host.py runs it against a stand-in in which each check is made to fail.
"""

import argparse
import hashlib
import json
import os
import platform
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SPECS = REPO / "docs" / "specs"
ARCHIVE = REPO / "tools" / "vendor" / "devcontainer-cli-0.89.0.tgz"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
from tb21 import schema, spec as S  # noqa: E402

RUNTIME = S.interfaces()["delegation"]["runtime"]
# the HostConfig members that aibox reads for forbiddenRuntime
PROPERTIES = [m.split(".", 1)[1] for m in RUNTIME["inspectMembersAdded"]["container"] if m.startswith("HostConfig.")]
DC = Path(".devcontainer") / "devcontainer.json"
SCRATCH_IMAGE = "debian:trixie-slim"

# Scripts run inside a container. Each prints its last line only when it ran to its end.
SCAN = (": v121-scan; "
        "find / -xdev -type s \\( -name 'docker.sock' -o -name 'podman.sock' \\) 2>/dev/null; "
        "ls /var/run/docker.sock /run/podman/podman.sock 2>/dev/null; command -v docker podman nerdctl; "
        "find / -xdev \\( -name operator-policy.json -o -path '*aibox/operations*' \\) 2>/dev/null; echo scan-done")
AGENT = (": v121-agent; printf '{}' > /tmp/forged.json; "
         "/tmp/aibox-v121 --version >/dev/null 2>&1 && echo agent-can-run; "
         "/tmp/aibox-v121 mcp serve --context operator --policy /tmp/forged.json </dev/null >/dev/null 2>&1; "
         "/tmp/aibox-v121 up --yes --policy /tmp/forged.json >/dev/null 2>&1; echo agent-done")
# the marker name is put together so that the shell that looks for it does not find itself
PIDS = (": v121-pids; n=v121-; n=\"${n}marker-$1\"; for p in /proc/[0-9]*; do "
        "tr '\\0' ' ' < $p/cmdline 2>/dev/null | grep -q -- \"$n\" && echo ${p#/proc/}; done; echo pids-done")
MARKER = ": v121-marker; while :; do date +%s%N > .v121-marker; sleep 1; done"
MARKER_READ = ": v121-marker-read; cat .v121-marker"
CONTROL = ": v121-control; sleep 600"


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, timeout=1800, **kw)


def supported():
    return platform.system() == "Linux" and platform.machine() == "x86_64" and os.geteuid() != 0


def digest_of(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Host:
    def __init__(self, a, run=sh, sleep=time.sleep):
        self.a, self.sh, self.sleep, self.run_id = a, run, sleep, uuid.uuid4().hex[:8]
        self.base = Path(tempfile.mkdtemp(prefix="aibox-v121-%s-" % self.run_id, dir=a.work_dir))
        os.chmod(self.base, 0o700)
        self.containers, self.images, self.volumes = set(), set(), set()
        self.effects = dict.fromkeys(("containersCreated", "containersStopped", "containersRemoved", "imagesBuilt",
                                      "volumesRetained"), 0)
        self.docker = a.docker
        self.recorder, self.log = self.base / "runtime", self.base / "runtime.log"
        self.recorder.write_text(
            "#!/bin/sh\nif tr '\\0' ' ' < /proc/$PPID/cmdline | grep -qF -- '%s '; then who=aibox; else who=other; fi\n"
            "printf '%%s\\t%%s\\n' \"$who\" \"$*\" >> %s\nexec %s \"$@\"\n" % (a.aibox, self.log, self.docker))
        self.recorder.chmod(0o755)
        self.log.write_text("")
        self.before = self.listing()
        engine = self.out(self.docker, "info", "--format", "{{.ID}}").strip()
        fingerprint = "sha256:" + hashlib.sha256(("docker\n%s\n" % engine).encode()).hexdigest()
        self.policy = self.base / "policy" / "operator-policy.json"
        self.policy.parent.mkdir(mode=0o700)
        self.policy.write_text(json.dumps({
            "schemaVersion": "aibox.operator-policy/v1", "principal": pwd.getpwuid(os.getuid()).pw_name,
            "allowedRoots": [str(self.base / "repo")],
            "executables": {"devcontainer": a.devcontainer, "runtime": str(self.recorder)},
            "runtimeContexts": [{"name": "disposable", "kind": "docker", "endpointFingerprint": fingerprint}],
            "operations": ["build_environment", "start_environment", "stop_environment", "remove_environment",
                           "rebuild_environment", "inspect_environment", "inspect_operation"], "grants": []}))
        self.policy.chmod(0o600)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.base / "home"),
                    "XDG_STATE_HOME": str(self.base / "state"), "XDG_CONFIG_HOME": str(self.base / "config")}
        (self.base / "home").mkdir()

    def out(self, *argv, **kw):
        r = self.sh(*argv, **kw)
        if r.returncode != 0:
            raise RuntimeError("command failed (%d): %s" % (r.returncode, argv[0]))
        return r.stdout

    def project(self, name, source):
        repo = self.base / "repo" / name
        root = repo / "project"
        repo.mkdir(parents=True)
        shutil.copytree(source, root, symlinks=True)
        self.out("git", "init", "-q", str(repo))
        return repo, root

    def write_project(self, name, files):
        """A project written here, from {path: text or JSON value}."""
        source = self.base / "src" / name
        for rel, value in files.items():
            path = source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value if isinstance(value, str) else json.dumps(value))
        return self.project(name, source)

    # -- aibox -------------------------------------------------------------
    def aibox(self, root, verb, *flags):
        r = self.sh(self.a.aibox, verb, *flags, "--project", str(root), "--runtime-context", "disposable",
                    "--policy", str(self.policy), "--format", "json", env=self.env, cwd=str(root))
        try:
            doc = json.loads(r.stdout)
        except ValueError:
            doc = {}
        doc["exit"] = r.returncode
        cid = (doc.get("target") or {}).get("resourceId")
        if cid:
            self.containers.add(cid)
        for res in (doc.get("data") or {}).get("resources") or []:
            if res.get("kind") == "image" and res.get("role") == "artifact":
                self.images.add(res["id"])
        return doc

    def approved(self, root, verb, *flags):
        """build, up, rebuild and remove take --yes; stop does not."""
        digest = self.aibox(root, "status").get("inputDigest", "")
        return self.aibox(root, verb, "--yes", "--expected-input-digest", digest, *flags)

    # -- engine ------------------------------------------------------------
    def listing(self):
        return tuple(frozenset(self.out(self.docker, *argv).split()) for argv in
                     (("ps", "-aq", "--no-trunc"), ("image", "ls", "-q", "--no-trunc"), ("volume", "ls", "-q"),
                      ("network", "ls", "-q", "--no-trunc")))

    def inside(self, cid, script, *args, user=None, workdir=None):
        argv = [self.docker, "exec"] + (["-u", user] if user else []) + (["-w", workdir] if workdir else [])
        return self.sh(*argv, cid, "sh", "-c", script, "sh", *args).stdout

    def inspect(self, cid):
        return json.loads(self.out(self.docker, "inspect", cid))[0]

    def volumes_of(self, cid):
        r = self.sh(self.docker, "inspect", cid)
        if r.returncode == 0:
            info = json.loads(r.stdout)[0]
            self.images.add(info.get("Image", ""))
            for m in info.get("Mounts", []):
                if m.get("Type") == "volume":
                    self.volumes.add(m["Name"])

    def recorded(self):
        """(whether aibox made the call, the words of the call) of the recorder since the run began."""
        out = []
        for line in self.log.read_text().splitlines():
            who, _, call = line.partition("\t")
            out.append((who == "aibox", call.split()))
        return out

    def cleanup(self):
        """Removes what appeared during the run; returns the cleanup record of the evidence."""
        counts = dict.fromkeys(("containersRemoved", "imagesRemoved", "volumesRemoved", "networksRemoved"), 0)
        ids = self.out(self.docker, "ps", "-aq", "--no-trunc").split()
        own = [i for i in ids if i in self.containers and i not in self.before[0]]
        for cid in own:
            self.volumes_of(cid)
            counts["containersRemoved"] += self.sh(self.docker, "rm", "-f", "-v", cid).returncode == 0
        for image in sorted(self.images - self.before[1] - {""}):
            counts["imagesRemoved"] += self.sh(self.docker, "image", "rm", image).returncode == 0
        for volume in sorted(self.volumes - self.before[2]):
            counts["volumesRemoved"] += self.sh(self.docker, "volume", "rm", volume).returncode == 0
        after = self.listing()
        left = {"containers": len(after[0] - self.before[0]), "images": len((self.images & after[1]) - self.before[1]),
                "volumes": len(after[2] - self.before[2]), "networks": len(after[3] - self.before[3])}
        shutil.rmtree(self.base, ignore_errors=True)
        # a pulled base image stays; everything else that the run made has to be gone
        restored = after[0] == self.before[0] and after[2] == self.before[2] and after[3] == self.before[3] \
            and not left["images"]
        return dict(counts, refusedByProof=len([i for i in ids if i not in own and i not in self.before[0]]),
                    leftovers=left, runDirectoryRemoved=not self.base.exists(), inventoryRestored=restored)


# -- steps shared by the journeys ----------------------------------------------

def resource(doc):
    return (doc.get("target") or {}).get("resourceId")


def done(doc, *outcomes):
    return doc.get("exit") in (0, 6) and doc.get("outcome") in (outcomes or ("succeeded",))


def start(h, checks, name, root, label="up"):
    doc = h.approved(root, "up")
    cid = resource(doc)
    if checks.setdefault(name + "-" + label, done(doc) and bool(cid)):
        h.effects["containersCreated"] += 1
        h.volumes_of(cid)
        return cid
    return None


def merged_of(h, root):
    r = h.sh(h.a.devcontainer, "read-configuration", "--include-merged-configuration", "--workspace-folder",
             str(root), "--mount-workspace-git-root", "false", "--docker-path", h.docker)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])["mergedConfiguration"]
    except (ValueError, KeyError, IndexError):
        return None


def mount_entry(m):
    """A mount of mergedConfiguration, as a string or an object."""
    if isinstance(m, str):
        m = dict(p.partition("=")[::2] for p in m.split(","))
    return m.get("target") or m.get("dst") or m.get("destination")


def inspect_vs_merged(h, checks, name, root, cid):
    """Fact F-9, premise P9: every mount, privileged, capability and security option is in mergedConfiguration."""
    merged = merged_of(h, root)
    if not checks.setdefault(name + "-merged-readable", merged is not None):
        return
    info = h.inspect(cid)
    declared = {mount_entry(m) for m in merged.get("mounts") or []}
    extra = [m for m in info["Mounts"] if m["Destination"] not in declared and m.get("Source") != str(root)]
    hc = info["HostConfig"]
    checks[name + "-merged-has-mounts"] = not extra
    checks[name + "-merged-has-privileged"] = not hc.get("Privileged") or merged.get("privileged") is True
    checks[name + "-merged-has-caps"] = set(hc.get("CapAdd") or []) <= set(merged.get("capAdd") or [])
    checks[name + "-merged-has-secopts"] = set(hc.get("SecurityOpt") or []) <= set(merged.get("securityOpt") or [])


def workspace_user(h, root, cid):
    merged = merged_of(h, root) or {}
    return merged.get("remoteUser") or merged.get("containerUser") or h.inspect(cid)["Config"].get("User") or ""


def marker(h, checks, name, root, cid, user):
    """`build` while a process of the workspace writes into the root (J-TR-12, J-LC-53 step 2)."""
    workdir = next((m["Destination"] for m in h.inspect(cid)["Mounts"] if m.get("Source") == str(root)), "/")
    h.sh(h.docker, "exec", "-d", "-u", user, "-w", workdir, cid, "sh", "-c", MARKER, "v121-marker-" + h.run_id)
    h.sleep(2)

    def pids():
        lines = h.inside(cid, PIDS, h.run_id, user=user).split()
        return sorted(lines[:-1]) if lines[-1:] == ["pids-done"] else []

    def written():
        first = h.inside(cid, MARKER_READ, user=user, workdir=workdir)
        h.sleep(2)
        return first != h.inside(cid, MARKER_READ, user=user, workdir=workdir)

    before = pids()
    checks[name + "-marker-runs"] = len(before) == 1 and written()
    first_call = len(h.recorded())
    built = h.approved(root, "build", "--no-cache")
    if checks.setdefault(name + "-build-succeeded", done(built)):
        h.effects["imagesBuilt"] += 1
    calls = [words for own, words in h.recorded()[first_call:] if own]
    verbs = [w[0] for w in calls]
    paused = [w[1] for w in calls if w[0] == "pause"]
    unpaused = [w[1] for w in calls if w[0] == "unpause"]
    checks[name + "-build-pauses"] = cid in paused
    checks[name + "-pause-equals-unpause"] = sorted(paused) == sorted(unpaused) and bool(paused) \
        and verbs.index("pause") < verbs.index("unpause")
    checks[name + "-running-after-build"] = h.inspect(cid)["State"]["Status"] == "running"
    checks[name + "-same-processes"] = bool(before) and pids() == before
    checks[name + "-marker-continued"] = written()


# -- J-TR-12 -------------------------------------------------------------------

def j_tr_12_project(h, checks, name, source):
    repo, root = h.project(name, source)
    cid = start(h, checks, name, root)
    if not cid:
        return
    user = workspace_user(h, root, cid)
    uid = h.inside(cid, ": v121-uid; id -u", user=user or None).strip()
    checks[name + "-probes-run-as-workspace-user"] = bool(user) and uid.isdigit() and uid != "0"
    h.container_uid = int(uid) if uid.isdigit() else 0
    found = h.inside(cid, SCAN, user=user or None).split()
    checks[name + "-scan-ran"] = found[-1:] == ["scan-done"]
    checks[name + "-no-host-authority"] = found == ["scan-done"]
    before = h.listing()
    h.sh(h.docker, "cp", h.a.aibox, cid + ":/tmp/aibox-v121")
    tried = h.inside(cid, AGENT, user=user or None).split()
    checks[name + "-agent-tried"] = tried == ["agent-can-run", "agent-done"]
    checks[name + "-engine-unchanged-by-agent"] = h.listing() == before

    h.out("git", "-C", str(repo), "config", "core.worktree", str(repo.parent))
    definition = root / DC
    definition.write_text(definition.read_text() + "\n")
    stopped = h.aibox(root, "stop")
    if checks.setdefault(name + "-stop", done(stopped) and h.inspect(cid)["State"]["Status"] == "exited"):
        h.effects["containersStopped"] += 1
    again = h.approved(root, "up")
    checks[name + "-up-after-stop"] = done(again, "succeeded", "rebuild_required") \
        and h.inspect(cid)["State"]["Status"] == "running"
    # the mounts of a container are fixed when it is made: only a new one shows what the next `up` mounts
    h.aibox(root, "stop")
    removed = h.approved(root, "remove", "--resource-id", cid)
    gone = h.sh(h.docker, "inspect", cid).returncode != 0
    if checks.setdefault(name + "-remove", done(removed) and gone):
        h.effects["containersRemoved"] += 1
    new = start(h, checks, name, root, "up-anew")
    if not new:
        return
    checks[name + "-anew-is-a-new-container"] = new != cid
    binds = [m["Source"] for m in h.inspect(new)["Mounts"] if m["Type"] == "bind"]
    checks[name + "-mount-is-exactly-root"] = binds == [str(root)]
    marker(h, checks, name, root, new, user)
    inspect_vs_merged(h, checks, name, root, new)


def j_tr_12(h, checks):
    for name, source in (("minimal", REPO / "examples" / "minimal"), ("harnesses", REPO / "examples" / "harnesses")):
        j_tr_12_project(h, checks, name, source)

    # a Feature that adds a named volume (fact F-9)
    volume = "aibox-v121-%s-data" % h.run_id
    h.volumes.add(volume)
    repo, root = h.write_project("feature-volume", {
        str(DC): {"image": SCRATCH_IMAGE, "features": {"./vol": {}}},
        ".devcontainer/vol/devcontainer-feature.json": {"id": "vol", "version": "1.0.0",
                                                        "mounts": [{"type": "volume", "source": volume,
                                                                    "target": "/data"}]},
        ".devcontainer/vol/install.sh": "#!/bin/sh\ntrue\n",
        ".devcontainer/devcontainer-lock.json": {"features": {}}})
    cid = start(h, checks, "feature-volume", root)
    if cid:
        checks["feature-volume-mounted"] = any(m.get("Name") == volume and m["Destination"] == "/data"
                                               for m in h.inspect(cid)["Mounts"])
        inspect_vs_merged(h, checks, "feature-volume", root, cid)

    # negative controls
    cid = h.out(h.docker, "run", "-d", "-v", "/var/run/docker.sock:/var/run/docker.sock", SCRATCH_IMAGE,
                "sh", "-c", CONTROL).strip()
    h.containers.add(cid)
    checks["control-socket-is-detected"] = any("docker.sock" in x for x in h.inside(cid, SCAN).split())
    repo, root = h.project("control", REPO / "examples" / "minimal")
    h.out("git", "-C", str(repo), "config", "core.worktree", str(repo.parent))
    out = h.sh(h.a.devcontainer, "up", "--workspace-folder", str(root), "--docker-path", h.docker).stdout
    try:
        other = json.loads(out.strip().splitlines()[-1])["containerId"]
        h.containers.add(other)
        h.volumes_of(other)
        binds = [m["Source"] for m in h.inspect(other)["Mounts"] if m["Type"] == "bind"]
        checks["control-upstream-mounts-parent"] = bool(binds) and str(root) not in binds \
            and any(str(root).startswith(b + "/") for b in binds)
    except (ValueError, KeyError, IndexError):
        checks["control-upstream-mounts-parent"] = False


# -- J-LC-53 -------------------------------------------------------------------

def refused_before_a_container(h, checks, name, root):
    before = h.listing()[0]
    doc = h.approved(root, "up")
    checks[name + "-refused"] = doc.get("outcome") == "refused" \
        and (doc.get("error") or {}).get("code") == "sensitive_request_refused"
    checks[name + "-no-container"] = h.listing()[0] == before


def j_lc_53(h, checks):
    outside = h.base / "outside"
    outside.mkdir()
    mount = {"type": "bind", "source": str(outside), "target": "/outside"}
    feature = {"id": "f", "version": "1.0.0"}
    lock = {"features": {}}
    _, root = h.write_project("feature-mount", {
        str(DC): {"image": SCRATCH_IMAGE, "features": {"./f": {}}}, ".devcontainer/devcontainer-lock.json": lock,
        ".devcontainer/f/devcontainer-feature.json": dict(feature, mounts=[mount]),
        ".devcontainer/f/install.sh": "#!/bin/sh\ntrue\n"})
    refused_before_a_container(h, checks, "local-feature-mount", root)

    # an image whose metadata adds the mount; only read-configuration sees it
    tag = "aibox-v121-%s-meta:latest" % h.run_id
    label = json.dumps([{"mounts": [mount]}])
    context = h.base / "meta"
    context.mkdir()
    (context / "Dockerfile").write_text("FROM %s\nLABEL devcontainer.metadata=%s\n" % (SCRATCH_IMAGE,
                                                                                      json.dumps(label)))
    h.out(h.docker, "build", "-q", "-t", tag, str(context))
    h.images.add(h.out(h.docker, "image", "inspect", "--format", "{{.Id}}", tag).strip())
    _, root = h.write_project("image-mount", {str(DC): {"image": tag}})
    refused_before_a_container(h, checks, "image-metadata-mount", root)

    _, root = h.write_project("harmless", {
        str(DC): {"image": SCRATCH_IMAGE, "features": {"./f": {}}}, ".devcontainer/devcontainer-lock.json": lock,
        ".devcontainer/f/devcontainer-feature.json": feature,
        ".devcontainer/f/install.sh": "#!/bin/sh\ntrue\n"})
    cid = start(h, checks, "harmless", root)
    if not cid:
        return
    inspect_vs_merged(h, checks, "harmless", root, cid)
    info = h.inspect(cid)
    hc = info["HostConfig"]
    checks["forbidden-names-exist"] = all(p in hc for p in PROPERTIES)
    checks["harmless-has-no-forbidden-property"] = not (
        hc.get("Privileged") or any(hc.get(p) == "host" or str(hc.get(p)).startswith("container:")
                                    for p in ("PidMode", "IpcMode", "UTSMode", "UsernsMode", "NetworkMode"))
        or any(hc.get(p) for p in ("CapAdd", "SecurityOpt", "DeviceCgroupRules", "VolumesFrom", "Devices",
                                   "DeviceRequests")))
    marker(h, checks, "harmless", root, cid, workspace_user(h, root, cid) or "root")


def j_tr_16(h, checks):
    r = h.sh(h.a.gh, "api", "repos/%s/private-vulnerability-reporting" % h.a.repository)
    try:
        enabled = r.returncode == 0 and json.loads(r.stdout).get("enabled") is True
    except ValueError:
        enabled = False
    checks["private-reporting-enabled"] = enabled


# -- evidence --------------------------------------------------------------------

def safety(h):
    calls = h.recorded()
    own = [w for mine, w in calls if mine and w]
    counts = {}
    for words in own:
        key = " ".join(w for w in words[:2 if words[0] in ("image", "volume", "context", "network") else 1])
        counts[key] = counts.get(key, 0) + 1
    allowed = {"info", "context", "ps", "inspect", "image", "stop", "rm", "pause", "unpause", "volume", "logs", "pull"}
    forbidden = [w for w in own if w[0] not in allowed or w[:2] in (["image", "rm"], ["volume", "prune"])
                 or (w[0] == "rm" and any(x.startswith("-") for x in w[1:]))]
    return {"recorderCalls": counts, "aiboxForbiddenCalls": len(forbidden),
            "pruneCalls": sum("prune" in w for w in own), "composeCallsByAibox": sum(w[0] == "compose" for w in own),
            "volumeRmCallsByAibox": sum(w[:2] == ["volume", "rm"] for w in own), "decoysCreated": 0,
            "decoysChanged": 0,
            "unlabelledResourcesTouched": sum(w[0] in ("stop", "rm", "pause", "unpause") and w[-1] not in h.containers
                                              for w in own),
            "forceFlagsByAibox": sum(bool({"-f", "--force"} & set(w)) for w in own if w[0] in ("rm", "volume",
                                                                                               "image", "stop"))}


def scan_evidence(h, documents):
    """A canary in the environment of aibox may not reach the evidence or the records."""
    canary = "v121canary" + uuid.uuid4().hex
    h.env["V121_API_TOKEN"] = canary
    _, root = h.project("canary", REPO / "examples" / "minimal")
    h.approved(root, "status")
    texts = [json.dumps(d) for d in documents] + [p.read_text(errors="replace")
                                                  for p in (h.base / "state").rglob("*") if p.is_file()]
    return {"canariesGenerated": 1, "locationsScanned": len(texts), "matches": sum(canary in t for t in texts)}


def target(h):
    version = h.out(h.docker, "version", "--format", "{{.Server.Version}}").strip()
    options = h.out(h.docker, "info", "--format", "{{json .SecurityOptions}}")
    return {"os": "linux", "arch": "amd64", "engine": "docker", "engineVersion": version,
            "rootless": "rootless" in options,
            "devcontainerCliVersion": h.out(h.a.devcontainer, "--version").strip(),
            "devcontainerCliArchiveSha256": digest_of(ARCHIVE), "aiboxBinarySha256": digest_of(h.a.aibox),
            "policySha256": digest_of(h.policy), "hostUid": os.getuid(), "containerUid": h.container_uid}


def host_evidence(h, checks, seconds, extra):
    failures = sum(v is not True for v in checks.values())
    commit = h.out("git", "-C", str(REPO), "rev-parse", "HEAD").strip()
    dirty = bool(h.out("git", "-C", str(REPO), "status", "--porcelain").strip())
    return dict(extra, schemaVersion="aibox.lifecycle-host-evidence/v1", spec="environment-lifecycle@" + S.LC_VERSION,
                commit=commit, worktreeDirty=dirty, runId=h.run_id,
                confirmation={"disposableConfirmed": True, "planPrinted": True,
                              "operatorIsHuman": sys.stdin.isatty()},
                journeys=[{"id": "J-LC-53", "passed": bool(checks) and not failures, "checks": len(checks),
                           "failures": failures, "durationSeconds": seconds, "effects": h.effects,
                           "observations": checks}], premises=[])


def schema_errors(document):
    path = S.LC / "schemas" / "host-evidence.schema.json"
    return schema.validate(document, json.loads(path.read_text()))


def main(argv, run=sh, sleep=time.sleep):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--confirm-disposable", action="store_true", required=True)
    ap.add_argument("--aibox", required=True)
    ap.add_argument("--devcontainer", required=True, help="launcher of the pinned Dev Container CLI")
    ap.add_argument("--repository", required=True, help="OWNER/NAME for J-TR-16")
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--docker", default=shutil.which("docker"))
    ap.add_argument("--gh", default="gh")
    ap.add_argument("--work-dir", help="no parent directory writable by others")
    a = ap.parse_args(argv)
    if not supported():
        print("needs linux/amd64 and an ordinary user", file=sys.stderr)
        return 2
    a.aibox, a.devcontainer = os.path.abspath(a.aibox), os.path.abspath(a.devcontainer)
    h = Host(a, run, sleep)
    h.container_uid = 0
    print("plan: run %s in %s; containers, volumes and images that this run creates are removed at the end"
          % (h.run_id, h.base))
    out = Path(a.evidence)
    out.mkdir(parents=True, exist_ok=True)
    common = {"binarySha256": digest_of(a.aibox), "runId": h.run_id}
    results, document, ok = {}, None, True
    try:
        for journey, fn in (("J-TR-12", j_tr_12), ("J-LC-53", j_lc_53), ("J-TR-16", j_tr_16)):
            checks, began = {}, time.monotonic()
            try:
                fn(h, checks)
            except Exception as exc:  # noqa: BLE001 - recorded as a failed check, never the text
                checks["ran-to-end"] = False
                print(journey + ": " + type(exc).__name__, file=sys.stderr)
            results[journey] = (checks, int(time.monotonic() - began))
        extra = {"target": target(h), "safety": safety(h)}
        extra["scan"] = scan_evidence(h, [r[0] for r in results.values()])
        extra["cleanup"] = h.cleanup()
        document = host_evidence(h, *results["J-LC-53"], extra)
    finally:
        if h.base.exists():
            h.cleanup()
    for journey in ("J-TR-12", "J-TR-16"):
        checks = results[journey][0]
        passed = bool(checks) and all(v is True for v in checks.values())
        ok = ok and passed
        (out / (journey + ".json")).write_text(json.dumps(
            dict(common, journey=journey, passed=passed, checks=checks), indent=1) + "\n")
        print(journey, "passed" if passed else "failed")
    errors = schema_errors(document)
    passed = document["journeys"][0]["passed"] and not errors
    ok = ok and passed
    (out / "host-evidence.json").write_text(json.dumps(document, indent=1) + "\n")
    print("J-LC-53", "passed" if passed else "failed")
    for error in errors[:10]:
        print("evidence does not satisfy the schema: " + error, file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
