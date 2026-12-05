"""Unit tests for the pure check functions of the suite: a good input passes, bad inputs fail."""
import base64
import gzip
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import runner  # noqa: E402
from hs10 import core, schema as js  # noqa: E402
from hs10.j_authority import forbidden_packages, trace_problems  # noqa: E402
from hs10.j_catalog import forbidden_present, lockfile_problems, semver_tuple  # noqa: E402
from hs10.j_docs import anchors_of, code_fence_violations, harness_row_problems, missing_names, norm, sections  # noqa: E402
from hs10.j_merge import marker_of, preservation_problems  # noqa: E402


class SchemaValidator(unittest.TestCase):
    def test_keywords(self):
        s = {"type": "object", "required": ["a"], "additionalProperties": False,
             "properties": {"a": {"type": "integer", "minimum": 1}, "b": {"enum": ["x", "y"]}}}
        self.assertEqual(js.validate({"a": 1, "b": "x"}, s), [])
        self.assertTrue(js.validate({"b": "x"}, s))
        self.assertTrue(js.validate({"a": 0}, s))
        self.assertTrue(js.validate({"a": 1, "c": 1}, s))
        self.assertTrue(js.validate({"a": True}, s))  # a boolean is not an integer

    def test_unknown_keyword_is_an_error_not_a_pass(self):
        with self.assertRaises(js.UnsupportedKeyword):
            js.validate(1, {"type": "integer", "multipleOf": 2})

    def test_spec_schemas_compile(self):
        c = core.Contract(core.DEFAULT_REPO)
        for n in ("harness-state", "host-evidence", "launch-decision", "managed-entries", "merge-result", "operation-result"):
            self.assertEqual(js.compiles(c.schema(n)), [], n)

    def test_bool_safe_equal(self):
        self.assertFalse(js.equal(True, 1))
        self.assertTrue(js.equal({"a": [1, None]}, {"a": [1, None]}))


class Canary(unittest.TestCase):
    def test_self_test_passes(self):
        self.assertEqual(core.scanner_self_test(), [])

    def test_every_form_is_found_and_clean_data_is_not(self):
        cn = core.new_canary()
        raw = cn.encode()
        pad = b"0123456789"
        for k in range(3):
            self.assertTrue(core.scan_bytes(pad[:k] + raw, [cn]), f"base64-aligned {k}")
        self.assertTrue(core.scan_bytes(gzip.compress(raw), [cn]))
        self.assertTrue(core.scan_bytes(raw.hex().encode(), [cn]))
        for k in range(3):
            self.assertTrue(core.scan_bytes(base64.b64encode(pad[:k] + raw), [cn]), f"b64 offset {k}")
        self.assertEqual(core.scan_bytes(b"nothing here" * 20, [cn]), [])

    def test_redaction(self):
        cn = core.new_canary()
        text, n = runner.redact(f"a {cn} b {cn.encode().hex()} c", [cn])
        self.assertNotIn(cn, text)
        self.assertEqual(n, 2)


class Jcs(unittest.TestCase):
    def test_order_and_whitespace(self):
        self.assertEqual(core.jcs({"b": 1, "a": [True, None, "é"]}), '{"a":[true,null,"é"],"b":1}'.encode())

    def test_strict_json_rejects_duplicates(self):
        with self.assertRaises(ValueError):
            core.load_json_strict('{"a":1,"a":2}')


def lock(**over):
    pk = {"": {"dependencies": {"@x/pi": "1.8.0"}},
          "node_modules/@x/pi": {"version": "1.8.0", "resolved": "https://registry.npmjs.org/p.tgz", "integrity": "sha512-AAA"},
          "node_modules/dep": {"version": "1", "resolved": "https://registry.npmjs.org/d.tgz", "integrity": "sha512-BBB"}}
    pk.update(over)
    return {"lockfileVersion": 3, "packages": pk}


class Lockfile(unittest.TestCase):
    def check(self, lk):
        return lockfile_problems(lk, "sha512-AAA", "@x/pi", "1.8.0")

    def test_good(self):
        self.assertEqual(self.check(lock()), [])

    def test_bad(self):
        self.assertTrue(self.check(lock(**{"node_modules/dep": {"version": "1", "resolved": "https://x/d", "integrity": "sha1-zz"}})))
        self.assertTrue(self.check(lock(**{"node_modules/dep": {"version": "1", "resolved": "git+https://x/d.git", "integrity": "sha512-B"}})))
        self.assertTrue(self.check(lock(**{"node_modules/dep": {"link": True}})))
        self.assertTrue(self.check(lock(**{"node_modules/@x/pi": {"version": "1.8.0", "resolved": "https://x/p", "integrity": "sha512-ZZZ"}})))
        self.assertTrue(self.check(lock(**{"node_modules/@x/pi": {"version": "1.9.0", "resolved": "https://x/p", "integrity": "sha512-AAA"}})))
        self.assertTrue(self.check({"lockfileVersion": 2, "packages": {}}))

    def test_helpers(self):
        self.assertEqual(semver_tuple("2.10.1-x"), (2, 10, 1))
        self.assertEqual(forbidden_present({"postInstall": 1}, ["postInstall", "x"]), ["postInstall"])


class Authority(unittest.TestCase):
    def test_packages(self):
        self.assertEqual(forbidden_packages(["fmt", "os", "encoding/json"]), [])
        for bad in ("net/http", "net", "crypto/tls", "golang.org/x/crypto/ssh", "github.com/docker/docker/client"):
            self.assertEqual(forbidden_packages(["fmt", bad]), [bad])

    def test_trace(self):
        ok = 'openat(AT_FDCWD, "/proc/self/maps", O_RDONLY) = 3\nopenat(AT_FDCWD, "/work/p/.mcp.json", O_RDONLY) = 4\n'
        self.assertEqual(trace_problems(ok, ["/work/p"]), [])
        self.assertTrue(trace_problems('openat(AT_FDCWD, "/home/u/.ssh/id", O_RDONLY) = 3\n', ["/work/p"]))
        self.assertTrue(trace_problems('socket(AF_INET, SOCK_STREAM, 0) = 3\nconnect(3, {sa_family=AF_INET, sin_addr=inet_addr("1.2.3.4")}, 16) = 0\n', []))
        self.assertEqual(trace_problems('connect(3, {sa_family=AF_INET, sin_addr=inet_addr("127.0.0.1")}, 16) = 0\n', []), [])


MD = """## Sec a {#sec-a}

text

```sh
rm -rf /x
```

## Sec b {#sec-b}
"""


class Docs(unittest.TestCase):
    def test_sections_and_anchors(self):
        self.assertEqual(anchors_of(MD), {"sec-a", "sec-b"})
        self.assertEqual(len(sections(MD)), 2)

    def test_norm(self):
        self.assertEqual(norm("a  `b`\n **c**"), "a b c")

    def test_names(self):
        self.assertEqual(missing_names('// "a"\n"b"', {"a", "b", "c"}), {"c"})

    def test_row(self):
        ident = {"id": "claude", "pinnedVersion": "2.1.308", "stateDirs": [".claude", ".claude.json"]}
        good = "| `ai/claude` | 2.1.308 | `.claude`, `.claude.json` | `rm -rf ~/.claude` |"
        self.assertEqual(harness_row_problems(good, ident), [])
        for bad in ("| ai/claude | 2.1.0 | .claude .claude.json | rm |", "| ai/claude | 2.1.308 | .claude | rm |",
                    "| ai/claude | 2.1.308 | .claude .claude.json | delete it |", "nothing"):
            self.assertTrue(harness_row_problems(bad, ident), bad)

    def test_fence_patterns(self):
        self.assertTrue(code_fence_violations(MD, ["rm -rf"]))
        marked = "Native cleanup command:\n\n```sh\nrm -rf ~/.claude\n```\n"
        self.assertEqual(code_fence_violations(marked, ["rm -rf"]), [])
        self.assertTrue(code_fence_violations("Run rm -rf now\n", ["rm -rf"]))


class MergeModel(unittest.TestCase):
    OWN = {"_aibox_managed": {"owner": "aibox", "name": "n", "sha256": "0" * 64}}

    def test_marker(self):
        self.assertEqual(marker_of(self.OWN)["owner"], "aibox")
        self.assertEqual(marker_of({"command": "x # aibox-managed owner=aibox name=g sha256=" + "a" * 64})["name"], "g")
        self.assertIsNone(marker_of({"command": "x"}))

    def test_preservation(self):
        before = {"theme": "d", "mcpServers": {"mine": {"command": "m"}}}
        good = {"theme": "d", "mcpServers": {"mine": {"command": "m"}, "n": {"command": "c", **self.OWN}}}
        self.assertEqual(preservation_problems(before, good, "aibox"), [])
        self.assertTrue(preservation_problems(before, {"theme": "d", "mcpServers": {"mine": {"command": "CHANGED"}}}, "aibox"))
        self.assertTrue(preservation_problems(before, {"theme": "light", "mcpServers": before["mcpServers"]}, "aibox"))
        self.assertTrue(preservation_problems(before, {"mcpServers": {}, "theme": "d"}, "aibox"))
        hb = {"hooks": {"Stop": [{"command": "user"}, {"command": "m # aibox-managed owner=aibox name=g sha256=" + "a" * 64}]}}
        self.assertEqual(preservation_problems(hb, {"hooks": {"Stop": [{"command": "user"}]}}, "aibox"), [])
        self.assertTrue(preservation_problems(hb, {"hooks": {"Stop": []}}, "aibox"))


if __name__ == "__main__":
    unittest.main()
