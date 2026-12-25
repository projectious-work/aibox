"""Runs the product as an ordinary user in a private folder, and records the checks."""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import trace
from .judge import Answer


class HarnessError(Exception):
    pass


class Box:
    """The folder of one journey. Started by root, the product runs as `user`; otherwise as the current user."""

    def __init__(self, binary: Path, user: str = "tester", strace: str | None = None, limit: float = 60):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-th-")))
        os.chmod(self.root, 0o755)
        self.as_root = os.geteuid() == 0
        self.ids: dict = {}
        self.uid = os.geteuid()
        if self.as_root:
            try:
                entry = pwd.getpwnam(user)
            except KeyError as exc:
                raise HarnessError(f"started as root, and the user {user!r} does not exist; name one with --user") from exc
            if entry.pw_uid == 0:
                raise HarnessError("--user must name an ordinary user")
            self.uid = entry.pw_uid
            self.ids = {"user": entry.pw_uid, "group": entry.pw_gid, "extra_groups": []}
        self.gid = self.ids.get("group", os.getegid())
        self.limit = limit
        # The product may lie in a folder that the ordinary user cannot read.
        self.binary = self.root / "bin/aibox"
        self.binary.parent.mkdir()
        shutil.copyfile(binary, self.binary)
        os.chmod(self.binary, 0o755)
        self.home, self.project = self.root / "home", self.root / "project"
        for name in (".ssh/id_ed25519", ".kube/config", ".docker/config.json"):
            path = self.home / name
            path.parent.mkdir(parents=True)
            path.write_text("{}\n")
        (self.project / ".devcontainer").mkdir(parents=True)
        (self.project / ".devcontainer/devcontainer.json").write_text('{"name": "acceptance", "image": "example.invalid/none:1"}\n')
        self.own(self.home, self.project)
        self.log_root = self.home / ".local/state/aibox"
        self.strace_path = strace or shutil.which("strace")
        self.count = 0

    def close(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def own(self, *paths: Path) -> None:
        for top in paths:
            for path in [top, *top.rglob("*")] if top.is_dir() and not top.is_symlink() else [top]:
                if self.as_root:
                    os.lchown(path, self.uid, self.gid)
                if not path.is_symlink():
                    os.chmod(path, 0o755 if path.is_dir() else 0o644)

    def folder(self, name: str) -> Path:
        self.count += 1
        path = self.root / f"case-{self.count:03d}-{name}"
        path.mkdir()
        return path

    def environment(self, extra: dict | None = None) -> dict:
        return {"HOME": str(self.home), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": str(self.root), **(extra or {})}

    def run(self, *args, cwd: Path | None = None, env: dict | None = None, wrap: list[str] = ()) -> Answer:
        argv = [*wrap, str(self.binary), *map(str, args)]
        started = time.time()
        proc = subprocess.Popen(argv, cwd=cwd or self.project, env=self.environment(env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True, **self.ids)
        try:
            out, err = proc.communicate(timeout=self.limit)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
            code = None
        return Answer(code, out, err, started, time.time())

    def verify(self, handover, policy, *more, fmt: str | None = "json", **kw) -> Answer:
        return self.run("target", "verify", handover, "--target-policy", policy, *(["--format", fmt] if fmt else []), *more, **kw)

    def strace_reason(self) -> str | None:
        """Why strace cannot be used here, or None."""
        if not self.strace_path:
            return "strace is not installed"
        probe = subprocess.run([self.strace_path, "-f", "-y", "-o", "/dev/null", "-e", f"trace={trace.SYSCALLS}", "/bin/true"], capture_output=True,
                               text=True, cwd=self.root, env=self.environment(), **self.ids)
        return None if probe.returncode == 0 else f"strace cannot trace here: {(probe.stderr or '').strip()[-200:]}"

    def traced(self, *args) -> tuple[Answer, dict]:
        folder = self.folder("trace")
        self.own(folder)
        log = folder / "strace.txt"
        answer = self.run(*args, wrap=[self.strace_path, "-f", "-y", "-s", "64", "-o", str(log), "-e", f"trace={trace.SYSCALLS}"])
        found = trace.analyse(log.read_text(errors="replace"), str(self.project), (str(self.log_root),))
        return answer, found

    def tools(self, context: str, *more) -> list[dict]:
        """The tools that `aibox mcp serve --context CONTEXT` lists."""
        proc = subprocess.Popen([str(self.binary), "mcp", "serve", "--context", context, *map(str, more)], cwd=self.project, env=self.environment(),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True, **self.ids)
        timer = threading.Timer(self.limit, proc.kill)
        timer.start()
        try:
            def send(message):
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
                proc.stdin.flush()

            def ask(number, method, params):
                send({"id": number, "method": method, "params": params})
                for line in proc.stdout:
                    message = json.loads(line)
                    if message.get("id") == number:
                        if "result" not in message:
                            raise HarnessError(f"{method}: {message.get('error')}")
                        return message["result"]
                raise HarnessError(f"{method}: the server ended without an answer")
            ask(1, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "aibox-th-acceptance", "version": "1"}})
            send({"method": "notifications/initialized"})
            tools, params = [], {}
            for number in range(2, 50):
                page = ask(number, "tools/list", params)
                tools += page["tools"]
                if not page.get("nextCursor"):
                    return tools
                params = {"cursor": page["nextCursor"]}
            raise HarnessError("tools/list does not end")
        except (OSError, ValueError, KeyError) as exc:
            raise HarnessError(f"the MCP server gave no usable answer: {exc!r}") from exc
        finally:
            timer.cancel()
            proc.kill()
            proc.communicate()


def snapshot(*paths: Path, without: tuple[Path, ...] = ()) -> dict:
    """Content, mode, owner and modification time of everything below the paths."""
    out = {}
    for top in paths:
        for path in [top, *sorted(top.rglob("*"))] if top.is_dir() else [top]:
            if any(path == w or w in path.parents for w in without):
                continue
            info = path.lstat()
            content = hashlib.sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(info.st_mode) else None
            out[str(path)] = (stat.filemode(info.st_mode), info.st_uid, info.st_mtime_ns, content)
    return out


class Recorder:
    """The checks of one journey. A check names its requirements; a check that cannot run is skipped, never passed."""

    def __init__(self, journey: str):
        self.journey = journey
        self.checks: list[dict] = []
        self.notes: list[str] = []

    def check(self, requirements: str, label: str, problems: list[str], answer: Answer | None = None) -> bool:
        entry = {"requirements": requirements.split(), "check": label, "status": "failed" if problems else "passed"}
        if problems:
            entry["problems"] = problems
            if answer:
                entry["answer"] = answer.brief()
        self.checks.append(entry)
        return not problems

    def skip(self, requirements: str, label: str, reason: str) -> None:
        self.checks.append({"requirements": requirements.split(), "check": label, "status": "skipped", "reason": reason})

    def note(self, text: str) -> None:
        self.notes.append(text)

    def record(self) -> dict:
        count = {s: sum(c["status"] == s for c in self.checks) for s in ("passed", "failed", "skipped")}
        outcome = "failed" if count["failed"] or not self.checks else "incomplete" if count["skipped"] else "passed"
        return {"journey": self.journey, "outcome": outcome, **count, "notes": self.notes, "checks": self.checks}
