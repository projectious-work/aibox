"""Journey-level unit tests: the journeys run against a product that does nothing (exit 3). Every journey must fail
through its checks (never through a harness exception) and name its missing inputs; no journey may pass by default,
except the contract-only J-TW-01."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
FAST = ["J-TW-02", "J-TW-04", "J-TW-06", "J-TW-10", "J-TW-16", "J-TW-17", "J-TW-18", "J-TW-19", "J-TW-20", "J-TW-21", "J-TW-22"]


class DeadProduct(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        exe = d / "x"
        exe.write_text("#!/bin/sh\nexit 3\n")
        exe.chmod(0o755)
        cls.ev = d / "ev"
        args = [str(SUITE / "run.sh"), *(a for p in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status", "aibox-harness") for a in (f"--{p}", str(exe))),
                "--evidence", str(cls.ev), "--work-dir", str(d)]
        for j in FAST:
            args += ["--journey", j]
        cls.cp = subprocess.run(args, capture_output=True, text=True, timeout=900)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def records(self):
        return {j: json.loads((self.ev / "journeys" / f"{j}.json").read_text()) for j in FAST}

    ev = None

    def test_exit_is_failure_not_infrastructure(self):
        self.assertEqual(self.cp.returncode, 1, self.cp.stderr[-800:])

    def test_no_harness_exception(self):
        for j, rec in self.records().items():
            self.assertFalse(rec.get("harnessError"), f"{j}: {[f for f in rec['failures'] if f['check'] == 'harness exception'][:1]}")

    def test_every_journey_fails(self):
        for j, rec in self.records().items():
            self.assertEqual(rec["outcome"], "failed", j)

    def test_summary_written_and_partial(self):
        s = json.loads((self.ev / "summary.json").read_text())
        self.assertTrue(s["partial"])
        self.assertEqual(s["counts"]["passed"], 0)
        self.assertIn("J-TW-16", (self.ev / "summary.txt").read_text())


class TmuxGuard(unittest.TestCase):
    def test_wrong_tmux_version_is_missing_input(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            fake = d / "tmux"
            fake.write_text("#!/bin/sh\necho 'tmux 3.4'\n")
            fake.chmod(0o755)
            exe = d / "x"
            exe.write_text("#!/bin/sh\nexit 3\n")
            exe.chmod(0o755)
            args = [str(SUITE / "run.sh"), *(a for p in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status", "aibox-harness") for a in (f"--{p}", str(exe))),
                    "--evidence", str(d / "ev"), "--work-dir", str(d), "--tmux", str(fake), "--journey", "J-TW-13", "--journey", "J-TW-14", "--journey", "J-TW-15"]
            cp = subprocess.run(args, capture_output=True, text=True, timeout=300)
            self.assertEqual(cp.returncode, 1)
            for j in ("J-TW-13", "J-TW-14", "J-TW-15"):
                rec = json.loads((d / "ev" / "journeys" / f"{j}.json").read_text())
                self.assertEqual(rec["outcome"], "failed")
                self.assertTrue(any("missing input: tmux 3.5a" in f["check"] for f in rec["failures"]), j)


if __name__ == "__main__":
    unittest.main()
