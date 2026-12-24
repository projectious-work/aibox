#!/usr/bin/env python3
"""Generate the generated parts of docs/workspace/review/network-writes.md (workspace-review@v3 RV-100, RV-101).

Usage: build-review-docs.py [--check]

* between <!-- review-statements:begin --> and <!-- review-statements:end -->: the 17 statements of
  interfaces.json boundary.statements, verbatim and in their order, with the tier and the id;
* between <!-- review-classes:begin --> and <!-- review-classes:end -->: the classes of interfaces.json
  classification.classes.
With --check the file is compared and nothing is written (exit 1 on drift).
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = json.loads((REPO / "docs/specs/workspace-review/v3/interfaces.json").read_text())
PAGE = REPO / "docs-site/content/docs/workspace/review/network-writes.md"


def statements() -> str:
    out = []
    for i, s in enumerate(SPEC["boundary"]["statements"], 1):
        out.append("%d. **%s** (`%s`): %s" % (i, s["kind"], s["id"], s["text"]))
    return "\n".join(out)


def classes() -> str:
    out = ["| Class | Meaning |", "|---|---|"]
    for name, text in SPEC["classification"]["classes"].items():
        out.append("| `%s` | %s |" % (name, text))
    return "\n".join(out)


def fill(text: str, name: str, body: str) -> str:
    begin, end = "<!-- review-%s:begin -->" % name, "<!-- review-%s:end -->" % name
    head, rest = text.split(begin, 1)
    _, tail = rest.split(end, 1)
    return "%s%s\n%s\n%s%s" % (head, begin, body, end, tail)


def main() -> int:
    text = PAGE.read_text()
    new = fill(fill(text, "statements", statements()), "classes", classes())
    if "--check" in sys.argv[1:]:
        if new != text:
            print("%s is not current; run scripts/spec/build-review-docs.py" % PAGE.relative_to(REPO), file=sys.stderr)
            return 1
        print("review documentation is current")
        return 0
    PAGE.write_text(new)
    return 0


if __name__ == "__main__":
    sys.exit(main())
