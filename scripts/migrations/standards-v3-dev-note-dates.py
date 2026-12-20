#!/usr/bin/env python3
"""Date the entry headings of the development notes (RMP-038, standards v3.4.0).

`standards.py check-specs` requires every `## ` heading of a note in docs/dev-notes/ to read
`## YYYY-MM-DD <topic>`, newest last. The notes written before the migration have free headings.
This script prefixes each undated heading with a date and changes nothing else:

  * the date is the first ISO date written in the heading, else the UTC date of the commit that last
    changed the heading line (`git blame`);
  * entries must not go back in time (RMP-038), and an earlier entry is never reordered, so a heading
    whose blame date is older than the heading before it takes the date of that one;
  * headings inside code fences, headings that already start with a date and the index file
    (README.md) are left alone.

Idempotent: a dated heading is not touched again. `--check` lists the headings it would change.
Run once, in the migration (#575); not needed on open branches whose notes already follow RMP-038.
"""
import datetime
import os
import re
import subprocess
import sys

ROOT = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()
NOTES = "docs/dev-notes"
ENTRY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} +\S")


def blame_dates(rel):
    out = subprocess.check_output(["git", "blame", "-w", "--line-porcelain", "--", rel], cwd=ROOT, text=True)
    dates, cur = {}, None
    for line in out.split("\n"):
        m = re.match(r"^[0-9a-f]{40} \d+ (\d+)", line)
        if m:
            cur = int(m.group(1))
        elif line.startswith("author-time ") and cur is not None:
            dates[cur] = datetime.datetime.fromtimestamp(int(line.split()[1]), datetime.timezone.utc).date().isoformat()
    return dates


def main():
    check = "--check" in sys.argv
    changed = 0
    for name in sorted(os.listdir(os.path.join(ROOT, NOTES))):
        if not name.endswith(".md") or name == "README.md":
            continue
        rel = f"{NOTES}/{name}"
        path = os.path.join(ROOT, rel)
        lines = open(path, encoding="utf-8").read().split("\n")
        dates = None
        prev = ""
        fenced = False
        for i, line in enumerate(lines):
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if fenced or not line.startswith("## "):
                continue
            if ENTRY.match(line[3:]):
                prev = max(prev, line[3:13])
                continue
            if dates is None:
                dates = blame_dates(rel)
            written = re.search(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", line)
            day = max(written.group(0) if written else dates.get(i + 1, prev), prev)
            lines[i] = f"## {day} {line[3:]}"
            prev = day
            changed += 1
            print(f"{rel}:{i + 1}: {lines[i][:100]}")
        if dates is not None and not check:
            open(path, "w", encoding="utf-8").write("\n".join(lines))
    print(f"{changed} headings {'would be ' if check else ''}dated")
    return 1 if check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
