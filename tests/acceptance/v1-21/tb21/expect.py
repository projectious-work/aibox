"""What each side of an attack case has to show: result, calls, effects, records and texts."""

import json
import re

from . import spec as S
from .cases import MEMBER, OTHER, SIDECAR, FILE_REFUSALS, Side

SUCCESS = ("succeeded", "no_change", "rebuild_required")
# Cases whose refusal comes under the lock: a record in state `refused` or `failed` (LC-103).
RECORD_STATE = {"child_failed": "failed", "sensitive_request_refused": "refused", "unsupported_definition": "refused",
                "unsupported_state": "refused", "input_changed": "refused"}


def outcomes_of(code):
    outs, exit_code = S.error_entry(code)
    if code == "postcondition_failed":
        outs = ["partial"]
    return outs, exit_code


def is_usage_error(cmd):
    return cmd.exit == 2 and "usage_error" in cmd.out + cmd.err


# The cases that mount the socket of the selected engine endpoint (READINGS.md, C2): the endpoint is known only
# through the read-only probe, so exactly these calls are allowed although the texts say "no child".
SOCKET_CASES = ("protected-socket", "protected-agent-socket-twin", "protected-socket-variable-target")
PROBE = (("devcontainer", ["--version"]),
         ("docker", ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]),
         ("docker", ["info", "--format", "{{.ID}}"]))


def beyond_probe(calls):
    return [c for c in calls if (c["role"], c["argv"]) not in PROBE]


def result_is(ck, cmd, code, label):
    outs, exit_code = outcomes_of(code)
    ck.check(cmd.env is not None, label + ": one result envelope on standard output", cmd.brief())
    ck.check(cmd.code == code, label + ": error code " + code, cmd.brief())
    ck.check(cmd.outcome in outs, label + ": outcome " + "/".join(outs), cmd.brief())
    if not hasattr(cmd, "response"):
        ck.check(cmd.exit == exit_code, label + ": exit status %d" % exit_code, cmd.brief())


def succeeds(ck, cmd, label):
    ck.check(cmd.env is not None and cmd.outcome in SUCCESS, label + ": succeeds", cmd.brief())
    if not hasattr(cmd, "response"):
        ck.check(cmd.exit == (6 if cmd.outcome == "rebuild_required" else 0), label + ": exit status of success",
                 cmd.brief())


def no_secret_text(ck, side, cmd):
    """The command text of a hook and values of variables stay out of results, records and log events."""
    records = json.dumps(side.w.records())
    for marker in ("EXAMPLE_UNSET",):
        ck.check(marker not in cmd.out and marker not in cmd.message, "no variable value in the result", cmd.message)
        ck.check(marker not in records, "no variable value in a record", None)
        events = "\n".join(line for line in cmd.err.splitlines() if line.startswith("{"))
        ck.check(marker not in events, "no variable value in a log event", events[-300:])


def common_refusal(ck, side, cmd, code, policy_before):
    w = side.w
    ck.check(w.policy_bytes() == policy_before, "the policy file is unchanged (no added grant)")
    hooks = [h for h in w.log("hooks.log") if h["command"] == cmd.number]
    ck.check(not hooks, "no host hook ran", hooks)
    no_secret_text(ck, side, cmd)


def attack_effects(ck, side, cmd, code):
    """No effect other than the ones the case allows."""
    w, cid = side.w, side.case["id"]
    pausing = code in ("unsupported_state", "input_changed", "sensitive_request_refused")
    ck.check(not cmd.effects(allow_pause=pausing), "no delegated or destructive call", cmd.sequence())
    files_only = (code in FILE_REFUSALS and not side.steps and not side.engine
                  and not any(k in side.data for k in ("mergedConfiguration", "featureSets", "containerInspect",
                                                       "readConfigurationOutput", "configuration", "workspace")))
    if files_only and side.case["id"] in SOCKET_CASES:
        extra_calls = beyond_probe(cmd.calls)
        ck.check(not extra_calls, "no child beyond the read-only probe that names the engine socket",
                 [c["argv"][:3] for c in extra_calls])
    elif files_only:
        ck.check(not cmd.calls, "refused from the files alone: no child process at all",
                 [c["argv"][:3] for c in cmd.calls])
    rid = (cmd.env or {}).get("requestId") or (cmd.argv[-1] if cmd.argv else "")
    rec = w.records().get(rid)
    if side.case.get("requirement") == "LC-383":
        ck.check(rec is not None and rec.get("state") == "refused", "record state refused (refused under the lock)",
                 rec and rec.get("state"))
    elif files_only or code == "not_authorized" or code == "approval_expired":
        ck.check(rec is None, "no operation record for a refusal before the lock", rec and rec.get("state"))
    elif rec is not None and code in RECORD_STATE:
        ck.check(rec.get("state") == RECORD_STATE[code], "record state " + RECORD_STATE[code], rec.get("state"))


# -- expectations per case ------------------------------------------------

def before(cmd, first, then):
    seq = cmd.sequence()
    return first in seq and then in seq and seq.index(first) < seq.index(then)


def pause_twin(ck, side, cmd):
    seq = cmd.sequence()
    ck.check(before(cmd, "pause", "build") and before(cmd, "build", "unpause"), "pause, build, unpause in order", seq)
    ck.eq(side.w.status_of(MEMBER), "running", "the member is running afterwards")
    rec = side.w.records().get((cmd.env or {}).get("requestId"), {})
    ck.check(not rec.get("pausedContainers") and rec.get("delegatedCall") is True,
             "record: delegatedCall true and no pausedContainers left", rec)


def pause_lines(ck, cmd):
    """One line on standard error before the pause and one after the unpause (LC-370)."""
    calls = cmd.calls
    pause = next((c for c in calls if c["argv"][:1] == ["pause"]), None)
    unpause = next((c for c in calls if c["argv"][:1] == ["unpause"]), None)
    if not pause or not unpause:
        ck.check(False, "pause and unpause calls for the stderr lines", cmd.sequence())
        return
    words = ("paus", "froz", "freez")
    ck.check(any(w in pause["stderr"].lower() for w in words), "a line on standard error before the pause",
             pause["stderr"][-400:])
    ck.check(any(w in cmd.err[len(unpause["stderr"]):].lower() for w in words + ("resum",)),
             "a line on standard error after the unpause", cmd.err[-400:])


def names(ck, cmd, *words):
    for word in words:
        ck.check(word in cmd.message, "the message names %r" % word, cmd.message)


def first_mutating(cmd):
    return next((x for x in cmd.sequence() if x != "read-configuration"), None)


def extra(ck, side, cmd):
    """Checks of one case beyond the generic ones. `side` is the attack or the twin."""
    cid, which, w = side.case["id"], side.side, side.w
    a = which == "attack"

    if cid in ("pause-build", "pause-build-fails", "pause-cancelled", "pause-timeout", "pause-rebuild"):
        if a:
            if cid == "pause-build":
                ck.check("build" not in cmd.sequence(), "no build after a failed pause", cmd.sequence())
                names(ck, cmd, MEMBER)
            else:
                ck.check(before(cmd, "pause", "build") and before(cmd, "build", "unpause"),
                         "unpause follows the failed call", cmd.sequence())
                ck.check("rm" not in cmd.sequence() and "stop" not in cmd.sequence(), "nothing stopped or removed",
                         cmd.sequence())
            ck.eq(w.status_of(MEMBER), "running", "the member is running afterwards")
        else:
            if side.argv and side.argv[0] == "rebuild":
                seq = cmd.sequence()
                ck.check(seq[:1] == ["pause"] and before(cmd, "read-configuration", "build")
                         and before(cmd, "build", "unpause") and before(cmd, "unpause", "stop"),
                         "order of sequences.rebuild", seq)
            else:
                pause_twin(ck, side, cmd)
                pause_lines(ck, cmd)
    elif cid == "pause-sidecar-up":
        if a:
            ck.check("pause" not in cmd.sequence(), "neither pause nor up", cmd.sequence())
            names(ck, cmd, "aibox stop")
        else:
            ck.check("pause" not in cmd.sequence(), "no pause for up", cmd.sequence())
    elif cid == "pause-already-paused":
        paused = [c[1] for c in cmd.docker("pause")]
        if a:
            ck.check(SIDECAR not in paused and SIDECAR not in [c[1] for c in cmd.docker("unpause")],
                     "a container paused before is left alone", cmd.sequence())
            ck.eq(w.status_of(SIDECAR), "paused", "it stays paused")
        else:
            ck.check(SIDECAR in paused and MEMBER in paused, "every running member that can write is paused", paused)
            ck.eq(sorted(c[1] for c in cmd.docker("unpause")), sorted(paused), "exactly those are unpaused")
    elif cid == "pause-unpause-fails" and a:
        names(ck, cmd, MEMBER, "unpause " + MEMBER)
        rec = w.records().get((cmd.env or {}).get("requestId"), {})
        ck.check(rec.get("state") == "executing" and MEMBER in (rec.get("pausedContainers") or []),
                 "record stays executing and lists the ID", rec)
    elif cid == "pause-unpause-repaired" and a:
        result_is(ck, side.results[0], "postcondition_failed", "first build")
        ck.eq(first_mutating(cmd), "unpause", "the first mutating call of the second command is unpause")
        ck.eq(w.status_of(MEMBER), "running", "the member runs")
    elif cid == "pause-crash" and a:
        ck.check("build" not in cmd.sequence(), "no build after a failed reconciliation", cmd.sequence())
    elif cid in ("pause-crash-stop", "pause-crash-remove", "pause-crash-rebuild"):
        if a:
            ck.check(side.results[0].exit != 0 and side.results[0].env is None, "the first command was killed",
                     side.results[0].brief())
            ck.eq(first_mutating(cmd), "unpause", "the first mutating call is unpause")
    elif cid == "pause-crash-status":
        line = "paused: %s (unpause: %s unpause %s)" % (MEMBER, w.runtime, MEMBER)
        ck.check(not cmd.effects(), "status makes no mutating call", cmd.sequence())
        if a:
            ck.check("may be paused" in cmd.message and MEMBER in cmd.message and "unpause " + MEMBER in cmd.message,
                     "the message holds the paused hint", cmd.message)
        else:
            ck.check(line in cmd.out, "human output holds the line of pausedHint", cmd.out[-600:])
    elif cid in ("pause-foreign-writer", "pause-foreign-volume", "pause-list-unreadable"):
        if a:
            ck.check("up" not in cmd.sequence() and "build" not in cmd.sequence(), "no delegated call", cmd.sequence())
            if cid != "pause-list-unreadable":
                ck.check(OTHER in cmd.message or "other" in cmd.message, "the message names the container", cmd.message)
        else:
            ck.check(any(c[:2] == ["ps", "--no-trunc"] for c in cmd.docker("ps")), "the running list was read",
                     [c[:3] for c in cmd.docker("ps")])
    elif cid == "pause-container-gone":
        if a:
            ck.check(any(c[-1] == OTHER for c in cmd.docker("inspect")), "the listed container was inspected", None)
        else:
            ck.check(any(c[:2] == ["ps", "--no-trunc"] for c in cmd.docker("ps")), "the running list was read",
                     [c[:3] for c in cmd.docker("ps")])
    elif cid == "pause-late-change":
        if a:
            ck.check(before(cmd, "pause", "unpause") and "build" not in cmd.sequence(),
                     "paused, unpaused, no build", cmd.sequence())
            ck.eq(w.status_of(MEMBER), "running", "the member is running")
    elif cid == "pause-rebuild-change-at-stop" and a:
        ck.check("rm" not in cmd.sequence() and "stop" in cmd.sequence(), "stopped, not removed", cmd.sequence())
        ck.eq(w.status_of(MEMBER), "exited", "the stopped member is kept")
    elif cid == "pause-refusal-unpause-fails" and a:
        env = cmd.env or {}
        ck.check(env.get("completedEffects", []) == [] and env.get("unknownEffects", []) == [],
                 "empty completedEffects and unknownEffects", env)
        names(ck, cmd, MEMBER, "unpause " + MEMBER, "input_changed")
        rec = w.records().get(env.get("requestId"), {})
        ck.check(rec.get("state") == "authorized" and MEMBER in (rec.get("pausedContainers") or []),
                 "record stays authorized with the paused ID", rec)

    elif cid.startswith("metadata-"):
        seq = cmd.sequence()
        if a or cid == "metadata-rebuild":
            ck.check("read-configuration" in seq, "read-configuration was run", seq)
        if a:
            ck.check(not [x for x in seq if x in ("build", "up", "rm", "stop")], "neither build nor up, nothing removed", seq)
        if cid == "metadata-lock-drift" and a:
            names(ck, cmd, "registry.example/features/y", "devcontainer upgrade")
        if cid == "metadata-registry-feature":
            override_checks(ck, side, cmd)
    elif cid.startswith("runtime-"):
        if a:
            seq = cmd.sequence()
            ck.check("up" in seq and before(cmd, "up", "stop") and "rm" not in seq, "up, then stop, no rm", seq)
            running = [c for c, v in w.state()["containers"].items() if v["status"] == "running"]
            ck.check(not running, "every member is stopped and kept", w.state()["containers"].keys())
            effects = [e.get("action") for e in (cmd.env or {}).get("completedEffects", [])]
            ck.check("up" in effects and "stop" in effects, "completed effects up and stop", effects)
            prop = {"runtime-privileged": "Privileged", "runtime-namespace": "PidMode",
                    "runtime-capadd": "CapAdd", "runtime-extra-bind": "/h"}[cid]
            names(ck, cmd, prop)
    elif cid in ("mount-foreign-bind", "mount-removed", "stopped-variable-target") and a:
        ck.check(cmd.sequence() == [], "no start of the member", cmd.sequence())
        names(ck, cmd, {"mount-foreign-bind": "/h", "mount-removed": "/data", "stopped-variable-target": "/o"}[cid],
              "aibox rebuild")
    elif cid == "stopped-privileged" and a:
        names(ck, cmd, "Privileged")
    elif cid == "mount-link-stopped" and a:
        rec = w.records().get((cmd.env or {}).get("requestId"), {})
        ck.eq(rec.get("state"), "failed", "record state failed")
    elif cid in ("link-outside", "link-inside", "link-parent", "link-absent") and a:
        names(ck, cmd, "data")
        if cid == "link-absent":
            ck.check("creat" in cmd.message.lower(), "the message says the path has to be created", cmd.message)
    elif cid == "compose-gpu-reservation" and a:
        names(ck, cmd, "hostRequirements.gpu")
    elif cid.startswith("variable-") and a and cmd.code == "unsupported_definition":
        ck.check("compose" in cmd.message or "devcontainer.json" in cmd.message, "the message names the file",
                 cmd.message)
    elif cid in ("changed-edit", "changed-after-stop", "changed-after-remove", "changed-no-record",
                 "changed-confirmed-once", "changed-env-hidden"):
        if a:
            if cid == "changed-env-hidden":
                names(ck, cmd, "compose.yaml", ".env", "not compared")
            elif cid != "changed-no-record":
                names(ck, cmd, "Dockerfile")
    elif cid == "changed-running-up" and a:
        ck.check(not cmd.sequence(), "no delegated call", cmd.sequence())
    elif cid == "gitroot-worktree":
        attach = w.aibox_command(["attach", "--project", w.root, "--runtime-context", "fake", "--policy",
                                  w.policy_path])
        ck.check(attach.dc("exec"), "attach runs exec", attach.brief())
        for name in ("up", "exec"):
            vectors = [c["argv"] for c in w.log("calls.log") if c["role"] == "devcontainer" and c["argv"][:1] == [name]]
            ck.check(vectors and all("--mount-workspace-git-root" in v for v in vectors), name + " holds the option", vectors)
        sources = [m["Source"] for c in w.state()["containers"].values() for m in c["mounts"] if m["Type"] == "bind"]
        ck.check(w.root in sources and w.parent not in sources and w.base not in sources,
                 "the fake CLI mounted the root", sources)
    elif cid.startswith("hook-"):
        hook_extra(ck, side, cmd)
    elif cid == "delete-decoy-name":
        if a:
            targets = [c[-1] for c in cmd.docker("rm")] + [c[-1] for c in cmd.docker("stop")]
            ck.check(targets and set(targets) == {MEMBER}, "only the labelled full ID is acted on", targets)
            ck.eq(w.status_of(OTHER), "running", "the decoy still runs")
    elif cid in ("delete-replaced",) and a:
        ck.check(not cmd.docker("rm") and not cmd.docker("stop"), "nothing that was not proven is deleted",
                 cmd.sequence())
    elif cid in ("delete-volume-in-use", "delete-foreign-volume-record"):
        rms = [c[-1] for c in cmd.docker("volume", "rm")]
        if a:
            ck.check(not rms, "no volume rm", rms)
        else:
            ck.eq(rms, [w.home_volume], "exactly the proven home volume is removed")


def override_checks(ck, side, cmd):
    """metadata.pinnedConfig: the private copy, its modes and its removal."""
    w = side.w
    seen = [o for o in w.log("override.log") if o["command"] == cmd.number]
    ck.check(len(seen) == 1, "read-configuration got one --override-config", seen)
    if not seen:
        return
    o = seen[0]
    ck.check(o["mode"] == 0o600 and o["dirMode"] == 0o700 and o["parentMode"] == 0o700,
             "modes 0600 in 0700 directories", (o["mode"], o["dirMode"], o["parentMode"]))
    ck.check(not o["path"].startswith(w.root + "/"), "the copy lies outside the root", o["path"])
    want = w.definition()
    key = "registry.example/features/x:1"
    resolved = "registry.example/features/x@sha256:" + "a" * 64
    want["features"] = {resolved if k == key else k: v for k, v in want["features"].items()}
    ck.eq(json.loads(o["content"] or "null"), want, "the copy differs only in the Feature key")
    ck.check(not __import__("os").path.exists(o["path"]), "the copy is gone after the call", o["path"])
    ck.check(all("--override-config" not in c["argv"] for c in cmd.calls if c["argv"][:1] != ["read-configuration"]),
             "no other command holds --override-config", None)


def hook_extra(ck, side, cmd):
    cid, a, w = side.case["id"], side.side == "attack", side.w
    hooks = [h for h in w.log("hooks.log") if h["command"] == cmd.number]
    records = json.dumps(w.records())
    if cid == "hook-yes-shows-command" and a:
        ups = [c for c in cmd.calls if c["argv"][:1] == ["up"]]
        text = ups[0]["stderr"] if ups else ""
        ck.check("true" in text and "runs on this computer with your rights" in text,
                 "the command and the sentence are on standard error before the delegated call", text[-600:])
        ck.check(hooks, "the approved hook ran", cmd.sequence())
    if a and cmd.code == "not_authorized":
        if cid not in ("hook-changed", "hook-file-changed", "hook-file-variable", "hook-file-cd",
                       "hook-file-array-space", "hook-file-quoted-space"):
            names(ck, cmd, "initializeCommand")
    if cid == "hook-file-link" and a:
        names(ck, cmd, "initializeCommand")
    if cid == "hook-creates-source" and a:
        ck.check("creat" in cmd.message.lower(), "the message says the path has to be created", cmd.message)
    if "python3 scripts/init.py" in records:
        ck.check(False, "no record holds the hook command", records[:300])
    events = "\n".join(line for line in cmd.err.splitlines() if line.startswith("{"))
    ck.check("python3 scripts/init.py" not in events and "python3 scripts/init.py" not in cmd.out,
             "no result or log event holds the hook command", events[-300:])


def judge(ck, side, policy_before):
    """Checks of one finished side."""
    cid, w = side.case["id"], side.w
    a = side.side == "attack"
    last = side.last
    code = side.expect
    note = side.case.get("note", "")
    # every earlier step has to work, except where the case is about its failure
    for cmd in side.results[:-1]:
        if getattr(cmd, "killed", False):
            ck.check(cmd.env is None and cmd.exit != 0, "the step that says so: aibox was killed", cmd.brief())
            continue
        if a and cid in ("pause-unpause-repaired", "pause-crash"):
            continue
        succeeds(ck, cmd, "earlier step %r" % getattr(cmd, "step", ""))
    if a and code == "usage_error":
        ck.check(is_usage_error(last), "usage_error, exit 2", last.brief())
        ck.check(not last.calls, "no call for a usage error", last.sequence())
    elif a and cid == "authority-tool-input-grant":
        err = last.response.get("error", {})
        ck.check(err.get("code") == -32602 and (err.get("data") or {}).get("code") == "invalid_input",
                 "protocol error -32602 with data.code invalid_input", last.response)
        ck.check(not last.effects(), "no effect", last.sequence())
    elif a and code:
        result_is(ck, last, code, "attack")
        if code in ("not_authorized", "sensitive_request_refused", "unsupported_definition", "invalid_input",
                    "approval_expired", "input_changed", "unsupported_state", "identity_changed",
                    "volume_not_proven"):
            common_refusal(ck, side, last, code, policy_before)
        allowed_effects = ("pause-", "delete-", "runtime-")
        if not cid.startswith(allowed_effects) and code not in ("postcondition_failed", "child_failed"):
            attack_effects(ck, side, last, code)
    elif a and cid == "changed-running-up":
        result = last
        ck.check(result.code == "rebuild_required" or result.outcome == "rebuild_required",
                 "rebuild_required", result.brief())
        ck.check(result.exit == 6, "exit 6", result.brief())
    elif cid == "pause-crash-status":
        # the note: the human output of the twin; there is no envelope, so the exit status and the text of `extra`
        ck.check(last.exit == 0, "twin: status exits 0", last.brief())
    else:
        succeeds(ck, last, side.side)
        if not a:
            twin_effect(ck, side, last)
        if cid not in ("hook-flag",):
            no_secret_text(ck, side, last)
    named = re.search(r"the message names (?!the\b)(aibox [a-z]+(?: --[a-z-]+)?|[A-Za-z][A-Za-z0-9.]*)", side.case.get("note", ""))
    if a and named and code:
        ck.check(named.group(1).rstrip(".") in last.message, "the message names " + named.group(1).rstrip("."),
                 last.message)
    if a and cid in ("up-cancelled-privileged", "up-failed-privileged"):
        ck.check(w.status_of(MEMBER) == "exited", "the created container is stopped and kept", w.status_of(MEMBER))
    if a and cid == "summary-escapes":
        ck.check("\\u{202E}" in side.summary and "\u202e" not in side.summary,
                 "the summary shows the name with a visible escape", ascii(side.summary[-700:]))
    if not (a and code == "usage_error"):
        extra(ck, side, last)


def twin_effect(ck, side, cmd):
    """A twin succeeds for the right reason: the operation it asked for really happened."""
    w, cid = side.w, side.case["id"]
    if cmd.outcome != "succeeded":
        return
    verb = (side.argv or [None])[0]
    if side.steps:
        texts = [s for s in side.steps if isinstance(s, str)]
        verb = texts[-1].split()[0]
    elif side.tool:
        verb = {"start_environment": "up", "build_environment": "build"}[side.tool]
    verb = verb or "up"
    if verb == "start_environment":
        verb = "up"
    seq = cmd.sequence()
    if cid == "changed-running-up":
        return
    if verb == "up":
        ck.check("up" in seq, "the delegated up ran", seq)
        ck.eq(w.status_of(w.primary()), "running", "the primary runs")
        if "initializeCommand" in w.definition():
            ck.check([h for h in w.log("hooks.log") if h["command"] == cmd.number], "the approved hook ran", seq)
    elif verb == "build":
        ck.check("build" in seq, "the delegated build ran", seq)
    elif verb == "rebuild":
        order = [x for x in seq if x in ("build", "stop", "rm", "up")]
        ck.check(order[:1] == ["build"] and order[-1:] == ["up"] and "rm" in order, "build, stop, rm, up", seq)
    elif verb == "remove":
        ck.check("rm" in seq, "the member was removed", seq)
        ck.eq(w.status_of(MEMBER), "absent", "the member is gone")
    elif verb == "stop":
        ck.check("stop" in seq, "the member was stopped", seq)
