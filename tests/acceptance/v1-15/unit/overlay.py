"""A repository for the unit tests: the parts of this checkout that the offline journeys read, plus what the
implementation track adds (documentation pages, the guide in the knowledge store, a docs build script and fake
`go` and `hugo`). The pages are generated from the specification so that the correct fake product and the
correct pages pass; every mutation then breaks one rule."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
sys.path.insert(0, str(SUITE))

from pk15 import j_docs  # noqa: E402

COPY = ["cmd", "internal", "features", "examples", "docs/specs", "ledger/v0-parity", "scripts/spec", "docs/product/v1", "roadmap.yaml",
        "docs-site/content/docs/guides"]

BUILD_DOCS = r'''#!/usr/bin/env python3
"""fake scripts/build-docs.sh for the unit tests: renders the headings of the pages with ids."""
import re, sys
from pathlib import Path
root = Path(__file__).resolve().parent.parent
dest = Path(sys.argv[sys.argv.index("--destination") + 1])
for md in (root / "docs-site/content/docs").rglob("*.md"):
    rel = md.relative_to(root / "docs-site/content/docs")
    stem = rel.with_suffix("")
    out = dest / "docs" / (stem.parent if stem.name == "_index" else stem) / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    html = []
    for ln in md.read_text().splitlines():
        m = re.match(r"^## (.*?)(?: \{#([A-Za-z0-9_-]+)\})?\s*$", ln)
        if m:
            html.append('<h2 id=%s>%s</h2>' % (m.group(2) or re.sub(r"[^a-z0-9]+", "-", m.group(1).lower()), m.group(1)))
    out.write_text("\n".join(html))
'''


def hardlink_copy(src: Path, dst: Path) -> None:
    for dirpath, dirs, files in os.walk(src):
        rel = Path(dirpath).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            s = Path(dirpath) / f
            d = dst / rel / f
            if s.is_symlink():
                os.symlink(os.readlink(s), d)
            else:
                try:
                    os.link(s, d)
                except OSError:
                    shutil.copy2(s, d)


def page(title: str, sections: list[tuple[str, str]], intro: str = "") -> str:
    out = [f'---\ntitle: "{title}"\n---\n', f"# {title}\n", intro]
    for sid, body in sections:
        out.append(f"## {sid.replace('_', ' ').title()} {{#{sid.replace('_', '-')}}}\n\n{body}\n")
    return "\n".join(out)


def synth_pages(repo: Path, c_json: dict) -> None:
    docs = c_json["docs"]
    base = repo / j_docs.PAGES_DIR
    base.mkdir(parents=True, exist_ok=True)
    statements = docs["requiredStatements"]
    for key, spec in docs["pages"].items():
        guide = key.startswith("guide:")
        pk = "guide:processkit.md" if guide else key
        sections = []
        for sec in spec["sections"]:
            words = j_docs.SECTION_WORDS.get(f"guide:{sec}" if guide else f"{key}:{sec}", [])
            body = "This section covers " + ", ".join(words) + "." if words else f"The section {sec}."
            if sec == "snippet":
                snippet = json.dumps(docs["snippet"]["json"], indent=2)
                body = "Add the Feature to devcontainer.json:\n\n```json\n" + snippet + "\n```"
            if sec == "mapping_table":
                rows = ["| v0 | disposition | v1 |", "|---|---|---|"]
                for m in c_json["v0Mapping"]:
                    rows.append(f"| {m['v0'].replace('|', chr(92) + '|')} | {m['disposition']} | {m['v1']} |")
                body = "\n".join(rows)
            sections.append((sec, body))
        intro = ""
        if key == "_index.md":
            intro = "\n\n".join(statements) + "\n"
        if key == "v0-differences.md":
            pass
        text = page(spec["title"], sections, intro)
        if key == "v0-differences.md":
            text += "\nConversion of v0 projects is V1-20: a recommendation that installs nothing; the converter does not invent a reference or a digest; a v0 context/ and AGENTS.md stay untouched.\n"
        dest = repo / j_docs.GUIDE_SRC if guide else base / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest.unlink()
        dest.write_text(text)


def store(repo: Path) -> None:
    src = repo / "internal/knowledge/store.source.json"
    doc = json.loads(src.read_text())
    doc["guides"].append({"id": "processkit", "title": "Add processkit (or another content product) as a Dev Container Feature",
                          "summary": "Reference a content Feature.", "appliesTo": ">=1.0.0-0 <2.0.0", "source": j_docs.GUIDE_SRC,
                          "publicPath": "/docs/guides/processkit/", "related": ["start"]})
    src.unlink()
    src.write_text(json.dumps(doc, indent=2))
    gen = repo / "internal/knowledge/generated"
    text = (repo / j_docs.GUIDE_SRC).read_text()
    _fm, body = j_docs.front_matter_split(text)
    p = gen / "guide-processkit.md"
    p.write_text(body.rstrip("\n") + "\n")
    idx = gen / "guide-index.json"
    d = json.loads(idx.read_text())
    d["topics"].append({"id": "processkit", "uri": "aibox://guides/v1/processkit", "sourcePath": j_docs.GUIDE_SRC})
    idx.unlink()
    idx.write_text(json.dumps(d, indent=2))


def build(root: Path) -> Path:
    """A repository under `root` that the correct fake product and the offline journeys accept."""
    repo = root
    src_repo = SUITE.parents[2]
    for rel in COPY:
        s = src_repo / rel
        if s.is_dir():
            hardlink_copy(s, repo / rel)
        elif s.is_file():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, repo / rel)
    # a content-addressed copy of the generated store directory is rewritten below: make files writable copies
    for rel in ("internal/knowledge/generated", "internal/knowledge/store.source.json"):
        s = repo / rel
        for p in ([s] if s.is_file() else list(s.rglob("*"))):
            if p.is_file():
                data = p.read_bytes()
                p.unlink()
                p.write_bytes(data)
    iface = json.loads((repo / "docs/specs/processkit-integration/v1/interfaces.json").read_text())
    synth_pages(repo, iface)
    store(repo)
    sh = repo / "scripts" / "build-docs.sh"
    py = repo / "scripts" / "fake-build-docs.py"
    py.write_text(BUILD_DOCS)
    if sh.exists():
        sh.unlink()
    sh.write_text('#!/bin/sh\nexec "%s" "$(dirname "$0")/fake-build-docs.py" "$@"\n' % sys.executable)
    sh.chmod(0o755)
    bindir = repo.parent / (repo.name + "-tools")
    bindir.mkdir(exist_ok=True)
    for name in ("go", "hugo"):
        f = bindir / name
        f.write_text("#!/bin/sh\ncase \"$1\" in env) echo '{}';; version) echo \"%s version fake\";; esac\nexit 0\n" % name)
        f.chmod(0o755)
    return repo


def tools_dir(repo: Path) -> Path:
    return repo.parent / (repo.name + "-tools")


def mutate(repo: Path, rel: str, fn) -> None:
    """Replace a file of the (hard-linked) repository by fn(old text): the shared inode is never written."""
    p = repo / rel
    text = p.read_text()
    p.unlink()
    p.write_text(fn(text))


def add_file(repo: Path, rel: str, text: str) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)


def clone(repo: Path, dest: Path) -> Path:
    """A cheap copy of the overlay repository (hard links) for one mutation."""
    hardlink_copy(repo, dest)
    tools = tools_dir(repo)
    if tools.is_dir():
        shutil.copytree(tools, tools_dir(dest), symlinks=True)
    return dest
