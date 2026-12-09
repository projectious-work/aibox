"""What the merge targets, and the merge cases, are according to the contract.
Nothing here merges: it only reads interfaces.json and fixtures/merge."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .core import Contract

COUNT_KEYS = ["added", "updated", "unchanged", "removed", "skipped", "refused"]


@dataclass
class Target:
    harness: str
    kind: str
    path: str
    format: str


def targets(c: Contract) -> dict[tuple[str, str], Target]:
    d = c.interfaces
    out = {}
    for h, v in d["mcp"]["supported"].items():
        out[(h, "mcp")] = Target(h, "mcp", v["file"], v["format"])
    for h, v in d["hooks"]["supported"].items():
        out[(h, "hooks")] = Target(h, "hooks", v["file"], v["shape"])
    return out


def cases(c: Contract) -> list[dict]:
    return c.json("fixtures/merge/cases.json")


def file_list(x) -> list[str]:
    if x is None:
        return []
    return list(x) if isinstance(x, list) else [x]


def source_doc(c: Contract, case: dict) -> dict:
    return c.json(f"fixtures/merge/{case['source']}")


def expected_file_action(case: dict) -> str:
    if case.get("refused"):
        return "refused"
    if case.get("after") is None and not case.get("deleted"):
        return "unchanged"
    if not file_list(case.get("before")):
        return "created"
    return "updated"


def assemble_result(c: Contract, case: dict) -> dict:
    """The merge result that the golden of a case stands for."""
    tg = targets(c)[(case["harness"], case["kind"])]
    action = expected_file_action(case)
    entries = [dict(r) for r in case["results"]]
    counts = {k: 0 for k in COUNT_KEYS}
    for e in entries:
        counts[e["action"]] += 1
    if action == "refused":
        counts["refused"] += 1
    return {"schemaVersion": "aibox.harness-merge/v1", "dryRun": False, "owners": [source_doc(c, case)["owner"]],
            "files": [{"harness": tg.harness, "kind": tg.kind, "path": tg.path, "format": tg.format, "action": action,
                       "reason": case.get("refused"), "entries": entries}], "counts": counts}


def installed_definition(harness: str, registry: str = "ghcr.io/projectious-work/aibox-features") -> dict:
    """A devcontainer.json that makes `harness` selected: a Feature for a
    container harness; `cursor` (host-only) is named in the launch order."""
    doc = {"build": {"dockerfile": "Dockerfile", "context": "."}, "containerUser": "aibox", "remoteUser": "aibox",
           "mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"], "features": {}}
    if harness == "cursor":
        doc["customizations"] = {"aibox": {"schemaVersion": "1", "harnesses": {"order": ["cursor"]}}}
    else:
        doc["features"][f"{registry}/ai/{harness}:1"] = {}
    return doc


def put_definition(project: Path, doc: dict) -> None:
    p = project / ".devcontainer" / "devcontainer.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=2) + "\n")


def native_rel(c: Contract, case: dict, name: str) -> str:
    """Where a fixture file of a case lives in a project: the target path of the
    harness; for per-file targets the file is `<dir>/<name>`."""
    tg = targets(c)[(case["harness"], case["kind"])]
    if tg.format == "perfile":
        return tg.path.replace("{name}", Path(name).stem)
    return tg.path
