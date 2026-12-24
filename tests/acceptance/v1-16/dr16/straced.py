"""The syscall proof of J-DR-05 (doctor@v3 readOnly): a run under strace opens nothing for writing outside the log directory, makes no
change to the file system, opens no credential source and reaches no address but the registry fake of the case.

The journal is read as text. A call that is merely attempted counts: a doctor that tries to write and fails is as wrong as one that succeeds."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

TRACE = ("trace=%file,%network,%process,chmod,fchmod,fchmodat,fchmodat2,chown,fchown,lchown,fchownat,truncate,ftruncate,utimensat,futimesat,"
         "setxattr,lsetxattr,fsetxattr,removexattr")
MUTATING = {"mkdir", "mkdirat", "rmdir", "unlink", "unlinkat", "rename", "renameat", "renameat2", "link", "linkat", "symlink", "symlinkat", "mknod", "mknodat",
            "chmod", "fchmodat", "fchmodat2", "chown", "lchown", "fchownat", "truncate", "utimensat", "futimesat", "setxattr", "lsetxattr", "removexattr", "creat"}
WRITE_FLAGS = re.compile(r"\bO_(WRONLY|RDWR|CREAT|TRUNC|APPEND)\b")
LINE = re.compile(r"^(?:(\d+)\s+)?(?:\[pid\s+\d+\]\s+)?(\w+)\((.*)$")
FIRST_PATH = re.compile(r'"((?:[^"\\]|\\.)*)"')


def available(strace: str, work: str) -> str | None:
    """None where strace can trace a child here, else the reason."""
    out = os.path.join(work, "strace-probe.log")
    try:
        p = subprocess.run([strace, "-f", "-o", out, "-e", "trace=execve", "true"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"strace cannot run: {exc}"
    if p.returncode != 0 or "execve" not in Path(out).read_text(errors="replace"):
        return "strace cannot trace a child in this environment: " + (p.stderr.decode(errors="replace").strip()[:160] or f"exit {p.returncode}")
    return None


def command(strace: str, log: str, argv: list) -> list:
    return [strace, "-f", "-qq", "-s", "400", "-o", log, "-e", TRACE] + list(argv)


def _inside(path: str, roots: list) -> bool:
    return any(path == a or path.startswith(a.rstrip("/") + "/") for a in roots)


def violations(log: str, *, allowed_write: list, credentials: list, registry_port: int | None, helpers: str = "") -> tuple[list, int]:
    """(violations, number of calls read). The processes that exec a file below `helpers` (the fake launcher and runtime of the case) are not
    the product: their own files (a call log, a byte-code cache) are not judged, their start is."""
    bad, calls, fakes = [], 0, set()
    for raw in Path(log).read_text(errors="replace").splitlines():
        m = LINE.match(raw)
        if not m:
            continue
        pid, name, rest = m.group(1), m.group(2), m.group(3)
        paths = FIRST_PATH.findall(rest)
        if name in ("execve", "execveat") and helpers and paths:
            # started directly, or as the script of the interpreter that aibox starts (environment-lifecycle@v5 LC-011): then
            # the script is the first argument that is no option
            script = next((x for x in paths[2:] if not x.startswith("-")), "")
            if any(x.startswith(helpers.rstrip("/") + "/") for x in (paths[0], script)):
                fakes.add(pid)
        if pid in fakes:
            continue
        calls += 1
        if name in ("open", "openat", "openat2"):
            if any(c in paths for c in credentials):
                bad.append(f"opened a credential source: {raw[:200]}")
            if WRITE_FLAGS.search(rest) and not (paths and _inside(paths[0], allowed_write)):
                bad.append(f"opened for writing: {raw[:200]}")
        elif name in MUTATING:
            if not paths or not all(_inside(p, allowed_write) for p in paths):
                bad.append(f"changed the file system: {raw[:200]}")
        elif name in ("socket", "socketpair"):
            if re.search(r"AF_(INET6?|PACKET)\b", rest) and not registry_port:
                bad.append(f"opened a network socket: {raw[:200]}")
        elif name in ("connect", "sendto"):
            if "AF_UNIX" in rest or "AF_INET" in rest:
                port = re.search(r"sin6?_port=htons\((\d+)\)", rest)
                addr = re.search(r'inet_addr\("([^"]+)"\)|inet_pton\(AF_INET6, "([^"]+)"', rest)
                ip = (addr.group(1) or addr.group(2)) if addr else None
                if registry_port and port and int(port.group(1)) == registry_port and ip in ("127.0.0.1", "::1"):
                    continue
                bad.append(f"reached an address that is not the registry fake: {raw[:200]}")
        elif name in ("bind", "listen"):
            bad.append(f"listened or bound: {raw[:200]}")
    return bad, calls
