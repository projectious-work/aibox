"""Unit tests of the schema validator keywords uniqueItems (value equality) and anyOf."""

from __future__ import annotations

import unittest

from v106.schema import Validator


class SchemaKeywords(unittest.TestCase):
    def test_unique_items_compares_values(self) -> None:
        validator = Validator({"type": "array", "uniqueItems": True})
        self.assertTrue(validator.errors([1, 1.0]))
        self.assertFalse(validator.errors([1, True]))
        self.assertFalse(validator.errors(["a", "b"]))

    def test_any_of(self) -> None:
        validator = Validator({"anyOf": [{"type": "string"}, {"type": "integer"}]})
        self.assertFalse(validator.errors("x"))
        self.assertFalse(validator.errors(3))
        self.assertTrue(validator.errors([]))


if __name__ == "__main__":
    unittest.main()
