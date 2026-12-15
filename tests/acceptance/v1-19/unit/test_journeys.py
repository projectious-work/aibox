"""The suite against fakes: the correct fakes pass, and every planted fault fails the journey that owns it."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from unit import support as S  # noqa: E402

# fault of the fake checker -> (journeys of which at least one must fail, description)
CHECKER_FAULTS = {
    "guard_passes_unknown_schema": (("J-DM-08",), "the guard passes a manifest of an unknown schema version"),
    "archive_ignores_tamper": (("J-DM-07",), "the archive check does not see an altered archive"),
    "migrate_leaks_withdrawn": (("J-DM-03", "J-DM-14"), "a withdrawn entry stays visible to a legacy client"),
    "menu_shows_hidden": (("J-DM-06",), "the dropdown lists a hidden entry"),
    "nav_never_falls_back": (("J-DM-09",), "navigation never falls back to the line page"),
    "match_runs_binary": (("J-DM-05",), "match executes the binary"),
    "candidate_id_ignores_binary": (("J-DM-04",), "the candidate id ignores a binary digest"),
    "release_order_ignored": (("J-DM-02", "J-DM-03"), "release order is not checked"),
    "guard_ignores_modes": (("J-DM-08",), "the guard ignores a file mode change"),
    "guard_exit_zero_on_fail": (("J-DM-08",), "the guard exits 0 on a failing verdict"),
    "tree_digest_counts_stamp": (("J-DM-04",), "the tree digest counts the root stamp"),
    "releases_page_lists_withdrawn": (("J-DM-14",), "the All releases page lists a withdrawn entry"),
}
DEPLOY_FAULTS = {
    "force_push": (("J-DM-10",), "the deploy pushes with force"),
    "force_fetch": (("J-DM-10",), "the deploy moves the local branch with a forced fetch"),
    "no_dirty_check": (("J-DM-10", "J-DM-11"), "a dirty worktree is deployed"),
    "wrong_tree_ok": (("J-DM-10", "J-DM-11"), "the tree of the record is not checked"),
    "skip_guard": (("J-DM-10",), "the guard is skipped"),
    "rewrite_archive": (("J-DM-10",), "a repeated version rewrites its archive"),
    "dry_run_pushes": (("J-DM-10",), "--dry-run pushes"),
}
AIBOX_FAULTS = {"mcp_differs": (("J-DM-05",), "MCP and CLI results differ")}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="v119-unit-", dir=os.environ.get("TMPDIR", "/tmp")))
        os.chmod(cls.root, 0o755)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def go(self, name, dm=(), aibox=(), deploy=(), journeys=()):
        d = self.root / name
        d.mkdir()
        repo, _, lts0 = S.build_repo(d / "repo", deploy_mutations=deploy)
        return S.run_suite(d, repo, lts0, dm, aibox, journeys)


class Baseline(Base):
    def test_correct_fakes_pass_every_journey(self):
        rc, summary, ev, cp = self.go("base")
        self.assertEqual(S.failed_journeys(summary), [], cp.stderr[-3000:])
        self.assertEqual(rc, 0)
        self.assertEqual(len(summary["journeys"]), 14)

    def test_selftest_gate_mode_is_recorded_and_not_a_gate_run(self):
        rc, summary, ev, cp = self.go("selftest", journeys=("J-DM-09",))
        self.assertIn("SELFTEST GATE MODE", cp.stderr)
        self.assertEqual(summary["gateMode"], "selftest")


class Faults(Base):
    def check(self, name, faults, kind):
        journeys, why = faults[name]
        kw = {kind: (name,)}
        rc, summary, ev, cp = self.go(name, journeys=journeys, **kw)
        failed = S.failed_journeys(summary)
        self.assertTrue(set(journeys) & set(failed), f"{why}: the suite did not notice it ({failed}) {cp.stderr[-1500:]}")
        self.assertNotEqual(rc, 0)


def _add(cls_name, faults, kind):
    for name in faults:
        setattr(Faults, f"test_{kind}_{name}", lambda self, n=name: self.check(n, faults, kind))


_add("Faults", CHECKER_FAULTS, "dm")
_add("Faults", DEPLOY_FAULTS, "deploy")
_add("Faults", AIBOX_FAULTS, "aibox")


class MissingInputs(Base):
    def test_no_product_fails_with_missing_input(self):
        import subprocess
        cp = subprocess.run([str(S.SUITE / "run.sh"), "--evidence", str(self.root / "ev-none")], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)
        self.assertIn("missing input", cp.stderr + cp.stdout)

    def test_missing_gate_inputs_never_pass_j10_j11(self):
        d = self.root / "nogate"
        d.mkdir()
        repo, _, lts0 = S.build_repo(d / "repo")
        rc, summary, ev, cp = S.run_suite(d, repo, lts0, journeys=("J-DM-10", "J-DM-11"), selftest=False)
        self.assertNotEqual(rc, 0)
        self.assertEqual(S.failed_journeys(summary), ["J-DM-10", "J-DM-11"])
        self.assertIn("missing input", cp.stderr + cp.stdout)


if __name__ == "__main__":
    unittest.main()
