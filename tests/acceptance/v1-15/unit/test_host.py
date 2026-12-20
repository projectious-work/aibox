"""Tests of scripts/verify-v1-15-host.py: refusals, pure helpers, schema, and the fake-engine selftest (no Docker)."""
import argparse
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "scripts" / "verify-v1-15-host.py"
spec = importlib.util.spec_from_file_location("host15", SCRIPT)
host = importlib.util.module_from_spec(spec)
sys.modules["host15"] = host
spec.loader.exec_module(host)


def ns(**kw):
    d = dict(confirm_disposable=True, allow_root=False, output="/nonexistent-dir-v115/out", aibox=None, journey=[])
    d.update(kw)
    return argparse.Namespace(**d)


class Refusals(unittest.TestCase):
    ok = dict(system="Linux", machine="x86_64", euid=1000, docker_host="")

    def test_clean(self):
        self.assertEqual(host.refusals(ns(), **self.ok), [])

    def test_confirm(self):
        self.assertTrue(host.refusals(ns(confirm_disposable=False), **self.ok))

    def test_root(self):
        self.assertTrue(host.refusals(ns(), **{**self.ok, "euid": 0}))
        self.assertEqual(host.refusals(ns(allow_root=True), **{**self.ok, "euid": 0}), [])

    def test_platform(self):
        self.assertTrue(host.refusals(ns(), **{**self.ok, "machine": "arm64"}))
        self.assertTrue(host.refusals(ns(), **{**self.ok, "system": "Darwin"}))

    def test_output(self):
        self.assertTrue(host.refusals(ns(output="relative"), **self.ok))
        self.assertTrue(host.refusals(ns(output="/tmp"), **self.ok))

    def test_remote_engine(self):
        self.assertTrue(host.refusals(ns(), **{**self.ok, "docker_host": "tcp://h:2375"}))


class Pure(unittest.TestCase):
    def test_prefix(self):
        self.assertEqual(host.prefix_replaced(host.OWNER_PREFIX + "/x:1"), host.REGISTRY + "/x:1")

    def test_without_feature(self):
        text = '// c\n{"features": {"./pkfix": {}, "other": {}}}\n'
        out = host.without_feature(text)
        self.assertNotIn("pkfix", out)
        self.assertIn("other", out)

    def test_dependency(self):
        self.assertTrue(host.journey_dependencies(["J-PK-07"]))
        self.assertFalse(host.journey_dependencies(["J-PK-06", "J-PK-07"]))

    def test_classify(self):
        good = [("host", "run", "ps -a"), ("host", "cleanup", "volume rm v"), ("host", "cleanup", "rmi sha256:aa")]
        self.assertEqual(host.classify(good, ["sha256:aa"])[0], 0)
        for bad in ("volume prune --force", "system prune", "rm -v abc", "rm -f abc"):
            self.assertEqual(host.classify([("host", "run", bad)], [])[0], 1, bad)
        self.assertEqual(host.classify([("host", "run", "volume rm v")], [])[0], 1)
        self.assertEqual(host.classify([("host", "cleanup", "rmi sha256:zz")], ["sha256:aa"])[0], 1)

    def test_engine_version(self):
        self.assertEqual(host.engine_version("27.3.1-ce"), "27.3.1")

    def test_mcp_state(self):
        files = host.personal_files()
        st = host.mcp_state(files)
        self.assertTrue(st["hook"])
        self.assertEqual(st["owned"].get(".mcp.json", []), [])


class Evidence(unittest.TestCase):
    schema = json.loads((REPO / "docs/specs/processkit-integration/v1/schemas/host-evidence.schema.json").read_text())
    runinfo = {"commit": "a" * 40, "target": "linux/amd64+docker", "engineKind": "docker", "devcontainerCliVersion": "0.89.0", "engineVersion": "27.3"}

    def doc(self, forbidden=0, check="project_builds"):
        ev = host.Evidence()
        ev.check("J-PK-06", check, True)
        return host.build_document(ev, self.runinfo, ["J-PK-06"], {"calls": 3, "forbiddenCalls": forbidden})

    def test_valid(self):
        host.finalize_evidence(self.doc(), self.schema, [])

    def test_forbidden_calls_refused(self):
        with self.assertRaises(host.Infrastructure):
            host.finalize_evidence(self.doc(forbidden=1), self.schema, [])

    def test_unknown_check_refused(self):
        with self.assertRaises(host.Infrastructure):
            host.finalize_evidence(self.doc(check="made_up"), self.schema, [])

    def test_canary_refused(self):
        c = host.new_canary()
        doc = self.doc()
        doc["run"]["engineVersion"] = "27.3"
        doc["journeys"][0]["checks"][0]["digest"] = "0" * 64
        host.finalize_evidence(doc, self.schema, [c])
        doc["journeys"][0]["checks"][0]["digest"] = c
        with self.assertRaises(host.Infrastructure):
            host.finalize_evidence(doc, self.schema, [c])

    def test_selected_empty_journey_fails(self):
        d = host.build_document(host.Evidence(), self.runinfo, ["J-PK-06"], {"calls": 1, "forbiddenCalls": 0})
        self.assertFalse(d["journeys"][0]["passed"])


class Selftest(unittest.TestCase):
    def run_case(self, case):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "--selftest", "--selftest-case", case], capture_output=True, text=True, timeout=600)

    def test_clean(self):
        cp = self.run_case("clean")
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)

    def test_forbidden_calls_writes_no_evidence(self):
        self.assertEqual(self.run_case("forbidden-calls").returncode, 0)

    def test_leftover_is_reported(self):
        self.assertEqual(self.run_case("leftover").returncode, 0)

    def test_canary_leak_fails(self):
        self.assertEqual(self.run_case("canary").returncode, 0)

    def test_refuses_without_confirm(self):
        cp = subprocess.run([sys.executable, "-I", str(SCRIPT), "--output", "/tmp/v115-nope-xyz"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)
        self.assertIn("--confirm-disposable", cp.stderr)


if __name__ == "__main__":
    unittest.main()
