"""Unit tests of the host script scripts/verify-v1-12-host.py: it refuses to run unprepared, its own selftest passes, and its
checks can fail (a journey without a check, a missing human file, an extra member)."""
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "scripts" / "verify-v1-12-host.py"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True, timeout=300)


class Host(unittest.TestCase):
    def test_selftest_passes(self):
        cp = run("--selftest")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("selftest ok", cp.stdout)

    def test_refuses_without_confirmation(self):
        cp = run("--aibox", "/bin/true", "--output", "/tmp/never-written-v112")
        self.assertEqual(cp.returncode, 2)
        self.assertFalse(Path("/tmp/never-written-v112").exists())

    def test_refuses_unknown_journey(self):
        cp = run("--confirm-disposable", "--aibox", "/bin/true", "--output", "/tmp/never-written-v112", "--journey", "J-TH-06")
        self.assertEqual(cp.returncode, 2)
        self.assertIn("unknown journeys", cp.stderr)

    def test_requires_the_binary(self):
        cp = run("--confirm-disposable", "--output", "/tmp/never-written-v112")
        self.assertEqual(cp.returncode, 2)

    def test_run_host_sh_names_this_phase(self):
        text = (REPO / "tests/acceptance/v1-12/run-host.sh").read_text()
        self.assertIn("verify-v1-12-host.py", text)
        self.assertNotIn("verify-v1-11-host.py", text)
        self.assertEqual(subprocess.run(["bash", "-n", str(REPO / "tests/acceptance/v1-12/run-host.sh")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
