"""Group `lineend`: no key and no value of the resolved Compose definition may hold U+2028 or U+2029 (LC-389).

compose-go writes a value of several lines as a literal block; after one that ends in U+2028 or U+2029 it writes no
line feed, and the pinned CLI, which reads the output of `config`, takes the next line for a part of the value
(recorded/generated.json, line-end-*: it then builds another stage for another user). So `build` and `up` are refused
unsupported_definition with no delegated `build` or `up`, wherever the character comes from. The twin has LF in the
same place and runs. The exception is `passed-variable`: aibox gives TERM to `attach` only, so both sides run. No
black-box case sets the character in a variable that `build` receives (lineEnds (2))."""

import json

from .g_regressions import Ctx, DC, refused, succeeded, yes
from .g_imageuser import DIGEST, FEATURE, LOCK
from .invariants import check_invariants

LS, PS = "\u2028", "\u2029"
DOCKERFILE = "FROM base AS dev\nUSER one\nFROM base AS other\nUSER two\n"


def value(end):
    return "x\ny" + end


def case(end, build=None, app=None, sibling=None, files=None, feature=False, raw=False, term=False):
    """One place of the character: `build`, `app` and `sibling` are functions of the line end."""
    def fn(c):
        e = end if c.side == "attack" else "\n"
        service = {"build": dict({"context": "..", "dockerfile": ".devcontainer/Dockerfile", "target": "dev"},
                                 **(build(e) if build else {})), "volumes": ["..:/w:ro"]}
        service.update(app(e) if app else {})
        compose = {"services": {"app": service}}
        if sibling:
            compose["services"]["db"] = sibling(e)
        conf = {"dockerComposeFile": "compose.yaml", "service": "app", "workspaceFolder": "/w"}
        made = {DC: conf, ".devcontainer/compose.yaml": json.dumps(compose, ensure_ascii=not raw),
                ".devcontainer/Dockerfile": DOCKERFILE}
        made.update({k: v(e) for k, v in (files or {}).items()})
        kw = {"baseImages": {"base": {"user": "imguser", "env": []}}}
        if feature:
            conf["features"] = {FEATURE: {}}
            made[LOCK] = {"features": {FEATURE: {"version": "1.0.0", "integrity": DIGEST,
                                                 "resolved": "registry.example/features/x@" + DIGEST}}}
            kw["readConfiguration"] = {"featureSets": [{"computedDigest": DIGEST, "sourceInformation": {
                "type": "oci", "userFeatureId": "registry.example/features/x@" + DIGEST}}]}
        w = c.world(made, **kw)
        if term:
            plain = w.env
            w.env = lambda: dict(plain(), TERM=value(e))  # a variable that aibox passes on to its children
        for verb in ("build", "up"):
            cmd = yes(w, verb)
            if c.side == "attack" and not term:
                refused(c, cmd, ("unsupported_definition",))
                c.ck.check(not cmd.dc("build") and not cmd.dc("up"), verb + ": nothing delegated", cmd.sequence())
                c.ck.check("U+%04X" % ord(end) in cmd.message, verb + ": the message names the code point", cmd.message)
                c.ck.check(LS not in cmd.message and PS not in cmd.message,
                           verb + ": the message does not hold the value", cmd.message)
            else:
                succeeded(c, cmd, verb)

    return fn


def label(e):
    return {"labels": {"a": value(e)}}


CASES = {
    # in the file, written as an escape (json.dumps) unless `raw`
    "build-label": case(LS, build=label),
    "build-label-raw": case(LS, build=label, raw=True),
    "build-label-paragraph": case(PS, build=label),
    "build-label-feature": case(LS, build=label, feature=True),
    "label-key": case(LS, build=lambda e: {"labels": {value(e): "v"}}),
    "environment": case(LS, app=lambda e: {"image": "local/app", "environment": {"A": value(e)}}),
    "command": case(LS, app=lambda e: {"command": ["sleep", value(e)]}),
    "sibling": case(LS, sibling=lambda e: {"image": "base", "environment": {"A": value(e)}}),
    # put into the model by Compose
    "dotenv": case(LS, app=lambda e: {"environment": {"A": "${V}"}},
                   files={".devcontainer/.env": lambda e: 'V="x\\ny%s"\n' % ("\\n" if e == "\n" else e)}),
    "env-file": case(LS, app=lambda e: {"env_file": ["app.env"]},
                     files={".devcontainer/app.env": lambda e: 'A="x\\ny%s"\n' % ("\\n" if e == "\n" else e)}),
    # TERM is given to `attach` only (environment.child), so this one runs: nothing of it reaches the model
    "passed-variable": case(LS, app=lambda e: {"environment": {"A": "${TERM}"}}, term=True),
}


def cases(env):
    """Yield (case id, group, function(checks))."""
    for name, run in CASES.items():
        def fn(ck, name=name, run=run):
            for side in ("attack", "twin"):
                c = Ctx(env, ck, "le-" + name, side)
                try:
                    run(c)
                    for w in c.worlds:
                        check_invariants(ck, w)
                finally:
                    if not env.keep:
                        for w in c.worlds:
                            w.cleanup()
        yield "lineend-" + name, "lineend", fn
