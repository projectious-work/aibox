"""Journey-level unit tests: the journeys run against products that do nothing (exit 3). Every selected journey must fail through
its checks (never through a harness exception) and no journey may pass by default, except those that read only the contract
(J-TH-06, the contrast journey, which uses no product)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
PRODUCTS = ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status", "aibox-harness", "aibox-theme")
FAST = ["J-TH-04", "J-TH-05", "J-TH-07", "J-TH-08", "J-TH-09", "J-TH-10", "J-TH-11", "J-TH-12", "J-TH-15", "J-TH-16", "J-TH-18", "J-TH-19", "J-TH-21", "J-TH-22", "J-TH-23"]
CONTRACT_ONLY = ["J-TH-06"]


def args_for(d: Path, exe: Path, extra: list[str]) -> list[str]:
    return [str(SUITE / "run.sh"), *(a for p in PRODUCTS for a in (f"--{p}", str(exe))), "--evidence", str(d / "ev"), "--work-dir", str(d), *extra]


class DeadProduct(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        exe = d / "x"
        exe.write_text("#!/bin/sh\nexit 3\n")
        exe.chmod(0o755)
        cls.ev = d / "ev"
        extra = [a for j in FAST + CONTRACT_ONLY for a in ("--journey", j)]
        cls.cp = subprocess.run(args_for(d, exe, extra), capture_output=True, text=True, timeout=1800)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def records(self):
        return {j: json.loads((self.ev / "journeys" / f"{j}.json").read_text()) for j in FAST + CONTRACT_ONLY}

    def test_exit_is_failure_not_infrastructure(self):
        self.assertEqual(self.cp.returncode, 1, self.cp.stderr[-800:])

    def test_no_harness_exception(self):
        for j, rec in self.records().items():
            self.assertFalse(rec.get("harnessError"), f"{j}: {[f for f in rec['failures'] if f['check'] == 'harness exception'][:1]}")

    def test_every_product_journey_fails(self):
        for j, rec in self.records().items():
            if j not in CONTRACT_ONLY:
                self.assertEqual(rec["outcome"], "failed", j)

    def test_contract_only_journey_passes_without_a_product(self):
        self.assertEqual(self.records()["J-TH-06"]["outcome"], "passed")

    def test_summary_is_partial(self):
        s = json.loads((self.ev / "summary.json").read_text())
        self.assertTrue(s["partial"])
        self.assertEqual(s["counts"]["failed"], len(FAST))
        self.assertIn("J-TH-16", (self.ev / "summary.txt").read_text())


class Refusals(unittest.TestCase):
    def test_missing_theme_executable_is_infrastructure(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            exe = d / "x"
            exe.write_text("#!/bin/sh\nexit 3\n")
            exe.chmod(0o755)
            a = [str(SUITE / "run.sh"), *(x for p in PRODUCTS[:-1] for x in (f"--{p}", str(exe))), "--evidence", str(d / "ev")]
            cp = subprocess.run(a, capture_output=True, text=True, timeout=120)
            self.assertEqual(cp.returncode, 2)
            self.assertIn("missing input: --aibox-theme", cp.stderr)

    def test_unknown_journey_is_infrastructure(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            exe = d / "x"
            exe.write_text("#!/bin/sh\nexit 3\n")
            exe.chmod(0o755)
            cp = subprocess.run(args_for(d, exe, ["--journey", "J-TH-30"]), capture_output=True, text=True, timeout=120)
            self.assertEqual(cp.returncode, 2)

    def test_wrong_tmux_version_is_missing_input(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            fake = d / "tmux"
            fake.write_text("#!/bin/sh\necho 'tmux 3.4'\n")
            fake.chmod(0o755)
            exe = d / "x"
            exe.write_text("#!/bin/sh\nexit 3\n")
            exe.chmod(0o755)
            cp = subprocess.run(args_for(d, exe, ["--tmux", str(fake), "--journey", "J-TH-21", "--journey", "J-TH-22", "--journey", "J-TH-23"]), capture_output=True, text=True, timeout=300)
            self.assertEqual(cp.returncode, 1)
            for j in ("J-TH-21", "J-TH-22", "J-TH-23"):
                rec = json.loads((d / "ev" / "journeys" / f"{j}.json").read_text())
                self.assertEqual(rec["outcome"], "failed")
                self.assertTrue(any("missing input: tmux 3.5a" in f["check"] for f in rec["failures"]), j)


if __name__ == "__main__":
    unittest.main()
