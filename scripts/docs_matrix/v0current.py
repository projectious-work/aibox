"""What the archive rules may report on the CURRENT v0 site (V1-19 verification M2, round 2 O3).

The current v0 site is not an archive: the owner's scope decision lets it keep links to OTHER websites, its Print pages, its /blog/
redirect and the redirect pages of paginated lists. Everything else the archive rules say is a defect: a link that leaves the base path
on the site's own host, a link into another line, a broken image or asset, a missing file. `unexpected()` returns what is not
allowed; it never accepts a rule for a path or a reference it has not checked."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import archive
from .htmlpage import parse_page

OTHER_LINES = ("v1.x/",)       # the v0 current site never links into the v1 line (its dropdown is the only way across)
PRINT = r"(.*/)?print\.html"
REDIRECTS = r"blog/index\.html|.*/page/\d+/index\.html"


def own_site_findings(root: Path, base: str) -> list[str]:
    """References and URLs of the site that name its own host but leave its base path, or point into another line."""
    b = urlsplit(base)
    out = []
    for page in sorted(Path(root).rglob("*.html")):
        rel = page.relative_to(root).as_posix()
        purl = base + ("" if rel == "index.html" else rel[: -len("index.html")] if rel.endswith("/index.html") else rel)
        pg = parse_page(page.read_text(encoding="utf-8", errors="replace"))
        for ref, in_menu, _tag, _cls in pg.refs:
            if in_menu or ref.startswith(("#", "mailto:", "data:", "javascript:")):
                continue
            u = urlsplit(urljoin(purl, ref))
            if u.scheme in ("http", "https") and (u.scheme, u.hostname, u.port) != (b.scheme, b.hostname, b.port):
                continue                      # another website: allowed on the current site
            if not u.path.startswith(b.path):
                out.append(f"{rel}: {ref} leaves the base path")
            elif u.path[len(b.path):].startswith(OTHER_LINES):
                out.append(f"{rel}: {ref} points into another line")
    for f in sorted(Path(root).rglob("*")):
        if f.is_file() and (f.suffix in (".xml", ".md") or f.name in archive.CONTAINED_NAMES):
            for url in archive.URL_RE.findall(f.read_text(encoding="utf-8", errors="replace")):
                u = urlsplit(url)
                if (u.scheme.lower(), u.hostname, u.port) == (b.scheme, b.hostname, b.port) and not u.path.startswith(b.path):
                    out.append(f"{f.relative_to(root).as_posix()}: {url} leaves the base path")
    return out


def allowed(newest_is_candidate: bool, findings: list[str]) -> list[tuple[str, str]]:
    rules = [("stamp_missing", r"candidate\.json"), ("menu_missing", PRINT), ("canonical_mismatch", f"{PRINT}|{REDIRECTS}")]
    if newest_is_candidate:           # a stamp-less root has nothing to compare the meta and edit links of a candidate with
        rules += [("candidate_meta_mismatch", r".*"), ("edit_link_mismatch", r".*")]
    if not findings:                  # the two rules then name other websites only
        rules += [("reference_escapes_archive", r".*"), ("url_containment", r".*")]
    return rules


def unexpected(violations: list[dict], root: Path, base: str, manifest: dict, line: str = "v0.x"):
    """(violations that are not allowed, own-site findings)."""
    ln = next(x for x in manifest["lines"] if x["line"] == line)
    newest = archive.newest(ln["releases"])
    findings = own_site_findings(root, base)
    rules = allowed(bool(newest and newest["identity"] == "candidate"), findings)
    extra = [v for v in violations if not any(v["rule"] == r and re.fullmatch(p, v["path"]) for r, p in rules)]
    return extra, findings
