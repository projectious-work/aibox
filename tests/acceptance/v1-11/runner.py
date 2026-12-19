#!/usr/bin/env python3
"""V1-11 black-box acceptance suite for terminal-workspace@v3 (offline and offline-tmux journeys J-TW-01 to J-TW-23).

Usage:
  tests/acceptance/v1-11/run.sh --aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH --aibox-status PATH
        --aibox-harness PATH --evidence DIR [--journey ID ...] [--aibox-release PATH] [--tmux PATH]
        [--repo DIR] [--work-dir DIR] [--keep] [--list]

The executables are the products built with the build tag `twtest` (the seams of tw11/seams.py). --aibox-release is
an optional build without the tag, used to check that the seams are inert there (TW-004).
--journey runs only the named journeys; the run is then marked partial.

Exit status: 0 every selected journey passed; 1 a journey failed or an input is missing ("missing input: ...");
2 usage or infrastructure error.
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

from tw11 import (j_attention, j_contract, j_generation, j_misc, j_plan, j_refresh, j_render, j_preview, j_status, j_theme, j_tmux)  # noqa: E402,F401
from tw11.core import (DEFAULT_REPO, REGISTRY, Contract, InfrastructureError, MissingInput, Tools, new_canary, run_journey,  # noqa: E402
                       sha256_file)

SPEC_ID = "terminal-workspace@v3"
PRODUCTS = [("aibox", "--aibox"), ("aibox_tmux", "--aibox-tmux"), ("aibox_agent_signal", "--aibox-agent-signal"),
            ("aibox_status", "--aibox-status"), ("aibox_harness", "--aibox-harness")]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for attr, flag in PRODUCTS:
        ap.add_argument(flag, dest=attr)
    ap.add_argument("--aibox-release", dest="aibox_release")
    ap.add_argument("--tmux")
    ap.add_argument("--evidence")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--repo")
    ap.add_argument("--work-dir")
    ap.add_argument("--uv")
    ap.add_argument("--hugo")
    ap.add_argument("--go")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if not args.list and not args.evidence:
        ap.error("--evidence is required")
    return args


def contract_journeys(c: Contract) -> list[dict]:
    """The journeys of journeys.md: id, kind and covers, in file order."""
    text = c.text("journeys.md")
    out = []
    for m in re.finditer(r"^### (J-TW-\d\d): .*?\n(.*?)(?=^### |\Z)", text, re.M | re.S):
        kind = re.search(r"\*\*Kind:\*\* ([a-z-]+)", m.group(2))
        covers = re.search(r"\*\*Covers:\*\* ([^\n]+)", m.group(2))
        out.append({"id": m.group(1), "kind": kind.group(1) if kind else "?", "covers": sorted(set(re.findall(r"TW-\d{3}", covers.group(1)))) if covers else []})
    return out


def executable(path: str | None, label: str) -> str | None:
    if not path:
        return None
    p = os.path.abspath(path)
    if not (os.path.isfile(p) and os.access(p, os.X_OK)):
        raise InfrastructureError(f"{label} {path} is not an executable file")
    return p


def git_head(repo: Path) -> str | None:
    try:
        cp = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return cp.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def tool_version(argv: list[str]) -> str | None:
    try:
        cp = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        return (cp.stdout or cp.stderr).strip().splitlines()[0] if cp.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


def redact(text: str, canaries: list[str]) -> tuple[str, int]:
    n = 0
    for cn in canaries:
        if cn and cn in text:
            n += text.count(cn)
            text = text.replace(cn, "[canary-redacted]")
    return text, n


def dump(path: Path, obj, canaries: list[str]) -> int:
    text, n = redact(json.dumps(obj, indent=2, default=str) + "\n", canaries)
    path.write_text(text)
    return n


def write_summary(evidence: Path, summary: dict, canaries: list[str]) -> None:
    dump(evidence / "summary.json", summary, canaries)
    lines = [f"V1-11 offline acceptance ({SPEC_ID}, operator-interface@v3)", f"commit: {summary.get('commit')}",
             f"started {summary.get('started')}, finished {summary.get('finished')}"]
    for name, info in (summary.get("products") or {}).items():
        lines.append(f"{name} sha256 {info.get('sha256')}")
    lines.append(f"tmux: {summary.get('tmux')}")
    if summary.get("partial"):
        lines.append("PARTIAL RUN: only the selected journeys ran; this is not a gate pass")
    for m in summary.get("missingInputs", []):
        lines.append(f"missing input: {m}")
    if summary.get("infrastructureError"):
        lines += ["", f"INFRASTRUCTURE ERROR: {summary['infrastructureError']}"]
    fp = summary.get("frozenInputs", {})
    if fp.get("missing") or fp.get("changed"):
        lines += ["", f"frozen contract files missing: {len(fp.get('missing', []))}, changed: {len(fp.get('changed', []))}"]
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
            for j in contract_journeys(c):
                print(j["id"], j["kind"], "implemented" if j["id"] in REGISTRY else "host (scripts/verify-v1-11-host.py)")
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
    summary: dict = {"spec": SPEC_ID, "commit": git_head(repo), "started": now(), "journeys": [], "partial": bool(args.journey)}
    canaries: list[str] = [new_canary()]
    work = None
    code = 1
    try:
        found = {attr: executable(getattr(args, attr), flag) for attr, flag in PRODUCTS}
        release = executable(args.aibox_release, "--aibox-release")
        missing = [f"{flag} (the {attr.replace('_', '-')} executable under test)" for attr, flag in PRODUCTS if not found[attr]]
        if missing:
            summary["missingInputs"] = missing
            for m in missing:
                print(f"run.sh: missing input: {m}", file=sys.stderr)
            raise InfrastructureError("missing input: " + "; ".join(missing))
        listed = contract_journeys(c)
        mine = {j["id"]: j for j in listed if j["kind"] in ("offline", "offline-tmux")}
        if sorted(mine) != sorted(REGISTRY):
            raise InfrastructureError(f"the journeys of journeys.md {sorted(mine)} and the implemented journeys {sorted(REGISTRY)} differ")
        for jid, j in mine.items():
            if sorted(set(REGISTRY[jid].covers)) != j["covers"] or REGISTRY[jid].kind != j["kind"]:
                raise InfrastructureError(f"{jid}: the kind or the covers differ from journeys.md ({REGISTRY[jid].kind} {sorted(set(REGISTRY[jid].covers))} vs {j['kind']} {j['covers']})")
        unknown = [j for j in args.journey if j not in REGISTRY]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys run with scripts/verify-v1-11-host.py)")
        base = args.work_dir or tempfile.gettempdir()
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v111-", dir=base)))
        os.chmod(work, 0o755)
        tools = Tools(repo=repo, work=work, tmux=args.tmux or shutil.which("tmux"), uv=args.uv or shutil.which("uv"), hugo=args.hugo or shutil.which("hugo"),
                      go=args.go or shutil.which("go"), git=shutil.which("git"), aibox_release=release, canaries=canaries, **found)
        summary["products"] = {a: {"name": os.path.basename(p), "sha256": sha256_file(p)} for a, p in found.items() if p}
        summary["tmux"] = tool_version([tools.tmux, "-V"]) if tools.tmux else None
        try:
            summary["frozenInputs"] = c.freeze_problems()
        except Exception as exc:  # noqa: BLE001
            summary["frozenInputs"] = {"missing": [str(exc)], "changed": []}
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
            rec["redactions"] = dump(evidence / "journeys" / f"{jid}.json", rec, canaries)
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
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(2)
