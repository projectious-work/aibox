"""J-CT-04 before and after the first host run: the branch and env-var status depend on the evidence files."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from . import support
from .test_host import make_t  # noqa: F401
from .test_journeys import Base
from v107 import docs, journeys_docs as jd
from v107.canary import CanarySet
from v107.contract import CONTRACT
from v107.evidence import EvidenceWriter
from v107.framework import RunContext, T

CARD = "## Review card\n\n| Field | Value |\n|---|---|\n| `mode` | buildkit (branch A) |\n\n"


def page(body: str) -> docs.Page:
    return docs.parse("# t\n\n" + CARD + "## Risk\n\n" + body + "\n")


def tobj() -> T:
    cs = CanarySet()
    return T(RunContext("", "/tmp", cs, EvidenceWriter(cs), CONTRACT.repo), "J-CT-04")


class BranchStateTests(unittest.TestCase):
    def check(self, body, probe):
        t = tobj()
        branch = jd.check_branch_state(t, page(body), probe)
        return branch, t.failures

    def test_before_the_host_run_pending_is_correct(self):
        branch, fails = self.check("The selected branch is not yet recorded; the host run decides it (buildkit-probe.json).", None)
        self.assertEqual((branch, fails), (None, []))

    def test_before_the_host_run_a_claim_fails(self):
        for body in ("Selected branch A. The host run is pending.", "Branch B is selected. Not yet recorded by the host run."):
            self.assertTrue(self.check(body, None)[1], body)

    def test_before_the_host_run_silence_fails(self):
        self.assertTrue(self.check("Build-time secrets.", None)[1])

    def test_the_card_cell_never_counts(self):
        t = tobj()
        self.assertTrue(jd.selected_branch(page("x")) is None)
        self.assertEqual(t.failures, [])

    def test_with_the_file_the_page_must_match(self):
        self.assertEqual(self.check("Selected branch A.", {"selectedBranch": "A"}), ("A", []))
        self.assertEqual(self.check("Selected branch: B.", {"selectedBranch": "B"}), ("B", []))
        self.assertTrue(self.check("Selected branch B.", {"selectedBranch": "A"})[1])
        self.assertTrue(self.check("The selected branch is not yet recorded; host run.", {"selectedBranch": "A"})[1])

    def test_probe_invalid_selects_neither_and_says_it_is_repeated(self):
        self.assertEqual(self.check("No branch is selected; the probe is repeated.", {"selectedBranch": "probe_invalid"}), (None, []))
        self.assertTrue(self.check("Selected branch A.", {"selectedBranch": "probe_invalid"})[1])
        self.assertTrue(self.check("No branch is selected.", {"selectedBranch": "probe_invalid"})[1])


def git(repo, *args):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(repo)}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.invalid", *args], cwd=repo, env=env,
                          check=True, capture_output=True, text=True).stdout.strip()


class EvidenceDiscoveryTests(unittest.TestCase):
    def make(self, d):
        repo = Path(d)
        git(repo, "init", "-q")
        git(repo, "commit", "-q", "--allow-empty", "-m", "c1")
        return repo

    def evidence(self, repo, sha, probe=None, summary=None):
        d = repo / "evidence" / "v1" / f"V1-07-{sha[:12]}"
        d.mkdir(parents=True, exist_ok=True)
        if probe:
            (d / "buildkit-probe.json").write_text(json.dumps(probe))
        if summary:
            (d / "summary.json").write_text(json.dumps(summary))

    def test_evidence_of_an_ancestor_is_found_after_later_commits(self):
        with tempfile.TemporaryDirectory() as d:
            repo = self.make(d)
            c1 = git(repo, "rev-parse", "HEAD")
            self.assertIsNone(jd.probe_file(repo))
            git(repo, "commit", "-q", "--allow-empty", "-m", "evidence only")
            self.evidence(repo, c1, {"selectedBranch": "A"}, {"envVarStatus": "manual"})
            git(repo, "commit", "-q", "--allow-empty", "-m", "c3")
            self.assertEqual(jd.probe_file(repo), {"selectedBranch": "A"})
            self.assertEqual(jd.host_summary(repo)["envVarStatus"], "manual")

    def test_a_commit_that_is_not_an_ancestor_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            repo = self.make(d)
            git(repo, "checkout", "-q", "-b", "side")
            git(repo, "commit", "-q", "--allow-empty", "-m", "side")
            side = git(repo, "rev-parse", "HEAD")
            git(repo, "checkout", "-q", "-")
            git(repo, "commit", "-q", "--allow-empty", "-m", "main2")
            self.evidence(repo, side, {"selectedBranch": "B"})
            self.evidence(repo, "0123456789abcdef", {"selectedBranch": "B"})       # unknown commit
            self.assertIsNone(jd.probe_file(repo))

    def test_the_newest_run_wins_and_a_dir_without_host_evidence_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            repo = self.make(d)
            c1 = git(repo, "rev-parse", "HEAD")
            git(repo, "commit", "-q", "--allow-empty", "-m", "c2")
            c2 = git(repo, "rev-parse", "HEAD")
            git(repo, "commit", "-q", "--allow-empty", "-m", "c3")
            self.evidence(repo, c1, {"selectedBranch": "A"}, {"envVarStatus": "qualified"})
            self.evidence(repo, c2, {"selectedBranch": "B"}, {"envVarStatus": "manual"})
            self.assertEqual(jd.probe_file(repo), {"selectedBranch": "B"})
            self.assertEqual(jd.host_summary(repo)["envVarStatus"], "manual")
            (repo / "evidence" / "v1" / f"V1-07-{c2[:12]}" / "buildkit-probe.json").unlink()
            (repo / "evidence" / "v1" / f"V1-07-{c2[:12]}" / "summary.json").write_text("{}")
            self.assertEqual(jd.probe_file(repo), {"selectedBranch": "A"})
            self.assertEqual(jd.host_summary(repo)["envVarStatus"], "qualified")


class EnvStatusStateTests(Base):
    def repo_with(self, name, edit=None, summary=None):
        repo = support.build_repo(self.tmp / name)
        if edit:
            edit(repo)
        if summary is not None:
            head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            d = repo / "evidence" / "v1" / f"V1-07-{head[:12]}"
            d.mkdir(parents=True)
            (d / "summary.json").write_text(json.dumps(summary))
        return repo

    def env_fails(self, repo):
        r = self.run_j("J-CT-04", repo=repo)
        return [f for f in r["failures"] if "env-var" in f["case"] and "built" not in f["case"]]

    def test_pending_status_is_accepted_before_the_host_run(self):
        def edit(repo):
            p = repo / CONTRACT.modes["env-var"]["recipePath"]
            p.write_text(p.read_text().replace("Status: manual.", "The status is pending the host run."))
            idx = repo / "docs-site/content/docs/credentials/_index.md"
            idx.write_text(idx.read_text().replace("| manual |", "| pending the host run |"))
        self.assertEqual(self.env_fails(self.repo_with("env-pending", edit)), [])

    def test_no_statement_at_all_fails_before_the_host_run(self):
        def edit(repo):
            p = repo / CONTRACT.modes["env-var"]["recipePath"]
            p.write_text(p.read_text().replace("Status: manual.", "").replace("manual native workflow", "native workflow"))
            idx = repo / "docs-site/content/docs/credentials/_index.md"
            idx.write_text(idx.read_text().replace("| manual |", "| open |"))
        self.assertTrue(self.env_fails(self.repo_with("env-silent", edit)))

    def test_the_recorded_status_must_match_after_the_host_run(self):
        ok = self.env_fails(self.repo_with("env-known-ok", summary={"envVarStatus": "manual"}))
        bad = self.env_fails(self.repo_with("env-known-bad", summary={"envVarStatus": "qualified"}))
        self.assertEqual(ok, [])
        self.assertTrue(bad)

    def test_buildkit_page_before_and_after_the_probe(self):
        r = self.run_j("J-CT-04")
        self.assertEqual([f for f in r["failures"] if "selected branch" in f["case"]], [])
        repo = self.repo_with("bk-after")
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        d = repo / "evidence" / "v1" / f"V1-07-{head[:12]}"
        d.mkdir(parents=True)
        (d / "buildkit-probe.json").write_text('{"selectedBranch": "A"}')
        r = self.run_j("J-CT-04", repo=repo)
        self.assertTrue([f for f in r["failures"] if "selected branch" in f["case"]])    # the page still says "not yet recorded"


if __name__ == "__main__":
    unittest.main()
