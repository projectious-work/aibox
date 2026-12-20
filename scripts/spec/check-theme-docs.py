#!/usr/bin/env python3
"""Check the documentation of workspace-theme@v1 (TH-074, TH-110, TH-111, TH-112, J-TH-17).

Usage: check-theme-docs.py [<built-site-dir>]

* every page of interfaces.json docs.pages exists with a title (and, with a built site, in it);
* the gallery lists each of the 82 variants once with the content of docs.gallery.each, and equals the generated page;
* live-versus-rebuild names every state of liveness.states and every surface of liveness.surfaces;
* every command of docs.examples is on a page exactly as the specification writes it;
* every block of docs.responseExamples is, byte for byte, the fixture that the specification names;
* the prompts page has the eight presets with their font class and the Nerd Font note;
* the pages say that the scope theme is not offered, that a change needs `aibox refresh` and that refresh outside the container is refused.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/workspace-theme/v1"
spec = json.loads((SPEC / "interfaces.json").read_text())
docs = spec["docs"]
site = Path(sys.argv[1]) if len(sys.argv) > 1 else None
problems = []
pages = {}
for relative in docs["pages"]:
    file = REPO / relative
    if not file.exists():
        problems.append(f"missing page {relative}")
        continue
    text = file.read_text()
    pages[file.name] = text
    if not re.search(r'^title: ".+"$', text, flags=re.M):
        problems.append(f"{relative}: no title")
    if site is not None and not (site / "docs/workspace" / file.stem / "index.html").exists():
        problems.append(f"{relative}: not in the built site")
flat = " ".join(" ".join(pages.values()).split())

gallery = pages.get("theme-gallery.md", "")
catalog = json.loads((SPEC / "catalog/themes.json").read_text())["variants"]
if len(catalog) != docs["gallery"]["entries"]:
    problems.append(f"the catalog has {len(catalog)} variants, not {docs['gallery']['entries']}")
for variant in catalog:
    found = len(re.findall(rf"^### `{re.escape(variant['id'])}` ", gallery, flags=re.M))
    if found != 1:
        problems.append(f"gallery: {variant['id']} appears {found} times")
sections = re.split(r"^### ", gallery, flags=re.M)[1:]
for section in sections:
    for needle in ("Family:", "Minimum text ratio:", "emphasis minimum:", "Accessibility exceptions:", "Accessible name:", "Colours:", 'role="img"'):
        if needle not in section:
            problems.append(f"gallery: {section.splitlines()[0]} lacks {needle}")
if len(sections) != 82:
    problems.append(f"gallery: {len(sections)} entries")
generated = subprocess.run([sys.executable, str(REPO / "scripts/spec/build-theme-docs.py"), "--check"], capture_output=True, text=True)
if generated.returncode != 0:
    problems.append("the generated pages differ from the catalog: " + generated.stderr.strip())

live = pages.get("live-versus-rebuild.md", "")
for state in spec["liveness"]["states"]:
    if f"`{state}`" not in live:
        problems.append(f"live-versus-rebuild: state {state} is not named")
for surface in spec["liveness"]["surfaces"]:
    if not re.search(rf"^\| `{surface}` \|", live, flags=re.M):
        problems.append(f"live-versus-rebuild: no row for the surface {surface}")
for command in docs["examples"]:
    if " ".join(command.split()) not in flat:
        problems.append(f"example command not on a page: {command}")
for anchor, fixture in docs["responseExamples"].items():
    page, fragment = anchor.split("#")
    section = re.search(rf"^## .*\{{#{re.escape(fragment)}\}}\s*$(.*?)(?=^## |\Z)", pages.get(page, ""), flags=re.M | re.S)
    if not section:
        problems.append(f"{anchor}: no section with that anchor")
        continue
    root = REPO / "docs/specs/terminal-workspace/v3" if "terminal-workspace" in fixture else SPEC
    expected = (root / fixture.replace("spec/terminal-workspace/v2/", "")).read_text().rstrip("\n")  # standards-v3-paths: keep (frozen text)
    if expected not in re.findall(r"```json\n(.*?)\n```", section.group(1), flags=re.S):
        problems.append(f"{anchor}: no block equal to {fixture}")

prompts = pages.get("prompts.md", "")
for entry in json.loads((SPEC / "fixtures/docs/gallery.json").read_text())["prompts"]:
    if not re.search(rf"^\| `{entry['id']}` \| {entry['lines']} \| `{entry['fontClass']}` \|", prompts, flags=re.M):
        problems.append(f"prompts: no row for {entry['id']}")
if "Nerd Font" not in prompts:
    problems.append("prompts: no Nerd Font note")
for statement in ("the scope `theme` is not offered", "`aibox refresh` outside it is refused", "NO_COLOR", "persistent"):
    if statement not in flat:
        problems.append(f"missing statement: {statement}")

for line in problems:
    print(line, file=sys.stderr)
print(f"theme documentation: {len(pages)} pages, {len(sections)} gallery entries, failed {len(problems)}")
sys.exit(1 if problems else 0)
