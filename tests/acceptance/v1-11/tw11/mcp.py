"""A small synchronous MCP client for `aibox mcp serve` (newline-delimited JSON-RPC 2.0 on stdio).

Written for these journeys only: initialize, tools/list, tools/call, resources/list. The V1-09 suite owns the
byte-level protocol checks (J-OI-xx); these journeys need the results."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time

PROTOCOL_VERSION = "2025-11-25"


class McpError(Exception):
    pass


class Client:
    def __init__(self, argv: list[str], env: dict[str, str], cwd: str, timeout: float = 60):
        self.timeout = timeout
        self.proc = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     start_new_session=True)
        self._id = 0
        self.lines: list[dict] = []
        self.stderr = b""
        threading.Thread(target=self._err, daemon=True).start()
        self._cv = threading.Condition()
        threading.Thread(target=self._out, daemon=True).start()
        self.init = self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "aibox-v111-acceptance", "version": "1"}})
        self.notify("notifications/initialized")

    def _err(self):
        try:
            self.stderr = self.proc.stderr.read()
        except (OSError, ValueError):
            pass

    def _out(self):
        for line in iter(self.proc.stdout.readline, b""):
            try:
                msg = json.loads(line)
            except ValueError:
                msg = {"_unparsable": line.decode("utf-8", "replace")}
            with self._cv:
                self.lines.append(msg)
                self._cv.notify_all()

    def _send(self, obj: dict) -> None:
        try:
            self.proc.stdin.write((json.dumps(obj) + "\n").encode())
            self.proc.stdin.flush()
        except BrokenPipeError as e:  # a server that ends at once can close the pipe before the first message
            raise McpError(f"the server ended before {obj.get('method')} (exit {self.proc.poll()}, stderr {self.stderr[:300]!r})") from e

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    def request(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        rid = self._id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, **({"params": params} if params is not None else {})})
        deadline = time.monotonic() + self.timeout
        with self._cv:
            while True:
                for m in self.lines:
                    if m.get("id") == rid and "method" not in m:
                        return m
                if time.monotonic() > deadline:
                    raise McpError(f"no reply to {method} (exit {self.proc.poll()}, stderr {self.stderr[:300]!r})")
                if self.proc.poll() is not None:
                    self._cv.wait(0.2)
                    if not any(m.get("id") == rid for m in self.lines):
                        raise McpError(f"the server ended before replying to {method} (exit {self.proc.poll()}, stderr {self.stderr[:300]!r})")
                    continue
                self._cv.wait(0.2)

    def call(self, tool: str, arguments: dict) -> dict:
        return self.request("tools/call", {"name": tool, "arguments": arguments})

    def tools(self) -> list[dict]:
        return self.request("tools/list", {}).get("result", {}).get("tools", [])

    def close(self) -> None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def structured(reply: dict) -> dict | None:
    res = reply.get("result") or {}
    sc = res.get("structuredContent")
    if sc is not None:
        return sc
    try:
        return json.loads(res["content"][0]["text"])
    except (KeyError, IndexError, ValueError, TypeError):
        return None
