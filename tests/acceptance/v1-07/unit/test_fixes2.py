"""Regression tests for integration run 2 (T6, T7)."""

from __future__ import annotations

import unittest

from . import support  # noqa: F401
from v107 import journeys_docs as jd, journeys_inspect as ji


class T6Claims(unittest.TestCase):
    def test_not_claims(self):
        for s in ("You record the failed step and the mode (`persistent-home`); the message holds no credential value, and no alternative delivery is started.",
                  "This recipe holds no secret literal in `devcontainer.json`, Compose files, image metadata, the image, CLI arguments or logs.",
                  "The recipe has no secret in the image."):
            self.assertFalse(jd.claims_empty_store(s), s)

    def test_claims(self):
        for s in ("The home volume holds no secrets.", "The container contains no credentials.",
                  "Your image has no secret.", "The named volume stores no credentials."):
            self.assertTrue(jd.claims_empty_store(s), s)


class TN2Clause(unittest.TestCase):
    def test_a_negation_in_another_clause_does_not_exempt(self):
        self.assertTrue(jd.claims_empty_store("We do not log secrets; the home volume holds no secrets."))
        self.assertTrue(jd.claims_empty_store("Never share it. The image contains no credentials."))

    def test_a_negation_in_the_claims_own_clause_exempts(self):
        self.assertFalse(jd.claims_empty_store("Do not assume the home volume holds no secrets."))
        self.assertFalse(jd.claims_empty_store("It is not true that the image contains no credentials."))


class T7Compare(unittest.TestCase):
    def doc(self, fmt, lvl, file):
        cfg = [{"key": "output.format", "value": fmt}, {"key": "logging.level", "value": lvl},
               {"key": "logging.file", "value": file}, {"key": "x", "value": 1}]
        return {"data": {"observedAt": "t", "configuration": cfg, "state": "absent"}}

    def test_only_the_output_format_entry_is_not_compared(self):
        self.assertEqual(ji.NOT_COMPARED, {"output.format"})
        self.assertEqual(ji.comparable(self.doc("json", "trace", "i.log")), ji.comparable(self.doc("mcp", "trace", "i.log")))

    def test_other_entries_are_compared(self):
        self.assertNotEqual(ji.comparable(self.doc("json", "trace", "i.log")), ji.comparable(self.doc("json", "info", "i.log")))
        self.assertNotEqual(ji.comparable(self.doc("json", "trace", "i.log")), ji.comparable(self.doc("json", "trace", "m.log")))

    def test_both_sides_get_the_same_log_flags(self):
        self.assertEqual(ji.MCP_FLAGS, ji.LOG_ARGS)
        self.assertEqual(ji.LOG_ARGS[-1], ji.LOG_FILE)


if __name__ == "__main__":
    unittest.main()
