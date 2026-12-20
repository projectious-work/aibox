"""J-PV-18 (routes, headers, Host and cross-site checks of aibox-pdf-server) and J-PV-19 (behaviour over time)."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import time
from pathlib import Path

from .lib import (Box, T, canary_leaks, exe_of, free_port, journey, kill_all, pids_alive, pv, run, tree_files, wait_until, write)

NEVER = ("Access-Control-Allow-Origin", "Access-Control-Allow-Credentials", "Set-Cookie", "Server", "Strict-Transport-Security")


def pdf_bytes(size: int) -> bytes:
    head = b"%PDF-1.7\n"
    body = bytes((i * 7) % 251 for i in range(max(0, min(size, 4096) - len(head))))
    return (head + body)[:size]


class Srv:
    def __init__(self, t: T, root: Path, *, allowed: list[str] | None = None, strace: str | None = None, label: str = "srv"):
        self.t, self.root = t, root
        self.port = free_port()
        self.box = Box(t, label=label, seccomp=None)
        self.err = self.box.root / "server.err"
        self.trace = self.box.root / "strace.txt"
        argv = [exe_of(t, "aibox_pdf_server"), "serve", "--root", str(root), "--bind", "127.0.0.1", "--port", str(self.port)]
        for h in allowed or []:
            argv += ["--allowed-host", h]
        if strace:
            argv = [strace, "-f", "-qq", "-e", "trace=openat,open,creat,mkdir,mkdirat,unlink,unlinkat,rename,renameat,execve,socket,bind,connect,symlink,link,chmod,truncate", "-o", str(self.trace)] + argv
        self.proc = subprocess.Popen(argv, env=self.box.env(), cwd=str(self.box.ws), stdout=subprocess.DEVNULL, stderr=open(self.err, "wb"), start_new_session=True)
        self.up = wait_until(self._ping, 10)

    def _ping(self) -> bool:
        try:
            s = socket.create_connection(("127.0.0.1", self.port), timeout=0.5)
            s.close()
            return True
        except OSError:
            return False

    def server_pid(self) -> int:
        """The server process itself (a child of strace where strace is used)."""
        try:
            kids = [int(x) for x in Path(f"/proc/{self.proc.pid}/task/{self.proc.pid}/children").read_text().split()]
        except OSError:
            kids = []
        exe = os.path.basename(exe_of(self.t, "aibox_pdf_server"))
        for pid in [self.proc.pid, *kids]:
            try:
                if open(f"/proc/{pid}/comm").read().strip() == exe[:15]:
                    return pid
            except OSError:
                pass
        return self.proc.pid

    def stop(self, sig=signal.SIGTERM, wait: float = 12) -> int | None:
        if self.proc.poll() is None:
            try:
                os.kill(self.server_pid() if sig != signal.SIGKILL else self.proc.pid, sig)
            except OSError:
                pass
            try:
                self.proc.wait(wait)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, 9)
                self.proc.wait(5)
        return self.proc.returncode

    def kill(self) -> None:
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 9)
            except OSError:
                pass
            self.proc.wait(5)


def build_request(req: dict, port: int) -> bytes:
    target = req["target"]
    lines = [f"{req['method']} {target} HTTP/1.1"]
    heads = [list(h) for h in req.get("headers", [])]
    for k, v in heads:
        lines.append(f"{k}: {v}")
    body = b""
    if req.get("body"):
        body = b"hello"
        lines.append("Content-Length: 5")
    if not any(k.lower() == "connection" for k, _ in heads):
        lines.append("Connection: close")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body


def read_response(sock: socket.socket, *, head_only: bool = False, limit: float = 5.0, maxbody: int = 1 << 26, stop_after_headers: bool = False) -> dict:
    sock.settimeout(limit)
    buf = b""
    end = time.monotonic() + limit
    while b"\r\n\r\n" not in buf and time.monotonic() < end:
        try:
            ch = sock.recv(65536)
        except (socket.timeout, OSError):
            break
        if not ch:
            break
        buf += ch
    if b"\r\n\r\n" not in buf:
        return {"status": None, "headers": [], "body": b"", "raw": buf}
    head, _, rest = buf.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    m = re.match(r"HTTP/\d\.\d (\d{3})", lines[0])
    headers = [tuple(ln.split(":", 1)[0].strip() if i == 0 else ln.split(":", 1)[1].strip() for i in (0, 1)) for ln in lines[1:] if ":" in ln]
    out = {"status": int(m.group(1)) if m else None, "headers": headers, "body": rest, "raw": head}
    if stop_after_headers:
        return out
    hd = {k.lower(): v for k, v in headers}
    want = int(hd["content-length"]) if "content-length" in hd and not head_only else None
    while (want is None or len(out["body"]) < want) and not head_only and len(out["body"]) < maxbody and time.monotonic() < end + 30:
        try:
            ch = sock.recv(1 << 20)
        except (socket.timeout, OSError):
            break
        if not ch:
            break
        out["body"] += ch
    return out


def hget(resp: dict, name: str) -> list[str]:
    return [v for k, v in resp["headers"] if k.lower() == name.lower()]


def request(port: int, raw: bytes, *, head_only: bool = False, limit: float = 5.0) -> dict:
    s = socket.create_connection(("127.0.0.1", port), timeout=limit)
    try:
        s.sendall(raw)
        return read_response(s, head_only=head_only, limit=limit)
    finally:
        s.close()


def make_root(box: Box, cases_doc: dict, manifest_key: str | None = None) -> Path:
    root = box.root / ("cache" + (manifest_key or ""))
    for rel, spec in cases_doc["fs"].items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if spec["kind"] == "pdf":
            data = pdf_bytes(spec["size"])
            p.write_bytes(data)
            if spec["size"] > len(data):
                os.truncate(p, spec["size"])
        elif spec["kind"] == "nonpdf":
            p.write_bytes(b"hello-text\n"[: spec["size"]].ljust(spec["size"], b"."))
        elif spec["kind"] == "link-out":
            target = box.root / "outside-target.pdf"
            target.write_bytes(pdf_bytes(500))
            p.symlink_to(target)
    man = cases_doc["manifests"][manifest_key] if manifest_key else cases_doc["manifest"]
    write(root / "preview" / "documents.json", json.dumps(man))
    return root


@journey("J-PV-18", "offline", ["PV-170", "PV-175", "PV-176", "PV-177", "PV-180", "PV-182", "PV-183", "PV-184", "PV-185", "PV-232"])
def j18(t: T) -> None:
    c = pv(t)
    doc = c.fixture("server/cases.json")
    gold = c.fixture("server/cases.golden.json")
    box = Box(t, label="srvroots", seccomp=None)
    roots = {None: make_root(box, doc), "single": make_root(box, doc, "single")}
    t.eq(c.validate("preview-site", doc["manifest"]), [], "(fixture) the manifest validates against preview-site.schema.json", reqs="PV-180")
    groups: dict = {}
    for case in doc["cases"]:
        groups.setdefault((case.get("manifestKey"), tuple(case.get("allowedHosts", []))), []).append(case)
    fsnap = {k: tree_files(r) for k, r in roots.items()}
    for (mkey, allowed), cases in groups.items():
        srv = Srv(t, roots[mkey], allowed=list(allowed), label="srv18")
        try:
            if not t.check(srv.up, "the server starts and listens", reqs="PV-175"):
                continue
            for case in cases:
                with t.case(case["id"]):
                    held = []
                    for _ in range(case.get("openStreams", 0)):
                        s = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
                        s.sendall(b"GET /documents/overview/events HTTP/1.1\r\nHost: localhost\r\n\r\n")
                        held.append(s)
                        read_response(s, limit=3, stop_after_headers=True)
                    want = gold[case["id"]]
                    req = case["request"]
                    raw = build_request(req, srv.port)
                    is_events = want.get("type") == "text/event-stream"
                    s = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
                    s.sendall(raw)
                    resp = read_response(s, head_only=req["method"] == "HEAD", limit=4, stop_after_headers=is_events)
                    s.close()
                    for h in held:
                        h.close()
                    t.eq(resp["status"], want["status"], "status equals the golden", reqs=["PV-175", "PV-176"], actual=resp["status"])
                    ct = (hget(resp, "Content-Type") or [None])[0]
                    t.eq(ct, want["type"], "content type equals the golden", reqs="PV-175", actual=ct)
                    for k, v in want["headers"].items():
                        got = hget(resp, k)
                        t.eq(got, [v], f"header {k} equals the golden", reqs="PV-177", actual=got)
                    for k in NEVER:
                        t.eq(hget(resp, k), [], f"header {k} is never sent", reqs=["PV-177", "PV-184"])
                    if "body" in want and req["method"] != "HEAD":
                        try:
                            t.eq(json.loads(resp["body"]), want["body"], "the JSON body equals the golden", reqs="PV-177", actual=resp["body"][:100])
                        except ValueError:
                            t.check(False, "the body is JSON", reqs="PV-177", actual=resp["body"][:100])
                    view = want.get("view", "")
                    if req["method"] == "HEAD":
                        t.eq(resp["body"], b"", "HEAD has no body", reqs="PV-175")
                    elif view.startswith("pdf:"):
                        name = view.split(":", 1)[1]
                        pdf = (roots[mkey] / doc["manifest"]["documents"][[d["name"] for d in doc["manifest"]["documents"]].index(name)]["pdf"]).read_bytes()
                        rng = [v for k, v in req["headers"] if k.lower() == "range"]
                        if want["status"] == 206:
                            m = re.fullmatch(r"bytes=(\d+)-(\d+)", rng[0])
                            a, b = int(m.group(1)), int(m.group(2))
                            t.eq(resp["body"], pdf[a:b + 1], "a single range gives the requested bytes", reqs="PV-175")
                            t.eq(hget(resp, "Content-Range"), [f"bytes {a}-{b}/{len(pdf)}"], "with Content-Range", reqs="PV-175")
                        else:
                            t.eq(resp["body"], pdf, "the whole PDF is served", reqs="PV-175")
                    elif view.startswith(("viewer", "index")) and req["method"] != "HEAD":
                        html = resp["body"].decode("utf-8", "replace")
                        t.check(not re.search(r"(https?:)?//[A-Za-z0-9.-]+\.[a-z]{2,}", html), "the page loads nothing from another origin", reqs="PV-183", actual=html[:200])
                        if view.startswith("viewer"):
                            t.check("document.pdf" in html and "viewer.js" in html, "the viewer page frames document.pdf and loads the embedded script", reqs="PV-183", actual=html[:300])
                        else:
                            t.check("overview" in html or mkey is not None, "the index page names the documents", reqs="PV-175")
            # PV-176: nothing else of the cases above changed the tree
        finally:
            # The server writes a request's log line after the response has gone (the status and the byte count are known only then): a kill right
            # after the last response of the last group can come first (one run in six on an idle host: an empty log). The line is waited for, the
            # check below is unchanged (READINGS PV-R26).
            wait_until(lambda: srv.err.exists() and srv.err.stat().st_size > 0, 5)
            srv.kill()
        err = srv.err.read_text(errors="replace")
        lines = [ln for ln in err.splitlines() if ln.strip()]
        t.check(lines and all(re.fullmatch(r"[A-Z]+ \S{1,200} \d{3} \d+", ln) for ln in lines), "every log line is `<method> <path> <status> <bytes>`", reqs="PV-185", actual=lines[:3])
        t.check(not re.search(r"\?v=|\?q=|v=123|127\.0\.0\.1|evil|Sec-Fetch|Range", err), "the log holds no query, header or client address", reqs="PV-185", actual=re.findall(r".*(?:\?v=|\?q=|v=123|127\.0\.0\.1|evil|Sec-Fetch|Range).*", err)[:3])
    for k, r in roots.items():
        t.eq(tree_files(r), fsnap[k], "the served root is byte-identical after the requests (nothing created or modified)", reqs=["PV-179", "PV-182"])
    extra_cases(t, c, doc, roots)
    static_checks(t, c)


def extra_cases(t: T, c, doc, roots) -> None:
    srv = Srv(t, roots[None], label="srv18x")
    try:
        if not t.check(srv.up, "the server starts", reqs="PV-175"):
            return
        host = ("Host", "localhost")
        with t.case("hostile requests beyond the fixture"):
            canary = (t.tools.canaries or ["x"])[0]
            cases = {
                "long header": (b"GET /health HTTP/1.1\r\nHost: localhost\r\nX-Long: " + b"a" * 9000 + b"\r\n\r\n", {400, 431, None}),
                "canary in query and header": (f"GET /health?q={canary} HTTP/1.1\r\nHost: localhost\r\nX-Canary: {canary}\r\nConnection: close\r\n\r\n".encode(), {200}),
                "absolute-form target": (b"GET http://evil.example/health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n", {400}),
                "host with userinfo": (b"GET /health HTTP/1.1\r\nHost: localhost@evil.example\r\nConnection: close\r\n\r\n", {400, 403}),
                "rebinding name": (b"GET /health HTTP/1.1\r\nHost: localhost.evil.example\r\nConnection: close\r\n\r\n", {403}),
                "dot segment encoded": (b"GET /documents/overview/%2e%2e/ HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n", {400}),
                "encoded backslash": (b"GET /documents/over%5Cview/ HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n", {400}),
                "transfer-encoding": (b"GET /health HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n", {400}),
                "NUL byte raw": (b"GET /health\x00x HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n", {400}),
                "cross-site on events": (b"GET /events HTTP/1.1\r\nHost: localhost\r\nSec-Fetch-Site: cross-site\r\nConnection: close\r\n\r\n", {403}),
                "cross-site wins over method": (b"DELETE /health HTTP/1.1\r\nHost: localhost\r\nSec-Fetch-Site: same-site\r\nConnection: close\r\n\r\n", {403}),
                "host check wins over cross-site": (b"GET /health HTTP/1.1\r\nHost: evil.example\r\nSec-Fetch-Site: cross-site\r\nConnection: close\r\n\r\n", {403}),
            }
            for label, (raw, ok) in cases.items():
                with t.case(label):
                    resp = request(srv.port, raw)
                    t.check(resp["status"] in ok, f"status is one of {sorted(x for x in ok if x)}", reqs=["PV-175", "PV-176"], actual=resp["status"])
                    if label == "host check wins over cross-site":
                        t.eq(json.loads(resp["body"] or b"{}").get("error"), "host_not_allowed", "the Host check comes before the cross-site refusal", reqs="PV-176")
                    if label == "cross-site wins over method":
                        t.eq(json.loads(resp["body"] or b"{}").get("error"), "cross_site_refused", "the cross-site refusal comes before the method check", reqs="PV-176")
            r = request(srv.port, b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            t.eq(r["status"], 200, "the server still answers after the hostile requests", reqs="PV-175")
            t.eq(hget(r, "Set-Cookie"), [], "no cookie is ever set", reqs="PV-184")
        with t.case("assets"):
            for path, ctype in (("/assets/viewer.js", "text/javascript; charset=utf-8"), ("/assets/viewer.css", "text/css; charset=utf-8")):
                r = request(srv.port, f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
                t.check(r["status"] == 200 and (hget(r, "Content-Type") or [""])[0] == ctype and len(r["body"]) <= 4096, f"{path}: 200, {ctype}, at most 4096 bytes", reqs=["PV-175", "PV-183"], actual=(r["status"], len(r["body"])))
                body = r["body"].decode("utf-8", "replace")
                t.check(not re.search(r"https?://|//[a-z0-9.-]+\.[a-z]", body), "loads nothing from another origin", reqs="PV-183")
                if path.endswith(".js"):
                    t.check("EventSource" in body and "events" in body and "document.pdf" in body, "the script reloads the framed PDF on each event", reqs="PV-183", actual=body[:200])
    finally:
        srv.kill()


def static_checks(t: T, c) -> None:
    # the process tree of a running server stays empty and it holds no file open for writing (PV-182)
    box = Box(t, label="srvproc", seccomp=None)
    doc = c.fixture("server/cases.json")
    root = make_root(box, doc)
    srv = Srv(t, root, label="srv18p")
    try:
        if not t.check(srv.up, "the server starts", reqs="PV-182"):
            return
        for target in ("/", "/health", "/documents/overview/", "/documents/overview/document.pdf", "/document.pdf", "/documents/nope/", "/x"):
            for m in ("GET", "POST"):
                request(srv.port, f"{m} {target} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
        if not t.check(srv.proc.poll() is None, "the server is still running after the requests of every route and method", reqs="PV-182",
                       actual=(srv.proc.returncode, srv.err.read_text(errors="replace")[-600:])):
            return
        pid = srv.server_pid()
        kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split() if Path(f"/proc/{pid}/task/{pid}/children").exists() else []
        t.eq(kids, [], "no route starts a process (the process tree of the server stays empty)", reqs="PV-182")
        bad = []
        try:
            fds = sorted(Path(f"/proc/{pid}/fdinfo").iterdir())
        except FileNotFoundError:
            t.check(False, "the server process is still there to be inspected", reqs="PV-182", actual=(pid, srv.proc.poll(), srv.err.read_text(errors="replace")[-800:]))
            return
        for fd in fds:
            try:
                flags = int(re.search(r"flags:\s*(\d+)", fd.read_text()).group(1), 8)
                tgt = os.readlink(f"/proc/{pid}/fd/{fd.name}")
            except (OSError, AttributeError):
                continue
            if fd.name in ("0", "1", "2"):      # the standard streams were opened by the harness (the log is a file it gave to standard error)
                continue
            if tgt.startswith("/") and not tgt.startswith("/dev/") and (flags & 3) != 0:
                bad.append(tgt)
        t.eq(bad, [], "the server holds no file open for writing", reqs=["PV-179", "PV-182"])
    finally:
        srv.kill()


# ------------------------------------------------------------------------------------------------------ J-PV-19

def revision_of(p: Path) -> int:
    if not p.exists():
        return 0
    st = p.stat()
    return (st.st_mtime_ns ^ (st.st_size << 17)) & ((1 << 53) - 1)


class Stream:
    def __init__(self, port: int, path: str = "/documents/doc/events"):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.s.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
        self.buf = b""
        self.t0 = time.monotonic()

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        self.s.settimeout(0.2)
        while time.monotonic() < end:
            try:
                ch = self.s.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not ch:
                break
            self.buf += ch

    def events(self) -> list[str]:
        txt = self.buf.decode("utf-8", "replace").split("\r\n\r\n", 1)[-1]
        return [m for m in re.findall(r"event: revision\ndata: (\d+)", txt.replace("\r\n", "\n"))]


@journey("J-PV-19", "offline", ["PV-178", "PV-179", "PV-181", "PV-182", "PV-186", "PV-236"])
def j19(t: T) -> None:
    c = pv(t)
    box = Box(t, label="srv19", seccomp=None)
    root = box.root / "cache"
    pdf = root / "doc" / "doc.pdf"
    write(root / "preview" / "documents.json", json.dumps({"schemaVersion": "aibox.preview-site/v1", "preferred": "doc", "documents": [{"name": "doc", "pdf": "doc/doc.pdf"}]}))
    write(pdf, pdf_bytes(3000))
    snap = tree_files(root)
    srv = Srv(t, root, strace=t.tools.strace, label="srv19s")
    try:
        if not t.check(srv.up, "the server starts", reqs="PV-181"):
            return
        with t.case("revision events"):
            st = Stream(srv.port)
            st.pump(1.2)
            base = st.events()
            t.check(len(base) <= 1, "at most the initial revision is announced", reqs="PV-181", actual=base)
            first = len(base)
            # a PDF being written: changes every 100 ms for 1.2 s, never stable for two polls of 250 ms
            for i in range(12):
                with open(pdf, "ab") as fh:
                    fh.write(b"%" * 50)
                st.pump(0.1)
            t.eq(len(st.events()), first, "a PDF that is being written is never announced", reqs="PV-181", actual=st.events())
            st.pump(1.6)
            ev = st.events()
            t.eq(len(ev), first + 1, "the revision is announced once after two stable polls", reqs="PV-181", actual=ev)
            if len(ev) > first:
                t.eq(int(ev[-1]), revision_of(pdf), "the revision is (mtime_ns XOR (size << 17)) AND (2^53 - 1)", reqs="PV-181", actual=(ev[-1], revision_of(pdf)))
            tmp = pdf.with_name("new.pdf")
            tmp.write_bytes(pdf_bytes(5000))
            os.replace(tmp, pdf)
            st.pump(1.6)
            ev2 = st.events()
            t.eq(len(ev2), first + 2, "a replaced PDF is announced", reqs="PV-181", actual=ev2)
            pdf.unlink()
            st.pump(1.6)
            ev3 = st.events()
            t.check(len(ev3) == first + 3 and int(ev3[-1]) == 0, "a deleted PDF is announced with revision 0", reqs="PV-181", actual=ev3)
            write(pdf, pdf_bytes(3000))
            st.pump(1.0)
            # keepalive every 15 s (real clock)
            st.pump(max(0.0, 16.5 - (time.monotonic() - st.t0)))
            t.check(": keepalive" in st.buf.decode("utf-8", "replace"), "a keepalive comment appears every 15 seconds", reqs="PV-181", actual=st.buf[-120:])
            st.s.close()
        with t.case("33 streams"):
            held, last = [], None
            for i in range(33):
                s = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
                s.sendall(b"GET /documents/doc/events HTTP/1.1\r\nHost: localhost\r\n\r\n")
                r = read_response(s, limit=3, stop_after_headers=True)
                if i < 32:
                    held.append(s)
                    if i in (0, 31):
                        t.eq(r["status"], 200, f"stream {i + 1} is accepted", reqs="PV-178")
                else:
                    last = r
                    s.settimeout(2)
                    try:
                        r["body"] += s.recv(4096)
                    except OSError:
                        pass
                    s.close()
            t.eq(last["status"], 503, "the 33rd stream gets 503", reqs="PV-178")
            t.check(b"too_many_streams" in last["body"], "with too_many_streams", reqs="PV-178", actual=last["body"][:80])
            for s in held:
                s.close()
        with t.case("connection flood and header timeout"):
            socks = []
            for _ in range(200):
                try:
                    socks.append(socket.create_connection(("127.0.0.1", srv.port), timeout=3))
                except OSError:
                    break
            time.sleep(1.5)
            closed = 0
            for s in socks:
                s.settimeout(0.05)
                try:
                    if s.recv(1) == b"":
                        closed += 1
                except socket.timeout:
                    pass
                except OSError:
                    closed += 1
            t.check(closed >= len(socks) - 128, "connections beyond the limit of 128 are closed", reqs="PV-178", actual=(closed, len(socks)))
            end = time.monotonic() + 14
            while time.monotonic() < end:
                alive = 0
                for s in socks:
                    s.settimeout(0.01)
                    try:
                        if s.recv(1) != b"":
                            alive += 1
                        # data would be an unexpected reply
                    except socket.timeout:
                        alive += 1
                    except OSError:
                        pass
                if alive == 0:
                    break
                time.sleep(0.5)
            t.eq(alive, 0, "idle connections are closed by the header read timeout of 10 seconds", reqs="PV-178")
            for s in socks:
                s.close()
            r = request(srv.port, b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            t.eq(r["status"], 200, "the server still answers after the flood", reqs="PV-178")
        with t.case("healthcheck"):
            rr = run([exe_of(t, "aibox_pdf_server"), "healthcheck", "--port", str(srv.port)], env=box.env(), cwd=box.ws, timeout=15)
            t.eq(rr.exit, 0, "healthcheck exits 0 against a running server", reqs="PV-186", result=rr)
        with t.case("SIGTERM with an open stream and an in-flight download"):
            big = root / "doc" / "doc.pdf"
            write(big, pdf_bytes(4096))
            os.truncate(big, 30 * 1024 * 1024)
            time.sleep(1.2)
            st = Stream(srv.port)
            st.pump(0.5)
            s = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
            s.sendall(b"GET /documents/doc/document.pdf HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            first = read_response(s, limit=5, stop_after_headers=True)
            want = os.path.getsize(big)
            t0 = time.monotonic()
            srv_pid = srv.server_pid()
            os.kill(srv_pid, signal.SIGTERM)
            got = len(first["body"])
            s.settimeout(5)
            while got < want and time.monotonic() - t0 < 8:
                try:
                    ch = s.recv(1 << 20)
                except (socket.timeout, OSError):
                    break
                if not ch:
                    break
                got += len(ch)
            st.pump(1.0)
            try:
                srv.proc.wait(8)
            except subprocess.TimeoutExpired:
                pass
            t.check(srv.proc.poll() is not None and time.monotonic() - t0 <= 6, "the server exits within 5 seconds of SIGTERM", reqs="PV-186", actual=srv.proc.poll())
            t.eq(srv.proc.returncode, 0, "exit status 0", reqs="PV-186")
            t.eq(got, want, "the in-flight download is finished", reqs="PV-186")
            t.check("event: stopping" in st.buf.decode("utf-8", "replace"), "event streams receive `event: stopping`", reqs="PV-186", actual=st.buf[-100:])
            s.close()
            st.s.close()
            os.truncate(big, 4096)
        rr = run([exe_of(t, "aibox_pdf_server"), "healthcheck", "--port", str(srv.port)], env=box.env(), cwd=box.ws, timeout=15)
        t.eq(rr.exit, 1, "healthcheck exits 1 against a stopped server", reqs="PV-186", result=rr)
        body = srv.trace.read_text(errors="replace") if srv.trace.exists() else None
        if body is None:
            t.missing("the strace trace of the server", "strace is required for PV-179/PV-182", "PV-179")
        else:
            writes = [ln for ln in body.splitlines() if re.search(r'O_(WRONLY|RDWR|CREAT|TRUNC)', ln) and "= -1" not in ln]
            t.eq(writes, [], "the server opened no file for writing", reqs=["PV-179", "PV-182"], actual=writes[:3])
            bad = [ln for ln in body.splitlines() if re.search(r"\b(execve|mkdir|mkdirat|unlink|unlinkat|rename|renameat|symlink|link|chmod|truncate)\(", ln) and "= -1" not in ln and "execve(\"" + exe_of(t, "aibox_pdf_server") not in ln]
            t.eq(bad, [], "the server created, removed or executed nothing", reqs=["PV-179", "PV-182"], actual=bad[:3])
            socks = [ln for ln in body.splitlines() if re.search(r"\bsocket\(", ln)]
            t.check(len(socks) >= 1, "(trace sanity) the listening socket was created", reqs="PV-179")
            conns = [ln for ln in body.splitlines() if re.search(r"\bconnect\(", ln) and "= -1" not in ln and "AF_UNIX" not in ln]
            t.eq(conns, [], "the server makes no outbound connection", reqs="PV-183", actual=conns[:3])
    finally:
        srv.kill()
    # entries that leave the root are served as not_built and never read
    with t.case("manifest entries that leave the root"):
        b2 = Box(t, label="srv19esc", seccomp=None)
        root2 = b2.root / "cache"
        outside = b2.root / "x"
        write(outside / "esc.pdf", pdf_bytes(500))
        write(root2 / "preview" / "documents.json", json.dumps({"schemaVersion": "aibox.preview-site/v1", "preferred": "esc",
              "documents": [{"name": "esc", "pdf": "../x/esc.pdf"}, {"name": "abs", "pdf": str(outside / "esc.pdf")}, {"name": "ok", "pdf": "ok/ok.pdf"}]}))
        write(root2 / "ok" / "ok.pdf", pdf_bytes(300))
        s2 = Srv(t, root2, strace=t.tools.strace, label="srv19e")
        try:
            if t.check(s2.up, "the server starts with such a manifest", reqs="PV-179"):
                for name in ("esc", "abs"):
                    r = request(s2.port, f"GET /documents/{name}/document.pdf HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
                    t.check(r["status"] == 404 and b"not_built" in r["body"], f"{name}: 404 not_built", reqs="PV-179", actual=(r["status"], r["body"][:60]))
                r = request(s2.port, b"GET /documents/ok/document.pdf HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
                t.eq(r["status"], 200, "a valid entry is still served", reqs="PV-179")
        finally:
            s2.stop(wait=8)
            s2.kill()
        if s2.trace.exists():
            opened = [ln for ln in s2.trace.read_text(errors="replace").splitlines() if "esc.pdf" in ln and re.search(r"open(at)?\(", ln)]
            t.eq(opened, [], "the file outside the root was never opened", reqs="PV-179", actual=opened[:2])
        else:
            t.missing("the strace trace of the server", "strace is required to show that nothing outside the root is read", "PV-179")
