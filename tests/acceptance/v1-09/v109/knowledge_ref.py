"""Independent reference of the knowledge store rules of operator-interface@v2 (`store`, OI-050 to OI-068).

It computes what the generator must produce from a store source and sources on disk, and which drift
reason a broken store must report. It is the test's own reading of `store.serialization`, `store.body`
and `store.driftOrder`; the goldens of fixtures/store/golden prove it (unit tests)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from . import contract as C

SECRET_SHAPES = C.SL_INTERFACES["redaction"]["secretShapes"]
GUIDE_SECTIONS = C.INTERFACES["store"]["guideSections"]
RESERVED = {r for v in C.INTERFACES["store"]["reserved"].values() for r in v} | {"index"}
DRIFT_ORDER = ["invalid_id", "reserved_id", "duplicate_id", "missing_source", "unsafe_path", "not_text", "oversize",
               "shortcode", "secret_shape", "missing_section", "invalid_schema", "related_unknown", "not_applicable"]
ID_RE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
LIM = C.INTERFACES["resources"]["limits"]


def sha(b: bytes) -> str:
    return "sha256:" + hashlib.sha256(b).hexdigest()


def body(text: bytes) -> bytes:
    """`store.body`: remove the front matter (--- or +++ delimited) and the blank lines after it; LF ends."""
    t = text.decode("utf-8").replace("\r\n", "\n")
    lines = t.split("\n")
    if lines and lines[0] in ("---", "+++"):
        delim = lines[0]
        for i in range(1, len(lines)):
            if lines[i] == delim:
                lines = lines[i + 1:]
                break
        while lines and lines[0].strip() == "":
            lines = lines[1:]
    return "\n".join(lines).encode("utf-8")


def dumps(doc) -> bytes:
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def template_files(d: Path) -> list[dict]:
    out = []
    for dp, dn, fn in os.walk(d):
        for f in fn:
            p = Path(dp) / f
            rel = p.relative_to(d).as_posix()
            data = p.read_bytes()
            out.append({"path": rel, "bytes": len(data), "sha256": sha(data), "_data": data})
    return sorted(out, key=lambda x: x["path"].encode())


def template_digest(files: list[dict]) -> str:
    arr = [{"path": f["path"], "bytes": f["bytes"], "sha256": f["sha256"]} for f in files]
    return sha(json.dumps(arr, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def generate(root: Path, source: dict, product_version: str) -> dict[str, bytes]:
    """Output files (names as seams.py documents) of a store whose sources are under `root`."""
    out: dict[str, bytes] = {}
    head = {"storeVersion": "v1", "product": {"name": "aibox", "version": product_version}}
    topics = []
    for g in sorted(source.get("guides", []), key=lambda x: x["id"]):
        raw = (root / g["source"]).read_bytes()
        b = body(raw)
        out[f"guide-{g['id']}.md"] = b
        topics.append({"id": g["id"], "title": g["title"], "summary": g["summary"], "uri": f"aibox://guides/v1/{g['id']}",
                       "appliesTo": g["appliesTo"], "sourcePath": g["source"], "sourceDigest": sha(raw), "bytes": len(b),
                       "publicPath": g["publicPath"], "related": g.get("related", [])})
    out["guide-index.json"] = dumps({"schemaVersion": "aibox.guide-index/v1", **head, "topics": topics})
    templates = []
    for t in sorted(source.get("templates", []), key=lambda x: x["id"]):
        files = template_files(root / t["source"])
        for f in files:
            out[f"template-{t['id']}/{f['path']}"] = f["_data"]
        e = {"id": t["id"], "title": t["title"], "summary": t["summary"], "uri": f"aibox://templates/v1/{t['id']}",
             "appliesTo": t["appliesTo"], "sourcePath": t["source"], "sourceDigest": template_digest(files),
             "bytes": sum(f["bytes"] for f in files),
             "files": [{k: f[k] for k in ("path", "bytes", "sha256")} for f in files]}
        if t.get("relatedGuide"):
            e["relatedGuide"] = t["relatedGuide"]
        templates.append(e)
    out["template-index.json"] = dumps({"schemaVersion": "aibox.template-index/v1", **head, "templates": templates})
    for s in sorted(source.get("schemas", []), key=lambda x: x["id"]):
        raw = (root / s["source"]).read_bytes()
        out[f"schema-{s['id']}.json"] = raw
        out[f"schema-{s['id']}.meta.json"] = dumps({"uri": f"aibox://schemas/v1/{s['id']}", "mimeType": "application/schema+json",
                                                  "bytes": len(raw), "sourceDigest": sha(raw),
                                                  "productVersion": product_version, "storeVersion": "v1"})
    # operator-interface@v2 (D28, C-10; interfaces.json store.schemaList): schema-list.json lists the schemas of the store
    out["schema-list.json"] = dumps([{"id": s["id"], "title": s["title"], "summary": s["summary"]}
                                     for s in sorted(source.get("schemas", []), key=lambda x: x["id"])])
    return out


# -- drift ---------------------------------------------------------------------
def _semver(v: str):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$", v)
    return (int(m[1]), int(m[2]), int(m[3]), m[4]) if m else None


def _pre_cmp(a, b) -> int:
    """SemVer precedence of two prerelease strings (None is the highest)."""
    if a == b:
        return 0
    if a is None:
        return 1
    if b is None:
        return -1
    for x, y in zip(a.split("."), b.split(".")):
        if x == y:
            continue
        xn, yn = x.isdigit(), y.isdigit()
        if xn and yn:
            return -1 if int(x) < int(y) else 1
        if xn != yn:
            return -1 if xn else 1
        return -1 if x < y else 1
    return -1 if len(a.split(".")) < len(b.split(".")) else 1


def _cmp(a, b) -> int:
    if a[:3] != b[:3]:
        return -1 if a[:3] < b[:3] else 1
    return _pre_cmp(a[3], b[3])


def applies(range_: str, version: str) -> bool:
    m = re.match(r"^>=(\S+) <(\S+)$", range_)
    v = _semver(version)
    if not m or not v:
        return False
    lo, hi = _semver(m[1]), _semver(m[2])
    return _cmp(v, lo) >= 0 and _cmp(v, hi) < 0


def _has_secret(text: str) -> bool:
    return any(re.search(p, text) for p in SECRET_SHAPES)


def _sections(b: bytes) -> list[str]:
    return re.findall(r"^## (.+)$", b.decode("utf-8", "replace"), re.M)


def first_reason(root: Path, source: dict, product_version: str, committed: Path | None = None) -> str | None:
    """The reason `store.driftOrder` reports for this store, or None when it is sound."""
    seen: set[str] = set()
    guide_ids = {g["id"] for g in source.get("guides", [])}
    items = [("guide", g) for g in source.get("guides", [])] + [("template", t) for t in source.get("templates", [])] + \
            [("schema", s) for s in source.get("schemas", [])]
    for kind, it in items:
        for check in DRIFT_ORDER:
            if _item_fails(check, kind, it, root, seen, guide_ids, product_version):
                return check
        seen.add(f"{kind}:{it['id']}")
    return _whole(root, source, product_version, committed)


def _item_fails(check, kind, it, root, seen, guide_ids, pv) -> bool:
    src = root / it["source"]
    if check == "invalid_id":
        return not ID_RE.match(it["id"]) or len(it["id"]) > 64
    if check == "reserved_id":
        return it["id"] in RESERVED
    if check == "duplicate_id":
        return f"{kind}:{it['id']}" in seen
    if check == "missing_source":
        return not (src.exists() or src.is_symlink())
    if check == "unsafe_path":
        if ".." in Path(it["source"]).parts:
            return True
        if kind == "template":
            return any(p.is_symlink() or ".." in p.relative_to(src).parts for p in src.rglob("*")) if src.is_dir() else True
        return src.is_symlink()
    files = _files(kind, src)
    if check == "not_text":
        return any(b"\x00" in d or _bad_utf8(d) for _p, d in files)
    if check == "oversize":
        lim = LIM["topicBytes"] if kind == "guide" else (LIM["templateFileBytes"] if kind == "template" else LIM["schemaBytes"])
        sizes = [len(body(d)) if kind == "guide" else len(d) for _p, d in files]
        if any(s > lim for s in sizes):
            return True
        if kind == "template" and (sum(sizes) > LIM["templateBytes"] or len(files) > LIM["templateFiles"]):
            return True
        return _escaped_read(kind, it, files) > LIM["readResultBytes"]
    text = "\n".join(d.decode("utf-8", "replace") for _p, d in files)
    if check == "shortcode":
        return "{{<" in text or "{{%" in text
    if check == "secret_shape":
        return _has_secret(text)
    if check == "missing_section":
        return kind == "guide" and _sections(body(files[0][1])) != GUIDE_SECTIONS
    if check == "invalid_schema":
        if kind != "schema":
            return False
        try:
            doc = json.loads(files[0][1])
        except ValueError:
            return True
        return not (isinstance(doc, dict) and "$schema" in doc)
    if check == "related_unknown":
        return kind == "guide" and any(r not in guide_ids for r in it.get("related", []))
    if check == "not_applicable":
        return not applies(it["appliesTo"], pv)
    return False


def _bad_utf8(d: bytes) -> bool:
    try:
        d.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True


def _escaped_read(kind, it, files) -> int:
    """Bytes of the JSON-RPC result of the read that carries the largest text, after JSON string escaping."""
    total = 0
    for _p, d in files:
        t = body(d) if kind == "guide" else d
        total += len(json.dumps(t.decode("utf-8", "replace")))
    return total + 512


def _files(kind, src: Path):
    if not src.exists():
        return []
    if src.is_dir():
        return [(f["path"], f["_data"]) for f in template_files(src)]
    return [(src.name, src.read_bytes())]


def _whole(root, source, pv, committed) -> str | None:
    if committed is None:
        return None
    out = generate(root, source, pv)
    for name in ("guide-index.json", "template-index.json"):
        p = committed / name
        if p.exists():
            doc = json.loads(p.read_text())
            gen = json.loads(out[name])
            for key in ("topics", "templates"):
                for c in doc.get(key, []):
                    g = next((x for x in gen.get(key, []) if x["id"] == c["id"]), None)
                    if g and c.get("sourceDigest") != g["sourceDigest"]:
                        return "sourceDigest"
    for name, data in out.items():
        p = committed / name
        if p.exists() and p.read_bytes() != data:
            return "generated_drift"
    return None


def write_committed(d: Path) -> None:
    """`committed`: the whole generated set of the store as it is before the mutation."""
    for name, data in generate(d, json.loads((d / "source.json").read_text()), "1.0.0-fixture").items():
        t = d / "committed" / name
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_bytes(data)


# -- drift fixtures: the mutations of fixtures/store/drift.json -----------------
SECRET = "ghp_" + "A" * 36


def copy_store(dst: Path, with_committed: bool = False) -> Path:
    src = C.FIX / "store"
    for sub in ("docs-site", "templates", "schemas"):
        shutil.copytree(src / sub, dst / sub, symlinks=True)
    shutil.copyfile(src / "source.json", dst / "source.json")
    if with_committed:
        shutil.copytree(src / "golden", dst / "committed")
    return dst


def _edit_source(d: Path, fn) -> None:
    doc = json.loads((d / "source.json").read_text())
    fn(doc)
    (d / "source.json").write_text(json.dumps(doc, indent=2))


def _append(d: Path, rel: str, text: str) -> None:
    with open(d / rel, "ab") as fh:
        fh.write(text.encode())


ALPHA = "docs-site/content/docs/alpha.md"
README = "templates/src/gamma/README.md"


def mutate(case: str, d: Path) -> dict:
    """Apply the named mutation to a copy of the fixture store; returns {mode, version, expect, committed}."""
    m = {"mode": "generate", "version": "1.0.0-fixture", "committed": False}
    if case in ("d01-digest-mismatch", "d15-stale-index", "c4-digest-and-generated-drift"):
        write_committed(d)
    if case == "d01-digest-mismatch":
        _append(d, ALPHA, "\nchanged\n")
        m.update(mode="verify", committed=True)
    elif case == "d02-missing-source":
        _edit_source(d, lambda s: s["guides"][0].update(source="docs-site/content/docs/none.md"))
    elif case == "d03-orphan-related":
        _edit_source(d, lambda s: s["guides"][0].update(related=["nope"]))
    elif case == "d04-duplicate-id":
        _edit_source(d, lambda s: s["guides"].append(dict(s["guides"][0])))
    elif case == "d05-reserved-id":
        _edit_source(d, lambda s: s["guides"].append({**s["guides"][1], "id": "index", "related": []}))
    elif case == "d06-oversize-topic":
        _append(d, ALPHA, "\n" + "a" * 66000 + "\n")
    elif case == "d07-shortcode":
        _append(d, ALPHA, "\n{{< note >}}\n")
    elif case == "d08-secret-shape":
        _append(d, ALPHA, "\n" + SECRET + "\n")
    elif case == "d09-missing-section":
        p = d / ALPHA
        p.write_text(p.read_text().replace("## undo\n\nNothing to undo.\n\n", ""))
    elif case == "d10-bad-id":
        _edit_source(d, lambda s: s["guides"][0].update(id="Alpha"))
    elif case == "d11-template-oversize":
        (d / README).write_text("a" * 70000)
    elif case == "d11b-read-result-oversize":
        base = d / "templates/src/gamma"
        for i in range(4):
            (base / f"c{i}.txt").write_text("\x01" * 65536)
    elif case == "d12-template-binary":
        (d / README).write_bytes(b"abc\x00def")
    elif case == "d13-template-path":
        os.symlink("README.md", d / "templates/src/gamma/link")
    elif case == "d14-applies-to":
        m["version"] = "3.0.0"
    elif case == "d15-stale-index":
        p = d / "committed" / "guide-index.json"
        p.write_text(p.read_text().replace('"title": "Alpha"', '"title": "Alpho"'))
        m.update(mode="verify", committed=True)
    elif case == "d16-invalid-schema":
        (d / "schemas/sample.json").write_text("not json {")
    elif case == "d16b-schema-without-dollar-schema":
        (d / "schemas/sample.json").write_text('{"title": "x"}')
    elif case == "c1-shortcode-and-secret":
        _append(d, ALPHA, "\n{{< x >}} " + SECRET + "\n")
    elif case == "c2-oversize-and-shortcode":
        _append(d, ALPHA, "\n{{% x %}}" + "a" * 66000 + "\n")
    elif case == "c3-missing-section-and-orphan":
        p = d / ALPHA
        p.write_text(p.read_text().replace("## undo\n\nNothing to undo.\n\n", ""))
        _edit_source(d, lambda s: s["guides"][0].update(related=["nope"]))
    elif case == "c4-digest-and-generated-drift":
        _append(d, ALPHA, "\nchanged\n")
        p = d / "committed" / "guide-index.json"
        p.write_text(p.read_text().replace('"title": "Beta"', '"title": "Betx"'))
        m.update(mode="verify", committed=True)
    else:
        raise KeyError(case)
    return m


COMPOUND = {"c1-shortcode-and-secret": "shortcode", "c2-oversize-and-shortcode": "oversize",
            "c3-missing-section-and-orphan": "missing_section", "c4-digest-and-generated-drift": "sourceDigest",
            "d11b-read-result-oversize": "oversize", "d16b-schema-without-dollar-schema": "invalid_schema"}


def expected_reason(case: str) -> str:
    if case in COMPOUND:
        return COMPOUND[case]
    for c in json.loads((C.FIX / "store" / "drift.json").read_text()):
        if c["id"] == case:
            return c["expectFailure"]
    raise KeyError(case)


def case_ids() -> list[str]:
    return [c["id"] for c in json.loads((C.FIX / "store" / "drift.json").read_text())] + list(COMPOUND)
