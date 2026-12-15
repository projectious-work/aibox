"""Replay of fixtures/protocol transcripts (schemas/protocol-transcript.schema.json).

Matching rules are the ones of `interfaces.json protocol.transcriptSemantics` and of the
schema description, implemented literally:

* `expect` with `id` matches the next reply with that id; notifications and replies of
  other ids that arrive earlier are ignored. An `id` of null matches a reply whose id is null.
* `expect` with `method` and no `id` matches the next notification of that method.
* Objects match as subsets; arrays match element by element with equal length unless the
  expected value is the string `$ANY`; scalars are equal (booleans and numbers are not mixed).
* `expectAbsent` requires that none of the dotted `result` members of the reply to `id` exists.
* `expectNoReply` requires that no reply to `id` has arrived when the transcript ends.
* `expectNone` requires that no message (of `method`, if given) arrives within the time.
* `sendRaw` sends a line as is; placeholders of `protocol.transcriptSemantics.placeholders`
  are replaced where a whole value is exactly `$NAME`.
"""

from __future__ import annotations

import json
import time

from .rpc import RPCError, Session, is_notification, is_reply, is_server_request

ANY = "$ANY"
OVERSIZE = 1048577


def _same_scalar(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return a == b


def match(expected, actual, path: str = "$") -> list[str]:
    """Mismatches of `actual` against `expected` under the subset rules; empty when it matches."""
    if isinstance(expected, str) and expected == ANY:
        return []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path}: expected an object, got {_t(actual)}"]
        out = []
        for k, v in expected.items():
            if k not in actual:
                out.append(f"{path}.{k}: missing")
            else:
                out += match(v, actual[k], f"{path}.{k}")
        return out
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return [f"{path}: expected an array, got {_t(actual)}"]
        if len(expected) != len(actual):
            return [f"{path}: array length {len(actual)}, expected {len(expected)}"]
        out = []
        for i, (e, a) in enumerate(zip(expected, actual)):
            out += match(e, a, f"{path}[{i}]")
        return out
    if not _same_scalar(expected, actual):
        return [f"{path}: {actual!r} != {expected!r}"]
    return []


def _t(x) -> str:
    return type(x).__name__


def dotted_present(doc, dotted: str) -> bool:
    cur = doc
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True


def oversize_line(rid: int, *, id_last: bool, size: int = OVERSIZE) -> bytes:
    """A valid JSON-RPC request line of exactly `size` bytes (without the LF) whose params hold the padding.

    id_last False: the id comes first (`$OVERSIZE_REQUEST_WITH_ID_2`); True: the id member comes after
    the padding (`$OVERSIZE_REQUEST_ID_LAST`)."""
    if id_last:
        head, tail = b'{"jsonrpc":"2.0","method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start"},"pad":"', b'"},"id":%d}' % rid
    else:
        head, tail = b'{"jsonrpc":"2.0","id":%d,"method":"tools/call","params":{"name":"get_guide","arguments":{"topic":"start"},"pad":"' % rid, b'"}}'
    pad = size - len(head) - len(tail)
    if pad < 0:
        raise ValueError("size too small")
    line = head + b"x" * pad + tail
    assert len(line) == size
    json.loads(line)  # the padding is the only thing that makes it large: it is valid JSON
    return line


def substitute(value, placeholders: dict):
    """Replace a value that is exactly `$NAME` by placeholders[NAME] (called when needed)."""
    if isinstance(value, str) and value.startswith("$") and value != ANY:
        if value in placeholders:
            v = placeholders[value]
            return v() if callable(v) else v
        raise KeyError(f"no value for placeholder {value}")
    if isinstance(value, dict):
        return {k: substitute(v, placeholders) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v, placeholders) for v in value]
    return value


def default_placeholders() -> dict:
    return {"$OVERSIZE_REQUEST_WITH_ID_2": lambda: oversize_line(2, id_last=False),
            "$OVERSIZE_REQUEST_ID_LAST": lambda: oversize_line(2, id_last=True)}


class Replay:
    """Runs one transcript against a started Session; `checks` is a list of (ok, label, detail)."""

    def __init__(self, session: Session, doc: dict, placeholders: dict | None = None, timeout: float = 30.0):
        self.s, self.doc, self.timeout = session, doc, timeout
        self.ph = {**default_placeholders(), **(placeholders or {})}
        self.checks: list[tuple[bool, str, object]] = []
        self.matched_replies: dict = {}
        self.cursor = 0

    def check(self, ok: bool, label: str, detail=None) -> bool:
        self.checks.append((bool(ok), label, detail))
        return bool(ok)

    def run(self) -> list[tuple[bool, str, object]]:
        tid = self.doc["id"]
        for n, step in enumerate(self.doc["steps"]):
            kind = next(iter(step))
            label = f"{tid} step {n} {kind}"
            try:
                getattr(self, "_" + kind)(step[kind], label)
            except RPCError as exc:
                self.check(False, label, str(exc))
                break
            except KeyError as exc:
                self.check(False, label, f"unresolved placeholder {exc}")
                break
        sr = self.s.server_requests()
        self.check(not sr, f"{tid}: the server sent no request of its own (OI-038)", sr[:2])
        return self.checks

    # -- steps ---------------------------------------------------------------
    def _send(self, msg, label):
        msg = substitute(msg, self.ph)
        self.s.send(msg)

    def _sendRaw(self, raw, label):
        v = substitute(raw, self.ph)
        self.s.send_raw(v if isinstance(v, bytes) else v.encode("utf-8"))

    def _wait_match(self, pred, timeout):
        """Index and message of the first message at or after the cursor that satisfies pred."""
        end = time.monotonic() + timeout
        s = self.s
        with s._cv:
            while True:
                for i in range(self.cursor, len(s.messages)):
                    if pred(s.messages[i]):
                        return i, s.messages[i]
                if s.stdout_closed:
                    return -1, None
                left = end - time.monotonic()
                if left <= 0:
                    return -1, None
                s._cv.wait(min(left, 0.2))

    def _received(self) -> str:
        """The lines received so far with their arrival times, after a bounded grace period: a late reply (the
        environment) and a missing one (the product) are told apart in the failure text."""
        s = self.s
        time.sleep(2.0)
        with s._cv:
            t0 = s.arrived[0] if s.arrived else 0.0
            seen = [f"+{t - t0:.1f}s {ln[:160]!r}" for t, ln in zip(s.arrived, s.raw_lines)]
        return f"received after a 2 s grace ({len(seen)}): " + "; ".join(seen[-8:])

    def _expect(self, exp, label):
        if "id" in exp:
            rid = exp["id"]
            i, m = self._wait_match(lambda x: is_reply(x) and x.get("id") == rid and type(x.get("id")) is type(rid), self.timeout)
            if m is None:
                self.check(False, label, f"no reply with id {rid!r}; exit {self.s.proc.poll()}; {self._received()}")
                return
            self.cursor = i + 1
            self.matched_replies[json.dumps(rid)] = m
        else:
            method = exp["method"]
            i, m = self._wait_match(lambda x: is_notification(x) and x.get("method") == method, self.timeout)
            if m is None:
                self.check(False, label, f"no notification {method}")
                return
            self.cursor = i + 1
        problems = []
        if "result" in exp:
            problems += match(exp["result"], m["result"], "result") if "result" in m else ["result: the reply has no result"]
        if "errorCode" in exp:
            e = m.get("error")
            if not isinstance(e, dict):
                problems.append("error: the reply is not an error")
            elif e.get("code") != exp["errorCode"]:
                problems.append(f"error.code {e.get('code')!r} != {exp['errorCode']!r}")
        if "errorDataCode" in exp:
            e = m.get("error") or {}
            d = e.get("data") if isinstance(e, dict) else None
            got = d.get("code") if isinstance(d, dict) else None
            if got != exp["errorDataCode"]:
                problems.append(f"error.data.code {got!r} != {exp['errorDataCode']!r}")
        if "errorData" in exp:
            e = m.get("error") or {}
            problems += match(exp["errorData"], e.get("data") if isinstance(e, dict) else None, "error.data")
        self.check(not problems, label, problems or None)

    def _expectNone(self, exp, label):
        method = exp.get("method")
        time.sleep(exp["withinMillis"] / 1000)
        with self.s._cv:
            late = [m for m in self.s.messages[self.cursor:] if method is None or m.get("method") == method]
        self.check(not late, label, late[:2] or None)

    def _expectAbsent(self, exp, label):
        rid = exp["id"]
        m = self.matched_replies.get(json.dumps(rid))
        if m is None:
            _i, m = self.s.find_reply(rid)
        if m is None:
            self.check(False, label, f"no reply with id {rid!r} to inspect")
            return
        present = [d for d in exp["resultMembers"] if dotted_present(m.get("result"), d)]
        self.check(not present, label, f"present: {present}" if present else None)

    def _expectNoReply(self, exp, label):
        # a reply to this id may still be on its way: allow a short settle before concluding
        time.sleep(0.3)
        _i, m = self.s.find_reply(exp["id"])
        self.check(m is None, label, m)

