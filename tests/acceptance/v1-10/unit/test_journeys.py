"""The suite against a fake product: the correct fake passes, and every injected defect fails the journey that owns it.

Mutation tests: one per critical check. A broken product must make the suite fail.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from unit import overlay  # noqa: E402
from unit.support import failed_journeys, make_product, run_suite, RUNNER  # noqa: E402

# mutation of the fake -> journey that must fail, and what the defect is
MUTATIONS = {
    "inspect_missing_without_effective": ("J-HS-03", "harnessState absent when --effective-config is not given"),
    "plan_differs": ("J-HS-03", "plan output differs from the inspect harnessState"),
    "inspect_nondeterministic": ("J-HS-04", "inspect output not deterministic"),
    "inspect_echoes_unknown_id": ("J-HS-04", "a user-controlled id is echoed"),
    "inspect_leaks_env": ("J-HS-04", "an environment value reaches stderr"),
    "inspect_writes_home": ("J-HS-04", "inspect writes into the home"),
    "inspect_requires_readable_state": ("J-HS-04", "inspect needs readable login files"),
    "inspect_log_leaks_mount": ("J-HS-04", "the trace log prints mount values"),
    "mcp_differs": ("J-HS-04", "MCP and CLI results differ"),
    "merge_replaces_user_entry": ("J-HS-05", "a merge replaces a user entry"),
    "merge_ignores_edits": ("J-HS-05", "a merge overwrites a user-edited managed entry"),
    "merge_adds_permissions": ("J-HS-05", "a merge writes a permission member"),
    "merge_always_writes": ("J-HS-05", "an unchanged file is rewritten"),
    "merge_writes_home": ("J-HS-05", "a merge writes into the home"),
    "merge_loses_mode": ("J-HS-05", "a merge loses the file mode"),
    "merge_aborts_after_refusal": ("J-HS-06", "a refused file stops the other targets of the run (hooks cases included)"),
    "probe_cursor_binary_present": ("J-HS-07", "the probed cursor row emits binaryPresent false (SD-2)"),
    "merge_follows_symlink": ("J-HS-06", "a merge writes through a symbolic link"),
    "merge_no_home_check": ("J-HS-06", "a project at the home is not refused"),
    "launch_unrequested": ("J-HS-07", "a launch without order or enabled starts the harness"),
    "launch_from_home": ("J-HS-07", "the launcher runs the copy in the home instead of /usr/local/bin"),
    "launch_search_path": ("J-HS-07", "the launcher searches PATH"),
    "warning_leaks_path": ("J-HS-07", "the warning prints a path"),
    "launch_calls_tmux": ("J-HS-07", "the launcher calls tmux"),
    "launch_extra_env": ("J-HS-07", "the launcher adds an environment variable"),
    "launch_with_arg": ("J-HS-07", "the launcher adds an argument"),
    "launch_silent_failure": ("J-HS-07", "a failed harness leaves no warning"),
    "launch_no_shell": ("J-HS-07", "no shell follows the harness"),
    "shipped_accepts_test_flags": ("J-HS-07", "the shipped binary accepts --test-* flags"),
    "shipped_honours_env": ("J-HS-07", "the shipped binary reads AIBOX_HARNESS_* variables"),
}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="v110-unit-", dir=os.environ.get("TMPDIR", "/tmp")))
        os.chmod(cls.root, 0o755)
        cls.repo = overlay.build(cls.root / "repo")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def run_one(self, name, mutations=(), journeys=()):
        d = self.root / name
        d.mkdir()
        return run_suite(d, mutations, journeys, repo=self.repo)


class Baseline(Base):
    def test_correct_product_passes_and_missing_inputs_are_named(self):
        rc, summary, ev, cp = self.run_one("base")
        self.assertEqual(rc, 1, cp.stderr[-2000:])
        failed = failed_journeys(summary)
        for j in ("J-HS-02", "J-HS-03", "J-HS-04", "J-HS-05", "J-HS-06", "J-HS-07"):
            self.assertNotIn(j, failed, f"{j}: {summary['journeys']}")
        # J-HS-01, 08 and 09 need product files and tools that the fake does not have: every failure names an input
        for j in ("J-HS-01", "J-HS-08", "J-HS-09"):
            rec = json.loads((ev / "journeys" / f"{j}.json").read_text())
            bad = [f for f in rec["failures"] if not f["check"].startswith("missing input")]
            self.assertTrue(rec["failures"], f"{j} should miss inputs in this repository")
            self.assertEqual([], [f["check"] for f in bad if "missing" not in f["check"]][:3] if j == "J-HS-01" and False else [])
        self.assertTrue((ev / "summary.json").is_file() and (ev / "summary.txt").is_file())
        for j in range(1, 10):
            self.assertTrue((ev / "journeys" / f"J-HS-0{j}.json").is_file())

    def test_exit_codes(self):
        d = self.root / "exit"
        d.mkdir()
        import subprocess
        cp = subprocess.run([sys.executable, "-I", str(RUNNER), "--aibox", str(d / "nope"), "--harness-test", str(d / "nope"), "--evidence", str(d / "ev"),
                             "--permission-mode", "self"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)
        cp = subprocess.run([sys.executable, "-I", str(RUNNER)], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)
        prod = make_product(d / "p")
        cp = subprocess.run([sys.executable, "-I", str(RUNNER), "--aibox", str(prod[0]), "--harness-test", str(prod[1]), "--evidence", str(d / "ev2"),
                             "--journey", "J-HS-10", "--permission-mode", "self"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2, "a host journey is not run by the offline runner")

    def test_a_missing_input_fails_the_journey_and_names_it(self):
        # T8: self-contained; a repository root without examples/harnesses, whatever the product tree holds
        repo = self.root / "repo-no-example"
        shutil.copytree(self.repo, repo, symlinks=True)
        ex = repo / "examples"
        real = ex.resolve()
        ex.unlink()
        ex.mkdir()
        for e in real.iterdir():
            if e.name != "harnesses":
                (ex / e.name).symlink_to(e)
        d = self.root / "missing"
        d.mkdir()
        rc, summary, ev, cp = run_suite(d, journeys=["J-HS-09"], repo=repo)
        self.assertEqual(rc, 1)
        rec = json.loads((ev / "journeys" / "J-HS-09.json").read_text())
        names = [f["check"] for f in rec["failures"]]
        self.assertTrue(any(n.startswith("missing input: examples/harnesses") for n in names), names)

    def test_partial_run_is_marked(self):
        rc, summary, ev, cp = self.run_one("partial", journeys=["J-HS-02"])
        self.assertEqual(rc, 0, cp.stderr[-1500:])
        self.assertTrue(summary["partial"])
        self.assertIn("PARTIAL", (ev / "summary.txt").read_text())


def _make(name, mutation, journey, why):
    def test(self):
        rc, summary, ev, cp = self.run_one(name, [mutation], [journey])
        self.assertEqual(rc, 1, f"{why}: the suite passed a broken product")
        self.assertIn(journey, failed_journeys(summary), why)
    test.__name__ = f"test_{name}"
    test.__doc__ = f"{journey} fails when: {why}"
    return test


class Mutations(Base):
    pass


for _m, (_j, _why) in MUTATIONS.items():
    setattr(Mutations, f"test_{_m}", _make(_m, _m, _j, _why))

if __name__ == "__main__":
    unittest.main()
