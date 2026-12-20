#!/usr/bin/env python3
"""V1-13 black-box acceptance suite for workspace-preview@v2 (the offline journeys J-PV-01 to J-PV-23 of journeys.md).

Usage:
  tests/acceptance/v1-13/run.sh --aibox-preview PATH --aibox-tex PATH --aibox-copy PATH --aibox-pdf-server PATH --evidence DIR
        [--aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH --aibox-status PATH --aibox-harness PATH]   (J-PV-23 only)
        [--journey ID ...] [--jobs N] [--timeout-journey SECONDS] [--tmux PATH] [--vim PATH] [--lua PATH] [--strace PATH]
        [--hugo PATH] [--uv PATH] [--go PATH] [--repo DIR] [--work-dir DIR] [--keep] [--list]

The four executables are built with `-tags pvtest`; `aibox` and its helpers with `-tags twtest` (J-PV-23). Journeys are independent
and run in separate processes (--jobs, default 3): each owns a temporary work area below --work-dir. --journey runs only the named
journeys; the run is then marked partial. Every journey has a time limit (--timeout-journey, default 900 s).
Exit status: 0 every selected journey passed; 1 a journey failed or an input is missing; 2 usage or infrastructure error.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "v1-11"))

from pv13 import j_latex, j_recipes, j_refresh, j_render, j_sandbox, j_server, j_static, j_vim_yazi, j_viewers  # noqa: E402,F401
from pv13.lib import REGISTRY, SPEC_ID, SPEC_REL, PreviewContract, PvTools  # noqa: E402
from tw11.core import DEFAULT_REPO, InfrastructureError, new_canary, run_journey, sha256_file  # noqa: E402
import runner_common as rc  # noqa: E402

PRODUCTS = [("aibox_preview", "--aibox-preview"), ("aibox_tex", "--aibox-tex"), ("aibox_copy", "--aibox-copy"), ("aibox_pdf_server", "--aibox-pdf-server")]
OPTIONAL_PRODUCTS = [("aibox", "--aibox"), ("aibox_tmux", "--aibox-tmux"), ("aibox_agent_signal", "--aibox-agent-signal"), ("aibox_status", "--aibox-status"), ("aibox_harness", "--aibox-harness")]
TOOL_OPTS = ["--tmux", "--vim", "--lua", "--strace", "--hugo", "--uv", "--go", "--repo", "--work-dir", "--evidence"]
HOST_JOURNEYS = tuple(f"J-PV-{n}" for n in range(30, 39))


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for attr, flag in PRODUCTS + OPTIONAL_PRODUCTS:
        ap.add_argument(flag, dest=attr)
    for flag in TOOL_OPTS:
        ap.add_argument(flag)
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--timeout-journey", type=float, default=900.0)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--child", help=argparse.SUPPRESS)          # internal: run one journey in this process, write its record to --child-out
    ap.add_argument("--child-out", help=argparse.SUPPRESS)
    ap.add_argument("--canary", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if not args.list and not args.evidence:
        ap.error("--evidence is required")
    return args


def contract_journeys(c: PreviewContract) -> list[dict]:
    out = []
    for m in re.finditer(r"^### (J-PV-\d\d): .*?\n(.*?)(?=^### |\Z)", c.text("journeys.md"), re.M | re.S):
        kind = re.search(r"\*\*Kind:\*\* ([a-z-]+)", m.group(2))
        covers = re.search(r"\*\*Covers:\*\* ([^\n]+)", m.group(2))
        out.append({"id": m.group(1), "kind": kind.group(1) if kind else "?", "covers": sorted(set(re.findall(r"PV-\d{3}", covers.group(1)))) if covers else []})
    return out


def make_tools(args, repo: Path, work: Path, canaries: list[str]) -> tuple[PvTools, dict]:
    found = {attr: rc.executable(getattr(args, attr), flag) for attr, flag in PRODUCTS + OPTIONAL_PRODUCTS}
    which = shutil.which
    return PvTools(repo=repo, work=work, tmux=args.tmux or which("tmux"), uv=args.uv or which("uv"), hugo=args.hugo or which("hugo"), go=args.go or which("go"), git=which("git"),
                   canaries=canaries, vim=args.vim or which("vim"), lua=args.lua or which("lua5.4") or which("lua"), strace=args.strace or which("strace"),
                   aibox=found["aibox"], aibox_tmux=found["aibox_tmux"], aibox_agent_signal=found["aibox_agent_signal"], aibox_status=found["aibox_status"], aibox_harness=found["aibox_harness"],
                   aibox_preview=found["aibox_preview"], aibox_tex=found["aibox_tex"], aibox_copy=found["aibox_copy"], aibox_pdf_server=found["aibox_pdf_server"]), found


def run_child(args) -> int:
    """One journey in this process (the parent started it with a time limit)."""
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    work = Path(os.path.realpath(tempfile.mkdtemp(prefix=f"aibox-v113-{args.child[-2:]}-", dir=args.work_dir or tempfile.gettempdir())))
    os.chmod(work, 0o755)
    try:
        tools, _ = make_tools(args, repo, work, [args.canary or new_canary()])
        rec = run_journey(REGISTRY[args.child], tools)
        rec["redactions"] = rc.dump(Path(args.child_out), rec, tools.canaries)
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    return 0


def spawn(args, jid: str, evidence: Path, canary: str) -> dict:
    out = evidence / "journeys" / f"{jid}.json"
    argv = [sys.executable, "-I", str(HERE / "runner.py"), "--child", jid, "--child-out", str(out), "--canary", canary, "--evidence", str(evidence)]
    for k, v in vars(args).items():
        if v and k in {a for a, _ in PRODUCTS + OPTIONAL_PRODUCTS} | {"tmux", "vim", "lua", "strace", "hugo", "uv", "go", "repo", "work_dir"}:
            argv += ["--" + k.replace("_", "-"), str(v)]
    if args.keep:
        argv.append("--keep")
    t0 = time.monotonic()
    try:
        p = subprocess.run(argv, capture_output=True, timeout=args.timeout_journey, start_new_session=True)
        err = p.stderr.decode("utf-8", "replace")[-2000:]
        code = p.returncode
    except subprocess.TimeoutExpired as exc:
        code, err = None, f"the journey exceeded its time limit of {args.timeout_journey} s"
    if out.exists():
        rec = json.loads(out.read_text())
    else:
        rec = {"journey": jid, "covers": REGISTRY[jid].covers, "outcome": "failed", "checksPassed": 0, "checksFailed": 1, "durationSeconds": round(time.monotonic() - t0, 1),
               "failures": [{"case": "", "check": f"the journey did not finish (exit {code}): {err}"}]}
        out.write_text(json.dumps(rec, indent=1))
    return rec


def main(argv) -> int:
    args = parse_args(argv)
    if args.child:
        return run_child(args)
    repo = Path(args.repo).resolve() if args.repo else DEFAULT_REPO
    c = PreviewContract(repo)
    mine = {j["id"]: j for j in contract_journeys(c) if j["kind"] in ("offline", "offline-tmux")}
    if args.list:
        for j in contract_journeys(c):
            print(j["id"], j["kind"], "implemented" if j["id"] in REGISTRY else "host (scripts/verify-v1-13-host.py)")
        return 0
    evidence = Path(args.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create the evidence directory: {exc}", file=sys.stderr)
        return 2
    summary: dict = {"spec": SPEC_ID, "commit": rc.git_head(repo), "started": rc.now(), "journeys": [], "partial": bool(args.journey)}
    canary = new_canary()
    code = 1
    try:
        missing = [f"{flag} (the {attr.replace('_', '-')} executable under test)" for attr, flag in PRODUCTS if not rc.executable(getattr(args, attr), flag)]
        if missing:
            summary["missingInputs"] = missing
            raise InfrastructureError("missing input: " + "; ".join(missing))
        if sorted(mine) != sorted(REGISTRY):
            raise InfrastructureError(f"the journeys of journeys.md {sorted(mine)} and the implemented journeys {sorted(REGISTRY)} differ")
        for jid, j in mine.items():
            if sorted(set(REGISTRY[jid].covers)) != j["covers"] or REGISTRY[jid].kind != j["kind"]:
                raise InfrastructureError(f"{jid}: the kind or the covers differ from journeys.md ({REGISTRY[jid].kind} {sorted(set(REGISTRY[jid].covers))} vs {j['kind']} {j['covers']})")
        unknown = [j for j in args.journey if j not in REGISTRY]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys run with scripts/verify-v1-13-host.py)")
        summary["products"] = {a: {"name": os.path.basename(p), "sha256": sha256_file(p)} for a, p in ((a, rc.executable(getattr(args, a), f)) for a, f in PRODUCTS + OPTIONAL_PRODUCTS) if p}
        fp = c.freeze_problems()
        summary["frozenInputs"] = fp
        summary["readings"] = {"terminal-workspace": "spec frozen against terminal-workspace@v2; read as @v3 (READINGS PV-R1)"}
        order = sorted(REGISTRY)
        selected = [j for j in order if not args.journey or j in args.journey]
        records = {}
        with cf.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            futs = {ex.submit(spawn, args, j, evidence, canary): j for j in selected}
            for f in cf.as_completed(futs):
                j = futs[f]
                records[j] = f.result()
                print(f"{j} {records[j]['outcome']} ({records[j].get('durationSeconds')}s)", file=sys.stderr)
        recs = []
        for jid in order:
            recs.append(records.get(jid) or {"journey": jid, "covers": REGISTRY[jid].covers, "outcome": "not_run", "reason": "filtered out"})
        summary["journeys"] = [{**{k: r[k] for k in ("journey", "covers", "outcome", "checksPassed", "checksFailed", "durationSeconds") if k in r},
                                **({"firstFailures": [f"{f['case'] + ': ' if f['case'] else ''}{f['check']}"[:200] for f in r.get("failures", [])[:5]]} if r.get("failures") else {})} for r in recs]
        outcomes = [r["outcome"] for r in recs if r["journey"] in selected]
        summary["counts"] = {"passed": outcomes.count("passed"), "failed": outcomes.count("failed"), "not_run": len(recs) - len(selected), "total": len(recs)}
        code = 0 if outcomes and all(o == "passed" for o in outcomes) else 1
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        print(f"run.sh: infrastructure error: {exc}", file=sys.stderr)
        code = 2
    finally:
        summary["finished"] = rc.now()
        rc.write_summary(evidence, summary, [canary], "V1-13 offline acceptance (workspace-preview@v2)")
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
