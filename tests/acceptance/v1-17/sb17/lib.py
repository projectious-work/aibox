"""Shared plumbing of the V1-17 suite (harness-sidebar@v2): contract access, the reference model, the sandbox with its stub tmux,
the process runner with a pseudo-terminal, canary scanning and the journey registry.  Standard library only.  The journey framework
(`T`, `Result`, `run`, the JSON-Schema validator) of the V1-11 suite is imported, not copied."""
from __future__ import annotations

import base64
import contextlib
import json
import os
import pty
import re
import select
import shutil
import signal
import stat
import sys
import termios
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUITE = Path(__file__).resolve().parent.parent
REPO = SUITE.parent.parent.parent
V111 = SUITE.parent / "v1-11"
for _p in (str(V111),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tw11 import schema as jschema  # noqa: E402
from tw11.core import (ABSENT, InfrastructureError, Journey, MissingInput, Result, T, Tools, canon, jeq, new_canary, run,  # noqa: E402,F401
                       run_journey, sha256_bytes, sha256_file, tree_files, write)

SPEC_REL = "docs/specs/harness-sidebar/v2"
SPEC_ID = "harness-sidebar@v2"
NOW = 1796000000
TMUX_VERSION = "3.5a"
SEAM = {"marker": "AIBOX_TEST_SB_MARKER_ROOT", "now": "AIBOX_TEST_SB_NOW", "tmux": "AIBOX_TEST_SB_TMUX", "trace": "AIBOX_TEST_SB_TRACE",
        "proc": "AIBOX_TEST_SB_PROC_ROOT"}
FEATURE_VERSION = "1.0.0"
SYSTEM_TOOLS = ["sh", "bash", "env", "cat", "sleep", "true", "false", "dirname", "basename", "sed", "grep", "uname", "id", "stty", "mkdir", "rm",
                "ls", "head", "tail", "touch", "chmod", "printf", "date", "tr", "python3", "cp", "mv", "find", "kill", "sort", "wc", "stat",
                "sha256sum", "cut", "tmux", "git", "dpkg", "tar", "unshare", "strace", "yes", "tee", "ps", "seq", "timeout"]


@dataclass
class SbTools(Tools):  # noqa: F811 - the V1-11 Tools plus the products of this suite
    sidebar: str | None = None
    sidebar_release: str | None = None
    go: str | None = None
    strace: str | None = None
    uv: str | None = None


# ----------------------------------------------------------------------------------------------- contract and reference model
sys.path.insert(0, str(REPO / "scripts" / "spec"))
import harness_sidebar_reference as ref  # noqa: E402

I = ref.load()
FX = REPO / SPEC_REL / "fixtures"


def fx(rel: str) -> Any:
    return json.loads((FX / rel).read_text(encoding="utf-8"))


def schema_errors(name: str, doc: Any, repo: Path = REPO, limit: int = 4) -> list[str]:
    s = json.loads((repo / SPEC_REL / "schemas" / f"{name}.schema.json").read_text())
    return jschema.validate(doc, s, repo)[:limit]


def pins_doc(spec: Any) -> dict:
    """A pins.json (schemas/pins.schema.json) from a reference-model pins value: a status string or {verifiedVersion, metrics}."""
    chk = fx("delivery/pins.draft.json")["sources"][0]["check"]
    if isinstance(spec, str):
        ver = ref.VERIFIED_DEFAULT if spec == "verified" else None
        m = {n: spec for n in ("context", "fiveHour", "weekly")}
    else:
        ver, m = spec.get("verifiedVersion"), {n: spec["metrics"].get(n, "unverified") for n in ("context", "fiveHour", "weekly")}
    return {"schemaVersion": "aibox.sidebar-pins/v1", "sources": [{"name": "claude-statusline", "kind": "provider-source", "harness": "claude",
                                                                   "verifiedVersion": ver, "metrics": m, "check": chk}]}


def listing_text(rows: list[dict]) -> str:
    names = I["tmux"]["listPanes"]["fields"]
    out = []
    for r in rows:
        f = []
        for n in names:
            v = r.get(n, "")
            f.append(str(v))
        out.append("\t".join(f))
    return "\n".join(out) + ("\n" if out else "")


def row(pane: str = "%1", window: str = "@1", ww: int = 120, wh: int = 40, pid: int = 4242, command: str = "claude", role: str = "harness",
        harness: str = "claude", state: str = "working", updated: Any = NOW - 5, agent: str = "", message: str = "", dead: int = 0) -> dict:
    return {"paneId": pane, "windowId": window, "windowWidth": ww, "windowHeight": wh, "serverPid": pid, "dead": dead, "command": command,
            "role": role, "harness": harness, "attentionState": state, "updated": str(updated), "agent": agent, "message": message}


def strip_sgr(s: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


def canary_forms(canaries: list[str]) -> list[bytes]:
    out = []
    for c in canaries:
        b = c.encode()
        out += [b, base64.b64encode(b), base64.b64encode(b).rstrip(b"="), base64.urlsafe_b64encode(b), b.hex().encode(), b.hex().upper().encode()]
        for off in (1, 2):  # base64 at the other alignments
            out.append(base64.b64encode(b"x" * off + b)[4:].rstrip(b"="))
    return out


def scan_dir(root: Path, forms: list[bytes], names: tuple[str, ...] = ()) -> list[str]:
    hits = []
    for dp, _d, files in os.walk(root):
        for f in files:
            p = Path(dp) / f
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            for form in forms:
                if form and form in data:
                    hits.append(f"{p.relative_to(root)}: canary")
                    break
            for n in names:
                if n.encode() in data and "records" in str(p):
                    hits.append(f"{p.relative_to(root)}: {n}")
    return hits


# ----------------------------------------------------------------------------------------------- the stub tmux
STUB = r'''#!{python}
# stub tmux of the V1-17 suite: answers from files of $SBSTUB_DIR and records its argv.
import json, os, sys, time
d = os.environ.get("SBSTUB_DIR", "")
argv = sys.argv[1:]
def f(n, default=""):
    try:
        return open(os.path.join(d, n), encoding="utf-8", errors="surrogateescape").read()
    except OSError:
        return default
if d:
    with open(os.path.join(d, "calls.jsonl"), "a") as fh:
        fh.write(json.dumps({{"argv": argv, "t": time.time(), "no_color": os.environ.get("NO_COLOR")}}) + "\n")
i = 0
while i < len(argv) and argv[i].startswith("-") and argv[i] != "--":
    i += 2 if argv[i] in ("-S", "-L", "-f", "-T", "-c") else 1
cmd, rest = (argv[i], argv[i + 1:]) if i < len(argv) else ("", [])
if os.path.exists(os.path.join(d, "hang")):
    time.sleep(float(f("hang", "30") or 30))
if os.path.exists(os.path.join(d, "fail")):
    sys.stderr.write("no server running on /tmp/tmux-0/default\n"); sys.exit(1)
w = lambda s: sys.stdout.buffer.write(s.encode("utf-8", "surrogateescape"))
if cmd == "list-panes":
    n = os.path.join(d, "list-count")
    k = int(f("list-count", "0") or 0) + 1
    open(n, "w").write(str(k))
    after = f("fail-after-list")
    if after and k > int(after):
        sys.stderr.write("no server running\n"); sys.exit(1)
    w(f("listing.txt"))
elif cmd == "display-message":
    fmt = rest[-1] if rest else ""
    vals = json.loads(f("display.json", "{{}}") or "{{}}")
    import re
    w(re.sub(r"#\{{([a-z_]+)\}}", lambda m: str(vals.get(m.group(1), "")), fmt) + "\n")
elif cmd == "show-options":
    opts = json.loads(f("options.json", "{{}}") or "{{}}")
    name = [a for a in rest if a.startswith("@aibox")]
    if name and name[0] in opts:
        w((opts[name[0]] + "\n") if any(a.startswith("-") and not a.startswith("--") and "v" in a[1:] for a in rest) else f"{{name[0]}} {{opts[name[0]]}}\n")
    elif not name:
        w("".join(f"{{k}} {{v}}\n" for k, v in opts.items()))
elif cmd == "list-keys":
    w(f("list-keys.txt"))
elif cmd == "set-option":
    names = [a for a in rest if a.startswith("@")]
    if "@aibox_sidebar_state" in rest:
        opts = json.loads(f("options.json", "{{}}") or "{{}}")
        opts["@aibox_sidebar_state"] = rest[-1]
        open(os.path.join(d, "options.json"), "w").write(json.dumps(opts))
elif cmd == "split-window":
    w(f("new-pane", "%99") + "\n")
'''


def forbidden_tmux() -> list[str]:
    return I["tmux"]["forbiddenCommands"]


def tmux_cmd(argv: list[str]) -> str:
    i = 0
    while i < len(argv) and argv[i].startswith("-") and argv[i] != "--":
        i += 2 if argv[i] in ("-S", "-L", "-f", "-T", "-c") else 1
    return argv[i] if i < len(argv) else ""


def tmux_flags(argv: list[str]) -> list[str]:
    """The global flags that precede the command of a tmux call (tmux.clientFlags is among them)."""
    out, i = [], 0
    while i < len(argv) and argv[i].startswith("-") and argv[i] != "--":
        out.append(argv[i])
        i += 2 if argv[i] in ("-S", "-L", "-f", "-T", "-c") else 1
    return out


def opt_value(argv: list[str], flag: str) -> str | None:
    for i, a in enumerate(argv[:-1]):
        if a == flag:
            return argv[i + 1]
    return None


# ----------------------------------------------------------------------------------------------- the sandbox
class Box:
    """A temporary home H, a marker root, a stub tmux and the product under test."""

    def __init__(self, t: T, *, terminal: bool = True, sidebar_marker: bool = True, pins: Any = "verified", now: int | None = NOW,
                 release: bool = False, term: str | None = "xterm-256color", stub: bool = True):
        self.t, self.tools = t, t.tools
        self.exe = (self.tools.sidebar_release if release else self.tools.sidebar)
        if not self.exe:
            raise MissingInput("--aibox-sidebar-release" if release else "--aibox-sidebar",
                               "the " + ("release" if release else "sbtest") + " build of aibox-sidebar is not given")
        self.root = t.tmp("box")
        self.home = self.root / "home"
        self.state = self.home / ".local" / "state"
        self.config = self.home / ".config"
        self.records = self.state / "aibox" / "sidebar"
        self.logfile = self.state / "aibox" / "logs" / "sidebar.log"
        self.marker = self.root / "marker"
        self.project = self.root / "project"
        self.stubdir = self.root / "stub"
        self.bin = self.root / "bin"
        self.sysbin = self.root / "sysbin"
        self.trace = self.root / "trace.jsonl"
        self.now, self.term, self.release = now, term, release
        self.extra: dict[str, str | None] = {}
        for d in (self.home, self.state, self.config, self.project / ".devcontainer", self.stubdir, self.bin, self.sysbin, self.marker):
            d.mkdir(parents=True, exist_ok=True)
        for n in SYSTEM_TOOLS:
            p = shutil.which(n)
            if p and not (self.sysbin / n).exists():
                (self.sysbin / n).symlink_to(p)
        if stub:
            write(self.bin / "tmux-stub", STUB.format(python=sys.executable), 0o755)
        self.definition = self.project / ".devcontainer" / "devcontainer.json"
        self.write_definition(None)
        self.set_marker(terminal=terminal, sidebar=sidebar_marker)
        self.set_pins(pins)
        self.set_listing([])
        self.t.cleanup_hooks = getattr(self.t, "cleanup_hooks", [])
        self.t.cleanup_hooks.append(self.invariants)

    # --- installed state
    def set_marker(self, *, terminal: bool = True, sidebar: bool = True) -> None:
        for n in ("terminal", "sidebar"):
            shutil.rmtree(self.marker / n, ignore_errors=True)
        if terminal:
            write(self.marker / "terminal" / "feature.json", json.dumps({"featureVersion": "1.0.0", "configPath": str(self.definition),
                  "assetRoot": "/usr/local/share/aibox/1.0.0/terminal/", "items": []}))
        if sidebar:
            write(self.marker / "sidebar" / "feature.json", json.dumps({"featureVersion": FEATURE_VERSION, "assetRoot": "/usr/local/share/aibox/1.0.0/sidebar/",
                  "items": [{"name": "aibox-sidebar", "kind": "built", "value": "1.0.0", "sha256": "a" * 64},
                            {"name": "claude-statusline", "kind": "provider-source", "value": None}]}))

    def set_pins(self, spec: Any) -> None:
        doc = spec if isinstance(spec, dict) and "schemaVersion" in spec else pins_doc(spec)
        write(self.marker / FEATURE_VERSION / "sidebar" / "pins.json", json.dumps(doc, indent=2))
        shutil.copyfile(FX / "snippet" / "sidebar.tmux.conf", self.marker / "sidebar" / "sidebar.tmux.conf") if (self.marker / "sidebar").exists() else None

    def write_definition(self, section: Any, raw: str | None = None, extra: dict | None = None) -> Path:
        if raw is None:
            d: dict = {"name": "demo", "image": "debian:13"}
            if section is not None:
                d["customizations"] = {"aibox": {"workspace": {"sidebar": section}}}
            d.update(extra or {})
            raw = json.dumps(d, indent=2)
        write(self.definition, raw)
        return self.definition

    def enable(self, **kw) -> None:
        self.write_definition({"enabled": True, **kw})

    # --- stub tmux
    def set_listing(self, rows: list[dict] | str) -> None:
        write(self.stubdir / "listing.txt", rows if isinstance(rows, str) else listing_text(rows))

    def stub_set(self, name: str, content: str | None) -> None:
        p = self.stubdir / name
        if content is None:
            p.unlink(missing_ok=True)
        else:
            write(p, content)

    def set_state_option(self, value: str | None) -> None:
        write(self.stubdir / "options.json", json.dumps({} if value is None else {"@aibox_sidebar_state": value}))

    def display(self, **kw) -> None:
        write(self.stubdir / "display.json", json.dumps(kw))

    def calls(self) -> list[list[str]]:
        p = self.stubdir / "calls.jsonl"
        if not p.exists():
            return []
        return [json.loads(x)["argv"] for x in p.read_text().splitlines() if x.strip()]

    def clear_calls(self) -> None:
        self._scan(self.calls())
        (self.stubdir / "calls.jsonl").unlink(missing_ok=True)

    # R-INVARIANT-WRITES (priority of the owner's request): in every journey, whatever the journey looks at, the product's tmux calls write only what SB-002
    # allows: the session option @aibox_sidebar_state, the option @aibox_role=sidebar of the pane it just created, and -e NO_COLOR=... of that pane. Never an
    # attention option, never a global option, a title or a name.
    def _scan(self, argvs: list[list[str]]) -> None:
        bad = getattr(self, "violations", None)
        if bad is None:
            bad = self.violations = []
        for a in argvs:
            cmd = tmux_cmd(a)
            rest = a[a.index(cmd) + 1:] if cmd in a else []
            if cmd == "set-option":
                names = [x for x in rest if re.match(r"@[A-Za-z_]", x)]  # an option name; a window id such as @1 is a target
                flags = [x for x in rest if x.startswith("-")]
                ok = (names == ["@aibox_sidebar_state"] and "-g" not in flags and "-w" not in flags and "-s" not in flags and "-p" not in flags) or \
                     (names == ["@aibox_role"] and "-p" in flags and rest[-1:] == ["sidebar"])
                if not ok:
                    bad.append(a)
            elif cmd in ("rename-window", "rename-session", "set-environment", "set-hook", "bind-key", "send-keys", "respawn-pane", "move-pane", "swap-pane", "select-layout", "new-window"):
                bad.append(a)
            elif cmd == "select-pane" and any(x in ("-T", "-P", "-m", "-M", "-e", "-d") for x in rest):
                bad.append(a)
            elif cmd == "split-window":
                envs = [rest[i + 1] for i, x in enumerate(rest[:-1]) if x == "-e"]
                if any(not e.startswith("NO_COLOR=") for e in envs):
                    bad.append(a)

    def invariants(self) -> None:
        self._scan(self.calls())
        self._scan([x["argv"] for x in self.trace_lines() if isinstance(x.get("argv"), list)])
        seen = sorted({" ".join(a) for a in getattr(self, "violations", [])})
        if seen or getattr(self, "violations", None) is not None:
            self.t.check(not seen, "the product wrote only its own options (@aibox_sidebar_state, @aibox_role of its pane) and set no title, name, hook, key or global", reqs="SB-002", actual=seen[:3])

    def mutating_calls(self) -> list[list[str]]:
        return [c for c in self.calls() if tmux_cmd(c) in ("set-option", "split-window", "resize-pane", "kill-pane", "select-pane", "select-window")]

    def trace_lines(self) -> list[dict]:
        if not self.trace.exists():
            return []
        out = []
        for ln in self.trace.read_text(errors="replace").splitlines():
            with contextlib.suppress(ValueError):
                v = json.loads(ln)
                if isinstance(v, dict):
                    out.append(v)
        return out

    # --- records
    def put_record(self, name: str, rec: Any, raw: bool = False) -> Path:
        self.records.parent.mkdir(parents=True, exist_ok=True)
        self.records.mkdir(mode=0o700, parents=True, exist_ok=True)
        p = self.records / name
        write(p, rec if raw else json.dumps(rec), 0o600)
        return p

    @staticmethod
    def record_name(key: str) -> str:
        kind, _, ident = key.partition("/")
        return f"session-{ident.lstrip('%')}.json" if kind == "session" else f"account-{ident}.json"

    def put_keyed(self, recs: dict) -> None:
        for k, v in recs.items():
            self.put_record(self.record_name(k), v)

    def read_records(self) -> dict[str, Any]:
        out = {}
        if self.records.is_dir():
            for p in sorted(self.records.iterdir()):
                out[p.name] = p
        return out

    def log_events(self) -> list[dict]:
        out = []
        for p in sorted(self.logfile.parent.glob("sidebar.log*")) if self.logfile.parent.is_dir() else []:
            for ln in p.read_text(errors="replace").splitlines():
                with contextlib.suppress(ValueError):
                    out.append(json.loads(ln))
        return out

    # --- running
    def env(self, extra: dict | None = None, seams: bool = True, stub: bool = True) -> dict[str, str]:
        e = {"PATH": f"{self.bin}:{self.sysbin}", "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.config), "XDG_STATE_HOME": str(self.state),
             "LC_ALL": "C", "SHELL": "/bin/sh"}
        if self.term:
            e["TERM"] = self.term
        if seams and not self.release:
            e[SEAM["marker"]] = str(self.marker)
            if self.now is not None:
                e[SEAM["now"]] = str(self.now)
            e[SEAM["trace"]] = str(self.trace)
            if stub:
                e[SEAM["tmux"]] = str(self.bin / "tmux-stub")
        if stub:
            e["SBSTUB_DIR"] = str(self.stubdir)
        for k in ("SBSTANDIN_BREAK", "SBFAKE_STRACE_OUT"):  # only the stand-in of the self-tests reads these; a real product ignores them
            if os.environ.get(k):
                e[k] = os.environ[k]
        e.update({k: v for k, v in self.extra.items() if v is not None})
        for k, v in (extra or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return e

    def run(self, args: list[str], *, stdin: bytes | None = None, extra: dict | None = None, timeout: float = 30, stub: bool = True) -> Result:
        return run([self.exe, *args], env=self.env(extra, stub=stub), cwd=self.project, stdin=stdin, timeout=timeout)

    def once(self, *args: str, **kw) -> Result:
        return self.run(["once", "--format", "json", *args], **kw)

    def snapshot(self, *args: str, **kw) -> tuple[Result, dict | None]:
        r = self.once(*args, **kw)
        try:
            return r, r.json()
        except ValueError:
            return r, None

    def tree(self) -> dict:
        return tree_files(self.home)


def once_doc_without_setup(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    return {k: v for k, v in doc.items() if k != "setup"}


def snapshot_case_box(t: T, case: dict, *, release: bool = False, settings: dict | None = None) -> Box:
    """A box in which `once` should print the golden of a snapshot case."""
    b = Box(t, pins=case["pins"]["claude-statusline"], now=case["now"], release=release)
    b.set_listing(case["panes"])
    b.put_keyed(case.get("records", {}))
    sect = {"enabled": True, **(case.get("settings") or {})} if case.get("settings") else None
    if sect:
        b.write_definition(sect)
    return b


# ----------------------------------------------------------------------------------------------- pseudo-terminal
class Pty:
    """A process on a pseudo-terminal of rows x cols; raw output is collected; keys can be typed."""

    def __init__(self, argv: list[str], env: dict, cwd: Path, rows: int = 24, cols: int = 80):
        import fcntl
        import struct
        self.master, slave = pty.openpty()
        attr = termios.tcgetattr(slave)
        attr[1] &= ~(termios.OPOST)  # no LF to CRLF: the frame is read as written
        termios.tcsetattr(slave, termios.TCSANOW, attr)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.attr0 = termios.tcgetattr(slave)
        self.slave = slave
        import subprocess
        self.proc = subprocess.Popen(argv, env=env, cwd=str(cwd), stdin=slave, stdout=slave, stderr=slave, start_new_session=True, close_fds=True,
                                     preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        self.buf = b""

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            r, _, _ = select.select([self.master], [], [], 0.05)
            if r:
                try:
                    d = os.read(self.master, 65536)
                except OSError:
                    return
                if not d:
                    return
                self.buf += d

    def send(self, keys: bytes) -> None:
        os.write(self.master, keys)

    def wait_for(self, pred, limit: float = 15.0) -> bool:
        end = time.monotonic() + limit
        while time.monotonic() < end:
            self.pump(0.1)
            if pred(self):
                return True
            if self.proc.poll() is not None:
                self.pump(0.1)
                return pred(self)
        return False

    def frames(self) -> list[list[str]]:
        """Complete frames: ESC[H <line> ESC[K LF ... ESC[J."""
        out = []
        for chunk in self.buf.decode("utf-8", "replace").split("\x1b[H")[1:]:
            if "\x1b[J" not in chunk:
                continue
            body = chunk.split("\x1b[J")[0]
            if body.endswith("\x1b[K"):  # R-FRAME (SD-5): a frame as high as the pane may leave out the LF of its last row
                body += "\n"
            out.append(body.replace("\x1b[K\n", "\x00").split("\x00")[:-1] if body.endswith("\x1b[K\n") else body.replace("\x1b[K\n", "\x00").split("\x00"))
        return out

    def modes_unchanged(self) -> bool:
        return termios.tcgetattr(self.slave) == self.attr0

    def stop(self, sig: int = signal.SIGTERM, wait: float = 5.0) -> int | None:
        if self.proc.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.proc.pid, sig)
            end = time.monotonic() + wait
            while time.monotonic() < end and self.proc.poll() is None:
                time.sleep(0.05)
            if self.proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, 9)
        self.pump(0.05)
        return self.proc.poll()

    def close(self) -> None:
        self.stop()
        for fd in (self.master, self.slave):
            with contextlib.suppress(OSError):
                os.close(fd)


def process_overhead() -> float:
    """The median wall time of a trivial process now (R-TIMING): the load of the machine at the time of a measurement.
    A limit of the contract is judged as `measured - overhead <= limit + 0.3`, not by a widened limit."""
    import subprocess
    import statistics
    times = []
    for _ in range(7):
        t0 = time.monotonic()
        subprocess.run(["/bin/true"], check=False)
        times.append(time.monotonic() - t0)
    return statistics.median(times)


def poll(pred, limit: float = 20.0, step: float = 0.1):
    """Wait up to `limit` seconds for pred() to be truthy; returns its last value.  Checks that wait never judge before the limit."""
    end = time.monotonic() + limit
    v = pred()
    while not v and time.monotonic() < end:
        time.sleep(step)
        v = pred()
    return v


_orig_cleanup = T.cleanup


def _cleanup(self):
    for h in getattr(self, "cleanup_hooks", []):
        with contextlib.suppress(Exception):
            h()
    _orig_cleanup(self)


T.cleanup = _cleanup

# ----------------------------------------------------------------------------------------------- registry
REGISTRY: dict[str, Journey] = {}


def journey(jid: str, kind: str, covers: list[str]):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError(f"duplicate journey {jid}")
        REGISTRY[jid] = Journey(jid, kind, list(covers), func)
        return func
    return wrap
