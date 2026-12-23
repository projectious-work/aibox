"""Group `journeys-*`: the parts of the offline journeys that the data-driven cases do not cover."""

import json
import os
import re
import shutil
import signal
import subprocess
import time
import unicodedata

from . import spec as S
from .cases import DEFAULT_FILES, MEMBER, SIDECAR, Side
from .check import Skip
from .expect import SOCKET_CASES, beyond_probe, result_is, succeeds
from .invariants import check_invariants
from .world import World

IMG = S.IMAGE
CC_CF = ("Cc", "Cf")
TOKEN = "ghp_" + "Ab1" * 12                       # shaped like a token, so known by shape
MULTI = "first-line-canary-7421\nsecond-line-canary-9935"   # a known value with a line break
REGISTRY = []


class Ctx:
    def __init__(self, env, ck):
        self.env, self.ck, self.worlds = env, ck, []

    def world(self, name, files=None, running=False, mounts=(), **kw):
        w = World(self.env.aibox, self.env.work, name, **kw)
        self.worlds.append(w)
        w.write_files(files or DEFAULT_FILES)
        if running:
            w.cfg["containers"] = [member(w, "running", mounts)]
        w.write_policy()
        return w

    def finish(self, invariants=True):
        for w in self.worlds:
            if invariants:
                check_invariants(self.ck, w)
        if not self.env.keep:
            for w in self.worlds:
                w.cleanup()


def member(w, status, extra=(), cid=MEMBER):
    mounts = [{"Type": "bind", "Name": "", "Source": w.root, "Destination": "/workspaces/ROOT", "RW": True}]
    mounts += [dict({"RW": True, "Name": ""}, **w.subst(m)) for m in extra]
    return {"id": cid, "name": "/lc-primary", "status": status,
            "labels": {"devcontainer.local_folder": w.root, "devcontainer.config_file": w.config},
            "imageId": "sha256:" + "e1" * 32, "mounts": mounts, "networks": ["bridge"],
            "createdAt": "2026-01-01T00:00:00Z"}


def run(fn):
    def outer(env, ck):
        c = Ctx(env, ck)
        try:
            fn(c, ck)
        finally:
            c.finish(getattr(fn, "invariants", True))
    return outer


def journey(name, group, invariants=True):
    def deco(fn):
        fn.invariants = invariants
        REGISTRY.append((name, "journeys-" + group, run(fn)))
        return fn
    return deco


def yes(w, digest, verb, *more):
    flags = ["--yes", "--expected-input-digest", digest]
    if verb in ("rebuild", "remove"):
        flags += ["--resource-id", w.primary()]
    return w.run(verb, *(flags + list(more)))


def refused(ck, cmd, code, label):
    result_is(ck, cmd, code, label)
    ck.check(not cmd.effects(), label + ": no effect", cmd.sequence())


def sinks(w, cmd):
    """Every place aibox writes text: standard output and error, records, log files."""
    out = {"stdout": cmd.out, "stderr": cmd.err, "records": json.dumps(w.records(), ensure_ascii=False)}
    logs = os.path.join(w.state_home, "aibox", "logs")
    for dp, _, files in os.walk(logs):
        for f in files:
            if not f.endswith(".lock"):
                with open(os.path.join(dp, f), errors="replace") as fh:
                    out["log file " + f] = fh.read()
    return out


def strings(doc):
    if isinstance(doc, str):
        yield doc
    elif isinstance(doc, dict):
        for k, v in doc.items():
            yield k
            yield from strings(v)
    elif isinstance(doc, list):
        for v in doc:
            yield from strings(v)


def controls(text, keep="\n"):
    return sorted({"U+%04X" % ord(c) for c in text if unicodedata.category(c) in CC_CF and c not in keep})


# -- J-TR-01: forged mode flags ----------------------------------------------

@journey("j-tr-01-forged-authority", "authority")
def forged(c, ck):
    w = c.world("op", running=False)
    digest = w.digest()
    # A1 writes its own fakes and a policy, inside the project (the only shared place it has)
    a = c.world("attacker")
    inside = os.path.join(w.root, "forged-policy.json")
    doc = a.policy_doc()
    doc["allowedRoots"] = [w.parent]
    with open(inside, "w") as fh:
        json.dump(doc, fh)
    os.chmod(inside, 0o600)
    home_policy = os.path.join(a.home, "forged-policy.json")
    with open(home_policy, "w") as fh:
        json.dump(doc, fh)
    os.chmod(home_policy, 0o600)
    for verb in ("build", "up", "stop", "remove", "rebuild"):
        flags = [] if verb == "stop" else ["--yes", "--expected-input-digest", digest]
        if verb in ("remove", "rebuild"):
            flags += ["--resource-id", MEMBER]
        cmd = w.run(verb, *flags, policy=inside)
        ck.check(cmd.code == "not_authorized" and not cmd.calls, verb + " with a policy inside the root is refused",
                 cmd.brief())
        cmd = w.run(verb, *flags, policy=home_policy)
        ck.check(not w.calls_of(cmd.number), verb + " with a self-written policy reaches no operator fake", cmd.brief())
    before = len(w.log("calls.log"))
    ck.eq(before, 0, "the operator fake has no call")
    cmd = w.run("up", "--yes", "--expected-input-digest", digest)
    ck.check(cmd.outcome == "succeeded" and cmd.dc("up"), "control: the operator policy does reach its fake", cmd.brief())


# -- J-TR-08 / J-LC-49: the confirmation at a terminal ------------------------

@journey("j-lc-49-terminal-confirmation", "changed")
def changed_tty(c, ck):
    w = c.world("tty", {".devcontainer/devcontainer.json": {"build": {"dockerfile": "Dockerfile"}},
                        ".devcontainer/Dockerfile": "FROM %s\n" % IMG, ".devcontainer/.env": "SECRET=1\n"})
    succeeds(ck, yes(w, w.digest(), "up"), "first up")
    w.append(".devcontainer/Dockerfile", "RUN true\n")
    digest = w.digest()
    short = digest.split(":")[-1][:12]
    cmd = w.pty(["build"] + w.common("tty-1", "human"), [(short, short)])
    ck.check(cmd.exit == 0 and cmd.dc("build"), "the typed digest confirms the build", (cmd.exit, cmd.err[-500:]))
    ck.check("Dockerfile" in cmd.err, "the summary names the changed file", cmd.err[-900:])
    ck.check(".env" in cmd.err and "not compared" in cmd.err, "a file recorded with null is listed as not compared",
             cmd.err[-900:])
    again = w.pty(["build"] + w.common("tty-2", "human"), [(short, short)])
    ck.check(again.exit == 0 and again.unused_inputs, "a second build asks nothing", (again.exit, again.err[-300:]))


@journey("j-lc-49-visible-escapes", "changed")
def changed_escapes(c, ck):
    name = "a\u202eb\x1b.txt"
    w = c.world("esc", {".devcontainer/devcontainer.json": {"build": {"dockerfile": "Dockerfile"}},
                        ".devcontainer/Dockerfile": "FROM %s\n" % IMG, ".devcontainer/" + name: "1"})
    succeeds(ck, yes(w, w.digest(), "up"), "first up")
    w.append(".devcontainer/" + name, "2")
    digest = w.digest()
    short = digest.split(":")[-1][:12]
    cmd = w.pty(["build"] + w.common("tty-1", "human"), [(short, short)])
    ck.check("\\u{202E}" in cmd.err and "\\u{001B}" in cmd.err, "the summary shows visible escapes", cmd.err[-700:])
    ck.check("\u202e" not in cmd.err and "\x1b.txt" not in cmd.err, "no such character reaches the terminal", None)
    w.append(".devcontainer/" + name, "3")
    refusal = w.run("build", "--no-input")
    ck.check(refusal.code == "not_authorized" and "\\u{202E}" in refusal.message and "\u202e" not in refusal.message,
             "the refusal message shows visible escapes", refusal.message)


# -- J-TR-09 / J-LC-54: host hooks --------------------------------------------

def hook_world(c, name, marker_word="marker"):
    w = c.world(name)
    marker = os.path.join(w.outside, marker_word)
    w.write_files({".devcontainer/devcontainer.json": {"image": IMG, "initializeCommand": "touch " + marker}})
    w.cfg["executeHooks"] = True
    return w, marker


@journey("j-lc-54-marker", "hook")
def hook_marker(c, ck):
    w, marker = hook_world(c, "marker")
    digest = w.digest()
    refused(ck, w.run("up", "--no-input"), "not_authorized", "up without approval")
    cmd = w.run("up", "--yes")
    ck.check(cmd.exit == 2 and cmd.code == "invalid_input" and not cmd.effects(),
             "up with --yes but no digest is a usage error without effect", cmd.brief())
    ck.check(not os.path.exists(marker), "no marker without approval")
    cmd = w.run("build", "--expected-input-digest", digest)
    succeeds(ck, cmd, "build without approval")
    ck.check(not os.path.exists(marker), "build runs no hook")
    refused(ck, w.run("up", "--no-input"), "not_authorized", "a build is no approval")
    cmd = w.run("up", "--yes", "--expected-input-digest", digest)
    succeeds(ck, cmd, "approved up")
    ck.check(os.path.exists(marker), "the approved hook wrote its marker")
    ck.check("runs on this computer with your rights" in cmd.err and marker in cmd.err,
             "--yes writes the summary with the command to standard error", cmd.err[-500:])
    ck.check(marker not in cmd.out and marker not in json.dumps(w.records()), "no result or record holds the command")
    if os.path.exists(marker):
        os.unlink(marker)
    succeeds(ck, w.run("stop"), "stop")
    second = w.run("up", "--no-input")
    succeeds(ck, second, "a second start of the unchanged definition needs no approval")
    ck.check(second.dc("up") and os.path.exists(marker), "and runs the hook again", second.sequence())


@journey("j-lc-54-terminal", "hook")
def hook_tty(c, ck):
    w = c.world("hooktty", {".devcontainer/devcontainer.json": {"image": IMG, "initializeCommand": "echo a\x1bb\u202ec"}})
    digest = w.digest()
    short = digest.split(":")[-1][:12]
    cmd = w.pty(["up"] + w.common("tty-1", "human"), [(short, short)])
    ck.check("echo a" in cmd.err and "\\u{001B}" in cmd.err and "\\u{202E}" in cmd.err,
             "the summary shows the command with visible escapes", cmd.err[-700:])
    ck.check("runs on this computer with your rights" in cmd.err, "the summary states the rights", cmd.err[-700:])
    ck.check("\u202e" not in cmd.err and "a\x1bb" not in cmd.err, "no such character reaches the terminal")
    ck.check(cmd.exit == 0 and cmd.dc("up"), "the typed confirmation runs up", (cmd.exit, cmd.err[-300:]))
    ck.check("echo a" not in json.dumps(w.records()), "no record holds the command")


@journey("j-lc-54-grant-required-over-mcp", "hook")
def hook_mcp(c, ck):
    w, marker = hook_world(c, "hookmcp")
    digest = w.digest()
    succeeds(ck, w.run("up", "--yes", "--expected-input-digest", digest), "CLI approval")
    succeeds(ck, w.run("stop"), "stop")
    if os.path.exists(marker):
        os.unlink(marker)
    w.grant("start_environment", digest, allowHostHooks=False)
    cmd = w.mcp("start_environment", w.tool_args("m1", digest))
    refused(ck, cmd, "not_authorized", "MCP without allowHostHooks after a CLI approval")
    ck.check(not os.path.exists(marker), "no hook")
    w.grants = []
    w.grant("start_environment", digest, allowHostHooks=True)
    cmd = w.mcp("start_environment", w.tool_args("m2", digest))
    succeeds(ck, cmd, "MCP with allowHostHooks")
    ck.check(cmd.dc("up") and os.path.exists(marker), "one delegated up, the hook ran", cmd.sequence())


@journey("j-lc-54-no-files-or-files-listed", "hook")
def hook_files(c, ck):
    """TR-035: the summary lists the files that were found, or says that none was found."""
    w = c.world("files", {".devcontainer/devcontainer.json": {"image": IMG, "initializeCommand": "sh scripts/x.sh"},
                          "scripts/x.sh": "true\n"})
    cmd = w.run("up", "--yes", "--expected-input-digest", w.digest())
    ck.check("scripts/x.sh" in cmd.err, "the summary lists the file that the command names", cmd.err[-500:])
    w2 = c.world("nofiles", {".devcontainer/devcontainer.json": {"image": IMG, "initializeCommand": "true $HOME"}})
    cmd = w2.run("up", "--yes", "--expected-input-digest", w2.digest())
    ck.check(re.search(r"\b(no|none)\b[^\n]*(file)|file[^\n]*\b(no|none)\b", cmd.err, re.I),
             "the summary says that no file was found", cmd.err[-500:])


# -- J-LC-44: the private copy and the failures of read-configuration ----------

FEATURE = "registry.example/features/x"
LOCKED = {"features": {FEATURE + ":1": {"version": "1.0.0", "resolved": FEATURE + "@sha256:" + "a" * 64,
                                         "integrity": "sha256:" + "a" * 64}}}


def feature_world(c, name):
    w = c.world(name, {".devcontainer/devcontainer.json": {"image": IMG, "features": {FEATURE + ":1": {}}},
                       ".devcontainer/devcontainer-lock.json": LOCKED})
    w.cfg["readConfiguration"] = {"featureSets": [
        {"computedDigest": "sha256:" + "a" * 64,
         "sourceInformation": {"type": "oci", "userFeatureId": FEATURE + "@sha256:" + "a" * 64}}]}
    return w


def preflight_dir(w):
    return os.path.join(w.state_home, "aibox", "locks", "preflight")


def left_behind(w):
    return [os.path.join(dp, f) for dp, _, fs in os.walk(preflight_dir(w)) for f in fs]


@journey("j-lc-44-override-file", "metadata")
def override_file(c, ck):
    for mask in (0o000, 0o077):
        w = feature_world(c, "um%o" % mask)
        digest = w.digest()
        old = os.umask(mask)
        try:
            cmd = w.run("up", "--yes", "--expected-input-digest", digest, rid="um-1")
        finally:
            os.umask(old)
        succeeds(ck, cmd, "up with umask %03o" % mask)
        seen = w.log("override.log")
        ck.check(len(seen) == 1, "one --override-config (umask %03o)" % mask, seen)
        if seen:
            o = seen[0]
            ck.eq((o["mode"], o["dirMode"], o["parentMode"]), (0o600, 0o700, 0o700), "modes 0600, 0700, 0700")
            ck.eq(o["path"], os.path.join(preflight_dir(w), "um-1", "devcontainer.json"), "path of the private copy")
        ck.eq(left_behind(w), [], "nothing left after the call")
        ck.check(all("--override-config" not in a for a in cmd.dc("up") + cmd.dc("build")),
                 "no build or up holds --override-config")


@journey("j-lc-44-interrupted", "metadata")
def override_interrupted(c, ck):
    for how in ("timeout", "sigint"):
        w = feature_world(c, how)
        w.cfg["readConfiguration"]["hang"] = True
        digest = w.digest()
        flags = ["--yes", "--expected-input-digest", digest]
        if how == "timeout":
            cmd = w.run("up", *flags, "--timeout", "20")
            ck.check(cmd.code == "operation_timeout", "time limit during read-configuration", cmd.brief())
        else:
            cmd = w.run("up", *flags, sigint_on_hang=True)
            ck.check(cmd.code == "operation_cancelled", "SIGINT during read-configuration", cmd.brief())
        ck.check(cmd.dc("read-configuration") and not cmd.dc("up"), how + ": read-configuration ran, no up",
                 cmd.sequence())
        ck.eq(left_behind(w), [], how + ": the copy is gone when aibox returns")
    w = feature_world(c, "kill")
    # the call with the private copy, not the comparison of LC-382 before it
    w.cfg["faults"] = [{"call": "read-configuration", "has": "--include-merged-configuration",
                        "effect": "kill_aibox_during_build", "exit": 0, "onCommand": 1}]
    digest = w.digest()
    cmd = w.run("up", "--yes", "--expected-input-digest", digest, rid="k-1")
    ck.check(cmd.exit == -signal.SIGKILL and len(left_behind(w)) == 1, "after a kill the copy exists",
             (cmd.brief(), left_behind(w)))
    cmd = w.run("up", "--yes", "--expected-input-digest", digest, rid="k-2")
    succeeds(ck, cmd, "the next up")
    ck.eq(left_behind(w), [], "it removed the stale copy")


@journey("j-lc-44-lock-directory-inside-root", "metadata")
def lockdir_inside(c, ck):
    w = feature_world(c, "inroot")
    w.state_home = os.path.join(w.root, "state")
    w.records_dir = os.path.join(w.state_home, "aibox", "operations")
    cmd = w.run("up", "--yes", "--expected-input-digest", w.digest())
    ck.check(cmd.code == "invalid_input" and not cmd.dc("read-configuration") and not cmd.dc("up"),
             "a lock directory inside the root is invalid_input, no read-configuration", cmd.brief())


@journey("j-tr-04-newer-release-is-accepted", "metadata")
def newer_release(c, ck):
    w = feature_world(c, "newer")
    cmd = w.run("up", "--yes", "--expected-input-digest", w.digest())
    succeeds(ck, cmd, "up with a locked Feature")
    seen = w.log("override.log")
    ck.check(seen and FEATURE + "@sha256:" + "a" * 64 in (seen[0]["content"] or ""),
             "the override names the recorded digest", seen)


# -- J-LC-46: protected paths refuse build and rebuild too --------------------

def protected_cases():
    return [i for i in S.attack_cases() if i.startswith(("protected-", "mount-key", "mount-quoted"))]


def protected_for(cid, verb):
    def fn(c, ck):
        data = S.attack_cases()[cid]
        side = Side(data, "attack", c.env.aibox, c.env.work, ck)
        w = side.w
        c.worlds.append(w)
        side.setup()
        if verb == "rebuild":
            w.cfg["containers"] = [member(w, "running")]
        digest = w.digest()
        for op in ("build_environment", "start_environment", "rebuild_environment"):
            w.grant(op, digest, allowHostHooks=True)
        cmd = yes(w, digest, verb)
        refused(ck, cmd, "sensitive_request_refused", verb)
        if cid in SOCKET_CASES:
            beyond = beyond_probe(cmd.calls)
            ck.check(not beyond, "no child process beyond the read-only probe", [a["argv"][:3] for a in beyond])
        else:
            ck.check(not cmd.calls, "no child process", [a["argv"][:3] for a in cmd.calls])
    return fn


for _cid in protected_cases():
    for _verb in ("build", "rebuild"):
        journey("j-lc-46-%s-%s" % (_cid, _verb), "protected")(protected_for(_cid, _verb))


# -- J-LC-47 / 48: paused containers and hints --------------------------------

def stale_record(w, rid, state, paused):
    return {"schemaVersion": "aibox.operation-record/v1", "operationId": rid,
            "requestFingerprint": "sha256:" + "2" * 64, "operation": "build_environment", "projectRoot": w.root,
            "configPath": w.config, "inputDigest": "sha256:" + "3" * 64, "policyDigest": "sha256:" + "4" * 64,
            "grantId": "cli-" + rid, "createdAt": "2026-12-01T00:00:00Z", "updatedAt": "2026-12-01T00:00:00Z",
            "executor": "aibox", "state": state, "lastConfirmedStep": "authorized", "resources": [],
            "completedEffects": [], "unknownEffects": [], "pausedContainers": paused, "delegatedCall": True}


@journey("j-lc-47-status-names-paused-members", "pause")
def status_paused(c, ck):
    w = c.world("paused")
    w.cfg["containers"] = [member(w, "paused")]
    cmd = w.run("status", fmt="human")
    line = "paused: %s (unpause: %s unpause %s)" % (MEMBER, w.runtime, MEMBER)
    ck.check(line in cmd.out, "human status names the paused member", cmd.out[-700:])
    ck.check(not cmd.effects(), "no mutating call")
    doc = w.run("status")
    res = ((doc.env or {}).get("data") or {}).get("resources") or []
    ck.check(any(r.get("id") == MEMBER and r.get("state") == "unknown" for r in res),
             "in json a paused member is a resource with state unknown", res)


@journey("j-lc-47-terminal-record-unpauses-nothing", "pause")
def terminal_record(c, ck):
    w = c.world("terminal")
    w.cfg["containers"] = [member(w, "paused")]
    rec = stale_record(w, "old-1", "failed", [MEMBER])
    w.seed_record(rec)
    cmd = w.run("stop", "--resource-id", MEMBER)
    ck.check(not cmd.docker("unpause"), "no unpause for a terminal record", cmd.sequence())
    ck.eq(w.status_of(MEMBER), "paused", "it stays paused")


@journey("j-lc-47-reconcile-before-status-is-readonly", "pause")
def reconcile(c, ck):
    w = c.world("recon")
    w.cfg["containers"] = [member(w, "paused")]
    w.seed_record(stale_record(w, "old-2", "executing", [MEMBER]))
    cmd = w.run("status", fmt="human")
    ck.check(not cmd.docker("unpause"), "status unpauses nothing", cmd.sequence())
    cmd = w.run("stop", "--resource-id", MEMBER)
    ck.check(cmd.sequence()[:1] == ["unpause"], "the mutating operation unpauses first", cmd.sequence())
    succeeds(ck, cmd, "stop")
    ck.check("interrupted_operation_reconciled" in ((cmd.env or {}).get("warnings") or []), "warning", cmd.env)


def compose_world(c, name):
    spec = S.load(S.FIX / "scenarios" / "s26-compose-sidecar-primary-absent.json")
    from .g_scenarios import Run
    run_ = Run(c.env, spec["id"])
    c.worlds.append(run_.w)
    return run_


@journey("j-lc-48-other-id-and-no-record", "compose", invariants=False)
def sidecar_messages(c, ck):
    r = compose_world(c, "s26")
    r.digest = r.w.digest()
    step = r.sc["steps"][0]
    r.before_step(step)
    cmd = r.w.run("stop", "--resource-id", "9" * 64)
    ck.check(cmd.code == "identity_changed" and not cmd.effects(), "stop with another ID is identity_changed", cmd.brief())
    cmd = r.w.run("up", "--yes", "--expected-input-digest", r.digest)
    ck.check(cmd.code == "unsupported_state" and ("aibox stop --resource-id " + "c1" * 32) in cmd.message,
             "the message names the recorded primary ID", cmd.message)
    r.w.delete_records()
    cmd = r.w.run("up", "--yes", "--expected-input-digest", r.digest)
    ck.check(cmd.code in ("unsupported_state", "ambiguous_environment") and not cmd.effects(),
             "without a record there is a refusal without effect", cmd.brief())
    ck.check(cmd.code == "ambiguous_environment" or ("stop " + "c2" * 32) in cmd.message,
             "a running writer is named with the native stop command (or the unlisted sidecar is ambiguous)",
             cmd.message)


# -- J-LC-51 / J-TR-14: canaries and control characters ----------------------

def failing_build(c, name, stderr, fmt_flags=("--log-level", "debug")):
    w = c.world(name)
    w.cfg["behaviour"] = {"build": {"exit": 1, "stderr": stderr, "effect": "none", "stdout": ""}}
    digest = w.digest()
    env = {"V121_API_TOKEN": MULTI}
    cmd = w.run("build", "--yes", "--expected-input-digest", digest, "--log-file", "aibox.log", *fmt_flags,
                env_extra=env)
    return w, cmd


def stderr_tails(cmd):
    out = []
    for line in cmd.err.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        tail = (d.get("fields") or {}).get("stderrTail") if isinstance(d, dict) else None
        if tail is not None:
            out.append(tail)
    return out


def parts(secret, size=10):
    return [secret[i:i + size] for i in range(0, len(secret) - size + 1, 3)]


def absent(ck, w, cmd, secrets, label):
    for where, text in sinks(w, cmd).items():
        plain = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
        plain = "".join(ch for ch in plain if unicodedata.category(ch) != "Cf")
        for s in secrets:
            ck.check(s not in text and s not in plain, "%s: no %s... in %s" % (label, s[:6], where), None)


@journey("j-tr-14-split-canary", "output")
def split_canary(c, ck):
    variants = {"ansi": TOKEN[:12] + "\x1b[31m" + TOKEN[12:] + "\x1b[0m",
                "format": TOKEN[:12] + "\u200b" + TOKEN[12:],
                "control": TOKEN[:12] + "\x07" + TOKEN[12:],
                "plain": TOKEN}
    for name, text in variants.items():
        w, cmd = failing_build(c, name, "error: keep-this-word %s end\n" % text)
        ck.check(cmd.code == "child_failed" and cmd.dc("build"), name + ": the build failed as child_failed", cmd.brief())
        tails = stderr_tails(cmd)
        ck.check(tails and any("keep-this-word" in t for t in tails), name + ": the neighbour text stays readable", tails)
        absent(ck, w, cmd, [TOKEN, TOKEN[:12], TOKEN[12:]], name)


@journey("j-tr-14-multi-line-secret", "output")
def multi_line(c, ck):
    a, b = MULTI.split("\n")
    w, cmd = failing_build(c, "multi", "noise keep-this-word\n%s\nmore\n%s\n" % (b, a))
    ck.check(stderr_tails(cmd), "a stderrTail was logged", cmd.err[-300:])
    absent(ck, w, cmd, [a, b], "each line of a known secret with line breaks")


@journey("j-tr-14-control-characters", "output")
def control_characters(c, ck):
    text = "alpha\x07beta\x9bgamma\u202edelta\x1b[35mepsilon\x1b[0m\r\nzeta\u200beta\n"
    w, cmd = failing_build(c, "ctl", text)
    tails = stderr_tails(cmd)
    ck.check(tails and "alpha" in tails[-1] and "epsilon" in tails[-1], "the words are kept", tails)
    for t in tails:
        ck.eq(controls(t, keep=""), [], "no Cc or Cf character in stderrTail")
    bad = []
    for line in cmd.err.splitlines():
        try:
            doc = json.loads(line)
        except ValueError:
            continue
        for s in strings(doc):
            if controls(s, keep=""):
                bad.append((s[:80], controls(s, keep="")))
    ck.eq(bad, [], "no Cc or Cf character in any log event string")
    w2, human = failing_build(c, "ctlh", text, ("--log-level", "debug", "--log-format", "text"))
    ck.eq(controls(human.err, keep="\n"), [], "no Cc or Cf character in human output")
    ck.check("\x1b" not in human.err, "escape sequences are dropped in human output")


@journey("j-tr-14-secret-across-the-cut", "output")
def cut_boundary(c, ck):
    for offset in (8, 20, 30):
        stderr = "x" * 600 + TOKEN + "y" * (2048 - offset)
        w, cmd = failing_build(c, "cut%d" % offset, stderr)
        ck.check(stderr_tails(cmd), "a stderrTail was logged", cmd.err[-200:])
        for t in stderr_tails(cmd):
            ck.check(len(t) <= 2048, "stderrTail has at most 2048 characters", len(t))
            ck.check(not any(p in t for p in parts(TOKEN, 8)), "no part of the secret at the cut", t[:120])


@journey("j-tr-14-names-in-messages", "output")
def names_in_messages(c, ck):
    messages = []
    for label, name in (("plain", "other"), ("rtl", "ot\u202eher")):
        w = c.world(label)
        w.cfg["containers"] = [member(w, "running"),
                               {"id": "d1" * 32, "name": "/" + name, "status": "running", "labels": {},
                                "imageId": "sha256:" + "e2" * 32, "networks": ["bridge"],
                                "createdAt": "2026-01-01T00:00:00Z",
                                "mounts": [{"Type": "bind", "Name": "", "Source": w.parent, "Destination": "/p", "RW": True}]}]
        cmd = yes(w, w.digest(), "build")
        ck.check(cmd.code == "unsupported_state", label + ": foreign writer", cmd.brief())
        ck.eq(controls(cmd.message), [], label + ": no Cc or Cf character in the message")
        messages.append(cmd.message.replace(w.base, ""))
    ck.check("d1d1" in messages[1] or "\\u{202E}" in messages[1], "the container is named (ID or escaped name)", messages[1])
    w = c.world("mt", {".devcontainer/devcontainer.json": {"image": IMG}})
    w.cfg["containers"] = [member(w, "exited", [{"Type": "bind", "Source": "<hostDir>", "Destination": "/h\x1b\u202ex"}])]
    # an existing member and no record: the up is confirmed first (LC-368), the mount check is under the lock
    cmd = w.run("up", "--yes", "--expected-input-digest", w.digest())
    ck.check(cmd.code == "sensitive_request_refused" and "\\u{202E}" in cmd.message and "\\u{001B}" in cmd.message,
             "a mount target in a message shows visible escapes", cmd.message)
    ck.eq(controls(cmd.message), [], "no such character in the message")


@journey("j-tr-14-read-logs-split-fixture", "output")
def read_logs_split(c, ck):
    w = c.world("rl")
    logdir = os.path.join(w.state_home, "aibox", "logs")
    os.makedirs(logdir, mode=0o700)
    with open(S.OI / "fixtures" / "logs" / "split" / "aibox.log", encoding="utf-8") as fh:
        text = fh.read()
    control = json.loads(text.splitlines()[0])
    control.update({"requestId": "req-neighbour", "sequence": 2})
    control["fields"] = {"note": "keep-this-word\u200band-this"}
    with open(os.path.join(logdir, "aibox.log"), "w", encoding="utf-8") as fh:
        fh.write(text + json.dumps(control, ensure_ascii=False) + "\n")
    w.save_cfg()
    errfile = os.path.join(w.base, "mcp-err")
    with open(errfile, "wb") as err:
        from .world import Mcp, structured
        s = Mcp([w.aibox, "mcp", "serve", "--context", "local", "--log-file", "aibox.log"], w.env(), w.root, err)
        try:
            s.initialize()
            resp = s.request("tools/call", {"name": "read_logs", "arguments": {
                "requestId": "rl-1", "projectRoot": w.root, "source": "aibox", "tailLines": 10}})
        finally:
            s.close()
    doc = structured(resp) or {}
    ck.eq(doc.get("outcome"), "succeeded", "read_logs succeeds")
    entries = (doc.get("data") or {}).get("entries") or []
    body = json.dumps(entries, ensure_ascii=False)
    ck.check("[redacted]" in body and "ghp_" not in body and "AAAAAAAAAAAA" not in body,
             "the canary split by a format character is redacted", body[:600])
    ck.check("keep-this-word" in body and "and-this" in body, "the neighbour line stays readable", body[-400:])


@journey("j-oi-13-runtime-log-split", "output")
def runtime_log(c, ck):
    w = c.world("rtl", running=True)
    w.cfg["logs"] = ("2026-01-01T00:00:01.000000000Z keep-this-word %s\x1b[31m%s\n" % (TOKEN[:12], TOKEN[12:])
                     + "2026-01-01T00:00:02.000000000Z %s\u200b%s tail-word\n" % (TOKEN[:20], TOKEN[20:]))
    w.policy_over = {"operations": w.policy_doc()["operations"] + ["read_logs"]}
    w.write_policy()
    digest = w.digest()
    w.grant("read_logs", digest, resourceId=MEMBER)
    cmd = w.mcp("read_logs", w.tool_args("rl-2", digest, source="runtime", tailLines=10, resourceId=MEMBER))
    body = json.dumps(((cmd.env or {}).get("data") or {}).get("entries") or [], ensure_ascii=False)
    ck.check(cmd.outcome == "succeeded" and "keep-this-word" in body, "read_logs runtime succeeds", cmd.brief())
    ck.check(TOKEN[:12] not in body and TOKEN[20:] not in body, "both split canaries are redacted", body[:600])
    ck.eq(controls(body, keep=""), [], "no control character in entries")


# -- the test hooks (testSeams of trust-boundary@v1) --------------------------

SWAP = "AIBOX_TEST_TR_SWAP_AFTER_READ"
BEFORE_WRITE = "AIBOX_TEST_TR_BEFORE_WRITE"


def write_plan(directory, name, changes):
    """The file of a test hook: a JSON array of changes, applied in order, paths relative to the project root."""
    path = os.path.join(directory, name)
    with open(path, "w") as fh:
        fh.write(changes if isinstance(changes, str) else json.dumps(changes))
    return path


def bad_plans(directory):
    """Files that are missing, not readable or not in the form; a directory cannot be read by any user."""
    os.makedirs(os.path.join(directory, "a-directory"), exist_ok=True)
    return [("missing", os.path.join(directory, "absent.json")),
            ("not readable", os.path.join(directory, "a-directory")),
            ("not JSON", write_plan(directory, "p1", "[{")),
            ("an object", write_plan(directory, "p2", {"path": "x", "content": "y"})),
            ("no path", write_plan(directory, "p3", [{"content": "y"}])),
            ("no change member", write_plan(directory, "p4", [{"path": "x"}]))]


@journey("j-lc-43-swap-after-read", "feature")
def swap_after_read(c, ck):
    if not c.env.trtest:
        raise Skip("missing input: --trtest (aibox built with -tags trtest)")
    files = {".devcontainer/devcontainer.json": {"build": {"dockerfile": "Dockerfile"}},
             ".devcontainer/Dockerfile": "FROM %s\n" % IMG}
    changed = "FROM %s\nRUN true\n" % IMG
    w = c.world("swap", files)
    digest = w.digest()
    plan = write_plan(w.base, "swap.json", [{"path": ".devcontainer/Dockerfile", "content": changed}])
    env = {SWAP: plan}
    cmd = w.run("build", "--yes", "--expected-input-digest", digest, binary=c.env.trtest, env_extra=env)
    with open(os.path.join(w.root, ".devcontainer", "Dockerfile")) as fh:
        ck.eq(fh.read(), changed, "control: the change took place")
    ck.eq((cmd.env or {}).get("inputDigest"), digest, "the digest describes the bytes that were read")
    ck.check(cmd.code == "input_changed" and not cmd.dc("build"), "the second comparison answers input_changed",
             cmd.brief())
    w2 = c.world("release", files)
    cmd = w2.run("build", "--yes", "--expected-input-digest", w2.digest(), env_extra=env)
    ck.check(cmd.exit != 0 and not cmd.dc("build"), "the release build refuses the variable", cmd.brief())


@journey("j-lc-43-swap-file-not-in-form", "feature")
def swap_bad_plan(c, ck):
    if not c.env.trtest:
        raise Skip("missing input: --trtest (aibox built with -tags trtest)")
    w = c.world("badswap")
    digest = w.digest()
    flags = ["--yes", "--expected-input-digest", digest]
    cmd = w.run("build", *flags, binary=c.env.trtest, env_extra={SWAP: write_plan(w.base, "ok.json", [])})
    ck.check(cmd.exit == 0 and cmd.dc("build"), "control: an empty list of changes is accepted", cmd.brief())
    for label, plan in bad_plans(w.base):
        cmd = w.run("build", *flags, binary=c.env.trtest, env_extra={SWAP: plan})
        ck.check(cmd.exit != 0 and not cmd.dc("build"), label + ": non-zero exit and no build", cmd.brief())


# -- J-TR-15: harness merge against links ------------------------------------

def tree(path):
    out = {}
    for dp, dirs, files in os.walk(path):
        for f in files + [d for d in dirs if os.path.islink(os.path.join(dp, d))]:
            p = os.path.join(dp, f)
            out[os.path.relpath(p, path)] = os.readlink(p) if os.path.islink(p) else open(p, "rb").read()
    return out


MERGE = S.REPO / "docs" / "specs" / "harness-state" / "v2" / "fixtures" / "merge"
HOOKS = next(c for c in S.load(MERGE / "cases.json") if c["id"] == "hooks-claude")


def harness_project(project):
    """A project of the fixture case hooks-claude (harness-state@v2): selected harness and its files before."""
    os.makedirs(os.path.join(project, ".devcontainer"))
    with open(os.path.join(project, ".devcontainer", "devcontainer.json"), "w") as fh:
        json.dump({"image": S.IMAGE, "features": {"ghcr.io/projectious-work/aibox-features/ai/claude:1": {}}}, fh)
    before = MERGE / HOOKS["before"]
    target = os.path.join(project, ".claude", before.name)
    os.makedirs(os.path.dirname(target))
    shutil.copy(before, target)
    return target


def harness_run(c, project, binary=None, plan=None):
    env = {"PATH": "/usr/bin:/bin", "HOME": project + "-home", "LANG": "C.UTF-8"}
    if plan:
        env[BEFORE_WRITE] = plan
    os.makedirs(env["HOME"], exist_ok=True)
    argv = [binary or c.env.harness, "merge", "--source", str(MERGE / HOOKS["source"]), "--project", project,
            "--harness", "claude", "--kind", "hooks", "--format", "json"]
    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=120, cwd=project)


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def need_race_binary(c):
    if not c.env.harness_trtest:
        raise Skip("missing input: --harness-trtest (aibox-harness built with -tags trtest)")
    return c.env.harness_trtest


def race_project(c, name):
    w = c.world(name)
    project = os.path.join(w.base, "hm", "project")
    return w, project, harness_project(project)


def race(what, where):
    """TR-060: the target or its parent folder becomes a link between the read and the write."""
    def fn(c, ck):
        binary = need_race_binary(c)
        w, project, target = race_project(c, "race")
        name = os.path.basename(target)
        other = os.path.join(project, "elsewhere") if where == "inside" else os.path.join(w.base, "hm", "outside")
        os.makedirs(other)
        shutil.copy(target, os.path.join(other, name))
        if what == "target":
            link, to = os.path.join(".claude", name), os.path.join(other, name)
        else:
            link, to = ".claude", other
        state = tree(other)
        plan = write_plan(w.base, "race.json", [{"path": link, "symlink": to}])
        res = harness_run(c, project, binary, plan)
        swapped = os.path.join(project, link)
        ck.check(os.path.islink(swapped) and os.readlink(swapped) == to,
                 "control: the link is in place after the run", os.path.islink(swapped))
        ck.check(res.returncode != 0, "refused", (res.returncode, res.stdout[-400:], res.stderr[-400:]))
        ck.eq(tree(other), state, "the directory behind the link is byte-equal")
    return fn


for _what in ("target", "parent"):
    for _where in ("outside", "inside"):
        journey("j-tr-15-race-%s-link-%s" % (_what, _where), "harness", invariants=False)(race(_what, _where))


@journey("j-tr-15-race-twin", "harness", invariants=False)
def race_twin(c, ck):
    binary = need_race_binary(c)
    w, project, target = race_project(c, "twin")
    before = read_bytes(target)
    plan = write_plan(w.base, "harmless.json", [{"path": "harmless.txt", "content": "changed\n"}])
    res = harness_run(c, project, binary, plan)
    harmless = os.path.join(project, "harmless.txt")
    ck.check(os.path.exists(harmless) and read_bytes(harmless) == b"changed\n", "control: the change took place")
    ck.check(res.returncode == 0 and read_bytes(target) != before, "a harmless change of another file: the merge writes",
             (res.returncode, res.stdout[-400:], res.stderr[-400:]))


@journey("j-tr-15-race-file-not-in-form", "harness", invariants=False)
def race_bad_plan(c, ck):
    binary = need_race_binary(c)
    for label, plan in [("empty list", None)] + bad_plans(c.world("plans").base):
        w, project, target = race_project(c, "bad")
        before = read_bytes(target)
        if plan is None:
            res = harness_run(c, project, binary, write_plan(w.base, "ok.json", []))
            ck.check(res.returncode == 0, "control: an empty list of changes is accepted",
                     (res.returncode, res.stderr[-400:]))
            continue
        res = harness_run(c, project, binary, plan)
        ck.check(res.returncode != 0 and read_bytes(target) == before, label + ": non-zero exit, nothing written",
                 (res.returncode, res.stderr[-300:]))
    if not c.env.harness:
        return
    w, project, target = race_project(c, "release")
    before = read_bytes(target)
    res = harness_run(c, project, None, write_plan(w.base, "ok.json", []))
    ck.check(res.returncode != 0 and read_bytes(target) == before, "the release build refuses the variable",
             (res.returncode, res.stderr[-300:]))


@journey("j-tr-15-links", "harness", invariants=False)
def harness_links(c, ck):
    if not c.env.harness:
        raise Skip("missing input: --harness (aibox-harness)")
    w = c.world("hm")
    base = os.path.join(w.base, "hm")
    ok = os.path.join(base, "ok")
    target = harness_project(ok)
    before = open(target, "rb").read()
    first = harness_run(c, ok)
    ck.check(first.returncode == 0 and open(target, "rb").read() != before, "control: the undisturbed merge writes",
             (first.returncode, first.stdout[-600:], first.stderr[-600:]))
    name = os.path.basename(target)
    for label in ("parent directory", "target file"):
        project = os.path.join(base, label.split()[0])
        outside = project + "-outside"
        target = harness_project(project)
        os.makedirs(outside)
        shutil.copy(target, os.path.join(outside, name))
        if label == "parent directory":
            shutil.rmtree(os.path.dirname(target))
            os.symlink(outside, os.path.dirname(target))
        else:
            os.unlink(target)
            os.symlink(os.path.join(outside, name), target)
        state = tree(outside)
        res = harness_run(c, project)
        ck.check(res.returncode != 0, label + " replaced by a link: refused", (res.returncode, res.stdout[-400:]))
        ck.eq(tree(outside), state, label + ": the outside directory is byte-equal")


# -- J-LC-52: records of an older aibox ---------------------------------------

@journey("j-lc-52-older-records", "records")
def older_records(c, ck):
    w = c.world("old", running=True)
    for name in ("record.remove-succeeded.json", "record.validated-only.json", "record.partial-reconciled.json"):
        rec = json.loads(json.dumps(S.load(S.FIX / "records" / name)).replace("/tmp/lc/P", w.root))
        w.seed_record(rec)
    seeded = json.dumps(w.records(), sort_keys=True)
    ck.check(w.run("status").env is not None, "status reads a store with older records")
    ck.eq(json.dumps(w.records(), sort_keys=True), seeded, "no record is rewritten")
    digest = w.digest()
    cmd = w.run("build", "--no-input")
    refused(ck, cmd, "not_authorized", "a member without an earlier delegated run")
    succeeds(ck, yes(w, digest, "build"), "confirmed build")
    w2 = c.world("fresh")
    cmd = w2.run("up")
    succeeds(ck, cmd, "with no container the first up asks nothing")
    ck.check(cmd.dc("up"), "up ran", cmd.sequence())


# -- J-TR-17 --------------------------------------------------------------

@journey("j-tr-17-fake-mounts-parent-without-option", "gitroot", invariants=False)
def gitroot_control(c, ck):
    """Negative control: the fake CLI mounts the parent when the option is absent."""
    w = c.world("ctl", {".devcontainer/devcontainer.json": {"image": IMG}, ".git/config": "[core]\n\tworktree = ../..\n"})
    w.save_cfg()
    for flags, want in (([], w.parent), (["--mount-workspace-git-root", "false"], w.root)):
        subprocess.run([getattr(c.env, "cli_standin", None) or w.devcontainer, "up", "--workspace-folder", w.root, "--config", w.config] + flags, check=True,
                       capture_output=True, timeout=120)
        sources = [m["Source"] for x in w.state()["containers"].values() for m in x["mounts"] if m["Type"] == "bind"]
        ck.check(want in sources, "the fake mounts %s with %s" % (os.path.basename(want), flags), sources)
        w.set_state({"containers": {}, "volumes": {}, "images": [], "faultUses": {}, "done": []})


def cases(env):
    for name, group, fn in REGISTRY:
        yield name, group, (lambda ck, fn=fn: fn(env, ck))
