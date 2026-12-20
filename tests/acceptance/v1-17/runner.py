#!/usr/bin/env python3
"""V1-17 black-box acceptance suite for harness-sidebar@v2 (offline and offline-tmux journeys). See run.sh for the arguments."""
from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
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

from sb17 import j_offline, j_static, j_tmux  # noqa: E402,F401
from sb17.lib import REGISTRY, SPEC_ID, SPEC_REL, InfrastructureError, SbTools, new_canary, run_journey, sha256_file  # noqa: E402

_spec = importlib.util.spec_from_file_location("runner_v111", HERE.parent / "v1-11" / "runner.py")
_v111 = importlib.util.module_from_spec(_spec)
sys.modules["runner_v111"] = _v111
_spec.loader.exec_module(_v111)

HOST = ["J-SB-18", "J-SB-19", "J-SB-20"]
PRODUCT_FLAGS = {"sidebar": "--aibox-sidebar", "sidebar_release": "--aibox-sidebar-release", "aibox": "--aibox", "aibox_tmux": "--aibox-tmux",
                 "aibox_agent_signal": "--aibox-agent-signal", "aibox_status": "--aibox-status"}
# the binaries a journey cannot run without (a missing one fails the journey)
NEEDS = {"J-SB-08": ["sidebar", "sidebar_release"], "J-SB-09": ["sidebar", "sidebar_release"],
         **{f"J-SB-{n}": ["sidebar", "aibox_tmux", "aibox_agent_signal"] for n in ("12", "13", "14", "15", "16", "17")}}
for _n in ("01", "02", "03", "04", "05", "06", "07", "10", "11"):
    NEEDS[f"J-SB-{_n}"] = ["sidebar"] if _n != "10" else []


# Journeys that measure a duration run after all others: J-SB-01 compiles the whole project, and beside it J-SB-14 measures the machine.
ALONE = ("J-SB-14",)


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__)
    for attr, flag in PRODUCT_FLAGS.items():
        ap.add_argument(flag, dest=attr)
    for flag in ("--tmux", "--evidence", "--repo", "--work-dir", "--uv", "--go", "--strace"):
        ap.add_argument(flag)
    ap.add_argument("--allow-exec", action="append", default=[])
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if not a.list and not a.evidence:
        ap.error("--evidence is required")
    return a


def contract_journeys(repo: Path):
    text = (repo / SPEC_REL / "journeys.md").read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"^### (J-SB-\d\d): .*?\n(.*?)(?=^### |\Z)", text, re.M | re.S):
        kind = re.search(r"\*\*Kind:\*\* ([a-z-]+)", m.group(2))
        cov = re.search(r"\*\*Covers:\*\* ([^\n]+)", m.group(2))
        out[m.group(1)] = {"kind": kind.group(1) if kind else "?", "covers": sorted(set(re.findall(r"SB-\d{3}", cov.group(1)))) if cov else []}
    return out


def main(argv) -> int:
    args = parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else HERE.parent.parent.parent
    try:
        cj = contract_journeys(repo)
    except OSError as exc:
        print(f"run.sh: cannot read the journeys of {SPEC_REL} below {repo}: {exc}", file=sys.stderr)
        return 2
    if args.list:
        for jid, j in cj.items():
            print(jid, j["kind"], "implemented" if jid in REGISTRY else "host (scripts/verify-v1-17-host.py)")
        return 0
    unknown = [j for j in args.journey if j not in cj]
    if unknown:
        print(f"run.sh: unknown journey {unknown}", file=sys.stderr)
        return 2
    host_asked = [j for j in args.journey if j in HOST]
    if host_asked:
        print(f"run.sh: {host_asked} are host journeys: run scripts/verify-v1-17-host.py", file=sys.stderr)
        return 2
    selected = [j for j in sorted(REGISTRY) if not args.journey or j in args.journey]
    if not selected:
        print("run.sh: no journey is selected", file=sys.stderr)
        return 2
    evidence = Path(args.evidence).resolve()
    (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    canaries = [new_canary()]
    summary = {"spec": SPEC_ID, "commit": _v111.git_head(repo), "started": _v111.now(), "partial": bool(args.journey), "journeys": []}
    work, code = None, 1
    try:
        found = {}
        for attr, flag in PRODUCT_FLAGS.items():
            found[attr] = _v111.executable(getattr(args, attr), flag)
        for jid, j in cj.items():
            if j["kind"] != "host" and jid in REGISTRY and (REGISTRY[jid].kind != j["kind"] or sorted(set(REGISTRY[jid].covers)) != j["covers"]):
                raise InfrastructureError(f"{jid}: the kind or the covers differ from journeys.md")
        if sorted(j for j, v in cj.items() if v["kind"] != "host") != sorted(REGISTRY):
            raise InfrastructureError("the journeys of journeys.md and the implemented journeys differ")
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v117-", dir=args.work_dir or tempfile.gettempdir())))
        os.chmod(work, 0o755)
        tools = SbTools(repo=repo, work=work, aibox=found["aibox"], aibox_tmux=found["aibox_tmux"], aibox_agent_signal=found["aibox_agent_signal"], aibox_status=found["aibox_status"],
                        tmux=args.tmux or shutil.which("tmux"), uv=args.uv or shutil.which("uv"), go=args.go or shutil.which("go"), git=shutil.which("git"),
                        canaries=canaries, sidebar=found["sidebar"], sidebar_release=found["sidebar_release"], strace=args.strace or shutil.which("strace"))
        tools.allow_exec = list(args.allow_exec)
        summary["products"] = {a: {"name": os.path.basename(p), "sha256": sha256_file(p)} for a, p in found.items() if p}
        summary["tmux"] = _v111.tool_version([tools.tmux, "-V"]) if tools.tmux else None

        def one(jid):
            missing = [f"{PRODUCT_FLAGS[n]} ({n.replace('_', '-')} executable)" for n in NEEDS.get(jid, []) if not found[n]]
            t0 = time.monotonic()
            if missing:
                rec = {"journey": jid, "kind": REGISTRY[jid].kind, "covers": REGISTRY[jid].covers, "outcome": "failed", "checksPassed": 0, "checksFailed": 1, "durationSeconds": 0,
                       "checks": [], "failures": [{"n": 1, "case": "", "check": "missing input: " + "; ".join(missing), "reqs": [], "ok": False}]}
            else:
                rec = run_journey(REGISTRY[jid], tools)
            print(f"{jid} {rec['outcome']} ({time.monotonic() - t0:.1f}s)", file=sys.stderr, flush=True)
            rec["redactions"] = _v111.dump(evidence / "journeys" / f"{jid}.json", rec, canaries + [c for c in __import__("sb17.lib", fromlist=["x"]).fx("secrets/canaries.json")["canaries"]])
            return rec

        recs = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(args.jobs, 3))) as ex:
            for rec in ex.map(one, [j for j in selected if j not in ALONE]):
                recs[rec["journey"]] = rec
        for jid in [j for j in selected if j in ALONE]:
            recs[jid] = one(jid)
        rows = []
        for jid in cj:
            if jid in recs:
                r = recs[jid]
                rows.append({**{k: r[k] for k in ("covers", "outcome", "checksPassed", "checksFailed", "durationSeconds")}, "journey": jid,
                             **({"firstFailures": [f"{f['case'] + ': ' if f['case'] else ''}{f['check']}"[:200] for f in r["failures"][:5]]} if r["failures"] else {})})
            else:
                rows.append({"journey": jid, "outcome": "not_run", "reason": "host journey (scripts/verify-v1-17-host.py)" if jid in HOST else "filtered out"})
        summary["journeys"] = rows
        o = [r["outcome"] for r in rows]
        summary["counts"] = {"passed": o.count("passed"), "failed": o.count("failed"), "not_run": o.count("not_run"), "total": len(rows)}
        summary["passed"] = [r["journey"] for r in rows if r["outcome"] == "passed"]
        summary["failed"] = [r["journey"] for r in rows if r["outcome"] == "failed"]
        summary["not_run"] = [r["journey"] for r in rows if r["outcome"] == "not_run"]
        code = 0 if not summary["failed"] and summary["passed"] else 1
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        print(f"run.sh: infrastructure error: {exc}", file=sys.stderr)
        code = 2
    finally:
        summary["finished"] = _v111.now()
        _v111.dump(evidence / "summary.json", summary, canaries)
        if work:
            from tw11.core import stop_tmux_below
            left = stop_tmux_below(work)
            if left:
                print(f"run.sh: ended {len(left)} tmux processes that journeys left below {work}", file=sys.stderr)
        if work and not args.keep:
            shutil.rmtree(work, ignore_errors=True)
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
