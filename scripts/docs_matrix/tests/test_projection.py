"""Round 2 O2: the ordered code spans of a projection equal those of the page source (not a substring test)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from docs_matrix import projection  # noqa: E402

SOURCE = "---\ntitle: T\n---\nOpen `http://<host-ip>:8765/` now.\n\n```bash\ncurl -fsSL https://example.org/i.sh | bash\n```\n\nand `git clone https://example.org/x.git`.\n"


class Projections(unittest.TestCase):
    def violations(self, projected: str):
        with tempfile.TemporaryDirectory() as tmp:
            content, tree = Path(tmp) / "content", Path(tmp) / "tree"
            (content / "docs").mkdir(parents=True)
            (tree / "docs/a").mkdir(parents=True)
            (content / "docs/a.md").write_text(SOURCE)
            (tree / "docs/a/index.md").write_text(projected)
            bad, checked, _ = projection.check_projections(tree, content)
            self.assertEqual(checked, 1)
            return bad

    def test_an_equal_projection_has_no_violation(self):
        self.assertEqual(self.violations("# T\n" + SOURCE.split("---\n", 2)[2] + "\n---\nSource: x\n"), [])

    def test_a_span_whose_scheme_was_stripped_is_a_violation(self):
        self.assertTrue(self.violations("# T\nOpen `<host-ip>:8765/` now.\n\n```bash\ncurl -fsSL https://example.org/i.sh | bash\n```\n\nand `git clone https://example.org/x.git`.\n"))
        self.assertTrue(self.violations("# T\nOpen `http://<host-ip>:8765/` now.\n\n```bash\ncurl -fsSL example.org/i.sh | bash\n```\n\nand `git clone https://example.org/x.git`.\n"))

    def test_a_projection_without_its_code_is_a_violation(self):
        self.assertTrue(self.violations("# T\nOpen now.\n\nand.\n"))

    def test_an_added_or_reordered_span_is_a_violation(self):
        body = SOURCE.split("---\n", 2)[2]
        self.assertTrue(self.violations("# T\n" + body + "\nalso `extra`\n"))
        self.assertTrue(self.violations("# T\nOpen `git clone https://example.org/x.git`.\n\n```bash\ncurl -fsSL https://example.org/i.sh | bash\n```\n\nand `http://<host-ip>:8765/`.\n"))


if __name__ == "__main__":
    unittest.main()
