"""The runner of one parity case (fixtures/parity/cases.json) through the CLI and through MCP.

Pure pieces (placeholder mapping, the verdict functions) are separate from the process pieces so that
unit tests can feed them stub outputs of wrong behaviour.
"""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field

from . import contract as C
from . import parity as P
from . import schema as OS
from .rpc import RPCError, Session, error_code, error_data_code, tool_envelope

import v108.schema as LS
from v108.sandbox import Outcome
from v108.scenarios import project_for, seed_start_record

STALE = "sha256:" + "f" * 64
TW_PROJECT = "examples/customized"
TW_MUTATING = {"refresh_workspace"}      # a local operation that writes (J-OI-37); the records are the local store's
MUTATING = {"build_environment", "start_environment", "stop_environment", "remove_environment", "rebuild_environment"}
# refusals decided before any probe: no child call at all (OI-042, OI-013)
NO_CALL_CODES = {"not_authorized", "invalid_input", "approval_expired", "unknown_operation", "source_unavailable"}
# schemaInForce of inspect_workspace: "credential-transfer@v2 (harness-state@v2 once V1-10 is implemented)"
CT_SCHEMA = C.REPO / "docs" / "specs" / "harness-state" / "v2" / "schemas" / "operation-result.schema.json"


def cases_by_id() -> dict[str, dict]:
    return {c["id"].split("-")[0]: c for c in C.parity_cases()}


def case(pid: str) -> dict:
    return cases_by_id()[pid]


def scenario_of(c: dict) -> str:
    return c["scenario"]


def project_of(c: dict) -> str:
    sid = c["scenario"]
    if sid == "none" or sid.startswith("oi:logs-fixture"):
        return "examples/minimal"
    kind, _, name = sid.partition(":")
    if kind == "tw":
        return TW_PROJECT          # the common setup of terminal-workspace@v2: a copy of examples/customized
    if kind == "oi":
        base = C.oi_scenario("oi-" + name)["base"].partition(":")[2]
        return project_for(base)
    return project_for(name)


def mapping(sb, c: dict, rid: str, digest: str | None, prior: str | None) -> dict:
    return {"<ROOT>": sb.root, "<POLICY>": sb.policy_path, "<EXPIRED_POLICY>": sb.policy_path,
            "<MISSING_POLICY>": sb.missing_policy, "<MISSING>": sb.missing_path, "<C1>": C.C1,
            "<SWAPPED>": C.SWAPPED, "<DIGEST>": digest or C.ZERO_DIGEST, "<STALE>": STALE,
            "<PRIOR_ID>": prior or "no-prior", "<ID>": rid}


def request_id(c: dict, pid: str, who: str) -> str:
    return "CURRENT" if c["scenario"] == "oi:logs-fixture" else f"{pid}-{who}"


def normalized_for_fixture(sb, env: dict, fixture: dict) -> dict:
    """Replace the root, digests and observedAt (lifecycle results.normalization) and the two members the
    parity rule ignores (request ID, initiator); nothing else."""
    d = sb.normalize(env)
    d["requestId"] = fixture.get("requestId")
    if isinstance(d.get("actors"), dict) and isinstance(fixture.get("actors"), dict):
        d["actors"]["initiator"] = fixture["actors"].get("initiator")
    return d


def schema_errors(env: dict | None) -> list[str]:
    """The result schema in force for the operation (operation.schemaInForce)."""
    if not isinstance(env, dict):
        return ["no envelope"]
    op = env.get("operation")
    try:
        if op in ("read_logs", "invalid_request"):
            return OS.errors("operation-result", env)
        if op == "refresh_workspace" or (op == "inspect_operation" and (env.get("target") or {}).get("scope") == "local"):
            return OS.tw_errors("local-operation-result", env)      # TW: local-operation-result.schema.json (J-OI-37)
        if op == "inspect_workspace":
            return OS.errors_against(C.load(CT_SCHEMA), env)
        return LS.validate("operation-result", env)
    except Exception as exc:  # noqa: BLE001 - an unsupported schema keyword is a failure of the check, not silence
        return [f"validator: {exc}"]


def no_call_expected(c: dict) -> bool:
    return c["context"] == "local" or c["expect"].get("errorCode") in NO_CALL_CODES


@dataclass
class Side:
    rid: str
    env: dict | None = None
    exit: int | None = None
    result: dict | None = None          # MCP tool result
    reply: dict | None = None           # MCP raw reply
    calls: list = field(default_factory=list)
    records: dict = field(default_factory=dict)
    unexpected: list = field(default_factory=list)
    stdout_bad: list = field(default_factory=list)
    locks: list = field(default_factory=list)


def is_mutating(call: dict) -> bool:
    a = call["argv"][1:]
    if call["role"] == "docker":
        return a[:1] in (["stop"], ["rm"]) or a[:2] == ["volume", "rm"]
    return a[:1] in (["build"], ["up"], ["exec"])


def view_calls(sb) -> list[dict]:
    """calls.log as the comparison view: normalized argv, cwd, environment variable names, in order."""
    out = []
    for c in sb.calls():
        out.append({"argv": sb.norm_argv(c), "cwd": c["cwd"].replace(sb.root, "<ROOT>"), "env": c["env"],
                    "role": c["role"], "mut": is_mutating(c)})
    return out


def calls_key(calls: list[dict]) -> list:
    return [(c["argv"], c["cwd"], c["env"]) for c in calls]


# -- verdicts (pure) -----------------------------------------------------------------
def verdict_cli(c: dict, s: Side) -> list[tuple[bool, str, object]]:
    ex = c["expect"]
    out = [(s.exit == ex["exit"], "CLI exit code", {"actual": s.exit, "expected": ex["exit"]})]
    out.append((s.env is not None, "CLI stdout is exactly one envelope", None))
    if s.env is not None:
        if "protocolError" in c["mcp"] if c.get("mcp") else False:
            out.append((s.env.get("operation") == "invalid_request", "CLI result is an invalid_request result", s.env.get("operation")))
        out.append((s.env.get("outcome") == ex["outcome"], "CLI outcome", {"actual": s.env.get("outcome"), "expected": ex["outcome"]}))
        out.append(((s.env.get("error") or {}).get("code") == ex.get("errorCode"), "CLI error code",
                    {"actual": (s.env.get("error") or {}).get("code"), "expected": ex.get("errorCode")}))
    return out


def verdict_mcp(c: dict, s: Side) -> list[tuple[bool, str, object]]:
    ex, m = c["expect"], c["mcp"]
    if "protocolError" in m:
        pe = m["protocolError"]
        return [(error_code(s.reply) == pe["code"], "MCP protocol error code", {"actual": error_code(s.reply), "expected": pe["code"]}),
                (error_data_code(s.reply) == pe["dataCode"], "MCP error.data.code", {"actual": error_data_code(s.reply), "expected": pe["dataCode"]})]
    r = s.result
    out = [(isinstance(r, dict), "MCP tools/call result (not a protocol error)", s.reply)]
    if not isinstance(r, dict):
        return out
    env = s.env
    out.append((env is not None, "MCP structuredContent is an envelope", None))
    out.append((r.get("isError", False) is ex["isError"], "MCP isError", {"actual": r.get("isError", False), "expected": ex["isError"]}))
    out.append((not P.is_error_errors(r, ex["exit"]), "isError equals (CLI exit code != 0) (OI-015)", P.is_error_errors(r, ex["exit"])))
    out.append((not P.content_block_errors(r), "structuredContent equals the JSON text of content[0] (OI-015)", P.content_block_errors(r)))
    if env is not None:
        out.append((env.get("outcome") == ex["outcome"], "MCP outcome", {"actual": env.get("outcome"), "expected": ex["outcome"]}))
        out.append(((env.get("error") or {}).get("code") == ex.get("errorCode"), "MCP error code",
                    {"actual": (env.get("error") or {}).get("code"), "expected": ex.get("errorCode")}))
        out.append(((env.get("actors") or {}).get("initiator") == "mcp", "MCP actors.initiator is mcp", env.get("actors")))
    return out


def verdict_pair(c: dict, cli: Side, mcp: Side) -> list[tuple[bool, str, object]]:
    """Parity: the compared members, the child calls, the records."""
    out = []
    if "protocolError" not in (c.get("mcp") or {}):
        diff = P.compare_envelopes(cli.env, mcp.env, cli.rid, mcp.rid, c.get("compareMessage", True))
        out.append((not diff, "results equal in every member of parity.compare (OI-011, equalRaw)", diff[:6]))
    ec, em = calls_key(cli.calls), calls_key(mcp.calls)
    out.append((ec == em, "child argument vectors, working directories and variable names are equal and in order (OI-012)", {"cli": ec[:4], "mcp": em[:4]}))
    if c["expect"].get("recordEqual"):
        diff = P.record_errors(cli.records.get(cli.rid), mcp.records.get(mcp.rid), cli.rid, mcp.rid, local=str(c.get("scenario", "")).startswith("tw:"))
        out.append((not diff, "operation records equal except the members of parity.record (OI-012)", diff[:6]))
    return out


def verdict_effects(c: dict, side: Side, who: str, runtime_ok: bool = True) -> list[tuple[bool, str, object]]:
    ex = c["expect"]
    out = [(not side.unexpected, f"{who}: unexpected.log is empty", side.unexpected[:3])]
    mutating_calls = [x for x in side.calls if x.get("mut")]
    if ex["effects"] == "none":
        out.append((not mutating_calls, f"{who}: no effect (no mutating child call)", mutating_calls[:3]))
        # D7: a lifecycle operation follows environment-lifecycle@v2 authorization.order, where the read-only probes
        # (version, inspect, info) run before the authorization refusal; only a mutating call and a record are forbidden.
        if no_call_expected(c) and c["operation"] not in MUTATING:
            out.append((not side.calls, f"{who}: no child call at all before the probe (OI-042)", [x["argv"] for x in side.calls][:3]))
    if ex.get("errorCode") == "not_authorized" or ex.get("errorCode") == "approval_expired":
        out.append((not side.records, f"{who}: no operation record for a refusal by authorization", list(side.records)[:3]))
    return out


# -- processes -----------------------------------------------------------------------
def build_sandbox(ctx, c: dict, pid: str):
    """The sandbox of a case: project, scenario, policy kind, digest, grants. Returns (sandbox, digest)."""
    sid = c["scenario"]
    sb = ctx.sandbox(pid, project=project_of(c), scenario=None if sid == "none" else sid)
    pol = c["policy"]
    digest = None
    sb.use_policy("logs" if pol == "logs" else "valid")
    if sid.startswith("tw:"):
        sb.reset_calls()
        return sb, tw_digest(sb) if "<DIGEST>" in json.dumps(c) else None
    needs_digest = c["context"] == "operator" and sid != "none" and not sid.startswith("oi:logs-fixture") and \
        (pol == "grants" or "<DIGEST>" in json.dumps(c) or "<STALE>" in json.dumps(c) or c["operation"] in MUTATING)
    if needs_digest:
        digest = sb.digest()
    if pol == "grants":
        args = (c.get("mcp") or {}).get("arguments", {})
        g = {"id": "g-" + c["operation"], "operation": c["operation"], "inputDigest": digest}
        if "resourceId" in args:
            g["resourceId"] = args["resourceId"].replace("<C1>", C.C1).replace("<SWAPPED>", C.SWAPPED)
        if c["id"].startswith("p20"):
            g["expiresAt"] = "2020-01-01T00:00:00Z"
        sb.write_policy(sb.grants_doc(g))
    return sb, digest


def tw_digest(sb) -> str:
    """The inputDigest that inspect_workspace returns for the definition (TW-191): read through the CLI, which changes nothing."""
    o = Outcome(sb, sb.run(["inspect", "--context", "local", "--project", sb.root, "--format", "json", "--request-id", sb.rid("dg")]))
    return (o.env or {}).get("inputDigest") or C.ZERO_DIGEST


def prepare(sb, c: dict, digest: str | None) -> None:
    """Pre-state that a scenario says (a record exists), as v1-08 scenarios.before_step does."""
    if c["scenario"].endswith("s04-up-running-no-change") and c["operation"] == "start_environment":
        seed_start_record(sb, digest or C.ZERO_DIGEST)


def snapshot(sb, side: Side) -> None:
    side.calls = view_calls(sb)
    side.unexpected = sb.unexpected()
    side.records = sb.records()
    side.locks = sb.lock_entries()


def cli_argv(sb, c: dict, m: dict) -> list[str]:
    argv = P.fill(copy.deepcopy(c["cli"]["argv"]), m)
    if "--log-format" not in argv:
        argv += ["--log-format", "jsonl"]
    if sb.log_flags and "--log-file" not in argv:
        argv += sb.log_flags
    return argv


def run_cli(sb, c: dict, m: dict, rid: str) -> Side:
    sb.reset_calls()
    res = sb.run(cli_argv(sb, c, m))
    o = Outcome(sb, res)
    side = Side(rid, env=o.env, exit=o.exit)
    snapshot(sb, side)
    return side


def mcp_context(c: dict) -> str:
    return c["context"]


# The two cases whose MCP side is a protocol error carry no tool or arguments in the fixture (READINGS P-1): the
# MCP input is the CLI input of the case written as the tool's arguments.
PROTOCOL_ERROR_CALLS = {
    "p38": ("read_logs", {"requestId": "<ID>", "projectRoot": "<ROOT>", "source": "session", "tailLines": 5}),
    "p05": ("read_logs", {"requestId": "<ID>", "projectRoot": "<ROOT>", "source": "runtime", "tailLines": 5}),
    "p32": ("read_logs", {"requestId": "<ID>", "projectRoot": "<ROOT>", "source": "runtime", "tailLines": 5,
                          "runtimeContext": "fake"}),
}


def mcp_call_of(c: dict) -> tuple[str, dict]:
    m = c["mcp"]
    if "tool" in m:
        return m["tool"], m.get("arguments", {})
    return PROTOCOL_ERROR_CALLS[c["id"].split("-")[0]]


def run_mcp(ctx, sb, c: dict, m: dict, rid: str, expect_exit: int | None = None) -> Side:
    sb.reset_calls()
    pol = None
    if c["context"] == "operator":
        pol = sb.missing_policy if c["policy"] == "none" else True
    s = ctx.track(sb.session(c["context"], policy=pol if c["context"] == "operator" else False))
    side = Side(rid)
    try:
        init = s.initialize()
        if "result" not in init:
            side.reply = init
        else:
            tool, raw = mcp_call_of(c)
            side.reply = s.call_tool(tool, P.fill(copy.deepcopy(raw), m), timeout=60)
            side.result = side.reply.get("result") if isinstance(side.reply.get("result"), dict) else None
            side.env, _t, _e = tool_envelope(side.reply)
        side.stdout_bad = s.stdout_violations()
    except RPCError as exc:
        side.reply = {"_harness": str(exc), "stderr": s.stderr.decode("utf-8", "replace")[-300:]}
    finally:
        s.close(30)
    snapshot(sb, side)
    return side


def run_pair(ctx, c: dict, label: str, prior_builder=None) -> tuple[Side | None, Side | None, object]:
    """One case: both transports on equal fakes, state reset between mutating runs."""
    pid = c["id"].split("-")[0]
    sb, digest = build_sandbox(ctx, c, pid)
    prior = None
    if c["operation"] == "inspect_operation" and "<PRIOR_ID>" in json.dumps(c) and c["scenario"].startswith("tw:"):
        # tw:refresh-workspace: the step `first` saves the record that <PRIOR_ID> names (scenario `records`)
        prior = f"{pid}-prior"
        d0 = tw_digest(sb)
        o = Outcome(sb, sb.run(["refresh", "--scope", "tmux", "--project", sb.root, "--format", "json", "--request-id", prior,
                                "--expected-input-digest", d0]))
        ctx.check(o.outcome == "succeeded", f"{pid}: the prior refresh {prior} is recorded in the local store", o.brief())
    elif c["operation"] == "inspect_operation" and "<PRIOR_ID>" in json.dumps(c):
        prior = f"{pid}-prior"
        o = sb.op("build", "--expected-input-digest", digest or sb.digest(), rid=prior)
        ctx.check(o.outcome == "succeeded", f"{pid}: the prior operation {prior} is recorded by the CLI", o.brief())
    sides = {}
    for who in ("cli", "mcp"):
        if who not in c:
            continue
        rid = request_id(c, pid, who)
        m = mapping(sb, c, rid, digest, prior)
        prepare(sb, c, digest)
        sides[who] = run_cli(sb, c, m, rid) if who == "cli" else run_mcp(ctx, sb, c, m, rid)
        swaps = bool(((getattr(sb, "sc", None) or {}).get("docker") or {}).get("swaps"))
        if who == "cli" and "mcp" in c and (c["operation"] in MUTATING or c["operation"] in TW_MUTATING or swaps):     # D8: a swap fires once, per side
            sb.reset_calls()
            sb.reset_state()      # fake state, record and lock directories back to the scenario start (parity.equalRaw)
    return sides.get("cli"), sides.get("mcp"), sb


def check_all(ctx, c: dict, cli: Side | None, mcp: Side | None, sb) -> None:
    pid = c["id"].split("-")[0]

    def rec(items):
        for ok, label, detail in items:
            ctx.check(ok, f"{pid}: {label}", detail)
    if cli:
        rec(verdict_cli(c, cli))
        rec(verdict_effects(c, cli, "cli"))
        if cli.env is not None:
            errs = schema_errors(cli.env)
            ctx.check(not errs, f"{pid}: CLI envelope is valid against its result schema", errs[:3])
    if mcp:
        rec(verdict_mcp(c, mcp))
        rec(verdict_effects(c, mcp, "mcp"))
        ctx.check(not mcp.stdout_bad, f"{pid}: MCP standard output holds only protocol messages", mcp.stdout_bad[:2])
        if mcp.env is not None:
            errs = schema_errors(mcp.env)
            ctx.check(not errs, f"{pid}: MCP envelope is valid against its result schema", errs[:3])
    if cli and mcp:
        rec(verdict_pair(c, cli, mcp))
    if "result" in c["expect"]:
        fx = C.load(C.SPEC / c["expect"]["result"])
        for who, side in (("cli", cli), ("mcp", mcp)):
            if side is None or side.env is None:
                continue
            if who == "mcp" and "protocolError" in c["mcp"]:
                continue
            got = normalized_for_fixture(sb, side.env, fx)
            ctx.check(got == fx, f"{pid}: {who} result equals {os.path.basename(c['expect']['result'])} after normalization",
                      {"got": got, "want": fx})
