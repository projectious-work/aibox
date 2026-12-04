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


class T7Compare(unittest.TestCase):
    def doc(self, fmt, lvl, file):
        cfg = [{"key": "output.format", "value": fmt}, {"key": "logging.level", "value": lvl},
               {"key": "logging.file", "value": file}, {"key": "x", "value": 1}]
        return {"data": {"observedAt": "t", "configuration": cfg, "state": "absent"}}

    def test_format_and_file_are_not_compared(self):
        self.assertEqual(ji.comparable(self.doc("json", "trace", "i.log")), ji.comparable(self.doc("mcp", "trace", "m.log")))

    def test_other_entries_are_compared(self):
        self.assertNotEqual(ji.comparable(self.doc("json", "trace", "i.log")), ji.comparable(self.doc("json", "info", "i.log")))

    def test_level_can_be_dropped_too(self):
        d = ji.NOT_COMPARED | {"logging.level"}
        self.assertEqual(ji.comparable(self.doc("json", "trace", "a"), d), ji.comparable(self.doc("json", "info", "b"), d))

    def test_mcp_starts_with_the_logging_flags_and_a_separate_file(self):
        self.assertEqual(ji.MCP_FLAGS[:4], ["--log-level", "trace", "--log-format", "jsonl"])
        self.assertNotEqual(ji.MCP_FLAGS[-1], ji.LOG_FILE)


if __name__ == "__main__":
    unittest.main()
