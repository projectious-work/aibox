"""The schemas the checker validates against: byte-identical copies of the frozen contract's schemas
(docs/specs/docs-matrix/v1/schemas/), kept next to the code so that a source tree without docs/specs/ (lts/v0) can run it."""
from __future__ import annotations

import functools
import json
from pathlib import Path

from .jsonschema_lite import Validator

DIR = Path(__file__).resolve().parent / "schemas"


@functools.lru_cache(maxsize=None)
def validator(name: str) -> Validator:
    return Validator(json.loads((DIR / f"{name}.schema.json").read_text(encoding="utf-8")))


def schema_errors(name: str, instance) -> list[str]:
    return validator(name).errors(instance)
