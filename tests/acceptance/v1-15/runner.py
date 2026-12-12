#!/usr/bin/env python3
"""V1-15 black-box acceptance suite for processkit-integration@v1 (offline journeys J-PK-01 to J-PK-05).

Usage:
  tests/acceptance/v1-15/run.sh --aibox PATH --aibox-harness PATH --evidence DIR [--journey ID ...]
        [--repo DIR] [--work-dir DIR] [--go PATH] [--hugo PATH] [--node PATH] [--keep] [--list]

--aibox           the built v1 aibox executable (inspect, mcp serve)
--aibox-harness   the aibox-harness executable of harness-state@v2 (merge)
--evidence        directory for journeys/<ID>.json, summary.json and summary.txt
--journey         run only these journeys; the run is then marked partial
--repo            the repository under test (default: the checkout of this suite)

The fixture Feature pkfix runs against a stub aibox-harness that the suite writes. Nothing here
needs Docker or a network; J-PK-05 builds the site (Hugo) and the knowledge store check (Go).

Exit status: 0 every selected journey passed; 1 a journey failed (a missing journey input fails the
journey and names it: "missing input: ..."); 2 usage or infrastructure error.
"""

from __future__ import annotations

import argparse
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pk15 import (j_docs, j_feature, j_fixtures, j_independence, j_merge)  # noqa: E402,F401
from pk15.core import (DEFAULT_REPO, ORDER, REGISTRY, Contract, InfrastructureError, Tools, run_journey, sha256_file)  # noqa: E402

SPEC_ID = "processkit-integration@v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aibox")
    ap.add_argument("--aibox-harness", dest="aibox_harness")
    ap.add_argument("--evidence")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--repo")
    ap.add_argument("--work-dir")
    ap.add_argument("--go")
    ap.add_argument("--hugo")
    ap.add_argument("--node")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    return ap.parse_args(argv)


def git_head(repo: Path) -> str | None:
    try:
        cp = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return cp.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def contract_journeys(c: Contract) -> list[tuple[str, str]]:
    return re.findall(r"^\| (J-PK-\d\d) \| (Offline|Host) \|", c.text("journeys.md"), re.M)


def executable(path: str | None) -> str | None:
    if not path:
        return None
    p = os.path.abspath(path)
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else None


def stage(src: str, bin_dir: Path, name: str) -> str:
    dst = bin_dir / name
    shutil.copy2(src, dst)
    os.chmod(dst, 0o755)
    return str(dst)


def check_work_dir(work: str) -> None:
    homes = {os.path.realpath(os.environ.get("HOME", "/nonexistent"))}
    try:
        homes.add(os.path.realpath(pwd.getpwuid(os.geteuid()).pw_dir))
    except KeyError:
        pass
    w = os.path.realpath(work)
    for h in homes:
        if h != "/" and (w == h or w.startswith(h + os.sep)):
            raise InfrastructureError(f"the work directory {work} is inside the home {h}: the merge refuses a project below a home (HS-126); use --work-dir under /tmp")


def tool_version(argv: list[str]) -> str | None:
    try:
        cp = subprocess.run(argv, capture_output=True, text=True, timeout=30, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        return (cp.stdout or cp.stderr).strip().splitlines()[0] if cp.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


def write_summary(evidence: Path, summary: dict) -> None:
    (evidence / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    lines = [f"V1-15 offline acceptance ({SPEC_ID})", f"commit: {summary.get('commit')}",
             f"aibox sha256 {summary.get('aibox', {}).get('sha256')}; aibox-harness sha256 {summary.get('aiboxHarness', {}).get('sha256')}",
             f"started {summary.get('started')}, finished {summary.get('finished')}"]
    if summary.get("partial"):
        lines.append("PARTIAL RUN: only the selected journeys ran; this is not a gate pass")
    for m in summary.get("missingInputs", []):
        lines.append(f"missing input: {m}")
    if summary.get("infrastructureError"):
        lines += ["", f"INFRASTRUCTURE ERROR: {summary['infrastructureError']}"]
    fp = summary.get("frozenInputs", {})
    if fp.get("missing") or fp.get("changed"):
        lines += ["", f"frozen contract files missing: {len(fp.get('missing', []))}, changed: {len(fp.get('changed', []))}"]
        lines += [f"  missing {x}" for x in fp.get("missing", [])] + [f"  changed {x}" for x in fp.get("changed", [])]
    lines.append("")
    for rec in summary.get("journeys", []):
        lines.append(f"{rec['outcome']:8} {rec['journey']:8} {rec.get('checksFailed', 0):4} failed checks  covers {', '.join(rec.get('covers', []))}")
        for f in rec.get("firstFailures", []):
            lines.append(f"           - {f}")
    cn = summary.get("counts", {})
    lines += ["", f"passed {cn.get('passed', 0)}, failed {cn.get('failed', 0)}, not run {cn.get('not_run', 0)}, total {cn.get('total', 0)}"]
    (evidence / "summary.txt").write_text("\n".join(lines) + "\n")


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    c = Contract(repo)
    if args.list:
        try:
            for jid, kind in contract_journeys(c):
                print(jid, kind, "implemented" if jid in REGISTRY else "host (scripts/verify-v1-15-host.py)")
        except Exception as exc:  # noqa: BLE001
            print(f"run.sh: {exc}", file=sys.stderr)
            return 2
        return 0
    missing_inputs: list[str] = []
    aibox = executable(args.aibox)
    harness = executable(args.aibox_harness)
    if not aibox:
        missing_inputs.append(f"--aibox PATH ({'not given' if not args.aibox else args.aibox + ' is not an executable file'}): the built aibox executable")
    if not harness:
        missing_inputs.append(f"--aibox-harness PATH ({'not given' if not args.aibox_harness else args.aibox_harness + ' is not an executable file'}): the aibox-harness executable")
    for m in missing_inputs:
        print(f"missing input: {m}", file=sys.stderr)
    if not args.evidence:
        print("missing input: --evidence DIR (the directory for journeys/<ID>.json, summary.json and summary.txt)", file=sys.stderr)
        return 2
    evidence = Path(args.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create the evidence directory: {exc}", file=sys.stderr)
        return 2
    summary: dict = {"spec": SPEC_ID, "commit": git_head(repo), "started": now(), "journeys": [], "partial": bool(args.journey),
                     "missingInputs": missing_inputs}
    work = None
    code = 1
    try:
        try:
            offline = [j for j, k in contract_journeys(c) if k == "Offline"]
        except Exception as exc:  # noqa: BLE001
            raise InfrastructureError(f"cannot read the journeys of the specification: {exc}") from exc
        if offline != ORDER or sorted(REGISTRY) != sorted(ORDER):
            raise InfrastructureError(f"the journeys of journeys.md {offline} and the implemented journeys {sorted(REGISTRY)} differ")
        unknown = [j for j in args.journey if j not in ORDER]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys J-PK-06 and J-PK-07 run with scripts/verify-v1-15-host.py)")
        base = args.work_dir or tempfile.gettempdir()
        check_work_dir(base)
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v115-", dir=base)))
        os.chmod(work, 0o755)
        bin_dir = work / "bin"
        bin_dir.mkdir(mode=0o755)
        tools = Tools(repo=repo, aibox=stage(aibox, bin_dir, "aibox") if aibox else None,
                      aibox_harness=stage(harness, bin_dir, "aibox-harness") if harness else None, work=work,
                      go=args.go or shutil.which("go"), hugo=args.hugo or shutil.which("hugo"), node=args.node or shutil.which("node"), bin_dir=bin_dir)
        if aibox:
            summary["aibox"] = {"name": os.path.basename(aibox), "sha256": sha256_file(aibox)}
        if harness:
            summary["aiboxHarness"] = {"name": os.path.basename(harness), "sha256": sha256_file(harness)}
        summary["tools"] = {"go": tool_version([tools.go, "version"]) if tools.go else None,
                            "hugo": tool_version([tools.hugo, "version"]) if tools.hugo else None,
                            "node": tool_version([tools.node, "--version"]) if tools.node else None}
        try:
            summary["frozenInputs"] = c.freeze_problems()
        except Exception as exc:  # noqa: BLE001
            summary["frozenInputs"] = {"missing": [str(exc)], "changed": []}
        records = []
        selected = [j for j in ORDER if not args.journey or j in args.journey]
        for jid in ORDER:
            if jid not in selected:
                records.append({"journey": jid, "covers": REGISTRY[jid].covers, "outcome": "not_run", "reason": "filtered out"})
                continue
            t0 = time.monotonic()
            print(f"{jid} ...", end="", flush=True, file=sys.stderr)
            rec = run_journey(REGISTRY[jid], tools)
            print(f" {rec['outcome']} ({time.monotonic() - t0:.1f}s)", file=sys.stderr)
            (evidence / "journeys" / f"{jid}.json").write_text(json.dumps(rec, indent=2, default=str) + "\n")
            records.append(rec)
        summary["journeys"] = [{**{k: r[k] for k in ("journey", "covers", "outcome", "checksPassed", "checksFailed", "durationSeconds") if k in r},
                                **({"firstFailures": [f"{f['case'] + ': ' if f['case'] else ''}{f['check']}"[:200] for f in r.get("failures", [])[:5]]} if r.get("failures") else {})}
                               for r in records]
        outcomes = [r["outcome"] for r in records if r["journey"] in selected]
        summary["counts"] = {"passed": outcomes.count("passed"), "failed": outcomes.count("failed"),
                             "not_run": len(records) - len(selected), "total": len(records)}
        code = 0 if outcomes and all(o == "passed" for o in outcomes) else 1
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        print(f"run.sh: infrastructure error: {exc}", file=sys.stderr)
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
