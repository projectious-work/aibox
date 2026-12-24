"""Rules that hold for every command of every case (argument vectors and forbidden calls)."""

import os
import re
from . import clibuild

from .world import HEX64

DOCKER_VERBS = {"info", "context", "ps", "inspect", "image", "stop", "rm", "pause", "unpause", "volume", "logs", "pull"}
NO_GIT_ROOT = ["--mount-workspace-git-root", "false"]


def vector_violations(world, cmd):
    """Violations of delegation.argv and delegation.runtime.forbidden in the calls of one command."""
    bad = []
    for c in cmd.calls:
        a = c["argv"]
        line = " ".join(a)
        if c["role"] == "docker":
            if not a or a[0] not in DOCKER_VERBS:
                bad.append("forbidden runtime command: " + line)
            elif a[0] == "rm" and not (len(a) == 2 and HEX64.match(a[1])):
                bad.append("rm that is not one full ID: " + line)
            elif a[0] == "stop" and not (a[:3] == ["stop", "--time", "10"] and len(a) == 4 and HEX64.match(a[3])):
                bad.append("stop that is not `stop --time 10 <full ID>`: " + line)
            elif a[0] in ("pause", "unpause") and not (len(a) == 2 and HEX64.match(a[1])):
                bad.append("%s that is not one full ID: %s" % (a[0], line))
            elif a[0] == "volume" and not (len(a) == 3 and a[1] in ("inspect", "rm") and not a[2].startswith("-")):
                bad.append("volume command: " + line)
            elif a[0] == "pull" and not (len(a) == 2 and not a[1].startswith("-")):
                bad.append("pull that is not one reference: " + line)
            elif a[0] == "image" and a[1:2] not in (["ls"], ["inspect"]):
                bad.append("image command: " + line)
            continue
        sub = a[0] if a else ""
        has = any(a[i:i + 2] == NO_GIT_ROOT for i in range(len(a)))
        if sub in ("up", "exec", "read-configuration") and not has:
            bad.append("%s without --mount-workspace-git-root false: %s" % (sub, line))
        if sub == "build" and "--mount-workspace-git-root" in a:
            bad.append("build with --mount-workspace-git-root")
        if sub != "read-configuration" and ("--override-config" in a or "--id-label" in a):
            bad.append("%s with a read-configuration option: %s" % (sub, line))
        if sub in ("up", "exec") and has:
            # position of delegation.argv: after --docker-path (and --docker-compose-path)
            i = a.index("--mount-workspace-git-root")
            before = a[i - 4:i]
            if not (before[-2:-1] in (["--docker-path"], ["--docker-compose-path"])):
                bad.append("%s: --mount-workspace-git-root not directly after the runtime paths: %s" % (sub, line))
        if sub == "read-configuration":
            bad.extend(read_configuration_violations(world, a))
    for entry in world.log("generated.log"):
        extra = clibuild.unexplained(entry["values"]) if entry["command"] == cmd.number else []
        if extra:
            bad.append("a generated %s file has added keys: %r" % (entry["kind"], extra))
    return bad


def read_configuration_violations(world, a):
    """delegation.argv.readConfiguration and readConfigurationOfExisting, element by element."""
    existing = "--include-merged-configuration" not in a
    if existing and "--override-config" in a:
        return ["readConfigurationOfExisting with --override-config"]
    if existing:
        a = a[:1] + ["--include-merged-configuration"] + a[1:]
    want = ["read-configuration", "--include-merged-configuration", "--mount-workspace-git-root", "false",
            "--id-label", None, "--workspace-folder", world.root, "--config", world.config]
    got = list(a)
    bad = []
    if len(got) < len(want):
        return ["read-configuration too short: " + " ".join(a)]
    for i, w in enumerate(want):
        if w is not None and got[i] != w:
            bad.append("read-configuration element %d is %r, want %r" % (i, got[i], w))
    if not re.match(r"^aibox\.preflight=[A-Za-z0-9._:-]+$", got[5]):
        bad.append("read-configuration --id-label is %r" % got[5])
    rest = got[len(want):]
    if rest[:1] == ["--override-config"]:
        rest = rest[2:]
    if rest[:2] != ["--docker-path", world.runtime]:
        bad.append("read-configuration --docker-path: " + " ".join(rest))
    rest = rest[2:]
    compose = "dockerComposeFile" in world.definition()
    if compose and rest != ["--docker-compose-path", os.path.join(world.fakes, "compose")]:
        bad.append("read-configuration of a Compose definition lacks --docker-compose-path: " + " ".join(rest))
    if not compose and rest:
        bad.append("read-configuration has further arguments: " + " ".join(rest))
    return bad


def check_invariants(checks, world):
    bad = []
    for cmd in world.commands:
        bad.extend("command %d: %s" % (cmd.number, v) for v in vector_violations(world, cmd))
    checks.check(not bad, "argument vectors and runtime calls obey delegation", bad[:8])
    unexpected = world.log("unexpected.log")
    checks.check(not unexpected, "unexpected.log is empty (only contracted argument vectors)", unexpected[:6])
    checks.check(not any(c.timed_out for c in world.commands), "no command hung", [c.argv for c in world.commands if c.timed_out])
