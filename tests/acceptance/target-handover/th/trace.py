"""Reads the output of `strace -f -y` and reports the effects that TH-060 and TH-061 forbid."""
from __future__ import annotations

import os
import re

SYSCALLS = "%process,%network,%file,read,pread64,readv,preadv,preadv2,mmap,ftruncate,fchmod,fchown,copy_file_range"
CALL = re.compile(r"^(\d+)\s+(?:\[[^]]*\]\s*)?(.*)$")
READS = {"read", "pread64", "readv", "preadv", "preadv2"}
CHANGES = {"unlink", "unlinkat", "rename", "renameat", "renameat2", "mkdir", "mkdirat", "rmdir", "link", "linkat", "symlink", "symlinkat", "chmod",
           "fchmod", "fchmodat", "fchmodat2", "chown", "lchown", "fchown", "fchownat", "utime", "utimes", "utimensat", "futimesat", "truncate",
           "ftruncate", "mknod", "mknodat", "setxattr", "lsetxattr", "fsetxattr", "removexattr", "copy_file_range"}
HARMLESS = ("/dev/null", "/dev/tty", "/dev/pts/", "/proc/self/")


def calls(text: str):
    """Yields (name, arguments, result) of finished calls and joins a call that another thread interrupted."""
    open_calls: dict[str, str] = {}
    for line in text.splitlines():
        match = CALL.match(line)
        if not match:
            continue
        pid, body = match.groups()
        if body.startswith("<... "):
            body = open_calls.pop(pid, "") + body.partition("resumed>")[2]
        elif body.endswith("<unfinished ...>"):
            open_calls[pid] = body[: -len("<unfinished ...>")]
            continue
        name, paren, rest = body.partition("(")
        args, equals, result = rest.rpartition(") = ")
        if not equals:
            args, equals, result = rest.rpartition(" = ")
        if paren and equals and re.fullmatch(r"\w+", name):
            yield name, args, result.strip()
    for body in open_calls.values():
        name, paren, rest = body.partition("(")
        if paren:
            yield name, rest, "?"


def analyse(text: str, cwd: str, allowed_changes: tuple[str, ...] = ()) -> dict:
    out = {"processes": [], "connections": [], "changes": [], "opened": set(), "read": {}, "mapped": set(), "calls": 0}
    started = 0
    for name, args, result in calls(text):
        out["calls"] += 1
        ok = not result.startswith("-1") and result != "?"
        if name in ("execve", "execveat"):
            started += 1
            if started > 1:
                out["processes"].append(f"{name}({args[:120]}")
        elif name in ("fork", "vfork") or (name in ("clone", "clone3") and "CLONE_THREAD" not in args):
            out["processes"].append(f"{name}({args[:120]}")
        elif name == "socket" and re.match(r"AF_(INET6?|PACKET|VSOCK)", args):
            out["connections"].append(f"socket({args[:80]}")
        elif name == "connect" and "/nscd/socket" not in args:
            out["connections"].append(f"connect({args[:120]}")
        elif name in READS and ok:
            match = re.match(r"\d+<([^>]*)>", args)
            if match:
                out["read"][match.group(1)] = out["read"].get(match.group(1), 0) + int(re.match(r"\d+", result).group())
        elif name == "mmap" and ok:
            match = re.search(r", \d+<([^>]*)>", args)
            if match:
                out["mapped"].add(match.group(1))
        elif name in ("open", "openat", "openat2", "creat") and ok:
            match = re.match(r"\d+<(.*)>", result)
            path = match.group(1) if match else ""
            out["opened"].add(path)
            if name == "creat" or re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND|TMPFILE)\b", args):
                _change(out, name, path, allowed_changes)
        elif name in CHANGES and ok:
            for path in _paths(args, cwd):
                _change(out, name, path, allowed_changes)
    return out


def _paths(args: str, cwd: str) -> list[str]:
    quoted = [os.path.normpath(os.path.join(cwd, p)) for p in re.findall(r'"((?:[^"\\]|\\.)*)"', args)]
    return quoted or re.findall(r"^\d+<([^>]*)>", args) or ["?"]


def _change(out: dict, name: str, path: str, allowed: tuple[str, ...]) -> None:
    if not path.startswith(HARMLESS) and not any(path == a or path.startswith(a + "/") for a in allowed):
        out["changes"].append(f"{name} {path}")
