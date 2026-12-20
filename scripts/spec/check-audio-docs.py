#!/usr/bin/env python3
"""Check the audio documentation of audio-bridge@v1 (AU-018, AU-083, AU-093, AU-100 to AU-102, J-AU-13).

Usage: check-audio-docs.py <built-site-dir>

* every page of interfaces.json docs.pages exists in the source and in the built site, with each
  section as a level-2 heading whose anchor is the identifier with underscores replaced by hyphens;
* each recipe snippet (a fenced block after <!-- recipe: ID -->) equals the members of that recipe,
  and each cell of targets.cells has its snippets on the target page;
* each cell has a row with its recipe, plan, prerequisites and qualification, unqualified cells name V1-22;
* every fact of docs.privacyFacts is present;
* the troubleshooting page has one row for each diagnosis class and cause and the three extra rows;
* no Claude Code OAuth text, and auth-anonymous and 0.0.0.0/0 only as findings to avoid.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/audio-bridge/v1"
spec = json.loads((SPEC / "interfaces.json").read_text())
docs = spec["docs"]
site = Path(sys.argv[1])
source_dir = REPO / docs["dir"]
problems = []


def words(text):
    return " ".join(text.split())


sources = {}
for name, page in docs["pages"].items():
    file = source_dir / name
    if not file.exists():
        problems.append(f"missing page {file.relative_to(REPO)}")
        continue
    text = file.read_text()
    sources[name] = text
    if f'title: "{page["title"]}"' not in text:
        problems.append(f"{name}: title is not {page['title']!r}")
    built = site / "docs" / "audio" / (name[:-3] if name != "_index.md" else "") / "index.html"
    html = built.read_text() if built.exists() else ""
    if not html:
        problems.append(f"{name}: not in the built site ({built})")
    headings = re.findall(r"^## .*$", text, flags=re.M)
    if len(headings) != len(page["sections"]):
        problems.append(f"{name}: {len(headings)} level-2 headings, want {len(page['sections'])}")
    for section in page["sections"]:
        anchor = section.replace("_", "-")
        if not re.search(rf"^## .*\{{#{re.escape(anchor)}\}}\s*$", text, flags=re.M):
            problems.append(f"{name}: no level-2 heading with the anchor {anchor} in the source")
        if html and not re.search(rf"<h2 id=\"?{re.escape(anchor)}\"?[ >]", html):
            problems.append(f"{name}: no level-2 heading with the anchor {anchor} in the built page")

everything = "\n".join(sources.values())
flat = words(everything)

# AU-018: recipe snippets equal the recipes; every target page carries the recipes of its cells.
pattern = re.compile(r"<!-- recipe: ([a-z-]+) -->\n```json\n(.*?)\n```", re.S)
recipes = {p.stem: json.loads(p.read_text()) for p in (SPEC / "fixtures/recipes").glob("*.json")}
by_page = {}
for name, text in sources.items():
    by_page[name] = set()
    for rid, body in pattern.findall(text):
        by_page[name].add(rid)
        if rid not in recipes:
            problems.append(f"{name}: snippet of the unknown recipe {rid}")
        elif json.loads(body) != recipes[rid]["devcontainer"]:
            problems.append(f"{name}: the snippet of {rid} differs from the recipe")
for cell, row in spec["targets"]["cells"].items():
    wanted = {row["recipe"]} | ({row["socketRecipe"]} if "socketRecipe" in row else set())
    if not wanted <= by_page.get("host-prerequisites.md", set()):
        problems.append(f"host-prerequisites.md: no snippet of {sorted(wanted - by_page['host-prerequisites.md'])} for {cell}")
if set(recipes) - by_page.get("enable-audio.md", set()):
    problems.append("enable-audio.md: not every recipe has a snippet")
if sorted(recipes) != sorted(spec["recipes"]):
    problems.append("recipe fixtures differ from interfaces.json recipes")

# AU-101, AU-083: a row for each cell.
hp = sources.get("host-prerequisites.md", "")
for cell, row in spec["targets"]["cells"].items():
    line = next((l for l in hp.splitlines() if l.startswith(f"| {cell} |")), None)
    if line is None:
        problems.append(f"host-prerequisites.md: no row for {cell}")
        continue
    for needed in [row["recipe"], f"--target {cell}"]:
        if needed not in line:
            problems.append(f"host-prerequisites.md: the row of {cell} lacks {needed}")
    qualified = cell in spec["targets"]["qualifiedCells"]
    if not qualified and "V1-22" not in line:
        problems.append(f"host-prerequisites.md: the unqualified {cell} does not name V1-22")
    if qualified and "| yes" not in line:
        problems.append(f"host-prerequisites.md: {cell} is not marked qualified")

# AU-093, AU-102: the privacy facts.
for fact in docs["privacyFacts"]:
    if words(fact) not in flat:
        problems.append(f"missing privacy fact: {fact[:70]}")
privacy = words(sources.get("privacy.md", ""))
for needed in ["every process in the container, including an AI agent", "not a security boundary", "operating system's microphone permission"]:
    if needed not in privacy:
        problems.append(f"privacy.md lacks {needed!r}")

# AU-102: troubleshooting rows.
trouble = sources.get("troubleshooting.md", "")
rows = {l.split("|")[1].strip() for l in trouble.splitlines() if l.startswith("| ") and l.count("|") >= 4}
for item in spec["diagnostics"]["classes"]:
    if f"`{item}`" not in rows:
        problems.append(f"troubleshooting.md: no row for the class {item}")
for item, _ in spec["diagnostics"]["causes"]:
    if f"`{item}`" not in rows:
        problems.append(f"troubleshooting.md: no row for the cause {item}")
for item in ["`XDG_RUNTIME_DIR` unset", "server restarted", "missing diagnostics helper"]:
    if item not in rows:
        problems.append(f"troubleshooting.md: no row for {item}")
for line in trouble.splitlines():
    if line.startswith("| `") and line.count("|") >= 5 and any(not c.strip() for c in line.split("|")[1:-1]):
        problems.append(f"troubleshooting.md: a row has an empty cell: {line[:60]}")

# AU-101/AU-102 content: sections the journeys read.
enable = sources.get("enable-audio.md", "")
for needed in ["aibox-audio check", "--input-test", "diagnostics_helper_absent", "devcontainer.audio"]:
    if needed not in enable:
        problems.append(f"enable-audio.md lacks {needed}")

# AU-016: forbidden names only as findings to avoid; no OAuth text.
for name, text in sources.items():
    if re.search(r"oauth|callback", text, flags=re.I):
        problems.append(f"{name}: holds OAuth text")
    for line in text.splitlines():
        if ("auth-anonymous" in line or "0.0.0.0/0" in line) and not re.search(r"finding|open|fail|option|refus|never|remove|allow|spelling|wider|any|anonymous", line, flags=re.I):
            problems.append(f"{name}: names a forbidden member outside a finding: {line[:70]}")
    for block in re.findall(r"```.*?```", text, flags=re.S):
        for bad in ["auth-anonymous", "0.0.0.0/0", "PULSE_COOKIE", "--network=host", "/dev/snd", "privileged"]:
            if bad in block:
                problems.append(f"{name}: a code block holds {bad}")

if problems:
    print("\n".join(problems), file=sys.stderr)
    sys.exit(1)
print(f"audio documentation: {len(sources)} pages checked")
