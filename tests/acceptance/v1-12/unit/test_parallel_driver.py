"""Unit tests of scripts/run-acceptance-parallel.py with a fake suite: journeys run as separate processes, a journey that never ends
fails with its own name at the time limit (monotonic), a crash without a summary fails with its name, and an option the suite does not know
is dropped for it."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
DRIVER = REPO / "scripts" / "run-acceptance-parallel.py"

FAKE = r'''#!/bin/sh
case "$1" in
  --help) echo "usage: run.sh [--aibox A] [--evidence E] [--journey J]"; exit 0;;
  --list) echo "J-X-01 offline implemented"; echo "J-X-02 offline implemented"; echo "J-X-03 offline implemented"; echo "J-X-09 host host"; exit 0;;
esac
ev=""; j=""; seen_theme=0
while [ $# -gt 0 ]; do case "$1" in --evidence) ev=$2; shift 2;; --journey) j=$2; shift 2;; --aibox-theme) seen_theme=1; shift 2;; *) shift;; esac; done
mkdir -p "$ev"
[ "$seen_theme" = 0 ] || { echo "the suite got an option it does not know" >&2; exit 2; }
case "$j" in
  J-X-01) out=passed;;
  J-X-02) sleep 60; exit 0;;
  J-X-03) exit 3;;
esac
printf '{"spec":"fake@v1","commit":"abc","journeys":[{"journey":"%s","outcome":"%s","checksPassed":1,"checksFailed":0}]}' "$j" "$out" > "$ev/summary.json"
'''


class Driver(unittest.TestCase):
    def test_timeout_and_crash_name_the_journey(self):
        with tempfile.TemporaryDirectory() as d:
            suite = Path(d) / "fake-suite"
            suite.mkdir()
            run = suite / "run.sh"
            run.write_text(FAKE)
            run.chmod(run.stat().st_mode | stat.S_IXUSR)
            ev = Path(d) / "ev"
            cp = subprocess.run([sys.executable, "-I", str(DRIVER), "--evidence", str(ev), "--suite", str(suite), "--jobs", "3", "--timeout", "2",
                                 "--", "--aibox", "/bin/true", "--aibox-theme", "/bin/true"], capture_output=True, text=True, timeout=60)
            self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
            s = json.loads((ev / "summary.json").read_text())
            by = {r["journey"]: r for r in s["journeys"]}
            self.assertEqual(sorted(by), ["J-X-01", "J-X-02", "J-X-03"], "the host journey is not run")
            self.assertEqual(by["J-X-01"]["outcome"], "passed")
            self.assertEqual(by["J-X-02"]["outcome"], "timeout")
            self.assertIn("TIMEOUT: journey J-X-02 exceeded 2s", (ev / "fake-suite" / "J-X-02.txt").read_text())
            self.assertIn("J-X-02", cp.stdout)
            self.assertEqual(by["J-X-03"]["outcome"], "no_summary")
            self.assertLess(by["J-X-02"]["seconds"], 20)
            self.assertEqual(s["counts"], {"passed": 1, "failed": 2, "total": 3})


if __name__ == "__main__":
    unittest.main()
