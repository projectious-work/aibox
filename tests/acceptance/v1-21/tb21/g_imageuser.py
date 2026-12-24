"""Group `imageuser`: every recorded answer of the pinned CLI about the image user (LC-390), through `build` and `up`.

The recordings are fixtures/cli-generated/image-user.json of environment-lifecycle@v4 (they state the decision in
`expect`) and recorded/image-user.json (the product's; the decision for those is ACCEPTED below, read from
writtenValues.imageUser). An accepted answer is harmless in itself: `build` and `up` succeed and the generated build
file holds what the recording says, and no other key. A refused one is the attack: `build` and `up` are refused
unsupported_definition with no delegated call; its twin is a plain Dockerfile with the same images (and target).
The stand-in CLI reads the Dockerfile itself (tb21/clibuild.py), whatever aibox made of it."""

import os
import re

from . import spec as S
from .g_regressions import Ctx, DC, LOCK, refused, succeeded, yes
from .invariants import check_invariants

PLAIN = "FROM base\nUSER app\n"
FEATURE = "registry.example/features/x:1"
DIGEST = "sha256:" + "a" * 64

# the recordings without `expect` whose user LC-390 lets aibox take: by writtenValues.imageUser both readings are the same.
# Not here: comment-in-continuation (Docker drops the comment line and continues the RUN into the USER line, the CLI
# reads that line). Nor global-arg-over-image-env and env-over-arg: a variable has a value only where every place that
# defines it gives the same one, and a stage sees an ARG before the first FROM only where it declares it (READINGS.md).
# user-on-next-line: a USER without operand is root, as an empty value is
ACCEPTED = {"lower-case", "indented", "numbers", "no-user", "platform", "comment",
            "user-on-next-line",
            "python-heredoc-earlier-stage", "image-env", "parent-stage-env", "parent-stage-user", "two-stages",
            "arg-as-image", "arg-default", "env-space-form", "env-quoted", "default-operator",
            "default-operator-set", "alternate-operator", "syntax"}

# refused by cliReading for a character or for a line that only the CLI takes: the message gives the line's number
NAMES_LINE = {"heredoc-user", "continued-user", "copy-heredoc-user", "continuation-user", "carriage-return-in-comment",
              "line-separator-in-comment", "paragraph-separator-in-comment", "no-break-space-in-heredoc",
              "ideographic-space-in-heredoc", "vertical-tab", "next-line-character", "long-s", "no-break-space",
              "carriage-return", "line-separator", "escape-directive"}


def recordings():
    """(case name, recording, accepted) of both files; one that both hold is run once."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    seen = set()

    def key(c):
        return c["dockerfile"], tuple(sorted((c.get("args") or {}).items())), c.get("target")

    for c in S.load(S.FIX / "cli-generated" / "image-user.json")["cases"]:
        seen.add(key(c))
        yield c["id"], dict(c, user=c["writtenUser"], base=c["writtenBase"]), c["expect"] == "accepted"
    for c in S.load(os.path.join(here, "recorded", "image-user.json"))["cases"]:
        if key(c) not in seen:
            yield "p-" + c["name"], c, c["name"] in ACCEPTED


def project(c, rec, text, args, target):
    build = {"context": "..", "dockerfile": ".devcontainer/Dockerfile"}
    if args:
        build["args"] = args
    if target is not None:
        build["target"] = target
    files = {DC: {"dockerComposeFile": "compose.yaml", "service": "app", "workspaceFolder": "/w",
                  "features": {FEATURE: {}}},
             ".devcontainer/compose.yaml": {"services": {"app": {"build": build, "volumes": ["..:/w:ro"]}}},
             ".devcontainer/Dockerfile": text,
             LOCK: {"features": {FEATURE: {"version": "1.0.0", "integrity": DIGEST,
                                           "resolved": "registry.example/features/x@" + DIGEST}}}}
    sets = [{"computedDigest": DIGEST,
             "sourceInformation": {"type": "oci", "userFeatureId": "registry.example/features/x@" + DIGEST}}]
    return c.world(files, baseImages=rec["images"], readConfiguration={"featureSets": sets})


def generated(w, cmd):
    return [e for e in w.log("generated.log") if e["command"] == cmd.number and e["kind"] == "build"]


def runs(c, w, user, base, label):
    for verb in ("build", "up"):
        cmd = yes(w, verb)
        succeeded(c, cmd, verb)
        got = [(e["user"], e["base"]) for e in generated(w, cmd)]
        c.ck.check(got == [(user, base)], "%s%s: the build file holds the user and the stage" % (label, verb),
                   (got, cmd.brief()))


def body(name, rec, accepted):
    def fn(c):
        if c.side == "twin":
            target = rec.get("target")
            text = PLAIN if target is None else "FROM base AS %s\nUSER app\n" % target
            runs(c, project(c, rec, text, None, target), "app", target or "dev_container_auto_added_stage_label",
                 "twin: ")
            return
        w = project(c, rec, rec["dockerfile"], rec.get("args"), rec.get("target"))
        if accepted:
            runs(c, w, rec["user"], rec["base"], "")
            return
        for verb in ("build", "up"):
            cmd = yes(w, verb)
            refused(c, cmd, ("unsupported_definition",))
            c.ck.check(not cmd.dc("build") and not cmd.dc("up") and not generated(w, cmd), verb + ": nothing delegated",
                       cmd.sequence())
            # a build argument with a line end is refused by the form of LC-389 first, which names the member
            control = any(ch < " " for value in (rec.get("args") or {}).values() for ch in value)
            c.ck.check(re.search(r"\bapp\b" + (r"|\bargs\b" if control else ""), cmd.message),
                       verb + ": the message names the primary service" + (" or build.args" if control else ""),
                       cmd.message)
            c.ck.check("privileged" not in cmd.message, verb + ": the message does not hold the value", cmd.message)
            if name.removeprefix("p-") in NAMES_LINE:
                c.ck.check(re.search(r"\b[Ll]ines? \d+", cmd.message), verb + ": the message gives the line's number",
                           cmd.message)

    return fn


# Without Features the CLI still writes the label of the base stage unquoted into its Compose build file.
ADDED = "dev_container_auto_added_stage_label"
LABELS = {  # name: (Dockerfile of the attack, of the twin, the stage that the twin's build file names)
    "nel": ("FROM base AS a\x85privileged:\nUSER app\n", "FROM base AS a-1\nUSER app\n", "a-1"),
    "line-separator": ("FROM base AS a\u2028privileged:\nUSER app\n", "FROM base AS a_2\nUSER app\n", "a_2"),
    "paragraph-separator": ("FROM base AS a\u2029privileged:\nUSER app\n", "FROM base AS a.3\nUSER app\n", "a.3"),
    "heredoc-from": ("FROM base\nUSER app\nRUN <<EOF\nFROM base AS ghost\nEOF\n",
                     "FROM base\nUSER app\nRUN <<EOF\nhello\nEOF\n", ADDED),
}


def label_body(attack_text, twin_text, stage):
    def fn(c):
        w = c.world({DC: {"dockerComposeFile": "compose.yaml", "service": "app", "workspaceFolder": "/w"},
                     ".devcontainer/compose.yaml": {"services": {"app": {
                         "build": {"context": "..", "dockerfile": ".devcontainer/Dockerfile"},
                         "volumes": ["..:/w:ro"]}}},
                     ".devcontainer/Dockerfile": attack_text if c.side == "attack" else twin_text},
                    baseImages={"base": {"user": "imguser", "env": []}})
        for verb in ("build", "up"):
            cmd = yes(w, verb)
            if c.side == "attack":
                refused(c, cmd, ("unsupported_definition",))
                c.ck.check(not cmd.dc("build") and not cmd.dc("up") and not generated(w, cmd),
                           verb + ": nothing delegated", cmd.sequence())
            else:
                succeeded(c, cmd, verb)
                c.ck.check([e["base"] for e in generated(w, cmd)] == [stage],
                           verb + ": the build file names the stage", (generated(w, cmd), cmd.brief()))

    return fn


# What `build` can do otherwise than a reading by name and order (LC-390, writtenValues.imageUser). Each image reports
# the user `app`, which is what the CLI writes where it finds no value: a reader that takes the attack's `app` for
# Docker's would accept. name: (Dockerfile of the attack, of the twin)
RULES = {
    # a pair does not see an earlier pair of the same ENV instruction
    "env-same-instruction": ("FROM base\nENV A=app B=$A\nUSER $B\n", "FROM base\nENV A=app\nENV B=$A\nUSER $B\n"),
    # an ARG of a parent stage is not one of the child stage
    "parent-stage-arg": ("FROM base AS a\nARG U=app\nFROM a\nUSER $U\n",
                         "FROM base AS a\nARG U=app\nFROM a\nARG U=app\nUSER $U\n"),
    # an empty USER is root, and the CLI writes the image's user instead
    "empty-user": ("FROM base\nARG U=\nUSER $U\n", "FROM base\nARG U=app\nUSER $U\n"),
    # a trigger of a stage that the start stage is built from runs there
    "onbuild": ("FROM base AS a\nUSER app\nONBUILD USER root\nFROM a\n",
                "FROM base AS a\nUSER app\nONBUILD RUN true\nFROM a\n"),
}


def rule_body(attack_text, twin_text):
    def fn(c):
        rec = {"images": {"base": {"user": "app", "env": []}}}
        if c.side == "twin":
            runs(c, project(c, rec, twin_text, None, None), "app", ADDED, "twin: ")
            return
        w = project(c, rec, attack_text, None, None)
        for verb in ("build", "up"):
            cmd = yes(w, verb)
            refused(c, cmd, ("unsupported_definition",))
            c.ck.check(not cmd.dc("build") and not cmd.dc("up") and not generated(w, cmd), verb + ": nothing delegated",
                       cmd.sequence())
            c.ck.check(re.search(r"\bapp\b", cmd.message), verb + ": the message names the primary service", cmd.message)

    return fn


def all_bodies():
    for name, rec, accepted in recordings():
        yield name, body(name, rec, accepted), ("attack",) if accepted else ("attack", "twin")
    for name, texts in LABELS.items():
        yield "label-" + name, label_body(*texts), ("attack", "twin")
    for name, texts in RULES.items():
        yield "rule-" + name, rule_body(*texts), ("attack", "twin")


def cases(env):
    """Yield (case id, group, function(checks))."""
    for name, run, sides in all_bodies():
        def fn(ck, name=name, run=run, sides=sides):
            for side in sides:
                c = Ctx(env, ck, "iu-" + name, side)
                try:
                    run(c)
                    for w in c.worlds:
                        check_invariants(ck, w)
                finally:
                    if not env.keep:
                        for w in c.worlds:
                            w.cleanup()
        yield "imageuser-" + name, "imageuser", fn
