"""The fake programs of the offline journeys (RV-120): they record their argv and their whole environment (values included, in a
record directory that only the harness reads) and make no network connection. The same template serves `git` (which then execs
the real git), the pagers `delta` and `less` (which echo their input behind a marker), `gh`, `gh-dash`, `lazygit`, `tmux`,
`vim` and the credential helper.

The record is the evidence of what a child of aibox-review was given: the product never sees the record directory (its path is
baked into the scripts, not passed in the environment)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

TEMPLATE = r'''#!{py} -I
import hashlib, json, os, sys, time
REC = {rec!r}
NAME = {name!r}
cfg = {{}}
try:
    with open(os.path.join(REC, "cfg", NAME + ".json")) as fh:
        cfg = json.load(fh)
except OSError:
    pass
argv = sys.argv[1:]
data = b""
if cfg.get("read_stdin") and not os.isatty(0):
    data = sys.stdin.buffer.read()
ent = {{"tool": NAME, "argv": argv, "env": dict(os.environ), "cwd": os.getcwd(), "stdin_sha": hashlib.sha256(data).hexdigest(),
       "stdin_len": len(data), "stdout_tty": os.isatty(1), "stdin_tty": os.isatty(0), "pid": os.getpid(), "ppid": os.getppid(), "t": time.time()}}
if cfg.get("record_stdin"):
    ent["stdin_text"] = data.decode("utf-8", "replace")
fd = os.open(os.path.join(REC, "calls.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
os.write(fd, (json.dumps(ent) + "\n").encode())
os.close(fd)
if "--version" in argv and cfg.get("version") is not None:
    if cfg.get("sleep_version"):
        time.sleep(cfg["sleep_version"])
    print(cfg["version"])
    sys.exit(0)
if cfg.get("exec"):
    os.execv(cfg["exec"], [NAME] + argv)
if cfg.get("read_stdin"):
    sys.stdout.buffer.write(("[fake-" + NAME + "]\n").encode() + data)
    sys.stdout.flush()
if cfg.get("tmux_hosts") is not None and "show-options" in argv:
    print(cfg["tmux_hosts"])
if cfg.get("helper") and argv and argv[-1] == "get":
    sys.stdout.write("username=fake-user\npassword=fake-password-not-a-credential\n")
if cfg.get("stdout"):
    sys.stdout.write(cfg["stdout"])
if cfg.get("stderr"):
    sys.stderr.write(cfg["stderr"])
sys.exit(cfg.get("exit", 0))
'''


class Fakes:
    """Installs fake programs below a test root and reads their record."""

    def __init__(self, root: Path, rec: Path):
        self.root, self.rec = root, rec
        (rec / "cfg").mkdir(parents=True, exist_ok=True)

    def install(self, relpath: str, name: str, **cfg) -> Path:
        p = self.root / relpath.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(TEMPLATE.format(py=sys.executable, rec=str(self.rec), name=name))
        p.chmod(0o755)
        self.configure(name, **cfg)
        return p

    def configure(self, name: str, **cfg) -> None:
        path = self.rec / "cfg" / f"{name}.json"
        old = json.loads(path.read_text()) if path.exists() else {}
        old.update(cfg)
        path.write_text(json.dumps(old))

    def calls(self, name: str | None = None) -> list[dict]:
        p = self.rec / "calls.jsonl"
        if not p.exists():
            return []
        out = [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
        return [c for c in out if name is None or c["tool"] == name]

    def clear(self) -> None:
        (self.rec / "calls.jsonl").unlink(missing_ok=True)

    def started(self, *names: str, probes: bool = False) -> list[str]:
        """Names of the fake programs that were started; a call whose argv is exactly --version is a version probe of doctor
        (RV-091) and does not count unless probes=True (READINGS SD-2)."""
        return sorted({c["tool"] for c in self.calls() if c["tool"] in names and (probes or c["argv"] != ["--version"])})
