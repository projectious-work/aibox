"""The journeys J-TH-01 to J-TH-05. READINGS.md explains the readings R-* that the comments name."""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import forge, judge
from .box import Box, HarnessError, Recorder, snapshot
from .contract import Contract
from .forge import CANARY, Handover, Signer

INVALID, UNTRUSTED, STALE = "handover_invalid", "handover_untrusted", "handover_stale"
DEPLOYMENT, CAPABILITY = "handover_deployment_not_allowed", "handover_capability_missing"
CASES_FROM = datetime(2026, 12, 24, 20, 11, tzinfo=timezone.utc)  # the cases of ainfra have their expected answers from here on (R-CLOCK)
MIB = 1024 * 1024


class Kit:
    """Forges a case, runs the command and records one check."""

    def __init__(self, box: Box, rec: Recorder, contract: Contract):
        self.box, self.rec, self.contract = box, rec, contract
        self.signer = Signer()

    def handover(self, *signers: Signer, completed: datetime | None = None) -> Handover:
        return Handover(list(signers) or [self.signer], completed)

    def policy(self, handover: Handover, *entries: dict, **more) -> dict:
        return forge.policy([handover.deployment], list(entries) or [self.signer.entry()], **more)

    def place(self, handover: Handover, policy: dict | bytes, name: str = "case", after=None) -> tuple[Path, Path]:
        folder = self.box.folder(name)
        directory = handover.write(folder / "handover")
        (folder / "policy").mkdir()
        policy_file = folder / "policy/policy.yaml"
        policy_file.write_bytes(policy if isinstance(policy, bytes) else forge.policy_bytes(policy))
        self.box.own(folder)
        os.chmod(folder / "policy", 0o700)
        if after:  # defects of the file system, made last, so that ownership and mode stay as the case wants them
            after(directory, policy_file)
        return directory, policy_file

    def digest(self, directory: Path, policy: Path) -> str | None:
        present = [directory / n for n in forge.HANDOVER_FILES if n != "provenance.dsse.json" or os.path.lexists(directory / n)]
        if all(p.is_file() and not p.is_symlink() for p in present) and policy.is_file():
            return forge.input_digest(directory, policy)
        return None

    def refuse(self, requirements: str, label: str, codes: str | tuple[str, ...], handover: Handover | None = None, policy: dict | bytes | None = None,
               after=None, forbidden: list[str] = (), allowed_word: str | None = None) -> None:
        handover = handover or self.handover()
        directory, policy_file = self.place(handover, self.policy(handover) if policy is None else policy, "refuse", after)
        answer = self.box.verify(directory, policy_file)
        codes = (codes,) if isinstance(codes, str) else codes
        problems = judge.refused(answer, self.contract, codes, self.digest(directory, policy_file), [CANARY, self.signer.public, *judge.AINFRA_TEXT, *forbidden])
        self.rec.check(f"TH-003 TH-006 {requirements}", f"refused: {label}", problems, answer)

    def accept(self, requirements: str, label: str, handover: Handover | None = None, policy: dict | bytes | None = None, trust: str = "signed",
               signers: set[str] | None = None, exact: bool = True, after=None, more: list = (), request_id: str | None = None) -> None:
        handover = handover or self.handover()
        directory, policy_file = self.place(handover, self.policy(handover) if policy is None else policy, "accept", after)
        answer = self.box.verify(directory, policy_file, *more)
        signers = ({self.signer.name} if trust == "signed" else set()) if signers is None else signers
        self.rec.check(f"TH-003 TH-004 TH-007 {requirements}", f"accepted: {label}",
                       judge.accepted(answer, self.contract, trust, signers, directory, forge.input_digest(directory, policy_file), self.box.project,
                                      request_id, exact), answer)


# ---------------------------------------------------------------- J-TH-01

def j_th_01(box: Box, rec: Recorder, contract: Contract) -> None:
    kit = Kit(box, rec, contract)
    for index, case in enumerate(contract.cases):
        label = f"ainfra case {index + 1}: handover {case['handover']}, policy {case['policy']}, expected {case['expect']}"
        requirements = "TH-003 TH-006 TH-007 TH-020 TH-026 TH-027 TH-028 TH-029"
        if forge.utcnow() < CASES_FROM:
            rec.skip(requirements, label, "the clock of this machine is before the handover of ainfra was completed (R-CLOCK)")
            continue
        folder = box.folder("ainfra")
        directory, policy = folder / "handover", folder / "policy/policy.yaml"
        shutil.copytree(contract.handover_dir(case["handover"]), directory)
        policy.parent.mkdir()
        shutil.copyfile(contract.policy_file(case["policy"]), policy)
        box.own(folder)
        digest = forge.input_digest(directory, policy)
        request = f"th-case-{index + 1}"
        answer = box.verify(directory, policy, "--request-id", request)
        if case["expect"] in ("signed", "unsigned"):
            problems = judge.accepted(answer, contract, case["expect"], set(case.get("signers", [])), directory, digest, box.project, request)
            if len(json.loads((directory / "target.json").read_text())["targets"]) != 2:
                problems.append("the case has not two targets")
            requirements += " TH-004 TH-005"
        else:
            problems = judge.refused(answer, contract, (contract.code_of(case["expect"]),), digest, judge.AINFRA_TEXT)
        rec.check(requirements, label, problems, answer)

    # TH-020: a handover with two defects of neighbouring checks has the code of the first one.
    other = [f"{CANARY}-other"]
    old = forge.utcnow() - timedelta(days=3)
    stranger = Signer(f"{CANARY}-stranger")

    def two(label, code, change=None, signers=(), completed=None, **policy):
        h = kit.handover(*signers, completed=completed)
        if change:
            change(h)
        kit.refuse("TH-020", f"order of checks: {label}", code, h, {**kit.policy(h), **policy})

    def bad_policy(h):
        h.late_statement = _wrong_digest(0)
    two("the policy before the digests", INVALID, bad_policy, maximumAge="never")

    def bad_schema(h):
        h.result["schema_version"] = "3"
        h.late_statement = _wrong_digest(0)
    two("a schema before the digests", INVALID, bad_schema)
    two("a digest before the deployment", UNTRUSTED, lambda h: setattr(h, "late_statement", _wrong_digest(1)), deployments=other)
    two("a document that disagrees before the deployment", UNTRUSTED, lambda h: h.target["deployment"].update(digest=forge.digest_of("x")), deployments=other)
    two("a signature before the deployment", UNTRUSTED, signers=[stranger], deployments=other)
    two("the deployment before the age", DEPLOYMENT, completed=old, deployments=other)
    two("the age before the capabilities", STALE, completed=old, capabilities=["podman"])
    kit.accept("TH-020", "the forged handover without a defect (control of the order of checks)")


def _wrong_digest(subject: int):
    def change(statement):
        statement["subject"][subject]["digest"]["sha256"] = forge.sha256(b"another file")
    return change


# ---------------------------------------------------------------- J-TH-02

def j_th_02(box: Box, rec: Recorder, contract: Contract) -> None:
    kit = Kit(box, rec, contract)
    handover = kit.handover()
    directory, policy = kit.place(handover, kit.policy(handover))
    # The good handover and policy stand in every wrong command line, so that nothing but the command line can be the cause.
    wrong = {
        "no directory": ["target", "verify", "--target-policy", policy],
        "no policy": ["target", "verify", directory],
        "neither directory nor policy": ["target", "verify"],
        "two directories": ["target", "verify", directory, directory, "--target-policy", policy],
        "--policy in place of --target-policy": ["target", "verify", directory, "--policy", policy],
        "--policy next to --target-policy": ["target", "verify", directory, "--target-policy", policy, "--policy", policy],
        "--target-policy without a value": ["target", "verify", directory, "--target-policy"],
        "--target-policy twice": ["target", "verify", directory, "--target-policy", policy, "--target-policy", policy],
        "an unknown subcommand": ["target", "export", directory, "--target-policy", policy],
        "no subcommand": ["target"],
        "an unknown flag": ["target", "verify", directory, "--target-policy", policy, "--unsigned"],
        "no policy, and a directory that does not exist": ["target", "verify", box.root / "absent"],
        "two directories that do not exist": ["target", "verify", box.root / "absent", box.root / "absent-2", "--target-policy", box.root / "absent-3"],
    }
    for flag, value in (("--config", ".devcontainer/devcontainer.json"), ("--runtime-context", "default"), ("--context", "local"), ("--no-input", None), ("--yes", None),
                        ("--expected-input-digest", forge.digest_of("x"))):
        wrong[f"{flag}, a flag of other commands"] = ["target", "verify", directory, "--target-policy", policy, flag, *([value] if value else [])]
    for label, args in wrong.items():
        answer = box.run(*args)
        rec.check("TH-001", f"usage_error: {label}", judge.usage_error(answer), answer)
    answer = box.run("target", "verify", directory, "--format", "json")
    try:
        doc = json.loads(answer.stdout)
        got = (answer.exit, doc.get("operation"), doc.get("outcome"), (doc.get("error") or {}).get("code"))
    except ValueError:
        got = "no JSON document"
    want = (2, "invalid_request", "failed", "invalid_input")
    rec.check("TH-001", "with --format json a missing policy gives the envelope of settings-and-logging@v2 OUT-006", [] if got == want else [f"got {got}, expected {want}"], answer)

    kit.accept("TH-001", "the same command line without a mistake (control)")
    kit.accept("TH-001", "--request-id", more=["--request-id", "th-request-1"], request_id="th-request-1")
    settings, env_file = box.root / "settings.json", box.root / "empty.env"
    settings.write_text('{"schemaVersion": 1}\n' if _settings_version(contract) == 1 else json.dumps({"schemaVersion": _settings_version(contract)}))
    env_file.write_text("# nothing\n")
    box.own(settings, env_file)
    for flag, value in (("--color", "never"), ("--log-level", "error"), ("--log-format", "jsonl"), ("--log-file", "th.jsonl"), ("--timeout", "30"),
                        ("--settings-file", settings), ("--env-file", env_file), ("--project", box.project)):
        kit.accept("TH-001", f"{flag} is a flag of the command", more=[flag, value])
    answer = box.verify(directory, policy, fmt="yaml")
    problems = []
    try:
        doc = yaml.safe_load(answer.stdout)
        if answer.exit != 0 or not isinstance(doc, dict) or doc.get("operation") != "verify_target" or doc.get("outcome") != "succeeded":
            problems = ["no accepted result of verify_target"]
        else:
            problems = [e.message[:200] for e in contract.result_schema.iter_errors(doc)]
    except yaml.YAMLError as exc:
        problems = [f"no YAML: {exc}"]
    rec.check("TH-001 TH-003", "--format yaml gives the same result form", problems, answer)

    # TH-002: relative to the working directory, also when --project names another folder.
    cwd = directory.parent
    for label, args, where in (
            ("a relative directory and policy", ["handover", "policy/policy.yaml"], cwd),
            ("paths with ..", ["../handover", "policy.yaml"], cwd / "policy")):
        answer = box.verify(*args, "--project", box.project, cwd=where)
        rec.check("TH-002", f"accepted: {label}, resolved against the working directory and not against --project",
                  judge.accepted(answer, contract, "signed", {kit.signer.name}, directory, forge.input_digest(directory, policy), box.project), answer)
    answer = box.verify("handover", "policy/policy.yaml", "--project", cwd, cwd=box.project)
    rec.check("TH-002", "refused: relative paths that exist only below --project",
              judge.refused(answer, contract, (INVALID, "invalid_input")), answer)  # R-ABSENT

    # TH-008
    unsigned = kit.handover()
    unsigned.envelope = lambda payload: None
    answer = box.verify(directory, policy, fmt="human")
    problems = ([] if answer.exit == 0 else [f"exit is {answer.exit}"]) + judge.statement(answer.stdout.decode(errors="replace"))
    problems += [f"{word!r} is not in the text" for word in ("verify_target", "succeeded") if word not in answer.stdout.decode(errors="replace")]
    rec.check("TH-008", "the human output of a success has the statement", problems, answer)
    folder, unsigned_policy = kit.place(unsigned, forge.policy([unsigned.deployment], None, unsigned="allow"))
    answer = box.verify(folder, unsigned_policy, fmt="human")
    rec.check("TH-005 TH-008", "the human output of an unsigned success has the statement and the word unsigned",
              judge.statement(answer.stdout.decode(errors="replace")) + ([] if "unsigned" in answer.text else ["unsigned is not named"]), answer)
    listed = set(contract.interfaces["command"]["selectors"]) | set(contract.interfaces["command"]["commonFlags"]) | {"--target-policy"}
    for args in (["target", "verify", "--help"], ["help", "target", "verify"]):
        answer = box.run(*args)
        text = answer.stdout.decode(errors="replace")
        # OI-212: every help opens with examples of all commands; the flags of this command follow at "Usage:".
        shown = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", text.split("Usage:", 1)[-1])) - {"--help"}
        problems = [] if answer.exit == 0 else [f"exit is {answer.exit}"]
        problems += judge.statement(text)
        problems += [f"{flag} is not in the help" for flag in sorted(listed - shown)] + [f"the help names {flag}" for flag in sorted(shown - listed)]
        rec.check("TH-001 TH-008", f"`aibox {' '.join(args)}` has the statement and exactly the flags of the contract", problems, answer)
    answer = box.run("help")
    rec.check("TH-001", "`aibox help` names `aibox target verify`", [] if "aibox target verify" in answer.text else ["not named"], answer)
    pages = [p for p in (contract.repo / "docs-site").rglob("*.md*") if "node_modules" not in p.parts and "target verify" in p.read_text(errors="replace")]
    best = min((judge.statement(re.sub(r"[`*_]", "", p.read_text(errors="replace"))) for p in pages), key=len, default=["no page below docs-site names `target verify`"])
    rec.check("TH-008", "a page of the documentation that names the command has the statement (R-DOCS)", best)

    # TH-043
    for name in contract.other_commands:
        operands = ["operation-1"] if name == "operation status" else []
        answer = box.run(*name.split(), *operands, "--target-policy", policy)
        rec.check("TH-043", f"`aibox {name}` rejects --target-policy", judge.usage_error(answer), answer)
    base = ["target", "verify", directory]
    for variable in ("TARGET_POLICY", "AINFRA_TARGET_POLICY"):
        answer = box.run(*base, env={variable: str(policy)})
        rec.check("TH-043", f"the environment variable {variable} selects no policy", judge.usage_error(answer), answer)
    answer = box.run(*base, env={"AIBOX_TARGET_POLICY": str(policy)})
    rec.check("TH-043", "the environment variable AIBOX_TARGET_POLICY selects no policy", judge.usage_error(answer, ("usage_error", "unknown_environment_name")), answer)
    chosen = box.root / "choosing.json"
    chosen.write_text(json.dumps({"schemaVersion": _settings_version(contract), "target": {"policy": str(policy)}}))
    box.own(chosen)
    answer = box.run(*base, "--settings-file", chosen)
    rec.check("TH-043", "a settings file selects no policy", judge.usage_error(answer, ("usage_error", "unknown_key")), answer)
    planted = box.folder("planted")
    (planted / ".devcontainer").mkdir()
    (planted / ".aibox").mkdir()
    (planted / ".devcontainer/devcontainer.json").write_text(json.dumps({"image": "example.invalid/none:1", "customizations": {"aibox": {"targetPolicy": str(policy)}}}))
    for name in ("target-policy.yaml", "policy.yaml", ".aibox/target-policy.yaml", ".devcontainer/target-policy.yaml"):
        shutil.copyfile(policy, planted / name)
    box.own(planted)
    answer = box.run(*base, cwd=planted)
    rec.check("TH-043", "a file of the project selects no policy", judge.usage_error(answer), answer)
    for context in ("knowledge", "local", "operator"):
        label = f"the MCP context {context} lists no tool for a handover"
        try:
            tools = box.tools(context, *(["--policy", box.root / "no-operator-policy.json"] if context == "operator" else []))
        except HarnessError as exc:
            rec.check("TH-043", label, [str(exc)])
            continue
        # Names and input members only: the word handover in a description can mean the pause note of a session.
        pattern = re.compile(r"hand.?over|verify.?target|target.?verify|target.?policy", re.IGNORECASE)
        problems = [f"tool {t['name']}" for t in tools if pattern.search(t["name"]) or pattern.search(json.dumps(t.get("inputSchema", {})))]
        rec.check("TH-043", label, problems or ([] if tools else ["the context lists no tool at all, so the check has no control"]))


def _settings_version(contract: Contract):
    schema = json.loads((contract.repo / "docs/specs/settings-and-logging/v2/schemas/process-settings.schema.json").read_text())
    version = schema["properties"]["schemaVersion"]
    return version.get("const", (version.get("enum") or [1])[0])


# ---------------------------------------------------------------- J-TH-03

def j_th_03(box: Box, rec: Recorder, contract: Contract) -> None:
    kit = Kit(box, rec, contract)
    kit.accept("TH-021 TH-022 TH-024 TH-026 TH-027", "the forged handover without a defect (control of every case below)")
    _documents(kit)
    _references_and_secrets(kit)
    _agreement(kit)
    _files(kit)
    _signatures(kit)
    _times_and_capabilities(kit)
    _policies(kit)


def _documents(kit: Kit) -> None:
    folder = kit.contract.ainfra / "fixtures"
    for path in [*sorted(folder.glob("invalid/result-*.json")), *sorted(folder.glob("refused/*.json"))]:
        requirement = "TH-024" if path.parent.name == "refused" else "TH-022"
        result = json.loads(path.read_text())
        good = json.loads((kit.contract.ainfra / "examples/handover/result.json").read_text())["targets"]
        # The defect in result.json alone has to be found there: a consumer that reads only target.json would report a disagreement instead.
        for label, targets in (("in result.json", good), ("in both documents", result.get("targets"))):
            if targets is None:
                continue
            h = kit.handover()
            h.result, h.target["targets"] = result, copy.deepcopy(targets)
            kit.refuse(requirement, f"ainfra {path.parent.name}/{path.name}, {label}", INVALID, h, forbidden=["not-a-field"])
    h = kit.handover()
    h.result = json.loads((kit.contract.ainfra / "examples/handover/result.json").read_text())
    kit.accept("TH-022 TH-024", "the result of ainfra without a change (control of invalid/ and refused/)", h)

    h = kit.handover()
    h.target["targets"] = h.result["targets"]
    h.result = {"schema_version": "1", "hosts": h.result["hosts"]}
    kit.refuse("TH-023", "a valid result of version 1", INVALID, h)

    names = ("result", "target", "provenance", "envelope")
    first = {"result": '"hosts": ', "target": '"uri": ', "provenance": '"_type": ', "envelope": '"payloadType": '}
    nested = {"result": '"port": ', "target": '"port": ', "provenance": '"source": ', "envelope": '"sig": '}

    def twice(member: str, spelling: str | None = None):
        def change(data: bytes) -> bytes:
            text = data.decode()
            start = text.index(member)
            value, end = json.JSONDecoder().raw_decode(text, start + len(member))
            return (text[:start] + (spelling or member) + json.dumps(value) + ", " + text[start:]).encode()
        return change
    defects = {
        "a member twice with the same value": lambda n: twice(first[n]),
        "a member twice in a nested object": lambda n: twice(nested[n]),
        "a member twice, once written with an escape": lambda n: twice(first[n], first[n].replace(first[n][2], f"\\u{ord(first[n][2]):04x}", 1)),
        "data after the document": lambda n: lambda data: data + b"{}\n",
        "an incomplete document": lambda n: lambda data: data.rstrip()[:-1],
        "an empty file": lambda n: lambda data: b"",
        "a list around the document": lambda n: lambda data: b"[" + data + b"]",
        "an unknown member": lambda n: lambda data: data.replace(b"{", b'{"zqx-unknown": 1, ', 1),
        "a member name in capitals": lambda n: lambda data: data.replace(first[n].encode(), first[n].upper().encode(), 1),
        "UTF-16 text": lambda n: lambda data: data.decode().encode("utf-16"),
    }
    for label, make in defects.items():
        for name in names:
            h = kit.handover()
            setattr(h, f"{name}_bytes", make(name))
            kit.refuse("TH-022", f"{label}, in {'provenance.dsse' if name == 'envelope' else name}.json", INVALID, h)
    h = kit.handover()
    h.provenance_bytes = lambda data: data.replace(b"git.example.com", b"git.example\xff.com")
    kit.refuse("TH-022", "a byte that is not UTF-8, in a text of provenance.json", INVALID, h)
    h = kit.handover()
    h.statement["predicate"]["template"]["source"] = f"git::https://git.example.com/{CANARY}-\u00fc\U0001f600.git"
    kit.accept("TH-022", "text outside ASCII in provenance.json (control of UTF-8)", h)
    h = kit.handover()
    h.target_bytes = lambda data: json.dumps(json.loads(data), sort_keys=True).encode()
    h.result_bytes = lambda data: json.dumps(json.loads(data), separators=(",", ":")).encode()
    kit.accept("TH-022 TH-026", "another member order and other white space with right digests", h)

    for bad in ("2026-02-30T10:00:00Z", "2026-13-01T10:00:00Z", "2026-06-15T25:00:00Z", "2026-06-15T10:60:00Z"):
        def everywhere(h, value):
            h.target["run"]["appliedAt"] = h.statement["predicate"]["run"]["appliedAt"] = value
        h = kit.handover()
        everywhere(h, bad)
        kit.refuse("TH-022", f"the time {bad} as appliedAt in both documents", INVALID, h)
    places = {
        "plannedAt of the statement": lambda h, v: h.statement["predicate"]["run"].update(plannedAt=v),
        "startedAt of a stage": lambda h, v: h.statement["predicate"]["stages"][1].update(startedAt=v),
        "completedAt in both documents": lambda h, v: (h.target["run"].update(completedAt=v), h.statement["predicate"]["run"].update(completedAt=v)),
    }
    for label, change in places.items():
        h = kit.handover()
        change(h, "2026-02-30T10:00:00Z")
        kit.refuse("TH-022", f"the time 2026-02-30T10:00:00Z as {label}", INVALID, h)
    h = kit.handover()
    h.statement["predicate"]["run"]["plannedAt"] = "2024-02-29T10:00:00Z"
    kit.accept("TH-022", "a leap day that exists as plannedAt (control)", h)


def _references_and_secrets(kit: Kit) -> None:
    runner, cluster = f"{CANARY}-runner", f"{CANARY}-cluster"

    def change(label, edit, requirement="TH-024", codes=INVALID, **kw):
        h = kit.handover()
        edit(h.result["targets"])
        kit.refuse(requirement, label, codes, h, **kw)
    ssh, kube = (lambda t: t[runner]["endpoints"][0]), (lambda t: t[cluster]["endpoints"][0])
    change("a credential that does not resolve", lambda t: ssh(t).update(credential="zqx-absent"))
    change("a trust anchor that does not resolve", lambda t: ssh(t).update(trust="zqx-absent"))
    change("a provider that does not resolve", lambda t: t[runner]["references"]["credentials"]["zqx-deployer-key"].update(provider="zqx-absent"))
    change("a credential that only another target has", lambda t: ssh(t).update(credential="zqx-cluster-admin"))
    change("an unused credential", lambda t: t[runner]["references"]["credentials"].update({"zqx-spare": {"type": "ssh-key"}}))
    change("an unused trust anchor", lambda t: t[runner]["references"]["trust"].update({"zqx-spare": {"type": "ssh-ca"}}))
    change("an unused provider", lambda t: t[cluster]["references"]["providers"].update(
        {"zqx-spare": {"type": "openbao", "address": "https://zqx-spare.example.com", "auth": ["token"]}}))
    for capability in ("docker", "podman", "ssh"):
        change(f"the capability {capability} without an ssh endpoint", lambda t, c=capability: t[cluster].update(capabilities=["kubernetes", c]))
    change("the capability kubernetes without a kubernetes endpoint", lambda t: t[runner]["capabilities"].append("kubernetes"))
    change("a kubernetes endpoint without its capability", lambda t: (
        t[runner]["endpoints"].append(copy.deepcopy(kube(t))), t[runner]["references"]["credentials"].update({"zqx-cluster-admin": {"type": "kubeconfig"}}),
        t[runner]["references"]["trust"].update({"zqx-cluster-ca": {"type": "x509-ca"}})))
    allowed = {a["protocol"]: a for a in kit.contract.interfaces["access"]}
    for protocol, name, credential, trust in (("ssh", runner, "zqx-deployer-key", "zqx-host-keys"), ("kubernetes", cluster, "zqx-cluster-admin", "zqx-cluster-ca")):
        other = allowed["kubernetes" if protocol == "ssh" else "ssh"]
        for kind in other["credentials"]:
            change(f"the credential type {kind} at an {protocol} endpoint", lambda t, k=kind: t[name]["references"]["credentials"][credential].update(type=k))
        for kind in other["trust"]:
            change(f"the trust type {kind} at an {protocol} endpoint", lambda t, k=kind: t[name]["references"]["trust"][trust].update(type=k))
        for kind in allowed[protocol]["credentials"]:
            for anchor in allowed[protocol]["trust"]:
                h = kit.handover()
                references = h.result["targets"][name]["references"]
                references["credentials"][credential]["type"], references["trust"][trust]["type"] = kind, anchor
                kit.accept("TH-024", f"credential type {kind} with trust type {anchor} at an {protocol} endpoint (control)", h)
        for capability in allowed[protocol]["capabilities"]:
            h = kit.handover()
            h.result["targets"][name]["capabilities"] = [capability]
            kit.accept("TH-024", f"the capability {capability} with an {protocol} endpoint (control)", h)

    # Put together at run time, so that no scanner takes this file for a leak. Only shapes that the schemas let through can be the one cause.
    body = "Zq7" * 14
    texts = {"ghp": "gh" + "p_" + body[:36], "gho": "gh" + "o_" + body[:40], "github_pat": "github" + "_pat_" + body[:22], "sk": "s" + "k-" + body[:20],
             "xoxb": "xo" + "xb-" + "1234", "jwt": "ey" + "J" + body[:12] + "." + body[:12] + ".x"}
    texts["AKIA"] = "AK" + "IA" + "Z7Q" * 5 + "Z"

    def rename(targets, new):
        targets[new] = targets.pop(runner)

    def rename_credential(targets, new):
        references = targets[runner]["references"]["credentials"]
        references[new] = references.pop("zqx-deployer-key")
        ssh(targets)["credential"] = new

    def rename_trust(targets, new):
        references = targets[runner]["references"]["trust"]
        references[new] = references.pop("zqx-host-keys")
        ssh(targets)["trust"] = new

    def rename_provider(targets, new):
        references = targets[cluster]["references"]
        references["providers"][new] = references["providers"].pop("zqx-vault")
        references["credentials"]["zqx-cluster-admin"]["provider"] = new
    for label, secret in texts.items():
        change(f"secret-shaped text ({label}) as the user of an endpoint", lambda t, s=secret: ssh(t).update(user=s), "TH-025", forbidden=[secret])
        if re.fullmatch(r"[A-Za-z0-9.:-]+", secret):
            change(f"secret-shaped text ({label}) as an address", lambda t, s=secret: ssh(t).update(address=s), "TH-025", forbidden=[secret])
    for label, secret in (("sk", "s" + "k-" + "zq7" * 7), ("xoxb", "xo" + "xb-" + "zq7")):
        for place, edit in (("target", rename), ("credential", rename_credential), ("trust anchor", rename_trust), ("provider", rename_provider)):
            change(f"secret-shaped text ({label}) as the name of a {place}", lambda t, e=edit, s=secret: e(t, s), "TH-025", forbidden=[secret])
    host = "s" + "k-" + "zq7" * 7
    change("secret-shaped text (sk) in the address of a provider",
           lambda t: t[cluster]["references"]["providers"]["zqx-vault"].update(address=f"https://{host}.example.com"), "TH-025", forbidden=[host])
    h = kit.handover()
    h.result["targets"][runner]["endpoints"][0].update(user="ghp_short", address="s" + "k-short.example.com")
    kit.accept("TH-025", "text that is too short for a secret shape (control)", h)


def _agreement(kit: Kit) -> None:
    runner = f"{CANARY}-runner"
    for index, name in enumerate(("result.json", "target.json")):
        h = kit.handover()
        h.late_statement = _wrong_digest(index)
        kit.refuse("TH-026", f"the statement has another digest of {name}, signed", UNTRUSTED, h)

    def address(target):
        target["targets"][runner]["endpoints"][0]["address"] = "zqx-elsewhere.example.com"

    def one_target_less(target):
        del target["targets"][runner]
    late = {
        "another address in the targets of target.json": address,
        "a target less in target.json": one_target_less,
        "another digest of result.json in target.json": lambda t: t["result"].update(digest=forge.digest_of("another result")),
        "another digest of the deployment": lambda t: t["deployment"].update(digest=forge.digest_of("another deployment")),
        "another appliedAt": lambda t: t["run"].update(appliedAt="2026-01-01T00:00:00Z"),
    }
    for label, change in late.items():
        h = kit.handover()
        h.late_target = change
        kit.refuse("TH-026", f"{label}, signed", UNTRUSTED, h)

    other_run, other_name = f"{CANARY}-run-fedcba9876543210", f"{CANARY}-production"
    # The URI follows the changed name or run, so that target.json is right in itself.
    h = kit.handover()
    h.target.update(uri=h.target["uri"].replace(h.deployment, other_name), deployment={**h.target["deployment"], "name": other_name})
    kit.refuse("TH-026", "another deployment name in target.json, both allowed by the policy", UNTRUSTED, h,
               forge.policy([h.deployment, other_name], [kit.signer.entry()]))
    h = kit.handover()
    h.target["uri"] = h.target["uri"].replace(h.target["run"]["id"], other_run)
    h.target["run"]["id"] = other_run
    kit.refuse("TH-026", "another run in target.json", UNTRUSTED, h)
    h = kit.handover()
    h.target["run"]["completedAt"] = forge.stamp(h.completed + timedelta(seconds=1))
    kit.refuse("TH-026", "another completedAt in target.json", UNTRUSTED, h)
    for label, old, new in (("deployment", f"{CANARY}-development", other_name), ("run", f"{CANARY}-run-0123456789abcdef", other_run)):
        h = kit.handover()
        h.target["uri"] = h.target["uri"].replace(old, new)
        kit.refuse("TH-026", f"the URI of target.json names another {label} (R-URI)", (UNTRUSTED, INVALID), h)
    h = kit.handover()
    h.provenance_bytes = lambda data: data + b" "
    h.envelope = lambda payload: kit.handover().default_envelope(payload[:-1])
    kit.refuse("TH-027", "the payload differs from provenance.json by a space at the end and is signed", UNTRUSTED, h)


def _files(kit: Kit) -> None:
    def add(name, content=b"zqx"):
        def after(directory, policy):
            (directory / name).write_bytes(content)
            kit.box.own(directory / name)
        return after
    for name in ("README.md", ".hidden", "policy.yaml", "result.json.sig", "Result.json"):
        kit.refuse("TH-021", f"an additional file {name}", INVALID, after=add(name))

    def subfolder(directory, policy):
        (directory / "extra").mkdir()
        kit.box.own(directory / "extra")
    kit.refuse("TH-021", "an additional empty folder", INVALID, after=subfolder)
    for name in forge.HANDOVER_FILES:
        if name != "provenance.dsse.json":
            kit.refuse("TH-021", f"{name} is missing", INVALID, after=lambda directory, policy, n=name: (directory / n).unlink())

        def link(directory, policy, n=name):
            shutil.move(directory / n, directory.parent / n)
            (directory / n).symlink_to(directory.parent / n)
        kit.refuse("TH-021", f"{name} is a link to the right content", INVALID, after=link)

        def folder(directory, policy, n=name):
            (directory / n).unlink()
            (directory / n).mkdir()
            kit.box.own(directory / n)
        kit.refuse("TH-021", f"{name} is a folder", INVALID, after=folder)

        def pipe(directory, policy, n=name):
            (directory / n).unlink()
            os.mkfifo(directory / n, 0o644)
            kit.box.own(directory / n)
        kit.refuse("TH-021", f"{name} is a pipe that nobody writes", INVALID, after=pipe)
    for size, name in ((16 * MIB + 1, "result"), (16 * MIB + 1, "target"), (16 * MIB + 1, "provenance"), (16 * MIB + 1, "envelope"), (16 * MIB, "result")):
        h = kit.handover()
        if name == "provenance":  # else the payload would make the envelope too large as well
            h.envelope = lambda payload: None
        setattr(h, f"{name}_bytes", lambda data, s=size: data + b" " * (s - len(data)))
        if size == 16 * MIB:
            kit.accept("TH-021", "result.json of exactly 16 MiB (control)", h)
        elif name == "provenance":
            kit.refuse("TH-021", "provenance.json of 16 MiB and one byte, white space at the end", INVALID, h, {**kit.policy(h), "unsigned": "allow"})
        else:
            kit.refuse("TH-021", f"{name if name != 'envelope' else 'provenance.dsse'}.json of 16 MiB and one byte, white space at the end", INVALID, h)

    # A path that names nothing, or no folder: the contract gives no code of its own (R-ABSENT).
    directory, policy = kit.place(kit.handover(), kit.policy(kit.handover()))
    for label, where in (("a handover directory that does not exist", directory.parent / "absent"), ("a file as the handover directory", directory / "target.json")):
        answer = kit.box.verify(where, policy)
        kit.rec.check("TH-003 TH-006 TH-021", f"refused: {label}", judge.refused(answer, kit.contract, (INVALID, "invalid_input"), forbidden=[CANARY]), answer)


def _signatures(kit: Kit) -> None:
    rec, release, stranger = kit.rec, Signer(f"{CANARY}-release"), Signer(f"{CANARY}-stranger")
    platform = kit.signer

    def signed(make):
        h = kit.handover()
        h.envelope = lambda payload: forge.envelope(payload, make(payload))
        return h
    right = lambda payload, signer=platform: signer.sign(forge.pae(forge.PAYLOAD_TYPE, payload))  # noqa: E731
    for label, make in {
        "a signature over the payload without the DSSE encoding": lambda p: platform.sign(p),
        "a signature over another payload type": lambda p: platform.sign(forge.pae("application/json", p)),
        "a signature over the Base64 text of the payload": lambda p: platform.sign(forge.pae(forge.PAYLOAD_TYPE, base64.b64encode(p))),
        "a signature that is one byte short": lambda p: base64.b64encode(base64.b64decode(right(p))[:-1]).decode(),
        "a signature with one byte more": lambda p: base64.b64encode(base64.b64decode(right(p)) + b"\0").decode(),
    }.items():
        kit.refuse("TH-027", label, UNTRUSTED, signed(lambda p, m=make: [{"keyid": platform.keyid, "sig": m(p)}]))
    kit.refuse("TH-027", "a signature of a key that the policy does not have, with the keyid of one that it has", UNTRUSTED,
               signed(lambda p: [{"keyid": platform.keyid, "sig": right(p, stranger)}]))
    for label, more in (("no keyid", {}), ("an empty keyid", {"keyid": ""}), ("the keyid of another key", {"keyid": stranger.keyid})):
        kit.accept("TH-027", f"a valid signature with {label}", signed(lambda p, m=more: [{**m, "sig": right(p)}]))
    kit.accept("TH-027", "a valid signature after an unknown one", signed(lambda p: [{"sig": right(p, stranger)}, {"sig": right(p)}]))

    both = [platform.entry(), release.entry()]
    names = {platform.name, release.name}

    def threshold(entries, **more):
        return forge.policy([f"{CANARY}-development"], entries, **{"threshold": 2, **more})
    pair = lambda: kit.handover(platform, release)  # noqa: E731
    kit.accept("TH-027", "two signers at the threshold 2 (control)", pair(), threshold(both), signers=names)
    kit.accept("TH-027", "two signatures in the other order at the threshold 2", kit.handover(release, platform), threshold(both), signers=names)
    kit.accept("TH-027", "two signers at the threshold 1 (R-SIGNERS)", pair(), threshold(both, threshold=1), signers=names, exact=False)
    kit.refuse("TH-027", "one signer at the threshold 2", UNTRUSTED, kit.handover(platform), threshold(both))
    kit.refuse("TH-027", "one known and one unknown signer at the threshold 2", UNTRUSTED, kit.handover(platform, stranger), threshold(both))
    kit.refuse("TH-027", "one signer twice with different keyids at the threshold 2", UNTRUSTED,
               signed(lambda p: [{"keyid": platform.keyid, "sig": right(p)}, {"keyid": release.keyid, "sig": right(p)}]), threshold(both))
    kit.refuse("TH-027", "one of two signers is revoked at the threshold 2", UNTRUSTED, pair(), threshold([platform.entry(), release.entry(revoked=True)]))
    kit.accept("TH-027", "one of two signers is revoked at the threshold 1", pair(), threshold([platform.entry(), release.entry(revoked=True)], threshold=1))
    kit.accept("TH-027", "revoked: false", policy=kit.policy(kit.handover(), platform.entry(revoked=False)))

    now = forge.utcnow()
    day = timedelta(days=1)
    entry = lambda start, end: platform.entry(**({"notBefore": forge.stamp(start)} if start else {}), **({"notAfter": forge.stamp(end)} if end else {}))  # noqa: E731
    simple = lambda e: forge.policy([f"{CANARY}-development"], [e])  # noqa: E731
    kit.accept("TH-027", "a signer whose period covers the run and the present (control)", policy=simple(entry(now - day, now + day)))
    kit.refuse("TH-027", "a signer whose period ended before the run", UNTRUSTED, policy=simple(entry(None, now - day)))
    kit.refuse("TH-027", "a signer whose period has not begun", UNTRUSTED, policy=simple(entry(now + day, None)))

    # "The time" of TH-027 is either the time of the verification or completedAt (R-SIGNER-TIME). Exactly one of the two periods can be right.
    h = kit.handover(completed=now - timedelta(hours=6))
    middle = now - timedelta(hours=3)
    outcomes = []
    for period in (entry(None, middle), entry(middle, None)):
        directory, policy = kit.place(h, simple(period))
        answer = kit.box.verify(directory, policy)
        digest = forge.input_digest(directory, policy)
        yes = judge.accepted(answer, kit.contract, "signed", {platform.name}, directory, digest, kit.box.project)
        outcomes.append("accepted" if not yes else "refused" if not judge.refused(answer, kit.contract, (UNTRUSTED,), digest, [CANARY]) else "neither")
    rec.check("TH-027", "of two periods, one with only completedAt and one with only the present, exactly one is accepted",
              [] if sorted(outcomes) == ["accepted", "refused"] else [f"period with completedAt: {outcomes[0]}, period with the present: {outcomes[1]}"])
    if outcomes == ["accepted", "refused"]:
        rec.note("R-SIGNER-TIME: the product compares the period of a signer with completedAt")
        h = kit.handover()
        kit.accept("TH-027", "notAfter equals completedAt", h, simple(entry(None, h.completed)))
        kit.accept("TH-027", "notBefore equals completedAt", h, simple(entry(h.completed, None)))
    else:
        rec.note("R-SIGNER-TIME: the product compares the period of a signer with the present; whether the ends are included cannot be seen from outside")

    # TH-028
    def bare():
        h = kit.handover()
        h.envelope = lambda payload: None
        return h
    allow = lambda h: {**kit.policy(h), "unsigned": "allow"}  # noqa: E731
    kit.refuse("TH-028", "no envelope and unsigned: refuse", UNTRUSTED, bare(), {**kit.policy(bare()), "unsigned": "refuse"})
    kit.accept("TH-005 TH-028", "no envelope, signers in the policy and unsigned: allow", bare(), allow(bare()), trust="unsigned")
    kit.accept("TH-027 TH-028", "a valid signature and unsigned: allow", policy=allow(bare()))
    kit.refuse("TH-027 TH-028", "a signature of an unknown key, although unsigned: allow", UNTRUSTED, kit.handover(stranger), allow(bare()))


def _times_and_capabilities(kit: Kit) -> None:
    now = lambda: forge.utcnow().replace(microsecond=0)  # noqa: E731
    second = timedelta(seconds=1)
    # "5 minutes and 1 second in the future" has to hold when the product reads its clock, so the case is repeated when the machine was too slow.
    for _ in range(5):
        completed = now() + 303 * second
        h = kit.handover(completed=completed)
        directory, policy = kit.place(h, kit.policy(h))
        answer = kit.box.verify(directory, policy)
        if completed - datetime.fromtimestamp(answer.ended, timezone.utc) > 300 * second:
            kit.rec.check("TH-003 TH-006 TH-029", "refused: completedAt a second or two more than 5 minutes in the future",
                          judge.refused(answer, kit.contract, (STALE,), forge.input_digest(directory, policy), [CANARY]), answer)
            break
    else:
        kit.rec.skip("TH-029", "refused: completedAt a second or two more than 5 minutes in the future", "the machine is too slow: each run took longer than two seconds")
    kit.accept("TH-029", "completedAt 5 minutes in the future", kit.handover(completed=now() + 300 * second))
    kit.refuse("TH-029", "completedAt a day in the future", STALE, kit.handover(completed=now() + 86400 * second))
    for age, seconds in (("1h", 3600), ("90m", 5400)):
        h = kit.handover(completed=now() - (seconds + 2) * second)
        kit.refuse("TH-029", f"completedAt two seconds older than maximumAge {age}", STALE, h, kit.policy(h, maximum_age=age))
        h = kit.handover(completed=now() - (seconds - 60) * second)
        kit.accept("TH-029", f"completedAt a minute younger than maximumAge {age} (control)", h, kit.policy(h, maximum_age=age))
    h = kit.handover()
    kit.refuse("TH-029", "a deployment that the policy does not list", DEPLOYMENT, h, forge.policy([f"{CANARY}-developmen", f"{CANARY}-development-2"], [kit.signer.entry()]))
    kit.accept("TH-029", "a deployment that the policy lists among others", h, forge.policy([f"{CANARY}-other", h.deployment], [kit.signer.entry()]))
    kit.refuse("TH-029", "one required capability is missing", CAPABILITY, h, kit.policy(h, capabilities=["docker", "podman"]))
    kit.accept("TH-029", "every required capability, at different targets (R-CAPABILITIES)", h, kit.policy(h, capabilities=["kubernetes", "docker", "ssh"]))


def _policies(kit: Kit) -> None:
    box, platform, second = kit.box, kit.signer, Signer(f"{CANARY}-release")
    good = forge.policy_bytes(kit.policy(kit.handover()))
    for path in sorted((kit.contract.ainfra / "fixtures/invalid").glob("policy-*.yaml")):
        kit.refuse("TH-041", f"ainfra invalid/{path.name}", INVALID, policy=path.read_bytes(), forbidden=["bm90LWEta2V5"])

    def text(label, data, requirement="TH-041"):
        kit.refuse(requirement, f"the policy {label}", INVALID, policy=data)
    text("has an unknown member", good + b"zqx-unknown: true\n")
    text("has a member twice", good + b"maximumAge: 24h\n")
    text("has a member of a signer twice", good.replace(b"- name: ", b"- name: zqx-first\n  name: ", 1))
    text("is two YAML documents", good + b"---\n" + good)
    text("is no YAML", b"deployments: [zqx\n")
    text("is empty", b"")
    text("is a list", b"- zqx\n")
    text("has another kind", good.replace(b"TargetPolicy", b"OtherPolicy"))
    text("has a file name in place of a key", good.replace(platform.public.encode(), b"zqx-key.pem"))
    bomb = b"a0: &a0 [zqx, zqx, zqx, zqx, zqx, zqx, zqx, zqx, zqx]\n" + b"".join(
        b"a%d: &a%d [%s]\n" % (i, i, b", ".join([b"*a%d" % (i - 1)] * 9)) for i in range(1, 10))
    text("expands to thousands of millions of values (it also breaks the schema, R-SINGLE-CAUSE)", good + bomb)
    kit.accept("TH-041", "a policy written as JSON, which is YAML too", policy=json.dumps(kit.policy(kit.handover())).encode())
    many = [f"{CANARY}-{i}" for i in range(999)] + [f"{CANARY}-development"]
    kit.accept("TH-041", "a policy with 1000 deployments (control)", policy=forge.policy(many, [platform.entry()]))

    def entries(label, signers, requirement="TH-042", **more):
        kit.refuse(requirement, f"the policy has {label}", INVALID, policy=forge.policy([f"{CANARY}-development"], signers, **more))
    entries("a signer name twice", [platform.entry(), {**second.entry(), "name": platform.name}])
    entries("a public key twice", [platform.entry(), {**platform.entry(), "name": "zqx-again"}])
    entries("a threshold above the number of signers", [platform.entry()], threshold=2)
    moment = forge.utcnow()
    for label, before, after in (("notBefore equal to notAfter", 0, 0), ("notBefore after notAfter", 1, -1)):
        entries(label, [platform.entry(), second.entry(notBefore=forge.stamp(moment + timedelta(days=before)), notAfter=forge.stamp(moment + timedelta(days=after)))])
    entries("a time that does not exist (R-POLICY-TIME)", [platform.entry(), second.entry(notAfter="2099-02-30T00:00:00Z")])
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    foreign = base64.b64encode(X25519PrivateKey.generate().public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).decode()
    entries("a public key of X25519", [platform.entry(), {"name": "zqx-x25519", "publicKey": foreign}])
    kit.accept("TH-042", "a policy with two signers and a period (control)",
               policy=forge.policy([f"{CANARY}-development"], [platform.entry(), second.entry(notBefore=forge.stamp(moment - timedelta(days=1)), notAfter=forge.stamp(moment))]))

    def mode(value):
        return lambda directory, policy: os.chmod(policy, value)
    for value in (0o664, 0o646, 0o620, 0o602):
        kit.refuse("TH-040", f"the policy has the mode {value:04o}", INVALID, after=mode(value))
    for value in (0o600, 0o444):
        kit.accept("TH-040", f"the policy has the mode {value:04o} (control)", after=mode(value))

    def moved(directory, policy, inside=False, change=None):
        real = (directory if inside else policy.parent) / "real.yaml"
        shutil.move(policy, real)
        if change:
            os.chmod(real, change)
        policy.symlink_to(real)
    kit.accept("TH-040", "the policy is a link to a regular file", after=moved)
    kit.refuse("TH-040", "the policy is a link to a file that others can write", INVALID, after=lambda d, p: moved(d, p, change=0o666))
    kit.refuse("TH-040", "the policy is a link into the handover directory (R-SINGLE-CAUSE)", INVALID, after=lambda d, p: moved(d, p, inside=True))

    def pipe(directory, policy):
        policy.unlink()
        os.mkfifo(policy, 0o600)
        if box.as_root:
            os.chown(policy, box.uid, box.gid)

    def folder(directory, policy):
        policy.unlink()
        policy.mkdir()
        box.own(policy)
    kit.refuse("TH-040", "the policy is a pipe that nobody writes", INVALID, after=pipe)
    kit.refuse("TH-040", "the policy is a folder", INVALID, after=folder)
    pad = lambda size: good + b"#" * (size - len(good) - 1) + b"\n"  # noqa: E731
    kit.refuse("TH-040", "the policy has 1 MiB and one byte", INVALID, policy=pad(MIB + 1))
    kit.accept("TH-040", "the policy has exactly 1 MiB (control)", policy=pad(MIB))
    h = kit.handover()
    directory, policy = kit.place(h, kit.policy(h))
    shutil.copyfile(policy, directory / "policy.yaml")
    box.own(directory)
    for label, where, codes in (("the policy lies inside the handover directory (R-SINGLE-CAUSE)", directory / "policy.yaml", (INVALID,)),
                                ("a policy that does not exist (R-ABSENT)", policy.parent / "absent.yaml", (INVALID, "invalid_input"))):
        answer = box.verify(directory, where)
        kit.rec.check("TH-003 TH-006 TH-040", f"refused: {label}", judge.refused(answer, kit.contract, codes, forbidden=[CANARY]), answer)

    owner = "the policy belongs to a user who is neither the current one nor root"
    if box.as_root:
        kit.refuse("TH-040", owner, INVALID, after=lambda d, p: (os.chown(p, box.uid + 1, box.gid), os.chmod(p, 0o644)))
        kit.accept("TH-040", "the policy belongs to root (control)", after=lambda d, p: (os.chown(p, 0, 0), os.chmod(p, 0o644)))
    else:
        for label in (owner, "the policy belongs to root (control)"):
            kit.rec.skip("TH-040", label, "only root can give a file another owner; start the runner as root (the product still runs as --user)")


# ---------------------------------------------------------------- J-TH-04

def j_th_04(box: Box, rec: Recorder, contract: Contract) -> None:
    kit = Kit(box, rec, contract)
    good = kit.handover()
    stranger = kit.handover(Signer(f"{CANARY}-stranger"))
    bare = kit.handover()
    bare.envelope = lambda payload: None
    allow = {**kit.policy(good), "unsigned": "allow"}
    reason = box.strace_reason()
    for label, h, pol, trust in (("an accepted handover", good, kit.policy(good), "signed"), ("an unsigned handover", bare, allow, "unsigned"),
                                 ("a refused handover", stranger, kit.policy(good), None)):
        directory, policy = kit.place(h, pol)
        places = (directory, policy.parent, box.project, box.home / ".ssh", box.home / ".kube", box.home / ".docker")
        before = snapshot(*places)
        answer = box.verify(directory, policy)
        after = snapshot(*places)
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        if trust:
            problems = judge.accepted(answer, contract, trust, {kit.signer.name} if trust == "signed" else set(), directory, forge.input_digest(directory, policy), box.project)
        else:
            problems = judge.refused(answer, contract, (UNTRUSTED,), forge.input_digest(directory, policy), [CANARY])
        rec.check("TH-060", f"{label}: the handover, the policy and the project are unchanged", problems + [f"changed: {c}" for c in changed], answer)

        if not shutil.which("sha256sum"):
            rec.skip("TH-007", f"{label}: sha256sum gives inputDigest", "sha256sum is not installed")
        else:
            work = box.folder("sha256sum")
            shutil.copytree(directory, work, dirs_exist_ok=True)
            shutil.copyfile(policy, work / "policy")
            names = [n for n in contract.interfaces["inputDigest"] if (work / n).exists()]
            lines = subprocess.run(["sha256sum", *names], cwd=work, capture_output=True, check=True).stdout
            total = subprocess.run(["sha256sum"], input=lines, capture_output=True, check=True).stdout.split()[0].decode()
            try:
                got = json.loads(answer.stdout).get("inputDigest")
            except ValueError:
                got = None
            rec.check("TH-007", f"{label}: sha256sum gives inputDigest", [] if got == f"sha256:{total}" else [f"inputDigest is {got}, sha256sum gives sha256:{total}"], answer)

        labels = {"started": ("TH-060", "starts no process"), "connected": ("TH-060", "opens no connection"), "changed": ("TH-060", "changes no file, seen from the system calls"),
                  "credentials": ("TH-060", "opens no credential file of the home folder"), "once": ("TH-061", "reads each file of the handover and the policy exactly once")}
        if reason:
            for requirement, text in labels.values():
                rec.skip(requirement, f"{label}: {text}", reason)
            continue
        answer, seen = box.traced("target", "verify", directory, "--target-policy", policy, "--format", "json")
        right = answer.exit == (0 if trust else 3)
        base = [] if right and seen["calls"] else [f"the traced command gave exit {answer.exit} and {seen['calls']} calls"]
        private = [p for p in seen["opened"] if p.startswith(tuple(str(box.home / d) for d in (".ssh", ".kube", ".docker")))]
        wrong = []
        for path in [*sorted(directory.iterdir()), policy]:
            size, read = path.stat().st_size, seen["read"].get(str(path), 0)
            if str(path) in seen["mapped"] or read != size:
                wrong.append(f"{path.name}: {read} bytes read, the file has {size}" + (", and it is mapped" if str(path) in seen["mapped"] else ""))
        found = {"started": seen["processes"], "connected": seen["connections"], "changed": seen["changes"], "credentials": private, "once": wrong}
        for key, (requirement, text) in labels.items():
            rec.check(requirement, f"{label}: {text}", base + found[key][:10], answer)


# ---------------------------------------------------------------- J-TH-05

def j_th_05(box: Box, rec: Recorder, contract: Contract) -> None:
    """Only what needs no container engine; READINGS.md names what is left out."""
    if shutil.which("ainfra", path=box.environment()["PATH"]):
        rec.note("ainfra is installed on this machine; the checks do not prove that its absence is harmless")
    commands = {"inspect": ("inspect_workspace", {0}), "doctor": ("check_workspace", {0, 2, 3, 4, 5, 6})}

    def ask(name, project):
        answer = box.run(name, "--project", project, "--format", "json", cwd=project)
        try:
            doc = json.loads(answer.stdout)
        except ValueError:
            return answer, {}
        return answer, doc

    def stable(value):
        if isinstance(value, dict):
            return {k: stable(v) for k, v in value.items() if k not in ("requestId", "observedAt", "startedAt", "finishedAt", "durationMillis", "inputDigest")}
        return [stable(v) for v in value] if isinstance(value, list) else value
    answers = {}
    for name, (operation, exits) in commands.items():
        answer, doc = ask(name, box.project)
        answers[name] = stable(doc), answer.exit
        problems = [] if doc.get("operation") == operation and doc.get("outcome") == "succeeded" and answer.exit in exits else [
            f"exit {answer.exit}, operation {doc.get('operation')!r}, outcome {doc.get('outcome')!r}"]
        problems += [f"the answer names {w}" for w in ("handover_", "target-policy", "ainfra") if w in answer.text]
        rec.check("TH-009", f"`aibox {name}` works without a handover, a policy and ainfra, and asks for none", problems, answer)
    kit = Kit(box, rec, contract)
    h = kit.handover()
    directory, policy = kit.place(h, kit.policy(h))
    box.verify(directory, policy)
    kit.accept("TH-009", "a handover on the same machine (control)")
    for name in commands:
        answer, doc = ask(name, box.project)
        rec.check("TH-009", f"`aibox {name}` gives the same answer after a handover was verified",
                  [] if doc and (stable(doc), answer.exit) == answers[name] else ["the answer changed"], answer)
    answer = box.run("status", "--policy", box.root / "no-operator-policy.json", "--format", "json")
    try:
        code = (json.loads(answer.stdout).get("error") or {}).get("code", "")
    except ValueError:
        code = None
    rec.check("TH-009", "`aibox status` without an engine fails for its own reason and asks for no handover",
              [] if code and not code.startswith("handover_") and answer.exit not in (0, None) and "target-policy" not in answer.text else [f"exit {answer.exit}, code {code!r}"], answer)
    rec.note("Not run here: the lifecycle with an engine and an engine that only the operator policy names. See READINGS.md, J-TH-05.")


JOURNEYS = {"J-TH-01": j_th_01, "J-TH-02": j_th_02, "J-TH-03": j_th_03, "J-TH-04": j_th_04, "J-TH-05": j_th_05}
