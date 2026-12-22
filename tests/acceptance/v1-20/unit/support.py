"""Shared helpers of the unit tests: wrapper executables around the fake aibox and the suite runner.

The fake wraps the reference model of the specification (`scripts/spec/migration_reference.py`), which needs `jsonschema`. The
gate image has none, so the fake runs under the interpreter named by MG20_FAKE_PYTHON (default: this one); the runner itself is
stdlib only and runs under any Python 3.11+."""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
REPO = SUITE.parents[2]
FAKE = HERE / "fakes" / "fake_aibox.py"
RUNNER = SUITE / "runner.py"


def fake_python() -> str:
    return os.environ.get("MG20_FAKE_PYTHON") or sys.executable


def fake_available() -> bool:
    return subprocess.run([fake_python(), "-c", "import jsonschema"], capture_output=True).returncode == 0


def make_fake(directory: Path, faults=()) -> tuple:
    """Two executables, `aibox` (no seams) and `aibox-mgtest`, over the fake with the planted faults."""
    directory.mkdir(parents=True, exist_ok=True)
    out = []
    for mode, name in (("normal", "aibox"), ("mgtest", "aibox-mgtest")):
        p = directory / name
        p.write_text('#!/bin/sh\nexec %s -W ignore %s %s %s "$@"\n' % (fake_python(), FAKE, ",".join(faults) or "-", mode))
        p.chmod(0o755)
        out.append(p)
    return tuple(out)


def run_suite(directory: Path, faults=(), journeys=(), extra=()) -> dict:
    """Run the suite against a fake; returns the summary.json of the evidence plus the exit code."""
    aibox, mgtest = make_fake(directory / "bin", faults)
    ev = directory / "evidence"
    argv = [sys.executable, "-I", "-B", str(RUNNER), "--aibox", str(aibox), "--aibox-mgtest", str(mgtest), "--evidence", str(ev), "--work-dir", str(directory / "work")]
    for j in journeys:
        argv += ["--journey", j]
    (directory / "work").mkdir(exist_ok=True)
    cp = subprocess.run(argv + list(extra), capture_output=True, text=True, timeout=3000)
    summary = json.loads((ev / "summary.json").read_text()) if (ev / "summary.json").is_file() else {}
    summary["exit"] = cp.returncode
    summary["stderr"] = cp.stderr[-2000:]
    return summary


def outcomes(summary: dict) -> dict:
    return {j["journey"]: j["outcome"] for j in summary.get("journeys", [])}
