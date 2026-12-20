"""Unit tests of the harness (pv13/): each kind of check can fail, the fake program behaves as its behaviour file says, and the
registry equals journeys.md. No product is involved."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SUITE), str(SUITE.parent / "v1-11")]

from pv13 import fakeprog  # noqa: E402
from pv13.j_render import argv_equal  # noqa: E402
from pv13.lib import REGISTRY, PreviewContract, cache_key, png_head, tree_changes, tree_files  # noqa: E402
import pv13.j_latex, pv13.j_recipes, pv13.j_refresh, pv13.j_render, pv13.j_sandbox, pv13.j_server, pv13.j_static, pv13.j_vim_yazi, pv13.j_viewers  # noqa: E402,F401
import runner  # noqa: E402

REPO = Path(__file__).resolve().parents[4]


class Registry(unittest.TestCase):
    def test_registry_equals_journeys_md(self):
        c = PreviewContract(REPO)
        mine = {j["id"]: j for j in runner.contract_journeys(c) if j["kind"] in ("offline", "offline-tmux")}
        self.assertEqual(sorted(mine), sorted(REGISTRY))
        self.assertEqual(len(REGISTRY), 23)
        for jid, j in mine.items():
            self.assertEqual(sorted(set(REGISTRY[jid].covers)), j["covers"], jid)
            self.assertEqual(REGISTRY[jid].kind, j["kind"], jid)

    def test_every_requirement_is_covered_by_a_registered_or_host_journey(self):
        c = PreviewContract(REPO)
        cited = {r for j in runner.contract_journeys(c) for r in j["covers"]}
        import re
        reqs = set(re.findall(r"^\| (PV-\d{3}) \|", c.text("requirements.md"), re.M))
        self.assertEqual(sorted(reqs - cited), [])

    def test_freeze_problems_are_reported_as_data(self):
        fp = PreviewContract(REPO).freeze_problems()
        self.assertIn("missing", fp)
        self.assertIn("changed", fp)


class Helpers(unittest.TestCase):
    def test_cache_key_depends_on_every_member(self):
        base = ("/w/a.md", 10, 5, "markdown", "view", 1, 80, 24)
        k = cache_key(*base)
        self.assertRegex(k, r"^[0-9a-f]{32}$")
        for i, alt in enumerate(("/w/b.md", 11, 6, "json", "text", 2, 81, 25)):
            other = list(base)
            other[i] = alt
            self.assertNotEqual(cache_key(*other), k, i)
        self.assertEqual(cache_key(*base), k)

    def test_argv_equal_can_fail(self):
        cache = Path("/c")
        self.assertTrue(argv_equal(["a", "/c/tmp/0123456789abcdef0123456789abcdef/empty"], ["a", "/c/tmp/0123456789abcdef0123456789abcdef/empty"], cache))
        self.assertTrue(argv_equal(["a", "/c/tmp/some-render-id/empty"], ["a", "/c/tmp/0123456789abcdef0123456789abcdef/empty"], cache))
        self.assertFalse(argv_equal(["a", "/c/other/empty"], ["a", "/c/tmp/0123456789abcdef0123456789abcdef/empty"], cache))
        self.assertFalse(argv_equal(["a"], ["a", "b"], cache))
        self.assertFalse(argv_equal(["a", "x"], ["a", "y"], cache))
        self.assertFalse(argv_equal(None, ["a"], cache))
        self.assertTrue(argv_equal([["a"], ["b"]], [["a"], ["b"]], cache))
        self.assertFalse(argv_equal([["a"], ["c"]], [["a"], ["b"]], cache))

    def test_png_head_states_its_size(self):
        h = png_head(7, 9)
        self.assertEqual(h[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(int.from_bytes(h[16:20], "big"), 7)
        self.assertEqual(int.from_bytes(h[20:24], "big"), 9)

    def test_tree_files_does_not_open_a_fifo_and_sees_changes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            os.mkfifo(root / "pipe")
            (root / "f").write_text("a")
            os.symlink("f", root / "l")
            a = tree_files(root, content=True)
            self.assertEqual(sorted(a), ["f", "l", "pipe"])
            (root / "f").write_text("b")
            b = tree_files(root, content=True)
            self.assertEqual(tree_changes(a, b), ["f"])
            (root / "new").write_text("")
            self.assertEqual(tree_changes(b, tree_files(root, content=True)), ["new"])


class FakeProgram(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "tool").write_text(fakeprog.SOURCE)
        (self.dir / "tool").chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, *argv, behaviour=None, stdin=b""):
        (self.dir / ".behavior.json").write_text(json.dumps(behaviour or {}))
        return subprocess.run([sys.executable, str(self.dir / "tool"), *argv], capture_output=True, input=stdin, timeout=30, env={"PATH": "/usr/bin:/bin", "SECRET": "x"})

    def records(self):
        p = self.dir / ".log.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_it_logs_argv_and_environment(self):
        cp = self.call("--flag", "a b", behaviour={"tool": {"stdout": "hello\n"}})
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertEqual(cp.stdout, b"hello\n")
        (r,) = self.records()
        self.assertEqual(r["argv"], ["--flag", "a b"])
        self.assertEqual(r["env"]["SECRET"], "x")

    def test_an_argv_outside_expect_is_a_violation(self):
        cp = self.call("--wrong", behaviour={"tool": {"expect": [["--right"]]}})
        self.assertEqual(cp.returncode, 99)
        self.assertTrue((self.dir / ".violations.jsonl").exists())

    def test_expected_argv_passes(self):
        cp = self.call("--right", behaviour={"tool": {"expect": [["--right"]]}})
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertFalse((self.dir / ".violations.jsonl").exists())

    def test_fail_mode_exits_non_zero(self):
        self.assertNotEqual(self.call("x", behaviour={"tool": {"mode": "fail"}}).returncode, 0)


if __name__ == "__main__":
    unittest.main()
