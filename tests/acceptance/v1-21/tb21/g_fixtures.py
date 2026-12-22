"""Journeys with their own fixtures (J-OI-13, J-OI-26) and what changed in J-LC-09, J-LC-10 and J-LC-23."""

import json
import os

from . import spec as S
from .check import Skip
from .g_journeys import IMG, MEMBER, member, refused, run, succeeds
from .g_scenarios import Run, differences
from .world import Mcp

OI = S.OI / "fixtures"
PARITY = {c["id"]: c for c in S.load(OI / "parity" / "cases.json")}
ABSENT = S.load(S.OI / "interfaces.json")["registry"]["absent"]
REGISTRY = []


def journey(name, group, invariants=True):
    def deco(fn):
        fn.invariants = invariants
        REGISTRY.append((name, "journeys-" + group, run(fn)))
        return fn
    return deco


# -- J-OI-13 with its fixtures ------------------------------------------------

def logs_case(parity_id, scenario=None, result=None, fail=False, request_id=None):
    """A parity case of read_logs from the runtime source; `scenario` and `result` replace those of the case."""
    def fn(c, ck):
        case = PARITY[parity_id]
        name = scenario or case["scenario"].replace(":", "-")
        spec = S.load(OI / "scenarios" / (name + ".json"))
        base = Run(c.env, spec["base"].split(":")[1])
        w = base.w
        c.worlds.append(w)
        call = spec["logsCall"]
        w.cfg["logs"] = {"stdout": call["stdout"], "stderr": call["stderr"], "exit": 1 if fail else call["exit"]}
        operations = [o for o in w.policy_doc()["operations"] if o != "read_logs"]
        if case["policy"] == "logs":
            operations = S.load(OI / "policy" / "operator-policy.logs.json")["operations"]
        w.policy_over = {"operations": operations}
        w.write_policy()
        golden = S.load(S.OI / (result or case["expect"]["result"]))
        values = {"<C1>": MEMBER, "<ROOT>": w.root, "<POLICY>": w.policy_path,
                  "<ID>": request_id or golden["requestId"]}
        argv = []
        for a in case["cli"]["argv"]:
            if a.startswith("<") and a not in values:
                a = "sha256:" + "9" * 64
            argv.append(values.get(a, a))
        cmd = w.aibox_command(argv)
        ck.check(cmd.env is not None, "one result envelope", cmd.brief())
        if cmd.env is not None:
            want = base.normalize(golden)
            want["requestId"] = values["<ID>"]
            got = base.normalize(cmd.env)
            ck.check(got == want, "the result equals " + (result or case["expect"]["result"]), differences(got, want))
        ck.eq(cmd.exit, {"succeeded": 0}.get(golden["outcome"], case["expect"]["exit"] if not fail else 5),
              "exit status")
        logs = [x["argv"] for x in w.log("calls.log") if x["role"] == "docker" and x["argv"][:1] == ["logs"]]
        if golden["outcome"] == "succeeded" or fail:
            ck.eq(logs, [["logs", "--tail", "6", "--timestamps", MEMBER]], "the argument vector of the source")
        else:
            ck.eq(logs, [], "no logs call")
        ck.check(not cmd.effects() and not w.records(), "no effect and no record", cmd.sequence())
    return fn


journey("j-oi-13-fixture-r04", "output")(logs_case("p06-logs-runtime"))
journey("j-oi-13-fixture-r15-split-canary", "output")(logs_case(
    "p06-logs-runtime", "oi-logs-runtime-split", "fixtures/results/r15-logs-runtime-split-canary.json"))
journey("j-oi-13-fixture-r05-not-in-policy", "output")(logs_case("p07-logs-runtime-not-in-policy"))
journey("j-oi-13-fixture-r06-stale-digest", "output")(logs_case("p08-logs-runtime-stale-digest"))
journey("j-oi-13-fixture-r14-no-resource-id", "output")(logs_case("p32-logs-runtime-no-resource-id"))
journey("j-oi-13-fixture-r12-child-failed", "output")(logs_case(
    "p06-logs-runtime", result="fixtures/results/r12-logs-child-failed.json", fail=True))


# -- J-OI-26 with its fixtures ------------------------------------------------

def hook_fixture_world(c, policy_name):
    w = c.world(policy_name, {".devcontainer/devcontainer.json": S.load(OI / "hooks" / "devcontainer.json")})
    w.cfg["executeHooks"] = True
    doc = S.load(OI / "policy" / ("operator-policy.%s.json" % policy_name))
    mine = w.policy_doc()
    for key in ("principal", "allowedRoots", "executables"):
        doc[key] = mine[key]
    doc["runtimeContexts"] = mine["runtimeContexts"]
    grants, doc["grants"] = doc["grants"], []
    w.policy_over = doc
    w.write_policy()
    digest = w.digest()
    doc["grants"] = [dict(g, projectRoot=w.root, configPath=w.config, inputDigest=digest) for g in grants]
    w.write_policy()
    return w, digest


@journey("j-oi-26-hook-grant-refused", "hook")
def oi26_refused(c, ck):
    w, digest = hook_fixture_world(c, "hook-refused")
    cmd = w.mcp("start_environment", w.tool_args("oi-26-a", digest))
    refused(ck, cmd, "not_authorized", "grant without allowHostHooks")
    ck.eq(w.log("hooks.log"), [], "no hook ran")
    cmd = w.run("up", "--no-input")
    refused(ck, cmd, "not_authorized", "up --no-input")
    cmd = w.run("up", "--yes", "--expected-input-digest", digest)
    succeeds(ck, cmd, "the confirmed up")
    ck.eq(len(cmd.dc("up")), 1, "one up")


@journey("j-oi-26-hook-grant-allowed", "hook")
def oi26_allowed(c, ck):
    w, digest = hook_fixture_world(c, "hook-allowed")
    cmd = w.mcp("start_environment", w.tool_args("oi-26-b", digest))
    succeeds(ck, cmd, "grant with allowHostHooks")
    ck.eq(len(cmd.dc("up")), 1, "one up")
    ck.eq(len(w.log("hooks.log")), 1, "the hook ran once")


@journey("j-oi-26-absent-names", "hook")
def oi26_absent(c, ck):
    w = c.world("absent")
    with open(os.path.join(w.base, "mcp-err"), "wb") as err:
        for context in (["local"], ["operator", "--policy", w.policy_path, "--requester", "agent-1"]):
            s = Mcp([w.aibox, "mcp", "serve", "--context"] + context, w.env(), w.root, err)
            try:
                s.initialize()
                listed = (s.request("tools/list") or {}).get("result", {}).get("tools") or []
            finally:
                s.close()
            names = [t["name"] for t in listed]
            ck.check(names, context[0] + ": tools are listed", names)
            ck.eq([n for n in names if n in ABSENT], [], context[0] + ": no absent tool")


# -- J-LC-09 step 10, J-LC-10 step 6 ------------------------------------------

def hook_files():
    return {".devcontainer/devcontainer.json": {"image": IMG, "initializeCommand": "echo v121-hook"}}


@journey("j-lc-09-typed-confirmation-of-a-hook", "hook")
def lc09(c, ck):
    w = c.world("lc09", hook_files())
    w.cfg["executeHooks"] = True
    digest = w.digest()
    short = digest.split(":")[-1][:12]
    cmd = w.pty(["up"] + w.common("tty-a", "json"), [(short, "000000000000")])
    ck.check("echo v121-hook" in cmd.err and "runs on this computer with your rights" in cmd.err,
             "the summary shows the command and the sentence before the prompt", cmd.err[-600:])
    ck.check(cmd.code == "not_authorized" and not cmd.effects(), "a wrong text: not_authorized, no delegated call",
             (cmd.brief(), cmd.sequence()))
    ck.eq(w.log("hooks.log"), [], "no hook ran")
    cmd = w.pty(["up"] + w.common("tty-b", "json"), [(short, short)])
    ck.check(cmd.exit == 0 and cmd.dc("up"), "the typed digest runs up", cmd.brief())


@journey("j-lc-10-allow-host-hooks-grant", "hook")
def lc10(c, ck):
    for allow in (False, True):
        w = c.world("lc10", hook_files())
        w.cfg["executeHooks"] = True
        digest = w.digest()
        w.grant("build_environment", digest, allowHostHooks=allow)
        w.grant("start_environment", digest, allowHostHooks=allow)
        cmd = w.mcp("build_environment", w.tool_args("b", digest))
        succeeds(ck, cmd, "build_environment with allowHostHooks %s" % allow)
        ck.eq(w.log("hooks.log"), [], "build runs no hook")
        cmd = w.mcp("start_environment", w.tool_args("s", digest))
        if allow:
            succeeds(ck, cmd, "start_environment with allowHostHooks")
            ck.check(cmd.dc("up") and len(w.log("hooks.log")) == 1, "one up, the hook ran", cmd.sequence())
        else:
            refused(ck, cmd, "not_authorized", "start_environment without allowHostHooks")


# -- J-LC-23: the exec vector of attach ---------------------------------------

def attach(w, *more, **env):
    before = len(w.log("calls.log"))
    cmd = w.aibox_command(["attach", "--project", w.root, "--runtime-context", "fake", "--policy", w.policy_path,
                           *more], env_extra=dict({"TERM": "xterm"}, **env))
    calls = w.log("calls.log")[before:]
    return cmd, [x for x in calls if x["role"] == "devcontainer" and x["argv"][:1] == ["exec"]], calls


def without_compose_path(argv):
    if "--docker-compose-path" in argv:
        i = argv.index("--docker-compose-path")
        return argv[:i] + argv[i + 2:]
    return argv


def vector(w, *command):
    return ["exec", "--workspace-folder", w.root, "--config", w.config, "--docker-path", w.runtime,
            "--mount-workspace-git-root", "false", "--container-id", MEMBER, *command]


@journey("j-lc-23-attach-vector", "gitroot")
def lc23(c, ck):
    w = c.world("lc23", running=True)
    w.cfg["behaviour"] = {"exec": {"exit": 7, "stdout": "v121-banner\n", "stderr": "", "effect": "none"}}
    cmd, execs, _ = attach(w)
    ck.eq([without_compose_path(x["argv"]) for x in execs], [vector(w, "bash")], "the exec vector")
    ck.check(execs and "TERM" in execs[0]["env"], "TERM is passed")
    ck.check("v121-banner" in cmd.out and cmd.exit == 7, "banner on stdout, exit status of the child", cmd.brief())
    for harness, path in (("claude", "/usr/local/bin/claude"), ("openai", "/usr/local/bin/codex"),
                          ("continue", "/usr/local/bin/cn")):
        cmd, execs, _ = attach(w, "--harness", harness)
        ck.eq([without_compose_path(x["argv"]) for x in execs], [vector(w, path)], harness + ": the exec vector")
    for harness in ("cursor", "mistral", "nosuch"):
        cmd, execs, calls = attach(w, "--harness", harness)
        ck.check(cmd.exit == 2 and not calls, harness + ": exit 2 and no child call", cmd.brief())


def cases(env):
    for name, group, fn in REGISTRY:
        yield name, group, (lambda ck, fn=fn: fn(env, ck))
