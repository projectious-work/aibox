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
from hs10.j_authority import ALLOWED_RM, forbidden_packages, pattern_hits, starter_exclusions, trace_problems  # noqa: E402
from hs10.j_catalog import before_problems, forbidden_present, lockfile_problems, semver_tuple  # noqa: E402
from hs10.j_docs import anchors_of, code_fence_violations, cursor_problems, feature_list_ok, unpublished_comment, delete_commands, harness_row_problems, missing_names, norm, sections  # noqa: E402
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


class Readings23to27(unittest.TestCase):
    def test_r23_before_only_on_the_executed_path(self):
        lib = "npm_global() {\n  npm install --before 2025-01-01 \"$1\"\n}\nother() {\n  true\n}\n"
        ok = "# no --before here\nnpm ci --ignore-scripts\nother\n"
        self.assertEqual(before_problems(ok, lib), [])
        self.assertTrue(before_problems("npm ci --before 2025-01-01\n", lib))
        self.assertTrue(before_problems("npm_global pkg\n", lib))

    def test_r24_inspect_uses_no_log_file_outside_the_log_directory(self):
        self.assertNotIn("--log-file", (Path(__file__).resolve().parents[1] / "hs10/j_plan.py").read_text().split("INSPECT")[2].split("# trace output")[0])

    def test_r25_every_refused_case_has_a_second_valid_target(self):
        src = (Path(__file__).resolve().parents[1] / "hs10/j_refuse.py").read_text()
        self.assertIn("merge_args(proj, srcs, [h, other], kind)", src)
        self.assertIn('"second"', src)  # the distinct hook name of the second cursor-case source
        self.assertNotIn("if other:", src)  # the second-target checks are unconditional (the mutation test covers the behaviour)

    def test_r26_delete_command_from_fence_per_harness(self):
        ident = {"id": "claude", "pinnedVersion": "2.1.308", "stateDirs": [".claude", ".claude.json"]}
        row = "| `ai/claude` | 2.1.308 | `.claude`, `.claude.json` |"
        fence = "Native cleanup:\n\n```sh\n# claude\nrm -r ~/.claude ~/.claude.json\n# codex\nrm -r ~/.codex\n```\n"
        self.assertEqual(delete_commands(fence), {"claude": ["rm -r ~/.claude ~/.claude.json"], "codex": ["rm -r ~/.codex"]})
        self.assertEqual(harness_row_problems(row + "\n" + fence, ident), [])
        self.assertEqual(harness_row_problems(row, ident), ["native delete command"])
        other = row + "\n```sh\n# codex\nrm -r ~/.codex\n```\n"
        self.assertEqual(harness_row_problems(other, ident), ["native delete command"])
        self.assertTrue(harness_row_problems("| ai/claude | 2.1.0 | .claude |\n" + fence, ident))

    def test_r27_starter_lines_are_excluded_by_content_not_by_name(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            tpl = repo / "templates/src/minimal/.devcontainer"
            tpl.mkdir(parents=True)
            (tpl / "Dockerfile").write_text("RUN apt-get update && rm -rf /var/lib/apt/lists/*\n")
            p = repo / "examples/harnesses/.devcontainer/Dockerfile"
            same = "FROM x\nRUN apt-get update && rm -rf /var/lib/apt/lists/*\n"
            self.assertTrue(starter_exclusions(repo, p, same, "rm -rf"))
            added = same + "RUN rm -rf /home/aibox/.claude\n"
            self.assertFalse(starter_exclusions(repo, p, added, "rm -rf"))
            self.assertFalse(starter_exclusions(repo, repo / "x/other.sh", same, "rm -rf"))

    def test_r28_cursor_heading_counts(self):
        ok = "## Host-only Cursor {#host-only-cursor}\n\nCursor is an editor on the host. It has no Feature, no executable in the container and no pane.\n"
        self.assertEqual(cursor_problems(ok), [])
        self.assertEqual(cursor_problems("## Cursor\n\nCursor is an editor on the host. It has no executable in the container.\n"), [])
        self.assertTrue(cursor_problems("## Cursor\n\nCursor works in the container.\n"))
        self.assertEqual(cursor_problems("## Host-only Cursor\n\nIt is nice.\n"), ["no statement that the container has no Cursor executable"])

    def test_r29_unpublished_must_be_in_a_comment(self):
        self.assertTrue(unpublished_comment("// the Feature references below are not published yet\n{}"))
        self.assertTrue(unpublished_comment("  // unpublished example\n"))
        self.assertTrue(unpublished_comment("// not yet published\n"))
        self.assertFalse(unpublished_comment('{"note": "unpublished"}\n'))
        self.assertFalse(unpublished_comment("// the references are fine\n"))

    def test_r30_example_features_with_node(self):
        listed = ["r/ai/claude:1", "r/ai/pi:1"]
        self.assertTrue(feature_list_ok(listed, listed))
        self.assertTrue(feature_list_ok(listed + ["r/node/node:1"], listed))
        self.assertFalse(feature_list_ok(listed + ["ghcr.io/someone-else/node/node:1"], listed))  # R2-N-4: the same registry prefix only
        self.assertFalse(feature_list_ok(listed + ["r/node/node:1", "r/node/node:2"], listed))
        self.assertFalse(feature_list_ok(listed + ["r/other:1"], listed))
        self.assertFalse(feature_list_ok(["r/ai/claude:1"], listed))

    def test_r33_only_the_listed_rm_lines_are_allowed(self):
        lib = 'cleanup() {\n  rm -rf "$AF_TMP"\n  rm -rf "$af_path"\n}\n'
        self.assertEqual(pattern_hits("features/src/workspace/runtime/lib/aibox-feature.sh", lib, ["rm -rf"]), [])
        bad = lib + '  rm -rf "$HOME/x"\n'
        self.assertEqual(len(pattern_hits("features/src/workspace/runtime/lib/aibox-feature.sh", bad, ["rm -rf"])), 1)
        # the same text in another file is not allowed; neither is a pattern, nor a respelled variant of an allowed line
        self.assertTrue(pattern_hits("features/src/ai/pi/install.sh", 'rm -rf "$AF_TMP"\n', ["rm -rf"]))
        self.assertTrue(pattern_hits("features/src/ai/pi/lib/aibox-feature.sh", 'rm -rf "$AF_TMP"/*\n', ["rm -rf"]))
        self.assertEqual(pattern_hits("features/src/ai/pi/install.sh", 'rm -rf "$prefix"\n', ["rm -rf"]), [])
        self.assertTrue(all(isinstance(x, tuple) and len(x) == 2 for x in ALLOWED_RM))

    def test_r34_go_packages_are_searched_for_removeall(self):
        self.assertTrue(pattern_hits("internal/harnessmerge/run.go", 'os.RemoveAll(dir)\n', ["os.RemoveAll"]))
        self.assertEqual(pattern_hits("internal/harnessmerge/run.go", 'os.Remove(f)\n', ["os.RemoveAll"]), [])


if __name__ == "__main__":
    unittest.main()
