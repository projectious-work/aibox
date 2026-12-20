#!/usr/bin/env python3
"""V1-14 black-box acceptance suite for audio-bridge@v1 (offline journeys J-AU-01 to J-AU-15).

Usage:
  tests/acceptance/v1-14/run.sh --aibox PATH [--aibox-audio PATH] [--aibox-audio-test PATH] --evidence DIR
        [--journey ID ...] [--repo DIR] [--work-dir DIR] [--go PATH] [--hugo PATH] [--uv PATH] [--keep] [--list]

--aibox             the built v1 aibox executable (inspect, mcp serve)
--aibox-audio       the shipped aibox-audio executable
--aibox-audio-test  the aibox-audio-test executable (build tag audiotest)
--evidence          directory for journeys/<ID>.json, summary.json and summary.txt
--journey           run only these journeys; the run is then marked partial

A journey whose input is missing fails and names the input ("missing input: ..."); it never passes or skips.
Exit status: 0 every selected journey passed; 1 a journey failed; 2 usage or infrastructure error.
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
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from au14 import j_diag, j_inspect, j_plan, j_repo  # noqa: E402,F401
from au14.core import (CANARY_RE, DEFAULT_REPO, REGISTRY, SPEC_ID, Contract, InfrastructureError, Tools, bytes_forms, dump,  # noqa: E402
                       run_journey, scanner_self_test, which)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for o in ("--aibox", "--aibox-audio", "--aibox-audio-test", "--evidence", "--repo", "--work-dir", "--go", "--hugo", "--uv"):
        ap.add_argument(o)
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if not a.list and not a.evidence:
        ap.error("--evidence is required")
    return a


def git_head(repo: Path):
    try:
        cp = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return cp.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def sha(path):
    if not path or not os.path.isfile(path):
        return None
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def exe_or_none(p):
    if not p:
        return None
    p = os.path.abspath(p)
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else p  # a bad path is reported by the journey that needs it


def redact(text: str, secrets_: list[bytes]) -> str:
    for s in secrets_:
        for form in bytes_forms(s).values():
            t = form.decode("latin-1")
            if t and t in text:
                text = text.replace(t, "[canary-redacted]")
    return CANARY_RE.sub("[canary-redacted]", text)


def write_summary(ev: Path, summary: dict) -> None:
    (ev / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    L = [f"V1-14 offline acceptance ({SPEC_ID})", f"commit: {summary.get('commit')}", f"started {summary.get('started')}, finished {summary.get('finished')}"]
    for k in ("aibox", "aiboxAudio", "aiboxAudioTest"):
        L.append(f"{k}: {summary['inputs'].get(k)}")
    if summary.get("partial"):
        L.append("PARTIAL RUN: only the selected journeys ran; this is not a gate pass")
    if summary.get("infrastructureError"):
        L += ["", f"INFRASTRUCTURE ERROR: {summary['infrastructureError']}"]
    fp = summary.get("frozenInputs", {})
    if fp.get("missing") or fp.get("changed"):
        L += ["", f"frozen contract files missing {len(fp['missing'])}, changed {len(fp['changed'])}"]
    L.append("")
    for r in summary["journeys"]:
        L.append(f"{r['outcome']:8} {r['journey']:8} {r.get('checksFailed', 0):4} failed of {r.get('checks', 0):4} checks  covers {', '.join(r['covers'])}")
        for f in r.get("failures", [])[:3]:
            L.append(f"           - {f['label']}: {str(f.get('detail', ''))[:160]}")
    cn = summary["counts"]
    L += ["", f"passed {cn['passed']}, failed {cn['failed']}, total {cn['total']}"]
    (ev / "summary.txt").write_text("\n".join(L) + "\n")


def main(argv) -> int:
    a = parse_args(argv)
    repo = Path(a.repo).resolve() if a.repo else DEFAULT_REPO
    c = Contract(repo)
    offline = None
    try:
        rows = c.journeys_table()
        offline = [j for j, k, _ in rows if k == "offline"]
        covers = {j: cov for j, _, cov in rows}
    except Exception as exc:  # noqa: BLE001
        if a.list:
            print(f"run.sh: {exc}", file=sys.stderr)
            return 2
        offline, covers = sorted(REGISTRY), {}
    if a.list:
        for j, k, _ in c.journeys_table():
            print(j, k, "implemented" if j in REGISTRY else "host (scripts/verify-v1-14-host.py)")
        return 0
    ev = Path(a.evidence).resolve()
    try:
        (ev / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create the evidence directory: {exc}", file=sys.stderr)
        return 2
    summary = {"spec": SPEC_ID, "commit": git_head(repo), "started": now(), "journeys": [], "partial": bool(a.journey),
               "inputs": {"aibox": sha(a.aibox), "aiboxAudio": sha(a.aibox_audio), "aiboxAudioTest": sha(a.aibox_audio_test)},
               "counts": {"passed": 0, "failed": 0, "total": 0}}
    code = 1
    work = None
    try:
        if sorted(offline) != sorted(REGISTRY):
            raise InfrastructureError(f"the offline journeys of journeys.md {offline} and the implemented journeys {sorted(REGISTRY)} differ")
        unknown = [j for j in a.journey if j not in REGISTRY]
        if unknown:
            raise InfrastructureError(f"unknown or host journey IDs: {unknown} (host journeys run with scripts/verify-v1-14-host.py)")
        probs = scanner_self_test()
        if probs:
            raise InfrastructureError(f"the audio canary scanner self-test failed: {probs}")
        work = Path(tempfile.mkdtemp(prefix="v114-", dir=a.work_dir)) if a.work_dir else Path(tempfile.mkdtemp(prefix="v114-"))
        os.chmod(work, 0o755)
        hugo = a.hugo or which("hugo")
        go = a.go or which("go")
        tools = Tools(repo=repo, work=work, aibox=exe_or_none(a.aibox), aibox_audio=exe_or_none(a.aibox_audio),
                      aibox_audio_test=exe_or_none(a.aibox_audio_test), go=go, hugo=hugo, uv=a.uv or which("uv"),
                      strace=which("strace"), unshare=which("unshare"))
        summary["frozenInputs"] = c.freeze_problems() if (c.spec / "FREEZE.sha256").is_file() else {"missing": ["docs/specs/audio-bridge/v1/FREEZE.sha256"], "changed": []}
        for jid in (a.journey or offline):
            jd = REGISTRY[jid]
            rec = run_journey(jd, tools, covers.get(jid) or jd.docstring_reqs)
            (ev / "journeys" / f"{jid}.json").write_text(redact(json.dumps(rec, indent=2, sort_keys=True, default=str) + "\n", [tools.marker]))
            summary["journeys"].append({k: rec[k] for k in ("journey", "covers", "outcome", "checks", "checksFailed", "failures")})
            print(f"{rec['outcome']:8} {jid} ({rec['checksFailed']} of {rec['checks']} checks failed)", flush=True)
            for f in rec["failures"][:2]:
                print(f"           - {f['label']}: {str(f.get('detail', ''))[:200]}", flush=True)
        passed = sum(1 for r in summary["journeys"] if r["outcome"] == "passed")
        summary["counts"] = {"passed": passed, "failed": len(summary["journeys"]) - passed, "total": len(summary["journeys"])}
        code = 0 if summary["counts"]["failed"] == 0 and not (summary["frozenInputs"]["missing"] or summary["frozenInputs"]["changed"]) else 1
    except InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        print(f"run.sh: {exc}", file=sys.stderr)
        code = 2
    finally:
        summary["finished"] = now()
        write_summary(ev, summary)
        if work and not a.keep:
            for dp, dns, fns in os.walk(work):
                for n in dns + fns:
                    try:
                        if not os.path.islink(os.path.join(dp, n)):
                            os.chmod(os.path.join(dp, n), 0o700 if n in dns else 0o600)
                    except OSError:
                        pass
            shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
