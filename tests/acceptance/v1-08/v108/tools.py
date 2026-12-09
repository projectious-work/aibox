"""Helpers for the journeys: pseudo-terminal runs, lock holding, MCP sessions."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import pty
import select
import subprocess
import time

from .mcp import MCPError, MCPSession, structured
from .proc import Result


def run_tty(argv, env, cwd, inputs=(), timeout=30, stdout_pipe=True) -> Result:
    """Run with stdin and stderr on a pseudo-terminal; stdout is a pipe.

    `inputs` is a list of (text to wait for in the terminal output, text to type).
    """
    master, slave = pty.openpty()
    p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=slave, stderr=slave,
                         stdout=subprocess.PIPE, close_fds=True, start_new_session=True)
    os.close(slave)
    seen = b""
    pending = list(inputs)
    end = time.monotonic() + timeout
    to = False
    while time.monotonic() < end:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                d = os.read(master, 65536)
            except OSError:
                break
            if not d:
                break
            seen += d
            if pending and pending[0][0].encode() in seen:
                os.write(master, (pending.pop(0)[1] + "\n").encode())
        elif p.poll() is not None:
            break
    else:
        to = True
        p.kill()
    try:
        out = p.stdout.read()
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        to = True
        out = b""
    os.close(master)
    return Result(list(argv), cwd, dict(env), None if to else p.returncode, out, seen, to, note="pty")


class HeldLock:
    """Hold the environment lock from another process (flock and lockf on every lock file)."""

    def __init__(self, sb):
        self.fds = []
        os.makedirs(sb.locks, mode=0o700, exist_ok=True)
        files = [f for f in os.listdir(sb.locks) if f.endswith(".lock")]
        if not files:
            key = "\0".join([sb.root, sb.config, sb.policy_fingerprint]).encode()
            files = [hashlib.sha256(key).hexdigest() + ".lock"]
        for f in files:
            fd = os.open(os.path.join(sb.locks, f), os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                pass
            self.fds.append(fd)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        for fd in self.fds:
            os.close(fd)


def lock_files(sb) -> list[str]:
    return sorted(os.listdir(sb.locks)) if os.path.isdir(sb.locks) else []


def mcp_session(sb, *, context="operator", policy=True, requester="agent-1", extra=()):
    argv = [sb.aibox, "mcp", "serve", "--context", context]
    if policy:
        argv += ["--policy", sb.policy_path]
    if requester:
        argv += ["--requester", requester]
    argv += list(extra)
    s = MCPSession(argv, sb.env(), sb.root)
    s.initialize()
    return s


def tool_names(s: MCPSession) -> list[dict]:
    r = s.request("tools/list", {})
    return (r.get("result") or {}).get("tools", [])


def call(s: MCPSession, name: str, args: dict, timeout: float = 60):
    resp = s.call_tool(name, args, timeout)
    return resp, structured(resp)


def mcp_args(sb, rid, digest, **extra) -> dict:
    return {"requestId": rid, "projectRoot": sb.root, "runtimeContext": "fake",
            "expectedInputDigest": digest, **extra}
