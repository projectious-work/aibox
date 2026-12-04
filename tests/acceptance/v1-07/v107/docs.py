"""Reading a Hugo recipe page: front matter, level-2 sections with their anchors,
fenced code blocks and the review-card table (interfaces.json recipe.markup)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
EXPLICIT_ID = re.compile(r"\s*\{#([A-Za-z0-9_:.-]+)[^}]*\}\s*$")


def strip_front_matter(text: str) -> str:
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end >= 0:
            return text[text.find("\n", end + 1) + 1:] if text.find("\n", end + 1) >= 0 else ""
    if text.startswith("+++\n"):
        end = text.find("\n+++", 4)
        if end >= 0:
            return text[text.find("\n", end + 1) + 1:] if text.find("\n", end + 1) >= 0 else ""
    return text


def hugo_anchor(heading: str) -> str:
    """The auto-generated anchor of a heading: lowercase, punctuation dropped, spaces as hyphens."""
    m = EXPLICIT_ID.search(heading)
    if m:
        return m.group(1)
    s = re.sub(r"`([^`]*)`", r"\1", heading).strip().lower()
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE)
    return re.sub(r"\s+", "-", s).strip("-")


@dataclass
class Block:
    info: str
    lines: list[str]


@dataclass
class Section:
    anchor: str
    title: str
    lines: list[str]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass
class Page:
    lines: list[str]
    sections: list[Section] = field(default_factory=list)   # level-2 sections, in order
    preamble: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def anchors(self) -> list[str]:
        return [s.anchor for s in self.sections]

    def section(self, anchor: str) -> Section | None:
        for s in self.sections:
            if s.anchor == anchor:
                return s
        return None

    def prose(self) -> str:
        """The text outside fenced code blocks."""
        return "\n".join(ln for ln, in_fence in iter_lines(self.lines) if not in_fence)


def iter_lines(lines: list[str]):
    """(line, inside_fence) with fence delimiter lines counted as inside."""
    fence = None
    for ln in lines:
        m = FENCE.match(ln)
        if fence is None:
            if m:
                fence = m.group(2)[0] * len(m.group(2))
                yield ln, True
                continue
            yield ln, False
        else:
            yield ln, True
            if m and m.group(2).startswith(fence) and not m.group(3).strip():
                fence = None


def parse(text: str) -> Page:
    body = strip_front_matter(text)
    lines = body.split("\n")
    page = Page(lines)
    current: Section | None = None
    for ln, in_fence in iter_lines(lines):
        m = re.match(r"^##\s+(.+?)\s*#*\s*$", ln) if not in_fence else None
        if m and not ln.startswith("###"):
            current = Section(hugo_anchor(m.group(1)), m.group(1), [])
            page.sections.append(current)
            continue
        (current.lines if current else page.preamble).append(ln)
    return page


def blocks(lines: list[str]) -> list[Block]:
    """Fenced code blocks of a list of lines, in order."""
    out: list[Block] = []
    fence = None
    cur: Block | None = None
    for ln in lines:
        m = FENCE.match(ln)
        if fence is None:
            if m:
                fence = m.group(2)[0] * len(m.group(2))
                cur = Block(m.group(3).strip(), [])
            continue
        if m and m.group(2).startswith(fence) and not m.group(3).strip():
            out.append(cur)
            fence, cur = None, None
        else:
            cur.lines.append(ln)
    return out


def table_rows(lines: list[str]) -> list[list[str]]:
    """Rows of the first pipe table, header included, delimiter row dropped."""
    rows: list[list[str]] = []
    started = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("|") and s.endswith("|"):
            started = True
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                continue
            rows.append(cells)
        elif started:
            break
    return rows


def card(section: Section | None) -> tuple[list[str], dict[str, str]]:
    """(field names in order, name -> value cell) of the review card table; the header
    row must be `Field | Value`. Returns ([], {}) when the table is missing."""
    if section is None:
        return [], {}
    rows = table_rows(section.lines)
    if not rows or [c for c in rows[0]] != ["Field", "Value"]:
        return [], {}
    names, values = [], {}
    for cells in rows[1:]:
        if len(cells) < 2:
            continue
        m = re.fullmatch(r"`([^`]+)`", cells[0])
        name = m.group(1) if m else cells[0]
        names.append(name)
        values[name] = "|".join(cells[1:]).strip()
    return names, values


SENTENCE = re.compile(r"(?<=[.!?])\s+|\n\s*\n")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE.split(text) if s.strip()]
