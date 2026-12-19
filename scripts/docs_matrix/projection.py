"""Every command a Markdown projection shows equals the one in the page source (V1-19 verification, B2).

A projection (`index.md` of a page) is the page source with the theme's heading and footer. Any rewriting of a URL, a flag or a
pipe in a fenced block or an inline code span changes a command silently, so the ordered list of code spans of a projection must equal the one of the source body of its page. Used by matrix_check.py on every built tree; needs no Hugo."""
from __future__ import annotations

import re
from pathlib import Path

from .archive import FENCE_RE, INLINE_CODE_RE


def source_body(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"(?s)^(---|\+\+\+)\n.*?\n\1\n", text)
    return text[m.end():] if m else text


def source_of(rel: str, content: Path):
    """The content file a projection `docs/a/b/index.md` comes from, or None."""
    stem = rel[:-len("index.md")].strip("/") if rel.endswith("index.md") else rel[:-3]
    options = [content / f"{stem}.md", content / stem / "_index.md", content / stem / "index.md"] if stem else [content / "_index.md"]
    return next((o for o in options if o.is_file()), None)


def code_spans(text: str) -> list[str]:
    spans = [m.group(2) for m in FENCE_RE.finditer(text)]
    return spans + INLINE_CODE_RE.findall(FENCE_RE.sub("", text))


def check_projections(tree: Path, content: Path):
    """(violations, checked, without_source): violations are (projection path, the code span that is not in the source)."""
    bad, checked, orphans = [], 0, []
    for md in sorted(Path(tree).rglob("*.md")):
        rel = md.relative_to(tree).as_posix()
        src = source_of(rel, content)
        if src is None:
            orphans.append(rel)
            continue
        body = source_body(src)
        checked += 1
        want = code_spans(body)
        got = code_spans(md.read_text(encoding="utf-8", errors="replace"))
        if got != want:
            # the ordered lists must be equal: a missing, added or altered span is a violation (round 2 O2)
            diff = next(((g, w) for g, w in zip(got, want) if g != w), None)
            bad.append((rel, (f"{diff[0]!r} is not {diff[1]!r}" if diff else f"{len(got)} code spans, the source has {len(want)}")[:200]))
    return bad, checked, orphans
