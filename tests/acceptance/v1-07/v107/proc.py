"""Running the executable under test and recording what it observably did.

A Result keeps the raw bytes in memory for the checks. `describe` is what may be
written to evidence: the command with canary forms scrubbed, environment variable
NAMES only, sizes, hashes and a scrubbed excerpt.
"""

from __future__ import annotations

import hashlib
import os
import shlex
import signal
import subprocess
from dataclasses import dataclass, field

TIMEOUT = 60
EXCERPT = 1200


class InfrastructureError(Exception):
    """The harness cannot run (exit 2): a missing tool, binary or directory."""


@dataclass
class Result:
    argv: list[str]
    cwd: str
    env: dict[str, str]
    exit: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    note: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def out(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def err(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")

    def describe(self, scrub=lambda s: s) -> dict:
        def part(b: bytes) -> dict:
            text = b.decode("utf-8", errors="replace")
            return {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest(),
                    "excerpt": scrub(text[:EXCERPT])}
        return {"command": scrub(shlex.join(self.argv)), "cwd": scrub(self.cwd),
                "envNames": sorted(self.env), "exit": self.exit, "timedOut": self.timed_out,
                "stdout": part(self.stdout), "stderr": part(self.stderr),
                **({"note": self.note} if self.note else {})}


def run(argv: list[str], *, env: dict[str, str], cwd: str, stdin: bytes | None = None,
        timeout: float = TIMEOUT) -> Result:
    """Run a command with exactly `env`, in its own process group, bounded by `timeout`."""
    if timeout is None or timeout <= 0:
        raise ValueError("every external command needs a positive timeout")
    try:
        proc = subprocess.Popen(argv, env=env, cwd=cwd, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, close_fds=True, start_new_session=True,
                                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL)
    except OSError as exc:
        return Result(list(argv), cwd, dict(env), None, b"", f"{type(exc).__name__}: {exc}".encode(),
                      note="could not start")
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        out, err = proc.communicate()
        timed_out = True
    return Result(list(argv), cwd, dict(env), None if timed_out else proc.returncode,
                  out or b"", err or b"", timed_out)


def which_in(name: str, path: str) -> str | None:
    for d in path.split(os.pathsep):
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None
