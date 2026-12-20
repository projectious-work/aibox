"""Pure helpers: the independent spec arithmetic, the schema validator and the core guards."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dm19 import model as M  # noqa: E402
from dm19 import schema as S  # noqa: E402

FX = Path(__file__).resolve().parents[4] / "docs" / "specs" / "docs-matrix" / "v1"


class Arithmetic(unittest.TestCase):
    def test_precedence_orders_prereleases_below_releases(self):
        vs = ["v1.0.0", "v1.0.0-beta.2", "v1.0.0-alpha.10", "v1.0.0-alpha.2", "v0.9.9"]
        self.assertEqual(sorted(vs, key=M.precedence, reverse=True), ["v1.0.0", "v1.0.0-beta.2", "v1.0.0-alpha.10", "v1.0.0-alpha.2", "v0.9.9"])

    def test_candidate_id_changes_with_every_member(self):
        b = {"linux/amd64": "sha256:" + "a" * 64}
        base = M.candidate_id("v1.0.0-alpha.1", "a" * 40, b)
        self.assertRegex(base, r"^sha256:[0-9a-f]{64}$")
        self.assertNotEqual(base, M.candidate_id("v1.0.0-alpha.2", "a" * 40, b))
        self.assertNotEqual(base, M.candidate_id("v1.0.0-alpha.1", "b" * 40, b))
        self.assertNotEqual(base, M.candidate_id("v1.0.0-alpha.1", "a" * 40, {"linux/amd64": "sha256:" + "b" * 64}))

    def test_tree_digest_ignores_root_stamp_and_sees_one_byte(self):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            (r / "a").write_text("x")
            (r / "candidate.json").write_text("one")
            first = M.tree_digest(r)
            (r / "candidate.json").write_text("two")
            self.assertEqual(M.tree_digest(r), first)
            (r / "a").write_text("y")
            self.assertNotEqual(M.tree_digest(r), first)


class Validator(unittest.TestCase):
    def test_keywords(self):
        s = {"type": "object", "required": ["a"], "additionalProperties": False, "properties": {"a": {"type": "integer", "minimum": 1}}}
        self.assertEqual(S.validate({"a": 1}, s), [])
        self.assertTrue(S.validate({"a": True}, s))  # a boolean is not an integer
        self.assertTrue(S.validate({"a": 0}, s))
        self.assertTrue(S.validate({"a": 1, "b": 2}, s))
        self.assertTrue(S.validate({}, s))

    def test_unsupported_keyword_is_loud(self):
        with self.assertRaises(S.UnsupportedKeyword):
            S.validate(1, {"dependentSchemas": {}})

    def test_equal_does_not_confuse_true_and_one(self):
        self.assertFalse(S.equal(True, 1))
        self.assertTrue(S.equal({"a": [1, 2]}, {"a": [1, 2]}))

    def test_every_published_manifest_fixture_follows_the_schema(self):
        schema = json.loads((FX / "schemas" / "release-manifest.schema.json").read_text())
        for p in sorted((FX / "fixtures" / "manifests").glob("m0*.json")):
            self.assertEqual(S.validate(json.loads(p.read_text()), schema), [], p.name)
        for p in sorted((FX / "fixtures" / "manifests" / "invalid").glob("*.json")):
            self.assertTrue(S.validate(json.loads(p.read_text()), schema), p.name)


if __name__ == "__main__":
    unittest.main()
