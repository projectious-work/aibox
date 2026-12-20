"""The frozen contract of doctor@v1, guidance@v1 and operator-interface@v4, read from the repository.

Nothing here is a reading: values come from the spec files, so a change of the freeze is noticed.
Readings live in READINGS.md."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

REPO = Path(os.environ.get("AIBOX_V116_REPO") or Path(__file__).resolve().parents[4])
SPECS = {"doctor": REPO / "docs/specs/doctor/v1", "guidance": REPO / "docs/specs/guidance/v1", "oi": REPO / "docs/specs/operator-interface/v4"}
DOC, GUI, OI = SPECS["doctor"], SPECS["guidance"], SPECS["oi"]
LC = REPO / "docs/specs/environment-lifecycle/v2"
OC = REPO / "docs/specs/operation-core/v1"


def set_repo(repo: Path) -> None:
    global REPO, DOC, GUI, OI, LC, OC
    REPO = Path(repo)
    DOC, GUI, OI = REPO / "docs/specs/doctor/v1", REPO / "docs/specs/guidance/v1", REPO / "docs/specs/operator-interface/v4"
    LC, OC = REPO / "docs/specs/environment-lifecycle/v2", REPO / "docs/specs/operation-core/v1"
    SPECS.update(doctor=DOC, guidance=GUI, oi=OI)


def frozen_path(rel: str) -> Path:
    """A path that a frozen contract names with the layout of its freeze (the old prefix spec/ before the slug) in the current checkout (the prefix docs/specs/)."""
    return REPO / ("docs/" + rel.replace("spec/", "specs/", 1) if rel.startswith("spec/") else rel)


def load(p) -> object:
    return json.loads(Path(p).read_text())


def text(p) -> str:
    return Path(p).read_text()


def interfaces(which: str) -> dict:
    return load(SPECS[which] / "interfaces.json")


def journeys(which: str, prefix: str) -> list[dict]:
    """[{id, title, kind, covers}] of journeys.md, in file order."""
    out = []
    for m in re.finditer(rf"^### ({prefix}-\d\d): (.+?)\n(.*?)(?=^### |\Z)", text(SPECS[which] / "journeys.md"), re.M | re.S):
        kind = re.search(r"\*\*Kind:\*\* ([a-z-]+)", m.group(3))
        covers = re.search(r"\*\*Covers:\*\* ([^\n]+)", m.group(3))
        out.append({"id": m.group(1), "title": m.group(2), "kind": kind.group(1) if kind else "?",
                    "covers": sorted(set(re.findall(r"[A-Z]{2}-\d{3}", covers.group(1)))) if covers else []})
    return out


def case_ids() -> list[str]:
    return sorted(p.stem for p in (DOC / "fixtures/cases").glob("c*.json"))


def case(cid: str) -> dict:
    return load(DOC / "fixtures/cases" / f"{cid}.json")


def golden(cid: str) -> dict:
    return load(DOC / "fixtures/results" / f"{cid}.golden.json")


def requirements(which: str, prefix: str) -> dict[str, list[str]]:
    """requirement id -> journeys named in its Verified by column."""
    out = {}
    for line in text(SPECS[which] / "requirements.md").splitlines():
        m = re.match(rf"\| ({prefix}-\d{{3}}) \|", line)
        if m:
            out[m.group(1)] = re.findall(r"J-[A-Z]{2}-\d\d", line.rsplit("|", 2)[-2])
    return out
