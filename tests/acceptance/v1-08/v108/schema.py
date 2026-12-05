"""A JSON Schema (draft 2020-12) validator for the lifecycle contract schemas.

Implements the keywords those schemas use; any other assertion keyword raises
UnsupportedKeyword so a schema change is never validated by silently ignoring
it. `format` is an annotation. `$ref` resolves local `#/...` pointers and
other schemas of the registry by `$id`.
"""

from __future__ import annotations

import re
from typing import Any

from .contract import SCHEMAS, load

ANNOTATIONS = {"$schema", "$id", "title", "description", "$comment", "format", "default",
               "examples", "$defs", "allowPurgeHome", "purgeHome", "homeVolume"}
ASSERTIONS = {"type", "properties", "additionalProperties", "required", "enum", "const",
              "pattern", "minLength", "maxLength", "items", "maxItems", "minItems", "minimum",
              "maximum", "allOf", "anyOf", "oneOf", "if", "then", "else", "not", "$ref",
              "uniqueItems", "dependentRequired", "propertyNames"}


class UnsupportedKeyword(Exception):
    pass


def _is_type(v: Any, t: str) -> bool:
    if t == "object":
        return isinstance(v, dict)
    if t == "array":
        return isinstance(v, list)
    if t == "string":
        return isinstance(v, str)
    if t == "boolean":
        return isinstance(v, bool)
    if t == "null":
        return v is None
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if t == "integer":
        return not isinstance(v, bool) and (isinstance(v, int) or (isinstance(v, float) and v.is_integer()))
    raise UnsupportedKeyword(f"type {t}")


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_eq(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    return a == b


class Registry:
    def __init__(self) -> None:
        self.by_id: dict[str, dict] = {}
        self.by_name: dict[str, dict] = {}
        for p in sorted(SCHEMAS.glob("*.schema.json")):
            doc = load(p)
            self.by_id[doc["$id"]] = doc
            self.by_name[p.name.replace(".schema.json", "")] = doc


REGISTRY = Registry()


class Validator:
    def __init__(self, root: dict):
        self.root = root

    def errors(self, inst: Any) -> list[str]:
        out: list[str] = []
        self._v(inst, self.root, self.root, "$", out)
        return out

    def _resolve(self, ref: str, doc: dict) -> tuple[dict, dict]:
        base, _, frag = ref.partition("#")
        if base:
            doc = REGISTRY.by_id[base]
        node: Any = doc
        for part in [p for p in frag.split("/") if p]:
            node = node[part.replace("~1", "/").replace("~0", "~")]
        return node, doc

    def _v(self, inst: Any, schema: Any, doc: dict, path: str, out: list[str]) -> None:
        if schema is True:
            return
        if schema is False:
            out.append(f"{path}: not allowed")
            return
        unknown = set(schema) - ANNOTATIONS - ASSERTIONS
        if unknown and any(k not in doc.get("properties", {}) for k in unknown):
            raise UnsupportedKeyword(", ".join(sorted(unknown)))
        if "$ref" in schema:
            node, d2 = self._resolve(schema["$ref"], doc)
            self._v(inst, node, d2, path, out)
        if "type" in schema:
            types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            if not any(_is_type(inst, t) for t in types):
                out.append(f"{path}: expected {types}")
                return
        if "const" in schema and not _eq(inst, schema["const"]):
            out.append(f"{path}: not the constant")
        if "enum" in schema and not any(_eq(inst, e) for e in schema["enum"]):
            out.append(f"{path}: not in enum")
        if isinstance(inst, str):
            if "pattern" in schema and not re.search(schema["pattern"], inst):
                out.append(f"{path}: pattern {schema['pattern']}")
            if "minLength" in schema and len(inst) < schema["minLength"]:
                out.append(f"{path}: shorter than {schema['minLength']}")
            if "maxLength" in schema and len(inst) > schema["maxLength"]:
                out.append(f"{path}: longer than {schema['maxLength']}")
        if isinstance(inst, (int, float)) and not isinstance(inst, bool):
            if "minimum" in schema and inst < schema["minimum"]:
                out.append(f"{path}: below minimum")
            if "maximum" in schema and inst > schema["maximum"]:
                out.append(f"{path}: above maximum")
        if isinstance(inst, list):
            if "minItems" in schema and len(inst) < schema["minItems"]:
                out.append(f"{path}: fewer than {schema['minItems']} items")
            if "maxItems" in schema and len(inst) > schema["maxItems"]:
                out.append(f"{path}: more than {schema['maxItems']} items")
            if schema.get("uniqueItems") and any(_eq(inst[i], inst[j]) for i in range(len(inst))
                                                 for j in range(i + 1, len(inst))):
                out.append(f"{path}: duplicate items")
            if "items" in schema:
                for i, item in enumerate(inst):
                    self._v(item, schema["items"], doc, f"{path}[{i}]", out)
        if isinstance(inst, dict):
            props = schema.get("properties", {})
            for r in schema.get("required", []):
                if r not in inst:
                    out.append(f"{path}: missing {r}")
            for k, v in inst.items():
                if k in props:
                    self._v(v, props[k], doc, f"{path}.{k}", out)
                elif schema.get("additionalProperties") is False:
                    out.append(f"{path}: unexpected member {k}")
                elif isinstance(schema.get("additionalProperties"), dict):
                    self._v(v, schema["additionalProperties"], doc, f"{path}.{k}", out)
            if "propertyNames" in schema:
                for k in inst:
                    self._v(k, schema["propertyNames"], doc, f"{path}.<{k}>", out)
            for k, deps in schema.get("dependentRequired", {}).items():
                if k in inst:
                    out.extend(f"{path}: {k} requires {d}" for d in deps if d not in inst)
        for sub in schema.get("allOf", []):
            self._v(inst, sub, doc, path, out)
        if "anyOf" in schema and not any(not self._sub(inst, s, doc) for s in schema["anyOf"]):
            out.append(f"{path}: matches no anyOf branch")
        if "oneOf" in schema and sum(1 for s in schema["oneOf"] if not self._sub(inst, s, doc)) != 1:
            out.append(f"{path}: not exactly one oneOf branch")
        if "not" in schema and not self._sub(inst, schema["not"], doc):
            out.append(f"{path}: matches a forbidden schema")
        if "if" in schema:
            if not self._sub(inst, schema["if"], doc):
                if "then" in schema:
                    self._v(inst, schema["then"], doc, path, out)
            elif "else" in schema:
                self._v(inst, schema["else"], doc, path, out)

    def _sub(self, inst: Any, schema: Any, doc: dict) -> list[str]:
        out: list[str] = []
        self._v(inst, schema, doc, "$", out)
        return out


def validate(name: str, instance: Any) -> list[str]:
    """Errors of `instance` against schemas/<name>.schema.json (empty: valid)."""
    return Validator(REGISTRY.by_name[name]).errors(instance)
