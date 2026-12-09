"""Host run 6b094839 findings: J-CT-13 unset path (T), J-CT-21 buildkit premise (S), tool-versions."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from . import support  # noqa: F401
from .test_host import make_run, make_t
from v107 import host_journeys as hj
from v107.host_run import CmdResult

SUITE = Path(__file__).resolve().parent.parent


class StubSession:
    """Stands in for Session: up() returns the CmdResult and sets cid, as the real one does."""

    def __init__(self, run, cid, exec_result, up_result=None):
        self.run, self.cid, self._exec, self._up = run, cid, exec_result, up_result or CmdResult(["up"], 0)
        self.execs = []

    def up(self):
        return self._up

    def exec(self, argv, **kw):
        self.execs.append(argv)
        return self._exec


class UnsetVariant(unittest.TestCase):
    def setUp(self):
        self.run, _ = make_run()
        self.t = make_t(self.run, "J-CT-13")
        self.canary = self.run.canaries.new_string("unset")

    def tearDown(self):
        self.run.cleanup()

    def test_up_returns_a_result_without_cid_and_the_session_holds_it(self):
        self.assertFalse(hasattr(CmdResult(["x"], 0), "cid"))

    def test_a_started_container_with_the_variable_absent_passes(self):
        s = StubSession(self.run, "abc", CmdResult(["printenv"], 1))
        info = hj.check_unset_variant(self.t, s, self.canary)
        self.assertEqual(info, {"started": True, "containerVariable": "absent"})
        self.assertEqual(self.t.failures, [])
        self.assertEqual(s.execs, [["printenv", "EXAMPLE_API_TOKEN"]])

    def test_an_empty_expansion_passes(self):
        s = StubSession(self.run, "abc", CmdResult(["printenv"], 0, b"\n"))
        self.assertEqual(hj.check_unset_variant(self.t, s, self.canary)["containerVariable"], "empty")
        self.assertEqual(self.t.failures, [])

    def test_a_fallback_value_fails(self):
        s = StubSession(self.run, "abc", CmdResult(["printenv"], 0, b"fallback\n"))
        self.assertEqual(hj.check_unset_variant(self.t, s, self.canary)["containerVariable"], "set")
        self.assertEqual(len(self.t.failures), 1)

    def test_a_failed_start_passes_and_runs_nothing(self):
        s = StubSession(self.run, None, None, CmdResult(["up"], 1))
        self.assertEqual(hj.check_unset_variant(self.t, s, self.canary), {"started": False})
        self.assertEqual(self.t.failures, [])
        self.assertEqual(s.execs, [])


class BuildkitPremise(unittest.TestCase):
    def run_case(self, inspect_exit, build_exit=1, build_err=b"ERROR: no builder \"x\" found"):
        def handler(argv, env):
            if argv[1:3] == ["buildx", "inspect"]:
                self.inspect_env = env
                return (inspect_exit, b"", b"no builder found" if inspect_exit else b"")
            if argv[1:3] == ["image", "inspect"]:
                return (1, b"", b"no such image")
            if "build" in argv:
                self.build_env = env
                return (build_exit, b"", build_err)
            return None
        run, _ = make_run(handler)
        self.addCleanup(run.cleanup)
        t = make_t(run, "J-CT-21")
        ev: dict = {}
        used = hj.buildkit_unavailable_case(t, run, ev)
        return t, ev, used, run

    def test_the_environment_disables_buildkit_and_names_a_missing_builder(self):
        run, _ = make_run()
        self.addCleanup(run.cleanup)
        env = hj.buildkit_off_env(run)
        self.assertEqual(env["DOCKER_BUILDKIT"], "0")
        self.assertIn(run.run_id, env["BUILDX_BUILDER"])

    def test_a_failing_inspect_proceeds_and_the_build_checks_pass(self):
        t, ev, used, run = self.run_case(1)
        self.assertEqual(t.failures, [])
        self.assertGreaterEqual(t.passed, 5)
        self.assertTrue(ev["buildkit"]["premise"]["buildxInspectFailed"])
        self.assertEqual(self.inspect_env["BUILDX_BUILDER"], hj.buildkit_off_env(run)["BUILDX_BUILDER"])
        self.assertEqual(self.build_env["DOCKER_BUILDKIT"], "0")
        self.assertEqual(self.build_env["BUILDX_BUILDER"], self.inspect_env["BUILDX_BUILDER"])
        self.assertFalse(used)

    def test_a_succeeding_inspect_is_inputs_missing_and_nothing_is_built(self):
        t, ev, used, _ = self.run_case(0)
        self.assertEqual([f.get("inputMissing") for f in t.failures], [True])
        self.assertEqual(t.passed, 0)
        self.assertFalse(hasattr(self, "build_env"))
        self.assertFalse(ev["buildkit"]["premise"]["buildxInspectFailed"])

    def test_a_build_that_succeeds_fails_the_case(self):
        t, *_ = self.run_case(1, build_exit=0, build_err=b"")
        self.assertTrue(t.failures)

    def test_failure_output_must_name_the_prerequisite(self):
        t, *_ = self.run_case(1, build_err=b"something broke")
        self.assertEqual(len(t.failures), 1)
        self.assertIn("names the missing prerequisite", t.failures[0]["check"])


class ToolVersionsProbe(unittest.TestCase):
    def test_ssh_uses_dash_V_and_the_other_openssh_tools_use_the_package(self):
        text = (SUITE / "run-host.sh").read_text()
        self.assertIn("ssh -V 2>&1", text)
        self.assertRegex(text, r"ssh-keygen\|ssh-add\|ssh-agent\)")
        self.assertIn("openssh-client", text)


class RunHostSyntax(unittest.TestCase):
    def test_run_host_parses(self):
        import subprocess
        self.assertEqual(subprocess.run(["sh", "-n", str(SUITE / "run-host.sh")]).returncode, 0)
