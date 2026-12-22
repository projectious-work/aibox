"""Read-only access to the frozen contract docs/specs/credential-transfer/v3/ and, where
it builds on it, docs/specs/settings-and-logging/v1/ and docs/specs/native-starters/v1/.

Every identifier, value, pattern and path the journeys use comes from here, so a
journey never restates the catalog by hand.
"""

from __future__ import annotations

import json
import re
from functools import cached_property
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
REPO = SUITE.parent.parent.parent
SPEC_ID = "credential-transfer@v3"


class Contract:
    def __init__(self, repo: Path = REPO):
        self.repo = repo
        self.spec = repo / "docs" / "specs" / "credential-transfer" / "v3"
        self.sl = repo / "docs" / "specs" / "settings-and-logging" / "v1"
        self.ns = repo / "docs" / "specs" / "native-starters" / "v1"
        self.hs = repo / "docs" / "specs" / "harness-state" / "v1"

    # --- files ------------------------------------------------------------
    @cached_property
    def interfaces(self) -> dict:
        return json.loads((self.spec / "interfaces.json").read_text())

    @cached_property
    def sl_interfaces(self) -> dict:
        return json.loads((self.sl / "interfaces.json").read_text())

    @cached_property
    def ns_interfaces(self) -> dict:
        return json.loads((self.ns / "interfaces.json").read_text())

    def schema(self, name: str) -> dict:
        return json.loads((self.spec / "schemas" / name).read_text())

    @cached_property
    def result_schema(self) -> dict:
        # operator-interface@v6 (same supersession as D17): its result schema is in force for inspect.
        return json.loads((self.repo / "docs" / "specs" / "operator-interface" / "v6" / "schemas"
                           / "inspect-result.schema.json").read_text())

    @cached_property
    def delivery_schema(self) -> dict:
        return self.schema("credential-delivery.schema.json")

    @cached_property
    def sl_result_schema(self) -> dict:
        return json.loads((self.sl / "schemas" / "operation-result.schema.json").read_text())

    def fixture(self, *parts: str) -> Path:
        return self.spec.joinpath("fixtures", *parts)

    def fixture_json(self, *parts: str):
        return json.loads(self.fixture(*parts).read_text())

    # --- catalog ------------------------------------------------------------
    @property
    def modes(self) -> dict:
        return self.interfaces["modes"]

    @property
    def sections(self) -> list[str]:
        return self.interfaces["recipe"]["sections"]

    @property
    def review_card(self) -> list[str]:
        return self.interfaces["recipe"]["reviewCard"]

    @property
    def placeholders(self) -> list[str]:
        return self.interfaces["recipe"]["placeholders"]

    @property
    def credential_examples(self) -> dict:
        return self.interfaces["examples"]["credential"]

    @property
    def scan_locations(self) -> dict:
        return self.interfaces["scanLocations"]

    @property
    def host_isolation(self) -> dict:
        return self.interfaces["hostIsolation"]

    @property
    def never_inherited(self) -> list[str]:
        return [n for n in self.host_isolation["neverInherited"] if n != "any operator credential"]

    @property
    def pinned_cli_version(self) -> str:
        return self.ns_interfaces["devcontainerCli"]["version"]

    @property
    def scan_forms(self) -> list[str]:
        return self.interfaces["canary"]["forms"]

    @property
    def secret_shapes(self) -> list[str]:
        return self.sl_interfaces["redaction"]["secretShapes"]

    @property
    def secret_name_pattern(self) -> str:
        return self.sl_interfaces["redaction"]["secretNamePattern"]

    @property
    def name_pattern(self) -> re.Pattern:
        return re.compile(self.interfaces["inspection"]["classificationNamePattern"])

    @property
    def segment_pattern(self) -> re.Pattern:
        return re.compile(self.interfaces["inspection"]["credentialDelivery"]["segmentPattern"])

    @property
    def max_entries(self) -> int:
        return self.interfaces["inspection"]["maxEntries"]

    @property
    def demo_cli(self) -> str:
        return self.interfaces["examples"]["demo"]["cli"]

    def allowed_locations(self, mode: str) -> list[str]:
        """modes.<mode>.allowedLocations, with the two locations that are never allowed
        (runtime_inspect_labels, evidence) kept out by construction."""
        allowed = list(self.modes[mode].get("allowedLocations", []))
        return [a for a in allowed if a not in ("runtime_inspect_labels", "evidence")]

    # --- journeys and requirements ---------------------------------------------
    @cached_property
    def requirement_ids(self) -> set[str]:
        ids = set()
        for line in (self.spec / "requirements.md").read_text().splitlines():
            m = re.match(r"^\| (CT-\d{3}) \|", line)
            if m:
                ids.add(m.group(1))
        return ids

    def expand_covers(self, text: str) -> list[str]:
        """'CT-001 to CT-003, CT-005' -> IDs. Parenthetical remarks are dropped."""
        text = re.sub(r"\([^)]*\)", "", text)
        ids: list[str] = []
        for part in (p.strip() for p in text.split(",")):
            m = re.fullmatch(r"CT-(\d{3}) to CT-(\d{3})", part)
            if m:
                ids += [f"CT-{n:03d}" for n in range(int(m.group(1)), int(m.group(2)) + 1)
                        if f"CT-{n:03d}" in self.requirement_ids]
            elif re.fullmatch(r"CT-\d{3}", part):
                ids.append(part)
        return ids

    @cached_property
    def journeys(self) -> list[tuple[str, str, list[str]]]:
        """(journey ID, kind, covered requirement IDs) in journeys.md order."""
        out = []
        for line in (self.spec / "journeys.md").read_text().splitlines():
            m = re.match(r"^\| (J-CT-\d{2}) \| ([^|]+) \| ([^|]*) \|", line)
            if m:
                out.append((m.group(1), m.group(2).strip().replace("*", ""),
                            self.expand_covers(m.group(3))))
        return out

    @property
    def offline_journeys(self) -> list[str]:
        return [j for j, kind, _ in self.journeys if kind == "Offline"]

    @property
    def host_journeys(self) -> list[str]:
        return [j for j, kind, _ in self.journeys if kind.startswith("Host")]

    def covers(self, jid: str) -> list[str]:
        for j, _, covers in self.journeys:
            if j == jid:
                return covers
        raise KeyError(jid)


CONTRACT = Contract()
