"""A minimal MCP client over stdio (newline-delimited JSON-RPC 2.0), stdlib only."""

from __future__ import annotations

import json
import queue
import subprocess
import threading
import time

from .core import Result

PROTOCOL_VERSION = "2025-06-18"


class MCPError(Exception):
    pass


def received_summary(lines: list[bytes], limit: int = 600) -> str:
    """What the server wrote so far, for the failure text: a missing reply and a late one look alike without it (N-8)."""
    text = b"".join(lines).decode("utf-8", "replace").replace("\n", " | ")
    return f"received {len(lines)} line(s): {text[:limit]!r}"


class Session:
    def __init__(self, argv: list[str], env: dict[str, str], cwd: str):
        self.argv, self.cwd = argv, cwd
        self.proc = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     start_new_session=True)
        self.out: list[bytes] = []
        self.err: list[bytes] = []
        self.q: queue.Queue = queue.Queue()
        self.n = 1
        self.responses: dict = {}
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: self.err.append(self.proc.stderr.read()), daemon=True).start()
        self.exit: int | None = None

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.out.append(line)
            try:
                self.q.put(json.loads(line))
            except ValueError:
                self.q.put({"_unparsable": line.decode(errors="replace")})
        self.q.put(None)

    def _send(self, msg: dict) -> None:
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            self.proc.stdin.flush()
        except (BrokenPipeError, ValueError) as exc:
            raise MCPError(f"server stdin closed: {exc}") from exc

    def request(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        rid, self.n = self.n, self.n + 1
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)
        end = time.monotonic() + timeout
        while True:
            if rid in self.responses:
                return self.responses.pop(rid)
            left = end - time.monotonic()
            if left <= 0:
                raise MCPError(f"no response to {method} within {timeout}s; {received_summary(self.out)}")
            try:
                item = self.q.get(timeout=min(left, 0.1))
            except queue.Empty:
                continue
            if item is None:
                self.q.put(None)
                if rid in self.responses:
                    return self.responses.pop(rid)
                raise MCPError(f"server closed stdout before answering {method}; {received_summary(self.out)}; stderr {b''.join(self.err)[:300]!r}")
            if "id" in item and ("result" in item or "error" in item):
                self.responses[item["id"]] = item

    def initialize(self) -> dict:
        r = self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                        "clientInfo": {"name": "aibox-v114-acceptance", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return r

    def call(self, name: str, arguments: dict, timeout: float = 60) -> dict:
        return self.request("tools/call", {"name": name, "arguments": arguments}, timeout)

    def close(self, timeout: float = 30) -> Result:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        timed = False
        try:
            self.exit = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            timed = True
        return Result(self.argv, self.cwd, None if timed else self.exit, b"".join(self.out), b"".join(self.err), timed)


def structured(resp: dict):
    r = resp.get("result")
    if not isinstance(r, dict):
        return None
    if isinstance(r.get("structuredContent"), dict):
        return r["structuredContent"]
    for it in r.get("content") or []:
        if it.get("type") == "text":
            try:
                d = json.loads(it["text"])
            except ValueError:
                continue
            if isinstance(d, dict):
                return d
    return None
