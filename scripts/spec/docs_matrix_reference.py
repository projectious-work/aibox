"""Reference model of docs-matrix@v1 (V1-19).

A small, dependency-free model of the rules of docs/specs/docs-matrix/v1/interfaces.json. It computes the
goldens of the fixtures and is what scripts/spec/check-docs-matrix-fixtures.py compares them with.
Nothing in this file names a product, a site or a theme: lines, paths, base URL and channels come from
the manifest, and every product-specific string (meta names, notices, stale patterns, repository URL)
comes from a site profile that is passed in (schemas/site-profile.schema.json).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

VERSION_RE = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-(alpha|beta)\.([1-9][0-9]*))?$")
STAMP = "candidate.json"
SHARED_FILES = ("releases.json", ".nojekyll", "releases/index.html")
ALLOWED_MODES = ("100644", "100755")
REQUIRED_ARCHIVE_FILES = ("index.html", "index.json", "llms.txt", "sitemap.xml", STAMP)
REQUIRED_EMPTY_FILES = ("index.html", STAMP)
MENU_LABEL = "Releases"
NAV_LABEL = "Documentation releases"
MENU_NOTE = ("Each link opens that release line's documentation home. This list was complete when this page was "
             "built; All releases is always current.")
ALL_LABEL = "All releases"
PREVIEW_DISPLAY = "preview"
ROLE_CHANNELS = {"stable": ["stable"], "preview": ["alpha", "beta"]}
CONTAINED_SUFFIXES = (".xml", ".md", ".txt", ".json")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_manifest_text(m) -> str:
    return json.dumps(m, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def parse_version(v: str):
    m = VERSION_RE.match(v)
    if not m:
        return None
    return int(m[1]), int(m[2]), int(m[3]), m[4], int(m[5]) if m[5] else 0


def channel_of(v: str):
    p = parse_version(v)
    return None if p is None else (p[3] or "stable")


def precedence(v: str):
    p = parse_version(v)
    return (p[0], p[1], p[2], {"alpha": 0, "beta": 1, None: 2}[p[3]], p[4])


def line_number(line: str) -> int:
    return int(re.match(r"^v(\d+)", line)[1])


def candidate_id(version, source_tree, binaries) -> str:
    return "sha256:" + sha256_hex(canonical({"binaries": binaries, "sourceTree": source_tree, "version": version}).encode())


def norm_url(u: str) -> str:
    return u if u.endswith("/") else u + "/"


# ---------------------------------------------------------------- digests
def digest_of(v):
    return v if isinstance(v, str) else v["sha256"]


def mode_of(v):
    return "100644" if isinstance(v, str) else v["mode"]


def digest_lines(items):
    """items: iterable of (relative path, sha256); the text hashed by treeSha256."""
    return "".join(f"{d}  {p}\n" for p, d in sorted(items, key=lambda t: t[0].encode()))


def tree_digest(root: Path, exclude_archives=False) -> str:
    items = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel == STAMP or (exclude_archives and "/" in rel and VERSION_RE.match(rel.split("/")[0])):
            continue
        items.append((rel, sha256_hex(p.read_bytes())))
    return sha256_hex(digest_lines(items).encode())


def listing_tree_digest(listing, prefix: str, exclude_archives=False) -> str:
    items = []
    for path, v in listing.items():
        if not path.startswith(prefix):
            continue
        rel = path[len(prefix):]
        if rel == STAMP or (exclude_archives and "/" in rel and VERSION_RE.match(rel.split("/")[0])):
            continue
        items.append((rel, digest_of(v)))
    return sha256_hex(digest_lines(items).encode())


# ---------------------------------------------------------------- manifest helpers
def entries(line):
    """(entry, shown) for every entry of a line: releases[] are shown, hidden[] are not."""
    return [(r, True) for r in line["releases"]] + [(r, False) for r in line.get("hidden", [])]


def release_map(m):
    return {(ln["line"], r["version"]): (r, shown) for ln in m["lines"] for r, shown in entries(ln)}


def manifest_errors(m) -> list[str]:
    """Codes of the semantic rules the schema cannot express; sorted, unique."""
    errs = set()
    base = m["siteBase"]
    seen_urls, seen_lines = set(), set()
    for ln in m["lines"]:
        if ln["line"] in seen_lines:
            errs.add("duplicate_line")
        seen_lines.add(ln["line"])
        cur = ln["current"]
        if cur["url"] != base + ln["currentPath"]:
            errs.add("url_mismatch")
        want_label = f"Current: {ln['line']}" if ln["role"] == "stable" else f"{ln['line']} preview"
        if cur["label"] != want_label:
            errs.add("label_mismatch")
        seen_urls.add(cur["url"])
        versions = set()
        for r, shown in entries(ln):
            v = r["version"]
            p = parse_version(v)
            if v in versions:
                errs.add("duplicate_version")
            versions.add(v)
            if r["channel"] != channel_of(v):
                errs.add("channel_mismatch")
            if p[0] != line_number(ln["line"]):
                errs.add("version_not_in_line")
            if channel_of(v) not in ln["channels"]:
                errs.add("channel_not_allowed_on_line")
            if r["url"] != base + ln["archivePath"] + v + "/":
                errs.add("url_mismatch")
            if r["url"] in seen_urls:
                errs.add("duplicate_url")
            seen_urls.add(r["url"])
            if shown and r["status"] != "published":
                errs.add("shown_not_published")
            if r["identity"] == "legacy" and not (ln["role"] == "stable" or (not shown and r["status"] == "withdrawn")):
                errs.add("legacy_not_allowed")
            if r["identity"] == "candidate":
                c = r["candidate"]
                if c["candidateId"] != candidate_id(v, c["sourceTree"], c["binaries"]):
                    errs.add("candidate_id_mismatch")
                if [b["target"] for b in c["binaries"]] != sorted({b["target"] for b in c["binaries"]}):
                    errs.add("binaries_unsorted")
        for lst in (ln["releases"], ln.get("hidden", [])):
            order = [r["version"] for r in lst]
            if order != sorted(order, key=precedence, reverse=True):
                errs.add("release_order")
        shown_v = [r["version"] for r in ln["releases"]]
        if cur["release"] is not None and cur["release"] not in shown_v:
            errs.add("current_unknown_release")
        if ln["role"] == "stable" and cur["release"] is None:
            errs.add("current_unknown_release")
        if cur["version"] != (cur["release"] if ln["role"] == "stable" else PREVIEW_DISPLAY):
            errs.add("current_display_mismatch")
        if ln["role"] == "preview":
            want = max(shown_v, key=precedence) if shown_v else None
            if cur["release"] != want:
                errs.add("preview_current_not_latest")
        if sorted(ln["channels"]) != sorted(ROLE_CHANNELS[ln["role"]]):
            errs.add("channels_not_for_role")
    if [l["line"] for l in m["lines"]] != sorted((l["line"] for l in m["lines"]), key=line_number):
        errs.add("line_order")
    return sorted(errs)


def manifest_text_errors(text: str) -> list[str]:
    return [] if text == canonical_manifest_text(json.loads(text)) else ["not_canonical"]


def migrate_legacy(old, line_config, listing):
    """schemaVersion 1 manifest -> schemaVersion 2. Every old release becomes a legacy entry with the
    docsTreeSha256 of its directory in listing; on a preview line it is hidden and withdrawn."""
    lines = []
    for ol in old["lines"]:
        cfg = line_config[ol["line"]]
        shown, hidden = [], []
        for r in ol["releases"]:
            e = {"version": r["version"], "channel": channel_of(r["version"]), "url": r["url"], "status": "published",
                 "identity": "legacy", "docsTreeSha256": listing_tree_digest(listing, r["url"][len(old["siteBase"]):])}
            if cfg["role"] == "preview":
                e["status"] = "withdrawn"
                hidden.append(e)
            else:
                shown.append(e)
        shown.sort(key=lambda r: precedence(r["version"]), reverse=True)
        hidden.sort(key=lambda r: precedence(r["version"]), reverse=True)
        cur_v = ol["current"]["version"] if cfg["role"] == "stable" else (max((r["version"] for r in shown), key=precedence) if shown else None)
        disp = cur_v if cfg["role"] == "stable" else PREVIEW_DISPLAY
        label = f"Current: {ol['line']}" if cfg["role"] == "stable" else f"{ol['line']} preview"
        lines.append({"line": ol["line"], "role": cfg["role"], "currentPath": cfg["currentPath"], "archivePath": cfg["archivePath"],
                      "channels": cfg["channels"], "current": {"label": label, "url": ol["current"]["url"], "version": disp, "release": cur_v},
                      "releases": shown, "hidden": hidden})
    lines.sort(key=lambda l: line_number(l["line"]))
    return {"schemaVersion": 2, "siteBase": old["siteBase"], "lines": lines}


# ---------------------------------------------------------------- menu
def menu_model(m, active_base: str | None):
    active = norm_url(active_base) if active_base else None
    groups = []
    for ln in m["lines"]:
        cur = ln["current"]
        shown = ln["releases"]
        latest = max((r["version"] for r in shown), key=precedence) if (ln["role"] == "preview" and shown) else None
        if ln["role"] == "stable":
            name = f"Current stable release {ln['line']}, version {cur['release']}"
        elif latest:
            name = f"Preview line {ln['line']}, latest prerelease {latest}"
        else:
            name = f"Preview line {ln['line']}, no prerelease published"
        items = [{"kind": "current", "label": cur["label"], "href": cur["url"], "accessibleName": name,
                  "current": norm_url(cur["url"]) == active, "badge": None, "latest": False, "candidateId": None}]
        for r in shown:
            ch = r["channel"]
            nm = f"{ch.capitalize()} prerelease {r['version']}" if ch != "stable" else f"Archived release {r['version']}"
            is_latest = r["version"] == latest
            if is_latest:
                nm += ", latest prerelease"
            items.append({"kind": "release", "label": r["version"], "href": r["url"], "accessibleName": nm,
                          "current": norm_url(r["url"]) == active, "badge": ch if ch != "stable" else None, "latest": is_latest,
                          "candidateId": r["candidate"]["candidateId"] if r["identity"] == "candidate" else None})
        groups.append({"heading": ln["line"], "items": items})
    return {"note": MENU_NOTE, "groups": groups, "allReleases": {"label": ALL_LABEL, "href": m["siteBase"] + "releases/"}}


def render_menu_html(model, manifest_url: str, prof) -> str:
    e = html.escape
    out = ['<details class="release-menu">', f'<summary class="{prof["menu"]["summaryClass"]}">{MENU_LABEL}</summary>',
           f'<nav aria-label="{NAV_LABEL}">', f'<p class="release-menu__note">{e(model["note"])}</p>',
           f'<ul class="release-menu__list" data-release-manifest="{e(manifest_url)}">']
    for g in model["groups"]:
        out.append(f'<li class="release-menu__heading"><h2>{e(g["heading"])}</h2></li>')
        for it in g["items"]:
            a = [f'href="{e(it["href"])}"', f'data-kind="{it["kind"]}"', f'aria-label="{e(it["accessibleName"])}"']
            if it["candidateId"]:
                a.append(f'data-candidate-id="{it["candidateId"]}"')
            if it["latest"]:
                a.append('data-latest="true"')
            if it["current"]:
                a.append('aria-current="page"')
            badge = f' <span class="release-menu__badge">{it["badge"]}</span>' if it["badge"] else ""
            out.append(f'<li><a {" ".join(a)}>{e(it["label"])}{badge}</a></li>')
    al = model["allReleases"]
    out.append(f'<li class="release-menu__all"><a href="{e(al["href"])}" data-kind="all">{e(al["label"])}</a></li>')
    out += ["</ul>", "</nav>", "</details>"]
    return "\n".join(out) + "\n"


def render_releases_page(m) -> str:
    """The shared All releases page: self-contained, no theme, derived from the manifest alone."""
    e = html.escape
    out = ['<!doctype html>', '<html lang="en"><head><meta charset="utf-8">', f"<title>Releases of {e(m['siteBase'])}</title>",
           f'<link rel="canonical" href="{e(m["siteBase"])}releases/"></head><body><main>', "<h1>Releases</h1>"]
    for ln in m["lines"]:
        out.append(f'<section data-line="{ln["line"]}"><h2>{ln["line"]}</h2>')
        out.append(f'<p><a href="{e(ln["current"]["url"])}" data-kind="current">{e(ln["current"]["label"])}</a></p><ul>')
        for r, shown in sorted(entries(ln), key=lambda t: precedence(t[0]["version"]), reverse=True):
            if r["status"] != "published":
                continue
            out.append(f'<li><a href="{e(r["url"])}" data-kind="release">{r["version"]}</a> {r["channel"]}</li>')
        out.append("</ul></section>")
    out.append("</main></body></html>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- page parsing
class _Page(HTMLParser):
    def __init__(self, exempt_attr):
        super().__init__(convert_charrefs=True)
        self.exempt_attr = exempt_attr
        self.canonical = None
        self.meta = {}
        self.refs = []
        self.text = []        # all visible text
        self.code_text = []   # text inside <pre> blocks outside exempt elements
        self.notice = None
        self.menu = None
        self.edit = []
        self._nav = False
        self._group = None
        self._item = None
        self._h2 = False
        self._note = False
        self._notice = False
        self._badge = False
        self._skip = 0
        self._code = 0
        self._stack = []
        self._exempt = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        void = tag in ("meta", "link", "img", "br", "hr", "input")
        if not void:
            ex = self.exempt_attr in a if self.exempt_attr else False
            self._stack.append((tag, ex))
            if ex:
                self._exempt += 1
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "pre":
            self._code += 1
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag == "meta" and a.get("name"):
            self.meta[a["name"]] = a.get("content")
        if tag == "aside" and "prerelease-notice" in (a.get("class") or "") or tag == "aside" and "archive-notice" in (a.get("class") or ""):
            self._notice = True
            self.notice = {"kind": (a.get("class") or ""), "channel": a.get("data-channel"), "text": "", "links": []}
        if tag == "nav" and a.get("aria-label") == NAV_LABEL:
            self._nav = True
            self.menu = {"note": None, "groups": [], "allReleases": None}
        if self._nav:
            c = a.get("class") or ""
            if tag == "p" and "release-menu__note" in c:
                self._note = True
            if tag == "h2":
                self._h2 = True
                self._group = {"heading": "", "items": []}
                self.menu["groups"].append(self._group)
            if tag == "span" and "release-menu__badge" in c:
                self._badge = True
            if tag == "a" and a.get("data-kind") == "all":
                self.menu["allReleases"] = {"label": "", "href": a.get("href")}
                self._item = self.menu["allReleases"]
            elif tag == "a":
                self._item = {"kind": a.get("data-kind"), "label": "", "href": a.get("href"), "accessibleName": a.get("aria-label"),
                              "current": a.get("aria-current") == "page", "badge": None, "latest": a.get("data-latest") == "true",
                              "candidateId": a.get("data-candidate-id")}
                self._group["items"].append(self._item)
        if tag in ("a", "link", "img", "script"):
            if not (tag == "link" and a.get("rel") == "canonical"):
                for k in ("href", "src"):
                    if k in a:
                        self.refs.append((a[k], self._nav, tag, a.get("class") or ""))
        if self._notice and tag == "a":
            self.notice["links"].append(a.get("href"))
        if tag == "a" and "edit-link" in (a.get("class") or ""):
            self.edit.append(a.get("href"))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1
        if tag == "pre":
            self._code -= 1
        while self._stack:
            t, ex = self._stack.pop()
            if ex:
                self._exempt -= 1
            if t == tag:
                break
        if tag == "nav":
            self._nav = False
        if tag == "h2":
            self._h2 = False
        if tag == "p":
            self._note = False
        if tag == "span":
            self._badge = False
        if tag == "a":
            self._item = None
        if tag == "aside":
            self._notice = False

    def handle_data(self, d):
        if self._skip:
            return
        if not self._exempt:
            self.text.append(d)
            if self._code:
                self.code_text.append(d)
        if self._notice:
            self.notice["text"] += d
        if self._note:
            self.menu["note"] = (self.menu["note"] or "") + d
        elif self._h2 and self._nav:
            self._group["heading"] += d
        elif self._badge and self._item is not None:
            self._item["badge"] = d
        elif self._item is not None:
            self._item["label"] += d


def parse_page(text: str, exempt_attr=None) -> _Page:
    p = _Page(exempt_attr)
    p.feed(text)
    return p


def extract_menu(text: str):
    mn = parse_page(text).menu
    if mn is not None:
        mn["note"] = (mn["note"] or "").strip()
        for g in mn["groups"]:
            g["heading"] = g["heading"].strip()
            for i in g["items"]:
                i["label"] = i["label"].strip()
        if mn["allReleases"]:
            mn["allReleases"]["label"] = mn["allReleases"]["label"].strip()
    return mn


# ---------------------------------------------------------------- navigation
def resolve_nav(entry_url, current_base, page_path, existing, js):
    if js and page_path and page_path in existing:
        return {"href": norm_url(entry_url) + page_path, "equivalent": True, "explanation": None}
    expl = "No equivalent page exists there; opening its home page." if (js and page_path) else None
    return {"href": entry_url, "equivalent": False, "explanation": expl}


# ---------------------------------------------------------------- notices
def notice_text(prof, version, channel):
    if channel in ("alpha", "beta"):
        t = prof["notices"][channel]
    else:
        t = prof["notices"]["archived"]
    return t.format(product=prof["product"], version=version)


# ---------------------------------------------------------------- areas and guard
def owner(path: str, m):
    """('shared'|'archive'|'current'|'unowned', line, version)."""
    if path in SHARED_FILES:
        return ("shared", None, None)
    for ln in m["lines"]:
        ap = ln["archivePath"]
        if path.startswith(ap):
            rest = path[len(ap):]
            seg = rest.split("/")[0]
            if VERSION_RE.match(seg) and "/" in rest:
                return ("archive", ln["line"], seg)
    best = None
    for ln in m["lines"]:
        cp = ln["currentPath"]
        if cp and path.startswith(cp) and (best is None or len(cp) > len(best["currentPath"])):
            best = ln
    if best:
        return ("current", best["line"], None)
    if any(path.startswith(ln["archivePath"]) for ln in m["lines"]):
        return ("unowned", None, None)
    root = [ln for ln in m["lines"] if ln["currentPath"] == ""]
    return ("current", root[0]["line"], None) if root else ("unowned", None, None)


IDENTITY_KEYS = ("identity", "candidate", "docsTreeSha256", "url")
LINE_SETTINGS = ("role", "currentPath", "archivePath", "channels")


def _keys(o, req, opt=()):
    return isinstance(o, dict) and set(req) <= set(o) <= set(req) | set(opt)


def shape_ok(m) -> bool:
    """Structural check of a schema version 2 manifest (what release-manifest.schema.json requires)."""
    if not _keys(m, ("schemaVersion", "siteBase", "lines")) or m["schemaVersion"] != 2 or not isinstance(m["lines"], list) or not m["lines"]:
        return False
    for ln in m["lines"]:
        if not _keys(ln, ("line", "role", "currentPath", "archivePath", "channels", "current", "releases", "hidden")):
            return False
        if not _keys(ln["current"], ("label", "url", "version", "release")):
            return False
        for r, _ in entries(ln):
            if not _keys(r, ("version", "channel", "url", "status", "identity", "docsTreeSha256"), ("candidate",)):
                return False
            if (r["identity"] == "candidate") != ("candidate" in r):
                return False
            if "candidate" in r and not _keys(r["candidate"], ("candidateId", "sourceTree", "binaries")):
                return False
    return True


def preservation(deploy, before_l, after_l, before_m, after_m, line_config=None):
    """Report {verdict, violations[{rule,path}]} for a deployment of deploy['line'].

    deploy: {line, version|None, migrate: bool}. before_l/after_l: listings (path -> sha256 or {sha256, mode}).
    Any exception is a violation manifest_invalid: the guard fails closed."""
    try:
        v = _preservation(deploy, before_l, after_l, before_m, after_m, line_config)
    except Exception:
        v = {("manifest_invalid", "releases.json")}
    viol = [{"rule": r, "path": p} for r, p in sorted(v)]
    return {"verdict": "fail" if viol else "pass", "violations": viol}


def releases_page_digest(m) -> str:
    return sha256_hex(render_releases_page(m).encode())


def _preservation(deploy, b, a, before_m, after_m, line_config):
    v = set()
    line, ver, migrate = deploy["line"], deploy.get("version"), deploy.get("migrate", False)
    bv, av = before_m.get("schemaVersion"), after_m.get("schemaVersion")
    if bv not in (1, 2) or av not in (1, 2):
        return {("manifest_invalid", "releases.json")}
    if bv == 2 and not shape_ok(before_m):
        return {("manifest_invalid", "releases.json")}
    if av < bv:
        return {("manifest_downgrade", "releases.json")}
    if av == 2 and not shape_ok(after_m):
        return {("manifest_invalid", "releases.json")}
    before_eff = before_m
    if bv == 1:
        before_eff = migrate_legacy(before_m, line_config, b)
        if not migrate:
            v.add(("migration_required", "releases.json"))
        elif canonical_manifest_text(after_m) != canonical_manifest_text(before_eff):
            v.add(("migration_mismatch", "releases.json"))
    elif migrate:
        v.add(("migration_required", "releases.json"))
    errs = manifest_errors(after_m) if av == 2 else []
    if errs:
        v.add(("manifest_invalid", "releases.json"))
    for p, val in a.items():
        if mode_of(val) not in ALLOWED_MODES:
            v.add(("path_mode_forbidden", p))
    existing_archives = {(o[1], o[2]) for p in b for o in [owner(p, before_eff)] if o[0] == "archive"}
    for p in sorted(set(b) | set(a)):
        bd, ad = b.get(p), a.get(p)
        if bd == ad:
            continue
        kind, oline, over = owner(p, before_eff)
        if kind == "shared":
            continue
        if kind == "archive":
            if (oline, over) in existing_archives:
                v.add(("archive_removed" if ad is None else "archive_modified", p))
            elif not (oline == line and over == ver):
                v.add(("path_outside_area", p))
        elif kind == "current":
            if oline != line:
                v.add(("foreign_current_changed", p))
        else:
            v.add(("path_outside_area", p))
    if av != 2:
        return v
    if releases_page_digest(after_m) != digest_of(a.get("releases/index.html", "")):
        v.add(("releases_page_mismatch", "releases/index.html"))
    if migrate:
        return v
    # settings
    if after_m["siteBase"] != before_eff["siteBase"] or [l["line"] for l in after_m["lines"]] != [l["line"] for l in before_eff["lines"]]:
        v.add(("manifest_settings_changed", "releases.json#settings"))
    al = {l["line"]: l for l in after_m["lines"]}
    for bl in before_eff["lines"]:
        if bl["line"] not in al:
            continue
        nl = al[bl["line"]]
        same = all(nl[k] == bl[k] for k in LINE_SETTINGS) and nl["current"]["label"] == bl["current"]["label"] and nl["current"]["url"] == bl["current"]["url"]
        if bl["line"] == line:
            if not same:
                v.add(("manifest_settings_changed", f"releases.json#{bl['line']}"))
        elif not same or nl["current"] != bl["current"]:
            v.add(("manifest_foreign_changed", f"releases.json#{bl['line']}"))
    bm, am = release_map(before_eff), release_map(after_m)
    for key, (r, shown) in bm.items():
        path = f"releases.json#{key[0]}/{key[1]}"
        if key not in am:
            v.add(("manifest_entry_removed", path))
            continue
        n, nshown = am[key]
        if key[0] != line:
            if n != r or nshown != shown:
                v.add(("manifest_foreign_changed", path))
        elif any(n.get(k) != r.get(k) for k in IDENTITY_KEYS):
            v.add(("manifest_identity_changed", path))
        elif (n["channel"], n["version"]) != (r["channel"], r["version"]):
            v.add(("manifest_entry_changed", path))
        elif (n["status"], nshown) != (r["status"], shown):
            allowed = (shown and not nshown) or (not shown and not nshown and r["status"] == "published" and n["status"] == "withdrawn")
            if not allowed:
                v.add(("manifest_entry_changed", path))
    for key, (n, nshown) in am.items():
        if key in bm:
            continue
        path = f"releases.json#{key[0]}/{key[1]}"
        if key[0] != line:
            v.add(("manifest_foreign_changed", path))
        elif key[1] != ver or n["identity"] != "candidate" or not nshown or n["status"] != "published":
            v.add(("manifest_unexpected_entry", path))
    dirs = {(o[1], o[2]) for p in a for o in [owner(p, after_m)] if o[0] == "archive"}
    for key in am:
        if key not in dirs:
            v.add(("manifest_entry_without_archive", f"releases.json#{key[0]}/{key[1]}"))
    for d in dirs:
        if d not in am:
            ap = [l for l in after_m["lines"] if l["line"] == d[0]][0]["archivePath"]
            v.add(("archive_not_in_manifest", f"{ap}{d[1]}/"))
    if ver is not None and (line, ver) in am and (line, ver) not in bm:
        n = am[(line, ver)][0]
        ap = [l for l in after_m["lines"] if l["line"] == line][0]["archivePath"]
        if any(p.startswith(f"{ap}{ver}/") for p in a) and n["docsTreeSha256"] != listing_tree_digest(a, f"{ap}{ver}/"):
            v.add(("archive_digest_mismatch", f"{ap}{ver}/"))
    return v


def audit(listing, m):
    """Re-verify every archive of a published site: digests, entries and directories, modes."""
    v = set()
    for p, val in listing.items():
        if mode_of(val) not in ALLOWED_MODES:
            v.add(("path_mode_forbidden", p))
    if releases_page_digest(m) != digest_of(listing.get("releases/index.html", "")):
        v.add(("releases_page_mismatch", "releases/index.html"))
    dirs = {(o[1], o[2]) for p in listing for o in [owner(p, m)] if o[0] == "archive"}
    am = release_map(m)
    for (ln, ver), (r, shown) in am.items():
        ap = [l for l in m["lines"] if l["line"] == ln][0]["archivePath"]
        if (ln, ver) not in dirs:
            v.add(("manifest_entry_without_archive", f"releases.json#{ln}/{ver}"))
        elif r["docsTreeSha256"] != listing_tree_digest(listing, f"{ap}{ver}/"):
            v.add(("archive_digest_mismatch", f"{ap}{ver}/"))
    for d in dirs:
        if d not in am:
            ap = [l for l in m["lines"] if l["line"] == d[0]][0]["archivePath"]
            v.add(("archive_not_in_manifest", f"{ap}{d[1]}/"))
    viol = [{"rule": r, "path": p} for r, p in sorted(v)]
    return {"verdict": "fail" if viol else "pass", "violations": viol}


def apply_ops(listing, ops):
    out = dict(listing)
    for o in ops:
        if o["op"] == "delete":
            out.pop(o["path"], None)
        else:
            out[o["path"]] = o["value"] if "value" in o else o["sha256"]
    return out


# ---------------------------------------------------------------- archive check
def check_archive(root: Path, m, base_url: str, role: str, line: str, version: str | None, prof, repo: Path | None = None):
    """Violations {rule,path} of one archive or preview-root tree against manifest m."""
    v = set()
    base = norm_url(base_url)
    bpath = urlsplit(base).path
    ln = [l for l in m["lines"] if l["line"] == line][0]
    stable = [l for l in m["lines"] if l["role"] == "stable"]
    if role == "archive":
        entry = [r for r, _ in entries(ln) if r["version"] == version][0]
    else:
        entry = max(ln["releases"], key=lambda r: precedence(r["version"])) if ln["releases"] else None
    legacy = entry is not None and entry["identity"] == "legacy"
    empty = entry is None
    req = REQUIRED_EMPTY_FILES if empty else REQUIRED_ARCHIVE_FILES
    for f in req:
        if f == STAMP and legacy:
            continue
        if not (root / f).is_file():
            v.add(("stamp_missing" if f == STAMP else "required_file_missing", f))
    stamp = json.loads((root / STAMP).read_text()) if (root / STAMP).is_file() else None
    cand = entry["candidate"] if entry and not legacy else None
    if stamp is not None and cand:
        if (stamp["baseURL"] != base or stamp["role"] != role or stamp["version"] != entry["version"] or stamp["channel"] != entry["channel"]
                or stamp["sourceTree"] != cand["sourceTree"] or stamp["binaries"] != cand["binaries"] or stamp["candidateId"] != cand["candidateId"]):
            v.add(("stamp_manifest_mismatch", STAMP))
        if stamp["candidateId"] is not None and stamp["candidateId"] != candidate_id(stamp["version"], stamp["sourceTree"], stamp["binaries"]):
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
    mp = prof["metaPrefix"]
    st = prof["stale"]
    stale_on = ln["role"] == "preview"
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if role == "preview-root" and VERSION_RE.match(rel.split("/")[0]) and "/" in rel:
            continue
        data = p.read_text(errors="replace")
        if rel.endswith(".html"):
            pg = parse_page(data, st["exemptAttribute"])
            dirrel = rel[:-len("index.html")] if rel.endswith("index.html") else rel
            page_url = base + dirrel
            if pg.canonical != page_url:
                v.add(("canonical_mismatch", rel))
            if cid and (pg.meta.get(f"{mp}-candidate") != cid or pg.meta.get(f"{mp}-version") != version_v):
                v.add(("candidate_meta_mismatch", rel))
            menu = extract_menu(data) if pg.menu is not None else None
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
                want = notice_text(prof, version_v, channel)
                cur = stable[0]["current"]["url"] if stable else None
                if (not n or not n["text"].strip().startswith(want)
                        or (channel in ("alpha", "beta") and n["channel"] != channel) or not (cur and cur in n["links"])):
                    v.add(("prerelease_notice_missing" if channel in ("alpha", "beta") else "archive_notice_missing", rel))
            for ref, in_menu, tag, cls in pg.refs:
                if in_menu or "current-docs-link" in cls or ref.startswith("#") or ref.startswith("mailto:"):
                    continue
                if stale_on and re.search(st["assetPattern"], ref, re.I):
                    v.add(("stale_asset", rel))
                full = urlsplit(urljoin(page_url, ref))
                b = urlsplit(base)
                if full.netloc == b.netloc and full.scheme == b.scheme:
                    if full.path.startswith(bpath):
                        tail = full.path[len(bpath):]
                        t = root / tail
                        ok = (t.is_file() if tail and not tail.endswith("/") else (root / tail / "index.html").is_file())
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
            exempt = any(rel.startswith(x) for x in st["exemptPagePrefixes"])
            if stale_on and not exempt and re.search(st["textPattern"], "\n".join(pg.code_text)):
                v.add(("stale_claim", rel))
        if rel.endswith(CONTAINED_SUFFIXES) or rel == "robots.txt":
            for u in re.findall(r"https?://[^\s<>\"')\]]+", data):
                if not (u.startswith(base) or u.startswith(prof["repositoryURL"] + "/") or u.startswith("http://www.sitemaps.org/")):
                    v.add(("url_containment", rel))
        if stale_on and re.search(st["assetPattern"], rel, re.I):
            v.add(("stale_asset", rel))
    if stamp is not None and cand:
        rn = stamp.get("releaseNotes")
        if rn:
            if not ((root / rn["page"]).is_file() and stamp["version"] in (root / rn["page"]).read_text()):
                v.add(("release_notes_page_missing", rn["page"]))
            if repo is not None:
                f = repo / rn["file"]
                if not f.is_file() or sha256_hex(f.read_bytes()) != rn["sha256"]:
                    v.add(("release_notes_digest_mismatch", rn["file"]))
        for j in stamp["journeys"]:
            pg = root / j["page"]
            if not (pg.is_file() and " ".join(j["command"]) in html.unescape(pg.read_text())):
                v.add(("journey_not_documented", j["page"]))
    return [{"rule": r, "path": p} for r, p in sorted(v)]


def match_candidate(entry, stamp, binary_sha256: str, target: str, version_output: str | None):
    """Rules broken (and checks left unchecked) when a downloaded binary is offered for the archive of entry.
    Never executes the binary: the caller supplies its version output, or None."""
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
