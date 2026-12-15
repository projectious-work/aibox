"""Unit tests of the surface helpers: each failure path is detected by a stub of wrong behaviour."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import v109  # noqa: E402,F401
from v109 import contract as C  # noqa: E402
from v109 import surface_lib as L  # noqa: E402

ENV = json.dumps({"schemaVersion": "aibox.operation-result/v1", "operation": "invalid_request",
                  "error": {"code": "invalid_input"}}) + "\n"
EVENT = json.dumps({"event": "settings.rejected", "severity": "error"}) + "\n"


def case(cid):
    return next(c for c in C.grammar_cases() if c["id"] == cid)


class Bootstrap(unittest.TestCase):
    def test_reason(self):
        self.assertEqual(L.bootstrap_reason("aibox: invalid_input: usage_error: --x is not a flag"), "usage_error")
        self.assertEqual(L.bootstrap_reason("aibox: invalid_input: invalid_value: bad"), "invalid_value")

    def test_rejects(self):
        for bad in (None, "", "aibox: usage_error: x", "error: invalid_input: usage_error: x", "aibox: invalid_input: UsageError: x"):
            self.assertIsNone(L.bootstrap_reason(bad), bad)


class Grammar(unittest.TestCase):
    def test_bootstrap_case_passes(self):
        c = case("g06-unknown-command")
        self.assertEqual(L.evaluate_grammar(c, 2, "", "aibox: invalid_input: usage_error: x\n"), [])

    def test_wrong_reason_exit_and_stdout_detected(self):
        c = case("g06-unknown-command")
        self.assertTrue(L.evaluate_grammar(c, 2, "", "aibox: invalid_input: invalid_value: x\n"))
        self.assertTrue(L.evaluate_grammar(c, 1, "", "aibox: invalid_input: usage_error: x\n"))
        self.assertTrue(L.evaluate_grammar(c, 2, "oops\n", "aibox: invalid_input: usage_error: x\n"))
        self.assertTrue(L.evaluate_grammar(c, 2, "", "just text\n"))

    def test_envelope_case(self):
        c = case("g09-logs-no-source")
        self.assertEqual(L.evaluate_grammar(c, 2, ENV, EVENT), [])
        self.assertTrue(L.evaluate_grammar(c, 2, ENV + ENV, EVENT))
        self.assertTrue(L.evaluate_grammar(c, 2, ENV.replace("invalid_input", "x"), EVENT))
        self.assertTrue(L.evaluate_grammar(c, 2, ENV.replace("invalid_request", "read_logs"), EVENT))
        self.assertTrue(L.evaluate_grammar(c, 2, ENV, ""))

    def test_text_and_contains(self):
        c = case("g03-help")
        good = "Examples:\n aibox logs\n aibox mcp serve\n aibox operation status\n aibox inspect\n aibox refresh\n"  # v2 g03 lists aibox refresh
        self.assertEqual(L.evaluate_grammar(c, 0, good, ""), [])
        self.assertTrue(L.evaluate_grammar(c, 0, good + "aibox doctor\n", ""))
        self.assertTrue(L.evaluate_grammar(c, 0, "Examples:\n", ""))
        # v2 (g03): a help text without `aibox refresh` fails
        self.assertTrue(L.evaluate_grammar(c, 0, good.replace(" aibox refresh\n", ""), ""))
        self.assertTrue(L.evaluate_grammar(c, 0, good, "noise"))

    def test_v2_flipped_grammar_cases(self):
        g10 = case("g10-logs-source-session-local")
        env = ENV.replace("invalid_request", "read_logs").replace("invalid_input", "source_unavailable")
        self.assertEqual(L.evaluate_grammar(g10, 4, env, EVENT), [])
        self.assertTrue(L.evaluate_grammar(g10, 2, ENV, EVENT), "v1 expectation (exit 2, invalid_request) must now fail")
        g27 = case("g27-refresh-outside-container")
        e27 = ENV.replace("invalid_request", "refresh_workspace").replace("invalid_input", "unsupported_definition")
        self.assertEqual(L.evaluate_grammar(g27, 4, e27, EVENT), [])
        self.assertTrue(L.evaluate_grammar(g27, 2, "", "aibox: invalid_input: usage_error: x\n"), "v1 expectation must now fail")
        g31 = case("g31-operation-status-local")
        e31 = ENV.replace("invalid_request", "inspect_operation").replace("invalid_input", "unknown_operation")
        self.assertEqual(L.evaluate_grammar(g31, 2, e31, EVENT), [])
        self.assertTrue(L.evaluate_grammar(g31, 2, "", "aibox: invalid_input: usage_error: x\n"))
        for gid in ("g33-refresh-scope-theme", "g34-operation-status-local-policy"):
            self.assertEqual(L.evaluate_grammar(case(gid), 2, "", "aibox: invalid_input: usage_error: x\n"), [])
            self.assertTrue(L.evaluate_grammar(case(gid), 2, ENV, EVENT))

    def test_plain_event_lines(self):
        c = case("g09-logs-no-source")
        plain = "2026-12-06T18:21:33.774Z ERROR settings.rejected component=settings\n"
        self.assertEqual(L.evaluate_grammar(c, 2, ENV, plain), [])

    def test_every_case_is_evaluable(self):
        for c in C.grammar_cases():
            self.assertIn("exit", c["expect"])
            L.evaluate_grammar(c, c["expect"]["exit"], "", "")


class Help(unittest.TestCase):
    def test_help(self):
        good = "Examples:\n  aibox logs --source aibox\n  aibox mcp serve\n  aibox operation status ID\n"
        self.assertEqual(L.help_problems(good), [])
        self.assertTrue(L.help_problems(good + "  aibox doctor\n"))
        self.assertTrue(L.help_problems("Usage: nothing useful\n  aibox frobnicate\n"))


class Registry(unittest.TestCase):
    def listing(self, context):
        g = C.registry_golden(context)
        tools = []
        for t in g["tools"]:
            props = {n: {} for n in t["input"]["required"] + t["input"]["optional"]}
            tools.append({"name": t["name"], "description": t["description"],
                          "annotations": dict(t["annotations"]), "inputSchema": {"properties": props, "required": list(t["input"]["required"])}})
        return g, tools, g["resources"], [{"uriTemplate": x["uriTemplate"], "mimeType": x["mimeType"]} for x in g["resourceTemplates"]]

    def test_golden_round_trips_for_every_context(self):
        for ctxname in ("knowledge", "local", "operator"):
            g, tools, res, tpl = self.listing(ctxname)
            got = L.normalize_registry(ctxname, tools, res, tpl)
            self.assertEqual(L.registry_diff(got, L.golden_sorted(g)), [])

    def test_description_annotation_and_missing_tool_detected(self):
        g, tools, res, tpl = self.listing("local")
        want = L.golden_sorted(g)
        t2 = json.loads(json.dumps(tools))
        t2[0]["description"] += "."
        self.assertTrue(L.registry_diff(L.normalize_registry("local", t2, res, tpl), want))
        t3 = json.loads(json.dumps(tools))
        t3[0]["annotations"]["readOnlyHint"] = not t3[0]["annotations"]["readOnlyHint"]
        self.assertTrue(L.registry_diff(L.normalize_registry("local", t3, res, tpl), want))
        self.assertTrue(L.registry_diff(L.normalize_registry("local", tools[1:], res, tpl), want))
        self.assertTrue(L.registry_diff(L.normalize_registry("local", tools, res[1:], tpl), want))

    def test_forbidden_inputs(self):
        self.assertEqual(L.forbidden_inputs([{"name": "x", "inputSchema": {"properties": {"requestId": {}, "policyPath": {}}}}]), ["x.policyPath"])
        _g, tools, _r, _t = self.listing("operator")
        self.assertEqual(L.forbidden_inputs(tools), [])


class Canary(unittest.TestCase):
    def test_scan(self):
        self.assertEqual(L.scan_canary({"a": b"x " + C.CANARY.encode(), "b": "clean", "c": json.dumps({"k": C.CANARY})}), ["a", "c"])
        self.assertEqual(L.scan_canary({"cut": "ghp_AAAAAAAA tail"}), ["cut"])
        self.assertEqual(L.scan_canary({"ok": "[redacted] ghp_"}), [])


class Events(unittest.TestCase):
    def test_allowed(self):
        a = L.allowed_events()
        for e in ("session.initialized", "resource.read", "request.cancel_received", "policy.rejected", "process.shutdown",
                  "operation.started", "operation.finished", "child.started", "process.finished"):
            self.assertIn(e, a)
        self.assertNotIn("made.up", a)


class Docs(unittest.TestCase):
    PAGE = "---\ntitle: T\n---\n\n## Choose a context\n\ntext\n\n## Quick start {#quick-start}\n\n```sh\n$ aibox mcp serve --context knowledge\n```\n"

    def test_sections_commands_mentions(self):
        self.assertEqual(L.h2_anchors(self.PAGE), ["choose-a-context", "quick-start"])
        self.assertEqual(L.doc_commands(self.PAGE), ["aibox mcp serve --context knowledge"])
        self.assertEqual(L.docs_page_problems("docs-site/content/docs/interfaces/_index.md", self.PAGE),
                         ["_index.md: must mention 'local'", "_index.md: must mention 'operator'", "_index.md: must mention 'read-only'"])
        bad = self.PAGE.replace("--context knowledge", "--context root")
        self.assertTrue(any("docs.examples" in p for p in L.docs_page_problems("docs-site/content/docs/interfaces/_index.md", bad)))
        self.assertTrue(any("quick-start" in p for p in L.docs_page_problems("docs-site/content/docs/interfaces/_index.md", self.PAGE.replace("Quick start {#quick-start}", "Other"))))

    def test_guide_sections_exact_order(self):
        good = "\n".join(f"## {s}\n" for s in C.INTERFACES["store"]["guideSections"])
        self.assertEqual([p for p in L.docs_page_problems("docs-site/content/docs/guides/start.md", good) if "section" in p], [])
        swapped = "\n".join(f"## {s}\n" for s in reversed(C.INTERFACES["store"]["guideSections"]))
        self.assertTrue([p for p in L.docs_page_problems("docs-site/content/docs/guides/start.md", swapped) if "differ" in p])

    def test_response_example_and_table(self):
        page = '## Succeeded\n\n```json\n{"requestId": "a", "x": 1}\n```\n'
        self.assertEqual(L.response_example(page, "succeeded"), {"requestId": "a", "x": 1})
        self.assertEqual(L.drop_ids({"requestId": "a", "x": 1}), {"x": 1})
        self.assertIsNone(L.response_example(page, "missing"))
        self.assertEqual(L.table_ids("| Topic | Title |\n|---|---|\n| `start` | S |\n| lifecycle | L |\n"), ["start", "lifecycle"])

    def test_client_claims(self):
        page = "## Tested clients\n\n| Client | Version |\n|---|---|\n| codex | 1 |\n\n## Not tested\n\nOthers.\n"
        self.assertEqual(L.client_claim_problems(page, {"codex"}), [])
        self.assertTrue(L.client_claim_problems(page, set()))
        self.assertTrue(L.client_claim_problems(page.replace("## Not tested", "## Other"), {"codex"}))
        self.assertEqual(L.client_names_allowed([{"clients": [{"name": "codex", "passed": True}, {"name": "claude", "passed": False}]}]), {"codex"})

    def test_version_claims(self):
        ok = "2025-06-18 is supported. 2025-11-25 is supported.\n2026-07-28 is not supported.\n"
        self.assertEqual(L.version_claim_problems(ok), [])
        self.assertTrue(L.version_claim_problems(ok.replace("not supported", "supported")))

    def test_links(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "docs", "a"))
            open(os.path.join(d, "docs", "a", "_index.md"), "w").write("x")
            open(os.path.join(d, "docs", "b.md"), "w").write("x")
            self.assertEqual(L.source_link_problems(d, "docs/b.md", "[x](/docs/a/) [y](c/) [z](https://e.org)"), ["docs/b.md: c/"])
            site = os.path.join(d, "site")
            os.makedirs(os.path.join(site, "docs"))
            open(os.path.join(site, "docs", "index.html"), "w").write('<a href="/aibox/v1.x/docs/">ok</a><a href="/aibox/v1.x/nope/">bad</a><a href="https://x.org">e</a>')
            self.assertEqual(L.broken_links(site), ["docs/index.html -> /aibox/v1.x/nope/"])


class Architecture(unittest.TestCase):
    M = "github.com/projectious-work/aibox"

    def pkgs(self, **over):
        p = {f"{self.M}/internal/mcpserver": {"imports": [L.SDK + "/mcp"], "deps": [L.SDK + "/mcp", f"{self.M}/internal/usecase"]},
             f"{self.M}/internal/cli": {"imports": [], "deps": [f"{self.M}/internal/usecase"]},
             f"{self.M}/internal/usecase": {"imports": [], "deps": []}}
        p.update(over)
        return p

    def test_clean(self):
        self.assertEqual(L.architecture_problems(self.pkgs(), self.M), [])

    def test_violations(self):
        bad = self.pkgs(**{f"{self.M}/internal/usecase": {"imports": [L.SDK + "/mcp"], "deps": [L.SDK + "/mcp"]}})
        self.assertTrue([p for p in L.architecture_problems(bad, self.M) if p.startswith("A1")])
        self.assertTrue([p for p in L.architecture_problems(bad, self.M) if p.startswith("A3")])
        bad = self.pkgs(**{f"{self.M}/internal/cli": {"imports": [], "deps": [f"{self.M}/internal/mcpserver"]}})
        self.assertTrue([p for p in L.architecture_problems(bad, self.M) if p.startswith("A2")])
        only_main = {f"{self.M}/internal/usecase": {"imports": [], "deps": []}}
        self.assertTrue(L.architecture_problems(only_main, self.M))


class IntegrationRun1(unittest.TestCase):
    def test_d5_the_help_title_names_no_command(self):
        self.assertEqual([x for x in L.help_problems("aibox v1\n\naibox status --help\n") if "unknown command" in x], [])
        self.assertTrue([x for x in L.help_problems("aibox frobnicate now\n") if "unknown command" in x])

    def test_d24_table_ids_read_a_uri_column(self):
        t = "| URI | Title |\n|---|---|\n| `aibox://guides/v1/start` | Start |\n| aibox://guides/v1/ops | Ops |\n"
        self.assertEqual(L.table_ids(t), ["start", "ops"])
        self.assertEqual(L.table_ids("| topic |\n|---|\n| start |\n"), ["start"])

    def test_d29_the_main_package_is_the_composition_root(self):
        m = "github.com/projectious-work/aibox"
        pk = {f"{m}/cmd/aibox": {"imports": [f"{m}/internal/mcpserver"], "deps": [f"{m}/internal/mcpserver", L.SDK + "/mcp"]},
              f"{m}/internal/mcpserver": {"imports": [L.SDK + "/mcp"], "deps": [L.SDK + "/mcp"]},
              f"{m}/internal/usecase": {"imports": [], "deps": []}}
        self.assertEqual([p for p in L.architecture_problems(pk, m) if p.startswith("A2")], [])
        pk[f"{m}/cmd/aibox"]["imports"].append(L.SDK + "/mcp")
        self.assertTrue([p for p in L.architecture_problems(pk, m) if p.startswith("A2")])

    def test_d31_knowledge_surface_has_no_cli_half(self):
        import inspect
        from v109 import journeys_contract as K
        src = inspect.getsource(K.j03)
        self.assertIn("cli_reads", src)


class Journeys(unittest.TestCase):
    def test_registered(self):
        from v109 import journeys_surface, journeys_contract  # noqa: F401
        from v109.framework import REGISTRY
        for j in ("J-OI-01", "J-OI-02", "J-OI-03", "J-OI-08", "J-OI-14", "J-OI-23", "J-OI-25", "J-OI-26"):
            self.assertIn(j, REGISTRY)
            self.assertTrue(REGISTRY[j].covers)

    def test_socket_and_self_exec_helpers(self):
        from v109 import journeys_surface as S, journeys_contract as K
        import socket
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            self.assertTrue([x for x in S.inet_sockets(os.getpid()) if x.startswith("tcp:")])
        finally:
            sock.close()
        self.assertEqual([x for x in S.inet_sockets(os.getpid()) if x.startswith("tcp:")], [])
        self.assertEqual(K.exec_of_self({"a.go": 'exec.Command(os.Args[0], "x")', "b.go": 'exec.Command("docker")'}), ["a.go"])


if __name__ == "__main__":
    unittest.main()
