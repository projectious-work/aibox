"""A raw JSON-RPC 2.0 stdio client for `aibox mcp serve`, written for the byte checks of the suite.

No MCP SDK: the client writes the exact bytes it is told to write and keeps the
exact bytes it reads (one LF-terminated line per message, UTF-8), in order, with
their arrival times. Nothing is parsed on behalf of the caller beyond splitting
lines and `json.loads`; a line that does not parse is kept as `{"_unparsable": text}`.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import threading
import time

DEFAULT_TIMEOUT = 30.0
PROTOCOL_VERSION = "2025-11-25"
CLIENT_INFO = {"name": "aibox-v109-acceptance", "version": "1"}


class RPCError(Exception):
    pass


class SeamUnavailable(RPCError):
    """A step needs a test seam and no --aibox-seams binary was given."""


def is_reply(m) -> bool:
    return isinstance(m, dict) and "id" in m and "method" not in m and ("result" in m or "error" in m)


def is_notification(m) -> bool:
    return isinstance(m, dict) and "method" in m and "id" not in m


def is_server_request(m) -> bool:
    return isinstance(m, dict) and "method" in m and "id" in m


class Session:
    """One `mcp serve` process. `messages` holds every line the server wrote, in order."""

    def __init__(self, argv: list[str], env: dict[str, str], cwd: str):
        self.argv, self.env, self.cwd = argv, env, cwd
        self.proc = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, start_new_session=True)
        self.raw_lines: list[bytes] = []          # every stdout line, exactly as read
        self.messages: list[dict] = []            # parsed, parallel to raw_lines
        self.arrived: list[float] = []
        self.sent_bytes: list[bytes] = []
        self.stderr_chunks: list[bytes] = []
        self._cv = threading.Condition()
        self._send_lock = threading.Lock()
        self._next_id = 1000                      # transcripts own the small ids
        self.cursor = 0                           # transcript semantics: first message not yet consumed
        self.exit: int | None = None
        self.stdout_closed = False
        self._t1 = threading.Thread(target=self._read_stdout, daemon=True)
        self._t2 = threading.Thread(target=self._read_stderr, daemon=True)
        self._t1.start()
        self._t2.start()

    # -- reading -------------------------------------------------------------
    def _read_stdout(self) -> None:
        try:
            for line in iter(self.proc.stdout.readline, b""):
                try:
                    msg = json.loads(line)
                except ValueError:
                    msg = {"_unparsable": line.decode("utf-8", "replace")}
                with self._cv:
                    self.raw_lines.append(line)
                    self.messages.append(msg)
                    self.arrived.append(time.monotonic())
                    self._cv.notify_all()
        finally:
            with self._cv:
                self.stdout_closed = True
                self._cv.notify_all()

    def _read_stderr(self) -> None:
        try:
            self.stderr_chunks.append(self.proc.stderr.read())
        except (OSError, ValueError):
            pass

    @property
    def stderr(self) -> bytes:
        return b"".join(self.stderr_chunks)

    @property
    def stdout(self) -> bytes:
        return b"".join(self.raw_lines)

    def events(self) -> list[dict]:
        """The JSON Lines log events the server wrote to standard error."""
        out = []
        for line in self.stderr.decode("utf-8", "replace").splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and "event" in d:
                out.append(d)
        return out

    # -- writing -------------------------------------------------------------
    def send_raw(self, data: bytes) -> None:
        """Write the bytes plus one LF, as is."""
        if not data.endswith(b"\n"):
            data += b"\n"
        with self._send_lock:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (BrokenPipeError, ValueError, OSError) as exc:
                raise RPCError(f"server stdin closed: {exc}") from exc
            self.sent_bytes.append(data)

    def send(self, msg: dict) -> None:
        self.send_raw(json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))

    def notify(self, method: str, params: dict | None = None) -> None:
        m = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            m["params"] = params
        self.send(m)

    def new_id(self) -> int:
        with self._send_lock:
            i = self._next_id
            self._next_id += 1
        return i

    def start_request(self, method: str, params: dict | None = None) -> int:
        rid = self.new_id()
        m = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            m["params"] = params
        self.send(m)
        return rid

    # -- waiting -------------------------------------------------------------
    def find_reply(self, rid, start: int = 0):
        """(index, message) of the first reply with this id at or after `start`; (-1, None) if none."""
        with self._cv:
            for i in range(start, len(self.messages)):
                m = self.messages[i]
                if is_reply(m) and m.get("id") == rid and type(m.get("id")) is type(rid):
                    return i, m
        return -1, None

    def wait_reply(self, rid, timeout: float = DEFAULT_TIMEOUT, start: int = 0):
        """The reply with this id, or None on timeout or when the server closed its output first."""
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                i, m = self.find_reply(rid, start)
                if m is not None:
                    return m
                if self.stdout_closed:
                    return None
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cv.wait(min(left, 0.2))

    def request(self, method: str, params: dict | None = None, timeout: float = DEFAULT_TIMEOUT):
        rid = self.start_request(method, params)
        m = self.wait_reply(rid, timeout)
        if m is None:
            raise RPCError(f"no reply to {method} (id {rid}) within {timeout}s; exit {self.proc.poll()}")
        return m

    def wait_notification(self, method: str, timeout: float = DEFAULT_TIMEOUT, start: int = 0):
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                for i in range(start, len(self.messages)):
                    m = self.messages[i]
                    if is_notification(m) and m.get("method") == method:
                        return i, m
                if self.stdout_closed:
                    return -1, None
                left = end - time.monotonic()
                if left <= 0:
                    return -1, None
                self._cv.wait(min(left, 0.2))

    def notifications(self, method: str | None = None, start: int = 0) -> list[dict]:
        with self._cv:
            return [m for m in self.messages[start:] if is_notification(m) and (method is None or m.get("method") == method)]

    def settle(self, millis: int) -> None:
        time.sleep(millis / 1000)

    def count(self) -> int:
        with self._cv:
            return len(self.messages)

    # -- conveniences ----------------------------------------------------------
    def initialize(self, version: str = PROTOCOL_VERSION, client_info: dict | None = CLIENT_INFO,
                   send_initialized: bool = True, capabilities: dict | None = None, timeout: float = DEFAULT_TIMEOUT):
        params = {"protocolVersion": version, "capabilities": capabilities if capabilities is not None else {}}
        if client_info is not None:
            params["clientInfo"] = client_info
        resp = self.request("initialize", params, timeout)
        if send_initialized and "result" in resp:
            self.notify("notifications/initialized")
        return resp

    def call_tool(self, name: str, arguments: dict, timeout: float = DEFAULT_TIMEOUT, meta: dict | None = None):
        p = {"name": name, "arguments": arguments}
        if meta is not None:
            p["_meta"] = meta
        return self.request("tools/call", p, timeout)

    def list_tools(self, timeout: float = DEFAULT_TIMEOUT):
        return self.paged("tools/list", "tools", timeout)

    def list_resources(self, timeout: float = DEFAULT_TIMEOUT):
        return self.paged("resources/list", "resources", timeout)

    def list_templates(self, timeout: float = DEFAULT_TIMEOUT):
        return self.paged("resources/templates/list", "resourceTemplates", timeout)

    def paged(self, method: str, key: str, timeout: float):
        out, cursor = [], None
        for _ in range(50):
            resp = self.request(method, {"cursor": cursor} if cursor else {}, timeout)
            res = resp.get("result")
            if not isinstance(res, dict):
                raise RPCError(f"{method}: {resp}")
            out += res.get(key, [])
            cursor = res.get("nextCursor")
            if not cursor:
                return out
        raise RPCError(f"{method}: more than 50 pages")

    def read_resource(self, uri: str, timeout: float = DEFAULT_TIMEOUT):
        return self.request("resources/read", {"uri": uri}, timeout)

    # -- ending ----------------------------------------------------------------
    def close_stdin(self) -> None:
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass

    def signal(self, name: str) -> None:
        self.proc.send_signal(getattr(signal, name))

    def wait_exit(self, timeout: float = 30.0) -> int | None:
        try:
            self.exit = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
        self._t1.join(5)
        self._t2.join(5)
        return self.exit

    def close(self, timeout: float = 30.0) -> int | None:
        """Close standard input and wait; kill the group after the timeout (returns None then)."""
        self.close_stdin()
        code = self.wait_exit(timeout)
        if code is None:
            self.kill()
        return code

    def kill(self) -> None:
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                self.proc.kill()
            self.proc.wait()
        self._t1.join(5)
        self._t2.join(5)
        for pipe in (self.proc.stdout, self.proc.stderr, self.proc.stdin):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass

    # -- analysis ----------------------------------------------------------------
    def max_outbound_bytes(self) -> int:
        """The longest message the server wrote, without its LF."""
        return max((len(x.rstrip(b"\n")) for x in self.raw_lines), default=0)

    def stdout_violations(self) -> list[str]:
        """Standard output holds only JSON-RPC 2.0 messages, one per line."""
        bad = []
        for i, (line, m) in enumerate(zip(self.raw_lines, self.messages)):
            if not line.endswith(b"\n"):
                bad.append(f"line {i} is not LF-terminated")
            if not isinstance(m, dict) or m.get("jsonrpc") != "2.0":
                bad.append(f"line {i} is not a JSON-RPC 2.0 message: {line[:80]!r}")
        return bad

    def server_requests(self) -> list[dict]:
        """Requests the server sent to the client (there must be none, OI-038)."""
        with self._cv:
            return [m for m in self.messages if is_server_request(m)]


def result_of(resp: dict | None):
    return (resp or {}).get("result")


def error_of(resp: dict | None):
    return (resp or {}).get("error")


def error_code(resp: dict | None):
    e = error_of(resp)
    return e.get("code") if isinstance(e, dict) else None


def error_data_code(resp: dict | None):
    e = error_of(resp)
    d = e.get("data") if isinstance(e, dict) else None
    return d.get("code") if isinstance(d, dict) else None


def tool_envelope(resp: dict | None):
    """The operation result of a tools/call reply: (structuredContent, text-parsed content[0], isError)."""
    r = result_of(resp)
    if not isinstance(r, dict):
        return None, None, None
    sc = r.get("structuredContent")
    txt = None
    c = r.get("content")
    if isinstance(c, list) and c and isinstance(c[0], dict) and c[0].get("type") == "text":
        try:
            txt = json.loads(c[0].get("text", ""))
        except ValueError:
            txt = None
    return sc, txt, r.get("isError", False)
