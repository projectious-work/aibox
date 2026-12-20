#!/usr/bin/env python3
"""V1-16 black-box acceptance suite: doctor@v2 (J-DR-01 to J-DR-17), guidance@v2 (J-GD-01 to J-GD-10, J-GD-20, J-GD-21) and the changed
journeys of operator-interface@v4 (J-OI-02, 04, 05, 07, 08, 09, 11, 23, 25, 26, 27, 37). Host journeys: scripts/verify-v1-16-host.py.

  tests/acceptance/v1-16/run.sh --aibox BIN --aibox-seams BIN --repo ROOT --evidence DIR [--journey ID ...] [--jobs N] [--list]
        [--uv PATH] [--node PATH] [--go PATH] [--openssl PATH] [--strace PATH] [--work-dir DIR] [--keep] [--journey-timeout S]

--aibox is the release build (no seam tag); --aibox-seams is the build with the tag `drtest` (doctor@v2 testSeams). A journey whose input
is not given fails with "missing input: ..." and is never counted as passed. Exit 0: every selected journey passed; 1: a journey failed;
2: usage or infrastructure error, an unknown journey or no selected journey. Run as an ordinary user, or as root (then the product runs as uid 65534
through setpriv, as doctor@v2 testSeams.realize requires)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dr16  # noqa: E402,F401
from dr16 import contract as C  # noqa: E402
from dr16 import core  # noqa: E402

OI_MINE = ["J-OI-02", "J-OI-04", "J-OI-05", "J-OI-07", "J-OI-08", "J-OI-09", "J-OI-11", "J-OI-23", "J-OI-25", "J-OI-26", "J-OI-27", "J-OI-37"]
SPEC_ID = "doctor@v2 guidance@v2 operator-interface@v4"


def load_journeys():
    from dr16 import j_doctor1, j_doctor2, j_guidance1, j_guidance2, j_oi  # noqa: F401
    contract = {}
    for which, prefix in (("doctor", "J-DR"), ("guidance", "J-GD"), ("oi", "J-OI")):
        for j in C.journeys(which, prefix):
            contract[j["id"]] = {**j, "spec": which}
    for jid, jd in core.REGISTRY.items():
        c = contract.get(jid)
        if c:
            jd.covers, jd.kind = c["covers"], c["kind"]
    return contract


def mine(contract):
    return {jid: c for jid, c in contract.items() if c["kind"] == "offline" and (jid.startswith(("J-DR", "J-GD")) or jid in OI_MINE)}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def args_of(argv):
    ap = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for f in ("--aibox", "--aibox-seams", "--repo", "--evidence", "--uv", "--node", "--go", "--openssl", "--strace", "--work-dir", "--worker", "--worker-out"):
        ap.add_argument(f)
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--jobs", type=int, default=int(os.environ.get("ACCEPTANCE_JOBS") or 2))
    ap.add_argument("--journey-timeout", type=float, default=float(os.environ.get("ACCEPTANCE_JOURNEY_TIMEOUT") or 1500))
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--selftest-hint", action="store_true", help="self-test of the suite only: tell a stand-in product which fixture case it runs (env DR16_CASE)")
    ap.add_argument("--canary", action="append", default=[])
    a = ap.parse_args(argv)
    if not a.list and not a.worker and not a.evidence:
        ap.error("--evidence is required")
    return a


def tools_of(a, repo, work):
    exe = lambda p: (os.path.realpath(p) if p and os.path.isfile(p) and os.access(p, os.X_OK) else None)
    if a.aibox and not exe(a.aibox):
        raise core.InfrastructureError(f"--aibox {a.aibox} is not an executable file")
    if a.aibox_seams and not exe(a.aibox_seams):
        raise core.InfrastructureError(f"--aibox-seams {a.aibox_seams} is not an executable file")
    which = shutil.which
    return core.Tools(repo=repo, work=work, aibox=exe(a.aibox), aibox_seams=exe(a.aibox_seams), uv=a.uv or which("uv"), node=a.node or which("node"),
                      go=a.go or which("go"), openssl=a.openssl or which("openssl"), strace=a.strace or which("strace"), hint=a.selftest_hint,
                      canaries=list(a.canary), jobs=a.jobs)


def worker(a):
    repo = Path(a.repo).resolve()
    C.set_repo(repo)
    load_journeys()
    work = Path(a.work_dir)
    rec = core.run_journey(core.REGISTRY[a.worker], tools_of(a, repo, work))
    Path(a.worker_out).write_text(json.dumps(rec, default=str))
    return 0


def spawn(jid, a, repo, work, canary, out):
    wd = work / jid
    wd.mkdir(parents=True, exist_ok=True)
    os.chmod(wd, 0o755)
    cmd = [sys.executable, "-I", str(HERE / "runner.py"), "--worker", jid, "--worker-out", str(out), "--repo", str(repo), "--work-dir", str(wd), "--canary", canary]
    for f in ("aibox", "aibox_seams", "uv", "node", "go", "openssl", "strace"):
        v = getattr(a, f)
        if v:
            cmd += ["--" + f.replace("_", "-"), v]
    if a.selftest_hint:
        cmd.append("--selftest-hint")
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, text=True)
    try:
        so, se = p.communicate(timeout=a.journey_timeout)
        timed = False
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        so, se = p.communicate()
        timed = True
    dur = round(time.monotonic() - t0, 1)
    base = {"journey": jid, "outcome": "failed", "checksPassed": 0, "checksFailed": 1, "durationSeconds": dur, "skipped": []}
    if timed:
        return {**base, "failures": [{"label": f"the journey did not finish within {a.journey_timeout:g} s", "ok": False}]}
    if Path(out).exists():
        rec = json.loads(Path(out).read_text())
        rec["durationSeconds"] = dur
        return rec
    return {**base, "failures": [{"label": f"the journey process produced no record (exit {p.returncode})", "ok": False, "detail": (se or so)[-500:]}]}


def main(argv):
    a = args_of(argv)
    if a.worker:
        return worker(a)
    repo = Path(a.repo or HERE.parents[2]).resolve()
    C.set_repo(repo)
    contract = load_journeys()
    todo = mine(contract)
    if a.list:
        for jid in sorted(todo):
            print(jid, "implemented" if jid in core.REGISTRY else "NOT IMPLEMENTED", todo[jid]["title"])
        for jid, c in sorted(contract.items()):
            if jid not in todo:
                print(jid, c["kind"], "host (scripts/verify-v1-16-host.py)" if c["kind"] == "host" else "unchanged: other suite (READINGS.md)")
        return 0
    evidence = Path(a.evidence).resolve()
    try:
        (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"run.sh: cannot create the evidence directory: {exc}", file=sys.stderr)
        return 2
    summary = {"suite": "V1-16", "specs": SPEC_ID, "started": now(), "commit": subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
               "partial": bool(a.journey), "journeys": []}
    work, code = None, 1
    try:
        unknown = [j for j in a.journey if j not in todo]
        if unknown:
            raise core.InfrastructureError(f"unknown journey IDs {unknown} (host journeys run with scripts/verify-v1-16-host.py)")
        selected = [j for j in sorted(todo) if not a.journey or j in a.journey]
        if not selected:
            raise core.InfrastructureError("no journey selected")
        notimpl = [j for j in selected if j not in core.REGISTRY]
        if notimpl:
            raise core.InfrastructureError(f"journeys of the contract that the suite does not implement: {notimpl}")
        work = Path(os.path.realpath(tempfile.mkdtemp(prefix="aibox-v116-", dir=a.work_dir or tempfile.gettempdir())))
        os.chmod(work, 0o755)
        canary = "DR-CANARY-" + hashlib.sha256(os.urandom(16)).hexdigest()[:24]
        summary["products"] = {k: {"name": os.path.basename(getattr(a, k)), "sha256": hashlib.sha256(Path(getattr(a, k)).read_bytes()).hexdigest()}
                               for k in ("aibox", "aibox_seams") if getattr(a, k)}
        print(f"running {len(selected)} journeys, {max(1, a.jobs)} at a time", file=sys.stderr)
        results = {}

        def one(jid):
            rec = spawn(jid, a, repo, work, canary, work / f"{jid}.rec.json")
            print(f"{jid} {rec['outcome']} ({rec['durationSeconds']:.1f}s)", file=sys.stderr, flush=True)
            return jid, rec
        with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
            for jid, rec in ex.map(one, selected):
                results[jid] = rec
        recs = []
        for jid in sorted(todo):
            if jid not in results:
                recs.append({"journey": jid, "outcome": "not_run", "reason": "filtered out"})
                continue
            r = results[jid]
            text = json.dumps(r, indent=2, default=str)
            text = text.replace(canary, "<canary>")
            (evidence / "journeys" / f"{jid}.json").write_text(text + "\n")
            recs.append(r)
        summary["journeys"] = [{k: r[k] for k in ("journey", "outcome", "checksPassed", "checksFailed", "durationSeconds", "reason") if k in r} |
                               ({"firstFailures": [f["label"][:160] for f in r.get("failures", [])[:5]]} if r.get("failures") else {}) |
                               ({"skippedChecks": len(r.get("skipped", []))} if r.get("skipped") else {}) for r in recs]
        oc = [r["outcome"] for r in recs]
        summary["counts"] = {"passed": oc.count("passed"), "failed": oc.count("failed"), "not_run": oc.count("not_run"), "total": len(recs)}
        code = 0 if all(r["outcome"] == "passed" for r in recs if r["journey"] in results) and results else 1
    except core.InfrastructureError as exc:
        summary["infrastructureError"] = str(exc)
        print(f"run.sh: infrastructure error: {exc}", file=sys.stderr)
        code = 2
    finally:
        summary["finished"] = now()
        (evidence / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        if work and not a.keep:
            shutil.rmtree(work, ignore_errors=True)
    if code != 2:
        c = summary["counts"]
        print(f"V1-16 offline acceptance: passed {c['passed']}, failed {c['failed']}, not_run {c['not_run']}", file=sys.stderr)
        for j in summary["journeys"]:
            if j["outcome"] == "failed":
                print(f"  FAILED {j['journey']}: {j.get('reason') or ''} {j.get('firstFailures', [''])[0]}", file=sys.stderr)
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
