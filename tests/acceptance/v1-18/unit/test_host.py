"""The host verifier shows each kind of check able to fail: its own selftest runs the three journeys against fixtures (good run passes, every
planted defect fails the check it belongs to, an empty journey fails, the evidence schema refuses what it must)."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "scripts" / "verify-v1-18-host.py"


class HostSelftest(unittest.TestCase):
    def test_selftest_passes(self):
        cp = subprocess.run([sys.executable, "-I", str(SCRIPT), "--selftest"], capture_output=True, text=True, timeout=600)
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn("selftest ok", cp.stdout)

    def test_refusals(self):
        for argv in ([], ["--aibox", "/bin/true", "--output", "/x/new"], ["--confirm-disposable", "--output", "relative", "--aibox", "/bin/true"],
                     ["--confirm-disposable", "--allow-root", "--aibox", "/bin/true", "--output", "/nonexistent-new-dir", "--journey", "J-RV-01"]):
            cp = subprocess.run([sys.executable, "-I", str(SCRIPT), *argv], capture_output=True, text=True, timeout=60)
            self.assertEqual(cp.returncode, 2, (argv, cp.stdout + cp.stderr))

    def test_run_host_script_needs_the_target_and_an_absolute_new_output(self):
        sh = REPO / "tests/acceptance/v1-18/run-host.sh"
        for argv in ([], ["debian-13-arm64", "--output", "/x/new"], ["debian-13-amd64"], ["debian-13-amd64", "--output", "rel"]):
            cp = subprocess.run(["bash", str(sh), *argv], capture_output=True, text=True, timeout=60)
            self.assertEqual(cp.returncode, 2, (argv, cp.stderr))


if __name__ == "__main__":
    unittest.main()
