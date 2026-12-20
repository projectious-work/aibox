#!/usr/bin/env python3
"""V1-20 black-box acceptance suite for v0-migration@v1 (offline journeys J-MG-01 to J-MG-29, pending and host journeys).

Usage:
  tests/acceptance/v1-20/run.sh --aibox PATH --aibox-mgtest PATH --evidence DIR
        [--journey J-MG-05 ...] [--repo DIR] [--work-dir DIR] [--stride N] [--sweep-cases c01-minimal,...]
        [--run-pending] [--keep] [--list] [--coverage] [--host-evidence DIR]

--aibox          the aibox binary as shipped (no test seams; every AIBOX_TEST_ variable is refused, MG-141)
--aibox-mgtest   the same source built with `-tags mgtest` (the seams of interfaces.json testSeams). The environment variables
                 MG20_AIBOX and MG20_AIBOX_MGTEST give the two paths when the options are absent.
--evidence       directory for journeys/<ID>.json, summary.json and summary.txt
--journey        run only these journeys; the run is then marked partial
--stride         the interruption sweep (J-MG-25, J-MG-27) tries every Nth durable effect (default 1: every one)
--sweep-cases    restrict the interruption sweep to these cases (default: the four cases of fixtures/interrupts.json)
--run-pending    also try the pending journeys (they wait for the V1-16 merge) and record what happened; they stay `pending`
--coverage       print the requirement coverage table and exit (exit 1 if a normative MG requirement has no entry)

Journey states: passed, failed, pending (written, waits for V1-16; never counted as passed), not_run (host journeys
J-MG-30 to J-MG-34, or filtered out). Exit status: 0 no journey failed and no selected offline journey was skipped;
1 a journey failed; 2 usage or infrastructure error.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mg20 import coverage, j_apply, j_convert, j_host, j_input, j_plan, j_surface  # noqa: E402,F401
from mg20.core import (DEFAULT_REPO, REGISTRY, SPEC_ID, Contract, InfrastructureError, MissingInput, Tools, run_journey, sha256_file)  # noqa: E402


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def executable(path):
    if not path:
        return None
    p = os.path.abspath(path)
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else None


def git_head(repo: Path):
    try:
        cp = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return cp.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def ordered() -> list:
    def key(j):
        base = j.split("-")[:3]
        return (int(base[2]) if base[2].isdigit() else 99, j)
    return sorted(REGISTRY, key=key)


def write_summary(evidence: Path, summary: dict) -> None:
    (evidence / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    lines = ["V1-20 acceptance (%s)" % SPEC_ID, "commit: %s" % summary.get("commit"),
             "aibox sha256 %s; aibox-mgtest sha256 %s" % ((summary.get("aibox") or {}).get("sha256"), (summary.get("aiboxMgtest") or {}).get("sha256")),
             "python %s; stride %s; started %s, finished %s" % (summary.get("python"), summary.get("stride"), summary.get("started"), summary.get("finished"))]
    if summary.get("partial"):
        lines.append("PARTIAL RUN: only the selected journeys ran; this is not a gate pass")
    if summary.get("infrastructureError"):
        lines += ["", "INFRASTRUCTURE ERROR: %s" % summary["infrastructureError"]]
    fp = summary.get("frozenInputs", {})
    if fp.get("missing") or fp.get("changed"):
        lines += ["", "frozen contract files missing: %d, changed: %d" % (len(fp.get("missing", [])), len(fp.get("changed", [])))]
        lines += ["  missing %s" % x for x in fp.get("missing", [])] + ["  changed %s" % x for x in fp.get("changed", [])]
    lines.append("")
    for rec in summary.get("journeys", []):
        extra = "  (waits for %s)" % rec["waits"] if rec.get("waits") else ""
        lines.append("%-8s %-16s %4s failed checks  covers %s%s" % (rec["outcome"], rec["journey"], rec.get("checksFailed", 0), ", ".join(rec.get("covers", [])), extra))
        for f in rec.get("firstFailures", []):
            lines.append("           - %s" % f)
    cn = summary.get("counts", {})
    lines += ["", "passed %d, failed %d, pending %d, not run %d (host %d), total %d" % (cn.get("passed", 0), cn.get("failed", 0), cn.get("pending", 0), cn.get("not_run", 0), cn.get("host", 0), cn.get("total", 0))]
    (evidence / "summary.txt").write_text("\n".join(lines) + "\n")


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aibox", default=os.environ.get("MG20_AIBOX"))
    ap.add_argument("--aibox-mgtest", dest="mgtest", default=os.environ.get("MG20_AIBOX_MGTEST"))
    ap.add_argument("--evidence")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--repo")
    ap.add_argument("--work-dir", dest="work_dir")
    ap.add_argument("--stride", type=int, default=1)
    ap.add_argument("--sweep-cases", dest="sweep_cases")
    ap.add_argument("--run-pending", dest="run_pending", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--coverage", action="store_true")
    ap.add_argument("--host-evidence", dest="host_evidence", help="check the evidence DIR of a host run (J-MG-30..34) and exit")
    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    contract = Contract(repo)
    if args.list:
        for jid in ordered():
            j = REGISTRY[jid]
            print(jid, {"offline": "runnable", "pending": "pending (waits for %s)" % j.waits, "host": "host-only (not run here)"}[j.kind], "-", j.title)
        return 0
    if args.host_evidence:
        probs = j_host.check_evidence(contract, Path(args.host_evidence))
        for p_ in probs:
            print("host evidence problem: %s" % p_, file=sys.stderr)
        print("host evidence: %s" % ("%d problem(s)" % len(probs) if probs else "complete and consistent"))
        return 1 if probs else 0
    if args.coverage:
        try:
            text, problems = coverage.table(contract)
        except MissingInput as exc:
            print("run.sh: %s" % exc, file=sys.stderr)
            return 2
        print(text)
        for p in problems:
            print("coverage problem: %s" % p, file=sys.stderr)
        return 1 if problems else 0
    problems = []
    if not args.evidence:
        problems.append("--evidence DIR is required")
    if args.stride < 1:
        problems.append("--stride must be at least 1")
    if problems:
        for p in problems:
            print("run.sh: %s" % p, file=sys.stderr)
        return 2
    evidence = Path(args.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print("run.sh: cannot create the evidence directory: %s" % exc, file=sys.stderr)
        return 2
    summary = {"spec": SPEC_ID, "commit": git_head(repo), "started": now(), "journeys": [], "partial": bool(args.journey), "stride": args.stride,
               "python": sys.version.split()[0], "runPending": args.run_pending}
    work = None
    code = 1
    try:
        unknown = [j for j in args.journey if j not in REGISTRY]
        if unknown:
            raise InfrastructureError("unknown journey IDs: %s (see --list)" % unknown)
        base = args.work_dir or tempfile.gettempdir()
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v120-", dir=base)))
        os.chmod(work, 0o755)
        tools = Tools(repo=repo, aibox=executable(args.aibox), mgtest=executable(args.mgtest), work=work, stride=args.stride,
                      sweep_cases=[c for c in (args.sweep_cases or "").split(",") if c] or None, run_pending=args.run_pending, contract=contract)
        summary["aibox"] = {"name": os.path.basename(tools.aibox), "sha256": sha256_file(tools.aibox)} if tools.aibox else None
        summary["aiboxMgtest"] = {"name": os.path.basename(tools.mgtest), "sha256": sha256_file(tools.mgtest)} if tools.mgtest else None
        try:
            summary["frozenInputs"] = contract.freeze_problems()
        except MissingInput as exc:
            summary["frozenInputs"] = {"missing": [str(exc)], "changed": []}
        selected = [j for j in ordered() if not args.journey or j in args.journey]
        records = []
        for jid in ordered():
            j = REGISTRY[jid]
            if jid not in selected:
                records.append({"journey": jid, "covers": j.covers, "outcome": "not_run", "reason": "filtered out"})
                continue
            if j.kind == "host":
                records.append({"journey": jid, "covers": j.covers, "outcome": "not_run", "reason": "host journey: needs a disposable linux/amd64 Docker host and the real v0.35.x release (run-host.sh)", "host": True})
                continue
            if j.kind == "pending" and not args.run_pending:
                records.append({"journey": jid, "covers": j.covers, "outcome": "pending", "waits": j.waits, "reason": "written; waits for %s" % j.waits})
                continue
            t0 = time.monotonic()
            print("%s ..." % jid, end="", flush=True, file=sys.stderr)
            rec = run_journey(j, tools)
            if j.kind == "pending":
                rec["ranOutcome"] = rec["outcome"]
                rec["outcome"] = "pending"
                rec["waits"] = j.waits
            print(" %s (%.1fs)" % (rec["outcome"] if j.kind != "pending" else "pending[%s]" % rec["ranOutcome"], time.monotonic() - t0), file=sys.stderr)
            (evidence / "journeys" / ("%s.json" % jid)).write_text(json.dumps(rec, indent=2, default=str) + "\n")
            records.append(rec)
        summary["journeys"] = [{**{k: r[k] for k in ("journey", "covers", "outcome", "checksPassed", "checksFailed", "durationSeconds", "waits", "ranOutcome", "readings") if k in r},
                                **({"firstFailures": ["%s%s" % (f["case"] + ": " if f["case"] else "", f["check"])[:200] for f in r.get("failures", [])[:5]]} if r.get("failures") else {})}
                               if "checks" in r else r for r in records]
        oc = [r["outcome"] for r in records]
        host = [r for r in records if r.get("host")]
        summary["counts"] = {"passed": oc.count("passed"), "failed": oc.count("failed"), "pending": oc.count("pending"),
                             "not_run": oc.count("not_run"), "host": len(host), "total": len(records)}
        ran = [r for r in records if r["outcome"] in ("passed", "failed")]
        code = 0 if ran and not oc.count("failed") else 1
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        print("run.sh: infrastructure error: %s" % exc, file=sys.stderr)
        code = 2
    finally:
        summary["finished"] = now()
        write_summary(evidence, summary)
        if work and not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    if code != 2:
        print((evidence / "summary.txt").read_text(), file=sys.stderr)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - a harness defect is an infrastructure error
        import traceback
        traceback.print_exc()
        sys.exit(2)
