"""Helpers of the guidance journeys: the knowledge server, the catalog, page parsing."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from . import contract as C
from .box import Box
from . import mcpx

import guidance_reference as G  # noqa: E402

CAT = None


def catalog():
    global CAT
    if CAT is None or CAT[0] != C.REPO:
        CAT = (C.REPO, json.loads((C.GUI / "fixtures/catalog.golden.json").read_text()))
    return CAT[1]


def sha(b):
    return "sha256:" + hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()


def split_page(raw: str):
    """(front matter text, body) with the body rule of store.body: the blank lines after the front matter are removed."""
    if raw.startswith("---\n"):
        end = raw.index("\n---\n", 4)
        return raw[4:end], raw[end + 5:].lstrip("\n")
    if raw.startswith("+++\n"):
        end = raw.index("\n+++\n", 4)
        return raw[4:end], raw[end + 5:].lstrip("\n")
    return "", raw


def knowledge(ctx, name="gd"):
    box = Box(ctx.t, name, project="projects/ok")
    ctx.cleanups.append(box.cleanup)
    s = mcpx.start(ctx, box, "knowledge", seams=False)
    return box, s


def guide_pages() -> set:
    """The relative link targets of a guide page that resolve (GD-025: `link_broken` is a relative link that does not resolve): the sibling pages by name and
    every other page of the documentation tree as a path relative to the guides directory."""
    gd = C.REPO / "docs-site/content/docs/guides"
    root = C.REPO / "docs-site/content/docs"
    if not gd.is_dir():
        return set()
    return {os.path.relpath(p, gd) for p in root.rglob("*.md")}


def lint_ctx(guide_id=None, pages=None):
    gram = json.loads((C.GUI / "fixtures/guides/grammar.json").read_text())
    uris = json.loads((C.GUI / "fixtures/guides/uris.json").read_text())
    prof_path = C.REPO / "docs-site/guide-lint.json"
    prof = json.loads(prof_path.read_text()) if prof_path.exists() else json.loads((C.GUI / "fixtures/guides/profile.json").read_text())
    if pages is None:
        pages = guide_pages()
    return {"id": guide_id, "grammar": gram, "uris": set(uris) if isinstance(uris, list) else uris, "pages": pages, "profile": prof}


def read_text(s, uri):
    r = mcpx.read(s, uri)
    c = ((r.get("result") or {}).get("contents") or [None])[0]
    return r, c


def steps_of(body: str):
    m = re.search(r"^## procedure\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    return re.findall(r"^\d+\. ", m.group(1), re.M) if m else []
