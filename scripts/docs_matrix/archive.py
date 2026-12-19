"""Archive and preview-root trees: the stamp, the tree digest, the archive check and the binary match."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import core
from .core import STAMP, entries, find_line, newest, norm_url, sha256_hex
from .htmlpage import menu_of, parse_page

REQUIRED_FILES = ("index.html", "index.json", "llms.txt", "sitemap.xml", STAMP)
REQUIRED_EMPTY_FILES = ("index.html", STAMP)
CONTAINED_SUFFIXES = (".xml", ".md")
CONTAINED_NAMES = ("llms.txt", "index.json", "robots.txt")  # interfaces.json archive.pageRules.containment
URL_RE = re.compile(r"https?://[^\s<>\"')\]`]+", re.I)
FENCE_RE = re.compile(r"(?ms)^[ \t]*(```|~~~)[^\n]*\n(.*?)^[ \t]*\1[ \t]*$")
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")


def markdown_code_text(text: str) -> str:
    """The text a Markdown projection shows as code: fenced blocks and inline code spans."""
    parts = [m.group(2) for m in FENCE_RE.finditer(text)]
    rest = FENCE_RE.sub("", text)
    parts += INLINE_CODE_RE.findall(rest)
    return "\n".join(parts)


def urls_in(text: str) -> set:
    return set(URL_RE.findall(text))


def markdown_prose(text: str) -> str:
    """A Markdown projection without its code (fenced blocks and inline spans)."""
    return INLINE_CODE_RE.sub("", FENCE_RE.sub("", text))


def url_inside(u: str, prefix: str, whole_path: bool = False) -> bool:
    """u lies below the URL prefix, compared as parsed URLs: scheme, exact host, port and path; never userinfo, never a string prefix.
    prefix ends with '/' (a directory) unless whole_path (a repository URL: the path itself or below it)."""
    try:
        a, b = urlsplit(u), urlsplit(prefix)
        port_a, port_b = a.port, b.port
    except ValueError:
        return False
    if a.username is not None or a.password is not None or not a.hostname:
        return False
    if (a.scheme.lower(), a.hostname, port_a) != (b.scheme.lower(), b.hostname, port_b):
        return False
    if whole_path:
        return a.path == b.path or a.path.startswith(b.path.rstrip("/") + "/")
    return a.path.startswith(b.path)


def own_url_ok(u: str, base: str, repo_url: str) -> bool:
    """The URLs a contained file may hold without being code: the base URL, the repository URL and the sitemap namespace."""
    return (url_inside(u, base) or url_inside(u, repo_url, True) or url_inside(u, "http://www.sitemaps.org/"))


def unescape_all(text: str) -> str:
    for _ in range(3):
        t = html.unescape(text)
        if t == text:
            break
        text = t
    return text


def text_zones(rel: str, data: str):
    """(strict, loose) for a contained file: strict is text where a foreign URL is never accepted (sitemap, robots.txt, feed links
    and guids, link targets of llms.txt); loose is text of descriptions and page text (index.json, feed descriptions), where a URL
    that is exactly a code URL of the tree, or a code URL cut at the end of the text, is accepted. Each loose item is (text, ends_ok)."""
    name = rel.rsplit("/", 1)[-1]
    if name == "index.json":
        try:
            strings: list = []

            def walk(x):
                if isinstance(x, str):
                    strings.append(x)
                elif isinstance(x, list):
                    for y in x:
                        walk(y)
                elif isinstance(x, dict):
                    for y in x.values():
                        walk(y)
            walk(json.loads(data))
            return "", [unescape_all(x) for x in strings]       # the search index holds page text with HTML entities, sometimes twice escaped
        except ValueError:
            return data, []
    if rel.endswith(".xml"):
        loose = []

        def take(m):
            loose.append(html.unescape(m.group(1)))
            return ""
        strict = re.sub(r"(?s)<description[^>]*>(.*?)</description>", take, data)
        return strict, loose
    if name == "llms.txt":
        strict = "\n".join(m.group(1) for m in re.finditer(r"\]\(([^)\s]*)\)", data))
        return strict, [re.sub(r"\]\([^)\s]*\)", "] ", data)]
    return data, []
SITEMAP_NS = "http://www.sitemaps.org/"


def tree_files(root: Path):
    """(relative path, sha256) of every regular file below root; symbolic links are not followed or listed."""
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        out.append((p.relative_to(root).as_posix(), sha256_hex(p.read_bytes())))
    return out


def tree_digest(root: Path, exclude_archives: bool = False) -> str:
    return core.digest_items(tree_files(Path(root)), exclude_archives)


def build_stamp(root: Path, record, role: str, line: str, base_url: str, built_with: dict) -> dict:
    """The candidate.json of a tree: the identity of the record (or the empty state when record is None) and the digest."""
    stamp = {"schema": "docs-matrix.candidate-stamp/v1", "role": role, "line": line, "baseURL": norm_url(base_url),
             "builtWith": built_with, "treeSha256": tree_digest(root, role == "preview-root")}
    if record is None:
        stamp.update({"version": None, "channel": None, "candidateId": None, "sourceTree": None, "binaries": [],
                      "journeys": [], "releaseNotes": None})
    else:
        stamp.update({"version": record["version"], "channel": core.channel_of(record["version"]),
                      "candidateId": core.candidate_id(record["version"], record["sourceTree"], record["binaries"]),
                      "sourceTree": record["sourceTree"], "binaries": record["binaries"], "journeys": record["journeys"],
                      "releaseNotes": record["releaseNotes"]})
    return stamp


def stamp_text(stamp: dict) -> str:
    return json.dumps(stamp, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def check_archive(root: Path, m, base_url: str, role: str, line: str, version, prof, repo=None):
    """Violations [{rule, path}] of one archive or preview-root tree against manifest m (interfaces.json archive)."""
    root = Path(root)
    v = set()
    base = norm_url(base_url)
    bpath = urlsplit(base).path
    ln = find_line(m, line)
    stable = [x for x in m["lines"] if x["role"] == "stable"]
    if role == "archive":
        found = [r for r, _ in entries(ln) if r["version"] == version]
        if not found:
            raise core.DocsMatrixError(f"{line} has no entry for {version}")
        entry = found[0]
    else:
        entry = newest(ln["releases"])
    legacy = entry is not None and entry["identity"] == "legacy"
    empty = entry is None
    for f in (REQUIRED_EMPTY_FILES if empty else REQUIRED_FILES):
        if f == STAMP and legacy:
            continue
        if not (root / f).is_file():
            v.add(("stamp_missing" if f == STAMP else "required_file_missing", f))
    stamp = json.loads((root / STAMP).read_text()) if (root / STAMP).is_file() else None
    cand = entry["candidate"] if entry and not legacy else None
    if stamp is not None and cand:
        if (stamp["baseURL"] != base or stamp["role"] != role or stamp["version"] != entry["version"]
                or stamp["channel"] != entry["channel"] or stamp["sourceTree"] != cand["sourceTree"]
                or stamp["binaries"] != cand["binaries"] or stamp["candidateId"] != cand["candidateId"]):
            v.add(("stamp_manifest_mismatch", STAMP))
        if stamp["candidateId"] is not None and stamp["candidateId"] != core.candidate_id(stamp["version"], stamp["sourceTree"], stamp["binaries"]):
            v.add(("candidate_id_mismatch", STAMP))
        dig = tree_digest(root, role == "preview-root")
        if stamp["treeSha256"] != dig or (role == "archive" and entry["docsTreeSha256"] != dig):
            v.add(("tree_digest_mismatch", ""))
    if stamp is not None and cand is None and not legacy and stamp["candidateId"] is not None:
        v.add(("stamp_manifest_mismatch", STAMP))
    if stamp is not None and empty and stamp["treeSha256"] != tree_digest(root, True):
        v.add(("tree_digest_mismatch", ""))
    cid = cand["candidateId"] if cand else None
    version_v = entry["version"] if entry else None
    channel = entry["channel"] if entry else None
    meta_prefix = prof["metaPrefix"]
    stale = prof["stale"]
    stale_on = ln["role"] == "preview"
    code_urls: set = set()
    contained: list = []
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if role == "preview-root" and core.is_archive_member(rel):
            continue
        data = p.read_text(errors="replace")
        if rel.endswith(".html"):
            pg = parse_page(data, stale["exemptAttribute"])
            dirrel = rel[:-len("index.html")] if rel.endswith("index.html") else rel
            page_url = base + dirrel
            if pg.canonical != page_url:
                v.add(("canonical_mismatch", rel))
            if cid and (pg.meta.get(f"{meta_prefix}-candidate") != cid or pg.meta.get(f"{meta_prefix}-version") != version_v):
                v.add(("candidate_meta_mismatch", rel))
            menu = menu_of(pg)
            if menu is None:
                v.add(("menu_missing", rel))
            else:
                act = [i for g in menu["groups"] for i in g["items"] if i["current"]]
                ok = len(act) == 1 and norm_url(act[0]["href"]) == base
                if role == "archive" and cid:
                    ok = ok and act[0]["candidateId"] == cid
                if not ok:
                    v.add(("menu_active_mismatch", rel))
                if menu["allReleases"] is None or menu["allReleases"]["href"] != m["siteBase"] + "releases/":
                    v.add(("menu_all_releases_missing", rel))
            if cand and role == "archive":
                n = pg.notice
                want = core.notice_text(prof, version_v, channel)
                current_docs = stable[0]["current"]["url"] if stable else None
                bad = (not n or not n["text"].strip().startswith(want)
                       or (channel in ("alpha", "beta") and n["channel"] != channel)
                       or not (current_docs and current_docs in n["links"]))
                if bad:
                    v.add(("prerelease_notice_missing" if channel in ("alpha", "beta") else "archive_notice_missing", rel))
            for ref, in_menu, _tag, cls in pg.refs:
                if in_menu or "current-docs-link" in cls or ref.startswith("#") or ref.startswith("mailto:"):
                    continue
                if stale_on and re.search(stale["assetPattern"], ref, re.I):
                    v.add(("stale_asset", rel))
                full = urlsplit(urljoin(page_url, ref))
                b = urlsplit(base)
                if full.netloc == b.netloc and full.scheme == b.scheme:
                    if full.path.startswith(bpath):
                        tail = full.path[len(bpath):]
                        ok = (root / tail).is_file() if tail and not tail.endswith("/") else (root / tail / "index.html").is_file()
                        if not ok and tail and not tail.endswith("/"):
                            ok = (root / tail / "index.html").is_file()
                        if not ok:
                            v.add(("asset_unresolved", rel))
                    else:
                        v.add(("reference_escapes_archive", rel))
                elif ref.startswith(prof["repositoryURL"] + "/"):
                    pass
                else:
                    v.add(("reference_escapes_archive", rel))
            for e in pg.edit:
                if cand and not e.startswith(f"{prof['repositoryURL']}/blob/{version_v}/"):
                    v.add(("edit_link_mismatch", rel))
            exempt = any(rel.startswith(x) for x in stale["exemptPagePrefixes"])
            if stale_on and not exempt and re.search(stale["textPattern"], "\n".join(pg.code_text)):
                v.add(("stale_claim", rel))
        if rel.endswith(".html"):
            code_urls |= urls_in("".join(pg.code_any))
        if rel.endswith(CONTAINED_SUFFIXES) or rel.rsplit("/", 1)[-1] in CONTAINED_NAMES:
            if rel.endswith(".md"):
                code_urls |= urls_in(markdown_code_text(data))
                contained.append((rel, markdown_prose(data), []))      # the code of a projection is never judged here (projection.py)
            else:
                strict, loose = text_zones(rel, data)
                contained.append((rel, strict, loose))
        if stale_on and re.search(stale["assetPattern"], rel, re.I):
            v.add(("stale_asset", rel))
    # DM-025 and the readings of V1-19 (verification B2, round 2 O1): URLs are compared as parsed URLs. A URL of another host is accepted
    # only at a position where it is code: Markdown prose has no code left, sitemap, robots.txt, feed links and guids accept none, and
    # index.json and descriptions accept exactly a code URL of the tree, or one cut at the end of the text.
    repo_url = prof["repositoryURL"]
    for rel, strict, loose in contained:
        if any(not own_url_ok(u, base, repo_url) for u in URL_RE.findall(strict)):
            v.add(("url_containment", rel))
        for text in loose:
            for m in URL_RE.finditer(text):
                u = m.group(0)
                if own_url_ok(u, base, repo_url) or u in code_urls:
                    continue
                cut = m.end() == len(text) or text[m.end()] in "<]"
                if not (cut and any(len(c) > len(u) and c.startswith(u) for c in code_urls)):
                    v.add(("url_containment", rel))
    if stamp is not None and cand:
        rn = stamp.get("releaseNotes")
        if rn:
            page = root / rn["page"]
            if not (page.is_file() and stamp["version"] in page.read_text(errors="replace")):
                v.add(("release_notes_page_missing", rn["page"]))
            if repo is not None:
                f = Path(repo) / rn["file"]
                if not f.is_file() or sha256_hex(f.read_bytes()) != rn["sha256"]:
                    v.add(("release_notes_digest_mismatch", rn["file"]))
        for j in stamp["journeys"]:
            pg = root / j["page"]
            if not (pg.is_file() and " ".join(j["command"]) in html.unescape(pg.read_text(errors="replace"))):
                v.add(("journey_not_documented", j["page"]))
    return [{"rule": r, "path": p} for r, p in sorted(v)]


def report(violations) -> dict:
    return {"verdict": "fail" if violations else "pass", "violations": violations}


def match_candidate(entry, stamp, binary_sha256: str, target: str, version_output):
    """Rules broken (and checks left unchecked) when a downloaded binary is offered for the archive of entry.
    Never executes the binary: the caller supplies the output of `aibox version`, or None."""
    errs, unchecked = set(), []
    c = entry["candidate"]
    bn = [b for b in c["binaries"] if b["target"] == target]
    if not bn or bn[0]["sha256"] != binary_sha256:
        errs.add("binary_digest_mismatch")
    if version_output is None:
        unchecked.append("binary_version_unchecked")
    elif version_output.strip().lstrip("v") != entry["version"].lstrip("v"):
        errs.add("binary_version_mismatch")
    if stamp["candidateId"] != c["candidateId"] or stamp["binaries"] != c["binaries"] or stamp["sourceTree"] != c["sourceTree"]:
        errs.add("stamp_manifest_mismatch")
    return sorted(errs), unchecked
