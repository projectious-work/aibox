"""The requirement coverage table: every normative MG requirement of requirements.md maps to a journey of this suite, to a
host-only journey, or to a reason why only a unit test or a repository check can show it."""

from __future__ import annotations

import re

from .core import REGISTRY

# Requirements that no black-box journey proves alone: the reason (and where they are checked instead).
UNIT_ONLY = {
    "MG-004": "architecture rule (one use case per operation, CLI and MCP adapters only): the import-graph check of the repository (`scripts/check-architecture.sh`); J-MG-29-MCP shows equal results over both surfaces once V1-16 has merged",
    "MG-091": "documented limit (what cannot be made safe is written down): a documentation statement; J-MG-25 only shows the observable parts (state file modes, no secret)",
    "MG-140": "catalogue completeness is a property of the spec checker (`scripts/spec/check-v0-migration-fixtures.py`); the journeys show it through the coverage rows of the plan (J-MG-23, J-MG-24)",
    "MG-141": "the test-seam rule: the `mgtest` build tag exists only in the test build; the refusal of every AIBOX_TEST_ variable by the shipped build is shown in J-MG-18, the seam list by every sweep",
    "MG-143": "the fixture-set requirement is checked by the spec checker; the journeys use the fixtures and compare the goldens (J-MG-13, J-MG-21)",
}
PENDING_ONLY = {}


def required_ids(contract) -> list:
    text = contract.text("requirements.md", "spec")
    return sorted(set(re.findall(r"^\| (MG-\d{3}) \|", text, re.M)))


def table(contract):
    ids = required_ids(contract)
    by = {}
    for jid, j in REGISTRY.items():
        for r in j.covers:
            by.setdefault(r, []).append(jid)
    rows, problems = [], []
    for r in ids:
        js = sorted(by.get(r, []))
        offline = [j for j in js if REGISTRY[j].kind == "offline"]
        pend = [j for j in js if REGISTRY[j].kind == "pending"]
        host = [j for j in js if REGISTRY[j].kind == "host"]
        if offline:
            how = "journey " + ", ".join(offline)
            if pend:
                how += "; pending " + ", ".join(pend)
            if host:
                how += "; host " + ", ".join(host)
        elif r in UNIT_ONLY:
            how = "unit/repository check only: " + UNIT_ONLY[r]
            if pend:
                how += "; pending " + ", ".join(pend)
            if host:
                how += "; host " + ", ".join(host)
        elif pend:
            how = "pending (waits for V1-16 merge): " + ", ".join(pend)
        elif host:
            how = "host-only (not run here): " + ", ".join(host)
        else:
            how = "NOT COVERED"
            problems.append("%s has no journey and no reason" % r)
        rows.append((r, how))
    for r in set(by) - set(ids):
        problems.append("a journey covers %s, which is not a requirement of requirements.md" % r)
    for r in UNIT_ONLY:
        if r not in ids:
            problems.append("%s in the unit-only list is not a requirement" % r)
    width = max(len(h) for _, h in rows) if rows else 0
    text = "requirement | covered by\n" + "\n".join("%s | %s" % (r, h) for r, h in rows)
    return text, problems
