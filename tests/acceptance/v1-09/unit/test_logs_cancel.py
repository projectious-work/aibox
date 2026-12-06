"""Unit tests of the logs and cancellation journeys: the reference windows against the fixtures, the fake runtime's
`logs` handling, the helpers, and detection stubs that prove the checks of J-OI-12 and J-OI-13 report a defect.

Run: python3 -I -m unittest discover -s tests/acceptance/v1-09/unit -t tests/acceptance/v1-09 -p 'test_logs_cancel.py'
No aibox executable is needed."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SUITE))

import v109  # noqa: E402,F401
from v109 import contract as C, journeys_cancel, journeys_logs as JL, oi_common as OC  # noqa: E402
from v109.framework import Ctx  # noqa: E402
from v109.sandbox import Sandbox109  # noqa: E402


class Windows(unittest.TestCase):
    def test_reference_windows_match_expected(self):
        sb_dir = C.SPEC / "fixtures" / "logs"
        texts = [(sb_dir / "aibox.log").read_text(), (sb_dir / "aibox.log.1").read_text()]
        exp = C.fixture("logs/expected.json")
        self.assertTrue(exp["cases"])
        for case in exp["cases"]:
            ref = JL.expected_window(texts, exp["currentRequestId"], case["tailLines"], case.get("since"))
            self.assertEqual([JL.json_rid(e["line"]) for e in ref["entries"]], case["expectRequestIds"], case["id"])
            self.assertEqual((ref["truncated"], ref["skipped"]), (case["truncated"], case["skippedLines"]), case["id"])

    def test_window_check_detects_a_wrong_entry(self):
        ctx = Ctx("J-OI-12", "/nonexistent", tempfile.gettempdir())
        sb = type("S", (), {"root": "/r", "log_dir": "/l"})()
        texts = [(C.SPEC / "fixtures/logs/aibox.log").read_text(), (C.SPEC / "fixtures/logs/aibox.log.1").read_text()]
        exp = C.fixture("logs/expected.json")
        ref = JL.expected_window(texts, exp["currentRequestId"], 3, None)
        env = {"outcome": "succeeded", "operation": "read_logs", "evidence": [], "changedResources": [], "warnings": [],
               "target": {"scope": "local", "workspaceRoot": "/r"},
               "inputDigest": JL.digest_of_path("/l/aibox.log"),
               "data": {"source": "aibox", "untrusted": True, "returned": 3, "truncated": True, "truncatedBy": ["lines"],
                        "skippedLines": ref["skipped"], "entries": [dict(e) for e in ref["entries"]]}}
        JL.check_window(ctx, sb, json.loads(json.dumps(env)), ref, "good", current=exp["currentRequestId"])
        good = [c for c in ctx.checks if c["label"].startswith("good: entry texts")]
        self.assertTrue(good and all(c["ok"] for c in good))
        bad = json.loads(json.dumps(env))
        bad["data"]["entries"][0]["text"] = "something else"
        ctx2 = Ctx("J-OI-12", "/nonexistent", tempfile.gettempdir())
        JL.check_window(ctx2, sb, bad, ref, "bad", current=exp["currentRequestId"])
        self.assertTrue(any(not c["ok"] and "entry texts" in c["label"] for c in ctx2.checks))
        ctrl = json.loads(json.dumps(env))
        ctrl["data"]["entries"][0]["text"] += "\x1b[31m"
        ctx3 = Ctx("J-OI-12", "/nonexistent", tempfile.gettempdir())
        JL.check_window(ctx3, sb, ctrl, ref, "ctl", current=exp["currentRequestId"])
        self.assertTrue(any(not c["ok"] and "no control character" in c["label"] for c in ctx3.checks))

    def test_a_missing_envelope_fails_checks(self):
        ctx = Ctx("J-OI-12", "/nonexistent", tempfile.gettempdir())
        self.assertFalse(JL.check_envelope_basics(ctx, None, "x"))
        self.assertTrue(ctx.checks and not ctx.checks[0]["ok"])

    def test_log_event_validator_rejects_junk(self):
        self.assertTrue(OC.log_event_errors({"junk": 1}))
        good = json.loads((C.SPEC / "fixtures/logs/aibox.log").read_text().splitlines()[0])
        self.assertFalse(OC.log_event_errors(good))


class RuntimeOrder(unittest.TestCase):
    def test_expected_entries_order(self):
        so = "2026-01-01T00:00:03Z o3\n2026-01-01T00:00:05Z o5\nno stamp\n"
        se = "2026-01-01T00:00:03Z e3\n2026-01-01T00:00:02Z e2\n"
        got = [(e["text"], e["stream"]) for e in JL.expected_runtime_entries(so, se, 10, "NOW")]
        self.assertEqual(got, [("e2", "stderr"), ("o3", "stdout"), ("e3", "stderr"), ("o5", "stdout"), ("no stamp", "stdout")])

    def test_tail_keeps_last(self):
        so = "".join(f"2026-01-01T00:00:{i:02d}Z l{i}\n" for i in range(10))
        self.assertEqual([e["text"] for e in JL.expected_runtime_entries(so, "", 3, "N")], ["l7", "l8", "l9"])


class FakeLogs(unittest.TestCase):
    """The fake docker/runtime's `logs` command."""

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="v109-unit-lc-")
        self.sb = Sandbox109("/nonexistent-aibox", self.work, "unit", scenario="oi:logs-runtime")

    def tearDown(self):
        self.sb.cleanup()
        shutil.rmtree(self.work, ignore_errors=True)

    def run_logs(self, *args, timeout=15):
        return subprocess.run([self.sb.runtime, *args], capture_output=True, text=True, timeout=timeout, cwd=self.sb.root)

    def test_answers_exactly_the_stored_argv(self):
        call = self.sb.logs_call(5, stdout="2026-01-01T00:00:01Z hi\n", stderr="e\n", exit=3)
        r = self.run_logs(*call["argv"][1:])
        self.assertEqual((r.returncode, r.stdout, r.stderr), (3, "2026-01-01T00:00:01Z hi\n", "e\n"))
        self.assertEqual(self.sb.unexpected(), [])

    def test_other_argv_is_unexpected(self):
        call = self.sb.logs_call(5)
        r = self.run_logs(*(call["argv"][1:] + ["--follow"]))
        self.assertEqual(r.returncode, 125)
        self.assertTrue(self.sb.unexpected())

    def test_since_is_part_of_the_argv(self):
        call = self.sb.logs_call(5, since="2026-01-01T00:00:00Z")
        self.assertEqual(call["argv"][1:], ["logs", "--tail", "6", "--since", "2026-01-01T00:00:00Z", "--timestamps", C.C1])

    def test_hang_is_ended_by_sigterm(self):
        call = self.sb.logs_call(5, hang=True)
        p = subprocess.Popen([self.sb.runtime, *call["argv"][1:]], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.sb.root)
        try:
            self.assertTrue(OC.wait_for(lambda: OC.logs_called(self.sb) >= 1, 10))
            time.sleep(0.3)
            self.assertIsNone(p.poll())
            p.terminate()
            p.wait(timeout=10)
            self.assertNotEqual(p.returncode, 0)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()

    def test_scenarios_carry_the_spec_argv(self):
        for name in ("oi:logs-runtime", "oi:logs-runtime-hang", "oi:logs-runtime-split"):
            sb = Sandbox109("/nonexistent-aibox", self.work, "u-" + name.split(":")[1], scenario=name)
            try:
                argv = sb.sc["extra"]["logsCall"]["argv"]
                self.assertEqual(argv[1:3], ["logs", "--tail"], name)
                self.assertEqual(argv[-1], C.C1, name)
            finally:
                sb.cleanup()


class Journeys(unittest.TestCase):
    def test_registered_with_covers(self):
        from v109.framework import REGISTRY
        for jid in ("J-OI-12", "J-OI-13", "J-OI-15", "J-OI-16", "J-OI-17", "J-OI-18", "J-OI-19", "J-OI-24"):
            self.assertIn(jid, REGISTRY, jid)

    def test_no_vacuous_checks(self):
        """No `ctx.check(True` / `if False` / bare-assert-free journey: every journey makes checks of its own."""
        for mod in (JL, journeys_cancel):
            src = Path(mod.__file__).read_text()
            tree = ast.parse(src)
            self.assertNotIn("if False", src)
            self.assertNotIn("check(True", src)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.decorator_list:
                    calls = sum(1 for n in ast.walk(node) if isinstance(n, ast.Attribute) and n.attr in ("check", "eq"))
                    self.assertGreater(calls, 3, node.name)

    def test_section_runner_turns_an_exception_into_a_failed_check(self):
        ctx = Ctx("J-OI-12", "/nonexistent", tempfile.gettempdir())

        def boom():
            raise RuntimeError("x")
        OC.sections(ctx, boom)
        self.assertTrue(ctx.checks and not ctx.checks[0]["ok"])


class Regress(unittest.TestCase):
    """The helpers of the verification round 1 regression cases (v109/regress.py)."""

    def test_log_lines_are_valid_events(self):
        from v109 import regress as RG
        from v109.oi_common import log_event_errors
        for i in (1, 7, 139):
            self.assertEqual(log_event_errors(json.loads(RG.log_line(i, fields={"note": "<>&"}))), [])
        self.assertEqual(json.loads(RG.log_line(2, event="Evil \x1b"))["event"], "Evil \x1b")

    def test_raw_call_sends_the_literal_as_is(self):
        from v109 import regress as RG

        class S:
            sent = b""

            def send_raw(self, b):
                self.sent = b
        s = S()
        RG.raw_call(s, 5, "read_logs", '{"tailLines":1.0}')
        self.assertIn(b'"tailLines":1.0', s.sent)
        self.assertEqual(json.loads(s.sent)["id"], 5)

    def test_walk_strings_reaches_keys_and_values(self):
        from v109 import regress as RG
        self.assertEqual(sorted(RG.walk_strings({"a": ["b", {"c": "d"}], "e": 1})), ["a", "b", "c", "d", "e"])

    def test_write_aibox_log_sets_the_log_flags(self):
        from v109.sandbox import Sandbox109
        sb = Sandbox109("/bin/true", tempfile.mkdtemp(), "x")
        p = sb.write_aibox_log(['{"a":1}', '{"b":2}\n'])
        self.assertEqual(open(p).read(), '{"a":1}\n{"b":2}\n')
        self.assertEqual(sb.log_flags, ["--log-file", "aibox.log", "--log-level", "off"])
        self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o600")

    def test_the_regression_cases_are_wired_into_their_journeys(self):
        import inspect
        from v109 import journeys_cancel as JC, journeys_logs as JL, journeys_surface as JS
        src = {"J-OI-24": inspect.getsource(JC.j24), "J-OI-12": inspect.getsource(JL.j12), "J-OI-16": inspect.getsource(JC.j16),
               "J-OI-18": inspect.getsource(JC.j18), "J-OI-08": inspect.getsource(JS.j08), "J-OI-23": inspect.getsource(JS.j23)}
        for jid, needle in (("J-OI-24", "html_heavy_read"), ("J-OI-12", "tail_lines_inputs"), ("J-OI-12", "event_member_canary"),
                            ("J-OI-16", "1234567"), ("J-OI-18", "r09"), ("J-OI-08", "cli_limits"), ("J-OI-23", "canary_as_names"),
                            ("J-OI-23", "secret_knowledge_ids")):
            self.assertIn(needle, src[jid], jid)


if __name__ == "__main__":
    unittest.main()
