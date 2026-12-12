"""J-PK-03: the contract of a third-party content Feature, checked on the fixture Feature pkfix and its calls."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import fx
from . import schema as js
from .core import T, journey

RUNTIME = "ghcr.io/projectious-work/aibox-features/workspace/runtime"
POSTCREATE = "/usr/local/share/pkfix/pkfix-merge.sh postcreate"
FORBIDDEN_KEYS = ["privileged", "capAdd", "securityOpt", "init", "entrypoint", "mounts", "containerEnv",
                  "onCreateCommand", "updateContentCommand", "postStartCommand", "postAttachCommand", "initializeCommand", "options"]
NATIVE_NAMES = [".mcp.json", ".claude/", ".codex/", ".gemini/", ".cursor/", ".continue/", ".pi/", "AGENTS.md", "CLAUDE.md", "context/",
                "aibox.lock", "devcontainer-lock.json", "devcontainer.json"]
RESERVED = ("aibox", "migration", "processkit")
OWNER_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
MODES = ("postcreate", "register", "status", "detach")
SAMPLES = {
    "entry-without-harnesses": {"schemaVersion": "aibox.managed-entries/v1", "owner": "pkfix", "mcpServers": [{"name": "x", "command": "/bin/x"}]},
    "hook-names-cursor": {"schemaVersion": "aibox.managed-entries/v1", "owner": "pkfix",
                          "hooks": [{"name": "h", "event": "PreToolUse", "command": "/bin/h", "harnesses": ["claude", "cursor"]}]},
    "empty-harnesses": {"schemaVersion": "aibox.managed-entries/v1", "owner": "pkfix", "mcpServers": [{"name": "x", "command": "/bin/x", "harnesses": []}]},
    "reserved-owner": {"schemaVersion": "aibox.managed-entries/v1", "owner": "aibox", "mcpServers": [{"name": "x", "command": "/bin/x", "harnesses": ["claude"]}]},
    "reserved-processkit": {"schemaVersion": "aibox.managed-entries/v1", "owner": "processkit", "mcpServers": [{"name": "x", "command": "/bin/x", "harnesses": ["claude"]}]},
    "reserved-migration": {"schemaVersion": "aibox.managed-entries/v1", "owner": "migration", "mcpServers": [{"name": "x", "command": "/bin/x", "harnesses": ["claude"]}]},
}


def code_lines(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("#"))


@journey("J-PK-03", ["PK-154", "PK-155", "PK-156", "PK-157", "PK-158", "PK-159", "PK-160", "PK-162", "PK-170", "PK-171", "PK-172", "PK-174", "PK-175"])
def j_pk_03(t: T) -> None:
    c = t.c
    # ---- (a) the Feature
    meta = c.json(f"{fx.PK_REL}/devcontainer-feature.json")
    t.check(meta.get("id") == "pkfix" and re.match(r"^\d+\.\d+\.\d+$", str(meta.get("version", ""))), "(a) id pkfix and a semantic version", reqs="PK-170", actual=(meta.get("id"), meta.get("version")))
    t.eq(meta.get("postCreateCommand"), POSTCREATE, "(a) postCreateCommand is the postcreate call", reqs=["PK-155", "PK-174"])
    t.check(isinstance(meta.get("installsAfter"), list) and RUNTIME in meta["installsAfter"], "(a) installsAfter names workspace/runtime", reqs="PK-155", actual=meta.get("installsAfter"))
    t.eq([k for k in FORBIDDEN_KEYS if k in meta], [], "(a) no privileged, capAdd, securityOpt, init, entrypoint, mounts, containerEnv, option or lifecycle command other than postCreateCommand", reqs="PK-171")
    install = c.text(f"{fx.PK_REL}/install.sh")
    merge_sh = c.text(f"{fx.PK_REL}/pkfix-merge.sh")
    t.check("aibox-harness" not in code_lines(install), "(a) install.sh does not call aibox-harness", reqs="PK-155")
    for name, text in (("install.sh", install), ("pkfix-merge.sh", merge_sh)):
        with t.case(f"(a) {name}"):
            t.eq([p for p in NATIVE_NAMES if p in text], [], "the script names no native harness file, AGENTS.md, context/, lockfile or definition", reqs="PK-158")
            sh = subprocess.run(["/bin/sh", "-n", str(c.path(f"{fx.PK_REL}/{name}"))], capture_output=True, text=True, timeout=30)
            t.check(sh.returncode == 0, "the script is valid shell", reqs="PK-170", actual=sh.stderr)
            t.check(c.path(f"{fx.PK_REL}/{name}").stat().st_mode & 0o111 != 0, "the script is executable", reqs="PK-170")
    code = code_lines(merge_sh)
    t.eq(len(re.findall(r"^\s*aibox-harness merge\b", code, re.M)), 1, "(a) pkfix-merge.sh runs aibox-harness merge in exactly one place", reqs="PK-155")
    t.check("--harness" not in code, "(a) pkfix-merge.sh never passes --harness", reqs="PK-172")
    for needle in ("--source", "--project", "--kind all", "--format json", "command -v aibox-harness"):
        t.check(needle in code, f"(a) pkfix-merge.sh holds `{needle}`", reqs=["PK-155", "PK-157"])
    # ---- (b) the source documents
    managed = c.managed_schema()
    for name in ("managed-entries.json", "empty-entries.json"):
        with t.case(f"(b) {name}"):
            doc = fx.source_doc(c, name)
            t.eq(js.validate(doc, managed)[:3], [], "validates against managed-entries.schema.json", reqs="PK-156")
            t.eq(doc.get("owner"), "pkfix", "the owner is pkfix", reqs="PK-154")
            t.check(bool(OWNER_RE.match(doc.get("owner", ""))) and doc.get("owner") not in RESERVED, "the owner matches the pattern and is not reserved", reqs="PK-154")
            t.eq(fx.contract_problems(doc), [], "every entry has a non-empty harnesses list without cursor", reqs="PK-156")
            blob = json.dumps(doc)
            t.check(not re.search(r'"(permissions?|allow|deny|ask|approvals?|sandbox|trust|network|headers|env|value|token)"\s*:', blob), "no permission, allow, deny, approval, sandbox, trust, network, header or value member", reqs="PK-156")
            for e in doc.get("mcpServers", []):
                for var in e.get("envPassthrough", []):
                    t.check(re.match(r"^[A-Z_][A-Z0-9_]*$", var) is not None, f"{e['name']}: envPassthrough names a variable, not a value", reqs="PK-156")
    empty = fx.source_doc(c, "empty-entries.json")
    t.eq((empty.get("mcpServers"), empty.get("hooks")), ([], []), "(b) the detach source has mcpServers [] and hooks []", reqs="PK-160")
    for key, sample in SAMPLES.items():
        with t.case(f"(b) sample {key}"):
            t.check(bool(fx.contract_problems(sample)) or bool(js.validate(sample, managed)), "the contract check rejects the sample", reqs=["PK-154", "PK-156"])
    # ---- (c) the calls against the stub
    goldens = {g["id"]: g for g in c.json("fixtures/calls/cases.json")}
    for gid, g in goldens.items():
        with t.case(f"(c) {gid}"):
            got = fx.run_script(c, g["mode"], args=g.get("args", []), helper=g.get("helper", True), stub_exit=g.get("stub_exit", 0), runs=g.get("runs", 1), tmp_root=t.tmp("call"))
            t.eq(got["exit"], g["exit"], "exit status equals the golden", reqs=["PK-157", "PK-174", "PK-175"])
            t.eq(got["argv"], g["argv"], "the arguments of the merge call equal the golden", reqs=["PK-155", "PK-162", "PK-172", "PK-175"])
            t.eq(got["stderr"], g["stderr"], "stderr equals the golden", reqs=["PK-157", "PK-174"])
            if g.get("sameResultEveryRun"):
                t.check(got["sameResultEveryRun"], "every run gives the same result", reqs="PK-159")
            if g.get("argv"):
                t.check("--harness" not in g["argv"] and "--harness" not in (got["argv"] or []), "no --harness is passed", reqs="PK-172")
    # the call is made once, with the merge subcommand, and a dry run only for status
    for mode in MODES:
        with t.case(f"(c) {mode} calls once"):
            got = fx.run_script(c, mode, tmp_root=t.tmp("call"), count=True)
            t.eq(got.get("calls"), 1, "the helper is called once", reqs="PK-155")
            argv = got["argv"] or []
            t.eq(argv[:1], ["merge"], "the call is `aibox-harness merge`", reqs="PK-155")
            t.eq("--dry-run" in argv, mode == "status", "--dry-run is passed for status only", reqs="PK-162")
            t.eq(argv[argv.index("--source") + 1].rsplit("/", 1)[-1] if "--source" in argv else None,
                 "empty-entries.json" if mode == "detach" else "managed-entries.json", "the source is the empty document for detach and the entries document otherwise", reqs=["PK-160", "PK-155"])
    # absent helper: one line on stderr, exit 0, no call, in every mode
    for mode in MODES:
        with t.case(f"(c) helper absent, {mode}"):
            got = fx.run_script(c, mode, helper=False, tmp_root=t.tmp("call"), count=True)
            t.eq(got["exit"], 0, "exit 0", reqs="PK-157")
            t.eq(len([ln for ln in got["stderr"].splitlines() if ln.strip()]), 1, "one line on stderr", reqs="PK-157")
            t.eq(got["argv"], None, "no call", reqs="PK-157")
    # a refused merge: passed on by hand, reported in one line and exit 0 from postCreateCommand
    for mode in ("register", "status", "detach"):
        with t.case(f"(c) merge exit 3, {mode}"):
            got = fx.run_script(c, mode, stub_exit=3, tmp_root=t.tmp("call"))
            t.eq(got["exit"], 3, "a manual call passes the exit code on unchanged", reqs="PK-174")
    with t.case("(c) merge exit 3, postcreate"):
        got = fx.run_script(c, "postcreate", stub_exit=3, tmp_root=t.tmp("call"))
        t.eq(got["exit"], 0, "postcreate exits 0", reqs="PK-174")
        t.eq(len([ln for ln in got["stderr"].splitlines() if ln.strip()]), 1, "postcreate reports the refusal in one line on stderr", reqs="PK-174")
    # the project is the working directory, or --project
    with t.case("(c) project is the working directory"):
        got = fx.run_script(c, "postcreate", cwd_sub="ws/sub", tmp_root=t.tmp("call"))
        argv = got["argv"] or []
        t.eq(argv[argv.index("--project") + 1] if "--project" in argv else None, "<project>/ws/sub", "the working directory of the lifecycle command is the project", reqs="PK-175")
    with t.case("(c) --project wins over the working directory"):
        got = fx.run_script(c, "register", args=["--project", "/elsewhere"], cwd_sub="ws/sub", tmp_root=t.tmp("call"))
        argv = got["argv"] or []
        t.eq(argv[argv.index("--project") + 1] if "--project" in argv else None, "/elsewhere", "a --project argument is the project", reqs="PK-175")
    with t.case("(c) bad mode"):
        got = fx.run_script(c, "reset", tmp_root=t.tmp("call"), count=True)
        t.eq((got["exit"], got["argv"]), (1, None), "an unknown mode exits 1 and makes no call", reqs="PK-155")
