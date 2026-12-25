"""The contract files. The suite reads the specification and nothing else of the product."""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

import jsonschema


class Contract:
    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.spec = self.repo / "docs/specs/target-handover/v1"
        self.ainfra = self.spec / "fixtures/ainfra"
        self.interfaces = json.loads((self.spec / "interfaces.json").read_text())
        self.cases = tomllib.loads((self.ainfra / "interfaces.toml").read_text())["case"]
        self.errors = self.interfaces["errors"]
        self.unsigned_warning = self.interfaces["warnings"]["unsigned"]
        self.files = [f["name"] for f in self.interfaces["files"]]
        self.result_schema = self._validator(self.spec / "schemas/verify-target-result.schema.json")
        self.input_schemas = {f["name"]: self._validator(self.spec / f["schema"]) for f in self.interfaces["files"]}
        self.policy_schema = self._validator(self.ainfra / "schemas/target-policy.schema.json")
        cli = json.loads((self.repo / "docs/specs/operator-interface/v6/interfaces.json").read_text())["cli"]
        self.other_commands = [c["name"] for c in cli["commands"] if c["name"] != "help"]

    @staticmethod
    def _validator(path: Path):
        schema = json.loads(path.read_text())
        jsonschema.Draft202012Validator.check_schema(schema)
        return jsonschema.Draft202012Validator(schema)

    def code_of(self, producer_code: str) -> str:
        return next(code for code, e in self.errors.items() if e["producerCode"] == producer_code)

    def handover_dir(self, name: str) -> Path:
        return self.ainfra / ("examples/handover" if name == "examples" else f"fixtures/handover/{name}")

    def policy_file(self, name: str) -> Path:
        return self.ainfra / f"fixtures/policies/{name}.yaml"
