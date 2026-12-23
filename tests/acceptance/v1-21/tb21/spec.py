"""Read the frozen contracts. No expected result is taken from product code."""

import json
import os
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SPECS = REPO / "docs" / "specs"
TB = SPECS / "trust-boundary" / "v1"
# the one place that names the lifecycle specification. AIBOX_V121_LC_DIR runs the suite against a draft directory.
LC_VERSION = "v4"
LC = Path(os.environ.get("AIBOX_V121_LC_DIR") or SPECS / "environment-lifecycle" / LC_VERSION)
CT = SPECS / "credential-transfer" / "v3"
OI = SPECS / "operator-interface" / "v6"
FIX = LC / "fixtures"
IMAGE = "registry.example/base@sha256:" + "0" * 64


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=None)
def interfaces():
    return load(LC / "interfaces.json")


def error_entry(code):
    """(outcomes, exit) of an error code (errors.codes of environment-lifecycle@v4)."""
    e = interfaces()["errors"]["codes"][code]
    return e["outcomes"], e["exit"]


def attack_cases():
    """Every attack case of both specifications, by ID; the sources overlap in no ID."""
    out = {}
    for spec, path in (("tb", TB / "fixtures" / "attacks.json"), ("lc", FIX / "attacks.json")):
        for c in load(path)["cases"]:
            if c["id"] in out:
                raise ValueError("duplicate case " + c["id"])
            out[c["id"]] = dict(c, spec=spec)
    return out


@lru_cache(maxsize=None)
def engine_states():
    return load(FIX / "engine-states.json")["states"]
