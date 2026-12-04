"""Disposable projects, per-mode credential sources and the container session helper."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import signal
import stat
from dataclasses import dataclass, field
from pathlib import Path

from . import devcfg
from .canary import KeyCanary, StringCanary
from .host_run import (T_BUILD, T_DOCKER, T_EXEC, T_QUICK, T_UP, CmdResult, HostRun)

GIT_ID = ["-c", "user.name=aibox-v107", "-c", "user.email=aibox-v107@example.invalid"]


class MissingInput(Exception):
    """A journey input (an example, a recipe) does not exist yet: the journey fails."""


def prepare_project(run: HostRun, src: Path, name: str, edit=None) -> str:
    """A copy of a project directory under the run's proj/, with a fresh Git repository."""
    if not src.is_dir():
        raise MissingInput(str(src.relative_to(run.repo)) if src.is_relative_to(run.repo) else str(src))
    dest = run.next_dir(run.proj, name)
    shutil.rmtree(dest)
    shutil.copytree(src, dest, symlinks=True)
    if edit is not None:
        edit(Path(dest))
    env = run.env()
    for argv in (["git", "init", "-q"], ["git", "add", "-A"], ["git", *GIT_ID, "commit", "-q", "-m", "disposable"]):
        run.sh(argv, env, dest, T_QUICK, capture=None)
    return dest


def example_path(run: HostRun, name: str) -> Path:
    from .contract import CONTRACT
    ex = CONTRACT.credential_examples.get(name)
    return run.repo / (ex["root"] if ex else f"examples/{name}")


def rewrite_config(project: str, fn) -> None:
    """Parse .devcontainer/devcontainer.json (JSONC), let fn edit the dict, write plain JSON."""
    path = Path(project) / ".devcontainer" / "devcontainer.json"
    cfg = devcfg.load(path)
    fn(cfg)
    path.write_text(json.dumps(cfg, indent=2) + "\n")


def parse_up_output(out: str) -> dict | None:
    """The result object of `devcontainer up`: the last line of stdout that is JSON."""
    for line in reversed(out.strip().splitlines()):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and "outcome" in obj:
            return obj
    return None


@dataclass
class Session:
    """One disposable project and its container, driven with the native Dev Container CLI."""
    run: HostRun
    ws: str
    env_extra: dict[str, str] = field(default_factory=dict)
    without_tools: set[str] = field(default_factory=set)
    cid: str | None = None
    image: str | None = None
    volume: str | None = None

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return self.run.env({**self.env_extra, **(extra or {})}, without_tools=self.without_tools or None)

    @property
    def labels(self) -> list[str]:
        return ["--id-label", self.run.id_label, "--id-label", f"aibox-v107-ws={os.path.basename(self.ws)}"]

    def read_configuration(self) -> CmdResult:
        return self.run.dc(["read-configuration", "--workspace-folder", self.ws], self.env(), self.ws, T_DOCKER)

    def build(self, tag: str) -> CmdResult:
        res = self.run.dc(["build", "--workspace-folder", self.ws, "--no-cache", "--image-name", tag], self.env(), self.ws, T_BUILD,
                          capture="build_log")
        self.run.register("image", tag)
        self.image = tag
        return res

    def up(self) -> CmdResult:
        res = self.run.dc(["up", "--workspace-folder", self.ws, "--build-no-cache", *self.labels], self.env(), self.ws, T_UP)
        obj = parse_up_output(res.out)
        if obj and obj.get("outcome") == "success" and obj.get("containerId"):
            self.cid = obj["containerId"]
            self.run.register("container", self.cid)
            self.discover()
        else:
            self.cid = None
        return res

    def discover(self) -> None:
        """The image ID and the home volume of the container, found by exact ID."""
        from .host_collect import container_inspect
        info = container_inspect(self.run, self.cid) if self.cid else None
        if not info:
            return
        self.image = info.get("Image") or self.image
        for m in info.get("Mounts", []):
            if m.get("Type") == "volume" and m.get("Destination", "").startswith("/home/"):
                self.volume = m.get("Name")
                self.run.register("volume", self.volume)
        if self.image:
            self.run.register("image", self.image)

    def exec(self, argv: list[str], *, capture: str | None = "native_cli_output", extra_env: dict | None = None,
             timeout: float = T_EXEC) -> CmdResult:
        return self.run.dc(["exec", "--workspace-folder", self.ws, *self.labels, *argv], self.env(extra_env), self.ws,
                           timeout, capture=capture)

    def sh(self, script: str, **kw) -> CmdResult:
        return self.exec(["sh", "-c", script], **kw)

    def stop(self) -> CmdResult:
        return self.run.docker(["stop", "-t", "5", self.cid], capture=None)

    def remove(self) -> CmdResult:
        return self.run.docker(["rm", "-f", self.cid], capture=None)

    def exists(self) -> bool:
        return bool(self.cid) and self.run.docker(["inspect", "--format", "{{.Id}}", self.cid], capture=None).ok


def contains(data: bytes, canary) -> bool:
    return any(n in data for needles in canary.forms().values() for n in needles)


# --- credential sources ---------------------------------------------------------------------

def make_file_source(run: HostRun, label: str = "file") -> tuple[str, StringCanary]:
    """A 0600 file with a per-run canary, in a 0700 per-run directory."""
    canary = run.canaries.new_string(label)
    d = run.next_dir(run.secrets, "src")
    path = os.path.join(d, "credential")
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
        fh.write(canary.value + "\n")
    return path, canary


def file_state(path: str) -> dict | None:
    """Content hash, mode, owner and group of a file; None when it does not exist."""
    import hashlib
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    state = {"mode": stat.S_IMODE(st.st_mode), "uid": st.st_uid, "gid": st.st_gid}
    if stat.S_ISSOCK(st.st_mode):
        return {"kind": "socket", **state}          # a socket is stat-ed, never opened (H-1)
    if not stat.S_ISREG(st.st_mode):
        return {"kind": "other", **state}
    with open(path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    return {"kind": "file", "sha256": digest, **state}


@dataclass
class Agent:
    sock: str
    pid: int
    pub: str
    fingerprint: str
    key: KeyCanary

    def stop(self) -> None:
        try:
            os.kill(self.pid, signal.SIGTERM)
        except OSError:
            pass


def start_agent(run: HostRun) -> Agent | None:
    """A per-run ssh-agent holding an Ed25519 key generated as canary.keyCanary says."""
    d = run.next_dir(run.secrets, "agent")
    sock = os.path.join(d, "agent.sock")
    env = run.env()
    res = run.sh(["ssh-agent", "-a", sock, "-s"], env, d, T_QUICK, capture=None)
    m = re.search(r"SSH_AGENT_PID=(\d+)", res.out)
    if not res.ok or not m:
        return None
    pid = int(m.group(1))
    key_path = os.path.join(d, "work_key")
    res = run.sh(["ssh-keygen", "-q", "-t", "ed25519", "-m", "PKCS8", "-N", "", "-f", key_path], env, d, T_QUICK, capture=None)
    if not res.ok:
        os.kill(pid, signal.SIGTERM)
        return None
    key = run.canaries.add(KeyCanary.from_pem(Path(key_path).read_text(), "work key"))
    add = run.sh(["ssh-add", key_path], run.env({"SSH_AUTH_SOCK": sock}), d, T_QUICK, capture=None, stdin=None)
    os.unlink(key_path)   # the private key file does not stay on disk; the agent holds it
    pub = Path(key_path + ".pub").read_text().strip()
    fp = run.sh(["ssh-keygen", "-lf", key_path + ".pub"], env, d, T_QUICK, capture=None).out.split()
    return Agent(sock, pid, pub, fp[1] if len(fp) > 1 else "", key) if add.ok else None


def classify_variant(found: set[str], allowed: list[str], argv_leak: bool) -> dict:
    """J-CT-13: recommended only if the canary is only in the allowed locations."""
    leaks = sorted(found - set(allowed))
    if argv_leak and "host_process_args" not in leaks:
        leaks = sorted(leaks + ["host_process_args"])
    return {"status": "recommended" if not leaks else "not_recommended", "leakLocations": leaks,
            "foundLocations": sorted(found)}


def env_var_status(variants: dict[str, dict]) -> str:
    """CT-102: qualified if at least one variant is recommended, else manual."""
    return "qualified" if any(v.get("status") == "recommended" for v in variants.values()) else "manual"


def select_branch(buildx_ok: bool, exit_with: int | None, exit_without: int | None, image_without: bool) -> str:
    """CT-063: only pass or fail outcomes select the branch, never a message."""
    if not buildx_ok:
        return "probe_invalid"
    if exit_with == 0 and exit_without not in (0, None) and not image_without:
        return "A"
    return "B"


def precheck_private_dir(path: str, project: str, uid: int | None = None) -> dict:
    """The SOPS recipe's precheck (CT-052): the directory exists, is owned by the user, has
    mode 0700 and lies outside the project and outside Git. Booleans only."""
    uid = os.getuid() if uid is None else uid
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return {"exists": False, "owned": False, "mode0700": False, "outsideProject": False, "outsideGit": False, "ok": False}
    real, proj = os.path.realpath(path), os.path.realpath(project)
    inside = real == proj or real.startswith(proj + os.sep)
    git = any(os.path.isdir(os.path.join(p, ".git")) for p in _parents(real))
    out = {"exists": stat.S_ISDIR(st.st_mode), "owned": st.st_uid == uid,
           "mode0700": stat.S_IMODE(st.st_mode) == 0o700, "outsideProject": not inside, "outsideGit": not git}
    out["ok"] = all(out.values())
    return out


def _parents(path: str):
    p = Path(path)
    return [str(x) for x in [p, *p.parents]]
