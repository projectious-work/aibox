"""The contract's arithmetic, written from interfaces.json alone (not from the
reference model of the specification): versions, identity, canonical forms,
tree digests, areas, the dropdown extraction and the git listing.

The suite computes the expected answers with these and compares them with what
the checker and the deployment tool produce, so a defect of the product cannot
agree with the suite by sharing code.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

VERSION_RE = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(alpha|beta)\.[1-9][0-9]*)?$")
STAMP = "candidate.json"
SHARED = ("releases.json", ".nojekyll", "releases/index.html")
RANK = {"alpha": 0, "beta": 1, None: 2}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_version(v: str):
    m = VERSION_RE.match(v)
    if not m:
        return None
    return int(m[1]), int(m[2]), int(m[3]), m[5], int(v.rsplit(".", 1)[1]) if m[5] else 0


def precedence(v: str):
    p = parse_version(v)
    return (p[0], p[1], p[2], RANK[p[3]], p[4])


def channel_of(v: str) -> str:
    return parse_version(v)[3] or "stable"


def canonical_min(obj: Any) -> str:
    """Keys sorted, no whitespace, no ASCII escaping (the candidate identity input)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def candidate_id(version: str, source_tree: str, binaries: list[dict]) -> str:
    return "sha256:" + sha256_bytes(canonical_min({"binaries": binaries, "sourceTree": source_tree, "version": version}).encode("utf-8"))


def manifest_text(m: Any) -> str:
    """interfaces.json manifest.canonicalForm."""
    return json.dumps(m, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def norm_url(u: str) -> str:
    return u if u.endswith("/") else u + "/"


def digest_text(items) -> str:
    return "".join(f"{d}  {p}\n" for p, d in sorted(items, key=lambda t: t[0].encode("utf-8")))


def is_archive_dir_name(name: str) -> bool:
    return bool(VERSION_RE.match(name))


def tree_digest_of_files(files: dict[str, str], root_of_line: bool = False) -> str:
    """files: relative path -> sha256 of a regular file."""
    items = []
    for rel, d in files.items():
        if rel == STAMP:
            continue
        if root_of_line and "/" in rel and is_archive_dir_name(rel.split("/")[0]):
            continue
        items.append((rel, d))
    return sha256_bytes(digest_text(items).encode("utf-8"))


def tree_digest(root, root_of_line: bool = False) -> str:
    files = {}
    root = Path(root)
    for dirpath, _d, names in os.walk(root):
        for n in names:
            p = Path(dirpath) / n
            if p.is_file() and not p.is_symlink():
                files[p.relative_to(root).as_posix()] = sha256_file(p)
    return tree_digest_of_files(files, root_of_line)


def tree_files(root) -> dict[str, str]:
    out = {}
    root = Path(root)
    for dirpath, _d, names in os.walk(root):
        for n in names:
            p = Path(dirpath) / n
            if p.is_file() and not p.is_symlink():
                out[p.relative_to(root).as_posix()] = sha256_file(p)
    return out


# ------------------------------------------------------------------ manifests
def entries(line: dict):
    return [(r, True) for r in line["releases"]] + [(r, False) for r in line.get("hidden", [])]


def line_of(m: dict, name: str) -> dict:
    return next(l for l in m["lines"] if l["line"] == name)


def all_entries(m: dict):
    for ln in m["lines"]:
        for r, shown in entries(ln):
            yield ln, r, shown


def owner(path: str, m: dict) -> tuple[str, str | None]:
    """interfaces.json site.areas.rule: (kind, line or version)."""
    if path in SHARED:
        return "shared", None
    for ln in m["lines"]:
        ap = ln["archivePath"]
        if ap and path.startswith(ap):
            rest = path[len(ap):]
            seg = rest.split("/")[0]
            if "/" in rest and VERSION_RE.match(seg):
                return "archive", f"{ln['line']}/{seg}"
    best = None
    for ln in m["lines"]:
        cp = ln["currentPath"]
        if cp and path.startswith(cp) and (best is None or len(cp) > len(best["currentPath"])):
            best = ln
    if best:
        return "current", best["line"]
    for ln in m["lines"]:
        ap = ln["archivePath"]
        if ap and path.startswith(ap):
            return "unowned", None
    for ln in m["lines"]:
        if ln["currentPath"] == "":
            return "current", ln["line"]
    return "unowned", None


# ------------------------------------------------------------------ html
class MenuExtractor(HTMLParser):
    """Extracts the dropdown model following menu.structure (an independent parser)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth_details = 0
        self.found = False
        self.summary_text: str | None = None
        self.summary_class: str | None = None
        self.nav_label: str | None = None
        self.note_parts: list[str] | None = None
        self.note = None
        self.manifest_url = None
        self.groups: list[dict] = []
        self.all: dict | None = None
        self._in_menu = False
        self._li_class = None
        self._cur: dict | None = None
        self._badge_parts: list[str] | None = None
        self._text: list[str] = []
        self._h2: list[str] | None = None
        self._summary: list[str] | None = None
        self._stack: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "details" and "release-menu" in cls and not self.found:
            self.found = self._in_menu = True
        if not self._in_menu:
            return
        if tag == "summary":
            self.summary_class = a.get("class")
            self._summary = []
        elif tag == "nav":
            self.nav_label = a.get("aria-label")
        elif tag == "p" and "release-menu__note" in cls:
            self.note_parts = []
        elif tag == "ul" and "release-menu__list" in cls:
            self.manifest_url = a.get("data-release-manifest")
        elif tag == "li":
            self._li_class = cls
        elif tag == "h2" and self._li_class and "release-menu__heading" in self._li_class:
            self._h2 = []
        elif tag == "a":
            self._cur = {"href": a.get("href"), "kind": a.get("data-kind"), "accessibleName": a.get("aria-label"),
                         "current": a.get("aria-current") == "page", "candidateId": a.get("data-candidate-id"),
                         "latest": a.get("data-latest") == "true", "badge": None}
            self._text = []
        elif tag == "span" and "release-menu__badge" in cls and self._cur is not None:
            self._badge_parts = []

    def handle_endtag(self, tag):
        if not self._in_menu:
            return
        if tag == "summary" and self._summary is not None:
            self.summary_text = "".join(self._summary)
            self._summary = None
        elif tag == "p" and self.note_parts is not None:
            self.note = "".join(self.note_parts)
            self.note_parts = None
        elif tag == "h2" and self._h2 is not None:
            self.groups.append({"heading": "".join(self._h2), "items": []})
            self._h2 = None
        elif tag == "span" and self._badge_parts is not None:
            self._cur["badge"] = "".join(self._badge_parts)
            self._badge_parts = None
        elif tag == "a" and self._cur is not None:
            c, self._cur = self._cur, None
            label = "".join(self._text).strip()
            if c["kind"] == "all":
                self.all = {"label": label, "href": c["href"]}
            else:
                c["label"] = label
                if not self.groups:
                    raise ValueError("an item before any heading")
                self.groups[-1]["items"].append(c)
        elif tag == "li":
            self._li_class = None
        elif tag == "details":
            self._in_menu = False

    def handle_data(self, data):
        if not self._in_menu:
            return
        if self._summary is not None:
            self._summary.append(data)
        if self.note_parts is not None:
            self.note_parts.append(data)
        if self._h2 is not None:
            self._h2.append(data)
        if self._badge_parts is not None:
            self._badge_parts.append(data)
        elif self._cur is not None:
            self._text.append(data)


def extract_menu(html_text: str) -> dict | None:
    """The model of the first Releases dropdown of a page, or None."""
    p = MenuExtractor()
    p.feed(html_text)
    if not p.found or p.all is None:
        return None
    return {"note": p.note, "groups": p.groups, "allReleases": p.all,
            "_meta": {"summary": p.summary_text, "summaryClass": p.summary_class, "navLabel": p.nav_label,
                      "manifestUrl": p.manifest_url}}


def strip_meta(model: dict) -> dict:
    return {k: v for k, v in model.items() if k != "_meta"}


def remove_scripts(html_text: str) -> str:
    return re.sub(r"<script\b.*?</script\s*>", "", html_text, flags=re.S | re.I)


# ------------------------------------------------------------------ git listing
def git(args: list[str], cwd, env: dict | None = None, check=True, input: bytes | None = None) -> subprocess.CompletedProcess:
    e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/tmp"), "LANG": "C",
         "GIT_CONFIG_NOSYSTEM": "1"}
    e.update(env or {})
    return subprocess.run(["git", *args], cwd=str(cwd), env=e, capture_output=True, input=input, check=check)


def git_listing(repo, ref: str) -> dict[str, Any]:
    """site-listing files of a commit: path -> sha256 or {mode, sha256} (git ls-tree -r)."""
    out = git(["ls-tree", "-r", "-z", ref], repo).stdout
    files: dict[str, Any] = {}
    for rec in out.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, typ, oid = meta.decode().split()
        blob = git(["cat-file", "blob", oid], repo).stdout if typ == "blob" else oid.encode()
        d = sha256_bytes(blob)
        files[path.decode()] = d if mode == "100644" else {"mode": mode, "sha256": d}
    return files


def listing_doc(files: dict) -> dict:
    return {"schema": "docs-matrix.site-listing/v1", "files": files}


def listing_digest(files: dict, prefix: str, root_of_line: bool = False) -> str:
    d = {}
    for p, v in files.items():
        if p.startswith(prefix):
            d[p[len(prefix):]] = v if isinstance(v, str) else v["sha256"]
    return tree_digest_of_files(d, root_of_line)
