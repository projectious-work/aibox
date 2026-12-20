"""Each kind of check of the harness can fail: the environment rule, the canary scanner, the pseudo-terminal runner, the recording fakes, the
generated-file key readers and the schema validation of the invalid fixtures."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from rv18 import lib  # noqa: E402
from rv18.fakes import Fakes  # noqa: E402
from rv18.j_render import forbidden_hits, git_keys, yaml_paths  # noqa: E402

REPO = HERE.parent.parent.parent
SPEC = REPO / "docs/specs/workspace-review/v2"


class Env(unittest.TestCase):
    ROOT = Path("/r")
    GOOD = {"PATH": "/r/usr/local/bin:/r/usr/bin:/r/bin", "HOME": "/h", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}

    def test_good_environment_passes(self):
        self.assertEqual(lib.env_problems(self.GOOD, {"HOME": "/h"}, self.ROOT, "git"), [])

    def test_extra_variable_is_found(self):
        for k in ("GIT_SSH_COMMAND", "GH_TOKEN", "BROWSER", "PAGER"):
            self.assertTrue(lib.env_problems({**self.GOOD, k: "x"}, {"HOME": "/h"}, self.ROOT, "git"), k)

    def test_token_allowed_only_for_fetch(self):
        env = {**self.GOOD, "GH_TOKEN": "x"}
        self.assertTrue(lib.env_problems(env, {"HOME": "/h", "GH_TOKEN": "x"}, self.ROOT, "git"))
        self.assertEqual(lib.env_problems(env, {"HOME": "/h", "GH_TOKEN": "x"}, self.ROOT, "git", fetch=True), [])

    def test_changed_and_missing_values_are_found(self):
        self.assertTrue(lib.env_problems({**self.GOOD, "HOME": "/other"}, {"HOME": "/h"}, self.ROOT, "git"))
        bad = dict(self.GOOD)
        bad["PATH"] = "/usr/bin"
        self.assertTrue(lib.env_problems(bad, {}, self.ROOT, "git"))
        bad = dict(self.GOOD)
        del bad["GIT_TERMINAL_PROMPT"]
        self.assertTrue(lib.env_problems(bad, {}, self.ROOT, "git"))
        self.assertTrue(lib.env_problems(self.GOOD, {"HOME": "/h", "COLORTERM": "truecolor"}, self.ROOT, "delta"))

    def test_colorterm_only_for_delta_and_less(self):
        env = {**self.GOOD, "COLORTERM": "truecolor"}
        self.assertTrue(lib.env_problems(env, {"COLORTERM": "truecolor"}, self.ROOT, "git"))
        self.assertEqual(lib.env_problems(env, {"COLORTERM": "truecolor", "HOME": "/h"}, self.ROOT, "less"), [])


class Canary(unittest.TestCase):
    def test_scanner_finds_forms_and_clean_tree_is_clean(self):
        import base64, gzip
        cs = lib.new_canaries(1)
        value = cs.needles()[0][1] if cs.needles() else None
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "clean").write_text("nothing here\n")
            self.assertEqual(lib.scan_paths(cs, [d]), [])
            if value is None:
                self.skipTest("the canary set does not expose its values")
            raw = value.encode() if isinstance(value, str) else value
            (d / "plain").write_bytes(b"x" + raw)
            (d / "b64").write_bytes(base64.b64encode(raw))
            (d / "gz").write_bytes(gzip.compress(raw))
            (d / "hex").write_text(raw.hex())
            hits = lib.scan_paths(cs, [d / n for n in ("plain", "b64", "gz", "hex")])
            self.assertEqual(len(hits), 4, hits)


class Pty(unittest.TestCase):
    def test_tty_flags_and_script(self):
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        res = lib.run_pty([sys.executable, "-I", "-c", "import os,sys;print(os.isatty(0),os.isatty(1));print(sys.stdin.readline().strip()[::-1])"], env=env, cwd="/",
                          script=[(None, b"abc\n")], timeout=20)
        self.assertEqual(res.exit, 0, res.describe())
        self.assertIn("True True", res.out)
        self.assertIn("cba", res.out)

    def test_timeout_is_reported(self):
        res = lib.run_pty([sys.executable, "-I", "-c", "import time;time.sleep(60)"], env={"PATH": "/usr/bin:/bin"}, cwd="/", script=[], timeout=2)
        self.assertTrue(res.timed_out)


class FakeRecording(unittest.TestCase):
    def test_records_arguments_environment_and_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "root/usr/bin").mkdir(parents=True)
            fk = Fakes(d / "root", d / "rec")
            fk.install("usr/bin/less", "less", read_stdin=True, version="less 668")
            import subprocess
            cp = subprocess.run([str(d / "root/usr/bin/less"), "-R", "x"], input=b"hello", capture_output=True, env={"FOO": "bar"})
            self.assertEqual(cp.returncode, 0)
            calls = fk.calls("less")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["argv"], ["-R", "x"])
            self.assertEqual(calls[0]["env"].get("FOO"), "bar")
            self.assertEqual(calls[0]["stdin_len"], 5)
            subprocess.run([str(d / "root/usr/bin/less"), "--version"], capture_output=True)
            self.assertEqual(len(fk.calls("less")), 2)
            self.assertEqual(fk.started("less"), ["less"])
            fk.clear()
            subprocess.run([str(d / "root/usr/bin/less"), "--version"], capture_output=True)
            self.assertEqual(fk.started("less"), [], "a version probe is not a start")
            self.assertEqual(fk.started("less", probes=True), ["less"])


class Keys(unittest.TestCase):
    def test_yaml_paths_and_git_keys(self):
        self.assertEqual(yaml_paths("a:\n  b: 1\n  c:\n    d: x\nl:\n  - e: 1\n    f: 2\n"), {"a", "a.b", "a.c", "a.c.d", "l", "l[].e", "l[].f"})

    def test_forbidden_hits_finds_planted_keys(self):
        class Fake:
            pass
        t = Fake()
        t.tools = Fake()
        t.tools.contract = lib.ReviewContract(REPO)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            gold = SPEC / "fixtures/render/r01-gruvbox-dark"
            for n in ("gitconfig", "lazygit.yml", "gh-dash.yml"):
                (d / n).write_bytes((gold / n).read_bytes())
            self.assertEqual(forbidden_hits(t, d), [])
            (d / "gitconfig").write_text((d / "gitconfig").read_text() + "[alias]\n\tp = push\n[core]\n\tsshCommand = evil\n")
            hits = forbidden_hits(t, d)
            self.assertTrue(any("alias.p" in h for h in hits) and any("sshcommand" in h.lower() for h in hits), hits)
            (d / "gitconfig").write_bytes((gold / "gitconfig").read_bytes())
            (d / "lazygit.yml").write_text((d / "lazygit.yml").read_text() + "customCommands:\n  - key: p\n    command: git push\n")
            self.assertTrue(any("customCommands" in h for h in forbidden_hits(t, d)))
            (d / "lazygit.yml").write_bytes((gold / "lazygit.yml").read_bytes())
            (d / "gitconfig").write_text("not [ a config\n")
            self.assertTrue(forbidden_hits(t, d) or git_keys(d / "gitconfig") == [])


class Schema(unittest.TestCase):
    def test_invalid_fixtures_are_rejected_and_valid_ones_accepted(self):
        c = lib.ReviewContract(REPO)
        for p in sorted((SPEC / "fixtures/delivery/invalid").glob("*.json")):
            self.assertTrue(c.validate("pins", json.loads(p.read_text())), p.name)
        for p in sorted((SPEC / "fixtures/evidence/invalid").glob("*.json")):
            self.assertTrue(c.validate("host-evidence", json.loads(p.read_text())), p.name)
        self.assertEqual(c.validate("host-evidence", json.loads((SPEC / "fixtures/evidence/host-evidence.example.json").read_text())), [])
        self.assertTrue(c.validate("review-error", json.loads((SPEC / "fixtures/errors/invalid-credential-in-message.json").read_text())))


class Readings(unittest.TestCase):
    def test_reading_ids_are_unique(self):
        """m8: every reading has its own id (RV-R21 and RV-R22 were used twice)."""
        import re
        ids = re.findall(r"^\* \*\*(RV-R\d+)\*\*", (HERE / "READINGS.md").read_text(), re.M)
        self.assertTrue(ids)
        self.assertEqual(sorted(i for i in set(ids) if ids.count(i) > 1), [])


if __name__ == "__main__":
    unittest.main()
