"""Controls of the checks that need no product: invariants, text checks, the fake and missing inputs."""

import json
import os
import subprocess
import tempfile
import unittest

from support import Env, run

from tb21 import expect, fake, g_attacks, g_contract, g_scenarios
from tb21.check import Checks
from tb21.invariants import vector_violations
from tb21.world import World


class Calls:
    number = 1

    def __init__(self, *calls):
        self.calls = [{"role": role, "argv": argv} for role, argv in calls]


class Invariants(unittest.TestCase):
    def setUp(self):
        self.env = Env("refuse")
        self.w = World(self.env.aibox, self.env.work, "inv")
        self.w.write_files({".devcontainer/devcontainer.json": {"image": "i"}})

    def tearDown(self):
        self.env.close()

    def vector(self, *extra):
        w = self.w
        return ["up", "--workspace-folder", w.root, "--config", w.config, "--docker-path", w.runtime, *extra]

    def test_contracted_vectors_pass(self):
        good = self.vector("--mount-workspace-git-root", "false", "--frozen-lockfile")
        self.assertEqual(vector_violations(self.w, Calls(("devcontainer", good))), [])

    def test_each_violation_is_reported(self):
        w = self.w
        for role, argv in [("devcontainer", self.vector()),
                           ("devcontainer", self.vector("--frozen-lockfile", "--mount-workspace-git-root", "false")),
                           ("devcontainer", ["build", "--override-config", "x"]),
                           ("devcontainer", ["read-configuration", "--include-merged-configuration"]),
                           ("docker", ["rm", "-f", "c1" * 32]), ("docker", ["kill", "c1" * 32]),
                           ("docker", ["pause", "name"]), ("docker", ["system", "prune"])]:
            with self.subTest(argv=argv):
                self.assertTrue(vector_violations(w, Calls((role, argv))))

    def test_the_fake_mounts_the_parent_without_the_option(self):
        result = run("refuse", "j-tr-17-fake-mounts-parent-without-option")
        self.assertEqual(result["outcome"], "passed", result)


class Fake(unittest.TestCase):
    def inspect(self, container):
        f = fake.Fake.__new__(fake.Fake)
        f.cfg, f.st = {}, {"images": [], "volumes": {}, "containers": {}}
        return fake.inspect_doc(f, dict({"id": "c1" * 32, "status": "running"}, **container))["HostConfig"]

    def test_what_a_scenario_states_is_reported_in_host_config(self):
        self.assertIs(self.inspect({})["Privileged"], False)
        self.assertIs(self.inspect({"privileged": True})["Privileged"], True)
        self.assertEqual(self.inspect({"pidMode": "host", "capAdd": ["SYS_ADMIN"]})["CapAdd"], ["SYS_ADMIN"])
        s25 = g_scenarios.scenario("s25-up-forbidden-runtime")["createdContainer"]
        self.assertIs(self.inspect(s25)["Privileged"], True)


class Rulings(unittest.TestCase):
    """The changed rules: each still refuses what it has to."""

    def world(self, name):
        env = Env("refuse")
        self.addCleanup(env.close)
        return World(env.aibox, env.work, name)

    def test_the_probe_allows_three_calls_only(self):
        probe = [{"role": role, "argv": list(argv)} for role, argv in expect.PROBE]
        self.assertEqual(expect.beyond_probe(probe), [])
        for role, argv in [("docker", ["ps", "-a"]), ("docker", ["--version"]), ("devcontainer", ["up"]),
                           ("docker", ["info"]), ("docker", ["context", "inspect", "other"])]:
            self.assertTrue(expect.beyond_probe(probe + [{"role": role, "argv": argv}]), argv)

    def test_a_forbidden_mount_appears_only_at_the_stop(self):
        w = self.world("stop")
        cid = "c1" * 32
        w.cfg["containers"] = [{"id": cid, "status": "running", "labels": {}, "mounts": []}]
        w.cfg["changes"] = [{"afterCall": "stop", "addMounts": [{"Type": "bind", "Source": "/x", "Destination": "/h"}],
                             "path": "", "content": ""}]
        w.save_cfg()
        with fake.Fake(w.sdir) as f:
            f.after_call("ps", ["ps"])
            self.assertEqual(f.st["containers"][cid]["mounts"], [])
            f.after_call("stop", ["stop", "--time", "10", cid])
            self.assertEqual([m["Destination"] for m in f.st["containers"][cid]["mounts"]], ["/h"])

    def test_a_killed_step_gets_the_fault(self):
        from tb21.cases import KILL, Side
        from tb21 import spec as S
        env = Env("refuse")
        self.addCleanup(env.close)
        side = Side(S.attack_cases()["pause-crash-status"], "twin", env.aibox, env.work, Checks())
        side.setup()
        self.assertEqual([(f["call"], f["onCommand"]) for f in side.w.cfg["faults"] if f["effect"] == KILL],
                         [("build", 1)])

    def test_an_earlier_remove_is_confirmed_and_the_last_step_is_not(self):
        from tb21.cases import Side
        from tb21 import spec as S
        env = Env("refuse")
        self.addCleanup(env.close)
        side = Side(S.attack_cases()["changed-after-remove"], "attack", env.aibox, env.work, Checks())
        side.setup()
        self.assertIn("--yes", side.approval("remove", "d", earlier=True))
        self.assertEqual(side.approval("up", "d", earlier=True), [])
        self.assertEqual(side.approval("up", "d"), [])

    def test_the_deep_edit_calls_the_granted_tool(self):
        called = []
        original = World.mcp
        World.mcp = lambda w, tool, args, **kw: (called.append((tool, len(w.grants))), original(w, tool, args, **kw))[1]
        try:
            run("refuse", "feature-deep-edit")
        finally:
            World.mcp = original
        self.assertEqual(called, [(g_attacks.TOOL, 1), (g_attacks.TOOL, 1)])

    def test_a_seeded_compose_record_names_the_services(self):
        rec = {"result": {"target": {}}}
        members = [{"id": "c1", "role": "primary", "service": "app"}, {"id": "c2", "role": "sidecar", "service": "db"}]
        g_scenarios.compose_result(rec, members, self.world("rec"))
        data = rec["result"]["data"]
        self.assertEqual([m["service"] for m in data["compose"]["members"]], ["app", "db"])
        self.assertEqual(rec["result"]["target"]["resourceId"], "c1")


class Texts(unittest.TestCase):
    def test_removing_one_not_claimed_item_fails_the_check(self):
        claims = g_contract.CLAIMS["notClaimed"]
        page = "## What aibox does not claim\n\n" + "".join("- %s.\n" % c for c in claims)
        self.assertEqual(g_contract.missing_statements(page, claims), [])
        for i, claim in enumerate(claims):
            less = "".join("- %s.\n" % c for j, c in enumerate(claims) if j != i)
            self.assertEqual(g_contract.missing_statements(less, claims), [claim])

    def test_markdown_marks_and_line_breaks_do_not_matter(self):
        claim = g_contract.CLAIMS["holds"]
        words = claim.split()
        page = "> **%s**\n> %s\n" % (" ".join(words[:5]), " ".join(words[5:]))
        self.assertEqual(g_contract.missing_statements(page, [claim]), [])


class Runner(unittest.TestCase):
    def test_a_missing_binary_is_skipped_not_passed(self):
        result = run("refuse", "j-lc-43-swap-after-read", trtest=None)
        self.assertEqual(result["outcome"], "skipped", result)

    def test_a_case_without_checks_is_not_passed(self):
        import runner
        self.assertEqual(runner.run_case(None, "x", "g", lambda ck: None)["outcome"], "failed")
        self.assertEqual(runner.run_case(None, "x", "g", lambda ck: Checks().check(True, "other"))["outcome"], "failed")


if __name__ == "__main__":
    unittest.main()
