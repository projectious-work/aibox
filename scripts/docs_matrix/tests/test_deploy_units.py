"""Units of the deployment that need neither Hugo nor a remote (round 2 O6).
Run: python3 -B -m unittest scripts.docs_matrix.tests.test_deploy_units"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from docs_matrix import deploy, testkit  # noqa: E402


class ClearArea(unittest.TestCase):
    def stage(self, files):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        for rel in files:
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text("x\n")
        subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
        return d

    FILES = ["index.html", "stale-section/index.html", "stale-root-file.txt", "v0.x/v0.35.6/index.html", "v1.x/index.html",
             "v1.x/v1.1.0-alpha.1/index.html", "releases.json", "releases/index.html", ".nojekyll"]

    def present(self, d):
        return sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file() and ".git" not in p.relative_to(d).parts)

    def test_the_v0_root_loses_its_old_files_and_nothing_else(self):
        m = testkit.initial_manifest()
        d = self.stage(self.FILES)
        deploy.clear_area(d, m, "v0.x")
        self.assertEqual(self.present(d), sorted(["v0.x/v0.35.6/index.html", "v1.x/index.html", "v1.x/v1.1.0-alpha.1/index.html", "releases.json",
                                                  "releases/index.html", ".nojekyll"]))

    def test_the_v1_root_loses_its_old_files_and_keeps_archives_and_the_v0_root(self):
        m = testkit.initial_manifest()
        d = self.stage(self.FILES)
        deploy.clear_area(d, m, "v1.x")
        self.assertEqual(self.present(d), sorted(["index.html", "stale-section/index.html", "stale-root-file.txt", "v0.x/v0.35.6/index.html",
                                                  "v1.x/v1.1.0-alpha.1/index.html", "releases.json", "releases/index.html", ".nojekyll"]))


if __name__ == "__main__":
    unittest.main()
