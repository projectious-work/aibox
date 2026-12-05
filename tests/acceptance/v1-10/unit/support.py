"""Shared helpers for the unit tests: build wrapper executables around the fake product."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
REPO = SUITE.parents[2]
FAKE = HERE / "fakes" / "fake_product.py"
RUNNER = SUITE / "runner.py"


def wrapper(path: Path, role: str, mutations=()):
    path.write_text("#!/bin/sh\nexec %s %s %s %s \"$@\"\n" % (
        sys.executable, FAKE, role, ",".join(mutations) or "-"))
    path.chmod(0o755)
    return path


def make_product(root: Path, mutations=()):
    root.mkdir(parents=True, exist_ok=True)
    return (wrapper(root / "aibox", "aibox", mutations), wrapper(root / "aibox-harness-test", "harness-test", mutations),
            wrapper(root / "aibox-harness", "harness-shipped", mutations))


def run_suite(workdir: Path, mutations=(), journeys=(), extra=(), repo=None):
    """Run the suite against the fake; return (exit code, summary dict, evidence dir)."""
    prod = make_product(workdir / "product", mutations)
    ev = workdir / "evidence"
    cmd = [sys.executable, "-I", str(RUNNER), "--aibox", str(prod[0]), "--harness-test", str(prod[1]), "--shipped", str(prod[2]),
           "--evidence", str(ev), "--permission-mode", "self", "--work-dir", str(workdir), "--repo", str(repo or REPO), *extra]
    for j in journeys:
        cmd += ["--journey", j]
    cp = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    try:
        summary = json.loads((ev / "summary.json").read_text())
    except (OSError, ValueError):
        summary = {}
    return cp.returncode, summary, ev, cp


def failed_journeys(summary):
    return sorted(j["journey"] for j in summary.get("journeys", []) if j["outcome"] == "failed")
