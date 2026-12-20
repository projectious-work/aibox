#!/usr/bin/env python3
"""Check the documentation of harness-sidebar@v1 (SB-100 to SB-102, SB-121, J-SB-11).

Usage: check-sidebar-docs.py [<built-site-dir>]

* the four pages of interfaces.json docs.pages exist, each names `harness-sidebar@v1` and the Feature version;
* every string of fixtures/docs/required.json is on the page that the file names;
* the pages state what is not delivered, the premises U1 to U8, that v0 had no harness sidebar and that its quota
  polling is not carried over, that a changed setting applies at the next open and the integration level per harness;
* with a built site: every page is built and every relative link of the four pages resolves inside the site.
"""
import json
import posixpath
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/harness-sidebar/v1"
spec = json.loads((SPEC / "interfaces.json").read_text())
required = json.loads((SPEC / "fixtures/docs/required.json").read_text())["pages"]
version = spec["delivery"]["feature"]["featureVersion"]
site = Path(sys.argv[1]) if len(sys.argv) > 1 else None
problems = []

texts = {}
for rel in spec["docs"]["pages"]:
    path = REPO / rel
    name = path.name
    if not path.exists():
        problems.append(f"missing page {rel}")
        continue
    texts[name] = path.read_text()
    for needed in ("harness-sidebar@v1", version):
        if needed not in texts[name]:
            problems.append(f"{name}: does not name {needed}")
for name, strings in required.items():
    for s in strings:
        if s not in texts.get(name, ""):
            problems.append(f"{name}: missing required string {s!r}")

everything = " ".join(" ".join(t.split()) for t in texts.values())
for statement in [
    "v0 had no harness sidebar", "quota polling", "applies at the next", "reserved by operator-interface@v4", "no session usage figure",
    "no status segment", "no configuration of thresholds", "no theme colours", "not read",
]:
    if statement not in everything:
        problems.append(f"missing statement: {statement}")
for u in ("U1", "U2", "U3", "U4", "U5", "U6", "U7", "U8"):
    if not re.search(rf"\| {u} .*\| (verified by code|verified by observation|partly verified|unverified) \|", texts.get("sources.md", "")):
        problems.append(f"sources.md: premise {u} has no status row")
for harness, h in spec["harnesses"].items():
    if h["kind"] == "container" and harness in ("claude", "codex", "gemini") and f"| {harness} | `{h['integration']}`" not in texts.get("sources.md", ""):
        problems.append(f"sources.md: no row with the integration level of {harness}")
    if h["kind"] == "container" and h["integration"] == "manual" and harness not in texts.get("sources.md", ""):
        problems.append(f"sources.md: {harness} is not named")

if site is not None:
    base = site / "docs/workspace/sidebar"
    for name in texts:
        built = base / ("" if name == "_index.md" else name[:-3]) / "index.html"
        if not built.exists():
            problems.append(f"{name}: not in the built site")
            continue
        html = built.read_text()
        here = "/" + str(built.parent.relative_to(site)).strip(".") + "/"
        for href in re.findall(r'href="([^"]+)"', html):
            if re.match(r"^(https?:|mailto:|#|//)", href) or href.startswith("data:"):
                continue
            target = href.split("#")[0]
            if not target:
                continue
            resolved = posixpath.normpath(posixpath.join(here, target)) if not target.startswith("/") else target
            candidates = [site / resolved.lstrip("/")]
            parts = resolved.lstrip("/").split("/", 1)
            if len(parts) == 2:  # a base URL path prefix
                candidates.append(site / parts[1])
            if not any(c.exists() or (c / "index.html").exists() for c in candidates):
                problems.append(f"{name}: broken link {href}")

if problems:
    print("\n".join(problems), file=sys.stderr)
    sys.exit(1)
print(f"harness-sidebar documentation: {len(texts)} pages ok")
