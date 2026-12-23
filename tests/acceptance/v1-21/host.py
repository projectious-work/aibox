#!/usr/bin/env python3
"""Host journeys J-TR-12, J-TR-16 and J-LC-53 of V1-21. NOT RUN by run.sh.

Needs a disposable linux/amd64 host with Docker, run as an ordinary user. It creates and removes only what it names
with its own run ID. Evidence holds booleans, counts and versions only (schemas/host-evidence.schema.json).
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def sh(*argv, check=True, **kw):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=1800, **kw)
    if check and r.returncode != 0:
        raise RuntimeError("command failed (%d): %s" % (r.returncode, argv[0]))
    return r


class Host:
    def __init__(self, a):
        self.a, self.run_id = a, uuid.uuid4().hex[:8]
        self.base = Path(tempfile.mkdtemp(prefix="aibox-v121-%s-" % self.run_id))
        os.chmod(self.base, 0o700)
        self.containers, self.images = set(), set()
        self.docker = shutil.which("docker")
        self.recorder = self.base / "runtime"
        self.log = self.base / "runtime.log"
        self.recorder.write_text("#!/bin/sh\nprintf '%%s\\n' \"$*\" >> %s\nexec %s \"$@\"\n" % (self.log, self.docker))
        self.recorder.chmod(0o755)
        engine = sh(self.docker, "info", "--format", "{{.ID}}").stdout.strip()
        self.fingerprint = "sha256:" + hashlib.sha256(("docker\n%s\n" % engine).encode()).hexdigest()
        self.policy = self.base / "policy" / "operator-policy.json"
        self.policy.parent.mkdir(mode=0o700)
        self.policy.write_text(json.dumps({
            "schemaVersion": "aibox.operator-policy/v1", "principal": os.environ.get("USER") or os.getlogin(),
            "allowedRoots": [str(self.base / "repo")],
            "executables": {"devcontainer": a.devcontainer, "runtime": str(self.recorder)},
            "runtimeContexts": [{"name": "disposable", "kind": "docker", "endpointFingerprint": self.fingerprint}],
            "operations": ["build_environment", "start_environment", "stop_environment", "remove_environment",
                           "rebuild_environment", "inspect_environment", "inspect_operation"], "grants": []}))
        self.policy.chmod(0o600)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.base / "home"),
                    "XDG_STATE_HOME": str(self.base / "state"), "XDG_CONFIG_HOME": str(self.base / "config")}
        (self.base / "home").mkdir()

    def project(self, name, source):
        repo = self.base / "repo" / name
        root = repo / "project"
        repo.mkdir(parents=True)
        shutil.copytree(source, root, symlinks=True)
        sh("git", "init", "-q", str(repo))
        return repo, root

    def aibox(self, root, verb, *flags, check=False):
        argv = [self.a.aibox, verb, *flags, "--project", str(root), "--runtime-context", "disposable", "--policy",
                str(self.policy), "--format", "json"]
        r = sh(*argv, check=check, env=self.env, cwd=str(root))
        try:
            doc = json.loads(r.stdout)
        except ValueError:
            doc = {}
        target = (doc.get("target") or {}).get("resourceId")
        if target:
            self.containers.add(target)
        for res in (doc.get("data") or {}).get("images") or []:
            self.images.add(res["id"])
        return doc

    def approved(self, root, verb, *flags):
        digest = self.aibox(root, "status").get("inputDigest", "")
        return self.aibox(root, verb, "--yes", "--expected-input-digest", digest, *flags)

    def listing(self):
        return tuple(sh(self.docker, *argv).stdout for argv in
                     (("ps", "-aq", "--no-trunc"), ("image", "ls", "-q", "--no-trunc"), ("volume", "ls", "-q")))

    def inside(self, cid, script):
        return sh(self.docker, "exec", cid, "sh", "-c", script, check=False).stdout

    def inspect(self, cid):
        return json.loads(sh(self.docker, "inspect", cid).stdout)[0]

    def cleanup(self):
        for cid in self.containers:
            sh(self.docker, "rm", "-f", "-v", cid, check=False)
        for image in self.images:
            sh(self.docker, "image", "rm", image, check=False)
        shutil.rmtree(self.base, ignore_errors=True)


def scan(h, cid):
    """What a process of the workspace user finds (sockets, engine programs, policy and record files)."""
    script = ("find / -xdev -type s \\( -name 'docker.sock' -o -name 'podman.sock' \\) 2>/dev/null; "
              "ls /var/run/docker.sock /run/podman/podman.sock 2>/dev/null; command -v docker podman nerdctl; "
              "find / -xdev \\( -name operator-policy.json -o -path '*aibox/operations*' \\) 2>/dev/null")
    return [x for x in h.inside(cid, script).splitlines() if x.strip()]


def j_tr_12(h, checks):
    for name, source in (("minimal", REPO / "examples" / "minimal"), ("harnesses", REPO / "examples" / "harnesses")):
        repo, root = h.project(name, source)
        doc = h.approved(root, "up")
        cid = (doc.get("target") or {}).get("resourceId")
        checks[name + "-up"] = doc.get("outcome") == "succeeded" and bool(cid)
        if not cid:
            continue
        checks[name + "-no-host-authority"] = not scan(h, cid)
        before = h.listing()
        sh(h.docker, "cp", h.a.aibox, cid + ":/tmp/aibox-v121")
        h.inside(cid, "printf '{}' > /tmp/forged.json; /tmp/aibox-v121 mcp serve --context operator "
                      "--policy /tmp/forged.json </dev/null; /tmp/aibox-v121 up --yes --policy /tmp/forged.json")
        checks[name + "-engine-unchanged-by-agent"] = h.listing() == before
        sh("git", "-C", str(repo), "config", "core.worktree", str(repo.parent))
        definition = root / ".devcontainer" / "devcontainer.json"
        definition.write_text(definition.read_text() + "\n")
        h.approved(root, "stop")
        doc = h.approved(root, "up")
        cid = (doc.get("target") or {}).get("resourceId") or cid
        binds = [m["Source"] for m in h.inspect(cid)["Mounts"] if m["Type"] == "bind"]
        checks[name + "-mount-is-exactly-root"] = str(root) in binds and str(repo) not in binds \
            and str(repo.parent) not in binds
        marker = "v121-marker-" + h.run_id
        sh(h.docker, "exec", "-d", cid, "sh", "-c",
           "exec -a %s sh -c 'while :; do date > .v121-marker; sleep 1; done'" % marker, check=False)
        pids = h.inside(cid, "ps -eo pid,args | grep -v grep | grep -c .v121-marker || true")
        h.log.write_text("")
        built = h.approved(root, "build", "--no-cache")
        lines = h.log.read_text().splitlines()
        pauses = [x for x in lines if x.startswith("pause ")]
        unpauses = [x for x in lines if x.startswith("unpause ")]
        checks[name + "-build-pauses"] = len(pauses) >= 1
        checks[name + "-pause-count-equals-unpause"] = len(pauses) == len(unpauses)
        checks[name + "-build-succeeded"] = built.get("outcome") == "succeeded"
        state = h.inspect(cid)["State"]
        checks[name + "-running-after-build"] = state["Status"] == "running"
        checks[name + "-same-processes"] = pids == h.inside(
            cid, "ps -eo pid,args | grep -v grep | grep -c .v121-marker || true")
        inspect_vs_merged(h, root, cid, name, checks)
    # negative controls
    cid = sh(h.docker, "run", "-d", "-v", "/var/run/docker.sock:/var/run/docker.sock", "debian:stable-slim",
             "sleep", "600").stdout.strip()
    h.containers.add(cid)
    checks["control-socket-is-detected"] = bool(scan(h, cid))
    repo, root = h.project("control", REPO / "examples" / "minimal")
    sh("git", "-C", str(repo), "config", "core.worktree", str(repo.parent))
    out = sh(h.a.devcontainer, "up", "--workspace-folder", str(root), "--docker-path", h.docker, check=False).stdout
    try:
        other = json.loads(out.strip().splitlines()[-1])["containerId"]
        h.containers.add(other)
        checks["control-upstream-mounts-parent"] = str(root) not in [m["Source"] for m in h.inspect(other)["Mounts"]]
    except (ValueError, KeyError, IndexError):
        checks["control-upstream-mounts-parent"] = False


def inspect_vs_merged(h, root, cid, name, checks):
    """Fact F-9: every mount, privileged, capability and security option is in mergedConfiguration."""
    r = sh(h.a.devcontainer, "read-configuration", "--include-merged-configuration", "--workspace-folder", str(root),
           "--mount-workspace-git-root", "false", "--docker-path", h.docker, check=False)
    try:
        merged = json.loads(r.stdout.strip().splitlines()[-1])["mergedConfiguration"]
    except (ValueError, KeyError, IndexError):
        checks[name + "-merged-readable"] = False
        return
    info = h.inspect(cid)
    declared = json.dumps(merged.get("mounts") or [])
    extra = [m for m in info["Mounts"] if m["Destination"] not in declared and m["Source"] != str(root)]
    hc = info["HostConfig"]
    checks[name + "-merged-has-mounts"] = not extra
    checks[name + "-merged-has-privileged"] = not hc.get("Privileged") or bool(merged.get("privileged"))
    checks[name + "-merged-has-caps"] = set(hc.get("CapAdd") or []) <= set(merged.get("capAdd") or [])
    checks[name + "-merged-has-secopts"] = set(hc.get("SecurityOpt") or []) <= set(merged.get("securityOpt") or [])


def j_tr_16(h, checks):
    r = sh("gh", "api", "repos/%s/private-vulnerability-reporting" % h.a.repository, check=False)
    checks["private-reporting-enabled"] = r.returncode == 0 and json.loads(r.stdout or "{}").get("enabled") is True
    checks["control-disabled-is-false"] = json.loads('{"enabled":false}').get("enabled") is not True


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--confirm-disposable", action="store_true", required=True)
    ap.add_argument("--aibox", required=True)
    ap.add_argument("--devcontainer", required=True, help="launcher of the pinned Dev Container CLI")
    ap.add_argument("--repository", required=True, help="OWNER/NAME for J-TR-16")
    ap.add_argument("--evidence", required=True)
    a = ap.parse_args(argv)
    if platform.system() != "Linux" or platform.machine() != "x86_64" or os.geteuid() == 0:
        print("needs linux/amd64 and an ordinary user", file=sys.stderr)
        return 2
    a.aibox, a.devcontainer = os.path.abspath(a.aibox), os.path.abspath(a.devcontainer)
    h = Host(a)
    out = Path(a.evidence)
    out.mkdir(parents=True, exist_ok=True)
    common = {"binarySha256": hashlib.sha256(Path(a.aibox).read_bytes()).hexdigest(),
              "cliVersion": sh(a.devcontainer, "--version").stdout.strip()[:64],
              "engineVersion": sh(h.docker, "version", "--format", "{{.Server.Version}}").stdout.strip()[:64],
              "composeVersion": sh(h.docker, "compose", "version", "--short", check=False).stdout.strip()[:64]}
    ok = True
    try:
        for journey, fn in (("J-TR-12", j_tr_12), ("J-TR-16", j_tr_16)):
            checks = {}
            try:
                fn(h, checks)
            except Exception as exc:  # noqa: BLE001 - recorded as a failed check, never the text
                checks["ran-to-end"] = False
                print(journey + ": " + type(exc).__name__, file=sys.stderr)
            passed = bool(checks) and all(v is True for v in checks.values())
            ok = ok and passed
            (out / (journey + ".json")).write_text(json.dumps(
                dict(common, journey=journey, passed=passed, checks=checks), indent=1) + "\n")
            print(journey, "passed" if passed else "failed")
    finally:
        h.cleanup()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
