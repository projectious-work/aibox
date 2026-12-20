"""The host verifier shows each kind of check able to fail: its own selftest runs the three journeys against fixtures (good run passes, every
planted defect fails the check it belongs to, an empty journey fails, the evidence schema refuses what it must)."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "scripts" / "verify-v1-18-host.py"


class HostSelftest(unittest.TestCase):
    def test_selftest_passes(self):
        cp = subprocess.run([sys.executable, "-I", str(SCRIPT), "--selftest"], capture_output=True, text=True, timeout=600)
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn("selftest ok", cp.stdout)

    def test_the_exec_layer_fails_on_the_old_commands(self):
        """M2: ReviewHost.sh as it was (login form with 2>&1, the variable as a prefix of the first command) must fail the stand-in `docker exec`."""
        import importlib.util
        import shlex
        spec = importlib.util.spec_from_file_location("v118host", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["v118host"] = mod
        spec.loader.exec_module(mod)
        self.assertEqual(mod.exec_layer_problems(), [])

        def old_sh(self, name, cmd, *, stdin=None, timeout=120, login=False, env=None, stdout_only=False):
            pre = "".join(f"{k}={shlex.quote(v)} " for k, v in (env or {}).items())
            full = f"bash -lic {shlex.quote(cmd)} 2>&1" if login else f"{pre}{cmd} 2>&1"
            cp = self.exec_in(name, full, stdin=stdin, timeout=timeout, env=None)
            return cp.returncode, cp.stdout.decode(errors="replace").strip()

        saved = mod.ReviewHost.sh
        mod.ReviewHost.sh = old_sh
        try:
            problems = mod.exec_layer_problems()
        finally:
            mod.ReviewHost.sh = saved
        text = " ".join(problems)
        self.assertIn("login form", text)            # the doctor JSON is not returned
        self.assertIn("follows cd", text)             # the variable is not visible after cd
        self.assertIn("missing terminal", text)       # dash is refused for the wrong reason

    def test_refusals(self):
        for argv in ([], ["--aibox", "/bin/true", "--output", "/x/new"], ["--confirm-disposable", "--output", "relative", "--aibox", "/bin/true"],
                     ["--confirm-disposable", "--allow-root", "--aibox", "/bin/true", "--output", "/nonexistent-new-dir", "--journey", "J-RV-01"]):
            cp = subprocess.run([sys.executable, "-I", str(SCRIPT), *argv], capture_output=True, text=True, timeout=60)
            self.assertEqual(cp.returncode, 2, (argv, cp.stdout + cp.stderr))

    def test_run_host_script_needs_the_target_and_an_absolute_new_output(self):
        sh = REPO / "tests/acceptance/v1-18/run-host.sh"
        for argv in ([], ["debian-13-arm64", "--output", "/x/new"], ["debian-13-amd64"], ["debian-13-amd64", "--output", "rel"]):
            cp = subprocess.run(["bash", str(sh), *argv], capture_output=True, text=True, timeout=60)
            self.assertEqual(cp.returncode, 2, (argv, cp.stderr))


if __name__ == "__main__":
    unittest.main()
