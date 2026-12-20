#!/usr/bin/env python3
"""V1-18 black-box acceptance suite for workspace-review@v2 (the offline journeys J-RV-01 to J-RV-17 of journeys.md).

Usage:
  tests/acceptance/v1-18/run.sh --aibox-review PATH --aibox-review-release PATH --repo ROOT --evidence DIR
        [--journey ID ...] [--jobs N] [--journey-timeout SECONDS] [--work-dir DIR] [--keep] [--list]

--aibox-review is the helper built with the tag `rvtest` (the seams AIBOX_TEST_RV_ROOT and AIBOX_TEST_RV_ANSWER_FILE);
--aibox-review-release is the build without it (the seams must be inert there, RV-123). The host journeys J-RV-18 to J-RV-20 run with
scripts/verify-v1-18-host.py (tests/acceptance/v1-18/run-host.sh).
Journeys are independent; each runs in its own process under a time limit, N of them at once (ACCEPTANCE_JOBS, default 2;
ACCEPTANCE_JOURNEY_TIMEOUT, default 900 s). --journey runs only the named journeys; the run is then marked partial.
Exit status: 0 every selected journey passed; 1 a journey failed or an input is missing ("missing input: ..."); 2 usage or infrastructure error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "v1-11"))

from rv18 import j_boundary, j_contract, j_delivery, j_diff, j_docs, j_render, j_web  # noqa: E402,F401
from rv18.lib import REGISTRY, SPEC_ID, ReviewContract, RvTools  # noqa: E402
from tw11.core import DEFAULT_REPO, InfrastructureError, new_canary, run_journey, sha256_file  # noqa: E402
import runner_common as rc  # noqa: E402


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aibox-review", dest="aibox_review")
    ap.add_argument("--aibox-review-release", dest="aibox_review_release")
    for flag in ("--evidence", "--repo", "--work-dir", "--uv", "--hugo", "--go", "--node"):
        ap.add_argument(flag)
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--jobs", type=int, default=int(os.environ.get("ACCEPTANCE_JOBS") or os.environ.get("AIBOX_ACCEPTANCE_JOBS") or 2))
    ap.add_argument("--journey-timeout", type=float, default=float(os.environ.get("ACCEPTANCE_JOURNEY_TIMEOUT") or 900))
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--worker")          # internal: run one journey and write its record
    ap.add_argument("--worker-out")
    ap.add_argument("--canary", action="append", default=[])
    args = ap.parse_args(argv)
    if not args.list and not args.worker and not args.evidence:
        ap.error("--evidence is required")
    return args


def contract_journeys(c: ReviewContract) -> list[dict]:
    out = []
    for m in re.finditer(r"^### (J-RV-\d\d): .*?\n(.*?)(?=^### |\Z)", c.text("journeys.md"), re.M | re.S):
        kind = re.search(r"\*\*Kind:\*\* ([a-z-]+)", m.group(2))
        covers = re.search(r"\*\*Covers:\*\* ([^\n]+)", m.group(2))
        out.append({"id": m.group(1), "kind": kind.group(1) if kind else "?", "covers": sorted(set(re.findall(r"RV-\d{3}", covers.group(1)))) if covers else []})
    return out


def make_tools(args, repo, work, canaries) -> RvTools:
    return RvTools(repo=repo, work=work, aibox_review=rc.executable(args.aibox_review, "--aibox-review"),
                   aibox_review_release=rc.executable(args.aibox_review_release, "--aibox-review-release"),
                   uv=args.uv or shutil.which("uv"), hugo=args.hugo or shutil.which("hugo"), go=args.go or shutil.which("go"),
                   node=args.node or shutil.which("node"), git=shutil.which("git"), canaries=list(canaries), jobs=args.jobs)


def worker(args) -> int:
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    tools = make_tools(args, repo, Path(args.work_dir), args.canary)
    rec = run_journey(REGISTRY[args.worker], tools)
    Path(args.worker_out).write_text(json.dumps(rec, default=str))
    return 0


def spawn(jid: str, args, repo: Path, work: Path, canaries: list[str], out: Path) -> dict:
    wd = work / jid
    wd.mkdir(parents=True, exist_ok=True)
    os.chmod(wd, 0o755)
    cmd = [sys.executable, "-I", str(HERE / "runner.py"), "--worker", jid, "--worker-out", str(out), "--repo", str(repo), "--work-dir", str(wd)]
    for flag, val in (("--aibox-review", args.aibox_review), ("--aibox-review-release", args.aibox_review_release), ("--uv", args.uv), ("--hugo", args.hugo),
                      ("--go", args.go), ("--node", args.node)):
        if val:
            cmd += [flag, val]
    for c in canaries:
        cmd += ["--canary", c]
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, text=True)
    try:
        so, se = p.communicate(timeout=args.journey_timeout)
        timed = False
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        so, se = p.communicate()
        timed = True
    dur = round(time.monotonic() - t0, 3)
    base = {"journey": jid, "covers": REGISTRY[jid].covers, "kind": REGISTRY[jid].kind, "outcome": "failed", "checksPassed": 0, "checksFailed": 1,
            "durationSeconds": dur, "checks": []}
    if timed:
        return {**base, "failures": [{"n": 1, "case": "", "check": f"the journey did not finish within {args.journey_timeout:g} s (time limit)", "reqs": [], "ok": False}]}
    if out.exists():
        rec = json.loads(out.read_text())
        rec["durationSeconds"] = dur
        return rec
    return {**base, "failures": [{"n": 1, "case": "", "check": f"the journey process produced no record (exit {p.returncode}): {(se or so)[-400:]}", "reqs": [], "ok": False}]}


def main(argv) -> int:
    args = parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    if args.worker:
        return worker(args)
    c = ReviewContract(repo)
    if args.list:
        for j in contract_journeys(c):
            print(j["id"], j["kind"], "implemented" if j["id"] in REGISTRY else "host (scripts/verify-v1-18-host.py)")
        return 0
    evidence = Path(args.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create the evidence directory: {exc}", file=sys.stderr)
        return 2
    summary: dict = {"spec": SPEC_ID, "commit": rc.git_head(repo), "started": rc.now(), "journeys": [], "partial": bool(args.journey)}
    canaries = [new_canary()]
    work, code = None, 1
    try:
        missing = []
        if not args.aibox_review:
            missing.append("--aibox-review (the helper built with the tag rvtest)")
        if not args.aibox_review_release:
            missing.append("--aibox-review-release (the helper built without the tag)")
        if missing:
            summary["missingInputs"] = missing
            raise InfrastructureError("missing input: " + "; ".join(missing))
        rc.executable(args.aibox_review, "--aibox-review")
        rc.executable(args.aibox_review_release, "--aibox-review-release")
        mine = {j["id"]: j for j in contract_journeys(c) if j["kind"] in ("offline", "offline-tmux")}
        if sorted(mine) != sorted(REGISTRY):
            raise InfrastructureError(f"the journeys of journeys.md {sorted(mine)} and the implemented journeys {sorted(REGISTRY)} differ")
        for jid, j in mine.items():
            if sorted(set(REGISTRY[jid].covers)) != j["covers"] or REGISTRY[jid].kind != j["kind"]:
                raise InfrastructureError(f"{jid}: the kind or the covers differ from journeys.md ({REGISTRY[jid].kind} {sorted(set(REGISTRY[jid].covers))} vs {j['kind']} {j['covers']})")
        unknown = [j for j in args.journey if j not in REGISTRY]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys run with scripts/verify-v1-18-host.py)")
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v118-", dir=args.work_dir or tempfile.gettempdir())))
        os.chmod(work, 0o755)
        summary["products"] = {k: {"name": os.path.basename(p), "sha256": sha256_file(p)}
                               for k, p in (("aibox_review", args.aibox_review), ("aibox_review_release", args.aibox_review_release)) if p}
        summary["frozenInputs"] = c.freeze_problems()
        summary["readings"] = {"terminal-workspace": "docs/specs/terminal-workspace/v3 is read where the contract names v2 (READINGS RV-R1)"}
        order = sorted(REGISTRY)
        selected = [j for j in order if not args.journey or j in args.journey]
        results: dict[str, dict] = {}
        print(f"running {len(selected)} journeys, {max(1, args.jobs)} at a time, limit {args.journey_timeout:g} s each", file=sys.stderr)

        def one(jid):
            rec = spawn(jid, args, repo, work, canaries, work / f"{jid}.rec.json")
            print(f"{jid} {rec['outcome']} ({rec['durationSeconds']:.1f}s)", file=sys.stderr, flush=True)
            return jid, rec

        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            for jid, rec in ex.map(one, selected):
                results[jid] = rec
        records = []
        for jid in order:
            if jid not in selected:
                records.append({"journey": jid, "covers": REGISTRY[jid].covers, "outcome": "not_run", "reason": "filtered out"})
                continue
            rec = results[jid]
            rec["redactions"] = rc.dump(evidence / "journeys" / f"{jid}.json", rec, canaries)
            records.append(rec)
        summary["journeys"] = [{**{k: r[k] for k in ("journey", "covers", "outcome", "checksPassed", "checksFailed", "durationSeconds") if k in r},
                                **({"firstFailures": [f"{f['case'] + ': ' if f['case'] else ''}{f['check']}"[:200] for f in r.get("failures", [])[:5]]} if r.get("failures") else {})}
                               for r in records]
        outcomes = [r["outcome"] for r in records if r["journey"] in selected]
        summary["counts"] = {"passed": outcomes.count("passed"), "failed": outcomes.count("failed"), "not_run": len(records) - len(selected), "total": len(records)}
        code = 0 if outcomes and all(o == "passed" for o in outcomes) else 1
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        print(f"run.sh: infrastructure error: {exc}", file=sys.stderr)
        code = 2
    finally:
        summary["finished"] = rc.now()
        rc.write_summary(evidence, summary, canaries, "V1-18 offline acceptance (workspace-review@v2)")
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
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(2)
