"""Journey sandboxes: a fresh HOME, a working directory and project copies.

Layout of a sandbox root R (R is outside every HOME):
  R/home      fresh HOME, mode 0700
  R/cwd       working directory
  R/projects  project copies
  R/secrets   per-run credential sources (files, sockets), mode 0700
  R/stubs     stub executables that record an invocation
"""

from __future__ import annotations

import itertools
import os
import shutil
import socket
import stat
import tempfile
import threading
from pathlib import Path

from .envscrub import DEFAULT_PATH, journey_env
from .proc import Result, run


class SocketListener:
    """A test-owned Unix socket that records every connection."""

    def __init__(self, path: str):
        self.path = path
        self.connections = 0
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(path)
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.connections += 1
            conn.close()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(2)
        self._sock.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


STUB_NAMES = ("docker", "podman", "devcontainer", "sops", "age", "ssh-add")


class LocalSandbox:
    _counter = itertools.count(1)

    def __init__(self, base: str, aibox: str, label: str, repo: Path):
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)
        # Short paths: Unix socket paths are limited to about 100 bytes.
        self.root = os.path.realpath(tempfile.mkdtemp(prefix=f"{next(self._counter):02d}{safe[:12]}-", dir=base))
        self.aibox, self.repo = aibox, repo
        self.home = f"{self.root}/home"
        self.cwd = f"{self.root}/cwd"
        self.projects = f"{self.root}/projects"
        self.secrets = f"{self.root}/secrets"
        self.stubs = f"{self.root}/stubs"
        self.stub_log = f"{self.root}/stub-calls.log"
        self.logs = f"{self.home}/.local/state/aibox/logs"
        self.listeners: list[SocketListener] = []
        for d in (self.home, self.cwd, self.projects, self.secrets, self.stubs):
            os.makedirs(d, mode=0o700)
            os.chmod(d, 0o700)

    # --- files ---------------------------------------------------------------
    def write(self, path: str, data: str | bytes, mode: int = 0o600) -> str:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if isinstance(data, str):
            data = data.encode()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(path, mode)
        return path

    def copy_tree(self, src: Path, dest: str, edit=None) -> str:
        shutil.copytree(src, dest, symlinks=True)
        if edit is not None:
            dc = Path(dest) / ".devcontainer" / "devcontainer.json"
            dc.write_text(edit(dc.read_text()))
        return dest

    def project(self, src: Path, name: str, edit=None) -> str:
        return self.copy_tree(src, f"{self.projects}/{name}", edit)

    def devcontainer_project(self, devcontainer_json: Path, name: str) -> str:
        """A project whose .devcontainer/devcontainer.json is a copy of one file."""
        dest = f"{self.projects}/{name}/.devcontainer"
        os.makedirs(dest)
        shutil.copy(devcontainer_json, f"{dest}/devcontainer.json")
        return f"{self.projects}/{name}"

    # --- the hostile environment (journeys.md J-CT-05 (d)) -------------------------
    def install_stubs(self) -> None:
        """Executables that record an invocation and fail, for every tool aibox must not run."""
        for name in STUB_NAMES:
            self.write(f"{self.stubs}/{name}",
                       f'#!/bin/sh\nprintf "%s %s\\n" "{name}" "$*" >> "{self.stub_log}"\nexit 97\n', 0o700)

    def stub_calls(self) -> list[str]:
        try:
            return Path(self.stub_log).read_text().splitlines()
        except FileNotFoundError:
            return []

    def listen(self, name: str) -> SocketListener:
        ln = SocketListener(f"{self.secrets}/{name}")
        self.listeners.append(ln)
        return ln

    def connections(self) -> int:
        return sum(ln.connections for ln in self.listeners)

    # --- processes -----------------------------------------------------------------
    def env(self, extra: dict[str, str] | None = None, *, stubs: bool = False) -> dict[str, str]:
        path = f"{self.stubs}:{DEFAULT_PATH}" if stubs else DEFAULT_PATH
        return journey_env(self.home, extra, path=path)

    def aibox_run(self, args: list[str], env: dict[str, str] | None = None, *, cwd: str | None = None,
                  timeout: float = 60, stubs: bool = False) -> Result:
        return run([self.aibox, *args], env=self.env(env, stubs=stubs), cwd=cwd or self.cwd,
                   timeout=timeout)

    def inspect_args(self, project: str, *extra: str, effective: bool = True) -> list[str]:
        args = ["inspect", "--context", "local", "--project", project]
        if effective:
            args.append("--effective-config")
        return args + ["--format", "json", *extra]

    def cleanup(self) -> None:
        for ln in self.listeners:
            ln.close()
        for dirpath, dirnames, _ in os.walk(self.root):
            for d in dirnames:
                p = os.path.join(dirpath, d)
                if not os.path.islink(p):
                    try:
                        os.chmod(p, 0o700)
                    except OSError:
                        pass
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        shutil.rmtree(self.root, ignore_errors=True)


def tree_files(root: str) -> dict[str, tuple]:
    """relative path -> (mode, size, sha) of every non-directory below root."""
    import hashlib
    out: dict[str, tuple] = {}
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            p = os.path.join(dirpath, name)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                out[os.path.relpath(p, root)] = ("link", os.readlink(p))
            elif stat.S_ISREG(st.st_mode):
                with open(p, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
                out[os.path.relpath(p, root)] = (stat.S_IMODE(st.st_mode), st.st_size, digest)
            else:
                out[os.path.relpath(p, root)] = ("special", stat.S_IFMT(st.st_mode))
    return out


def new_or_changed(before: dict, after: dict) -> list[str]:
    return sorted(p for p, v in after.items() if before.get(p) != v)
