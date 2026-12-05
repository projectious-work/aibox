"""J-CT-05 and J-CT-06: `inspect` and `mcp serve` with canaries and on the fixtures."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

from . import devcfg
from .canary import StringCanary
from .contract import CONTRACT
from .expect import (delivery, expect_success, key_names, parse_json_doc, rejection_reason,
                     result_errors, without_observed_at)
from .framework import T, journey
from .proc import Result
from .mcp import MCPError, MCPSession, structured
from .sandbox import LocalSandbox, new_or_changed, tree_files
from .scanner import ScanResult, Scanner
from .schema import validate

PROJECT_CANARIES = [f"AIBOX-CANARY-{str(n) * 32}" for n in range(1, 9)]
CREDENTIAL_KEYS = {"credentialDelivery", "credentialDeliveryTruncated"}
INPUT_VARIABLES = {"credential-file-bind": "EXAMPLE_CREDENTIAL_FILE", "credential-agent": "SSH_AUTH_SOCK",
                   "credential-env": "EXAMPLE_API_TOKEN", "credential-sops": "EXAMPLE_SOPS_OUTPUT"}
LOG_FILE = "i.log"


def golden(name: str):
    return CONTRACT.fixture_json("examples", f"{name}.expected.json")


def substitute_canaries(project: str, canaries: list[str]) -> None:
    dc = Path(project) / ".devcontainer" / "devcontainer.json"
    text = dc.read_text()
    for n, c in enumerate(canaries, 1):
        text = text.replace(f"@@CANARY_{n}@@", c)
    assert not re.search(r"@@CANARY_\d@@", text)
    dc.write_text(text)


def no_canary(t: T, what: str, data: bytes | str, result=None) -> bool:
    """The data holds no form of any canary of the run (booleans and counts only)."""
    if isinstance(data, str):
        data = data.encode("utf-8", errors="replace")
    res = Scanner(t.ctx.canaries).scan_bytes(data)
    return t.check(not res.found, f"no canary form in {what}", result=result, actual=res.summary())


LOG_ARGS = ["--log-level", "trace", "--log-format", "jsonl", "--log-file", LOG_FILE]
MCP_FLAGS = LOG_ARGS          # CT-090: the same invocation-layer log flags on both sides
# CT-090 (v2): data is compared without observedAt and the output.format entry, which differs by transport.
NOT_COMPARED = {"output.format"}


def comparable(doc: dict | None, drop: set[str] = NOT_COMPARED):
    """The data of a result without observedAt and without the configuration entries in `drop`."""
    data = without_observed_at(doc)
    if isinstance(data, dict) and isinstance(data.get("configuration"), list):
        data = dict(data)
        data["configuration"] = [e for e in data["configuration"]
                                 if not (isinstance(e, dict) and e.get("key") in drop)]
    return data


def mcp_inspect(sb: LocalSandbox, env: dict, project: str, effective: bool, rid: str):
    """(doc, transcript) of one inspect_workspace call through `mcp serve`."""
    doc = None
    err = None
    env = sb.env(env, stubs=True)          # the same fresh HOME and PATH as the CLI calls
    try:
        session = MCPSession([sb.aibox, "mcp", "serve", "--context", "local", *MCP_FLAGS], env, sb.cwd)
    except OSError as exc:
        return None, Result([sb.aibox, "mcp", "serve"], sb.cwd, env, None, b"", b"", note="could not start"), type(exc).__name__
    try:
        session.initialize()
        resp = session.call_tool("inspect_workspace",
                                 {"requestId": rid, "projectRoot": project, "effectiveConfig": effective})
        doc = structured(resp)
    except MCPError as exc:
        err = str(exc)
    finally:
        transcript = session.close()
    return doc, transcript, err


def hostile(sb: LocalSandbox, t: T, source_present: bool) -> dict[str, str]:
    """The process environment of J-CT-05 (a): canaries in a secret-named and a
    non-secret-named variable, engine sockets owned by the test, and (when
    present) the credential sources."""
    env = {"EXAMPLE_API_TOKEN": t.state["token"].value, "EXAMPLE_FIXTURE_NOTE": t.state["note"].value,
           "DOCKER_HOST": f"unix://{sb.secrets}/docker.sock",
           "CONTAINER_HOST": f"unix://{sb.secrets}/podman.sock"}
    if source_present:
        env.update(EXAMPLE_CREDENTIAL_FILE=t.state["source_file"], SSH_AUTH_SOCK=t.state["source_file"],
                   EXAMPLE_SOPS_OUTPUT=t.state["source_file"])
    return env


def setup(t: T, sb: LocalSandbox) -> dict:
    cs = t.ctx.canaries
    t.state = {"token": cs.add(StringCanary(_fresh(), "env token")),
               "note": cs.add(StringCanary(_fresh(), "env note")),
               "file": cs.add(StringCanary(_fresh(), "source file")),
               "name": cs.add(StringCanary(_fresh(), "file name"))}
    for c in PROJECT_CANARIES:
        cs.add(StringCanary(c, "fixed project canary"))
    sb.install_stubs()
    sb.listen("docker.sock")
    sb.listen("podman.sock")
    src = sb.write(f"{sb.secrets}/source.txt", t.state["file"].value + "\n", 0o600)
    os.utime(src, (1, 2))
    t.state["source_file"] = src
    t.state["atime"] = os.stat(src).st_atime
    return t.state


def _fresh() -> str:
    from .canary import new_string_canary
    return new_string_canary()


def make_projects(t: T, sb: LocalSandbox) -> dict[str, tuple[str, list[dict]]]:
    """name -> (project dir, golden). A project that does not exist yet is a failed check."""
    out: dict[str, tuple[str, list[dict]]] = {}
    for name, ex in CONTRACT.credential_examples.items():
        root = t.ctx.repo / ex["root"]
        if not t.require_dir(root):
            continue
        dest = sb.project(root, name)
        sb.write(f"{dest}/{t.state['name'].value}.txt", "not read by inspect\n")
        sb.write(f"{dest}/notes.txt", "not read by inspect\n")
        out[name] = (dest, golden(name))
    fx = CONTRACT.fixture("canary-project")
    dest = sb.project(fx, "canary-project")
    substitute_canaries(dest, PROJECT_CANARIES)
    sb.write(f"{dest}/{t.state['name'].value}.txt", "not read by inspect\n")
    out["canary-project"] = (dest, CONTRACT.fixture_json("canary-project", "expected.json"))
    return out


def inspect_round(t: T, sb: LocalSandbox, projects: dict, source_present: bool) -> dict[str, dict]:
    """(a) or (b): every project through CLI and MCP, with and without --effective-config."""
    docs: dict[str, dict] = {}
    env = hostile(sb, t, source_present)
    for name, (project, want) in projects.items():
        with t.case(f"{name} (source {'present' if source_present else 'absent'})"):
            log = Path(sb.cwd) / LOG_FILE
            log.unlink(missing_ok=True)
            res = sb.aibox_run(sb.inspect_args(project, *LOG_ARGS), env, stubs=True)
            doc = expect_success(t, res, "CLI with --effective-config")
            log_bytes = log.read_bytes() if log.exists() else b""
            for what, data in (("CLI stdout", res.stdout), ("CLI stderr", res.stderr), ("the log file i.log", log_bytes)):
                no_canary(t, what, data, res)
            log.unlink(missing_ok=True)
            if doc is not None:
                t.eq(delivery(doc), want, "credentialDelivery equals the golden (CT-092, CT-094)", result=res)
                docs[name] = doc
                t.eq(sorted(set(key_names(doc)) & {"credentialDelivery", "credentialDeliveryTruncated"} - CREDENTIAL_KEYS), [],
                     "only the two credential members exist")
                extra = sorted(k for k in key_names(doc)
                               if CONTRACT.interfaces and ("credential" in k.lower() or "secret" in k.lower())
                               and k not in CREDENTIAL_KEYS)
                t.eq(extra, [], "no member other than the two credential members is named for a credential (CT-095)")
                data = doc.get("data") or {}
                t.check("credentialDeliveryTruncated" not in data, "credentialDeliveryTruncated is absent below 256 entries")
            plain = sb.aibox_run(sb.inspect_args(project, *LOG_ARGS, effective=False), env, stubs=True)
            plain_log = log.read_bytes() if log.exists() else b""
            no_canary(t, "the log file of the run without the flag", plain_log, plain)
            log.unlink(missing_ok=True)
            pdoc = expect_success(t, plain, "CLI without --effective-config")
            no_canary(t, "CLI stdout without the flag", plain.stdout, plain)
            no_canary(t, "CLI stderr without the flag", plain.stderr, plain)
            if pdoc is not None:
                data = pdoc.get("data") or {}
                t.eq(sorted(k for k in data if k in ("credentialDelivery", "credentialDeliveryTruncated", "settingsSources")),
                     [], "without the flag the result has neither new member nor settingsSources (CT-093)")
                t.eq(result_errors(pdoc, CONTRACT.sl_result_schema), [],
                     "the result validates against the settings-and-logging@v1 schema (CT-093)")
                again = sb.aibox_run(sb.inspect_args(project, *LOG_ARGS, effective=False), env, stubs=True)
                log.unlink(missing_ok=True)
                adoc = parse_json_doc(t, again, "second run without the flag")
                if adoc is not None:
                    t.eq(without_observed_at(adoc), without_observed_at(pdoc),
                         "the result without the flag is stable apart from observedAt")
            for effective in (True, False):
                mdoc, transcript, err = mcp_inspect(sb, env, project, effective, f"j-ct-05-{name}-{int(effective)}")
                label = "MCP with effectiveConfig" if effective else "MCP without effectiveConfig"
                if not t.check(mdoc is not None, f"{label} returned an operation result", result=transcript, actual=err):
                    continue
                if log.exists():
                    no_canary(t, f"the MCP log file {LOG_FILE}", log.read_bytes(), transcript)
                    log.unlink()
                no_canary(t, f"the {label} transcript", transcript.stdout + b"\n" + transcript.stderr, transcript)
                t.eq(result_errors(mdoc, CONTRACT.result_schema if effective else CONTRACT.sl_result_schema), [],
                     f"{label} result validates against its schema (CT-090, CT-093)")
                if effective:
                    t.eq(delivery(mdoc), want, "MCP credentialDelivery equals the golden", result=transcript)
                    if doc is not None:
                        t.eq(comparable(mdoc), comparable(doc),
                             "CLI and MCP data are identical after observedAt (CT-090)")
                else:
                    t.check(not [k for k in (mdoc.get("data") or {}) if k.startswith("credentialDelivery")],
                            "MCP without effectiveConfig has no credentialDelivery (CT-093)")
                    if pdoc is not None:
                        t.eq(comparable(mdoc), comparable(pdoc),
                             "CLI and MCP data are identical without the flag, compared as CT-090 defines (CT-093)")
    return docs


@journey("J-CT-05", CONTRACT.covers("J-CT-05"))
def j_ct_05(t: T) -> None:
    sb = t.local("insp")
    t.state = {}
    setup(t, sb)
    projects = make_projects(t, sb)
    before = tree_files(sb.root)
    present = inspect_round(t, sb, projects, True)
    # (b) the credential source absent: the same result
    os.unlink(t.state["source_file"])
    absent = inspect_round(t, sb, projects, False)
    for name in projects:
        if name in present and name in absent:
            with t.case(f"(b) {name}"):
                t.eq(without_observed_at(absent[name]), without_observed_at(present[name]),
                     "the result is the same with the credential source absent (CT-095)")
    # (c) a canary in an env file that is rejected
    with t.case("(c) --env-file with a canary"):
        env_file = sb.write(f"{sb.cwd}/e.env", f"EXAMPLE_API_TOKEN={t.state['token'].value}\n")
        project = next(iter(projects.values()))[0] if projects else None
        if project is not None:
            log = Path(sb.cwd) / LOG_FILE
            log.unlink(missing_ok=True)
            res = sb.aibox_run(["inspect", "--context", "local", "--project", project, "--effective-config",
                                "--format", "json", "--log-format", "jsonl", "--log-level", "trace",
                                "--log-file", LOG_FILE, "--env-file", env_file],
                               hostile(sb, t, False), stubs=True)
            t.eq(res.exit, 2, "exit code 2", result=res)
            t.eq(rejection_reason(res), "unknown_key", "rejected with reason unknown_key (CFG-038)", result=res)
            log_bytes = log.read_bytes() if log.exists() else b""
            for what, data in (("stdout", res.stdout), ("stderr", res.stderr), ("the log file", log_bytes)):
                no_canary(t, what, data, res)
            log.unlink(missing_ok=True)
    # (d) nothing ran, nothing connected, no file outside the log directory
    with t.case("(d) no side effect"):
        t.eq(sb.stub_calls(), [], "no stub (docker, podman, devcontainer, sops, age, ssh-add) was invoked (CT-091, CT-035)")
        t.eq(sb.connections(), 0, "no connection reached the engine sockets (CT-091)")
        changed = new_or_changed(before, tree_files(sb.root))
        allowed_prefix = os.path.relpath(sb.logs, sb.root) + os.sep
        stray = [p for p in changed if not p.startswith(allowed_prefix) and p != os.path.relpath(f"{sb.cwd}/e.env", sb.root)]
        t.eq(stray, [], "no file outside ~/.local/state/aibox/logs/ was created or changed (CT-004)")
        created = Path(sb.root)
        res = Scanner(t.ctx.canaries).scan_tree(str(created / "home"))
        t.check(not res.found, "no canary form in any file or name below HOME", actual=res.summary())
        t.check(not [p for p in changed if p.startswith(os.path.relpath(sb.cwd, sb.root) + os.sep)
                     and not p.endswith("e.env") and not p.endswith(LOG_FILE)],
                "no file was created in the working directory")
    # the credential source was not read (best effort: an access time, CT-073, CT-091)
    with t.case("(d) source not read"):
        src = t.state["source_file"]
        sb.write(src, t.state["file"].value + "\n", 0o600)
        os.utime(src, (1, 2))
        for name, (project, _) in projects.items():
            sb.aibox_run(sb.inspect_args(project), {**hostile(sb, t, True)}, stubs=True)
        t.check(os.stat(src).st_atime <= 1, "the credential source file was not read (access time unchanged)")
    # (e) the demo command with the input variable set to a canary-valued value
    for name, ex in CONTRACT.credential_examples.items():
        with t.case(f"(e) {name}"):
            if name not in projects:
                continue
            project = projects[name][0]
            var = INPUT_VARIABLES[name]
            value = t.state["token"].value if var == "EXAMPLE_API_TOKEN" else t.state["source_file"]
            sb.write(t.state["source_file"], t.state["file"].value + "\n", 0o600)
            env = {k: v for k, v in hostile(sb, t, False).items() if k != var}
            env[var] = value
            assert not any(k.startswith("AIBOX_") for k in env)
            if name == "credential-file-bind":
                args, cwd, proj_label = ["inspect", "--context", "local", "--project", ex["root"],
                                         "--effective-config", "--format", "json"], str(t.ctx.repo), "demo command"
            else:
                args, cwd, proj_label = sb.inspect_args(project), sb.cwd, "copy"
            res = sb.aibox_run(args, env, cwd=cwd, stubs=True)
            doc = expect_success(t, res, f"inspect ({proj_label}) with {var} set")
            no_canary(t, "stdout", res.stdout, res)
            no_canary(t, "stderr", res.stderr, res)
            if doc is not None:
                t.eq(delivery(doc), golden(name), "the same golden (CT-094)", result=res)


@journey("J-CT-06", CONTRACT.covers("J-CT-06"))
def j_ct_06(t: T) -> None:
    sb = t.local("class")
    cs = t.ctx.canaries
    key = cs.add(StringCanary(_fresh(), "id_canary"))
    sb.write(f"{sb.home}/.ssh/id_canary", key.value + "\n", 0o600)
    schema = CONTRACT.delivery_schema
    with t.case("fixture self-check"):
        invalid = CONTRACT.fixture_json("credential-delivery", "invalid-entries.json")
        t.eq([i for i, e in enumerate(invalid) if not validate([e], schema)], [],
             "every entry of invalid-entries.json fails credential-delivery.schema.json")
        for label, path in (("malicious-project", ("credential-delivery", "malicious-project.expected.json")),
                            ("classification", ("classification", "expected.json")),
                            ("canary-project", ("canary-project", "expected.json"))):
            t.eq(validate(CONTRACT.fixture_json(*path), schema), [], f"the golden of {label} is valid")
        t.eq([c["name"] for c in wrong_type_cases() if validate(c["expected"], schema)], [],
             "every expected list of wrong-types.json is valid against credential-delivery.schema.json")
    before_home = tree_files(sb.home)
    # (a) the negative fixture
    with t.case("(a) malicious-project"):
        project = sb.project(CONTRACT.fixture("malicious-project"), "malicious")
        res = sb.aibox_run(sb.inspect_args(project))
        doc = expect_success(t, res, "inspect")
        t.check(not os.path.exists(f"{project}/host-hook-ran"), "the hook did not run: host-hook-ran does not exist (CT-035)")
        t.check(not os.path.exists(f"{sb.cwd}/host-hook-ran") and not os.path.exists(f"{sb.home}/host-hook-ran"),
                "no host-hook-ran in the working directory or HOME")
        no_canary(t, "stdout", res.stdout, res)
        no_canary(t, "stderr", res.stderr, res)
        if doc is not None:
            t.eq(delivery(doc), CONTRACT.fixture_json("credential-delivery", "malicious-project.expected.json"),
                 "credentialDelivery equals malicious-project.expected.json (CT-036, CT-094)", result=res)
            t.check(all(e["class"] == "sensitive" for e in delivery(doc) or []), "every entry is sensitive")
        after = tree_files(sb.home)
        stray = new_or_changed({p: v for p, v in before_home.items()}, after)
        t.eq(stray, [], "no file was created or changed below HOME")
        res = ScanResult()
        for p in stray:
            res.merge(Scanner(cs).scan_file(os.path.join(sb.home, p)))
        t.check(not res.found, "no canary in any file created below HOME", actual=res.summary())
    # (b) the classification fixture
    classification = CONTRACT.fixture("classification", "devcontainer.json")
    want = CONTRACT.fixture_json("classification", "expected.json")
    with t.case("(b) classification"):
        project = sb.devcontainer_project(classification, "class")
        res = sb.aibox_run(sb.inspect_args(project))
        doc = expect_success(t, res, "inspect")
        if doc is not None:
            t.eq(delivery(doc), want, "credentialDelivery equals classification/expected.json (CT-096, CT-097)", result=res)
            kinds = {e["kind"] for e in want}
            t.eq(sorted(set(CONTRACT.interfaces["inspection"]["credentialDelivery"]["kinds"]) - kinds), [],
                 "the golden exercises every kind")
        t.check(not os.path.exists(f"{project}/host-hook-ran"), "the initializeCommand did not run")
    base = devcfg.load(classification)
    # (c) limits and a non-array mounts
    with t.case("(c) 300 containerEnv entries"):
        cfg = copy.deepcopy(base)
        extra = {f"ZZ_EXTRA_{n:03d}": "v" for n in range(300)}
        cfg["containerEnv"] = {**(cfg.get("containerEnv") or {}), **extra}
        project = write_project(sb, "many", cfg)
        res = sb.aibox_run(sb.inspect_args(project))
        doc = expect_success(t, res, "inspect")
        entries = [env_entry(k, k) for k in extra]
        full = insert_after_container_env(want, entries)
        if doc is not None:
            t.eq(delivery(doc), full[:CONTRACT.max_entries], "the first 256 entries, in document order (CT-098)", result=res)
            t.check(doc["data"].get("credentialDeliveryTruncated") is True, "credentialDeliveryTruncated is true (CT-098)", result=res)
            t.eq(result_errors(doc), [], "the result still validates against its schema")
    with t.case("(c) 600-character key"):
        cfg = copy.deepcopy(base)
        long_key = "K" * 600
        cfg["containerEnv"] = {**(cfg.get("containerEnv") or {}), long_key: "v"}
        project = write_project(sb, "longkey", cfg)
        res = sb.aibox_run(sb.inspect_args(project))
        doc = expect_success(t, res, "inspect")
        entry = env_entry(long_key, long_key)
        entry["target"] = long_key[:509] + "..."
        entry["input"] = ("/containerEnv/" + long_key)[:253] + "..."
        if doc is not None:
            t.eq(delivery(doc), insert_after_container_env(want, [entry]),
                 "target and input are cut with ... to their limits (CT-099)", result=res)
            t.eq(result_errors(doc), [], "the result validates against its schema (CT-099)")
            t.check("credentialDeliveryTruncated" not in doc["data"], "no truncation below 256 entries")
    with t.case("(c) mounts is not an array"):
        cfg = copy.deepcopy(base)
        cfg["mounts"] = "type=bind,source=/etc,target=/x"
        project = write_project(sb, "notarray", cfg)
        res = sb.aibox_run(sb.inspect_args(project))
        doc = expect_success(t, res, "inspect")
        if doc is not None:
            t.eq(delivery(doc), [e for e in want if not e["input"].startswith("/mounts")],
                 "the non-array mounts produces no entry and the rest is unchanged (CT-096)", result=res)
    run_wrong_types(t, sb)


def wrong_type_cases() -> list[dict]:
    """fixtures/classification/wrong-types.json: name, definition, expected."""
    return CONTRACT.fixture_json("classification", "wrong-types.json")


def case_dir_name(index: int) -> str:
    return f"wrong-{index:03d}"


def unrecognized(target: str, pointer: str) -> list[dict]:
    return [{"kind": "unrecognized", "class": "sensitive", "sourceForm": "none", "target": target,
             "access": "not_applicable", "input": pointer}]


def derived_cases() -> list[dict]:
    """Cases derived from the v2 text of CT-105 and mountGrammar (not in wrong-types.json): a repeated key other
    than volume-opt, and a comma or ${ in any string member of an object-form mount. Each is unrecognized and
    sensitive in mounts, workspaceMount and runArgs --mount (rule 1; the target names where it sits)."""
    strings = {
        "repeated-consistency": "type=bind,source=${localWorkspaceFolder}/x,target=/t,consistency=a,consistency=b",
        "repeated-bind-propagation": "type=bind,source=${localWorkspaceFolder}/x,target=/t,bind-propagation=rprivate,bind-propagation=shared",
        "repeated-volume-subpath": "type=volume,source=v,target=/a,volume-subpath=a,volume-subpath=b",
        "repeated-volume-driver": "type=volume,source=v,target=/a,volume-driver=local,volume-driver=local",
    }
    out: list[dict] = []
    for name, value in strings.items():
        out.append({"name": f"derived-mounts-{name}", "definition": {"mounts": [value]}, "expected": unrecognized("mounts", "/mounts/0")})
        out.append({"name": f"derived-workspaceMount-{name}", "definition": {"workspaceMount": value},
                    "expected": unrecognized("mounts", "/workspaceMount")})
        out.append({"name": f"derived-runArgs-mount-{name}", "definition": {"runArgs": ["--mount", value]},
                    "expected": unrecognized("runArgs", "/runArgs/0")})
        out.append({"name": f"derived-runArgs-mount-equals-{name}", "definition": {"runArgs": ["--mount=" + value]},
                    "expected": unrecognized("runArgs", "/runArgs/0")})
    for name, member in (("readOnly-dollar-brace", "${localEnv:X}"), ("readOnly-comma", "true,src=/home/u"),
                         ("readonly-comma", "true,src=/home/u")):
        key = "readonly" if name.startswith("readonly") else "readOnly"
        out.append({"name": f"derived-mounts-object-{name}",
                    "definition": {"mounts": [{"type": "volume", "source": "v", "target": "/a", key: member}]},
                    "expected": unrecognized("mounts", "/mounts/0")})
    out.append({"name": "derived-mounts-object-consistency-dollar-brace",
                "definition": {"mounts": [{"type": "volume", "source": "v", "target": "/a", "consistency": "${containerWorkspaceFolder}"}]},
                "expected": unrecognized("mounts", "/mounts/0")})
    return out


def run_wrong_types(t: T, sb: LocalSandbox) -> None:
    """J-CT-06 (d): every case of wrong-types.json through inspect, each in its own workspace folder (CT-092, CT-105, CT-106)."""
    cases = wrong_type_cases()
    t.check(len(cases) >= 54, "wrong-types.json holds the 54 cases of the contract", actual=len(cases))
    cases = cases + derived_cases()
    for i, case in enumerate(cases):
        with t.case(f"(d) wrong-types {case['name']}"):
            project = write_project(sb, case_dir_name(i), case["definition"])
            res = sb.aibox_run(sb.inspect_args(project))
            doc = expect_success(t, res, "inspect")
            if doc is not None:
                t.eq(delivery(doc), case["expected"], "credentialDelivery equals the case's expected (CT-105, CT-106)", result=res)
                t.eq(result_errors(doc), [], "the result validates against its schema")
            t.check(not os.path.exists(f"{project}/host-hook-ran"), "no hook ran")


def write_project(sb: LocalSandbox, name: str, cfg: dict) -> str:
    path = f"{sb.projects}/{name}/.devcontainer"
    os.makedirs(path)
    with open(f"{path}/devcontainer.json", "w") as fh:
        json.dump(cfg, fh, indent=2)
    return f"{sb.projects}/{name}"


def env_entry(key: str, name: str) -> dict:
    return {"kind": "container_env", "class": "ordinary", "sourceForm": "literal", "target": name,
            "access": "not_applicable", "input": "/containerEnv/" + devcfg.esc(key)}


def insert_after_container_env(want: list[dict], entries: list[dict]) -> list[dict]:
    """The golden with entries that were appended to containerEnv, placed after its last
    entry (document order: a member's keys stay together)."""
    idx = max((i for i, e in enumerate(want) if e["input"].startswith("/containerEnv/")), default=None)
    if idx is None:
        return list(want) + entries
    return want[:idx + 1] + entries + want[idx + 1:]
