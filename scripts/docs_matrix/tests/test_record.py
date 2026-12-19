"""Round 2 O5: `docs-matrix candidate record` writes dist/candidate-<version>.json from the clean HEAD and refuses what it must.
Run: python3 -B scripts/docs_matrix/tests/test_record.py"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "scripts/docs-matrix"
VERSION = "v1.1.0-alpha.1"
JOURNEYS = [{"id": "inspect-minimal", "command": ["aibox", "inspect", "--project", "examples/minimal"], "page": "docs/guides/start/index.html", "project": "examples/minimal"}]


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], capture_output=True, text=True, check=True).stdout.strip()


class CandidateRecord(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / "release-notes").mkdir(parents=True)
        (self.repo / "docs-site").mkdir()
        (self.repo / "release-notes" / f"{VERSION}.md").write_text(f"# aibox {VERSION}\n")
        (self.repo / "docs-site/candidate-journeys.json").write_text(json.dumps(JOURNEYS))
        (self.repo / ".gitignore").write_text("dist/\n")
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.bin = Path(self.tmp.name) / "aibox-amd64"
        self.bin.write_bytes(b"binary one")
        self.arm = Path(self.tmp.name) / "aibox-arm64"
        self.arm.write_bytes(b"binary two")

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, *extra, binaries=None):
        args = ["--binary", f"linux/arm64={self.arm}", "--binary", f"linux/amd64={self.bin}"] if binaries is None else binaries
        return subprocess.run([sys.executable, "-B", str(TOOL), "candidate", "record", "--version", VERSION, "--repo", str(self.repo), *args, *extra],
                              capture_output=True, text=True)

    def out(self):
        return self.repo / "dist" / f"candidate-{VERSION}.json"

    def test_the_record_holds_head_the_binaries_with_digests_and_the_notes(self):
        r = self.record()
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(self.out().read_text())
        self.assertEqual(rec["sourceTree"], git(self.repo, "rev-parse", "HEAD^{tree}"))
        self.assertEqual(rec["sourceCommit"], git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual((rec["version"], rec["line"]), (VERSION, "v1.x"))
        self.assertEqual(rec["binaries"], [{"target": "linux/amd64", "file": "aibox-amd64", "sha256": hashlib.sha256(b"binary one").hexdigest()},
                                           {"target": "linux/arm64", "file": "aibox-arm64", "sha256": hashlib.sha256(b"binary two").hexdigest()}])
        self.assertEqual(rec["releaseNotes"]["sha256"], hashlib.sha256(f"# aibox {VERSION}\n".encode()).hexdigest())
        self.assertEqual(rec["journeys"], JOURNEYS)
        # the tool validates what it wrote: the deployment accepts it as a candidate record
        sys.path.insert(0, str(ROOT / "scripts"))
        from docs_matrix.schemas import schema_errors
        self.assertEqual(schema_errors("candidate-record", rec), [])

    def test_a_dirty_tree_is_refused_and_nothing_is_written(self):
        (self.repo / "stray.txt").write_text("x")
        r = self.record()
        self.assertEqual(r.returncode, 2)
        self.assertIn("not clean", r.stderr)
        self.assertFalse(self.out().exists())
        (self.repo / "stray.txt").unlink()
        (self.repo / "release-notes" / f"{VERSION}.md").write_text("changed")
        self.assertEqual(self.record().returncode, 2)

    def test_a_missing_binary_or_target_is_refused(self):
        self.assertEqual(self.record(binaries=["--binary", f"linux/amd64={self.repo}/nope"]).returncode, 2)
        self.assertEqual(self.record(binaries=[]).returncode, 2)
        r = self.record("--targets", "linux/amd64,linux/arm64,darwin/arm64")
        self.assertEqual(r.returncode, 2)
        self.assertIn("darwin/arm64", r.stderr)
        self.assertEqual(self.record(binaries=["--binary", f"plan9/amd64={self.bin}"]).returncode, 2)
        self.assertFalse(self.out().exists())

    def test_a_missing_notes_file_is_refused(self):
        git(self.repo, "rm", "-q", f"release-notes/{VERSION}.md")
        git(self.repo, "commit", "-qm", "rm")
        r = self.record()
        self.assertEqual(r.returncode, 2)
        self.assertIn("release-notes", r.stderr)

    def test_an_existing_different_record_is_refused_and_an_equal_one_is_kept(self):
        self.assertEqual(self.record().returncode, 0)
        before = self.out().read_text()
        self.assertEqual(self.record().returncode, 0)                           # the same record again: nothing to change
        self.bin.write_bytes(b"another build")
        r = self.record()
        self.assertEqual(r.returncode, 2)
        self.assertIn("differs", r.stderr)
        self.assertEqual(self.out().read_text(), before)

    def test_it_never_tags_publishes_or_deploys(self):
        self.record()
        self.assertEqual(git(self.repo, "tag"), "")
        self.assertEqual(git(self.repo, "status", "--porcelain", "--untracked-files=all"), "")      # dist/ is ignored: the tree is as it was
        src = (ROOT / "scripts/docs_matrix/record.py").read_text()
        for word in ("push", "tag", "deploy", "gh "):
            self.assertNotRegex(src.replace("docs_matrix", "").replace("stamp", ""), rf"\[\"{word.strip()}\"")


if __name__ == "__main__":
    unittest.main()
