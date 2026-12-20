#!/usr/bin/env python3
"""V1-09 black-box acceptance suite (offline journeys J-OI-01 to J-OI-27).

Runs the offline journeys of docs/specs/operator-interface/v3/journeys.md against a built aibox
executable: the CLI, and `aibox mcp serve` over standard input and output with a raw JSON-RPC
client, with the fake `devcontainer` and runtime executables of environment-lifecycle@v2 extended
by the scenarios `oi:*`. The host journeys J-OI-30 to J-OI-36 are driven by
scripts/verify-v1-09-host.py (tests/acceptance/v1-09/run-host.sh).

Usage:
  tests/acceptance/v1-09/run.sh --aibox PATH --evidence DIR [--journey ID ...]
                                [--aibox-seams PATH] [--work-dir DIR] [--keep] [--list]

Exit status: 0 every offline journey passed and none was left out; 1 a journey failed or was
not run (filtered out with --journey, or inputs missing: the journey fails with the reason);
2 usage or infrastructure error.

DIR receives journeys/<ID>.json (covered requirements, every failed check with the observed
values), summary.json and summary.txt. Run as an ordinary user.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import v109  # noqa: E402,F401  (makes v108 importable)
from v109 import contract as C  # noqa: E402
from v109.framework import REGISTRY, dump, run_journey  # noqa: E402
from v109.proc import InfrastructureError  # noqa: E402

SPEC_ID = "operator-interface@v3"
OFFLINE = C.offline_journeys()
HOST = C.host_journeys()


def load_journeys() -> None:
    from v109 import (journeys_contract, journeys_protocol, journeys_knowledge, journeys_parity,  # noqa: F401
                      journeys_logs, journeys_cancel, journeys_surface, journeys_tw)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aibox")
    ap.add_argument("--aibox-seams", dest="aibox_seams",
                    help="the binary built with -tags aibox_testseams; used for exactly the steps that need a test seam")
    ap.add_argument("--evidence")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--work-dir")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if not a.list and (not a.aibox or not a.evidence):
        ap.error("--aibox and --evidence are required")
    return a


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def git_head():
    try:
        cp = subprocess.run(["git", "-C", str(C.REPO), "rev-parse", "HEAD"], capture_output=True,
                            text=True, timeout=10)
        return cp.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def preflight(aibox: str) -> None:
    if os.geteuid() == 0:
        raise InfrastructureError("the suite must run as an ordinary user, not root")
    if not os.path.isfile(aibox) or not os.access(aibox, os.X_OK):
        raise InfrastructureError(f"--aibox {aibox} is not an executable file")
    known = {j for j, _ in C.journeys()}
    extra = [j for j in REGISTRY if j not in known]
    if extra:
        raise InfrastructureError(f"journeys not in journeys.md: {extra}")


def write_summary(ev: Path, summary: dict) -> None:
    dump(ev / "summary.json", summary)
    lines = [f"V1-09 offline acceptance ({SPEC_ID})", f"aibox: {summary.get('aibox')} sha256 {summary.get('aiboxSha256')}",
             f"aibox-seams: {summary.get('aiboxSeams')} sha256 {summary.get('aiboxSeamsSha256')}",
             f"commit: {summary.get('commit')}", f"started {summary.get('started')}, finished {summary.get('finished')}", ""]
    if summary.get("infrastructureError"):
        lines += [f"INFRASTRUCTURE ERROR: {summary['infrastructureError']}", ""]
    for r in summary.get("journeys", []):
        why = f"  [{r['reason']}]" if r.get("reason") else ""
        lines.append(f"{r['outcome']:8} {r['journey']:9} {r.get('checksFailed', 0):3} failed of {r.get('checks', 0):3} checks"
                     f"  covers {', '.join(r['covers'])}{why}")
    lines += ["", f"journeys passed {summary.get('passed', 0)}, failed {summary.get('failed', 0)}, "
                  f"not run {summary.get('notRun', 0)}; host journeys {HOST[0]}..{HOST[-1]} run through "
                  "scripts/verify-v1-09-host.py"]
    (ev / "summary.txt").write_text("\n".join(lines) + "\n")


def list_journeys() -> None:
    load_journeys()
    for j, t in C.journeys():
        kind = "offline" if j in OFFLINE else "host"
        impl = "implemented" if (j in REGISTRY or (kind == "host" and (C.REPO / "scripts" / "verify-v1-09-host.py").exists())) else "-"
        where = "" if kind == "offline" else " (scripts/verify-v1-09-host.py)"
        print(f"{j}  {kind:7} {impl:11} {t}{where}")


def main(argv) -> int:
    a = parse_args(argv)
    if a.list:
        list_journeys()
        return 0
    load_journeys()
    ev = Path(a.evidence).resolve()
    summary = {"suite": SPEC_ID, "aibox": a.aibox, "started": now(), "commit": git_head(), "journeys": []}
    shutil.rmtree(ev / "journeys", ignore_errors=True)
    try:
        preflight(a.aibox)
        summary["aiboxSha256"] = sha256(a.aibox)
        if a.aibox_seams:
            if not os.path.isfile(a.aibox_seams) or not os.access(a.aibox_seams, os.X_OK):
                raise InfrastructureError(f"--aibox-seams {a.aibox_seams} is not an executable file")
            summary["aiboxSeams"] = a.aibox_seams
            summary["aiboxSeamsSha256"] = sha256(a.aibox_seams)
        selected = a.journey or OFFLINE
        unknown = [j for j in selected if j not in OFFLINE]
        if unknown:
            raise InfrastructureError(f"not an offline journey: {unknown}")
        work = a.work_dir or tempfile.mkdtemp(prefix="aibox-v109-")
        os.makedirs(work, mode=0o700, exist_ok=True)
        shared: dict = {"aiboxSeams": a.aibox_seams}
        for jid in OFFLINE:
            if jid not in selected:
                summary["journeys"].append({"journey": jid, "outcome": "not run", "covers": [], "reason": "filtered out"})
                continue
            jd = REGISTRY.get(jid)
            if jd is None:
                rec = {"journey": jid, "outcome": "failed", "covers": C.journey_requirements().get(jid, []), "checks": 0,
                       "checksFailed": 1, "reason": "journey not implemented by the suite"}
            else:
                print(f"== {jid}", flush=True)
                rec = run_journey(jd, a.aibox, work, a.keep, shared)
                print(f"   {rec['outcome']} ({rec['checksFailed']} of {rec['checks']} checks failed)", flush=True)
            dump(ev / "journeys" / f"{jid}.json", rec)
            summary["journeys"].append(rec)
        if not a.work_dir and not a.keep:
            shutil.rmtree(work, ignore_errors=True)
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        summary["finished"] = now()
        write_summary(ev, summary)
        print(f"infrastructure error: {exc}", file=sys.stderr)
        return 2
    summary["finished"] = now()
    js = summary["journeys"]
    summary["passed"] = sum(1 for j in js if j["outcome"] == "passed")
    summary["failed"] = sum(1 for j in js if j["outcome"] == "failed")
    summary["notRun"] = sum(1 for j in js if j["outcome"] == "not run")
    summary["counts"] = {"passed": summary["passed"], "failed": summary["failed"], "not_run": summary["notRun"]}
    summary["spec"] = SPEC_ID
    write_summary(ev, summary)
    return 0 if summary["passed"] == len(OFFLINE) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
