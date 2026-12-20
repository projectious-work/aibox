"""Self-tests of the V1-17 suite.  The stand-in product (standin/aibox-sidebar) is a correct product: every journey of the offline kinds
must pass against it.  Each defect named below, injected with SBSTANDIN_BREAK or into the stand-in repository, must make the journey in
the second column fail through its checks (never through a harness exception).  Run: python3 -m unittest tests/acceptance/v1-17/unit/test_selftest.py
(slow: it runs every journey several times; set SB17_JOBS to change the parallelism, at most 3)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
sys.path.insert(0, str(HERE))
import overlay  # noqa: E402

STANDIN = SUITE / "standin"
JOBS = str(min(3, int(os.environ.get("SB17_JOBS", "2"))))
# defect (SBSTANDIN_BREAK value or overlay defect) -> journeys that must fail
BREAKS = {
    "altered-golden": ["J-SB-01"], "idle-default": ["J-SB-02"], "metric-no-pins": ["J-SB-03"], "ingest-print": ["J-SB-04"], "leak": ["J-SB-04"],
    "ingest-block": ["J-SB-04"], "layout-no-clamp": ["J-SB-05"], "list-sidebar": ["J-SB-06"], "raw-message": ["J-SB-07"],
    "feature-metadata": ["J-SB-08"], "net": ["J-SB-09"], "snippet-collision": ["J-SB-10"], "docs-missing": ["J-SB-11"],
    "two-sidebars": ["J-SB-12"], "attn-write": ["J-SB-12"], "no-nocolor": ["J-SB-12"], "all-sessions": ["J-SB-13"], "no-u": ["J-SB-13"], "format-inject": ["J-SB-13"],
    "poll-fast": ["J-SB-14"], "no-autocollapse": ["J-SB-15"], "send-keys": ["J-SB-16"], "keys-extra": ["J-SB-16"],
    "refresh-age": ["J-SB-17"], "account-older-wins": ["J-SB-17"], "retention-all": ["J-SB-17"], "no-retention": ["J-SB-17"],
}
OVERLAY_DEFECTS = {"altered-golden", "feature-metadata", "snippet-collision", "docs-missing"}


def run_suite(td: Path, journeys, defect="", release_is_testbuild=False, extra=()):
    repo = overlay.build(td, defect if defect in OVERLAY_DEFECTS else "")
    go = overlay.fake_go(td)
    env = {**os.environ, "SB17_SELFTEST_NO_GENERATION": "1", "SB17_SELFTEST_NO_GATE": "1"}
    if defect and defect not in OVERLAY_DEFECTS:
        env["SBSTANDIN_BREAK"] = defect
    sb = STANDIN / "aibox-sidebar"
    rel = sb if release_is_testbuild else STANDIN / "aibox-sidebar-release"
    ev = td / "ev"
    args = [str(SUITE / "run.sh"), "--aibox-sidebar", str(sb), "--aibox-sidebar-release", str(rel), "--aibox", "/bin/true", "--aibox-tmux", str(STANDIN / "aibox-tmux"),
            "--aibox-agent-signal", str(STANDIN / "aibox-agent-signal"), "--repo", str(repo), "--evidence", str(ev), "--go", str(go), "--strace", str(STANDIN / "strace"),
            "--allow-exec", "python3", "--allow-exec", "env", "--jobs", JOBS, "--work-dir", str(td), *extra]
    for j in journeys:
        args += ["--journey", j]
    cp = subprocess.run(args, capture_output=True, text=True, env=env, timeout=3000)
    summ = json.loads((ev / "summary.json").read_text()) if (ev / "summary.json").exists() else {}
    recs = {p.stem: json.loads(p.read_text()) for p in (ev / "journeys").glob("*.json")}
    return cp, summ, recs


class Correct(unittest.TestCase):
    def test_every_offline_journey_passes_with_the_correct_stand_in(self):
        with tempfile.TemporaryDirectory(prefix="sb17-st-", ignore_cleanup_errors=True) as d:
            cp, summ, recs = run_suite(Path(d), [])
            fails = {j: [f["check"][:120] for f in r["failures"][:3]] for j, r in recs.items() if r["outcome"] != "passed"}
            # J-SB-01 needs `uv` with the packages of the checker and J-SB-10 the real aibox: those two sub-checks are reported, not hidden
            fails.pop("J-SB-01", None) if all("uv" in x or "check-sidebar" in x for x in fails.get("J-SB-01", [])) else None
            # J-SB-10 and J-SB-12 need the real aibox and aibox-tmux (a real session of the four layouts); the stand-in of aibox-tmux only reloads.
            # Their sub-checks end as "missing input", never as a pass; every other check of both journeys must pass with the stand-in.
            for j in ("J-SB-10", "J-SB-12"):
                if j in recs:
                    other = [f["check"] for f in recs[j]["failures"] if not f["check"].startswith("missing input")]
                    self.assertEqual(other, [], j)
                    self.assertTrue(any(f["check"].startswith("missing input") for f in recs[j]["failures"]), f"{j} must report its missing inputs")
            self.assertEqual({k: v for k, v in fails.items() if k not in ("J-SB-10", "J-SB-12")}, {}, cp.stderr[-1500:])
            self.assertEqual(summ["counts"]["not_run"], 3)


class Defects(unittest.TestCase):
    pass


def make(defect, journeys):
    def t(self):
        with tempfile.TemporaryDirectory(prefix="sb17-st-", ignore_cleanup_errors=True) as d:
            cp, summ, recs = run_suite(Path(d), journeys, defect)
            for j in journeys:
                self.assertEqual(recs[j]["outcome"], "failed", f"{defect} must fail {j}")
                self.assertFalse(any(f["check"] == "harness exception" for f in recs[j]["failures"]), f"{defect}/{j}: a harness exception instead of a failed check: {recs[j]['failures'][:1]}")
            self.assertEqual(cp.returncode, 1)
    return t


for _d, _js in BREAKS.items():
    setattr(Defects, "test_" + _d.replace("-", "_"), make(_d, _js))


class Runner(unittest.TestCase):
    def go(self, *a):
        with tempfile.TemporaryDirectory(prefix="sb17-st-", ignore_cleanup_errors=True) as d:
            return subprocess.run([str(SUITE / "run.sh"), "--evidence", str(Path(d) / "ev"), *a], capture_output=True, text=True, timeout=600)

    def test_unknown_journey_is_exit_2(self):
        self.assertEqual(self.go("--journey", "J-SB-99").returncode, 2)

    def test_host_journey_is_refused(self):
        self.assertEqual(self.go("--journey", "J-SB-18").returncode, 2)

    def test_missing_binary_fails_with_a_message_and_is_not_a_pass(self):
        with tempfile.TemporaryDirectory(prefix="sb17-st-", ignore_cleanup_errors=True) as d:
            ev = Path(d) / "ev"
            cp = subprocess.run([str(SUITE / "run.sh"), "--evidence", str(ev), "--journey", "J-SB-02"], capture_output=True, text=True)
            self.assertEqual(cp.returncode, 1)
            rec = json.loads((ev / "journeys/J-SB-02.json").read_text())
            self.assertEqual(rec["outcome"], "failed")
            self.assertIn("missing input: --aibox-sidebar", rec["failures"][0]["check"])
            s = json.loads((ev / "summary.json").read_text())
            self.assertEqual(s["passed"], [])
            self.assertIn("J-SB-02", s["failed"])
            self.assertEqual(sorted(s["not_run"]).count("J-SB-18"), 1)

    def test_release_build_that_reads_the_seams_fails_j08(self):
        with tempfile.TemporaryDirectory(prefix="sb17-st-", ignore_cleanup_errors=True) as d:
            cp, summ, recs = run_suite(Path(d), ["J-SB-08"], release_is_testbuild=True)
            self.assertEqual(recs["J-SB-08"]["outcome"], "failed")


class Host(unittest.TestCase):
    def test_host_selftest(self):
        cp = subprocess.run([sys.executable, str(SUITE.parent.parent.parent / "scripts/verify-v1-17-host.py"), "--selftest"], capture_output=True, text=True, timeout=900)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("selftest ok", cp.stdout)

    def test_host_refuses_unprepared(self):
        cp = subprocess.run([sys.executable, str(SUITE.parent.parent.parent / "scripts/verify-v1-17-host.py"), "--aibox", "/bin/true", "--output", "/tmp/never-v117", "--container", "x"],
                            capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)
        self.assertFalse(Path("/tmp/never-v117").exists())


if __name__ == "__main__":
    unittest.main()
