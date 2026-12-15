"""Unit tests of the parity case runner (v109/parity_run.py, v109/parity.py): every pure piece, and stub
outputs of wrong behaviour that each verdict must report.

Run: python3 -I -m unittest discover -s tests/acceptance/v1-09/unit -t tests/acceptance/v1-09
They need no aibox executable."""

from __future__ import annotations

import copy
import json
import re
import sys
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SUITE))

import v109  # noqa: E402,F401
from v109 import contract as C, parity as P, parity_run as R  # noqa: E402


class FakeSb:
    root = "/t/ROOT"
    policy_path = "/t/pol/operator-policy.json"
    missing_policy = "/t/pol/no-such-policy.json"
    missing_path = "/t/p/does-not-exist"


def env(outcome="succeeded", rid="X-1", **kw):
    d = {"schemaVersion": "aibox.operation-result/v1", "operation": "start_environment", "requestId": rid,
         "actors": {"initiator": "cli", "executor": "aibox"}, "outcome": outcome, "changedResources": [],
         "warnings": [], "evidence": [f"operation-record:{rid}"], "target": {"scope": "operator", "workspaceRoot": "/t/ROOT"},
         "inputDigest": "sha256:" + "1" * 64, "data": {"observedAt": "t1", "k": 1}}
    d.update(kw)
    return d


def call(argv=("/f/docker", "ps"), mut=False):
    return {"argv": list(argv), "cwd": "<ROOT>", "env": ["PATH"], "role": "docker", "mut": mut}


def rec(rid, **kw):
    d = {"operationId": rid, "grantId": f"cli-{rid}", "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:01Z",
         "state": "succeeded", "result": {"requestId": rid, "actors": {"initiator": "cli"}, "evidence": [f"operation-record:{rid}"],
                                          "data": {"observedAt": "t"}}}
    d.update(kw)
    return d


def failing(items):
    return [label for ok, label, _ in items if not ok]


class Placeholders(unittest.TestCase):
    def test_every_placeholder_of_every_case_is_replaced(self):
        for c in C.parity_cases():
            m = R.mapping(FakeSb, c, "rid", "sha256:" + "2" * 64, "prior")
            left = re.findall(r"<[A-Z0-9_]+>", json.dumps(P.fill(copy.deepcopy(c), m)))
            self.assertEqual(left, [], c["id"])

    def test_current_request_id_only_for_the_log_fixture_scenario(self):
        for c in C.parity_cases():
            pid = c["id"].split("-")[0]
            want = "CURRENT" if c["scenario"] == "oi:logs-fixture" else f"{pid}-cli"
            self.assertEqual(R.request_id(c, pid, "cli"), want)

    def test_protocol_error_cases_have_a_call(self):
        for c in C.parity_cases():
            if c.get("mcp") and "tool" not in c["mcp"]:
                tool, args = R.mcp_call_of(c)
                self.assertEqual(tool, "read_logs")
                self.assertIn("requestId", args)

    def test_journeys_run_every_case_except_cancel_and_timeout(self):
        src = (SUITE / "v109" / "journeys_parity.py").read_text() + (SUITE / "v109" / "journeys_tw.py").read_text()   # v2: p33-p38 run in J-OI-37
        used = set(re.findall(r'"(p\d\d)"', src))
        every = {c["id"].split("-")[0] for c in C.parity_cases()}
        self.assertEqual(every - used, {"p22", "p23", "p24", "p25", "p26"})

    def test_project_of_every_case(self):
        for c in C.parity_cases():
            self.assertTrue(R.project_of(c))


class Verdicts(unittest.TestCase):
    def pair(self, pid="p15"):
        c = R.case(pid)
        cli = R.Side("rid-a", env=env("no_change", rid="rid-a"), exit=0, calls=[call()], records={"rid-a": rec("rid-a")})
        e = env("no_change", rid="rid-b")
        res = {"isError": False, "structuredContent": e, "content": [{"type": "text", "text": json.dumps(e)}]}
        mcp = R.Side("rid-b", env=e, result=res, reply={"result": res}, calls=[call()], records={"rid-b": rec("rid-b", grantId="g1")})
        mcp.env["actors"] = {"initiator": "mcp", "executor": "aibox"}
        mcp.result["content"][0]["text"] = json.dumps(mcp.env)
        mcp.result["structuredContent"] = mcp.env
        return c, cli, mcp

    def test_a_correct_pair_has_no_failing_verdict(self):
        c, cli, mcp = self.pair()
        self.assertEqual(failing(R.verdict_cli(c, cli) + R.verdict_mcp(c, mcp) + R.verdict_pair(c, cli, mcp)), [])

    def test_one_differing_compared_member_is_reported(self):
        for member, value in (("inputDigest", "sha256:" + "9" * 64), ("target", {"scope": "operator", "workspaceRoot": "/t/other"}),
                              ("warnings", ["replayed_result"]), ("changedResources", ["container:x"]),
                              ("data", {"k": 2}), ("outcome", "succeeded"), ("evidence", ["x"])):
            c, cli, mcp = self.pair()
            mcp.env[member] = value
            self.assertTrue(failing(R.verdict_pair(c, cli, mcp)), member)

    def test_ignored_members_do_not_matter(self):
        c, cli, mcp = self.pair()
        mcp.env["data"]["observedAt"] = "other"
        mcp.env["requestId"] = "rid-b"
        mcp.env["evidence"] = ["operation-record:rid-b"]
        self.assertEqual(failing(R.verdict_pair(c, cli, mcp)), [])

    def test_error_members_and_message_rule(self):
        base = dict(outcome="refused", error={"code": "input_changed", "category": "invalid_input", "message": "m", "retryable": False, "nextAction": "inspect_environment"})
        a, b = env(rid="ra-1", **base), env(rid="rb-2", **copy.deepcopy(base))
        self.assertEqual(P.compare_envelopes(a, b, "ra-1", "rb-2"), [])
        b["error"]["message"] = "other"
        self.assertTrue(P.compare_envelopes(a, b, "ra-1", "rb-2"))
        self.assertEqual(P.compare_envelopes(a, b, "ra-1", "rb-2", compare_message=False), [])
        b["error"]["nextAction"] = "none"
        self.assertTrue(P.compare_envelopes(a, b, "ra-1", "rb-2", compare_message=False))

    def test_is_error_wrong(self):
        c, cli, mcp = self.pair()
        mcp.result["isError"] = True
        self.assertIn("MCP isError", failing(R.verdict_mcp(c, mcp)))
        c2 = R.case("p18")
        cli2 = R.Side("a", env=env("failed", error={"code": "child_failed"}), exit=5)
        res = {"isError": False, "structuredContent": cli2.env, "content": [{"type": "text", "text": json.dumps(cli2.env)}]}
        m2 = R.Side("b", env=cli2.env, result=res, reply={"result": res})
        self.assertTrue([x for x in failing(R.verdict_mcp(c2, m2)) if "isError" in x])

    def test_content_block_mismatch(self):
        c, cli, mcp = self.pair()
        mcp.result["content"][0]["text"] = json.dumps({"other": 1})
        self.assertTrue([x for x in failing(R.verdict_mcp(c, mcp)) if "content[0]" in x])
        self.assertTrue(P.content_block_errors({"structuredContent": {}, "content": []}))
        self.assertTrue(P.content_block_errors({"content": [{"type": "text", "text": "{}"}]}))

    def test_calls_differ(self):
        c, cli, mcp = self.pair()
        mcp.calls = [call(("/f/docker", "inspect"))]
        self.assertTrue(failing(R.verdict_pair(c, cli, mcp)))
        mcp.calls = [call(), call()]
        self.assertTrue(failing(R.verdict_pair(c, cli, mcp)))

    def test_record_member_outside_the_allowed_list_differs(self):
        c, cli, mcp = self.pair()
        mcp.records["rid-b"]["state"] = "partial"
        self.assertTrue([x for x in failing(R.verdict_pair(c, cli, mcp)) if "record" in x])

    def test_allowed_record_members_may_differ_but_must_be_well_formed(self):
        self.assertEqual(P.record_errors(rec("rid-a"), rec("rid-b", grantId="g"), "rid-a", "rid-b"), [])
        a, b = rec("rid-a"), rec("rid-b")
        self.assertTrue(P.record_errors(a, rec("rid-b", createdAt="yesterday"), "rid-a", "rid-b"))
        self.assertTrue(P.record_errors(a, rec("rid-c"), "rid-a", "rid-b"))      # operationId must equal the request ID
        self.assertTrue(P.record_errors(rec("rid-a", grantId="x"), b, "rid-a", "rid-b"))   # CLI grantId is cli-<requestId>
        self.assertTrue(P.record_errors(None, b, "rid-a", "rid-b"))
        self.assertTrue(P.record_errors(a, rec("rid-b", createdAt="2026-01-01T00:00:09Z"), "rid-a", "rid-b"))

    def test_effects_none_and_authorization(self):
        c = R.case("p19")
        s = R.Side("a", calls=[call(mut=True)], records={"a": rec("a")}, unexpected=[["x"]])
        bad = failing(R.verdict_effects(c, s, "cli"))
        self.assertTrue(any("unexpected.log" in x for x in bad))
        self.assertTrue(any("no effect" in x for x in bad))
        self.assertTrue(any("no operation record" in x for x in bad))
        ok = R.Side("a")
        self.assertEqual(failing(R.verdict_effects(c, ok, "cli")), [])

    def test_d7_lifecycle_refusal_may_follow_a_read_only_probe(self):
        c = R.case("p19")
        self.assertEqual(failing(R.verdict_effects(c, R.Side("a", calls=[call()]), "cli")), [])
        self.assertTrue(failing(R.verdict_effects(c, R.Side("a", calls=[call(mut=True)]), "cli")))
        r = R.case("p07")           # a read refused by policy still makes no child call at all
        self.assertTrue(any("no child call" in x for x in failing(R.verdict_effects(r, R.Side("a", calls=[call()]), "cli"))))

    def test_d4_absent_iserror_is_false(self):
        from v109.rpc import tool_envelope
        self.assertIs(tool_envelope({"result": {"structuredContent": {}}})[2], False)
        self.assertIs(tool_envelope({"result": {"structuredContent": {}, "isError": True}})[2], True)

    def test_d3_reset_state_keeps_the_policy(self):
        import tempfile
        from v109.sandbox import Sandbox109
        d = tempfile.mkdtemp()
        sb = Sandbox109("/bin/true", d, "x")
        sb.load_scenario("lc:s03-up-create")
        sb.use_policy("valid")
        sb.write_policy(sb.grants_doc({"id": "g", "operation": "start_environment", "inputDigest": "sha256:" + "0" * 64}))
        sb.reset_state()
        self.assertEqual(len(json.load(open(sb.policy_path))["grants"]), 1)

    def test_probe_refusals_may_have_calls_but_no_mutation(self):
        c = R.case("p21")
        self.assertEqual(failing(R.verdict_effects(c, R.Side("a", calls=[call()]), "cli")), [])
        self.assertTrue(failing(R.verdict_effects(c, R.Side("a", calls=[call(mut=True)]), "cli")))

    def test_protocol_error_verdict(self):
        c = R.case("p05")
        good = R.Side("b", reply={"error": {"code": -32602, "data": {"code": "invalid_input"}}})
        self.assertEqual(failing(R.verdict_mcp(c, good)), [])
        for rep in ({"error": {"code": -32600, "data": {"code": "invalid_input"}}}, {"error": {"code": -32602, "data": {"code": "x"}}},
                    {"result": {}}):
            self.assertTrue(failing(R.verdict_mcp(c, R.Side("b", reply=rep))), rep)

    def test_cli_verdict_wrong_exit_and_code(self):
        c = R.case("p21")
        s = R.Side("a", env=env("refused", error={"code": "input_changed"}), exit=3)
        self.assertEqual(failing(R.verdict_cli(c, s)), ["CLI exit code"])
        s = R.Side("a", env=env("refused", error={"code": "other"}), exit=2)
        self.assertEqual(failing(R.verdict_cli(c, s)), ["CLI error code"])
        self.assertTrue(failing(R.verdict_cli(c, R.Side("a", env=None, exit=2))))

    def test_fixture_normalization_keeps_everything_else(self):
        fx = C.result_fixture("r05")
        got = copy.deepcopy(fx)

        class Sb:
            def normalize(self, d):
                return copy.deepcopy(d)
        self.assertEqual(R.normalized_for_fixture(Sb(), got, fx), fx)
        got["error"]["message"] = "other"
        self.assertNotEqual(R.normalized_for_fixture(Sb(), got, fx), fx)

    def test_schema_errors(self):
        self.assertTrue(R.schema_errors(None))
        r = C.result_fixture("r05")
        self.assertEqual(R.schema_errors(r), [])
        r["error"]["code"] = "nope"
        self.assertTrue(R.schema_errors(r))

    def test_coverage_check_bites(self):
        cases = [c for c in C.parity_cases() if c["operation"] != "read_logs"]
        self.assertTrue(P.coverage_errors(cases))

    def test_mutating_call_detection(self):
        self.assertTrue(R.is_mutating({"argv": ["/f/docker", "stop", "--time", "10", "x"], "role": "docker"}))
        self.assertTrue(R.is_mutating({"argv": ["/f/devcontainer", "up"], "role": "devcontainer"}))
        self.assertFalse(R.is_mutating({"argv": ["/f/docker", "logs", "--tail", "6"], "role": "docker"}))


if __name__ == "__main__":
    unittest.main()
