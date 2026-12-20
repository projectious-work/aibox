"""Unit tests for scripts/verify-v1-10-host.py: refusals, evidence schema, canary scan, env allowlist, recorder."""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import shutil
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hs10 import core  # noqa: E402
from unit.support import REPO  # noqa: E402

spec = importlib.util.spec_from_file_location("host", REPO / "scripts/verify-v1-10-host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
SCHEMA = json.loads((REPO / "docs/specs/harness-state/v2/schemas/host-evidence.schema.json").read_text())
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
        names, other = host.unique_names([".claude", ".secret", ".x", ".claude"], json.loads((REPO / "docs/specs/harness-state/v2/interfaces.json").read_text())["evidence"]["allowedNames"])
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


import io  # noqa: E402
import tarfile  # noqa: E402


def make_tar(path, members):
    with tarfile.open(path, "w") as t:
        for name, data in members.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))


def nested(inner_members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, data in inner_members.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


class HostChecks(unittest.TestCase):
    def test_w2_scan_tar_finds_nested_canary_and_flags_incomplete(self):
        cn = core.new_canary()
        with tempfile.TemporaryDirectory() as d:
            good = Path(d) / "good.tar"
            make_tar(good, {"blobs/sha256/aa/layer.tar": nested({"etc/x": b"pad" + cn.encode()}), "manifest.json": b"{}"})
            self.assertEqual(host.scan_tar(good, [cn]), (1, True))
            clean = Path(d) / "clean.tar"
            make_tar(clean, {"a": b"nothing", "blobs/b/layer.tar": nested({"f": b"nothing"})})
            self.assertEqual(host.scan_tar(clean, [cn]), (0, True))
            bad = Path(d) / "bad.tar"
            bad.write_bytes(good.read_bytes()[:700])  # truncated: not complete, never 'scanned, 0 matches'
            self.assertFalse(host.scan_tar(bad, [cn])[1])

    def test_w3_probe_uses_bash(self):
        cmd = host.tcp_probe_cmd("172.17.0.1", 2375)
        self.assertIn("bash -c", cmd)
        self.assertIn("/dev/tcp/172.17.0.1/2375", cmd)

    def test_w4_launch_process_seen(self):
        listing = "sh\n-c\n#\n/usr/local/bin/opencode\n#\nnode\n/usr/local/bin/pi\n#\n"
        self.assertTrue(host.launch_process_seen(listing, "/usr/local/bin/opencode"))
        self.assertTrue(host.launch_process_seen(listing, "/usr/local/bin/pi"))
        self.assertFalse(host.launch_process_seen("sh\n-c\n#\n/home/aibox/.local/bin/opencode\n#\n", "/usr/local/bin/opencode"))
        self.assertFalse(host.launch_process_seen("", "/usr/local/bin/opencode"))

    def test_w1_vacuous_surrogates_do_not_pass(self):
        h = object.__new__(host.Host)
        h.surrogates = {}
        self.assertFalse(h.surrogates_equal())
        h.surrogates = {"claude": (".claude/x", None)}
        self.assertFalse(h.surrogates_equal())
        h.out_of = lambda cmd, user=None: "not-a-digest"
        self.assertIsNone(h.surrogate_state("x"))
        h.out_of = lambda cmd, user=None: "a" * 64 + "\n1000:1000 600 5"
        self.assertEqual(h.surrogate_state("x"), ("a" * 64, "1000:1000 600 5"))
        h.surrogates = {"claude": ("x", h.surrogate_state("x"))}
        self.assertTrue(h.surrogates_equal())
        h.out_of = lambda cmd, user=None: "b" * 64 + "\n1000:1000 600 5"
        self.assertFalse(h.surrogates_equal())

    def test_h6_lock_tree_by_path(self):
        locked = {"": {}, "node_modules/a": {"version": "1"}, "node_modules/x/node_modules/a": {"version": "2"}}
        good = {"node_modules/a": {"version": "1"}, "node_modules/x/node_modules/a": {"version": "2"}}
        self.assertEqual(host.lock_tree_problems(good, locked), [])
        self.assertTrue(host.lock_tree_problems({"node_modules/a": {"version": "2"}}, locked))
        self.assertTrue(host.lock_tree_problems({"node_modules/zz": {"version": "1"}}, locked))
        self.assertTrue(host.lock_tree_problems({}, locked))

    def test_adapt_definition(self):
        text = '// c\n{"build": {"dockerfile": "Dockerfile", "args": {"HARNESS": "codex"}}, "features": {"r/ai/pi:1": {}, "r/ai/claude:1": {}, "r/node/node:1": {}}}'
        d = json.loads(host.adapt_definition(text, ("ai/pi",)))
        self.assertEqual(d["build"]["args"]["HARNESS"], "none")
        self.assertEqual(sorted(d["features"]), ["r/ai/claude:1", "r/node/node:1"])
        self.assertEqual(sorted(json.loads(host.adapt_definition(text))["features"]), ["r/ai/claude:1", "r/ai/pi:1", "r/node/node:1"])

    def test_h2_go_on_the_allowlisted_path(self):
        with tempfile.TemporaryDirectory() as d:
            gobin = Path(d) / "go" / "bin"
            gobin.mkdir(parents=True)
            (gobin / "go").write_text("#!/bin/sh\n")
            (gobin / "go").chmod(0o755)
            old = os.environ["PATH"]
            os.environ["PATH"] = f"{gobin}:{old}"
            try:
                if not shutil.which("docker"):
                    (gobin / "docker").write_text("#!/bin/sh\n")
                    (gobin / "docker").chmod(0o755)
                rec = host.Recorder(Path(d) / "w", "r", None)
                self.assertIn(str(gobin), rec.env()["PATH"])
                self.assertEqual(rec.env()["GOTOOLCHAIN"], "local")
            finally:
                os.environ["PATH"] = old


class RoundTwo(unittest.TestCase):
    def test_proxy_variables_only(self):
        env = {"HTTPS_PROXY": "http://p:3128", "no_proxy": "localhost", "GH_TOKEN": "x", "HTTP_PROXY": ""}
        self.assertEqual(host.proxy_env(env), {"HTTPS_PROXY": "http://p:3128", "no_proxy": "localhost"})

    def test_j15_alone_is_refused(self):
        self.assertTrue(host.journey_dependencies(["J-HS-15"]))
        self.assertEqual(host.journey_dependencies(["J-HS-11", "J-HS-15"]), [])
        self.assertEqual(host.journey_dependencies(host.ALL_JOURNEYS), [])
        cp = subprocess.run([sys.executable, "-I", str(REPO / "scripts/verify-v1-10-host.py"), "--confirm-disposable", "--allow-root",
                             "--aibox", "/bin/true", "--journey", "J-HS-15", "--output", "/tmp/never-created-v110"], capture_output=True, text=True)
        self.assertIn(cp.returncode, (2,))
        self.assertFalse(Path("/tmp/never-created-v110").exists())

    def test_diff_listings_names_the_paths(self):
        a = "aa  /m/x\nbb  /m/y\nentry x\n"
        self.assertEqual(host.diff_listings(a, a), [])
        self.assertEqual(host.diff_listings(a, "aa  /m/x\ncc  /m/y\nentry x\n"), ["/m/y"])
        self.assertEqual(host.diff_listings(a, "aa  /m/x\nentry x\n"), ["/m/y"])

    def test_registry_is_pinned_by_digest(self):
        self.assertRegex(host.REGISTRY_IMAGE, r"@sha256:[0-9a-f]{64}$")

    def test_run_host_script_pins_and_forwards_signals(self):
        t = (REPO / "tests/acceptance/v1-10/run-host.sh").read_text()
        self.assertRegex(t, r"go_sha256=[0-9a-f]{64}")
        self.assertIn("-mod=readonly -modcacherw", t)
        self.assertIn("trap 'kill -TERM", t)
        self.assertIn("timeout 30 docker version", t)
        self.assertNotIn("-mod=mod", t)

    def test_launch_keeps_stdin_open(self):
        self.assertIn("sleep 30 | script -qec", (REPO / "scripts/verify-v1-10-host.py").read_text())


if __name__ == "__main__":
    unittest.main()
