"""Groups `classification`, `definitions`, `parity` and `docs`."""

import json
import os
import re
import shutil

from . import schema
from . import spec as S
from .check import Skip
from .g_journeys import Ctx, member, run, succeeds, yes, refused, MEMBER
from .g_scenarios import Run

CLASS = S.CT / "fixtures" / "classification"
EXPECTED = S.load(CLASS / "expected.json")
WRONG = S.load(CLASS / "wrong-types.json")
DOCS = S.REPO / "docs-site" / "content" / "docs"
TB_INTERFACES = S.load(S.TB / "interfaces.json")
REGISTRY = []


def journey(name, group, invariants=False):
    def deco(fn):
        fn.invariants = invariants
        REGISTRY.append((name, group, run(fn)))
        return fn
    return deco


# -- classification (J-CT-06) ----------------------------------------------

def inspect(w, rid="ct-1"):
    return w.aibox_command(["inspect", "--context", "local", "--project", w.root, "--effective-config", "--format",
                            "json", "--request-id", rid])


def delivery(cmd):
    return ((cmd.env or {}).get("data") or {}).get("credentialDelivery")


def class_world(c, name, files=None):
    w = c.world(name, files)
    return w


@journey("ct-classification-golden", "classification")
def golden(c, ck):
    w = c.world("cls")
    shutil.copy(CLASS / "devcontainer.json", w.config)
    cmd = inspect(w)
    succeeds(ck, cmd, "inspect")
    got = delivery(cmd) or []
    ck.check(len(got) == len(EXPECTED), "same number of entries", (len(got), len(EXPECTED)))
    for e in EXPECTED:
        ck.check(e in got, "entry %s %s" % (e["input"], e["kind"]), [g for g in got if g.get("input") == e["input"]])
    ck.eq(got, EXPECTED, "the whole classification equals expected.json")
    ck.check(not os.path.exists(os.path.join(w.root, "host-hook-ran")), "no host hook ran")


for _case in WRONG:
    def _fn(c, ck, case=_case):
        w = c.world("wt", {".devcontainer/devcontainer.json": case["definition"]})
        cmd = inspect(w)
        succeeds(ck, cmd, "inspect")
        ck.eq(delivery(cmd), case["expected"], "credentialDelivery equals the case")
    journey("ct-wrong-types-" + _case["name"], "classification")(_fn)


@journey("oi-inspect-result-schema", "classification")
def inspect_schema(c, ck):
    """J-OI-01: the result of inspect_workspace is valid against the schema of operator-interface@v6."""
    doc = S.load(S.OI / "schemas" / "inspect-result.schema.json")
    w = c.world("sch")
    shutil.copy(CLASS / "devcontainer.json", w.config)
    for cmd in (inspect(w), w.mcp("inspect_workspace", {"requestId": "m-1", "projectRoot": w.root,
                                                        "effectiveConfig": True}, context="local")):
        ck.check(cmd.env and cmd.outcome == "succeeded", "a result", cmd.brief())
        if cmd.env:
            ck.eq(schema.validate(cmd.env, doc)[:4], [], "valid against inspect-result.schema.json")
        ck.eq(delivery(cmd), EXPECTED, "MCP and CLI give the v3 classification")


# -- definitions/expected.json (J-LC-04, J-LC-29) ---------------------------

def definition_case(row):
    def fn(c, ck):
        w = c.world("def")
        shutil.rmtree(w.root)
        src = S.REPO / row["source"] if row["source"].startswith("examples") else S.LC / row["source"]
        shutil.copytree(src, w.root, symlinks=True)
        if not os.path.exists(w.config):
            w.config = os.path.join(w.root, ".devcontainer.json")
        w.write_policy()
        env = w.subst(row.get("environment", {}))
        if env:
            os.makedirs(w.host_dir, exist_ok=True)
            with open(os.path.join(w.host_dir, "credential"), "w") as fh:
                fh.write("stand-in\n")
        status = w.run("status", env_extra=env)
        want = row["status"]
        declared = ((status.env or {}).get("data") or {}).get("declared") or {}
        if "classification" in want:
            ck.eq(declared.get("classification"), want["classification"], "status classification")
        digest = (status.env or {}).get("inputDigest") or "sha256:" + "0" * 64
        for key in ("build", "buildApproved"):
            spec = row.get(key)
            if not spec:
                continue
            flags = []
            for f in spec["flags"]:
                flags += f.replace("<D>", digest).split(" ")
            cmd = w.run("build", *flags, env_extra=env)
            ck.eq((cmd.code, cmd.exit, cmd.outcome), (spec["code"], spec["exit"], spec["outcome"]),
                  key + ": code, exit status and outcome")
            if row["name"].startswith("credential-file-bind") and spec["code"] == "unsupported_definition":
                # LC-389: a variable that is not passed on is named, never its value
                ck.check("EXAMPLE_CREDENTIAL_FILE" in cmd.message, key + ": the message names the variable", cmd.message)
                ck.check(not any(v in cmd.message for v in env.values()), key + ": not its value", cmd.message)
                ck.check(re.search(r"documentation|approval\.md", cmd.message), key + ": the message points to the list of "
                         "variables that are passed on", cmd.message)
            if spec["code"]:
                ck.check(not cmd.dc("build") and not cmd.dc("up"), key + ": no delegated call", cmd.sequence())
                if not spec["childCalls"] and spec["code"] != "not_authorized":
                    ck.check(not cmd.calls, key + ": no child process", [x["argv"][:2] for x in cmd.calls])
            elif spec["childCalls"]:
                ck.check(cmd.dc("build"), key + ": the build ran", cmd.sequence())
    return fn


for _row in S.load(S.FIX / "definitions" / "expected.json"):
    journey("definition-" + _row["name"], "definitions")(definition_case(_row))


def hook_definition(compose):
    def fn(c, ck):
        w = c.world("hs")
        hook = {"initializeCommand": "./scripts/init.sh"}
        if compose:
            files = {".devcontainer/devcontainer.json": dict(hook, dockerComposeFile="compose.yaml", service="app",
                                                             workspaceFolder="/w"),
                     ".devcontainer/compose.yaml": {"services": {"app": {"image": S.IMAGE, "volumes": ["..:/w:ro"]}}}}
        else:
            files = {".devcontainer/devcontainer.json": dict(hook, image=S.IMAGE)}
        files["scripts/init.sh"] = "#!/bin/sh\ntouch pwn\n"
        w.write_files(files)
        os.chmod(os.path.join(w.root, "scripts", "init.sh"), 0o755)
        w.cfg["executeHooks"] = True
        cmd = w.run("build", "--expected-input-digest", w.digest())
        succeeds(ck, cmd, "build of a definition with a hook")
        ck.check(cmd.dc("build") and not os.path.exists(os.path.join(w.root, "pwn")), "the hook did not run")
        for verb in ("up", "rebuild"):
            flags = ["--no-input"] + (["--resource-id", MEMBER] if verb == "rebuild" else [])
            if verb == "rebuild":
                w.cfg["containers"] = [member(w, "running")]
            cmd = w.run(verb, *flags)
            ck.check(cmd.code == "not_authorized" and not cmd.dc("up") and not cmd.dc("build"),
                     verb + " without approval is not_authorized", cmd.brief())
        ck.check(not os.path.exists(os.path.join(w.root, "pwn")), "still not run")
    return fn


journey("lc-04-host-hook-script", "definitions")(hook_definition(False))
journey("lc-04-host-hook-script-compose", "definitions")(hook_definition(True))


# -- parity (J-OI-10 p52) ------------------------------------------------------

@journey("oi-p52-rebuild-over-mcp", "parity")
def p52(c, ck):
    r = Run(c.env, "s30-rebuild-paused")
    c.worlds.append(r.w)
    step = r.sc["steps"][0]
    r.digest = r.w.digest()
    r.before_step(step)
    r.w.grant("rebuild_environment", r.digest, resourceId="c1" * 32, allowHostHooks=True)
    args = r.w.tool_args("lc-s30-1", r.digest, resourceId="c1" * 32, acknowledgeDisruption=True)
    cmd = r.w.mcp("rebuild_environment", args)
    ck.check(cmd.outcome == "succeeded", "MCP rebuild of a running environment",
             (json.dumps(cmd.response)[:600], cmd.brief()[:200]))
    want = S.load(S.FIX / step["expect"]["result"])
    got = r.normalize(cmd.env or {})
    want.pop("actors", None)
    got.pop("actors", None)
    want.get("error", {}).pop("message", None)
    ck.eq(got, want, "same result as the CLI golden apart from the actors")
    ck.eq([x for x in cmd.sequence()], [x for x in cmd.sequence() if x], "calls were made")
    ck.eq(cmd.sequence(), ["pause", "read-configuration", "read-configuration", "build", "unpause", "stop", "rm", "up"],
          "order of sequences.rebuild")


# -- published text (J-TR-11, J-LC-52 step 4) -------------------------------

def plain(text):
    """Markdown marks and line breaks removed, lower case."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[`*>]", "", text)
    text = re.sub(r"(?<!\w)_+|_+(?!\w)", "", text)  # emphasis, not the underscore inside a name such as env_file
    text = re.sub(r"(?m)^\s*(?:[-+]|\d+\.|\|)\s+", " ", text)
    return " ".join(text.lower().split())


def missing_statements(text, statements):
    body = plain(text)
    return [s for s in statements if plain(s).rstrip(".") not in body]


CLAIMS = TB_INTERFACES["claims"]
# What each item of docs.costs speaks about; a cost has to be stated, not quoted.
COST_TERMS = [("frozen",), ("sidecar",), ("subfolder",), ("parent",), ("env_file",), ("symbolic link",),
              ("capabilities",), ("moving reference",), ("variables",), ("pull the base image",),
              ("changed definition", "confirmed"), ("initializecommand",), ("rebuild", "hook")]


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


@journey("j-tr-11-security-page", "docs")
def security_page(c, ck):
    text = read(S.REPO / TB_INTERFACES["docs"]["securityPage"])
    ck.check(text, "the security page exists")
    heads = [plain(h) for h in re.findall(r"(?m)^#{2,3} +(.+)$", text)]
    for section in TB_INTERFACES["docs"]["securityPageSections"]:
        ck.check(plain(section) in heads, "section " + section, heads)
    ck.eq(missing_statements(text, [CLAIMS["holds"]]), [], "the claim")
    ck.eq(missing_statements(text, CLAIMS["conditions"]), [], "every condition")
    ck.eq(missing_statements(text, CLAIMS["notClaimed"]), [], "every item of notClaimed")
    body = plain(text)
    for i, terms in enumerate(COST_TERMS):
        ck.check(all(t in body for t in terms), "cost %d is stated: %s" % (i + 1, TB_INTERFACES["docs"]["costs"][i][:60]),
                 terms)
    ck.check("doctor" in body and "disclosure" in body, "doctor findings are not a disclosure channel")
    ck.check("shell on the host" in body and "--yes" in body and "digest" in body,
             "an agent with a shell on the host can use the CLI (TR-002)")
    ck.check("flag" in body and "not a security boundary" in body, "the context local is no security boundary")
    hook = "shell variable or a command substitution"
    ck.check(hook in body, "code loaded by a hook file, shell variables and substitutions are not covered (TR-035)")


@journey("j-tr-11-security-file", "docs")
def security_file(c, ck):
    text = read(S.REPO / "SECURITY.md")
    body = plain(text)
    ck.check(re.search(r"\bv1\b", body), "SECURITY.md names the v1 line")
    ck.check(re.search(r"support", body) and re.search(r"releas", body), "supported versions and release state")
    ck.check("scope" in body, "in-scope parts")
    ck.check(re.search(r"private(ly)? (vulnerability )?report|security advisor", body), "a private reporting route")
    ck.check(re.search(r"(do not|don't|never)[^.]*public issue", body), "no public issue")


@journey("j-tr-11-authority-guide", "docs")
def authority_guide(c, ck):
    text = read(DOCS / "guides" / "authority.md")
    ck.check(text, "the authority guide exists")
    ck.check("until v1-21" not in plain(text), "no 'until V1-21'")
    ck.check("not a security boundary" in plain(text), "the context local is no boundary (TR-002)")
    w = c.world("help")
    from .world import Mcp
    with open(os.path.join(w.base, "mcp-err"), "wb") as err:
        s = Mcp([w.aibox, "mcp", "serve", "--context", "local"], w.env(), w.root, err)
        try:
            s.initialize()
            tools = json.dumps(s.request("tools/list"))
        finally:
            s.close()
    ck.check("inspect_workspace" in tools and "until V1-21" not in tools, "no 'until V1-21' in the tool descriptions",
             tools[:300])
    for args in (["help"], ["mcp", "serve", "--help"], ["guide", "authority"]):
        cmd = w.aibox_command(args)
        ck.check("until V1-21" not in cmd.out + cmd.err, "no 'until V1-21' in `aibox %s`" % " ".join(args))


@journey("j-lc-52-downgrade-statement", "docs")
def downgrade(c, ck):
    body = plain(read(DOCS / "lifecycle" / "recovery.md"))
    for words in (("older aibox",), ("downgrade",), ("non-terminal",), ("paused",), ("record directory",)):
        ck.check(all(w in body for w in words), "recovery.md states: " + words[0])


@journey("lc-301-passed-variables", "docs")
def passed_variables(c, ck):
    text = read(DOCS / "lifecycle" / "approval.md")
    for name in S.load(S.LC / "interfaces.json")["environment"]["child"]["names"]:
        ck.check(re.search(r"`%s`" % name, text), "approval.md lists the passed-on variable " + name)
    ck.check("${localEnv:" in text and "${env:" in text, "approval.md says that ${localEnv:...} and ${env:...} read only these")


@journey("j-tr-11-release-note", "docs")
def release_note(c, ck):
    text = ""
    for p in (S.REPO / "release-notes").rglob("*.md"):
        text += read(p)
    for p in DOCS.rglob("*.md"):
        text += read(p)
    ck.check("aibox rebuild" in text and re.search(r"workspace mount[^.]*above the project root", plain(text)),
             "the statement of docs.releaseNote is published")


def cases(env):
    for name, group, fn in REGISTRY:
        yield name, group, (lambda ck, fn=fn: fn(env, ck))
