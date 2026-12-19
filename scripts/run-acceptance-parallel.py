#!/usr/bin/env python3
"""Run the journeys of one or more acceptance suites as separate processes, a few at a time, each with a time limit.

  run-acceptance-parallel.py --evidence DIR [--jobs N] [--timeout SECONDS] --suite tests/acceptance/v1-12 [--suite ...] -- RUNNER_ARGS...

Every suite directory has a run.sh whose `--list` names the implemented journeys. Each journey runs as its own run.sh process
with `--journey ID --evidence DIR/<suite>/<ID>`; RUNNER_ARGS (the executables, --repo, ...) go to every run.sh, except that an
option a suite's `--help` does not know is dropped for it (the V1-11 runner has no --aibox-theme).

Why: the journeys are independent (each has its own sandbox), so they run in parallel (default 4, ACCEPTANCE_JOBS, the machine
has 8 shared cores); and a journey that waits for something that never comes ends at the time limit (default 900 s of
monotonic time, ACCEPTANCE_JOURNEY_TIMEOUT) and fails with its own name, instead of holding the gate. Wall-clock jumps
(a suspended machine) are not counted: the limit uses time.monotonic().

The pinned Starship (J-TH-08) is /opt/aibox/pinned/starship of the gate image (tools/docs-build/Containerfile); AIBOX_ACCEPTANCE_STARSHIP overrides it.
Without either J-TH-08 fails with "missing input: starship".

Writes DIR/summary.json (counts, one record per journey, the suites' spec and commit) and prints a table. Exit 0: every journey
passed; 1: a journey failed, timed out or left no summary; 2: usage error.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def known_options(run_sh: Path) -> set[str]:
    cp = subprocess.run([str(run_sh), "--help"], capture_output=True, text=True)
    out = cp.stdout + cp.stderr
    return {w.strip(",[]=") for w in out.replace("\n", " ").split() if w.startswith("--")}


def filter_args(args: list[str], known: set[str]) -> list[str]:
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("--") and a not in known:
            i += 2 if i + 1 < len(args) and not args[i + 1].startswith("--") else 1
            continue
        out.append(a)
        i += 1
    return out


def run_one(suite: Path, jid: str, args: list[str], ev: Path, limit: float) -> dict:
    jdir = ev / jid
    jdir.mkdir(parents=True, exist_ok=True)
    log = ev / f"{jid}.txt"
    t0 = time.monotonic()
    with open(log, "w") as lf:
        p = subprocess.Popen([str(suite / "run.sh"), *args, "--evidence", str(jdir), "--journey", jid], stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(timeout=limit)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            rc = 124
            lf.write(f"\nTIMEOUT: journey {jid} exceeded {limit:.0f}s (monotonic time)\n")
    took = time.monotonic() - t0
    rec: dict = {"journey": jid, "exit": rc, "seconds": round(took, 1), "log": str(log)}
    if timed_out:
        rec.update(outcome="timeout", firstFailures=[f"exceeded the limit of {limit:.0f}s"])
        return rec
    try:
        s = json.loads((jdir / "summary.json").read_text())
        mine = next(j for j in s["journeys"] if j["journey"] == jid)
        rec.update(outcome=mine["outcome"], checksPassed=mine.get("checksPassed"), checksFailed=mine.get("checksFailed"),
                   firstFailures=mine.get("firstFailures", []), spec=s.get("spec"), commit=s.get("commit"))
        if s.get("infrastructureError"):
            rec.update(outcome="infrastructure_error", firstFailures=[s["infrastructureError"][:300]])
    except (OSError, ValueError, StopIteration, KeyError):
        rec.update(outcome="no_summary", firstFailures=[f"run.sh exited {rc} and left no summary"])
    if rc != 0 and rec["outcome"] == "passed":
        rec["outcome"] = "failed"
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--suite", action="append", required=True)
    ap.add_argument("--jobs", type=int, default=int(os.environ.get("ACCEPTANCE_JOBS", "4")))
    ap.add_argument("--timeout", type=float, default=float(os.environ.get("ACCEPTANCE_JOURNEY_TIMEOUT", "900")))
    ap.add_argument("rest", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    rest = a.rest[1:] if a.rest[:1] == ["--"] else a.rest
    star = os.environ.get("AIBOX_ACCEPTANCE_STARSHIP") or ("/opt/aibox/pinned/starship" if Path("/opt/aibox/pinned/starship").is_file() else "")
    if star and "--starship" not in rest:
        rest = [*rest, "--starship", star]  # J-TH-08 (TH-120): the pinned Starship, extracted from the verified archive of pins.json
    ev = Path(a.evidence).resolve()
    ev.mkdir(parents=True, exist_ok=True)
    work: list[tuple[Path, str, list[str], Path]] = []
    for s in a.suite:
        suite = Path(s).resolve()
        listing = subprocess.run([str(suite / "run.sh"), "--list", "--evidence", str(ev / f"list-{suite.name}")], capture_output=True, text=True)
        if listing.returncode != 0:
            print(f"cannot list the journeys of {suite}: {listing.stderr.strip()[-300:]}", file=sys.stderr)
            return 2
        args = filter_args(rest, known_options(suite / "run.sh"))
        for line in listing.stdout.splitlines():
            f = line.split()
            if len(f) >= 3 and f[2] == "implemented":
                work.append((suite, f[0], args, ev / suite.name))
    # the long journeys first, so that the last job of the pool is a short one
    work.sort(key=lambda w: (w[1] not in ("J-TW-29", "J-TW-04", "J-TH-21", "J-TH-22", "J-TH-23", "J-TW-13", "J-TW-14", "J-TW-15", "J-TW-28"), w[1]))
    t0 = time.monotonic()
    recs: list[dict] = []
    with cf.ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        futs = {ex.submit(run_one, su, j, ar, e, a.timeout): (su, j) for su, j, ar, e in work}
        for f in cf.as_completed(futs):
            r = f.result()
            r["suite"] = futs[f][0].name
            recs.append(r)
            print(f"{r['journey']:9} {r['outcome']:10} {r['seconds']:7.1f}s", file=sys.stderr, flush=True)
    recs.sort(key=lambda r: r["journey"])
    counts: dict[str, int] = {}
    for r in recs:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    ok = bool(recs) and all(r["outcome"] == "passed" for r in recs)
    summary = {"suites": [Path(s).name for s in a.suite], "specs": sorted({r.get("spec") for r in recs if r.get("spec")}),
               "commits": sorted({r.get("commit") for r in recs if r.get("commit")}), "jobs": a.jobs, "journeyTimeoutSeconds": a.timeout,
               "wallSeconds": round(time.monotonic() - t0, 1), "counts": {"passed": counts.get("passed", 0), "failed": len(recs) - counts.get("passed", 0), "total": len(recs)},
               "outcomes": counts, "journeys": recs}
    (ev / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    lines = [f"{'ok  ' if r['outcome'] == 'passed' else 'FAIL'} {r['journey']:9} {r['outcome']:10} {r['seconds']:7.1f}s" for r in recs]
    for r in recs:
        if r["outcome"] != "passed":
            lines.append(f"  {r['journey']}: " + "; ".join(r.get("firstFailures", [])[:3]))
    lines.append(f"passed {summary['counts']['passed']} of {summary['counts']['total']} in {summary['wallSeconds']}s (jobs {a.jobs})")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
