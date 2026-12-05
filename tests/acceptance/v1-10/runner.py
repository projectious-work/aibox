#!/usr/bin/env python3
"""V1-10 black-box acceptance suite for harness-state@v2 (offline journeys J-HS-01 to J-HS-09).

Usage:
  tests/acceptance/v1-10/run.sh --aibox PATH --harness-test PATH --evidence DIR [--journey ID ...]
        [--repo DIR] [--work-dir DIR] [--go PATH] [--hugo PATH] [--node PATH] [--shipped PATH]
        [--permission-mode setpriv|self] [--keep] [--list]

--aibox           the built v1 aibox executable (inspect, mcp serve)
--harness-test    the aibox-harness-test executable (build tag harnesstest)
--evidence        directory for journeys/<ID>.json, summary.json and summary.txt
--journey         run only these journeys; the run is then marked partial
--repo            the repository under test (default: the checkout of this suite)

The gate image runs as root; every permission step runs as uid and gid 65534
through setpriv and fails (never skips) when that is unavailable (HS-127).

Exit status: 0 every selected journey passed; 1 a journey failed (a missing
journey input fails the journey and names the input); 2 usage or
infrastructure error.
"""

from __future__ import annotations

import argparse
import hashlib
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

from hs10 import (j_authority, j_catalog, j_docs, j_launch, j_merge, j_plan, j_refuse, j_schemas)  # noqa: E402,F401
from hs10.core import (CANARY_RE, DEFAULT_REPO, ORDER, REGISTRY, Contract, InfrastructureError, Privilege, Tools,  # noqa: E402
                       canary_forms, run_journey, scanner_self_test, sha256_file)

SPEC_ID = "harness-state@v2"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aibox")
    ap.add_argument("--harness-test", dest="harness_test")
    ap.add_argument("--evidence")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--repo")
    ap.add_argument("--work-dir")
    ap.add_argument("--go")
    ap.add_argument("--hugo")
    ap.add_argument("--node")
    ap.add_argument("--shipped", help="a prebuilt shipped aibox-harness (default: built with go in the run)")
    ap.add_argument("--permission-mode", choices=("setpriv", "self"), default="setpriv",
                    help="self is for this suite's own unit tests: it runs permission steps as the current non-root user")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if not args.list and not (args.aibox and args.harness_test and args.evidence):
        ap.error("--aibox, --harness-test and --evidence are required")
    return args


def git_head(repo: Path) -> str | None:
    try:
        cp = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return cp.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def contract_journeys(c: Contract) -> list[tuple[str, str]]:
    rows = re.findall(r"^\| (J-HS-\d\d) \| (Offline|Host) \|", c.text("journeys.md"), re.M)
    return [(a, b) for a, b in rows]


def executable(path: str | None, label: str) -> str:
    if not path:
        raise InfrastructureError(f"{label} is required")
    p = os.path.abspath(path)
    if not (os.path.isfile(p) and os.access(p, os.X_OK)):
        raise InfrastructureError(f"{label} {path} is not an executable file")
    return p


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


def redact(text: str, canaries: list[str]) -> tuple[str, int]:
    n = 0
    for cn in canaries:
        for form in canary_forms(cn).values():
            s = form.decode("ascii", errors="ignore")
            if s and s in text:
                n += text.count(s)
                text = text.replace(s, "[canary-redacted]")
    for m in set(CANARY_RE.findall(text)):
        n += text.count(m)
        text = text.replace(m, "[canary-redacted]")
    return text, n


def dump(path: Path, obj, canaries: list[str]) -> int:
    text, n = redact(json.dumps(obj, indent=2, default=str) + "\n", canaries)
    path.write_text(text)
    return n


def tool_version(argv: list[str]) -> str | None:
    try:
        cp = subprocess.run(argv, capture_output=True, text=True, timeout=30, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        return (cp.stdout or cp.stderr).strip().splitlines()[0] if cp.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


def write_summary(evidence: Path, summary: dict, canaries: list[str]) -> None:
    dump(evidence / "summary.json", summary, canaries)
    lines = [f"V1-10 offline acceptance ({SPEC_ID})", f"commit: {summary.get('commit')}",
             f"aibox sha256 {summary.get('aibox', {}).get('sha256')}; harness-test sha256 {summary.get('harnessTest', {}).get('sha256')}",
             f"permission mode: {summary.get('permissionMode')}; started {summary.get('started')}, finished {summary.get('finished')}"]
    if summary.get("partial"):
        lines.append("PARTIAL RUN: only the selected journeys ran; this is not a gate pass")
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
    (evidence / "summary.txt").write_text(redact("\n".join(lines) + "\n", canaries)[0])


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    c = Contract(repo)
    if args.list:
        try:
            for jid, kind in contract_journeys(c):
                print(jid, kind, "implemented" if jid in REGISTRY else "host (scripts/verify-v1-10-host.py)")
        except Exception as exc:  # noqa: BLE001
            print(f"run.sh: {exc}", file=sys.stderr)
            return 2
        return 0
    evidence = Path(args.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create the evidence directory: {exc}", file=sys.stderr)
        return 2
    summary: dict = {"spec": SPEC_ID, "commit": git_head(repo), "started": now(), "journeys": [],
                     "permissionMode": args.permission_mode, "partial": bool(args.journey)}
    canaries: list[str] = []
    work = None
    code = 1
    try:
        aibox = executable(args.aibox, "--aibox")
        harness = executable(args.harness_test, "--harness-test")
        offline = [j for j, k in contract_journeys(c) if k == "Offline"]
        if offline != ORDER or sorted(REGISTRY) != sorted(ORDER):
            raise InfrastructureError(f"the journeys of journeys.md {offline} and the implemented journeys {sorted(REGISTRY)} differ")
        unknown = [j for j in args.journey if j not in ORDER]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys J-HS-10 to J-HS-17 run with scripts/verify-v1-10-host.py)")
        probs = scanner_self_test()
        if probs:
            raise InfrastructureError(f"the canary scanner self-test failed before any journey: {probs}")
        base = args.work_dir or tempfile.gettempdir()
        check_work_dir(base)
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v110-", dir=base)))
        os.chmod(work, 0o755)
        bin_dir = work / "bin"
        bin_dir.mkdir(mode=0o755)
        os.chmod(bin_dir, 0o755)
        tools = Tools(repo=repo, aibox=stage(aibox, bin_dir, "aibox"), harness_test=stage(harness, bin_dir, "aibox-harness-test"),
                      work=work, go=args.go or shutil.which("go"), hugo=args.hugo or shutil.which("hugo"),
                      node=args.node or shutil.which("node"), shipped=executable(args.shipped, "--shipped") if args.shipped else None,
                      priv=Privilege(args.permission_mode), canaries=canaries, bin_dir=bin_dir)
        summary["aibox"] = {"name": os.path.basename(aibox), "sha256": sha256_file(aibox)}
        summary["harnessTest"] = {"name": os.path.basename(harness), "sha256": sha256_file(harness)}
        summary["tools"] = {"go": tool_version([tools.go, "version"]) if tools.go else None,
                            "hugo": tool_version([tools.hugo, "version"]) if tools.hugo else None,
                            "node": tool_version([tools.node, "--version"]) if tools.node else None,
                            "setpriv": tool_version([tools.priv.setpriv, "--version"]) if tools.priv.setpriv else None}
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
            rec["redactions"] = dump(evidence / "journeys" / f"{jid}.json", rec, canaries)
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
        write_summary(evidence, summary, canaries)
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
