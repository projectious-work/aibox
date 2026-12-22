"""Pure-function tests and the command-line behaviour of the runner without a product."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
sys.path.insert(0, str(SUITE))

from pk15 import canary, schema  # noqa: E402
from pk15.core import norm, strip_jsonc  # noqa: E402
from pk15.j_docs import html_has_anchor, row_matches  # noqa: E402
from pk15.j_fixtures import retired_ids  # noqa: E402
from pk15.j_independence import code_hits, migration_hits  # noqa: E402


class Schema(unittest.TestCase):
    S = {"type": "object", "required": ["a"], "additionalProperties": False,
         "properties": {"a": {"type": "integer", "minimum": 1}, "b": {"oneOf": [{"type": "string"}, {"type": "integer"}]}}}

    def test_valid(self):
        self.assertEqual(schema.validate({"a": 1, "b": "x"}, self.S), [])

    def test_missing_required(self):
        self.assertTrue(schema.validate({}, self.S))

    def test_extra_member(self):
        self.assertTrue(schema.validate({"a": 1, "c": 2}, self.S))

    def test_minimum(self):
        self.assertTrue(schema.validate({"a": 0}, self.S))

    def test_one_of_neither(self):
        self.assertTrue(schema.validate({"a": 1, "b": []}, self.S))

    def test_const(self):
        self.assertTrue(schema.validate({"x": 2}, {"type": "object", "properties": {"x": {"const": 0}}}))


class Independence(unittest.TestCase):
    """J-PK-02 (a), (e) and (f) of processkit-integration@v2: exception (4) of PK-150 and its negative controls."""

    NAMED = "internal/migrate/plan.go"
    GOOD = ('package migrate\n\nimport "regexp"\n\nvar processkitRefRE = regexp.MustCompile(`^x$`)\n\n'
            'func f() { rep("processkit_recommendation", "processkit") }\n')
    V0 = '{"source": "https://example.com/processkit.git", "version": "v0.19.0"}\n'

    def tree(self, extra):
        root = Path(tempfile.mkdtemp(prefix="v115-ind-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        files = {self.NAMED: self.GOOD, "internal/migrate/plan_test.go": self.V0, "internal/migrate/testdata/p.json": self.V0, **extra}
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        return root

    def test_reading_and_reporting_passes(self):
        root = self.tree({})
        self.assertEqual(code_hits(root), [])
        self.assertEqual(migration_hits(root), [])

    def test_name_outside_the_exception_fails(self):
        for rel in ("internal/doctor/x.go", "cmd/aibox/migratecmd.go", "internal/migrate/install.go", "internal/migrate/data/extra.json",
                    "internal/doctor/x_test.go", "internal/other/testdata/p.json", "features/src/processkit/install.sh"):
            with self.subTest(rel):
                self.assertTrue(code_hits(self.tree({rel: "// processkit\n"})))

    def test_installer_like_code_in_the_migration_fails(self):
        controls = {
            "url": 'const s = "https://example.com/org/processkit.git"\n',
            "reference": 'const r = "ghcr.io/example/processkit/processkit:1"\n',
            "archive": 'const a = "processkit-v1.tar.gz"\n',
            "version": "// processkit@0.28.8\n",
            "constant": 'const processkitVersion = "v0.28.8"\n',
            "digest": "// processkit " + "0" * 64 + "\n",
        }
        for kind, line in controls.items():
            with self.subTest(kind):
                self.assertIn(f"{self.NAMED}: {kind}", migration_hits(self.tree({self.NAMED: self.GOOD + line})))
        for package in ("net/http", "os/exec"):
            with self.subTest(package):
                text = self.GOOD.replace('import "regexp"', f'import (\n\t"{package}"\n\t"regexp"\n)')
                self.assertIn(f"{self.NAMED}: import", migration_hits(self.tree({self.NAMED: text})))


class Text(unittest.TestCase):
    def test_retired_ranges(self):
        text = "## Retired identifiers\n\n| id | why |\n|---|---|\n| PK-065 | x |\n| PK-070 to PK-072 | y |\n"
        self.assertEqual(retired_ids(text), {"PK-065", "PK-070", "PK-071", "PK-072"})

    def test_no_retired(self):
        self.assertEqual(retired_ids("nothing"), set())

    def test_anchor_in_built_html(self):
        self.assertTrue(html_has_anchor("<h2 id=snippet>snippet</h2>", "snippet"))      # minified Hugo output, unquoted
        self.assertTrue(html_has_anchor('<h2 class="x" id="pin">pin</h2>', "pin"))
        self.assertFalse(html_has_anchor("<h2 id=snippet-two>x</h2><h3 id=pin>x</h3>", "snippet"))  # another id, another level
        self.assertFalse(html_has_anchor("<h2 id=snippet>x</h2>", "pin"))                 # a planted missing anchor
        self.assertFalse(html_has_anchor(None, "pin"))

    def test_row_matches_text(self):
        self.assertTrue(row_matches("| `[a.b]` | uses \\| pipe |", "uses | pipe"))

    def test_row_matches_tokens(self):
        self.assertTrue(row_matches("| aibox.lock | here |", "the aibox.lock file"))
        self.assertFalse(row_matches("| nothing | here |", "the aibox.lock file"))

    def test_strip_jsonc_and_norm(self):
        self.assertIn('"a"', strip_jsonc('// c\n{"a": 1}'))
        self.assertEqual(norm("a  b\n c"), norm("a b c"))


class Canary(unittest.TestCase):
    def test_scanner_proves_itself(self):
        self.assertEqual(canary.scanner_self_test(), [])

    def test_finds_plain_and_encoded(self):
        c = canary.new_canary()
        self.assertTrue(canary.scan_bytes(("x " + c).encode(), [c]))
        self.assertEqual(canary.scan_bytes(b"clean", [c]), [])


class Cli(unittest.TestCase):
    def run_sh(self, *args):
        return subprocess.run([str(SUITE / "run.sh"), *args], capture_output=True, text=True, timeout=300)

    def test_list(self):
        cp = self.run_sh("--list")
        self.assertEqual(cp.returncode, 0)
        for n in range(1, 6):
            self.assertIn(f"J-PK-0{n}", cp.stdout)

    def test_no_arguments_is_missing_input(self):
        cp = self.run_sh()
        self.assertEqual(cp.returncode, 2)
        self.assertIn("missing input", cp.stderr)


if __name__ == "__main__":
    unittest.main()
