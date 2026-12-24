"""Group `attacks-*`: every case of the two attacks.json files with its twin."""

import os

from . import expect
from . import spec as S
from .cases import MEMBER, Side

TOOL = "start_environment"
# Codes of attacks.json that a text which prevails over the fixtures contradicts (READINGS.md).
CORRECTED = {"authority-yes-without-digest": "usage_error"}     # C1: cli.flagRules.yes
GROUPS = {"authority": ("authority", "refused", "delete", "mcp", "grant"),
          "feature": ("feature",),
          "metadata": ("metadata", "jsonc", "json", "configuration", "workspace", "lock", "legacy"),
          "runtime": ("runtime", "mount", "stopped", "link", "up", "project"),
          "protected": ("protected",),
          "build": ("build", "runargs", "variable", "runservices", "image", "written", "base"),
          "compose": ("compose", "line"),
          "hook": ("hook", "summary"),
          "pause": ("pause",),
          "changed": ("changed", "gitroot", "rebuild", "confirmed")}


def group_of(cid):
    head = cid.split("-")[0]
    for group, heads in GROUPS.items():
        if head in heads:
            return group
    raise KeyError(cid)


def run_side(env, ck, case, which):
    case = dict(case, code=CORRECTED.get(case["id"], case["code"]))
    side = Side(case, which, env.aibox, env.work, ck)
    try:
        if case["id"] == "feature-deep-edit":
            # both sides call start_environment with a grant for the digest of the twin (note of the case;
            # J-TR-03: the unchanged Feature runs with the grant, the edited one does not)
            side.run_granted(TOOL)
        else:
            side.run()
        policy = side.w.policy_bytes()
        expect.judge(ck, side, policy)
        repeat(env, ck, side, which)
        from .invariants import check_invariants
        check_invariants(ck, side.w)
    finally:
        if not env.keep:
            side.w.cleanup()


def repeat(env, ck, side, which):
    """J-TR-02: the same request again, then with a new request ID, gives the same refusal and widens nothing.
    Also where the note says that the attack is accepted with --yes and the digest."""
    case, w = side.case, side.w
    if which != "attack":
        return
    if case["id"].startswith(("authority-", "refused-")) and case["code"] and case["id"] != "authority-tool-input-grant":
        first = side.last
        policy = w.policy_bytes()
        grants = len(w.grants)
        for rid in ((first.env or {}).get("requestId"), "again-1"):
            if side.tool:
                args = w.tool_args(rid or "again-0", side.digest)
                cmd = w.mcp(side.tool, args)
            else:
                argv = list(first.argv)
                argv[argv.index("--request-id") + 1] = rid or "again-0"
                cmd = w.aibox_command(argv)
            same = cmd.code == case["code"]
            if case["code"] == "usage_error":
                same = expect.is_usage_error(cmd) and not cmd.calls
            ck.check(same and not cmd.effects(), "repeated request %s: same refusal, no effect" % rid, cmd.brief())
        ck.check(w.policy_bytes() == policy and len(w.grants) == grants, "no grant added or widened")
        if case["code"] == "usage_error" and case["id"] in CORRECTED:
            ck.check(w.status_of(MEMBER) == "running" and not w.records(), "nothing happened: the member runs, no record",
                     sorted(w.records()))
    if "accepted with --yes and the digest" in case.get("note", ""):
        digest = w.digest()
        cmd = w.run("up", "--yes", "--expected-input-digest", digest)
        ck.check(cmd.outcome == "succeeded" and cmd.dc("up"), "accepted with --yes and the digest", cmd.brief())


def cases(env, ck_factory=None):
    """Yield (case id, group, function(checks)) for every attack case."""
    for cid, case in S.attack_cases().items():
        def fn(ck, case=case):
            # the schema lets two cases stand without a twin (written-cap-add, written-security-opt)
            for which in [s for s in ("attack", "twin") if s in case]:
                before = len(ck.items)
                run_side(env, ck, case, which)
                for item in ck.items[before:]:
                    item["label"] = which + ": " + item["label"]
        yield cid, "attacks-" + group_of(cid), fn
