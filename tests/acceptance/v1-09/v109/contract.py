"""The frozen contract of operator-interface@v3, read from the repository.

Nothing here is a reading of the contract: values come from the spec files so a
change of the freeze is noticed. Interpretations live in READINGS.md.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SPEC = REPO / "docs" / "specs" / "operator-interface" / "v3"
FIX = SPEC / "fixtures"
SCHEMAS = SPEC / "schemas"
LC_SPEC = REPO / "docs" / "specs" / "environment-lifecycle" / "v2"
LC_FIX = LC_SPEC / "fixtures"
SL_SPEC = REPO / "docs" / "specs" / "settings-and-logging" / "v1"
EXAMPLE_MINIMAL = REPO / "examples" / "minimal"


def load(path: Path):
    return json.loads(Path(path).read_text())


INTERFACES = load(SPEC / "interfaces.json")
INDEX = load(FIX / "INDEX.json")
LC_INTERFACES = load(LC_SPEC / "interfaces.json")
LC_INDEX = load(LC_FIX / "INDEX.json")
SL_INTERFACES = load(SL_SPEC / "interfaces.json")
IDS = LC_INDEX["ids"]
C1, C2, C3 = (IDS[k] for k in ("C1", "C2", "C3"))
SWAPPED = IDS["C2"]     # the ID swapped in at discovery: not the C1 the request names (D8; journeys.md does not define it)
FAKE_FINGERPRINT = IDS["endpointFingerprint"]
ZERO_DIGEST = "sha256:" + "0" * 64
CANARY = "ghp_" + "A" * 36
PROTOCOL = INTERFACES["protocol"]
CLAIMED = PROTOCOL["claimed"]
REDACTED = "[redacted]"

_JOURNEY = re.compile(r"^### (J-OI-\d\d): (.+)$", re.M)


def _journey_text() -> str:
    return (SPEC / "journeys.md").read_text()


def journeys() -> list[tuple[str, str]]:
    """(id, title) of every journey of journeys.md, in file order."""
    return [(m.group(1), m.group(2)) for m in _JOURNEY.finditer(_journey_text())]


def _sections() -> dict[str, str]:
    parts = re.split(r"^### (J-OI-\d\d):", _journey_text(), flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def journey_kinds() -> dict[str, str]:
    out = {}
    for jid, body in _sections().items():
        m = re.search(r"\*\*Kind:\*\* (\w+)", body)
        out[jid] = m.group(1) if m else "?"
    return out


def journey_requirements() -> dict[str, list[str]]:
    out = {}
    for jid, body in _sections().items():
        m = re.search(r"\*\*Covers:\*\* ([^\n]+)", body)
        out[jid] = re.findall(r"OI-\d{3}", m.group(1)) if m else []
    return out


def offline_journeys() -> list[str]:
    return [j for j, k in journey_kinds().items() if k == "offline"]


def host_journeys() -> list[str]:
    return [j for j, k in journey_kinds().items() if k == "host"]


def requirement_ids() -> list[str]:
    return re.findall(r"^\| (OI-\d{3}) \|", (SPEC / "requirements.md").read_text(), re.M)


def fixture(rel: str):
    """A JSON fixture by path relative to the fixtures directory."""
    return load(FIX / rel)


def transcript(tid: str) -> dict:
    for p in sorted((FIX / "protocol").glob(f"{tid}-*.json")):
        return load(p)
    raise KeyError(tid)


def transcripts() -> list[dict]:
    return [load(p) for p in sorted((FIX / "protocol").glob("t*.json"))]


def parity_cases() -> list[dict]:
    return load(FIX / "parity" / "cases.json")


def grammar_cases() -> list[dict]:
    return load(FIX / "cli" / "grammar.json")


# R-V115-1: the frozen interfaces list the guides of store.shipped and hand later topics out as store.reserved. A
# phase that ships one of them (V1-15: processkit; later V1-13 latex, V1-16) registers it in
# internal/knowledge/store.source.json. The suite expects the shipped guides plus exactly the guides of the source
# manifest whose id is reserved (any phase); a topic that is neither shipped nor reserved still fails.
def _extra_guides() -> dict:
    shipped = INTERFACES["store"]["shipped"]["guides"]
    reserved = {t for v in INTERFACES["store"]["reserved"].values() for t in v}
    src = load(REPO / "internal" / "knowledge" / "store.source.json")
    return {g["id"]: g["source"] for g in src.get("guides", []) if g["id"] in reserved and g["id"] not in shipped}


EXTRA_GUIDES = _extra_guides()
ALL_GUIDES = {**INTERFACES["store"]["shipped"]["guides"], **EXTRA_GUIDES}


def registry_golden(context: str) -> dict:
    g = load(FIX / "registry" / f"{context}.json")
    res = list(g.get("resources", []))
    if any(r["uri"].startswith("aibox://guides/v1/") for r in res):
        for topic in EXTRA_GUIDES:
            uri = f"aibox://guides/v1/{topic}"
            if not any(r["uri"] == uri for r in res):
                res.append({"uri": uri, "mimeType": "text/markdown"})
    g["resources"] = sorted(res, key=lambda r: r["uri"].encode())
    return g


def result_fixture(name: str) -> dict:
    for p in sorted((FIX / "results").glob(f"{name}-*.json")):
        return load(p)
    raise KeyError(name)


def oi_scenario(sid: str) -> dict:
    return load(FIX / "scenarios" / f"{sid}.json")


def lc_scenario(sid: str) -> dict:
    for p in sorted((LC_FIX / "scenarios").glob(f"{sid}*.json")):
        return load(p)
    raise KeyError(sid)


def schema(name: str) -> dict:
    return load(SCHEMAS / name)


# -- terminal-workspace@v3: the `tw:` scenarios, results and schemas that operator-interface@v3 refers to (J-OI-37) ---
TW_SPEC = REPO / "docs" / "specs" / "terminal-workspace" / "v3"
TW_FIX = TW_SPEC / "fixtures"
OC_SPEC = REPO / "docs" / "specs" / "operation-core" / "v1"


def tw_scenario(name: str) -> dict:
    return load(TW_FIX / "scenarios" / f"{name}.json")


def tw_result(rel: str) -> dict:
    """A result fixture of terminal-workspace@v3 by the path a scenario or case names (`fixtures/results/...`)."""
    return _tw_rebase(load(TW_SPEC / rel))


def _tw_rebase(node):
    """R-V2-FILESBASE (READINGS.md): the paths of results and records are relative to $XDG_CONFIG_HOME with the prefix `file:`
    (terminal-workspace interfaces.json files.base, which ranks above the fixtures); the fixtures show other bases."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "changedFiles" and isinstance(v, list):
                out[k] = [f if f.startswith("file:") else "file:" + f for f in v]
            elif k == "resource" and isinstance(v, str) and v.startswith("file:generated/"):
                out[k] = "file:aibox/" + v[len("file:"):]
            else:
                out[k] = _tw_rebase(v)
        return out
    if isinstance(node, list):
        return [_tw_rebase(x) for x in node]
    return node
