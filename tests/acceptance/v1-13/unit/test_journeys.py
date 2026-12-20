"""Journey-level unit tests: the journeys run against products that do nothing (exit 3). Every selected journey must fail through
its checks (never through a harness exception) and no journey may pass by default. The slow journeys (J-PV-13, 16, 18, 19, 21 wait on
real time or build the site) are left to the full run."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
PRODUCTS = ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server")
# J-PV-11 (Vim configuration, installer) and J-PV-22 (roadmap, examples, documents) have no product executable in them: a dead product does not fail it.
PRODUCT_FREE = {"J-PV-11", "J-PV-22"}
FAST = ["J-PV-02", "J-PV-03", "J-PV-04", "J-PV-05", "J-PV-06", "J-PV-07", "J-PV-08", "J-PV-09", "J-PV-10", "J-PV-11", "J-PV-12", "J-PV-14", "J-PV-15", "J-PV-17", "J-PV-20", "J-PV-22", "J-PV-23"]


def args_for(d: Path, exe: Path, extra: list[str]) -> list[str]:
    return [str(SUITE / "run.sh"), *(a for p in PRODUCTS for a in (f"--{p}", str(exe))), "--evidence", str(d / "ev"), "--work-dir", str(d), "--jobs", "2", *extra]


class DeadProduct(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        exe = d / "x"
        exe.write_text("#!/bin/sh\nexit 3\n")
        exe.chmod(0o755)
        cls.ev = d / "ev"
        cls.cp = subprocess.run(args_for(d, exe, [a for j in FAST for a in ("--journey", j)]), capture_output=True, text=True, timeout=1800)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def records(self):
        return {j: json.loads((self.ev / "journeys" / f"{j}.json").read_text()) for j in FAST}

    def test_exit_is_failure_not_infrastructure(self):
        self.assertEqual(self.cp.returncode, 1, self.cp.stderr[-800:])

    def test_no_harness_exception(self):
        for j, rec in self.records().items():
            self.assertFalse(rec.get("harnessError"), f"{j}: {[f for f in rec['failures'] if f['check'] == 'harness exception'][:1]}")

    def test_every_journey_fails_through_a_check(self):
        for j, rec in self.records().items():
            if j in PRODUCT_FREE:
                continue
            self.assertEqual(rec["outcome"], "failed", j)
            self.assertGreaterEqual(rec["checksFailed"], 1, j)

    def test_no_journey_passes_vacuously(self):
        for j, rec in self.records().items():
            self.assertGreaterEqual(rec["checksPassed"] + rec["checksFailed"], 1, j)

    def test_summary_is_partial_and_lists_unselected_journeys_as_not_run(self):
        s = json.loads((self.ev / "summary.json").read_text())
        self.assertTrue(s["partial"])
        self.assertEqual(s["counts"]["failed"], len(FAST) - len(PRODUCT_FREE & set(FAST)))
        self.assertEqual(s["counts"]["not_run"], 23 - len(FAST))
        self.assertIn("J-PV-12", (self.ev / "summary.txt").read_text())


class Usage(unittest.TestCase):
    def test_missing_product_is_infrastructure_error(self):
        with tempfile.TemporaryDirectory() as d:
            cp = subprocess.run([str(SUITE / "run.sh"), "--evidence", d + "/ev"], capture_output=True, text=True, timeout=120)
            self.assertEqual(cp.returncode, 2, cp.stderr)
            self.assertIn("missing input", cp.stderr)

    def test_host_journey_cannot_be_selected_offline(self):
        with tempfile.TemporaryDirectory() as d:
            x = Path(d) / "x"
            x.write_text("#!/bin/sh\nexit 3\n")
            x.chmod(0o755)
            cp = subprocess.run(args_for(Path(d), x, ["--journey", "J-PV-31"]), capture_output=True, text=True, timeout=120)
            self.assertEqual(cp.returncode, 2, cp.stderr)
            self.assertIn("host journeys", cp.stderr)

    def test_list_names_every_journey(self):
        cp = subprocess.run([str(SUITE / "run.sh"), "--list"], capture_output=True, text=True, timeout=60)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        for n in list(range(1, 24)) + list(range(30, 39)):
            self.assertIn(f"J-PV-{n:02d}", cp.stdout)


if __name__ == "__main__":
    unittest.main()
