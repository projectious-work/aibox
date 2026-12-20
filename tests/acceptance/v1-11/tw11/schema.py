"""A small JSON Schema (2020-12) validator for the contract schemas of V1-11.

Adapted from the V1-10 validator (tests/acceptance/v1-10/hs10/schema.py), extended with the keywords the
terminal-workspace@v3 schemas and the schemas they reference use (oneOf, propertyNames, minProperties,
maxProperties) and with $ref to other files by $id (the repository URL prefix maps to the checkout).
An assertion keyword that is not implemented raises UnsupportedKeyword: a schema is never validated by
silently ignoring a keyword. `format` is an annotation.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ID_PREFIX = "https://github.com/projectious-work/aibox/blob/main/"
ANNOTATIONS = {"$schema", "$id", "title", "description", "$comment", "format", "default", "examples", "$defs"}
ASSERTIONS = {"type", "properties", "additionalProperties", "required", "enum", "const", "pattern", "minLength",
              "maxLength", "items", "maxItems", "minItems", "uniqueItems", "minimum", "maximum", "allOf", "anyOf",
              "oneOf", "if", "then", "else", "not", "$ref", "dependentRequired", "propertyNames", "minProperties",
              "maxProperties"}


class UnsupportedKeyword(Exception):
    pass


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
    def __init__(self, root: dict, repo: Path | None = None):
        self.root = root
        self.repo = Path(repo) if repo else None
        self._docs: dict[str, dict] = {}

    def errors(self, instance: Any) -> list[str]:
        out: list[str] = []
        self._validate(instance, self.root, self.root, "$", out)
        return out

    def _load(self, url: str) -> dict:
        if url not in self._docs:
            if not url.startswith(ID_PREFIX) or self.repo is None:
                raise UnsupportedKeyword(f"$ref {url}")
            rel = url[len(ID_PREFIX):]
            if rel.startswith("spec/"):   # the $id of a frozen schema names the location before MIG-002
                rel = "docs/specs/" + rel[len("spec/"):]
            p = self.repo / rel
            if not p.is_file():
                raise UnsupportedKeyword(f"$ref {url}: {p} does not exist")
            self._docs[url] = json.loads(p.read_text(encoding="utf-8"))
        return self._docs[url]

    def _resolve(self, ref: str, base: dict) -> tuple[Any, dict]:
        doc = base
        if not ref.startswith("#"):
            url, _, frag = ref.partition("#")
            doc = self._load(url)
            ref = "#" + frag
        node: Any = doc
        if ref not in ("#", "#/"):
            for part in ref[2:].split("/"):
                node = node[part.replace("~1", "/").replace("~0", "~")]
        return node, doc

    def _validate(self, inst: Any, schema: Any, base: dict, path: str, out: list[str]) -> None:
        if schema is True:
            return
        if schema is False:
            out.append(f"{path}: not allowed")
            return
        unknown = set(schema) - ANNOTATIONS - ASSERTIONS
        if unknown:
            raise UnsupportedKeyword(", ".join(sorted(unknown)))
        if "$ref" in schema:
            node, doc = self._resolve(schema["$ref"], base)
            self._validate(inst, node, doc, path, out)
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
                    self._validate(item, schema["items"], base, f"{path}[{i}]", out)
        if isinstance(inst, dict):
            props = schema.get("properties", {})
            if "minProperties" in schema and len(inst) < schema["minProperties"]:
                out.append(f"{path}: fewer than {schema['minProperties']} members")
            if "maxProperties" in schema and len(inst) > schema["maxProperties"]:
                out.append(f"{path}: more than {schema['maxProperties']} members")
            for name in schema.get("required", []):
                if name not in inst:
                    out.append(f"{path}: missing required {name!r}")
            for name, needed in schema.get("dependentRequired", {}).items():
                if name in inst:
                    for other in needed:
                        if other not in inst:
                            out.append(f"{path}: {name!r} requires {other!r}")
            if "propertyNames" in schema:
                for name in inst:
                    self._validate(name, schema["propertyNames"], base, f"{path}.{name}(name)", out)
            for name, value in inst.items():
                if name in props:
                    self._validate(value, props[name], base, f"{path}.{name}", out)
                elif "additionalProperties" in schema:
                    self._validate(value, schema["additionalProperties"], base, f"{path}.{name}", out)
        for sub in schema.get("allOf", []):
            self._validate(inst, sub, base, path, out)
        if "anyOf" in schema:
            if not any(self._probe(inst, sub, base, path) == [] for sub in schema["anyOf"]):
                out.append(f"{path}: matches no anyOf branch")
        if "oneOf" in schema:
            n = sum(1 for sub in schema["oneOf"] if self._probe(inst, sub, base, path) == [])
            if n != 1:
                out.append(f"{path}: matches {n} oneOf branches, not exactly one")
        if "if" in schema:
            branch = schema.get("then") if self._probe(inst, schema["if"], base, path) == [] else schema.get("else")
            if branch is not None:
                self._validate(inst, branch, base, path, out)
        if "not" in schema and self._probe(inst, schema["not"], base, path) == []:
            out.append(f"{path}: matches a 'not' schema")

    def _probe(self, inst, sub, base, path) -> list[str]:
        probe: list[str] = []
        self._validate(inst, sub, base, path, probe)
        return probe


def validate(instance: Any, schema: dict, repo: Path | None = None) -> list[str]:
    """Return a list of validation errors; empty when the instance is valid."""
    return Validator(schema, repo).errors(instance)
