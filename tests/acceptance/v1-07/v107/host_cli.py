"""Command line of the host harness (scripts/verify-v1-07-host.py).

Exit status: 0 every selected journey passed (or is not applicable by the probe);
1 a journey failed or leftovers remain; 2 usage, safety or infrastructure error.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import shutil
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from .canary import CanarySet, KeyCanary
from .contract import CONTRACT, SPEC_ID
from .evidence import EvidenceLeak, EvidenceWriter, sha256_hex, write_record
from .framework import RunContext, T
from .host_journeys import HOST_JOURNEYS, ORDER, applicable, engine_facts, qualified_target
from .host_run import HostRun, IsolatedRunner, SubprocessRunner, T_QUICK
from .scanner import self_test
from . import zstdio

DISPOSABLE_NOTICE = """\
This harness starts and removes containers, images and volumes on the Docker host
that `docker` reaches. It creates only resources whose name or label carries the run
ID shown below, and removes exactly those by ID. Run it only on a disposable
linux/amd64 Docker host, as an ordinary user, with no data you need in Docker."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="verify-v1-07-host.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--evidence", help="evidence directory (default evidence/v1/V1-07-<commit>)")
    ap.add_argument("--devcontainer", help="the pinned Dev Container CLI launcher (version from native-starters@v1)")
    ap.add_argument("--docker", help="the real docker executable (default: docker on the operator's PATH)")
    ap.add_argument("--path-extra", action="append", default=[], help="directory added to the allowlisted PATH "
                    "(for node, ssh-agent, sops, age); repeatable")
    ap.add_argument("--buildx-plugin", help="explicit docker-buildx plugin path, recorded in the evidence")
    ap.add_argument("--docker-host", help="DOCKER_HOST for a non-default daemon (unix:// only)")
    ap.add_argument("--journey", action="append", default=[], help="run only these journey IDs")
    ap.add_argument("--probe", help="a buildkit-probe.json of an earlier run, to choose J-CT-23 or J-CT-24")
    ap.add_argument("--reviewer", help="who reviews the SOPS card (J-CT-14); only a hash is recorded")
    ap.add_argument("--authorized-keys", action="append", default=[],
                    help="authorized_keys file to test the work key against (default ~/.ssh/authorized_keys)")
    ap.add_argument("--work-dir", help="parent directory of the per-run directory (default: system temp)")
    ap.add_argument("--confirm-disposable", action="store_true", help="confirm that this Docker host is disposable")
    ap.add_argument("--allow-root", action="store_true", help="allow running as root")
    ap.add_argument("--keep", action="store_true", help="keep the run directory")
    ap.add_argument("--list", action="store_true", help="list the journeys and exit")
    ap.add_argument("--plan", action="store_true", help="print what would run, create and remove, and exit")
    ap.add_argument("--selftest", action="store_true", help="run only the scanner self-test of J-CT-03 and exit")
    return ap.parse_args(argv)


def git_head(runner, repo: Path) -> tuple[str | None, bool | None]:
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent"}
    head = runner.run(["git", "-C", str(repo), "rev-parse", "HEAD"], env, None, T_QUICK)
    dirty = runner.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all"], env, None, T_QUICK)
    return (head.out.strip() or None) if head.ok else None, (bool(dirty.out.strip()) if dirty.ok else None)


def scanner_self_test() -> tuple[dict, CanarySet]:
    cs = CanarySet()
    cs.new_string("self-test")
    cs.add(KeyCanary.from_seed(os.urandom(32), "self-test key"))
    return self_test(cs), cs


def make_approver(reviewer: str | None, input_fn=input, interactive: bool | None = None):
    """The human step: show the card and ask. Without a terminal there is no approval."""
    tty = sys.stdin.isatty() if interactive is None else interactive

    def approve(card: str) -> dict:
        if not tty:
            return {"approved": False, "reason": "no interactive terminal; the harness never approves on its own"}
        print("\n--- review card (sops-age) ---\n" + card + "\n--- end of card ---", file=sys.stderr)
        who = reviewer or input_fn("Your identifier (only its hash is recorded): ").strip()
        answer = input_fn("Type 'approve' to approve this card for this disposable run, anything else to refuse: ")
        return {"approved": answer.strip() == "approve" and bool(who), "reviewerSha256": sha256_hex(who),
                "reviewedAt": now()}
    return approve


def safety_checks(args, operator_env: dict[str, str]) -> list[str]:
    """Reasons to refuse to start (empty list: safe to go on)."""
    problems = []
    if not args.confirm_disposable:
        problems.append("pass --confirm-disposable to confirm that this Docker host is disposable")
    if sys.platform != "linux" or platform.machine() not in ("x86_64", "AMD64"):
        problems.append("this harness qualifies linux/amd64 with Docker only")
    if os.geteuid() == 0 and not args.allow_root:
        problems.append("run as an ordinary user, or pass --allow-root")
    for name in ("DOCKER_HOST",):
        v = operator_env.get(name, "")
        if v and not v.startswith("unix://") and not args.docker_host:
            problems.append(f"{name} points to a remote or non-unix daemon; a bind source is resolved on the daemon host "
                            "(remote daemons are untested until V1-22)")
    if args.docker_host and not args.docker_host.startswith("unix://"):
        problems.append("--docker-host must be a unix:// socket")
    if not args.devcontainer:
        problems.append("--devcontainer is required (the pinned Dev Container CLI)")
    return problems


def run_one(jid: str, fn, run: HostRun, ctx: RunContext) -> dict:
    t = T(ctx, jid)
    start = time.monotonic()
    harness_error = False
    try:
        fn(t, run)
    except Exception:  # noqa: BLE001 - a harness defect is reported, not hidden
        harness_error = True
        t.failures.append({"case": t.case_label, "check": "harness exception",
                           "actual": t._safe(traceback.format_exc()[-1500:])})
    rec = {"journey": jid, "covers": CONTRACT.covers(jid), "outcome": "passed" if not t.failures else "failed",
           "checksPassed": t.passed, "checksFailed": len(t.failures), "inputsMissing":
           sum(1 for f in t.failures if f.get("inputMissing")),
           "durationSeconds": round(time.monotonic() - start, 3), "failures": t.failures,
           "evidence": run.evidence.get(jid, {})}
    if t.observations:
        rec["notes"] = t.observations
    if harness_error:
        rec["harnessError"] = True
    return rec


def main(argv: list[str], runner=None, operator_env: dict[str, str] | None = None, input_fn=input) -> int:
    args = parse_args(argv)
    operator_env = dict(os.environ) if operator_env is None else operator_env
    if args.list:
        for jid in ORDER:
            print(f"{jid:9} {', '.join(CONTRACT.covers(jid))}")
        return 0
    report, canaries = scanner_self_test()
    print(f"scanner self-test: {'ok' if report['ok'] else 'FAILED'} (zstd backend: {report['zstdBackend']})", file=sys.stderr)
    if not report["ok"]:
        print("the scanner did not find every planted form; no journey runs (J-CT-03, CT-071)", file=sys.stderr)
        return 2
    if args.selftest:
        return 0
    unknown = [j for j in args.journey if j not in HOST_JOURNEYS]
    if unknown:
        print(f"unknown journey IDs: {unknown}", file=sys.stderr)
        return 2
    selected = [j for j in ORDER if not args.journey or j in args.journey]
    if args.plan:
        print(DISPOSABLE_NOTICE.replace("shown below", "printed at run time"))
        for j in selected:
            print(f"  would run {j}: covers {', '.join(CONTRACT.covers(j))}")
        print("  resources: containers labelled aibox-v107-run=<run id>, images aibox-v107-<run id>-*, the home "
              "volumes of those containers; all removed by exact ID at the end")
        return 0
    problems = safety_checks(args, operator_env)
    if problems:
        for p in problems:
            print(f"refused: {p}", file=sys.stderr)
        return 2
    base_runner = runner or SubprocessRunner()
    docker = args.docker or shutil.which("docker", path=operator_env.get("PATH"))
    if not docker or not os.access(docker, os.X_OK):
        print("refused: no docker executable (use --docker)", file=sys.stderr)
        return 2
    repo = CONTRACT.repo
    commit, dirty = git_head(base_runner, repo)
    evidence = Path(args.evidence) if args.evidence else repo / "evidence" / "v1" / f"V1-07-{(commit or 'unknown')[:8]}"
    writer = EvidenceWriter(canaries)
    isolated = IsolatedRunner(base_runner, {"PATH": "/usr/bin:/bin"})
    run = HostRun(isolated, canaries, writer, docker, [args.devcontainer], base=args.work_dir,
                  path_extra=[str(Path(p).resolve()) for p in args.path_extra], docker_host=args.docker_host, repo=repo,
                  keep=args.keep)
    print(DISPOSABLE_NOTICE, file=sys.stderr)
    print(f"run ID {run.run_id}; run directory {run.root}", file=sys.stderr)
    default_keys = os.path.join(os.path.expanduser("~"), ".ssh", "authorized_keys")
    run.authorized_keys_paths = args.authorized_keys or [default_keys]
    run.approver = make_approver(args.reviewer, input_fn)
    (evidence / "journeys").mkdir(parents=True, exist_ok=True)
    summary: dict = {"spec": SPEC_ID, "commit": commit, "worktreeDirty": dirty, "runId": run.run_id,
                     "started": now(), "scannerSelfTest": {k: report[k] for k in ("ok", "forms", "zstdBackend")},
                     "journeys": []}
    ctx = RunContext(aibox="", work=run.root, canaries=canaries, writer=writer, repo=repo)
    code = 1
    try:
        cli_version = run.dc(["--version"], run.env(), None, T_QUICK, capture=None)
        if not cli_version.ok or cli_version.out.strip() != CONTRACT.pinned_cli_version:
            raise RuntimeError(f"the Dev Container CLI must report {CONTRACT.pinned_cli_version} (native-starters@v1)")
        facts = engine_facts(run)
        summary["target"] = facts
        if args.buildx_plugin:
            summary["buildxPluginPathSha256"] = sha256_hex(args.buildx_plugin)
        if not qualified_target(facts):
            raise RuntimeError("the Docker engine is not linux/amd64; other targets are untested until V1-22")
        probe = None
        if args.probe:
            import json
            probe = json.loads(Path(args.probe).read_text())
        for jid in selected:
            ok, why = applicable(jid, probe)
            if jid in ("J-CT-23", "J-CT-24") and not ok:
                rec = {"journey": jid, "covers": CONTRACT.covers(jid),
                       "outcome": "not_applicable" if probe else "not_run", "reason": why if probe else
                       "no buildkit-probe.json: run J-CT-16 first, or pass --probe"}
            else:
                print(f"{jid} ...", end="", flush=True, file=sys.stderr)
                rec = run_one(jid, HOST_JOURNEYS[jid], run, ctx)
                print(f" {rec['outcome']}", file=sys.stderr)
                if jid == "J-CT-16" and "buildkit-probe" in run.evidence:
                    probe = run.evidence["buildkit-probe"]
                    write_record(writer, evidence / "buildkit-probe.json", probe)
                    if "read-configuration-probe" in run.evidence:
                        write_record(writer, evidence / "read-configuration-probe.json", run.evidence["read-configuration-probe"])
            rec = write_record(writer, evidence / "journeys" / f"{jid}.json", rec)
            summary["journeys"].append({k: rec[k] for k in ("journey", "outcome", "checksPassed", "checksFailed",
                                                           "reason") if k in rec})
        summary["envVarStatus"] = run.evidence.get("J-CT-13", {}).get("envVarStatus")
    except Exception as exc:  # noqa: BLE001
        summary["infrastructureError"] = writer.scrub(f"{type(exc).__name__}: {exc}")
        code = 2
    finally:
        report_c = run.cleanup()
        summary["cleanup"] = report_c
        summary["finished"] = now()
    outcomes = [j["outcome"] for j in summary["journeys"]]
    summary["counts"] = {"passed": outcomes.count("passed"), "failed": outcomes.count("failed"),
                         "not_applicable": outcomes.count("not_applicable"), "not_run": outcomes.count("not_run"),
                         "total": len(outcomes)}
    clean = not any(v for v in (report_c.get("leftovers") or {}).values() if v) and report_c.get("failed", 0) == 0
    summary["cleanupClean"] = bool(clean)
    try:
        writer.write_json(evidence / "summary.json", summary)
    except EvidenceLeak:
        print("evidence refused: summary holds a canary", file=sys.stderr)
        return 1
    if code != 2:
        code = 0 if outcomes and all(o in ("passed", "not_applicable") for o in outcomes) and clean else 1
    print(f"passed {summary['counts']['passed']}, failed {summary['counts']['failed']}, "
          f"not applicable {summary['counts']['not_applicable']}, not run {summary['counts']['not_run']}; "
          f"evidence in {evidence}", file=sys.stderr)
    return code
