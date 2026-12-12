"""Unit tests of the operator-interface@v2 additions: the `tw:` scenarios, the J-OI-37 comparisons and the flipped
expectations (g03, g10, g27, g31, r10, r15, r16, r17, i05, the registry golden, the nine-file store golden).

Run: python3 -I -m unittest discover -s tests/acceptance/v1-09/unit -t tests/acceptance/v1-09 -p 'test_tw.py'
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE))

import v109  # noqa: E402,F401
from v109 import contract as C, schema as OS, seams  # noqa: E402
from v109 import journeys_tw as TW  # noqa: E402
from v109 import parity_run as R  # noqa: E402
from v109.framework import Ctx  # noqa: E402
from v109.sandbox import Sandbox109  # noqa: E402


def stub(dirpath: Path, name="aibox", version="aibox 1.2.3-test") -> str:
    p = dirpath / name
    p.write_text(f"#!/bin/sh\necho '{version}'\n")
    p.chmod(0o755)
    return str(p)


class Flips(unittest.TestCase):
    def test_suite_reads_v2(self):
        self.assertEqual(C.SPEC.name, "v2")
        import runner
        self.assertEqual(runner.SPEC_ID, "operator-interface@v2")

    def test_registry_goldens_follow_the_change_table(self):
        local = [t["name"] for t in C.registry_golden("local")["tools"]]
        self.assertEqual(sorted(local), ["get_guide", "get_template", "inspect_operation", "inspect_workspace", "read_logs", "refresh_workspace"])
        self.assertNotIn("refresh_workspace", C.INTERFACES["registry"]["absent"])
        for ctxname in ("knowledge", "operator"):
            self.assertNotIn("refresh_workspace", [t["name"] for t in C.registry_golden(ctxname)["tools"]])

    def test_flipped_fixtures(self):
        g = {c["id"].split("-")[0]: c["expect"] for c in C.grammar_cases()}
        self.assertEqual((g["g10"]["exit"], g["g10"]["errorCode"]), (4, "source_unavailable"))
        self.assertEqual((g["g27"]["exit"], g["g27"]["errorCode"]), (4, "unsupported_definition"))
        self.assertEqual((g["g31"]["exit"], g["g31"]["errorCode"]), (2, "unknown_operation"))
        self.assertEqual((g["g33"]["stdout"], g["g33"]["reason"]), ("empty", "usage_error"))
        self.assertEqual((g["g34"]["stdout"], g["g34"]["reason"]), ("empty", "usage_error"))
        self.assertIn("aibox refresh", g["g03"]["stdoutContains"])
        self.assertEqual(C.result_fixture("r15")["data"]["truncatedBy"], ["line_length"])
        self.assertIn("sources aibox and session", C.result_fixture("r10")["error"]["message"])
        self.assertEqual(C.result_fixture("r16")["operation"], "invalid_request")
        self.assertEqual(C.result_fixture("r17")["data"]["source"], "session")
        inv = C.INDEX["valid"]["invalidResults"]
        self.assertTrue(any(p.endswith("i05-source-unknown.json") for p in inv))
        self.assertFalse(any(p.endswith("i05-source-session.json") for p in inv))

    def test_session_is_a_valid_source_and_unknown_is_not(self):
        self.assertEqual(OS.errors("operation-result", C.result_fixture("r17")), [])
        bad = C.load(C.FIX / "results/invalid/i05-source-unknown.json")
        self.assertTrue(OS.errors("operation-result", bad))

    def test_new_cases_are_known(self):
        ids = {c["id"].split("-")[0] for c in C.parity_cases()}
        self.assertTrue({"p33", "p34", "p35", "p36", "p37", "p38"} <= ids)
        for pid in ("p33", "p34", "p35"):
            self.assertEqual(R.project_of(R.case(pid)), "examples/customized")
        tool, args = R.mcp_call_of(R.case("p38"))
        self.assertEqual((tool, args["source"]), ("read_logs", "session"))

    def test_tw_local_result_schema_validates_the_fixtures(self):
        for name in ("refresh-succeeded", "refresh-input-changed", "inspect-operation-succeeded", "inspect-operation-unknown", "read-logs-session"):
            self.assertEqual(OS.tw_errors("local-operation-result", C.load(C.TW_FIX / "results" / f"{name}.json")), [], name)
        self.assertTrue(OS.tw_errors("local-operation-result", C.load(C.TW_FIX / "results/invalid/refresh-executor.json")))


class Scenario(unittest.TestCase):
    def make(self, d: Path, scenario: str, seams_bin: bool = True):
        binary = stub(d)
        return Sandbox109(binary, str(d), "tw", project="examples/customized", scenario=scenario,
                          aibox_seams=binary if seams_bin else None)

    def test_refresh_scenario_sets_up_marker_fake_tmux_and_environment(self):
        with tempfile.TemporaryDirectory() as t:
            sb = self.make(Path(t), "tw:refresh-workspace")
            m = json.loads(Path(sb.tw_marker_root, "terminal", "feature.json").read_text())
            self.assertEqual(m["featureVersion"], "1.2.3-test")
            self.assertEqual(m["items"], [])
            env = sb.env()
            self.assertTrue(env["PATH"].startswith(sb.fakes + ":"))
            self.assertEqual(env["AIBOX_TEST_TW_MARKER_ROOT"], sb.tw_marker_root)
            self.assertEqual(sb.binary_for(env), sb.aibox_seams)        # the marker seam runs on the seam binary only
            r = subprocess.run([os.path.join(sb.fakes, "tmux"), "list-sessions"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("no server running", r.stderr)
            self.assertIn("list-sessions", Path(sb.tmux_log).read_text())
            self.assertEqual(subprocess.run([os.path.join(sb.fakes, "tmux"), "-V"], capture_output=True, text=True).stdout.strip(), "tmux 3.5a")

    def test_session_log_scenario_writes_the_fixture_lines(self):
        with tempfile.TemporaryDirectory() as t:
            sb = self.make(Path(t), "tw:session-log")
            p = Path(sb.state_home, "aibox", "logs", "session.log")
            self.assertEqual(p.read_text().splitlines(), C.tw_scenario("session-log")["lines"])
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            self.assertEqual(sb.log_flags, ["--log-level", "off"])

    def test_scenario_without_the_seam_binary_fails_with_the_seam_name(self):
        from v109.rpc import SeamUnavailable
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(SeamUnavailable) as cm:
                self.make(Path(t), "tw:refresh-workspace", seams_bin=False)
            self.assertIn("marker-root seam", str(cm.exception))

    def test_local_records_and_reset(self):
        with tempfile.TemporaryDirectory() as t:
            sb = self.make(Path(t), "tw:refresh-workspace")
            os.makedirs(sb.local_ops)
            Path(sb.local_ops, "r1.json").write_text('{"operationId": "r1"}')
            os.makedirs(os.path.join(sb.local_ops, "tombstones"))
            os.makedirs(os.path.join(sb.config_home, "aibox", "generated"))
            self.assertEqual(list(sb.records()), ["r1"])
            sb.reset_state()
            self.assertEqual(sb.records(), {})
            self.assertFalse(os.path.exists(os.path.join(sb.config_home, "aibox")))


class Comparisons(unittest.TestCase):
    ROOT = "/tmp/x/ROOT"

    def sb(self):
        return type("S", (), {"root": self.ROOT})()

    def good(self):
        fx = C.tw_result("fixtures/results/refresh-succeeded.json")
        env = json.loads(json.dumps(fx).replace("3f9a1c7e5b20", "aaaaaaaaaaaa").replace("/ROOT", self.ROOT).replace("refresh-1", "p33-cli"))
        env["requestId"] = "p33-cli"
        env["data"]["sessionRestartRequired"] = False
        env["data"]["changedFiles"] = ["aibox/generated/aaaaaaaaaaaa/tmux/tmux.conf", "aibox/generated/current", "tmux/tmux.conf"]
        env["data"]["changedFiles"].sort()
        env["warnings"] = ["reload_skipped_no_server"]
        return fx, env

    def run_compare(self, env, fx):
        ctx = Ctx("J-OI-37", "x", tempfile.gettempdir())
        TW.compare_refresh_succeeded(ctx, self.sb(), env, "p33-cli", fx, "t")
        return [c["label"] for c in ctx.checks if not c["ok"]]

    def test_a_correct_result_has_no_failure(self):
        fx, env = self.good()
        self.assertEqual(self.run_compare(env, fx), [])

    def test_wrong_members_are_detected(self):
        fx, env = self.good()
        e = json.loads(json.dumps(env)); e["outcome"] = "failed"
        self.assertTrue(self.run_compare(e, fx))
        e = json.loads(json.dumps(env)); e["data"]["sessionRestartRequired"] = True
        self.assertTrue(self.run_compare(e, fx))
        e = json.loads(json.dumps(env)); e["warnings"] = ["theme_deferred"]
        self.assertTrue(self.run_compare(e, fx))
        e = json.loads(json.dumps(env)); e["data"]["changedFiles"] = ["z", "a"]
        self.assertTrue(self.run_compare(e, fx))
        e = json.loads(json.dumps(env)); e["actors"]["executor"] = "operator"
        self.assertTrue(self.run_compare(e, fx))

    def test_normalization_ignores_request_id_initiator_and_generation_id(self):
        fx, env = self.good()
        a = TW.tw_norm(self.sb(), env, {"p33-cli": fx["requestId"]})
        b = TW.fx_norm(fx)
        self.assertEqual(a["evidence"], b["evidence"])
        self.assertNotIn("requestId", a)
        self.assertIn("generated/GEN", json.dumps(a))


class Journey(unittest.TestCase):
    def test_j37_fails_cleanly_without_a_product(self):
        with tempfile.TemporaryDirectory() as d:
            stub_bin = Path(d) / "aibox"
            stub_bin.write_text(f"#!{sys.executable} -I\nimport sys\nif sys.argv[1:] == ['--version']: print('aibox 1.0.0')\nelse: sys.stderr.write('aibox: invalid_input: usage_error: stub\\n'); sys.exit(2)\n")
            stub_bin.chmod(0o755)
            ev = Path(d) / "ev"
            r = subprocess.run([sys.executable, "-I", str(SUITE / "runner.py"), "--aibox", str(stub_bin), "--aibox-seams", str(stub_bin),
                                "--evidence", str(ev), "--journey", "J-OI-37"], capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            rec = json.loads((ev / "journeys" / "J-OI-37.json").read_text())
            self.assertEqual(rec["outcome"], "failed")
            self.assertEqual(rec["covers"], ["OI-330", "OI-331", "OI-332", "OI-333", "OI-334", "OI-345"])
            self.assertNotEqual(rec.get("reason"), "journey code raised", rec["failures"][:2])

    def test_j37_without_the_seam_binary_names_the_seam(self):
        with tempfile.TemporaryDirectory() as d:
            ev = Path(d) / "ev"
            r = subprocess.run([sys.executable, "-I", str(SUITE / "runner.py"), "--aibox", sys.executable, "--evidence", str(ev),
                                "--journey", "J-OI-37"], capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            rec = json.loads((ev / "journeys" / "J-OI-37.json").read_text())
            self.assertTrue(any("seam" in f["label"] or "marker-root" in json.dumps(f) for f in rec["failures"]), rec["failures"][:3])


if __name__ == "__main__":
    unittest.main()
