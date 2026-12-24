#!/usr/bin/env python3
"""The parser of the syscall proof of J-DR-05 finds what it claims to find: a credential source that is opened, a write outside the log directory, a
change of the file system and a connection to anything but the registry fake; it lets the log directory, the registry fake and the files of the helpers
(the fake launcher and runtime) pass.   usage: straced_check.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dr16 import straced  # noqa: E402

JOURNAL = '''100 execve("/x/aibox", ["aibox"], 0x0) = 0
100 openat(AT_FDCWD, "/home/u/.config/example/c", O_RDONLY|O_CLOEXEC) = 3
100 openat(AT_FDCWD, "/p/ROOT/x", O_WRONLY|O_CREAT|O_TRUNC, 0644) = 3
100 unlinkat(AT_FDCWD, "/p/ROOT/y", 0) = 0
100 connect(3, {sa_family=AF_INET, sin_port=htons(8080), sin_addr=inet_addr("1.2.3.4")}, 16) = -1 ECONNREFUSED
100 connect(3, {sa_family=AF_INET, sin_port=htons(4444), sin_addr=inet_addr("127.0.0.1")}, 16) = 0
100 openat(AT_FDCWD, "/state/aibox/logs/a.log", O_WRONLY|O_CREAT|O_APPEND, 0600) = 4
200 execve("/box/fakes/docker", ["docker"], 0x0) = 0
200 openat(AT_FDCWD, "/box/fake-state/calls.log", O_WRONLY|O_CREAT|O_APPEND, 0666) = 3
300 execve("/usr/bin/python3", ["/usr/bin/python3", "-I", "/box/fakes/devcontainer", "--version"], 0x0) = 0
300 openat(AT_FDCWD, "/box/fake-state/calls.log", O_WRONLY|O_CREAT|O_APPEND, 0666) = 3
400 execve("/usr/bin/python3", ["/usr/bin/python3", "-I", "/x/other", "/box/fakes/devcontainer"], 0x0) = 0
400 openat(AT_FDCWD, "/p/ROOT/z", O_WRONLY|O_CREAT, 0666) = 3
'''


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        log = os.path.join(d, "j.log")
        Path(log).write_text(JOURNAL)
        bad, calls = straced.violations(log, allowed_write=["/state/aibox/logs"], credentials=["/home/u/.config/example/c"], registry_port=4444, helpers="/box/fakes")
        kinds = sorted(b.split(":")[0] for b in bad)
        want = ["changed the file system", "opened a credential source", "opened for writing", "opened for writing", "reached an address that is not the registry fake"]
        if kinds != want or calls != 9:
            print(f"straced_check: {kinds} ({calls} calls), want {want} (9 calls)")
            return 1
        Path(log).write_text("100 execve(\"/x/aibox\", [], 0) = 0\n100 openat(AT_FDCWD, \"/etc/hosts\", O_RDONLY) = 3\n")
        bad, _ = straced.violations(log, allowed_write=[], credentials=[], registry_port=None)
        if bad:
            print(f"straced_check: a read of a system file is not a violation: {bad}")
            return 1
    print("straced_check: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
