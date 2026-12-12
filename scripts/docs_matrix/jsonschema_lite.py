"""A small JSON Schema (Draft 2020-12) validator for the schemas of docs-matrix@v1.

Only the keywords those schemas use are implemented: type, const, enum, pattern, minLength, minimum,
required, properties, additionalProperties, propertyNames, items, minItems, maxItems, uniqueItems,
$ref (local '#/...' pointers), oneOf, allOf, not and if/then/else. A schema that uses any other
validating keyword is refused (UnsupportedKeyword), so that the validator never silently accepts what
it does not understand. The checker has no third-party dependency, so it runs in the gate image as is.
"""
from __future__ import annotations

import json
import re

ANNOTATIONS = {"$schema", "$id", "$defs", "title", "description", "$comment", "default", "examples"}
KEYWORDS = {
    "type", "const", "enum", "pattern", "minLength", "minimum", "required", "properties", "additionalProperties",
    "propertyNames", "items", "minItems", "maxItems", "uniqueItems", "$ref", "oneOf", "allOf", "not", "if", "then", "else",
}


class UnsupportedKeyword(Exception):
    pass


def _same(a, b) -> bool:
    """JSON equality: true is not 1 and 1 is not 1.0 only by type family."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def _is_type(v, t: str) -> bool:
    if t == "null":
        return v is None
    if t == "boolean":
        return isinstance(v, bool)
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if t == "string":
        return isinstance(v, str)
    if t == "array":
        return isinstance(v, list)
    if t == "object":
        return isinstance(v, dict)
    raise UnsupportedKeyword(f"type {t}")


class Validator:
    def __init__(self, schema: dict):
        self.root = schema

    def errors(self, instance) -> list[str]:
        out: list[str] = []
        self._check(instance, self.root, "$", out)
        return out

    def valid(self, instance) -> bool:
        return not self.errors(instance)

    def _resolve(self, ref: str):
        if not ref.startswith("#"):
            raise UnsupportedKeyword(f"$ref {ref}")
        node = self.root
        for part in [p for p in ref[1:].split("/") if p]:
            node = node[part.replace("~1", "/").replace("~0", "~")]
        return node

    def _check(self, v, s, path: str, out: list[str]) -> None:
        if s is True:
            return
        if s is False:
            out.append(f"{path}: not allowed")
            return
        for k in s:
            if k not in KEYWORDS and k not in ANNOTATIONS:
                raise UnsupportedKeyword(k)
        if "$ref" in s:
            self._check(v, self._resolve(s["$ref"]), path, out)
        if "type" in s:
            ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
            if not any(_is_type(v, t) for t in ts):
                out.append(f"{path}: type")
                return
        if "const" in s and not _same(v, s["const"]):
            out.append(f"{path}: const")
        if "enum" in s and not any(_same(v, e) for e in s["enum"]):
            out.append(f"{path}: enum")
        if isinstance(v, str):
            if "pattern" in s and not re.search(s["pattern"], v):
                out.append(f"{path}: pattern")
            if "minLength" in s and len(v) < s["minLength"]:
                out.append(f"{path}: minLength")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in s and v < s["minimum"]:
                out.append(f"{path}: minimum")
        if isinstance(v, list):
            if "minItems" in s and len(v) < s["minItems"]:
                out.append(f"{path}: minItems")
            if "maxItems" in s and len(v) > s["maxItems"]:
                out.append(f"{path}: maxItems")
            if s.get("uniqueItems") and any(_same(a, b) for i, a in enumerate(v) for b in v[i + 1:]):
                out.append(f"{path}: uniqueItems")
            if "items" in s:
                for i, x in enumerate(v):
                    self._check(x, s["items"], f"{path}[{i}]", out)
        if isinstance(v, dict):
            for r in s.get("required", []):
                if r not in v:
                    out.append(f"{path}: required {r}")
            props = s.get("properties", {})
            for k, x in v.items():
                if k in props:
                    self._check(x, props[k], f"{path}.{k}", out)
                elif "additionalProperties" in s:
                    self._check(x, s["additionalProperties"], f"{path}.{k}", out)
                if "propertyNames" in s:
                    self._check(k, s["propertyNames"], f"{path}.<{k}>", out)
        if "oneOf" in s and sum(1 for sub in s["oneOf"] if not self.__sub(v, sub)) != 1:
            out.append(f"{path}: oneOf")
        for sub in s.get("allOf", []):
            self._check(v, sub, path, out)
        if "not" in s and not self.__sub(v, s["not"]):
            out.append(f"{path}: not")
        if "if" in s:
            if not self.__sub(v, s["if"]):
                if "then" in s:
                    self._check(v, s["then"], path, out)
            elif "else" in s:
                self._check(v, s["else"], path, out)

    def __sub(self, v, s) -> list[str]:
        out: list[str] = []
        self._check(v, s, "$", out)
        return out


def load_schema(path) -> Validator:
    with open(path, encoding="utf-8") as fh:
        return Validator(json.load(fh))
