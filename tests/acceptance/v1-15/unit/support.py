"""Shared helpers for the unit tests: wrapper executables around the fake product, and the suite runner."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
REPO = SUITE.parents[2]
FAKE = HERE / "fakes" / "fake_product.py"
RUNNER = SUITE / "runner.py"


def wrapper(path: Path, repo: Path, role: str, mutations=()):
    path.write_text('#!/bin/sh\nexec %s %s %s %s %s "$@"\n' % (sys.executable, FAKE, repo, role, ",".join(mutations) or "-"))
    path.chmod(0o755)
    return path


def make_product(root: Path, repo: Path, mutations=()):
    root.mkdir(parents=True, exist_ok=True)
    return wrapper(root / "aibox", repo, "aibox", mutations), wrapper(root / "aibox-harness", repo, "harness", mutations)


def run_suite(workdir: Path, repo: Path, mutations=(), journeys=(), extra=(), tools=None, product=True):
    """Run the suite against the fake; return (exit code, summary dict, evidence dir, completed process)."""
    workdir.mkdir(parents=True, exist_ok=True)
    ev = workdir / "evidence"
    cmd = [sys.executable, "-I", str(RUNNER), "--evidence", str(ev), "--work-dir", str(workdir), "--repo", str(repo)]
    if product:
        a, h = make_product(workdir / "product", repo, mutations)
        cmd += ["--aibox", str(a), "--aibox-harness", str(h)]
    if tools:
        cmd += ["--go", str(tools / "go"), "--hugo", str(tools / "hugo")]
    for j in journeys:
        cmd += ["--journey", j]
    cmd += list(extra)
    cp = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    try:
        summary = json.loads((ev / "summary.json").read_text())
    except (OSError, ValueError):
        summary = {}
    return cp.returncode, summary, ev, cp


def failed_journeys(summary):
    return sorted(j["journey"] for j in summary.get("journeys", []) if j["outcome"] == "failed")


def failures_of(ev: Path, jid: str) -> list[str]:
    d = json.loads((ev / "journeys" / f"{jid}.json").read_text())
    return [f"{f['case']}: {f['check']}" if f["case"] else f["check"] for f in d["failures"]]
