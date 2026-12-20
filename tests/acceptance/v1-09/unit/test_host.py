"""Unit tests of scripts/verify-v1-09-host.py: refusals, evidence validation and hygiene, p95, the recording
relay, the human wait, the diagnostics file and the cleanup proof (through the harness selftest)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "scripts" / "verify-v1-09-host.py"
FIX = REPO / "docs" / "specs" / "operator-interface" / "v3" / "fixtures" / "evidence"

spec = importlib.util.spec_from_file_location("verify_v1_09_host", SCRIPT)
V = importlib.util.module_from_spec(spec)
sys.modules["verify_v1_09_host"] = V
spec.loader.exec_module(V)


def example() -> dict:
    return json.loads((FIX / "host-evidence.example.json").read_text())


class FakeJ:
    """The part of the journey object that run_client_journey uses."""

    def __init__(self, r):
        self.r, self.results = r, []

    def ok(self, cond, label=""):
        self.results.append((bool(cond), label))
        return bool(cond)


class Evidence(unittest.TestCase):
    def test_example_is_valid_and_clean(self):
        self.assertEqual(V.schema_errors(example()), [])
        self.assertEqual(V.hygiene_errors(example(), ["/home/x"]), [])

    def test_every_invalid_fixture_is_rejected(self):
        files = sorted((FIX / "invalid").glob("e0*.json"))
        self.assertEqual(len(files), 6)
        for p in files:
            with self.subTest(p.name):
                self.assertTrue(V.schema_errors(json.loads(p.read_text())), f"{p.name} was accepted")

    def test_hygiene_catches_path_name_log_line_prompt_canary(self):
        for label, mutate in {
            "path": lambda e: e["run"].__setitem__("aiboxVersion", "/home/u/aibox"),
            "log line": lambda e: e["run"].__setitem__("aiboxVersion", "starting up now"),
            "canary": lambda e: e["run"].__setitem__("aiboxVersion", V.CANARY),
            "name": lambda e: e["clients"][0].__setitem__("version", "alice-1"),
        }.items():
            with self.subTest(label):
                ev = example()
                mutate(ev)
                errs = V.hygiene_errors(ev, [V.CANARY, "alice"])
                self.assertTrue(errs, label)

    def test_write_evidence_refuses_invalid_and_dirty(self):
        with tempfile.TemporaryDirectory() as d:
            bad = example()
            bad["latency"]["samples"] = 3
            ok, errs = V.write_evidence(Path(d) / "e.json", bad, [])
            self.assertFalse(ok)
            self.assertFalse((Path(d) / "e.json").exists())
            ok, errs = V.write_evidence(Path(d) / "e.json", example(), [])
            self.assertTrue(ok, errs)
            self.assertTrue((Path(d) / "e.json").exists())

    def test_client_table_in_docs(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "clients.md"
            p.write_text("## start-the-server\n\n| codex | x |\n\n## tested-clients\n\n| Client | Version |\n|---|---|\n| codex | 0.1 |\n| claude | 2.0 |\n\n## not-tested\n\n| other | 1 |\n")
            self.assertEqual(sorted(V.docs_client_table(p)), ["claude", "codex"])
            self.assertIsNone(V.docs_client_table(Path(d) / "absent.md"))


class Latency(unittest.TestCase):
    def test_p95_is_nearest_rank(self):
        self.assertEqual(V.p95(list(range(1, 31))), 29)           # ceil(0.95 * 30) = 29th sample
        self.assertEqual(V.p95([5.0]), 5.0)
        self.assertEqual(V.p95([100] * 29 + [9999]), 100)
        self.assertEqual(V.p95([1] * 28 + [900, 900]), 900)
        with self.assertRaises(ValueError):
            V.p95([])

    def test_timed_runs_warm_up_and_counts_failures(self):
        ms, bad = V.timed([sys.executable, "-I", "-c", "pass"], {"PATH": "/usr/bin:/bin"}, "/", n=3)
        self.assertEqual((len(ms), bad), (3, 0))
        ms, bad = V.timed([sys.executable, "-I", "-c", "raise SystemExit(3)"], {"PATH": "/usr/bin:/bin"}, "/", n=3)
        self.assertEqual(bad, 3)


class RelayTests(unittest.TestCase):
    def feed(self, relay, client, server):
        for m in client:
            relay.client_line((json.dumps(m) + "\n").encode())
        for m in server:
            relay.server_line((json.dumps(m) + "\n").encode())

    def test_records_booleans_only(self):
        r = V.Relay(V.DOC_ARGV["knowledge"])
        self.feed(r, [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "clientInfo": {"name": "SECRET-CLIENT"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "resources/templates/list"},
            {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "aibox://guides/v1/start"}},
            {"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {"uri": "aibox://templates/v1/minimal"}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "inspect_workspace", "arguments": {"projectRoot": "/home/secret/path"}}},
        ], [
            {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "id": 2, "result": {"tools": []}}, {"jsonrpc": "2.0", "id": 3, "result": {}}, {"jsonrpc": "2.0", "id": 4, "result": {}},
            {"jsonrpc": "2.0", "id": 5, "result": {"contents": [{"text": "PRIVATE OUTPUT"}]}}, {"jsonrpc": "2.0", "id": 6, "result": {"contents": []}},
            {"jsonrpc": "2.0", "id": 7, "result": {"isError": False}},
        ])
        f = r.facts
        self.assertTrue(all(f[k] for k in ("toolsListed", "resourcesListed", "resourceTemplatesListed", "guideRead", "templateRead", "inspectWorkspaceOk")))
        self.assertEqual(f["protocolVersion"], "2025-11-25")
        text = json.dumps(f)
        for leak in ("SECRET-CLIENT", "/home/secret", "PRIVATE OUTPUT", "aibox://", "guides", "minimal"):
            self.assertNotIn(leak, text)

    def test_index_reads_failed_calls_and_other_versions(self):
        r = V.Relay(["mcp", "serve", "--context", "operator"])
        self.assertEqual(r.facts["documentedStarts"], 0)
        self.feed(r, [{"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "aibox://guides/v1/index"}},
                      {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_guide", "arguments": {"topic": "x"}}},
                      {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {}}],
                  [{"jsonrpc": "2.0", "id": 1, "result": {}}, {"jsonrpc": "2.0", "id": 2, "result": {"isError": True}},
                   {"jsonrpc": "2.0", "id": 3, "result": {"protocolVersion": "1999-01-01"}}])
        self.assertFalse(r.facts["guideRead"])
        self.assertFalse(r.facts["getGuideOk"])
        self.assertEqual(r.facts["protocolVersion"], "other")
        r.client_line(b"not json\n")
        r.server_line(b"\n")

    def test_merge_and_client_entry(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a.json", Path(d) / "b.json"
            base = {"starts": 1, "documentedStarts": 1, "protocolVersion": "2025-11-25", "toolsListed": True, "resourcesListed": False,
                    "resourceTemplatesListed": False, "guideRead": False, "templateRead": False, "getGuideOk": True, "getTemplateOk": True, "inspectWorkspaceOk": False}
            a.write_text(json.dumps({**base, "contexts": ["knowledge"]}))
            b.write_text(json.dumps({**base, "contexts": ["local"], "inspectWorkspaceOk": True}))
            f = V.merge_facts([a, b])
            self.assertEqual((f["starts"], f["documentedStarts"], f["contexts"], f["inspectWorkspaceOk"]), (2, 2, ["knowledge", "local"], True))
            e = V.client_entry("codex", "0.5.1", f, True)
            self.assertTrue(e["compatToolNeeded"] and not e["modelReadGuide"] and e["passed"], e)
            self.assertEqual(V.schema_errors({**example(), "clients": [e]}), [])
            self.assertFalse(V.client_entry("codex", "0.5.1", f, False)["passed"])                 # a human did not confirm
            self.assertFalse(V.client_entry("codex", "0.5.1", {**f, "inspectWorkspaceOk": False}, True)["passed"])
            self.assertFalse(V.client_entry("codex", "0.5.1", {**f, "contexts": ["knowledge"]}, True)["passed"])
            self.assertFalse(V.client_entry("codex", "0.5.1", {**f, "getGuideOk": False}, True)["passed"])   # the guide was never read
            self.assertFalse(V.client_entry("claude", "1", {**f, "documentedStarts": 1}, True)["passed"])   # one of two starts undocumented

    def test_relay_process_forwards_bytes_and_records(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "aibox"
            fake.write_text(V.FAKE_AIBOX.replace("{py}", sys.executable).replace("{{", "{").replace("}}", "}"))
            os.chmod(fake, 0o700)
            facts = Path(d) / "facts.json"
            msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "aibox://guides/v1/start"}}]
            pr = subprocess.run([sys.executable, "-I", str(SCRIPT), "--relay", str(facts), str(fake), *V.DOC_ARGV["local"]],
                                input="".join(json.dumps(m) + "\n" for m in msgs).encode(), capture_output=True, timeout=60)
            self.assertEqual(pr.returncode, 0, pr.stderr)
            out = [json.loads(x) for x in pr.stdout.splitlines()]
            self.assertEqual([m["id"] for m in out], [1, 2])
            f = json.loads(facts.read_text())
            self.assertTrue(f["guideRead"])
            self.assertEqual(f["protocolVersion"], "2025-06-18")
            self.assertEqual(f["contexts"], ["local"])


class HumanWait(unittest.TestCase):
    def test_no_terminal_means_no_human(self):
        h = V.Human(tty=False, out=io.StringIO())
        with self.assertRaises(V.NoHuman):
            h.ask("go?")
        with self.assertRaises(V.NoHuman):
            h.confirm("sure?")

    def test_confirm_needs_the_word_yes(self):
        for answer, want in (("yes", True), ("YES", True), ("y", False), ("", False), ("no", False)):
            h = V.Human(ask=lambda p, a=answer: a, tty=True, out=io.StringIO())
            self.assertEqual(h.confirm("sure?"), want, answer)

    def test_instructions_print_the_documented_commands_and_the_four_prompts(self):
        text = V.instructions("codex", Path("/run/relay-bin"))
        for need in ("aibox mcp serve --context knowledge", "aibox mcp serve --context local", "PATH=/run/relay-bin:$PATH", "examples/minimal"):
            self.assertIn(need, text)
        for p in V.PROMPTS:
            self.assertIn(p, text)
        self.assertIn("Claude", V.instructions("claude", Path("/x")))

    def test_client_journey_waits_then_reads_the_relay(self):
        with tempfile.TemporaryDirectory() as d:
            r = SimpleNamespace(dir=Path(d), a=SimpleNamespace(aibox="/bin/true"))
            out, answers, said = io.StringIO(), iter(["manual", "", "0.9.1", "yes"]), []

            def ask(prompt):
                said.append(prompt)
                a = next(answers)
                if len(said) == 2:      # the human works in the client; the relay writes its facts meanwhile
                    (Path(d) / "relay-facts" / "1.json").write_text(json.dumps({
                        "starts": 2, "documentedStarts": 2, "contexts": ["knowledge", "local"], "protocolVersion": "2025-11-25", "toolsListed": True,
                        "resourcesListed": True, "resourceTemplatesListed": True, "guideRead": True, "templateRead": True, "getGuideOk": False,
                        "getTemplateOk": False, "inspectWorkspaceOk": True}))
                return a
            j, clients = FakeJ(r), []
            V.run_client_journey(j, "claude", V.Human(ask=ask, tty=True, out=out), clients)
            self.assertIn("manual", said[0])
            self.assertIn("Press ENTER", said[1])
            self.assertEqual(len(said), 4)
            self.assertIn("aibox mcp serve --context local", out.getvalue())
            self.assertTrue(clients[0]["passed"], j.results)
            self.assertEqual((clients[0]["name"], clients[0]["version"]), ("claude", "0.9.1"))
            self.assertEqual(V.schema_errors({**example(), "clients": clients}), [])
            self.assertTrue(all(ok for ok, _ in j.results), [x for x in j.results if not x[0]])

    def test_client_journey_fails_without_terminal_and_with_bad_version(self):
        with tempfile.TemporaryDirectory() as d:
            r = SimpleNamespace(dir=Path(d), a=SimpleNamespace(aibox="/bin/true"))
            with self.assertRaises(V.NoHuman):
                V.run_client_journey(FakeJ(r), "codex", V.Human(tty=False, out=io.StringIO()), [])
            answers = iter(["skip", "not a version!", "yes"])
            j, clients = FakeJ(r), []
            V.run_client_journey(j, "codex", V.Human(ask=lambda p: next(answers), tty=True, out=io.StringIO()), clients)
            self.assertFalse(clients[0]["passed"])
            self.assertIn((False, "the version has the shape of the evidence schema"), j.results)


    def test_enter_starts_the_helper_in_this_terminal_and_reads_its_version(self):
        with tempfile.TemporaryDirectory() as d:
            r = SimpleNamespace(dir=Path(d), a=SimpleNamespace(aibox="/bin/true", devcontainer=str(Path(d) / "tools" / "devcontainer-cli")))
            calls = []

            def fake_run(argv, cwd=None, env=None):
                calls.append((argv, env))
                Path(env["AIBOX_V109_VERSION_FILE"]).write_text("2.1.197\n")
                (Path(env["AIBOX_V109_RELAY"]).parent / "relay-facts" / "1.json").write_text(json.dumps({
                    "starts": 2, "documentedStarts": 2, "contexts": ["knowledge", "local"], "protocolVersion": "2025-11-25", "toolsListed": True,
                    "resourcesListed": True, "resourceTemplatesListed": True, "guideRead": True, "templateRead": True, "getGuideOk": False,
                    "getTemplateOk": False, "inspectWorkspaceOk": True}))
                return SimpleNamespace(returncode=0)
            answers, said = iter(["", "yes"]), []
            j, clients = FakeJ(r), []
            with mock.patch.object(V.subprocess, "run", fake_run):
                V.run_client_journey(j, "claude", V.Human(ask=lambda p: (said.append(p), next(answers))[1], tty=True, out=io.StringIO()), clients)
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][0][-2].endswith("host-client.sh") and calls[0][0][-1] == "claude")
            self.assertEqual(len(said), 2)                 # ENTER, then the start confirmation: no version question
            self.assertEqual(clients[0]["version"], "2.1.197")
            self.assertTrue(clients[0]["passed"], j.results)


class Refusals(unittest.TestCase):
    def args(self, **kw):
        base = dict(confirm_disposable=True, devcontainer="/bin/true", allow_root=False, work_dir=None, aibox=None, compose=None, cli_archive=None,
                    docker=None, journey=None, evidence=None, keep=False, operator_is_human=False)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_unconfirmed_run_is_refused(self):
        with self.assertRaises(V.Refusal):
            V.H.check_refusals(self.args(confirm_disposable=False))

    def test_missing_launcher_is_refused(self):
        with self.assertRaises(V.Refusal):
            V.H.check_refusals(self.args(devcontainer=None))

    def test_remote_docker_endpoint_is_refused(self):
        with mock.patch.dict(os.environ, {"DOCKER_HOST": "tcp://10.0.0.1:2375"}):
            with self.assertRaises(V.Refusal):
                V.H.check_refusals(self.args())

    def test_remote_docker_context_is_refused(self):
        with mock.patch.dict(os.environ, {"DOCKER_CONTEXT": "prod-cluster"}):
            with self.assertRaises(V.Refusal):
                V.H.check_refusals(self.args())

    def test_root_is_refused(self):
        with mock.patch("os.geteuid", return_value=0):
            with self.assertRaises(V.Refusal):
                V.H.check_refusals(self.args())

    def test_work_dir_inside_home_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"HOME": d}, clear=False):
                with self.assertRaises(V.Refusal):
                    V.H.check_refusals(self.args(work_dir=str(Path(d) / "inner")))

    def test_silent_engine_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "docker"
            fake.write_text("#!/bin/sh\nexit 1\n")
            os.chmod(fake, 0o700)
            r = V.H.Run(self.args(docker=str(fake), work_dir=d))
            with self.assertRaises(V.Refusal):
                V.H.engine_answers(r)

    def test_script_without_confirmation_exits_2_and_writes_diagnostics(self):
        with tempfile.TemporaryDirectory() as d:
            pr = subprocess.run([sys.executable, "-I", str(SCRIPT), "--devcontainer", "/bin/true", "--aibox", "/bin/true", "--compose", "/bin/true",
                                 "--cli-archive", "/bin/true", "--evidence", d], capture_output=True, text=True, timeout=60)
            self.assertEqual(pr.returncode, 2, pr.stderr)
            diag = json.loads((Path(d) / "diagnostics.json").read_text())
            self.assertEqual(diag["stage"], "refused")
            self.assertIn("disposable", diag["stop"])
            self.assertFalse((Path(d) / "host-evidence.json").exists())

    def test_missing_flag_still_writes_diagnostics(self):
        with tempfile.TemporaryDirectory() as d:
            pr = subprocess.run([sys.executable, "-I", str(SCRIPT), "--confirm-disposable", "--devcontainer", "/bin/true", "--evidence", d],
                                capture_output=True, text=True, timeout=60)
            self.assertEqual(pr.returncode, 2)
            self.assertTrue((Path(d) / "diagnostics.json").exists())


class Diagnostics(unittest.TestCase):
    def test_redaction(self):
        r = SimpleNamespace(dir=Path("/work/aibox-v109-abcd"), home=Path("/work/aibox-v109-abcd/home"), canaries=["CANARY-123456"])
        s = V.redact_text(f"/work/aibox-v109-abcd/home/x CANARY-123456 {V.CANARY} ghp_{'B' * 40} /work/aibox-v109-abcd/y", r)
        for leak in ("/work/aibox-v109-abcd", "CANARY-123456", "ghp_"):
            self.assertNotIn(leak, s)
        self.assertIn("<RUN>", s)

    def test_write_diagnostics_redacts_nested_values_and_survives_a_bad_path(self):
        r = SimpleNamespace(dir=Path("/work/aibox-v109-ee"), home=Path("/work/aibox-v109-ee/h"), canaries=["CANARY-9"])
        with tempfile.TemporaryDirectory() as d:
            V.write_diagnostics(Path(d) / "sub" / "diagnostics.json", {"a": ["CANARY-9", {"b": "/work/aibox-v109-ee/h"}], "n": 3}, r)
            text = (Path(d) / "sub" / "diagnostics.json").read_text()
            self.assertNotIn("CANARY-9", text)
            self.assertNotIn("/work/aibox-v109-ee", text)
            self.assertEqual(json.loads(text)["n"], 3)
        with mock.patch("sys.stderr", new=io.StringIO()):
            V.write_diagnostics(Path("/proc/nope/diagnostics.json"), {"a": 1}, None)       # must not raise


class CleanupProof(unittest.TestCase):
    """The run-scoped cleanup is the V1-08 code with the prefix aibox-v109-; the harness selftest drives it
    against a fake runtime that holds foreign containers, decoys and a swapped container."""

    def selftest(self, case):
        pr = subprocess.run([sys.executable, "-I", str(SCRIPT), "--selftest-case", case, "--selftest"], capture_output=True, text=True, timeout=180)
        lines = [json.loads(x) for x in pr.stdout.splitlines() if x.startswith("{")]
        return pr.returncode, lines

    def test_clean_run_removes_only_what_the_run_made(self):
        code, lines = self.selftest("clean")
        self.assertEqual(code, 0, lines)
        c = lines[0]["cleanup"]
        self.assertEqual((c["decoys"], c["decoysIntact"]), (4, 4))        # foreign containers and an unlabelled one survive
        self.assertTrue(c["swappedRemains"] and c["stopBeforeRm"] and c["inventoryRestored"])
        self.assertGreaterEqual(c["refusedByProof"], 1)
        self.assertEqual(lines[0]["safety"], {"aiboxForbiddenCalls": 0, "pruneCalls": 0})
        self.assertTrue(lines[1]["ok"])                                    # the relay and the latency pieces of the selftest

    def test_forbidden_calls_are_failed_and_counted(self):
        code, lines = self.selftest("forbidden-calls")
        self.assertEqual(code, 1)
        self.assertGreater(lines[0]["safety"]["aiboxForbiddenCalls"], 0)

    def test_a_leftover_fails_the_run(self):
        code, lines = self.selftest("leftover")
        self.assertEqual(code, 1)
        self.assertTrue(any(v for v in lines[0]["cleanup"]["leftovers"].values()))

    def test_a_canary_in_the_evidence_refuses_it(self):
        code, lines = self.selftest("canary-in-evidence")
        self.assertEqual(code, 1)
        self.assertTrue(lines[0]["evidenceRefused"])


class NotVacuous(unittest.TestCase):
    def test_no_constant_assertions_in_harness_or_tests(self):
        for p in (SCRIPT, Path(__file__)):
            text = p.read_text()
            bad = [r"\bif " + "False\\b", r"\bor " + "True\\b", "assertTrue" + r"\(True\)", r"\bassert " + "True\\b"]
            self.assertIsNone(re.search("|".join(bad), text), f"a vacuous construct in {p.name}")

    def test_all_seven_host_journeys_are_known_to_the_spec(self):
        spec_ids = set(re.findall(r"^### (J-OI-3[0-6]):", (REPO / "docs/specs/operator-interface/v3/journeys.md").read_text(), re.M))
        self.assertEqual(set(V.JOURNEYS), spec_ids)


if __name__ == "__main__":
    unittest.main()
