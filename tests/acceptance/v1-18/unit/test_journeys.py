"""The journeys against stand-ins: a product that does nothing makes every journey fail through checks (never through a harness error),
and a stand-in that implements one command shows the passing path of J-RV-07 and that a wrong answer fails it."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
REPO = HERE.parent.parent.parent


def runner(binary: str, journeys: list[str], env: dict | None = None) -> tuple[int, dict, str]:
    with tempfile.TemporaryDirectory(prefix="rvunit") as d:
        ev = Path(d) / "ev"
        cp = subprocess.run([sys.executable, "-I", str(HERE / "runner.py"), "--aibox-review", binary, "--aibox-review-release", binary, "--repo", str(REPO),
                             "--evidence", str(ev), "--jobs", "2", *[a for j in journeys for a in ("--journey", j)]],
                            capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": d, "LANG": "C.UTF-8", **(env or {})}, timeout=1500)
        recs = {}
        for p in (ev / "journeys").glob("*.json"):
            recs[p.stem] = json.loads(p.read_text())
        return cp.returncode, recs, cp.stdout + cp.stderr


class Stubs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="rvstub"))
        os.chmod(cls.dir, 0o755)
        cls.dead = cls.dir / "dead"
        cls.dead.write_text("#!/bin/sh\necho dead >&2\nexit 70\n")
        cls.stub = cls.dir / "stub"
        cls.stub.write_text(f"#!{sys.executable} -I\nimport os,runpy,sys\nos.environ['STUB_REPO']={str(REPO)!r}\nsys.argv[0]={str(HERE / 'unit/stub_review.py')!r}\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
        cls.bad = cls.dir / "bad"
        cls.bad.write_text(f"#!{sys.executable} -I\nimport os,runpy,sys\nos.environ['STUB_REPO']={str(REPO)!r}\nos.environ['STUB_BROKEN']='1'\nsys.argv[0]={str(HERE / 'unit/stub_review.py')!r}\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
        for p in (cls.dead, cls.stub, cls.bad):
            p.chmod(0o755)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_a_dead_product_fails_every_product_journey_through_checks(self):
        ids = ["J-RV-02", "J-RV-03", "J-RV-04", "J-RV-05", "J-RV-06", "J-RV-07", "J-RV-08", "J-RV-09", "J-RV-10", "J-RV-11", "J-RV-12", "J-RV-13", "J-RV-14"]
        code, recs, out = runner(str(self.dead), ids)
        self.assertNotEqual(code, 0, "a dead product must not pass")
        for jid in ids:
            rec = recs[jid]
            failures = rec["failures"]
            self.assertTrue(failures, f"{jid} must fail")
            self.assertFalse([f for f in failures if f["check"] == "harness exception"], f"{jid} raised a harness exception: {failures[:1]}")

    def test_the_classifier_journey_passes_with_a_correct_stand_in_and_fails_with_a_wrong_one(self):
        code, recs, out = runner(str(self.stub), ["J-RV-07"])
        rec = recs["J-RV-07"]
        # the stand-in implements only `classify`; the journey checks no other command, so its only failures can be that exit-70 tools were not started
        self.assertEqual(rec["failures"], [], out[-2000:])
        code, recs, out = runner(str(self.bad), ["J-RV-07"])
        self.assertTrue(recs["J-RV-07"]["failures"], "a wrong class must fail the journey")

    def test_without_the_binary_the_run_is_an_infrastructure_error(self):
        cp = subprocess.run([sys.executable, "-I", str(HERE / "runner.py"), "--repo", str(REPO), "--evidence", "/nonexistent-ev"], capture_output=True, text=True, timeout=120)
        self.assertEqual(cp.returncode, 2, cp.stdout + cp.stderr)


if __name__ == "__main__":
    unittest.main()
