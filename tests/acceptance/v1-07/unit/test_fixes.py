"""Regression tests for the integration run 1 test defects T1 to T5."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from . import support
from v107 import journeys_docs as jd, journeys_inspect as ji, journeys_static as js
from v107.contract import CONTRACT


class T1SyntheticRepo(unittest.TestCase):
    def test_build_repo_works_whatever_the_real_repo_holds(self):
        with tempfile.TemporaryDirectory() as d:
            repo = support.build_repo(Path(d) / "r")
            ex = CONTRACT.credential_examples["credential-file-bind"]
            self.assertTrue((repo / ex["root"] / ".devcontainer" / "devcontainer.json").is_file())
            self.assertTrue((repo / CONTRACT.modes["file-bind"]["recipePath"]).is_file())


class T2McpEnvironment(unittest.TestCase):
    def test_mcp_session_gets_the_fresh_home(self):
        seen = {}

        class Boom(Exception):
            pass

        def fake(argv, env, cwd):
            seen.update(env)
            raise OSError("stop")
        sb = type("SB", (), {"aibox": "/x", "cwd": "/", "env": lambda self, e, stubs=False: {"HOME": "/fresh", "PATH": "/p", **e}})()
        orig = ji.MCPSession
        ji.MCPSession = fake
        try:
            ji.mcp_inspect(sb, {"EXAMPLE_API_TOKEN": "v"}, "/proj", True, "r")
        finally:
            ji.MCPSession = orig
        self.assertEqual(seen["HOME"], "/fresh")
        self.assertEqual(seen["EXAMPLE_API_TOKEN"], "v")


class T3BuiltAnchors(unittest.TestCase):
    def test_quoted_and_unquoted_ids(self):
        ids = jd.html_ids('<h2 id=when-to-use>x</h2><h2 class=a id="risk">y</h2><h2 ID=\'run\'>z</h2><p data-id=no>')
        self.assertEqual(sorted(ids), ["risk", "run", "when-to-use"])
        self.assertLess(ids["when-to-use"], ids["risk"])

    def test_minified_tag_without_space_after_attribute(self):
        self.assertIn("evidence", jd.html_ids("<h2 id=evidence>E</h2>"))


class T4StoreClaims(unittest.TestCase):
    def test_an_error_message_sentence_is_not_a_store_claim(self):
        self.assertFalse(jd.claims_empty_store("The message holds no credential value."))

    def test_a_store_claim_is_flagged(self):
        self.assertTrue(jd.claims_empty_store("The home volume holds no secrets."))
        self.assertTrue(jd.claims_empty_store("A credential-free image is produced."))

    def test_a_negated_store_claim_is_not_flagged(self):
        self.assertFalse(jd.claims_empty_store("Do not assume the home volume holds no secrets."))


class T5Access(unittest.TestCase):
    def test_wording_variants(self):
        for text in ("read-write", "read write", "rw", "read and write on the socket", "Read and write", "read/write"):
            self.assertEqual(js.normalise_access(text), "read_write", text)
        for text in ("read-only", "readonly", "ro"):
            self.assertEqual(js.normalise_access(text), "read_only", text)
        self.assertIsNone(js.normalise_access("whatever"))


if __name__ == "__main__":
    unittest.main()
