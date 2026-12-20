"""Unit tests of scripts/verify-v1-13-host.py: it refuses to run unprepared, its own selftest passes, and its checks can fail."""
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "scripts" / "verify-v1-13-host.py"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True, timeout=300)


class Host(unittest.TestCase):
    def test_selftest_passes(self):
        cp = run("--selftest")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("selftest ok", cp.stdout)

    def test_refuses_without_confirmation(self):
        cp = run("--aibox", "/bin/true", "--output", "/tmp/never-written-v113")
        self.assertEqual(cp.returncode, 2)
        self.assertFalse(Path("/tmp/never-written-v113").exists())

    def test_refuses_unknown_journey(self):
        cp = run("--confirm-disposable", "--aibox", "/bin/true", "--output", "/tmp/never-written-v113", "--journey", "J-PV-03")
        self.assertEqual(cp.returncode, 2)
        self.assertIn("unknown journeys", cp.stderr)

    def test_refuses_undefined_human_result(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "h.json"
            f.write_text(json.dumps({"results": {"invented": True}}))
            cp = run("--confirm-disposable", "--aibox", "/bin/true", "--output", f"{d}/out", "--human-evidence", str(f))
            self.assertEqual(cp.returncode, 2)
            self.assertIn("human", cp.stderr)

    def test_run_host_script_refuses_other_targets(self):
        cp = subprocess.run(["bash", str(Path(__file__).resolve().parents[1] / "run-host.sh"), "debian-12-amd64", "--output", "/tmp/never-written-v113b"], capture_output=True, text=True, timeout=60)
        self.assertEqual(cp.returncode, 2)
        self.assertFalse(Path("/tmp/never-written-v113b").exists())


if __name__ == "__main__":
    unittest.main()
