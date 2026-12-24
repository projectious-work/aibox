"""(Copied from the V1-20 suite.) A small JSON Schema (2020-12) validator for the docs-matrix schemas.

Only the keywords the contract schemas use are implemented. An assertion
keyword that is not implemented raises UnsupportedKeyword, so a schema change
is never validated silently by ignoring a keyword. `format` is an annotation
except for the handful of formats checked in `FORMATS` (J-DM-01 asks for
format checks).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

ANNOTATIONS = {"$schema", "$id", "title", "description", "$comment", "default", "examples", "$defs"}
ASSERTIONS = {"type", "properties", "additionalProperties", "required", "enum", "const", "pattern",
              "minLength", "maxLength", "items", "maxItems", "minItems", "uniqueItems", "minimum",
              "maximum", "allOf", "anyOf", "oneOf", "if", "then", "else", "not", "$ref",
              "dependentRequired", "propertyNames", "patternProperties", "format"}


class UnsupportedKeyword(Exception):
    pass


def _fmt_date_time(s: str) -> bool:
    try:
        datetime.fromisoformat(s.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


FORMATS = {
    "date-time": _fmt_date_time,
    "uri": lambda s: bool(re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s]*$", s)),
    "uuid": lambda s: bool(re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", s, re.I)),
}


def _is_type(value: Any, name: str) -> bool:
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "integer":
        if isinstance(value, bool):
            return False
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    raise UnsupportedKeyword(f"type {name}")


def equal(a: Any, b: Any) -> bool:
    """JSON equality that never treats True as 1."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


class Validator:
    def __init__(self, root: dict):
        self.root = root

    def errors(self, instance: Any) -> list[str]:
        out: list[str] = []
        self._validate(instance, self.root, "$", out)
        return out

    def _resolve(self, ref: str) -> Any:
        if not ref.startswith("#/"):
            raise UnsupportedKeyword(f"$ref {ref}")
        node: Any = self.root
        for part in ref[2:].split("/"):
            node = node[part.replace("~1", "/").replace("~0", "~")]
        return node

    def _sub(self, inst: Any, schema: Any) -> list[str]:
        out: list[str] = []
        self._validate(inst, schema, "$", out)
        return out

    def _validate(self, inst: Any, schema: Any, path: str, out: list[str]) -> None:
        if schema is True:
            return
        if schema is False:
            out.append(f"{path}: not allowed")
            return
        unknown = set(schema) - ANNOTATIONS - ASSERTIONS
        if unknown:
            raise UnsupportedKeyword(", ".join(sorted(unknown)))
        if "$ref" in schema:
            self._validate(inst, self._resolve(schema["$ref"]), path, out)
        if "type" in schema:
            types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            if not any(_is_type(inst, t) for t in types):
                out.append(f"{path}: type {type(inst).__name__} is not {types}")
                return
        if "const" in schema and not equal(inst, schema["const"]):
            out.append(f"{path}: {inst!r} is not const {schema['const']!r}")
        if "enum" in schema and not any(equal(inst, e) for e in schema["enum"]):
            out.append(f"{path}: {inst!r} not in enum")
        if isinstance(inst, str):
            if "pattern" in schema and not re.search(schema["pattern"], inst):
                out.append(f"{path}: {inst!r} does not match {schema['pattern']}")
            if "minLength" in schema and len(inst) < schema["minLength"]:
                out.append(f"{path}: shorter than {schema['minLength']}")
            if "maxLength" in schema and len(inst) > schema["maxLength"]:
                out.append(f"{path}: longer than {schema['maxLength']}")
            fmt = schema.get("format")
            if fmt in FORMATS and not FORMATS[fmt](inst):
                out.append(f"{path}: {inst!r} is not a {fmt}")
        if _is_type(inst, "number"):
            if "minimum" in schema and inst < schema["minimum"]:
                out.append(f"{path}: {inst} below minimum {schema['minimum']}")
            if "maximum" in schema and inst > schema["maximum"]:
                out.append(f"{path}: {inst} above maximum {schema['maximum']}")
        if isinstance(inst, list):
            if "maxItems" in schema and len(inst) > schema["maxItems"]:
                out.append(f"{path}: more than {schema['maxItems']} items")
            if "minItems" in schema and len(inst) < schema["minItems"]:
                out.append(f"{path}: fewer than {schema['minItems']} items")
            if schema.get("uniqueItems"):
                for i, a in enumerate(inst):
                    if any(equal(a, b) for b in inst[:i]):
                        out.append(f"{path}: duplicate item at {i}")
                        break
            if "items" in schema:
                for i, item in enumerate(inst):
                    self._validate(item, schema["items"], f"{path}[{i}]", out)
        if isinstance(inst, dict):
            props = schema.get("properties", {})
            for name in schema.get("required", []):
                if name not in inst:
                    out.append(f"{path}: missing required {name}")
            for name, sub in props.items():
                if name in inst:
                    self._validate(inst[name], sub, f"{path}.{name}", out)
            patterns = schema.get("patternProperties", {})
            for name, val in inst.items():
                for pat, sub in patterns.items():
                    if re.search(pat, name):
                        self._validate(val, sub, f"{path}.{name}", out)
            if "propertyNames" in schema:
                for name in inst:
                    for e in self._sub(name, schema["propertyNames"]):
                        out.append(f"{path}: property name {name!r}: {e}")
            ap = schema.get("additionalProperties", True)
            if ap is not True:
                for name, val in inst.items():
                    if name in props or any(re.search(p, name) for p in patterns):
                        continue
                    if ap is False:
                        out.append(f"{path}: additional property {name}")
                    else:
                        self._validate(val, ap, f"{path}.{name}", out)
            for name, deps in schema.get("dependentRequired", {}).items():
                if name in inst:
                    out += [f"{path}: {name} requires {d}" for d in deps if d not in inst]
        for sub in schema.get("allOf", []):
            self._validate(inst, sub, path, out)
        if "anyOf" in schema and not any(not self._sub(inst, s) for s in schema["anyOf"]):
            out.append(f"{path}: matches no anyOf branch")
        if "oneOf" in schema:
            n = sum(1 for s in schema["oneOf"] if not self._sub(inst, s))
            if n != 1:
                out.append(f"{path}: matches {n} oneOf branches, not exactly one")
        if "not" in schema and not self._sub(inst, schema["not"]):
            out.append(f"{path}: matches a forbidden schema")
        if "if" in schema:
            if not self._sub(inst, schema["if"]):
                if "then" in schema:
                    self._validate(inst, schema["then"], path, out)
            elif "else" in schema:
                self._validate(inst, schema["else"], path, out)


def validate(instance: Any, schema: dict) -> list[str]:
    return Validator(schema).errors(instance)
