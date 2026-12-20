#!/usr/bin/env python3
"""Check the documentation of workspace-preview@v2 (PV-210 to PV-219, J-PV-21).

Usage: check-preview-docs.py [<built-site-dir>]

* every page of interfaces.json docs.pages exists with its title and every section as a heading (and, with a built
  site, in it);
* the tables hold one row per format, per limit row and per Yazi binding;
* the snippets equal the fixtures they come from;
* the statements that docs.statements lists are made.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/workspace-preview/v2"
I = json.loads((SPEC / "interfaces.json").read_text())
C = json.loads((REPO / "internal/preview/data/contract.json").read_text())
site = Path(sys.argv[1]) if len(sys.argv) > 1 else None
problems = []
pages = {}
for page in I["docs"]["pages"]:
    f = REPO / page["path"]
    if not f.exists():
        problems.append(f"missing page {page['path']}")
        continue
    text = f.read_text()
    pages[f.name] = text
    if f'title: "{page["title"]}"' not in text:
        problems.append(f"{page['path']}: title is not {page['title']!r}")
    headings = [re.sub(r"\s*\{#.*\}$", "", h) for h in re.findall(r"^#{2,3} (.+)$", text, flags=re.M)]
    for section in page["sections"]:
        if section not in headings:
            problems.append(f"{page['path']}: no section {section!r}")
    if site is not None and not (site / "docs/workspace" / f.stem / "index.html").exists():
        problems.append(f"{page['path']}: not in the built site")


def rows(text, heading):
    block = text.split(f"## {heading}", 1)[1].split("\n## ", 1)[0]
    return [l for l in block.splitlines() if l.startswith("| ") and not l.startswith("| ---") and not l.startswith("|---")][1:]


if "preview.md" in pages:
    n = len(C["formats"])
    if len(rows(pages["preview.md"], "Formats and previewers")) != n:
        problems.append("preview.md: the formats table does not hold one row per format")
    if len(rows(pages["preview.md"], "Format limits")) != n:
        problems.append("preview.md: the limits table does not hold one row per format")
    for f in C["formats"]:
        for s in f["chain"]:
            if s.get("feature") and s["feature"] not in pages["preview.md"]:
                problems.append(f"preview.md: Feature {s['feature']} is not named")
if "yazi.md" in pages and len(rows(pages["yazi.md"], "Keys")) != len(C["yazi"]["keymap"]):
    problems.append("yazi.md: the keys table does not hold one row per binding")
if "latex-preview.md" in pages:
    compose = (SPEC / "fixtures/recipes/rendered/compose-loopback.yml").read_text().rstrip()
    forward = (SPEC / "fixtures/recipes/rendered/compose-forward-port.yml").read_text().rstrip()
    for snippet in (compose, forward):
        if snippet not in pages["latex-preview.md"]:
            problems.append("latex-preview.md: a recipe snippet differs from its fixture")
if "latex.md" in pages and (SPEC / "fixtures/latex/valid/two-documents.json").read_text().strip() not in pages["latex.md"]:
    problems.append("latex.md: the two-documents snippet differs from its fixture")

flat = {name: " ".join(text.split()).lower() for name, text in pages.items()}
needles = {
    "preview.md": ["untrusted", "no network", "cache", "rar", "office"],
    "vim-clipboard.md": ["osc 52", "nothing reads the clipboard", "headless", "background follows", "no colour scheme", "--theme=ansi"],
    "latex.md": ["project code", "-no-shell-escape", "latexmkrc", "tectonic needs a warm cache", "exit codes are 0"],
    "latex-preview.md": ["no authentication", "loopback only", "public bind", "lifecycle does not review", "host approval", "another port", "stops", "dev container cli forwards no port"],
    "yazi.md": ["only through `aibox refresh`", "wins over them"],
}
for name, words in needles.items():
    for w in words:
        if name in flat and w not in flat[name]:
            problems.append(f"{name}: does not say {w!r}")
if problems:
    print("\n".join(problems), file=sys.stderr)
    sys.exit(1)
print(f"preview documentation: {len(pages)} pages checked")
