"""Draft 2020-12 validation against the schemas of operator-interface@v2 (and, by `$id`, those of
environment-lifecycle@v2), with the validator of the V1-08 suite: a schema keyword it does not
implement raises UnsupportedKeyword instead of being ignored. `format` is an annotation."""

from __future__ import annotations

from . import contract as C

import v108.schema as S


def _register() -> None:
    # J-OI-37: the local result schema of terminal-workspace@v1 and the operation-core schemas it refers to by $id
    for d in (C.SCHEMAS, C.LC_SPEC / "schemas", C.TW_SPEC / "schemas", C.OC_SPEC / "schemas"):
        for p in sorted(d.glob("*.schema.json")):
            doc = C.load(p)
            S.REGISTRY.by_id.setdefault(doc["$id"], doc)
    # by-name lookups of this suite use the operator-interface files
    for p in sorted(C.SCHEMAS.glob("*.schema.json")):
        S.REGISTRY.by_name["oi:" + p.name.replace(".schema.json", "")] = C.load(p)


_register()
UnsupportedKeyword = S.UnsupportedKeyword


def errors(name: str, instance) -> list[str]:
    """Errors of `instance` against schemas/<name>.schema.json of operator-interface@v2 (empty: valid)."""
    return S.Validator(S.REGISTRY.by_name["oi:" + name]).errors(instance)


def errors_against(schema_doc: dict, instance) -> list[str]:
    return S.Validator(schema_doc).errors(instance)


def tw_errors(name: str, instance) -> list[str]:
    """Errors of `instance` against schemas/<name>.schema.json of terminal-workspace@v1 (J-OI-37)."""
    return S.Validator(C.load(C.TW_SPEC / "schemas" / f"{name}.schema.json")).errors(instance)
