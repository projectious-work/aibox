#!/usr/bin/env python3
"""Check the documentation of workspace-review@v3 (RV-100 to RV-104).

Usage: check-review-docs.py [<built-site-dir>]

* every page of fixtures/docs/required.json exists with a title (and, with a built site, in it);
* the 17 statements of boundary.statements are on network-writes.md verbatim and in order, and the page is current;
* the commands of commandsOnPages are on their pages, every limitation is stated (by a distinctive phrase), the six
  credential recipes are named on github.md, the three tiers and the classification classes are on network-writes.md;
* the pages state the qualification targets (amd64 qualified, arm64 offered, not qualified) and list U1 to U12;
* the tmux keys V, W and B appear with their popup commands, and `gh auth setup-git` is a step of the user.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/workspace-review/v3"
spec = json.loads((SPEC / "interfaces.json").read_text())
required = json.loads((SPEC / "fixtures/docs/required.json").read_text())
site = Path(sys.argv[1]) if len(sys.argv) > 1 else None
problems = []
pages = {}
for relative in required["pages"]:
    file = REPO / relative
    if not file.exists():
        problems.append(f"missing page {relative}")
        continue
    pages[file.name] = file.read_text()
    if not re.search(r'^title: ".+"$', pages[file.name], flags=re.M):
        problems.append(f"{relative}: no title")
    if site is not None:
        parts = Path(relative).parts[2:]  # docs/... below docs-site/content
        built = site / Path(*parts[:-1]) / ("" if file.name == "_index.md" else file.stem) / "index.html"
        if not built.exists():
            problems.append(f"{relative}: not in the built site ({built})")
flat = " ".join(" ".join(pages.values()).split())

writes = pages.get("network-writes.md", "")
position = 0
for statement in spec["boundary"]["statements"]:
    found = writes.find(statement["text"], position)
    if found < 0:
        problems.append(f"network-writes.md: statement {statement['id']} missing or out of order")
    else:
        position = found + len(statement["text"])
for tier in spec["boundary"]["tiers"].values():
    if tier["name"] not in writes:
        problems.append(f"network-writes.md: tier '{tier['name']}' missing")
for name in spec["classification"]["classes"]:
    if f"`{name}`" not in writes:
        problems.append(f"network-writes.md: class {name} missing")
generated = subprocess.run([sys.executable, str(REPO / "scripts/spec/build-review-docs.py"), "--check"], capture_output=True, text=True)
if generated.returncode != 0:
    problems.append("the generated parts differ from the contract: " + generated.stderr.strip())

for page, commands in required["commandsOnPages"].items():
    text = pages.get(page, "")
    for command in commands:
        if command not in text:
            problems.append(f"{page}: command '{command}' missing")

phrases = {
    "screen readers": ["screen reader", "keyboard is the only input"],
    ".lazygit.yml": [".lazygit.yml", "repository_lazygit_config", "trust"],
    "filter drivers": ["filter driver"],
    "classify": ["describes the arguments only"],
    "gh --web": ["gh --web", "aibox-review web"],
    "lazygit background fetch": ["background fetch", "update check"],
    "native lazygit file created later": ["created after the login shell started", "next login shell", "aibox-review lazygit"],
    "native lazygit file deleted later": ["deleted", "exits with status 1", "until the next login shell"],
    "submodules are not inspected": ["--ignore-submodules=dirty", "-dirty"],
    "partial clone": ["partial clone", "objects_missing", "git diff"],
    "credential-weakening settings": ["sets a certificate, proxy, resolver", "an http remote", "your own global configuration stand"],
    "replace refs": ["replace ref", "GIT_NO_REPLACE_OBJECTS"],
}
for key, needles in phrases.items():
    if not all(n.lower() in flat.lower() for n in needles):
        problems.append(f"limitation '{key}' is not stated")
if len(required["limitations"]) != 11:
    problems.append("required.json limitations changed: update this check")
for recipe in required["credentialRecipes"]:
    if f"({recipe}.md)" not in pages.get("github.md", ""):
        problems.append(f"github.md: recipe {recipe} not linked")
for needle in ("fine-grained token", "gh auth setup-git", "read-only"):
    if needle not in pages.get("github.md", ""):
        problems.append(f"github.md: '{needle}' missing")
index = pages.get("_index.md", "")
for premise in spec["premises"]:
    if not re.search(rf"^\| {premise} \| (unverified|verified|observed) \|", index, flags=re.M):
        problems.append(f"_index.md: premise {premise} with status missing")
for needle in ("`linux/amd64`", "qualified", "offered, not qualified", "arm64"):
    if needle not in index:
        problems.append(f"_index.md: qualification text lacks '{needle}'")
for snippet in json.loads((SPEC / "fixtures/keys/suggested.json").read_text())["snippets"]:
    line = f'bind-key {snippet["key"]} {snippet["command"]}'
    if line not in pages.get("local-diff.md", ""):
        problems.append(f"local-diff.md: snippet {snippet['id']} missing")
for collision in json.loads((SPEC / "fixtures/keys/suggested.json").read_text())["collisionsInTools"]:
    if collision["check"][:30] not in pages.get("local-diff.md", "") and collision["id"] not in pages.get("local-diff.md", ""):
        # the pages paraphrase the check; the key lists must appear
        for key in collision.get("tmuxRootKeys", [collision.get("tmuxPrefix", "")]):
            if f"`{key}`" not in pages.get("local-diff.md", ""):
                problems.append(f"local-diff.md: collision key {key} missing")

for problem in problems:
    print(problem, file=sys.stderr)
if problems:
    sys.exit(1)
print("review documentation matches the contract (%d pages)" % len(pages))
