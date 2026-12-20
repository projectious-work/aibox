"""The host harness: its own selftest, and its refusals through the shell wrapper."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
REPO = SUITE.parents[2]
SCRIPT = REPO / "scripts" / "verify-v1-19-host.py"


def run(*a):
    return subprocess.run(a, capture_output=True, text=True, timeout=300)


class Host(unittest.TestCase):
    def test_selftest_passes(self):
        cp = run(sys.executable, "-I", str(SCRIPT), "--selftest")
        self.assertEqual(cp.returncode, 0, cp.stderr[-2000:])

    def test_wrapper_selftest(self):
        self.assertEqual(run(str(SUITE / "run-host.sh"), "--selftest").returncode, 0)

    def test_refuses_without_confirm_disposable(self):
        with tempfile.TemporaryDirectory() as d:
            cp = run(sys.executable, "-I", str(SCRIPT), "--output", d + "/o")
            self.assertEqual(cp.returncode, 2)
            self.assertIn("--confirm-disposable", cp.stderr)

    def test_publish_refuses_without_confirm_publish_and_the_real_repository(self):
        with tempfile.TemporaryDirectory() as d:
            base = [sys.executable, "-I", str(SCRIPT), "--confirm-disposable", "--allow-other-platform", "--journey", "J-DM-32", "--fork-base-url", "https://x.github.io/aibox/"]
            cp = run(*base, "--fork-remote", "/tmp/fork.git", "--output", d + "/a")
            self.assertEqual(cp.returncode, 2)
            self.assertIn("--confirm-publish", cp.stderr)
            cp = run(*base, "--confirm-publish", "--fork-remote", "git@github.com:projectious-work/aibox.git", "--output", d + "/b")
            self.assertEqual(cp.returncode, 2)
            self.assertIn("real repository", cp.stderr)

    def test_missing_inputs_never_pass(self):
        with tempfile.TemporaryDirectory() as d:
            cp = run(sys.executable, "-I", str(SCRIPT), "--confirm-disposable", "--allow-other-platform", "--output", d + "/o")
            self.assertEqual(cp.returncode, 1)
            self.assertIn("missing input", cp.stdout)
            self.assertFalse((Path(d) / "o" / "host-run.json").exists())


if __name__ == "__main__":
    unittest.main()
