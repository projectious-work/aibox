#!/usr/bin/env python3
"""Check the documentation of processkit-integration@v1 (PK-114, PK-131, PK-132, PK-160 to PK-162, PK-166, PK-171, PK-176, J-PK-05).

Usage: check-content-feature-docs.py <built-site-dir>

* every page of interfaces.json docs.pages exists in the source and in the built site, with its title and
  each level-2 section as a heading whose anchor is the identifier with underscores replaced by hyphens;
* every requiredStatements text is present (whitespace-insensitive);
* the guide holds the devcontainer.json snippet of docs.snippet and is the source of the knowledge topic
  `processkit` (store.source.json) whose generated body is the guide without its front matter;
* the v0 table has a row, with its disposition, for each v0Mapping row, and names V1-20;
* the contract rules CF-1 to CF-11 appear in the page of the contract (reserved names, tag or digest, status
  call, detach call) and no page names a processkit installer, pin or lock of aibox.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = json.loads((REPO / "docs/specs/processkit-integration/v1/interfaces.json").read_text())
docs = spec["docs"]
site = Path(sys.argv[1])
problems = []


def words(text):
    return " ".join(text.split())


sources = {}
for name, page in docs["pages"].items():
    if name.startswith("guide: "):
        file = REPO / page["path"]
        built = site / "docs/guides/processkit/index.html"
        key = "processkit.md"
    else:
        file = REPO / docs["dir"] / name
        built = site / "docs/content-features" / (name[:-3] if name != "_index.md" else "") / "index.html"
        key = name
    if not file.exists():
        problems.append(f"missing page {file.relative_to(REPO)}")
        continue
    text = file.read_text()
    sources[key] = text
    if f'title: "{page["title"]}"' not in text:
        problems.append(f"{key}: title is not {page['title']!r}")
    html = built.read_text() if built.exists() else ""
    if not html:
        problems.append(f"{key}: not in the built site ({built.relative_to(site) if built.is_relative_to(site) else built})")
    headings = re.findall(r"^## .*$", text, flags=re.M)
    if len(headings) != len(page["sections"]):
        problems.append(f"{key}: {len(headings)} level-2 headings, want {len(page['sections'])}")
    for section in page["sections"]:
        anchor = section.replace("_", "-")
        if not re.search(rf"<h2 id=\"?{re.escape(anchor)}\"?[ >]", html):
            problems.append(f"{key}: no level-2 heading with the anchor {anchor}")

everything = words(" ".join(sources.values()))
for statement in docs["requiredStatements"]:
    if words(statement) not in everything:
        problems.append(f"missing statement: {statement[:70]}")

guide = sources.get("processkit.md", "")
for reference in docs["snippet"]["json"]["features"]:
    if f'"{reference}": {{}}' not in guide:
        problems.append(f"guide: the snippet lacks {reference}")
if "<processkit-feature-reference>" not in guide:
    problems.append("guide: the snippet does not use the placeholder reference")
for needed in ("devcontainer-lock.json", "sha256", "postCreateCommand", "detach", "--dry-run"):
    if needed not in guide:
        problems.append(f"guide: lacks {needed}")

store = json.loads((REPO / "internal/knowledge/store.source.json").read_text())
topic = next((g for g in store["guides"] if g["id"] == "processkit"), None)
if topic is None or topic["source"] != docs["pages"]["guide: processkit.md"]["path"]:
    problems.append("store.source.json: no guide processkit with the source of the recipe")
else:
    body = re.sub(r"\A---\n.*?\n---\n\n*", "", guide, flags=re.S)
    generated = (REPO / "internal/knowledge/generated/guide-processkit.md").read_text()
    if generated != body:
        problems.append("generated/guide-processkit.md is not the recipe without its front matter")

v0 = sources.get("v0-differences.md", "")
for row in spec["v0Mapping"]:
    cell = row["v0"].replace("|", "\\|")
    line = next((l for l in v0.splitlines() if l.startswith(f"| {cell} |")), None)
    if line is None:
        problems.append(f"v0 table: no row for {row['v0'][:60]}")
    elif f"| {row['disposition']} |" not in line:
        problems.append(f"v0 table: wrong disposition for {row['v0'][:60]}")
if "V1-20" not in v0:
    problems.append("v0-differences: does not name V1-20")

contract = sources.get("write-a-content-feature.md", "")
for needed in ("^[a-z][a-z0-9-]{0,31}$", "`aibox` and `migration` are reserved", "`processkit` is reserved", "convention",
               "--project DIR", "installsAfter", "--dry-run", "mcpServers: []", "never from `install.sh`"):
    if needed not in contract:
        problems.append(f"write-a-content-feature: lacks {needed}")
if "aibox does not resolve" not in everything or "does not fetch, verify or install" not in everything:
    problems.append("the pages do not say that aibox does not resolve or verify the Feature (PK-161)")
for key, text in sources.items():
    for forbidden in (r"aibox-processkit", r"processkit\.lock", r"pin\.json", r"integration\.json", r"process/processkit"):
        if re.search(forbidden, text):
            problems.append(f"{key}: names the removed {forbidden}")

if problems:
    print("\n".join(problems), file=sys.stderr)
    sys.exit(1)
print(f"content Feature docs check: {len(docs['pages'])} pages, {len(docs['requiredStatements'])} statements, {len(spec['v0Mapping'])} v0 rows")
