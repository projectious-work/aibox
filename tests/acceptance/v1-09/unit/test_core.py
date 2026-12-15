"""Unit tests of the suite's own machinery: the JSON-RPC client, the transcript matcher and replay, the parity
rule, the journey registration and the vacuity scan. Run:

    python3 -I -m unittest discover -s tests/acceptance/v1-09/unit -t tests/acceptance/v1-09

They need no aibox executable. Replay and client tests drive stub_server.py with one defect per mode and require
that the matching check reports it; the unmutated stub must pass."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SUITE))

import v109  # noqa: E402,F401
from v109 import contract as C, parity as P, schema as S  # noqa: E402
from v109.rpc import Session  # noqa: E402
from v109.transcript import Replay, match, oversize_line, dotted_present, substitute  # noqa: E402

STUB = str(Path(__file__).resolve().parent / "stub_server.py")


def stub(mode: str = "good") -> Session:
    env = {"PATH": "/usr/bin:/bin", "STUB_MODE": mode}
    return Session([sys.executable, "-I", STUB], env, "/")


def replay(tid: str, mode: str = "good", ph=None):
    s = stub(mode)
    try:
        rp = Replay(s, C.transcript(tid), ph, timeout=3)
        rp.run()
        return rp.checks, s
    finally:
        s.close(5)


def failures(checks):
    return [c for c in checks if not c[0]]


class MatcherTests(unittest.TestCase):
    def test_subset_and_equal_length_arrays(self):
        self.assertEqual(match({"a": [1, {"b": 2}]}, {"a": [1, {"b": 2, "c": 3}]}), [])
        self.assertTrue(match({"a": [1]}, {"a": [1, 2]}))
        self.assertTrue(match({"a": [1, 2]}, {"a": [1]}))

    def test_any_matches_everything_but_a_missing_member(self):
        self.assertEqual(match({"a": "$ANY"}, {"a": [1, 2]}), [])
        self.assertTrue(match({"a": "$ANY"}, {}))

    def test_scalars_booleans_and_numbers_are_not_mixed(self):
        self.assertTrue(match(True, 1))
        self.assertTrue(match(1, True))
        self.assertTrue(match(0, False))
        self.assertEqual(match(None, None), [])
        self.assertTrue(match("a", "b"))

    def test_object_expected_array_found(self):
        self.assertTrue(match({"a": 1}, [1]))

    def test_dotted_members(self):
        self.assertTrue(dotted_present({"capabilities": {"tools": {"listChanged": True}}}, "capabilities.tools.listChanged"))
        self.assertFalse(dotted_present({"capabilities": {"tools": {}}}, "capabilities.tools.listChanged"))

    def test_placeholders_are_substituted_only_as_whole_values(self):
        self.assertEqual(substitute({"x": "$A", "y": "$ANY", "z": "a$A"}, {"$A": lambda: {"k": 1}}), {"x": {"k": 1}, "y": "$ANY", "z": "a$A"})
        with self.assertRaises(KeyError):
            substitute({"x": "$NOPE"}, {})

    def test_oversize_lines_are_one_byte_over_the_bound(self):
        for last in (False, True):
            line = oversize_line(2, id_last=last)
            self.assertEqual(len(line), 1048577)
            doc = json.loads(line)
            self.assertEqual(doc["id"], 2)
            self.assertEqual(line.find(b'"id"') > line.find(b"xxxx"), last)


class ReplayTests(unittest.TestCase):
    def test_a_good_server_passes_initialize_and_unknown_method_transcripts(self):
        for tid in ("t01", "t02", "t03", "t04", "t05", "t06", "t09", "t35"):
            checks, _ = replay(next(p.stem for p in (C.FIX / "protocol").glob(f"{tid}-*.json")).split("-")[0])
            self.assertEqual(failures(checks), [], tid)

    def test_capability_member_that_must_be_absent_is_detected(self):
        checks, _ = replay("t07", "caps_logging")
        bad = failures(checks)
        self.assertTrue(bad)
        self.assertTrue(any("expectAbsent" in c[1] or "expect" in c[1] for c in bad))

    def test_prompts_list_answered_empty_is_detected(self):
        checks, _ = replay("t35", "prompts_empty")
        self.assertTrue(failures(checks))

    def test_wrong_protocol_error_code_is_detected(self):
        checks, _ = replay("t12", "wrong_code")
        self.assertTrue(failures(checks))

    def test_good_server_answers_the_resource_error_shape(self):
        checks, _ = replay("t12")
        self.assertEqual(failures(checks), [])

    def test_a_server_request_fails_every_transcript(self):
        checks, _ = replay("t01", "server_request")
        self.assertTrue(any("sent no request" in c[1] and not c[0] for c in checks))

    def test_oversize_line_gets_a_null_id_reply_and_the_session_continues(self):
        checks, s = replay("t24")
        self.assertEqual(failures(checks), [])
        self.assertEqual(s.max_outbound_bytes() < 1000, True)

    def test_expect_none_fails_when_a_message_arrives(self):
        doc = {"id": "t99-x", "journeys": ["J-OI-16"], "description": "d", "context": "knowledge", "steps": [
            {"send": {"jsonrpc": "2.0", "id": 1, "method": "ping"}}, {"expectNone": {"withinMillis": 300}}]}
        s = stub()
        try:
            rp = Replay(s, doc, timeout=3)
            rp.run()
            self.assertTrue(failures(rp.checks))
        finally:
            s.close(5)

    def test_expect_no_reply_fails_when_a_reply_arrived(self):
        doc = {"id": "t99-y", "journeys": ["J-OI-16"], "description": "d", "context": "knowledge", "steps": [
            {"send": {"jsonrpc": "2.0", "id": 5, "method": "ping"}}, {"expectNoReply": {"id": 5}}]}
        s = stub()
        try:
            rp = Replay(s, doc, timeout=3)
            rp.run()
            self.assertTrue(failures(rp.checks))
        finally:
            s.close(5)

    def test_a_missing_reply_is_a_failed_check_not_an_exception(self):
        doc = {"id": "t99-z", "journeys": ["J-OI-16"], "description": "d", "context": "knowledge", "steps": [
            {"send": {"jsonrpc": "2.0", "method": "notifications/initialized"}}, {"expect": {"id": 42}}]}
        s = stub()
        try:
            rp = Replay(s, doc, timeout=1)
            rp.run()
            self.assertEqual(len(failures(rp.checks)), 1)
        finally:
            s.close(5)

    def test_every_fixture_transcript_is_executable_by_the_replay(self):
        kinds = set()
        for doc in C.transcripts():
            for st in doc["steps"]:
                kinds.add(next(iter(st)))
        self.assertEqual(kinds, {"send", "sendRaw", "expect", "expectNone", "expectAbsent", "expectNoReply"})
        for doc in C.transcripts():
            self.assertEqual(S.errors("protocol-transcript", doc), [], doc["id"])


class SessionTests(unittest.TestCase):
    def test_raw_bytes_are_kept_and_a_banner_is_a_violation(self):
        s = stub("banner")
        try:
            s.initialize()
            self.assertTrue(s.stdout_violations())
        finally:
            s.close(5)

    def test_clean_stdout_has_no_violation_and_ids_start_above_transcript_ids(self):
        s = stub()
        try:
            s.initialize()
            m = s.request("ping")
            self.assertEqual(m["result"], {})
            self.assertGreaterEqual(m["id"], 1000)
            self.assertEqual(s.stdout_violations(), [])
            self.assertTrue(all(x.endswith(b"\n") for x in s.raw_lines))
        finally:
            s.close(5)

    def test_close_returns_exit_code_and_kills_a_hung_process(self):
        s = Session([sys.executable, "-I", "-c", "import time; time.sleep(60)"], {"PATH": "/usr/bin:/bin"}, "/")
        self.assertIsNone(s.close(1))
        self.assertIsNotNone(s.proc.poll())


class ParityTests(unittest.TestCase):
    ENV = {"schemaVersion": "aibox.operation-result/v1", "operation": "read_logs", "requestId": "A", "actors": {"initiator": "cli", "executor": "aibox"},
           "outcome": "succeeded", "changedResources": [], "warnings": [], "evidence": ["operation-record:A"],
           "target": {"scope": "local", "workspaceRoot": "/r"}, "inputDigest": "sha256:" + "1" * 64,
           "data": {"source": "aibox", "entries": [], "returned": 0, "observedAt": "2026-01-01T00:00:00Z"}}

    def other(self, **edit):
        e = copy.deepcopy(self.ENV)
        e["requestId"], e["actors"]["initiator"], e["evidence"] = "B", "mcp", ["operation-record:B"]
        e["data"]["observedAt"] = "2027-02-02T00:00:00Z"
        for k, v in edit.items():
            e[k] = v
        return e

    def test_only_the_ignored_members_may_differ(self):
        self.assertEqual(P.compare_envelopes(self.ENV, self.other(), "A", "B"), [])

    def test_each_compared_member_is_detected(self):
        for edit in ({"outcome": "failed"}, {"inputDigest": "sha256:" + "2" * 64}, {"warnings": ["w"]}, {"changedResources": ["x"]},
                     {"target": {"scope": "local", "workspaceRoot": "/other"}}, {"evidence": ["e"]}, {"completedEffects": []}):
            self.assertTrue(P.compare_envelopes(self.ENV, self.other(**edit), "A", "B"), edit)

    def test_data_members_other_than_observed_at_are_compared_raw(self):
        e = self.other()
        e["data"]["returned"] = 1
        self.assertTrue(P.compare_envelopes(self.ENV, e, "A", "B"))

    def test_error_message_is_compared_unless_the_case_says_not(self):
        a = copy.deepcopy(self.ENV)
        a.update(outcome="refused", error={"code": "not_authorized", "category": "denied", "message": "m1", "retryable": False, "nextAction": "request_authorization"})
        b = self.other(outcome="refused", error={**a["error"], "message": "m2"})
        self.assertTrue(P.compare_envelopes(a, b, "A", "B"))
        self.assertEqual(P.compare_envelopes(a, b, "A", "B", compare_message=False), [])
        b["error"]["code"] = "busy"
        self.assertTrue(P.compare_envelopes(a, b, "A", "B", compare_message=False))

    def test_a_missing_envelope_is_a_difference(self):
        self.assertTrue(P.compare_envelopes(None, self.ENV, "A", "B"))

    def test_is_error_and_content_blocks(self):
        env = self.ENV
        ok = {"isError": False, "structuredContent": env, "content": [{"type": "text", "text": json.dumps(env)}]}
        self.assertEqual(P.content_block_errors(ok), [])
        self.assertEqual(P.is_error_errors(ok, 0), [])
        self.assertTrue(P.is_error_errors(ok, 3))
        self.assertTrue(P.is_error_errors({**ok, "isError": True}, 0))
        bad = {**ok, "content": [{"type": "text", "text": json.dumps({**env, "outcome": "failed"})}]}
        self.assertTrue(P.content_block_errors(bad))
        self.assertTrue(P.content_block_errors({"isError": False, "content": []}))

    REC = {"operationId": "A", "grantId": "cli-A", "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:01Z", "state": "succeeded",
           "inputDigest": "sha256:" + "1" * 64, "result": {"requestId": "A", "actors": {"initiator": "cli"}, "evidence": ["operation-record:A"],
                                                           "data": {"observedAt": "t", "k": 1}}}

    def mcp_record(self, **edit):
        r = copy.deepcopy(self.REC)
        r.update(operationId="B", grantId="g-1", createdAt="2027-01-01T00:00:00Z", updatedAt="2027-01-01T00:00:02Z")
        r["result"].update(requestId="B", actors={"initiator": "mcp"}, evidence=["operation-record:B"])
        r["result"]["data"]["observedAt"] = "u"
        r.update(edit)
        return r

    def test_record_members_that_may_differ_do_not_matter(self):
        self.assertEqual(P.record_errors(self.REC, self.mcp_record(), "A", "B"), [])

    def test_record_members_that_may_not_differ_are_detected(self):
        self.assertTrue(P.record_errors(self.REC, self.mcp_record(state="failed"), "A", "B"))
        self.assertTrue(P.record_errors(self.REC, self.mcp_record(inputDigest="sha256:" + "3" * 64), "A", "B"))
        r = self.mcp_record()
        r["result"]["data"]["k"] = 2
        self.assertTrue(P.record_errors(self.REC, r, "A", "B"))

    def test_record_time_and_identifier_rules(self):
        self.assertTrue(P.record_errors(self.REC, self.mcp_record(createdAt="not a time"), "A", "B"))
        self.assertTrue(P.record_errors(self.REC, self.mcp_record(createdAt="2028-01-01T00:00:00Z"), "A", "B"))
        self.assertTrue(P.record_errors(self.REC, self.mcp_record(operationId="C"), "A", "B"))
        bad_cli = copy.deepcopy(self.REC)
        bad_cli["grantId"] = "g-9"
        self.assertTrue(P.record_errors(bad_cli, self.mcp_record(), "A", "B"))

    def test_fill_and_placeholder_discovery(self):
        case = C.parity_cases()[0]
        self.assertIn("<ROOT>", P.placeholders_in(case))
        self.assertEqual(P.fill(["<ROOT>/x", "<ID>"], {"<ROOT>": "/r", "<ID>": "i"}), ["/r/x", "i"])
        ph = set().union(*(P.placeholders_in(c) for c in C.parity_cases()))
        self.assertTrue({"<ROOT>", "<ID>", "<POLICY>", "<DIGEST>", "<STALE>", "<C1>", "<SWAPPED>", "<PRIOR_ID>", "<MISSING>", "<MISSING_POLICY>"} <= ph)

    def test_coverage_rule_holds_for_the_fixture_and_bites_when_a_case_is_dropped(self):
        cases = C.parity_cases()
        self.assertEqual(P.coverage_errors(cases), [])
        self.assertTrue(P.coverage_errors([c for c in cases if c["operation"] != "read_logs"]))
        self.assertTrue(P.coverage_errors([c for c in cases if c["id"] not in ("p26-logs-timed-out",)]))


class SchemaTests(unittest.TestCase):
    def test_valid_fixtures_accepted_and_invalid_rejected(self):
        v = C.INDEX["valid"]
        for rel in v["results"]:
            self.assertEqual(S.errors("operation-result", C.load(C.SPEC / rel)), [], rel)
        for rel in v["invalidResults"]:
            self.assertTrue(S.errors("operation-result", C.load(C.SPEC / rel)), rel)
        for rel in v["invalidKnowledgeResults"]:
            self.assertTrue(S.errors("knowledge-result", C.load(C.SPEC / rel)), rel)
        for rel in v["invalidEvidence"]:
            self.assertTrue(S.errors("host-evidence", C.load(C.SPEC / rel)), rel)
        for rel in v["evidence"]:
            self.assertEqual(S.errors("host-evidence", C.load(C.SPEC / rel)), [], rel)


class ContractTests(unittest.TestCase):
    def test_journeys_and_requirements_are_read_from_the_spec(self):
        self.assertEqual(len(C.journeys()), 35)   # v2: J-OI-37 is new
        self.assertEqual(C.offline_journeys(), [f"J-OI-{n:02d}" for n in range(1, 28)] + ["J-OI-37"])
        self.assertEqual(C.host_journeys(), [f"J-OI-{n}" for n in range(30, 37)])
        self.assertEqual(len(C.requirement_ids()), 129)   # v2: OI-330 to OI-345 are new
        covered = {r for rs in C.journey_requirements().values() for r in rs}
        self.assertEqual(sorted(set(C.requirement_ids()) - covered), [])

    def test_every_offline_journey_is_registered(self):
        sys.path.insert(0, str(SUITE))
        import runner
        runner.load_journeys()
        from v109.framework import REGISTRY
        self.assertEqual(sorted(set(C.offline_journeys()) - set(REGISTRY)), [], "journeys of journeys.md without an implementation")
        self.assertEqual(sorted(set(REGISTRY) - set(C.offline_journeys())), [])
        for jid, jd in REGISTRY.items():
            self.assertEqual(jd.covers, C.journey_requirements()[jid], jid)

    def test_every_grammar_case_and_parity_case_is_known_to_its_schema(self):
        for c in C.grammar_cases():
            self.assertEqual(S.errors("cli-case", c), [], c["id"])
        for c in C.parity_cases():
            self.assertEqual(S.errors("parity-case", c), [], c["id"])


class VacuityTests(unittest.TestCase):
    """No check of the suite is vacuous: no constant condition, no `or True`, no constant assertion."""

    PATTERNS = [(r"\bif\s+(False|0|None)\s*:", "a branch that never runs"), (r"\bif\s+True\s*:", "a branch that always runs"),
                (r"\bor\s+True\b", "a condition that is always true"), (r"\band\s+False\b", "a condition that is always false"),
                (r"\bassert\s+(True|1)\b", "a constant assertion"), (r"\bassertTrue\(\s*(True|1)\s*\)", "a constant assertion"),
                (r"assertEqual\(\s*(True|1)\s*,\s*(True|1)\s*\)", "a constant assertion"),
                (r"\bctx\.check\(\s*True\b", "a check that cannot fail"), (r"\bctx\.check\(\s*(1|\"[^\"]*\"|'[^']*')\s*,", "a constant check"),
                (r"\bassertFalse\(\s*(False|0)\s*\)", "a constant assertion"),
                (r"\bt\.ok\(\s*True\b", "a check that cannot fail")]

    def files(self):
        root = SUITE
        # the unit tests define their own scanners (patterns as text), so only the suite and its harnesses are scanned
        out = list((root / "v109").glob("*.py")) + [root / "unit" / "stub_server.py"] + [root / "runner.py"]
        out += [C.REPO / "scripts" / "verify-v1-09-host.py"] if (C.REPO / "scripts" / "verify-v1-09-host.py").exists() else []
        return [p for p in out if p.name != "test_core.py"]

    def test_no_vacuous_check_in_the_suite(self):
        found = []
        for p in self.files():
            for n, line in enumerate(p.read_text().splitlines(), 1):
                code = line.split("#", 1)[0]
                for pat, why in self.PATTERNS:
                    if re.search(pat, code):
                        found.append(f"{p.relative_to(C.REPO)}:{n}: {why}: {line.strip()[:90]}")
        self.assertEqual(found, [])

    def test_the_scan_bites(self):
        sample = "if False:\n    pass\nx = a or True\nassert True\nctx.check(True, 'x')\n"
        hits = [why for line in sample.splitlines() for pat, why in self.PATTERNS if re.search(pat, line)]
        self.assertEqual(len(hits), 4)


class RunnerTests(unittest.TestCase):
    def run_runner(self, *args):
        return subprocess.run([sys.executable, "-I", str(SUITE / "runner.py"), *args], capture_output=True, text=True, timeout=120)

    def test_list_names_every_journey_with_its_kind(self):
        r = self.run_runner("--list")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 35)
        self.assertEqual(sum(1 for l in lines if " offline " in l), 28)
        self.assertEqual(sum(1 for l in lines if " host " in l), 7)

    def test_missing_binary_is_an_infrastructure_error_with_a_summary(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_runner("--aibox", "/nonexistent/aibox", "--evidence", d)
            self.assertEqual(r.returncode, 2)
            s = json.loads((Path(d) / "summary.json").read_text())
            self.assertIn("infrastructureError", s)
            self.assertTrue((Path(d) / "summary.txt").read_text().startswith("V1-09 offline acceptance"))

    def test_seams_binary_is_checked_and_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_runner("--aibox", sys.executable, "--aibox-seams", "/nonexistent/seams", "--evidence", d, "--journey", "J-OI-26")
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            s = json.loads((Path(d) / "summary.json").read_text())
            self.assertIn("--aibox-seams", s["infrastructureError"])
        with tempfile.TemporaryDirectory() as d:
            stub = Path(d) / "aibox"
            stub.write_text(f"#!{sys.executable} -I\nimport sys\nsys.exit(2)\n")
            stub.chmod(0o755)
            r = self.run_runner("--aibox", str(stub), "--aibox-seams", str(stub), "--evidence", str(Path(d) / "ev"), "--journey", "J-OI-26")
            s = json.loads((Path(d) / "ev" / "summary.json").read_text())
            self.assertEqual(s["aiboxSeams"], str(stub))
            self.assertEqual(s["aiboxSeamsSha256"], s["aiboxSha256"])
            self.assertIn("aibox-seams:", (Path(d) / "ev" / "summary.txt").read_text())

    def test_a_host_journey_is_not_an_offline_selection(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_runner("--aibox", sys.executable, "--evidence", d, "--journey", "J-OI-30")
            self.assertEqual(r.returncode, 2)

    def test_a_stub_product_fails_cleanly_with_the_summary_format(self):
        with tempfile.TemporaryDirectory() as d:
            stub_bin = Path(d) / "aibox"
            stub_bin.write_text(f"#!{sys.executable} -I\nimport sys\nsys.stderr.write('aibox: invalid_input: usage_error: stub\\n')\nsys.exit(2)\n")
            stub_bin.chmod(0o755)
            ev = Path(d) / "ev"
            r = self.run_runner("--aibox", str(stub_bin), "--evidence", str(ev), "--journey", "J-OI-26")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            s = json.loads((ev / "summary.json").read_text())
            self.assertEqual(s["failed"], 1)
            self.assertEqual(s["notRun"], 27)
            rec = json.loads((ev / "journeys" / "J-OI-26.json").read_text())
            self.assertEqual(rec["covers"], C.journey_requirements()["J-OI-26"])
            self.assertGreater(rec["checksFailed"], 0)
            self.assertTrue(all("label" in f for f in rec["failures"]))


if __name__ == "__main__":
    unittest.main()
