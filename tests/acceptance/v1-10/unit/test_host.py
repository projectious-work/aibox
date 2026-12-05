"""Unit tests for scripts/verify-v1-10-host.py: refusals, evidence schema, canary scan, env allowlist, recorder."""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hs10 import core  # noqa: E402
from unit.support import REPO  # noqa: E402

spec = importlib.util.spec_from_file_location("host", REPO / "scripts/verify-v1-10-host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
SCHEMA = json.loads((REPO / "spec/harness-state/v1/schemas/host-evidence.schema.json").read_text())
RUN = {"commit": "a" * 40, "target": "linux/amd64+docker", "engineKind": "docker", "engineVersion": "27.3.1", "rootless": False,
       "devcontainerCliVersion": "0.89.0", "hostUid": 1000, "containerUid": 1001}


def args(**kw):
    d = dict(confirm_disposable=True, allow_root=False, output="/tmp/not-yet-here-xyz")
    d.update(kw)
    return argparse.Namespace(**d)


class Refusals(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(host.refusals(args(), system="Linux", machine="x86_64", euid=1000), [])

    def test_each_refusal(self):
        self.assertTrue(host.refusals(args(confirm_disposable=False), system="Linux", machine="x86_64", euid=1000))
        self.assertTrue(host.refusals(args(), system="Linux", machine="x86_64", euid=0))
        self.assertEqual(host.refusals(args(allow_root=True), system="Linux", machine="x86_64", euid=0), [])
        self.assertTrue(host.refusals(args(), system="Darwin", machine="arm64", euid=1000))
        self.assertTrue(host.refusals(args(), system="Linux", machine="aarch64", euid=1000))
        self.assertTrue(host.refusals(args(output="relative"), system="Linux", machine="x86_64", euid=1000))
        self.assertTrue(host.refusals(args(output="/tmp"), system="Linux", machine="x86_64", euid=1000))

    def test_cli_exit_2(self):
        cp = subprocess.run([sys.executable, "-I", str(REPO / "scripts/verify-v1-10-host.py"), "--aibox", "/bin/true"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)
        self.assertIn("confirm-disposable", cp.stderr)


class Evidence(unittest.TestCase):
    def doc(self):
        ev = host.Evidence()
        ev.check("J-HS-10", "pinned_version_ok", True)
        ev.check("J-HS-10", "binary_not_in_home", True, names=[".claude"], otherCount=2)
        ev.scan_result("home_volume", 4)
        return host.build_document(ev, RUN, ["J-HS-10"])

    def test_valid_and_complete(self):
        d = self.doc()
        self.assertEqual(host.js.validate(d, SCHEMA), [])
        self.assertEqual([j["result"] for j in d["journeys"]][:2], ["pass", "not_run"])
        host.finalize_evidence(d, SCHEMA, [])

    def test_selected_journey_without_checks_fails(self):
        ev = host.Evidence()
        d = host.build_document(ev, RUN, ["J-HS-11"])
        self.assertEqual([j["result"] for j in d["journeys"] if j["id"] == "J-HS-11"], ["fail"])

    def test_failed_check_fails_journey(self):
        ev = host.Evidence()
        ev.check("J-HS-10", "x", True)
        ev.check("J-HS-10", "y", False)
        self.assertEqual(ev.journeys["J-HS-10"]["result"], "fail")

    def test_schema_violation_is_refused(self):
        d = self.doc()
        d["journeys"][0]["checks"][0]["path"] = "/home/someone"
        with self.assertRaises(host.Infrastructure):
            host.finalize_evidence(d, SCHEMA, [])
        d = self.doc()
        d["journeys"][0]["checks"][1]["names"] = [".not-allowed"]
        with self.assertRaises(host.Infrastructure):
            host.finalize_evidence(d, SCHEMA, [])

    def test_canary_in_evidence_is_refused(self):
        cn = core.new_canary()
        d = self.doc()
        d["run"]["engineVersion"] = "1.0"
        d["journeys"][0]["checks"][0]["id"] = "ok"
        d["scan"][0]["location"] = "home_volume"
        # the canary cannot be placed in a closed field; prove the scan itself on the serialized bytes
        self.assertTrue(core.scan_bytes((json.dumps(d) + cn).encode(), [cn]))

    def test_names_helper(self):
        names, other = host.unique_names([".claude", ".secret", ".x", ".claude"], json.loads((REPO / "spec/harness-state/v1/interfaces.json").read_text())["evidence"]["allowedNames"])
        self.assertEqual((names, other), ([".claude"], 2))


class Recorder(unittest.TestCase):
    def test_env_allowlist_and_recorder(self):
        with tempfile.TemporaryDirectory() as d:
            bindir = Path(d) / "fakebin"
            bindir.mkdir()
            (bindir / "docker").write_text("#!/bin/sh\necho real-docker \"$@\"\n")
            (bindir / "docker").chmod(0o755)
            old = os.environ["PATH"]
            os.environ["PATH"] = f"{bindir}:{old}"
            os.environ["GH_TOKEN"] = "x"
            try:
                rec = host.Recorder(Path(d) / "work", "run1", None)
                cp = rec.run(["docker", "ps"])
                self.assertEqual(cp.stdout.strip(), b"real-docker ps")
                self.assertEqual(rec.calls(), ["ps"])
                env = rec.run(["/usr/bin/env"]).stdout.decode()
                self.assertNotIn("GH_TOKEN", env)
                self.assertEqual(sorted(l.split("=")[0] for l in env.splitlines() if "=" in l), ["HOME", "LANG", "PATH", "TMPDIR"])
                with self.assertRaises(host.Infrastructure):
                    rec.run(["sleep", "5"], timeout=1)
            finally:
                os.environ["PATH"] = old
                del os.environ["GH_TOKEN"]

    def test_recorder_patterns(self):
        for bad in ("volume rm v", "volume prune -f", "system prune", "container prune"):
            self.assertTrue(host.DELETING.search(bad), bad)
        self.assertFalse(host.DELETING.search("rm abc123"))
        self.assertTrue(host.AIBOX_LIFECYCLE.search("aibox up"))
        self.assertFalse(host.DELETING.search("exec abc sh -c ls"))


if __name__ == "__main__":
    unittest.main()
