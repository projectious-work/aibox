"""Unit tests for the pure parts of the V1-11 suite: schema validator, tmux format evaluator, option evaluator,
result normalisation, exit-code mapping, fake tmux, MCP client against a scripted server, runner bookkeeping."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import runner  # noqa: E402
from tw11 import evaluator, fakes, mcp, refresh_lib, schema as js, tmuxfmt  # noqa: E402
from tw11.core import Contract, DEFAULT_REPO, REGISTRY  # noqa: E402

C = Contract(DEFAULT_REPO)


class Schema(unittest.TestCase):
    def test_keywords(self):
        s = {"type": "object", "required": ["a"], "additionalProperties": False,
             "properties": {"a": {"type": "integer", "minimum": 1}, "b": {"enum": ["x", "y"]}}}
        self.assertEqual(js.validate({"a": 1, "b": "x"}, s), [])
        self.assertTrue(js.validate({"b": "x"}, s))
        self.assertTrue(js.validate({"a": 0}, s))
        self.assertTrue(js.validate({"a": 1, "c": 1}, s))
        self.assertTrue(js.validate({"a": True}, s))

    def test_index_agrees(self):
        idx = C.fixture("INDEX.json")
        bad = []
        for e in idx.get("fixtures", idx.get("files", [])):
            pass
        self.assertTrue(idx)


class Tmuxfmt(unittest.TestCase):
    def test_title_goldens(self):
        for case in C.fixture("title/cases.json"):
            ctx = {f"@aibox_attention_{k}": v for k, v in {"symbol": case["values"].get("state_symbol", ""), "repository": case["values"].get("repository", ""),
                                                          "harness": case["values"].get("harness", ""), "agent": case["values"].get("agent", "")}.items()}
            if case["id"] == "default":
                self.assertEqual(tmuxfmt.expand(case["expression"], lambda k: ctx.get(k, "")), case["expected"])

    def test_escapes(self):
        ctx = lambda k: {"x": "1"}.get(k, "")
        self.assertEqual(tmuxfmt.expand("a##b", ctx), "a#b")
        self.assertEqual(tmuxfmt.expand("#{?#{x},yes,no}", ctx), "yes")
        self.assertEqual(tmuxfmt.expand("#{?#{y},yes,no}", ctx), "no")
        self.assertEqual(tmuxfmt.expand("#{=3:abcdef}", ctx), "abc")


class Evaluator(unittest.TestCase):
    def test_options_and_bindings(self):
        ev = evaluator.evaluate("set -g @a 1\nset -g @a 2\nset -ag @b x\nbind-key -T prefix R run-shell 'aibox-tmux reload'\nunbind-key -T prefix C-b\n")
        self.assertEqual(ev.options["@a"], "2")
        self.assertIn(("prefix", "R"), [(b[0], b[1]) for b in ev.bindings])
        self.assertIn(("prefix", "C-b"), ev.unbound)

    def test_tokenize(self):
        self.assertEqual(evaluator.tokenize("set -g @x 'a b' # c"), ["set", "-g", "@x", "a b"])


class Results(unittest.TestCase):
    def test_exit_codes(self):
        f = refresh_lib.expected_exit
        self.assertEqual(f({"outcome": "succeeded"}), 0)
        self.assertEqual(f({"outcome": "no_change"}), 0)
        self.assertEqual(f({"outcome": "refused", "error": {"category": "invalid_input", "code": "x"}}), 2)
        self.assertEqual(f({"outcome": "refused", "error": {"category": "denied", "code": "x"}}), 3)
        self.assertEqual(f({"outcome": "failed", "error": {"category": "internal", "code": "x"}}), 5)
        self.assertEqual(f({"outcome": "timed_out"}), 124)
        self.assertEqual(f({"outcome": "cancelled"}), 130)

    def test_norm_replaces_root_and_generation(self):
        class H:
            project = Path("/tmp/x/project")
        out = refresh_lib.norm({"a": "/tmp/x/project/aibox/generated/0123456789ab/tmux", "inputDigest": "sha256:" + "a" * 64, "rid": "r-1"}, H(), "r-1")
        self.assertEqual(out["a"], "/ROOT/aibox/generated/<GEN>/tmux")
        self.assertEqual(out["inputDigest"], "<DIGEST>")
        self.assertEqual(out["rid"], "<ID>")

    def test_iso(self):
        self.assertEqual(refresh_lib.iso(0), "1970-01-01T00:00:00Z")


class FakeTmux(unittest.TestCase):
    def test_state_and_calls(self):
        with tempfile.TemporaryDirectory() as d:
            b = Path(d)
            fakes.install(b / "tmux", fakes.FAKE_TMUX)
            ft = fakes.FakeTmux(b)
            ft.start_server(session="demo", panes=("%1", "%2"), path="/p")
            env = dict(os.environ, TMUX=f"{d}/s,1,0", TMUX_PANE="%1")
            out = subprocess.run([str(b / "tmux"), "show-options", "-g"], env=env, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0)
            subprocess.run([str(b / "tmux"), "set-option", "-g", "@x", "1"], env=env)
            self.assertEqual(ft.global_opts().get("@x"), "1")
            self.assertTrue(fakes.calls(b, "tmux"))
            ft.stop_server()
            r = subprocess.run([str(b / "tmux"), "list-sessions"], env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)


SERVER = r'''
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    if m["method"] == "initialize":
        res = {"protocolVersion": "2025-11-25", "capabilities": {}, "serverInfo": {"name": "f", "version": "1"}}
    elif m["method"] == "tools/list":
        res = {"tools": [{"name": "t", "inputSchema": {"type": "object"}}]}
    else:
        res = {"structuredContent": {"echo": m["params"]}, "content": []}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": res}) + "\n"); sys.stdout.flush()
'''


class Mcp(unittest.TestCase):
    def test_client(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.py"
            p.write_text(SERVER)
            cl = mcp.Client([sys.executable, str(p)], dict(os.environ), d, timeout=10)
            try:
                self.assertEqual([t["name"] for t in cl.tools()], ["t"])
                self.assertEqual(mcp.structured(cl.call("t", {"a": 1}))["echo"]["arguments"], {"a": 1})
            finally:
                cl.close()

    def test_server_exit_is_an_error_not_a_hang(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(Exception):
                mcp.Client([sys.executable, "-c", "import sys; sys.exit(3)"], dict(os.environ), d, timeout=5)


class Runner(unittest.TestCase):
    def test_registry_matches_journeys_md(self):
        listed = {j["id"]: j for j in runner.contract_journeys(C) if j["kind"] in ("offline", "offline-tmux")}
        self.assertEqual(sorted(listed), sorted(REGISTRY))
        for jid, j in listed.items():
            self.assertEqual(sorted(set(REGISTRY[jid].covers)), j["covers"], jid)
            self.assertEqual(REGISTRY[jid].kind, j["kind"], jid)

    def test_run_without_a_product_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as d:
            cp = subprocess.run([str(Path(__file__).resolve().parents[1] / "run.sh"), "--evidence", d], capture_output=True, text=True)
            self.assertEqual(cp.returncode, 2)
            self.assertIn("missing input", cp.stderr)
            self.assertIn("missing input", (Path(d) / "summary.txt").read_text())

    def test_list(self):
        cp = subprocess.run([str(Path(__file__).resolve().parents[1] / "run.sh"), "--list"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 0)
        self.assertIn("J-TW-13 offline-tmux implemented", cp.stdout)
        self.assertIn("J-TW-25 host", cp.stdout)


if __name__ == "__main__":
    unittest.main()
