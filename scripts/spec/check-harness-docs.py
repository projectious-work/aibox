#!/usr/bin/env python3
"""Check the harness documentation of harness-state@v2 (HS-106, HS-110, HS-112, HS-113, J-HS-08, J-HS-09 d).

Usage: check-harness-docs.py <built-site-dir>

* every page of interfaces.json docs.pages exists in the source and in the built
  site, with each level-2 section as a heading whose anchor is the identifier
  with underscores replaced by hyphens;
* every requiredStatements text is present;
* the catalog lists, for each harness, the Feature id, the pin and the state
  directories, and the login page the native delete command form of each;
* the Cursor statements, the self-update information and the untested
  targets are present;
* no script, Feature, example or doc of this version holds rm -rf, volume rm,
  chown, docker.sock or --privileged outside a code fence marked native-cleanup.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = json.loads((REPO / "docs/specs/harness-state/v2/interfaces.json").read_text())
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
    built = site / "docs" / "harnesses" / (name[:-3] if name != "_index.md" else "") / "index.html"
    html = built.read_text() if built.exists() else ""
    if not html:
        problems.append(f"{name}: not in the built site ({built})")
    headings = re.findall(r"^## .*$", text, flags=re.M)
    if len(headings) != len(page["sections"]):
        problems.append(f"{name}: {len(headings)} level-2 headings, want {len(page['sections'])}")
    for section in page["sections"]:
        anchor = section.replace("_", "-")
        if not re.search(rf"<h2 id=\"?{re.escape(anchor)}\"?[ >]", html):
            problems.append(f"{name}: no level-2 heading with the anchor {anchor}")

everything = words(" ".join(sources.values()))
# harness-state@v2 is frozen and names one host. The owner added macOS on Apple silicon as the second platform of
# v1.0 (2026-12-23); the corrected sentence is required in its place. The next version of harness-state takes it over.
corrected = {
    "Supported hosts: linux/amd64 with Docker; other targets are untested until V1-22.":
        "Supported hosts: Linux amd64 and macOS on Apple silicon; the harnesses are qualified on `linux/amd64` with Docker only, and other targets are untested until V1-22.",
}
assert set(corrected) <= set(docs["requiredStatements"]), "a corrected statement that the contract no longer holds"
for statement in [corrected.get(s, s) for s in docs["requiredStatements"]]:
    if words(statement) not in everything:
        problems.append(f"missing statement: {statement[:70]}")

catalog = sources.get("_index.md", "")
login = sources.get("login-and-state.md", "")
for identity in spec["harnesses"]["identities"]:
    row = next((line for line in catalog.splitlines() if line.startswith(f"| `{identity['id']}` |")), None)
    if row is None:
        problems.append(f"catalog: no row for {identity['id']}")
        continue
    if identity["kind"] == "host_only":
        if "host only" not in row:
            problems.append("catalog: cursor row does not say host only")
        continue
    for needed in [identity["feature"], identity["pinnedVersion"]] + [f"~/{d}" for d in identity["stateDirs"]]:
        if needed not in row:
            problems.append(f"catalog: row of {identity['id']} lacks {needed}")
    if not re.search(rf"^# {re.escape(identity['id'])}\nrm -r .*$", login, flags=re.M):
        problems.append(f"login-and-state: no native delete command form for {identity['id']}")
    for directory in identity["stateDirs"]:
        if f'"$HOME/{directory}"' not in login:
            problems.append(f"login-and-state: the delete command of {identity['id']} lacks {directory}")
if "DISABLE_UPDATES" not in catalog or "none documented" not in catalog:
    problems.append("catalog: the self-update switches are not listed")
if "untested" not in catalog.lower() or "linux/amd64" not in catalog:
    problems.append("catalog: untested targets are not marked")
cursor = words(" ".join(sources.values()))
for needed in ("Cursor is host-only", "no in-container Cursor CLI", "runs on the host"):
    if needed not in cursor:
        problems.append(f"cursor: missing {needed!r}")
if re.search(r"in-container (Cursor )?(CLI|cli)(?! )", cursor) and "claims no in-container Cursor CLI" not in cursor \
        and "no in-container Cursor CLI" not in cursor:
    problems.append("cursor: an in-container CLI is claimed")

# J-HS-09 (d): dangerous commands only inside native-cleanup fences.
FORBIDDEN = re.compile(r"rm -rf|volume rm|chown|docker\.sock|--privileged")
# Scripts, Features and docs of this version. The Go sources (the runtime endpoint list names
# /var/run/docker.sock as a socket to detect) and the starter files that native-starters@v1
# owns are not part of this search.
# Reading R30 (dev note): the shared Feature library removes only paths it created or registered for
# removal (its temporary directory, the apt lists, af_cleanup_path arguments), and ai/pi replaces its
# own private prefix. These exact lines are not state deletion (HS-064) and are listed, not pattern-matched.
ALLOWED_RM = {
    ("lib/aibox-feature.sh", 'rm -rf "$af_path"'),
    ("lib/aibox-feature.sh", 'rm -rf "$AF_APT_LISTS"/*'),
    ("lib/aibox-feature.sh", 'rm -rf "$AF_TMP"'),
    ("ai/pi/install.sh", 'rm -rf "$prefix"'),
}
roots = ["docs-site/content/docs/harnesses", "features/src/ai/pi", "features/src/workspace/runtime"]
for root in roots:
    for file in sorted((REPO / root).rglob("*")):
        if not file.is_file() or file.name.endswith("_test.go") or file.name == "package-lock.json":
            continue
        fenced = False
        for number, line in enumerate(file.read_text(errors="replace").splitlines(), 1):
            if line.startswith("```"):
                fenced = (not fenced) and "native-cleanup" in line
                continue
            if (str(file.relative_to(REPO)).split("features/src/", 1)[-1].replace("workspace/runtime/", "").replace("ai/pi/lib/", "lib/"), line.strip()) in ALLOWED_RM:
                continue
            if FORBIDDEN.search(line) and not fenced:
                problems.append(f"{file.relative_to(REPO)}:{number}: {FORBIDDEN.search(line).group(0)} outside a native-cleanup fence")

for line in problems:
    print(line, file=sys.stderr)
print(f"harness documentation: {len(docs['pages'])} pages, {len(docs['requiredStatements'])} statements, failed {len(problems)}")
sys.exit(1 if problems else 0)
