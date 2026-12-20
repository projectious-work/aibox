#!/usr/bin/env python3
"""V1-12 black-box acceptance suite for workspace-theme@v1 (offline and offline-tmux journeys of journeys.md).

Usage:
  tests/acceptance/v1-12/run.sh --aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH --aibox-status PATH
        --aibox-harness PATH --aibox-theme PATH --evidence DIR [--journey ID ...] [--tmux PATH] [--starship PATH]
        [--powerkit DIR] [--v0-ref REF] [--repo DIR] [--work-dir DIR] [--keep] [--list]

The executables are built with the tags `twtest thtest`. The terminal-workspace journeys of the same phase run with
tests/acceptance/v1-11/run.sh. --journey runs only the named journeys; the run is then marked partial.
Exit status: 0 every selected journey passed; 1 a journey failed or an input is missing; 2 usage or infrastructure error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "v1-11"))

from th12 import j_contract, j_docs, j_render, j_select, j_shell, j_status, j_tmux  # noqa: E402,F401
from th12.lib import REGISTRY, SPEC_ID, SPEC_REL, ThemeContract, ThTools  # noqa: E402
from tw11.core import DEFAULT_REPO, InfrastructureError, new_canary, run_journey, sha256_file  # noqa: E402
import runner_common as rc  # noqa: E402

PRODUCTS = [("aibox", "--aibox"), ("aibox_tmux", "--aibox-tmux"), ("aibox_agent_signal", "--aibox-agent-signal"), ("aibox_status", "--aibox-status"),
            ("aibox_harness", "--aibox-harness"), ("aibox_theme", "--aibox-theme")]
HOST_JOURNEYS = ("host",)


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for attr, flag in PRODUCTS:
        ap.add_argument(flag, dest=attr)
    for flag in ("--tmux", "--evidence", "--repo", "--work-dir", "--uv", "--hugo", "--go", "--starship", "--powerkit", "--v0-ref"):
        ap.add_argument(flag)
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if not args.list and not args.evidence:
        ap.error("--evidence is required")
    return args


def contract_journeys(c: ThemeContract) -> list[dict]:
    out = []
    for m in re.finditer(r"^### (J-TH-\d\d): .*?\n(.*?)(?=^### |\Z)", c.text("journeys.md"), re.M | re.S):
        kind = re.search(r"\*\*Kind:\*\* ([a-z-]+)", m.group(2))
        covers = re.search(r"\*\*Covers:\*\* ([^\n]+)", m.group(2))
        out.append({"id": m.group(1), "kind": kind.group(1) if kind else "?", "covers": sorted(set(re.findall(r"TH-\d{3}", covers.group(1)))) if covers else []})
    return out


def freeze_problems(c: ThemeContract) -> dict:
    missing, changed = [], []
    for line in c.text("FREEZE.sha256").splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            name = name.strip().lstrip("*")
            p = c.spec / name
            if not p.is_file():
                missing.append(f"{SPEC_REL}/{name}")
            elif sha256_file(p) != digest:
                changed.append(f"{SPEC_REL}/{name}")
    return {"missing": missing, "changed": changed}


def main(argv) -> int:
    args = parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    c = ThemeContract(repo)
    if args.list:
        for j in contract_journeys(c):
            print(j["id"], j["kind"], "implemented" if j["id"] in REGISTRY else "host (scripts/verify-v1-12-host.py)")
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
        found = {attr: rc.executable(getattr(args, attr), flag) for attr, flag in PRODUCTS}
        missing = [f"{flag} (the {attr.replace('_', '-')} executable under test)" for attr, flag in PRODUCTS if not found[attr]]
        if missing:
            summary["missingInputs"] = missing
            raise InfrastructureError("missing input: " + "; ".join(missing))
        mine = {j["id"]: j for j in contract_journeys(c) if j["kind"] in ("offline", "offline-tmux")}
        if sorted(mine) != sorted(REGISTRY):
            raise InfrastructureError(f"the journeys of journeys.md {sorted(mine)} and the implemented journeys {sorted(REGISTRY)} differ")
        for jid, j in mine.items():
            if sorted(set(REGISTRY[jid].covers)) != j["covers"] or REGISTRY[jid].kind != j["kind"]:
                raise InfrastructureError(f"{jid}: the kind or the covers differ from journeys.md ({REGISTRY[jid].kind} {sorted(set(REGISTRY[jid].covers))} vs {j['kind']} {j['covers']})")
        unknown = [j for j in args.journey if j not in REGISTRY]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys run with scripts/verify-v1-12-host.py)")
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v112-", dir=args.work_dir or tempfile.gettempdir())))
        os.chmod(work, 0o755)
        tools = ThTools(repo=repo, work=work, tmux=args.tmux or shutil.which("tmux"), uv=args.uv or shutil.which("uv"), hugo=args.hugo or shutil.which("hugo"),
                        go=args.go or shutil.which("go"), git=shutil.which("git"), canaries=canaries, starship=args.starship or shutil.which("starship"),
                        powerkit=args.powerkit, v0_ref=args.v0_ref or "7d5b9310d4448785498742d53f30759afda61573", **found)
        summary["products"] = {a: {"name": os.path.basename(p), "sha256": sha256_file(p)} for a, p in found.items() if p}
        summary["tmux"] = rc.tool_version([tools.tmux, "-V"]) if tools.tmux else None
        summary["frozenInputs"] = freeze_problems(c)
        order = sorted(REGISTRY)
        selected = [j for j in order if not args.journey or j in args.journey]
        records = []
        for jid in order:
            if jid not in selected:
                records.append({"journey": jid, "covers": REGISTRY[jid].covers, "outcome": "not_run", "reason": "filtered out"})
                continue
            t0 = time.monotonic()
            print(f"{jid} ...", end="", flush=True, file=sys.stderr)
            rec = run_journey(REGISTRY[jid], tools)
            print(f" {rec['outcome']} ({time.monotonic() - t0:.1f}s)", file=sys.stderr)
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
        rc.write_summary(evidence, summary, canaries, "V1-12 offline acceptance (workspace-theme@v1)")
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
