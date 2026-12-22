"""J-MG-30 to J-MG-34: the host journeys. They need a disposable linux/amd64 Docker host and the real v0.35.x release; they are
reported `not_run` here. `check_evidence` verifies the evidence that such a run writes (run-host.sh --evidence DIR)."""

from __future__ import annotations

import json
from pathlib import Path

from . import schema as jschema
from .core import journey

ZERO = "0" * 64
HOST = {
    "J-MG-30": (["MG-085", "MG-142"], "Host: a real v0.35 project, preview and apply"),
    "J-MG-31": (["MG-086", "MG-142"], "Host: a kill during apply and the resume"),
    "J-MG-32": (["MG-100", "MG-142"], "Host: rollback and the pinned v0 starts the project again"),
    "J-MG-33": (["MG-120", "MG-142"], "Host: the manual home copy and a new home"),
    "J-MG-34": (["MG-120", "MG-142"], "Host: the documented workflows"),
}


def _host(jid: str):
    @journey(jid, HOST[jid][0], HOST[jid][1], kind="host")
    def _run(t):  # never called: the runner reports host journeys as not_run
        raise AssertionError("host journey")
    return _run


for _jid in HOST:
    _host(_jid)


def check_evidence(contract, directory: Path) -> list:
    """Problems of an evidence directory (one `J-MG-3x.json` per journey) against the schema and the expected shape: the shape
    comes from fixtures/host/J-MG-3x.expected.json, whose digests are zero and are replaced by a real run."""
    schema = contract.schema("host-evidence")
    problems = []
    for jid in HOST:
        want = contract.json("host/%s.expected.json" % jid)
        f = Path(directory) / ("%s.json" % jid)
        if not f.is_file():
            problems.append("%s: no evidence file %s" % (jid, f))
            continue
        try:
            got = json.loads(f.read_text())
        except ValueError as e:
            problems.append("%s: not JSON (%s)" % (jid, e))
            continue
        problems += ["%s: schema: %s" % (jid, e) for e in jschema.validate(got, schema)[:5]]
        if [(s["id"], s["exit"], s["outcome"]) for s in got.get("steps", [])] != [(s["id"], s["exit"], s["outcome"]) for s in want["steps"]]:
            problems.append("%s: the steps, exit codes or outcomes differ from the expected shape" % jid)
        digests = [got.get("project", {}).get("treeSha256Before"), got.get("project", {}).get("homeSha256Before")] + [s.get("treeSha256After") for s in got.get("steps", [])]
        if any(d in (None, ZERO) for d in digests):
            problems.append("%s: a digest is zero or missing (the shape is not evidence)" % jid)
        for a in got.get("assertions", []):
            if a.get("holds") is not True:
                problems.append("%s: assertion %s does not hold" % (jid, a.get("id")))
        if sorted(a["id"] for a in got.get("assertions", [])) != sorted(a["id"] for a in want["assertions"]):
            problems.append("%s: the assertions differ from the expected shape" % jid)
        if (got.get("redaction") or {}).get("secretsFound") != 0:
            problems.append("%s: secretsFound is not 0" % jid)
        steps = {s["id"]: s for s in got.get("steps", [])}
        if jid == "J-MG-32" and "rollback" in steps and steps["rollback"].get("treeSha256After") != got["project"]["treeSha256Before"]:
            problems.append("J-MG-32: the tree after the rollback differs from the tree before the migration")
        if jid == "J-MG-30" and (got.get("redaction") or {}).get("secretsFound", 1) != 0:
            problems.append("J-MG-30: secrets found")
    return problems
