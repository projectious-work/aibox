#!/usr/bin/env python3
"""Check the documentation of terminal-workspace@v3 (TW-005, TW-274, J-TW-23).

Usage: check-terminal-docs.py [<built-site-dir>]

* every page of interfaces.json docs.pages exists with its title, and, where a built site is
  given, in the built site;
* every command of docs.examples is on a page exactly as the specification writes it, and a
  command that names OPERATION_ID has a placeholder rule (docs.placeholders);
* every block of docs.responseExamples is, byte for byte, the fixture that the specification names;
* every row of fields.map is a table row with its path, default-free effect and the same effect
  (live, new session, not applied in v1); no row has another effect;
* every harness of attention.integrations has a row with its level, and the rows never claim uniform
  coverage;
* every v0Mapping inventory row that is changed or dropped is in the table of the index page;
* the statements that TW-274, TW-021, TW-023, TW-119, TW-164 and the retention rule require are present;
* every relative link of the pages resolves.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/terminal-workspace/v3"
spec = json.loads((SPEC / "interfaces.json").read_text())
docs = spec["docs"]
site = Path(sys.argv[1]) if len(sys.argv) > 1 else None
problems = []


def words(text):
    return " ".join(text.split())


pages = {}
for relative in docs["pages"]:
    file = REPO / relative
    if not file.exists():
        problems.append(f"missing page {relative}")
        continue
    text = file.read_text()
    name = file.name
    pages[name] = text
    if not re.search(r'^title: ".+"$', text, flags=re.M):
        problems.append(f"{relative}: no title")
    if site is not None:
        built = site / "docs" / "workspace" / ("" if name == "_index.md" else name[:-3]) / "index.html"
        if not built.exists():
            problems.append(f"{relative}: not in the built site ({built})")

everything = "\n".join(pages.values())
flat = words(everything)

for command in docs["examples"]:
    if words(command) not in flat:
        problems.append(f"example command not on a page: {command}")
for placeholder in docs["placeholders"]:
    if f"`{placeholder}`" not in everything:
        problems.append(f"placeholder {placeholder} is not explained")

for anchor, fixture in docs["responseExamples"].items():
    page, fragment = anchor.split("#")
    text = pages.get(page, "")
    section = re.search(rf"^## .*\{{#{re.escape(fragment)}\}}\s*$(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    if not section:
        problems.append(f"{anchor}: no section with that anchor")
        continue
    blocks = re.findall(r"```json\n(.*?)\n```", section.group(1), flags=re.S)
    expected = (SPEC / fixture).read_text().rstrip("\n")
    if expected not in blocks:
        problems.append(f"{anchor}: no block equal to {fixture}")

effects = {}
for page in pages.values():
    for line in page.splitlines():
        match = re.match(r"^\| `(workspace\.tmux[^`]*)` \| ([^|]+?) \|", line)
        if match:
            effects.setdefault(match.group(1), []).append(match.group(2).strip())
for row in spec["fields"]["map"]:
    found = effects.get(row["path"])
    if not found:
        problems.append(f"setting without a table row: {row['path']}")
    elif found != [row["effect"]]:
        problems.append(f"setting {row['path']}: effect {found} differs from {row['effect']!r}")
for path in effects:
    if not any(row["path"] == path for row in spec["fields"]["map"]):
        problems.append(f"table row of a setting that fields.map does not have: {path}")

attention = pages.get("attention.md", "")
for harness, entry in spec["attention"]["integrations"].items():
    names = entry.get("harnesses", [harness])
    level = entry["level"]
    for name in names:
        row = re.search(rf"^\| `{re.escape(name)}` \| (\w+)", attention, flags=re.M)
        if not row:
            problems.append(f"attention.md: no integration row for {name}")
        elif row.group(1) != level:
            problems.append(f"attention.md: {name} is {row.group(1)}, want {level}")
if re.search(r"\b(all|every|each) harnesses? (is|are) (native|fully)|uniform coverage (is|of)|full(y)? covered", everything, flags=re.I):
    problems.append("a page claims uniform harness coverage")

index = pages.get("_index.md", "")
for row in spec["v0Mapping"]["inventory"]:
    if row["disposition"] != "preserved" and not re.search(rf"^\| {re.escape(row['id'])} \| .* \| {row['disposition']} \|", index, flags=re.M):
        problems.append(f"_index.md: v0 row {row['id']} ({row['disposition']}) is not in the table")

statements = [
    "AIBOX_TMUX_AUTOSTART=0",
    "devcontainer exec",
    "aibox-tmux session",
    "login shell",
    "`aibox attach` is the recovery entry",
    "The harness panes need the Feature `workspace/runtime`",
    "partial",
    "manual",
    "The attention hooks live in project files",
    "A `partial` record stays until you delete its file by hand",
    "path",
    "Terminals that disable title changes",
    "`{directory_path}`",
    "`{task}`",
    "`{message}`",
    "sessionRestartRequired",
    "never as `0`",
    "unknown",
    "`source_unavailable`",
]
# V1-12 round 2 (M5): the limit of the background mark is documented on the attention page, in the section #background.
background = words(pages.get("attention.md", "")).split("{#background}")[-1]
for statement in ("context compaction", "SessionStart", "has not been observed", "terminal-workspace@v4"):
    if statement not in background:
        problems.append(f"attention.md#background: missing statement: {statement}")
# V1-12 round 2 (F3): closing the marked pane does not clear the mark (TW-168 hooks pane-died, which needs remain-on-exit); the page says so
# and does not claim that the end of a pane clears it.
for statement in ("Closing the marked pane does not clear the mark", "remain-on-exit", "until the next signal in that window", "`pane-exited`", "`after-kill-pane`", "TW-168"):
    if statement not in background:
        problems.append(f"attention.md#background: missing statement: {statement}")
for claim in ("the end of the pane or", "until its pane ends"):
    if claim in words(pages.get("attention.md", "")):
        problems.append(f"attention.md: claims that the end of a pane clears the state: {claim}")
for statement in statements:
    if statement not in everything:
        problems.append(f"missing statement: {statement}")
for target in ["weather", "externalip", "ping", "github", "cloudstatus", "modelstatus_*"]:
    if not re.search(rf"^\| `{re.escape(target)}` \|", pages.get("status.md", ""), flags=re.M):
        problems.append(f"status.md: no network target row for {target}")

link = re.compile(r"\]\((\.[^)#]*)(#[^)]*)?\)")
for name, text in pages.items():
    for target, _ in link.findall(text):
        if not (REPO / "docs-site/content/docs/workspace" / target).resolve().exists():
            problems.append(f"{name}: link {target} does not resolve")

for line in problems:
    print(line, file=sys.stderr)
print(f"terminal documentation: {len(pages)} pages, {len(spec['fields']['map'])} settings, {len(docs['examples'])} examples, failed {len(problems)}")
sys.exit(1 if problems else 0)
