#!/usr/bin/env python3
"""V1-21 black-box acceptance suite: trust-boundary@v1 and the V1-21 versions of the other contracts.

  run.sh --aibox PATH --evidence DIR [--harness PATH] [--trtest PATH] [--harness-trtest PATH] [--group NAME ...] [--case ID ...]
         [--jobs N] [--work-dir DIR] [--keep] [--list]

Exit status: 0 every selected case passed; 1 a case failed; 2 usage or infrastructure error.
A case that cannot run (a missing second binary) is `skipped`, which also gives exit 1.
"""

import argparse
import concurrent.futures
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True

from tb21 import registry  # noqa: E402
from tb21.check import Checks, Skip  # noqa: E402


class Env:
    def __init__(self, a, work):
        self.aibox = os.path.abspath(a.aibox) if a.aibox else None
        self.harness = os.path.abspath(a.harness) if a.harness else None
        self.trtest = os.path.abspath(a.trtest) if a.trtest else None
        self.harness_trtest = os.path.abspath(a.harness_trtest) if a.harness_trtest else None
        self.work, self.keep = work, a.keep


def run_case(env, cid, group, fn):
    ck = Checks()
    started, reason, outcome = time.monotonic(), None, None
    try:
        fn(ck)
    except Skip as exc:
        outcome, reason = "skipped", str(exc)
    except Exception:  # noqa: BLE001 - a crash of a case is its failure, with the trace
        ck.check(False, "the case ran to its end", traceback.format_exc()[-1500:])
    if outcome is None:
        outcome = "passed" if ck.items and not ck.failed else "failed"
    return {"case": cid, "group": group, "outcome": outcome, "checks": len(ck.items),
            "failed": len(ck.failed), "failures": ck.failed[:25], "reason": reason,
            "seconds": round(time.monotonic() - started, 1)}


def main(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aibox")
    ap.add_argument("--harness", help="aibox-harness (J-TR-15)")
    ap.add_argument("--trtest", help="aibox built with -tags trtest (J-LC-43 step 3)")
    ap.add_argument("--harness-trtest", help="aibox-harness built with -tags trtest (J-TR-15, the race)")
    ap.add_argument("--evidence")
    ap.add_argument("--group", action="append", default=[])
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--work-dir")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if not a.list and not (a.aibox and a.evidence):
        ap.error("--aibox and --evidence are required")
    work = a.work_dir or tempfile.mkdtemp(prefix="v121-")
    os.makedirs(work, mode=0o755, exist_ok=True)
    env = Env(a, work)
    everything = list(registry.cases(env))
    selected = [c for c in everything
                if (not a.group or any(c[1] == g or c[1].startswith(g + "-") for g in a.group))
                and (not a.case or c[0] in a.case)]
    if a.list:
        for cid, group, _ in selected:
            print(group, cid)
        print("%d cases" % len(selected), file=sys.stderr)
        return 0
    if not selected:
        print("no case selected", file=sys.stderr)
        return 2
    for p in (env.aibox, env.harness, env.trtest, env.harness_trtest):
        if p and not os.access(p, os.X_OK):
            print("not an executable file: " + p, file=sys.stderr)
            return 2
    evidence = Path(a.evidence)
    (evidence / "cases").mkdir(parents=True, exist_ok=True)
    results = []
    jobs = max(1, min(a.jobs, 2))
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        if jobs == 1:  # in this thread: a result is on disk as soon as its case ends
            done = (run_case(env, *c) for c in selected)
        else:
            futures = [pool.submit(run_case, env, *c) for c in selected]
            done = (f.result() for f in concurrent.futures.as_completed(futures))
        for r in done:
            results.append(r)
            (evidence / "cases" / (r["case"] + ".json")).write_text(json.dumps(r, indent=1) + "\n")
            print("%-8s %-22s %-40s %3d/%3d failed %6.1fs" % (r["outcome"], r["group"], r["case"], r["failed"],
                                                           r["checks"], r["seconds"]), flush=True)
    if not a.keep and not a.work_dir:
        shutil.rmtree(work, ignore_errors=True)
    results.sort(key=lambda r: (r["group"], r["case"]))
    groups = {}
    for r in results:
        g = groups.setdefault(r["group"], {"passed": 0, "failed": 0, "skipped": 0})
        g[r["outcome"]] += 1
    summary = {"suite": "v1-21", "aibox": env.aibox, "groups": groups,
               "passed": sum(r["outcome"] == "passed" for r in results),
               "failed": sum(r["outcome"] == "failed" for r in results),
               "skipped": sum(r["outcome"] == "skipped" for r in results),
               "hostJourneys": "J-TR-12, J-TR-16, J-LC-53: not run here (run-host.sh)",
               "cases": results}
    (evidence / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    lines = ["%-22s passed %3d failed %3d skipped %3d" % (g, v["passed"], v["failed"], v["skipped"])
             for g, v in sorted(groups.items())]
    lines.append("total passed %(passed)d, failed %(failed)d, skipped %(skipped)d" % summary)
    (evidence / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if summary["passed"] == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
