#!/usr/bin/env python3
"""V1-19 black-box acceptance suite for docs-matrix@v1 (offline journeys J-DM-01 to J-DM-14).

Usage:
  tests/acceptance/v1-19/run.sh --docs-matrix PATH --evidence DIR [--aibox PATH] [--journey ID ...]
        [--repo DIR] [--work-dir DIR] [--node PATH] [--hugo PATH] [--go PATH] [--npm PATH]
        [--lts0-commit SHA] [--gate-image-digest sha256:...] [--keep] [--list]

--docs-matrix   the scripts/docs-matrix executable under test (interfaces.json `checker`)
--aibox         the aibox built from the checkout (J-DM-05 CLI and MCP halves)
--evidence      directory for journeys/<ID>.json, summary.json and summary.txt
--journey       run only these journeys; the run is then marked partial
--repo          the repository under test (default: the checkout of this suite)
--lts0-commit   the recorded lts/v0 commit (J-DM-10, J-DM-11, J-DM-13; one value for all three)
--gate-image-digest  digest of localhost/aibox-docs-build:go1.27.0, recorded as gateImageDigest

J-DM-10 to J-DM-13 build and deploy: they need the gate (`podman run --network none`, Hugo,
primed Hugo, npm and Go module caches, jq, git). Each missing prerequisite fails the
journey with `missing input: ...`; a journey never passes while an input is missing.

Exit status: 0 every selected journey passed; 1 a journey failed (a missing journey input
fails the journey and names the input); 2 usage or infrastructure error, including a
missing --docs-matrix (reported as `missing input`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dm19 import j_archive, j_build, j_candidate, j_contract, j_deploy, j_docs, j_manifest, j_render  # noqa: E402,F401
from dm19.core import (DEFAULT_REPO, ORDER, REGISTRY, Contract, InfrastructureError, Tools, run_journey)  # noqa: E402
from dm19.model import sha256_file  # noqa: E402

SPEC_ID = "docs-matrix@v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--docs-matrix", dest="docs_matrix")
    ap.add_argument("--aibox")
    ap.add_argument("--evidence")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--repo")
    ap.add_argument("--work-dir")
    ap.add_argument("--node")
    ap.add_argument("--hugo")
    ap.add_argument("--go")
    ap.add_argument("--npm")
    ap.add_argument("--lts0-commit", dest="lts0_commit")
    ap.add_argument("--gate-image-digest", dest="gate_image_digest")
    ap.add_argument("--gate-mode", choices=("gate", "selftest"), default="gate",
                    help="selftest is for this suite's own unit tests: it skips the gate environment probe and is recorded in the evidence")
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
    out = []
    for block in re.split(r"^### ", c.text("journeys.md", base="spec"), flags=re.M)[1:]:
        m = re.match(r"(J-DM-\d\d):", block)
        k = re.search(r"\*\*Kind:\*\*\s*(\w+)", block)
        if m and k:
            out.append((m[1], k[1].lower()))
    return out


def executable(path: str | None) -> str | None:
    if not path:
        return None
    p = os.path.abspath(path)
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else None


def tool_version(argv: list[str]) -> str | None:
    try:
        cp = subprocess.run(argv, capture_output=True, text=True, timeout=30, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        return (cp.stdout or cp.stderr).strip().splitlines()[0] if cp.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


def write_summary(evidence: Path, summary: dict) -> None:
    (evidence / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    lines = [f"V1-19 offline acceptance ({SPEC_ID})", f"commit: {summary.get('commit')}",
             f"docs-matrix sha256 {summary.get('docsMatrix', {}).get('sha256')}; aibox sha256 {(summary.get('aibox') or {}).get('sha256')}",
             f"gate mode {summary.get('gateMode')}; gateImageDigest {summary.get('gateImageDigest')}; lts0Commit {summary.get('lts0Commit')}; hugo {summary.get('hugo')}",
             f"started {summary.get('started')}, finished {summary.get('finished')}"]
    if summary.get("gateMode") == "selftest":
        lines.append("SELFTEST GATE MODE: the gate environment was not probed; this is not a gate run")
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
    (evidence / "summary.txt").write_text("\n".join(lines) + "\n")


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    c = Contract(repo)
    if args.list:
        try:
            for jid, kind in contract_journeys(c):
                print(jid, kind, "implemented" if jid in REGISTRY else "host (scripts/verify-v1-19-host.py)")
        except Exception as exc:  # noqa: BLE001
            print(f"run.sh: {exc}", file=sys.stderr)
            return 2
        return 0
    problems = []
    dm = executable(args.docs_matrix)
    if not dm:
        problems.append(f"missing input: --docs-matrix ({'not given' if not args.docs_matrix else args.docs_matrix + ' is not an executable file'}): the scripts/docs-matrix executable under test")
    if not args.evidence:
        problems.append("--evidence DIR is required")
    if problems:
        for p in problems:
            print(f"run.sh: {p}", file=sys.stderr)
        if args.evidence:
            ev = Path(args.evidence)
            ev.mkdir(parents=True, exist_ok=True)
            write_summary(ev, {"spec": SPEC_ID, "started": now(), "finished": now(), "infrastructureError": "; ".join(problems), "journeys": [], "counts": {}})
        return 2
    evidence = Path(args.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create the evidence directory: {exc}", file=sys.stderr)
        return 2
    summary: dict = {"spec": SPEC_ID, "commit": git_head(repo), "started": now(), "journeys": [], "partial": bool(args.journey),
                     "gateMode": args.gate_mode, "lts0Commit": args.lts0_commit, "gateImageDigest": args.gate_image_digest}
    work = None
    code = 1
    try:
        offline = [j for j, k in contract_journeys(c) if k == "offline"]
        if offline != ORDER or sorted(REGISTRY) != sorted(ORDER):
            raise InfrastructureError(f"the journeys of journeys.md {offline} and the implemented journeys {sorted(REGISTRY)} differ")
        unknown = [j for j in args.journey if j not in ORDER]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys J-DM-30 to J-DM-33 run with scripts/verify-v1-19-host.py)")
        base = args.work_dir or tempfile.gettempdir()
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v119-", dir=base)))
        os.chmod(work, 0o755)
        tools = Tools(repo=repo, docs_matrix=dm, aibox=executable(args.aibox), work=work,
                      hugo=args.hugo or shutil.which("hugo"), node=args.node or shutil.which("node"),
                      go=args.go or shutil.which("go"), npm=args.npm or shutil.which("npm"),
                      lts0_commit=args.lts0_commit, gate_image_digest=args.gate_image_digest, gate_mode=args.gate_mode)
        summary["docsMatrix"] = {"name": os.path.basename(dm), "sha256": sha256_file(dm)}
        summary["aibox"] = {"name": os.path.basename(tools.aibox), "sha256": sha256_file(tools.aibox)} if tools.aibox else None
        summary["hugo"] = tool_version([tools.hugo, "version"]) if tools.hugo else None
        summary["tools"] = {"node": tool_version([tools.node, "--version"]) if tools.node else None,
                            "go": tool_version([tools.go, "version"]) if tools.go else None,
                            "git": tool_version(["git", "--version"]), "jq": tool_version(["jq", "--version"])}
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
