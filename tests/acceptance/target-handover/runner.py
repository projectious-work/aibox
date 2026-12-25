#!/usr/bin/env python3
"""Black-box acceptance suite of target-handover@v1 (J-TH-01 to J-TH-05).

  run.sh --aibox BIN [--evidence DIR] [--repo ROOT] [--user NAME] [--strace PATH] [--limit SECONDS] [--allow-skips] [--list] [JOURNEY ...]

BIN can come from the environment variable AIBOX_BIN. Exit 0: every check passed. 1: a check failed. 2: wrong usage or an error of the
harness. 3: nothing failed, but a check was skipped; --allow-skips turns this into 0.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from th.box import Box, HarnessError, Recorder  # noqa: E402
from th.contract import Contract  # noqa: E402
from th.journeys import JOURNEYS  # noqa: E402


def run_journey(name: str, binary: Path, contract: Contract, user: str, strace: str | None, limit: float) -> dict:
    started = time.monotonic()
    rec = Recorder(name)
    box = None
    try:
        box = Box(binary, user, strace, limit)
        JOURNEYS[name](box, rec, contract)
        record = rec.record()
    except Exception as exc:  # noqa: BLE001 - a broken harness is reported and never a pass
        record = {**rec.record(), "outcome": "error", "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-3000:]}
    finally:
        if box:
            box.close()
    return {**record, "seconds": round(time.monotonic() - started, 1)}


def exit_code(records: list[dict], allow_skips: bool) -> int:
    outcomes = {r["outcome"] for r in records}
    if not records or "error" in outcomes:
        return 2
    if "failed" in outcomes:
        return 1
    return 3 if "incomplete" in outcomes and not allow_skips else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="run.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--aibox", default=os.environ.get("AIBOX_BIN"))
    parser.add_argument("--repo", type=Path, default=HERE.parents[2])
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--user", default="tester", help="the ordinary user of the product when root starts the suite")
    parser.add_argument("--strace")
    parser.add_argument("--limit", type=float, default=60)
    parser.add_argument("--allow-skips", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--journey", action="append", default=[], dest="named")
    parser.add_argument("journeys", nargs="*", metavar="JOURNEY")
    options = parser.parse_args(argv)
    if options.list:
        print("\n".join(JOURNEYS))
        return 0
    selected = options.named + options.journeys or list(JOURNEYS)
    if unknown := [j for j in selected if j not in JOURNEYS]:
        parser.error(f"unknown journey {', '.join(unknown)}")
    if not options.aibox:
        parser.error("--aibox or AIBOX_BIN is required")
    binary = Path(options.aibox).resolve()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        parser.error(f"{options.aibox} is not an executable file")
    contract = Contract(options.repo.resolve())
    records = []
    for name in JOURNEYS:
        if name not in selected:
            continue
        record = run_journey(name, binary, contract, options.user, options.strace, options.limit)
        records.append(record)
        print(f"{name} {record['outcome']}: {record['passed']} passed, {record['failed']} failed, {record['skipped']} skipped ({record['seconds']} s)", file=sys.stderr)
        for check in record["checks"]:
            if check["status"] != "passed":
                print(f"  {check['status']} [{' '.join(check['requirements'])}] {check['check']}: {(check.get('problems') or [check.get('reason')])[0]}", file=sys.stderr)
        if "error" in record:
            print(f"  {record['error']}", file=sys.stderr)
    code = exit_code(records, options.allow_skips)
    summary = {
        "suite": "target-handover", "specification": "target-handover@v1", "binarySha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "partial": len(records) < len(JOURNEYS), "exit": code, "counts": {k: sum(r[k] for r in records) for k in ("passed", "failed", "skipped")}, "journeys": records,
    }
    text = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    if options.evidence:
        options.evidence.mkdir(parents=True, exist_ok=True)
        (options.evidence / "summary.json").write_text(text)
    else:
        sys.stdout.write(text)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except HarnessError as error:
        print(f"run.sh: {error}", file=sys.stderr)
        sys.exit(2)
