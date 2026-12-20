#!/usr/bin/env python3
"""V1-07 black-box acceptance suite for credential-transfer@v2 (offline journeys).

Runs journeys J-CT-01 to J-CT-06 of docs/specs/credential-transfer/v2/journeys.md against a built
aibox executable, through the CLI, MCP over stdio and files only. Needs no container engine.

Usage:
  tests/acceptance/v1-07/run.sh --aibox PATH --evidence DIR [--journey ID ...]
                                [--site DIR] [--work-dir DIR] [--keep] [--list]

Build the executable under test first (the development container has no Go):
  podman run --rm -v "$PWD":/w:Z -w /w -e CGO_ENABLED=0 \\
      localhost/aibox-docs-build:go1.27.0 go build -o /w/<out> ./cmd/aibox

J-CT-04 and part of J-CT-03 need the built v1 Hugo site. The suite builds it with
scripts/build-docs.sh (with `hugo` on PATH, or in the gate image through podman), or uses
--site DIR for a site built earlier.

A journey whose inputs do not exist yet (an example, a recipe page) FAILS with the reason
"input missing"; it is never skipped. Journeys of other kinds (host, retired, conditional)
are listed in summary.json under "outOfScope" and are not counted.

Evidence: journeys/<ID>.json and summary.json hold booleans, hashes, counts and scrubbed
excerpts only. Every file is scanned for every canary form of the run before it is written.

Exit status: 0 every selected journey passed; 1 a journey failed or was not run (for example
filtered out with --journey); 2 usage or infrastructure error.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from v107 import journeys_docs, journeys_inspect, journeys_scan, journeys_static  # noqa: E402,F401
from v107.canary import CanarySet  # noqa: E402
from v107.contract import CONTRACT, REPO, SPEC_ID  # noqa: E402
from v107.evidence import EvidenceLeak, EvidenceWriter, write_record  # noqa: E402
from v107.framework import REGISTRY, RunContext, run_journey  # noqa: E402
from v107.proc import InfrastructureError  # noqa: E402


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aibox", help="the aibox executable under test")
    ap.add_argument("--evidence", help="directory for the journey records and the summary")
    ap.add_argument("--journey", action="append", default=[], help="run only these journey IDs (others count as not run)")
    ap.add_argument("--site", help="a built v1 Hugo site (default: build it)")
    ap.add_argument("--work-dir", help="parent of the temporary sandboxes (default: system temp)")
    ap.add_argument("--keep", action="store_true", help="keep sandboxes for inspection")
    ap.add_argument("--list", action="store_true", help="list the journeys and exit")
    args = ap.parse_args(argv)
    if not args.list and (not args.aibox or not args.evidence):
        ap.error("--aibox and --evidence are required")
    return args


def git_head() -> str | None:
    try:
        cp = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return cp.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def preflight(aibox: str) -> None:
    if os.geteuid() == 0:
        raise InfrastructureError("the suite must run as an ordinary user, not root")
    if not os.path.isfile(aibox) or not os.access(aibox, os.X_OK):
        raise InfrastructureError(f"--aibox {aibox} is not an executable file")
    extra = [jid for jid in REGISTRY if jid not in CONTRACT.offline_journeys]
    missing = [jid for jid in CONTRACT.offline_journeys if jid not in REGISTRY]
    if extra or missing:
        raise InfrastructureError(f"journeys differ from journeys.md: extra {extra}, not implemented {missing}")


def write_summary(writer: EvidenceWriter, evidence: Path, summary: dict) -> None:
    writer.write_json(evidence / "summary.json", summary)
    lines = [f"V1-07 acceptance ({SPEC_ID}), offline journeys",
             f"aibox: {summary.get('aibox')} sha256 {summary.get('aiboxSha256')}",
             f"commit: {summary.get('commit')}",
             f"started {summary.get('started')}, finished {summary.get('finished')}", ""]
    if summary.get("infrastructureError"):
        lines += [f"INFRASTRUCTURE ERROR: {summary['infrastructureError']}", ""]
    for rec in summary.get("journeys", []):
        lines.append(f"{rec['outcome']:8} {rec['journey']:9} {rec.get('checksFailed', 0):4} failed checks"
                     f" ({rec.get('inputsMissing', 0)} inputs missing)  covers {', '.join(rec['covers'])}")
    c = summary.get("counts", {})
    lines += ["", f"passed {c.get('passed', 0)}, failed {c.get('failed', 0)}, "
                  f"not run {c.get('not_run', 0)}, total {c.get('total', 0)}",
              "host journeys: scripts/verify-v1-07-host.py (see outOfScope in summary.json)"]
    writer.write_text(evidence / "summary.txt", "\n".join(lines) + "\n")


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.list:
        for jid, kind, covers in CONTRACT.journeys:
            where = "offline" if jid in REGISTRY else kind.lower()
            print(f"{jid:9} {where:18} {', '.join(covers)}")
        return 0
    aibox = os.path.abspath(args.aibox)
    evidence = Path(args.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create evidence directory: {exc}", file=sys.stderr)
        return 2
    offline = CONTRACT.offline_journeys
    unknown = [j for j in args.journey if j not in offline]
    if unknown:
        print(f"run.sh: not an offline journey: {unknown} (offline journeys: {offline})", file=sys.stderr)
        return 2
    selected = [j for j in offline if not args.journey or j in args.journey]
    canaries = CanarySet()
    writer = EvidenceWriter(canaries)
    # Only the file name: the absolute path is a local scratch location.
    summary: dict = {"spec": SPEC_ID, "commit": git_head(), "aibox": os.path.basename(aibox), "aiboxSha256": None,
                     "started": now(), "journeys": [],
                     "outOfScope": [{"journey": j, "kind": k, "reason": "run by scripts/verify-v1-07-host.py"
                                     if k.startswith("Host") else "retired, no journey runs"}
                                    for j, k, _ in CONTRACT.journeys if j not in offline]}
    work = None
    try:
        preflight(aibox)
        summary["aiboxSha256"] = sha256(aibox)
        work = os.path.realpath(tempfile.mkdtemp(prefix="aibox-v107-", dir=args.work_dir or tempfile.gettempdir()))
        os.chmod(work, 0o700)
        ctx = RunContext(aibox=aibox, work=work, canaries=canaries, writer=writer, repo=REPO, keep=args.keep,
                         site=args.site)
        records = {}
        for jid, _, covers in ((j, k, c) for j, k, c in CONTRACT.journeys if j in offline):
            if jid not in selected:
                rec = {"journey": jid, "covers": covers, "outcome": "not_run", "reason": "filtered out"}
            else:
                t0 = time.monotonic()
                print(f"{jid} ...", end="", flush=True, file=sys.stderr)
                rec = run_journey(REGISTRY[jid], ctx)
                print(f" {rec['outcome']} ({time.monotonic() - t0:.1f}s)", file=sys.stderr)
            records[jid] = write_record(writer, evidence / "journeys" / f"{jid}.json", rec)
        summary["journeys"] = [{k: r[k] for k in ("journey", "covers", "outcome", "checksPassed", "checksFailed",
                                                  "inputsMissing", "evidenceRefused") if k in r}
                               for r in records.values()]
        for r in summary["journeys"]:
            r.setdefault("covers", CONTRACT.covers(r["journey"]))
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        summary["finished"] = now()
        write_summary(writer, evidence, summary)
        print(f"run.sh: infrastructure error: {exc}", file=sys.stderr)
        return 2
    finally:
        if work and not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    outcomes = [r["outcome"] for r in summary["journeys"]]
    summary["counts"] = {"passed": outcomes.count("passed"), "failed": outcomes.count("failed"),
                         "not_run": outcomes.count("not_run"), "total": len(outcomes)}
    summary["finished"] = now()
    try:
        write_summary(writer, evidence, summary)
    except EvidenceLeak:
        print("run.sh: the summary holds a canary and was refused", file=sys.stderr)
        return 1
    print((evidence / "summary.txt").read_text(), file=sys.stderr)
    return 0 if outcomes and all(o == "passed" for o in outcomes) else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - a harness defect is an infrastructure error
        import traceback
        traceback.print_exc()
        sys.exit(2)
