"""Reference model of docs-matrix@v1 (issue V1-19).

A small, dependency-free model of the rules of spec/docs-matrix/v1/interfaces.json.
It computes the goldens of the fixtures and is what scripts/spec/check-docs-matrix-fixtures.py
compares them with. An implementation under test must agree with it on every fixture.
Nothing in this file names a product: lines, paths, base URL and channels come from the manifest.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

VERSION_RE = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-(alpha|beta)\.([1-9][0-9]*))?$")
STAMP = "candidate.json"
SHARED_FILES = ("releases.json", ".nojekyll")
REQUIRED_ARCHIVE_FILES = ("index.html", "index.json", "llms.txt", "sitemap.xml", STAMP)
MENU_LABEL = "Releases"
NAV_LABEL = "Documentation releases"
MENU_NOTE = "Each link opens that release line's documentation home; the same page opens there where it exists."
STALE_NOTICE = "This list was complete when this page was built. Open the preview home for the current list."
STALE_ASSET_RE = re.compile(r"docsy|bootstrap|fontawesome|font-awesome", re.I)
STALE_TEXT_RE = re.compile(r"aibox\.toml|\baibox (?:sync|init|apply)\b")
STALE_EXEMPT_PREFIX = "docs/migration/"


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
    if p is None:
        return None
    return p[3] or "stable"


def precedence(v: str):
    p = parse_version(v)
    rank = {"alpha": 0, "beta": 1, None: 2}[p[3]]
    return (p[0], p[1], p[2], rank, p[4])


def candidate_id(version, commit, binaries) -> str:
    return "sha256:" + sha256_hex(canonical({"binaries": binaries, "commit": commit, "version": version}).encode())


def tree_lines(root: Path, exclude_dirs_re=None):
    out = []
    for p in sorted(root.rglob("*"), key=lambda q: q.relative_to(root).as_posix().encode()):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel == STAMP:
            continue
        if exclude_dirs_re and exclude_dirs_re.match(rel.split("/")[0]) and "/" in rel:
            continue
        out.append(f"{sha256_hex(p.read_bytes())}  {rel}\n")
    return out


def tree_digest(root: Path, exclude_dirs_re=None) -> str:
    return sha256_hex("".join(tree_lines(root, exclude_dirs_re)).encode())


def norm_url(u: str) -> str:
    return u if u.endswith("/") else u + "/"


# ---------------------------------------------------------------- manifest semantics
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
        want_url = base + ln["currentPath"]
        if cur["url"] != want_url:
            errs.add("url_mismatch")
        want_label = f"Current: {ln['line']}" if ln["role"] == "stable" else f"{ln['line']} preview"
        if cur["label"] != want_label:
            errs.add("label_mismatch")
        seen_urls.add(cur["url"])
        versions = set()
        for r in ln["releases"]:
            v = r["version"]
            p = parse_version(v)
            if v in versions:
                errs.add("duplicate_version")
            versions.add(v)
            if r["channel"] != channel_of(v):
                errs.add("channel_mismatch")
            if p[0] != int(re.match(r"^v(\d+)", ln["line"])[1]):
                errs.add("version_not_in_line")
            if channel_of(v) not in ln["channels"]:
                errs.add("channel_not_allowed_on_line")
            if r["url"] != base + ln["archivePath"] + v + "/":
                errs.add("url_mismatch")
            if r["url"] in seen_urls:
                errs.add("duplicate_url")
            seen_urls.add(r["url"])
            if r["status"] == "withdrawn" and r["listed"]:
                errs.add("withdrawn_listed")
            if r["identity"] == "legacy" and not (ln["role"] == "stable" or r["status"] == "withdrawn"):
                errs.add("legacy_not_allowed")
            if r["identity"] == "candidate":
                c = r["candidate"]
                if c["candidateId"] != candidate_id(v, c["commit"], c["binaries"]):
                    errs.add("candidate_id_mismatch")
                if [b["target"] for b in c["binaries"]] != sorted({b["target"] for b in c["binaries"]}):
                    errs.add("binaries_unsorted")
        order = [r["version"] for r in ln["releases"] if parse_version(r["version"])]
        if order != sorted(order, key=precedence, reverse=True):
            errs.add("release_order")
        if cur["version"] is not None:
            tgt = [r for r in ln["releases"] if r["version"] == cur["version"]]
            if not tgt or tgt[0]["status"] != "published":
                errs.add("current_unknown_release")
        if ln["role"] == "stable" and cur["version"] is None:
            errs.add("current_unknown_release")
        if ln["role"] == "preview":
            pub = [r["version"] for r in ln["releases"] if r["status"] == "published" and parse_version(r["version"])]
            want = max(pub, key=precedence) if pub else None
            if cur["version"] != want:
                errs.add("preview_current_not_latest")
    if [l["line"] for l in m["lines"]] != sorted((l["line"] for l in m["lines"]), key=lambda s: int(re.match(r"^v(\d+)", s)[1])):
        errs.add("line_order")
    return sorted(errs)


def manifest_text_errors(text: str) -> list[str]:
    return [] if text == canonical_manifest_text(json.loads(text)) else ["not_canonical"]


def migrate_legacy(old, line_config):
    """schemaVersion 1 manifest -> schemaVersion 2. line_config maps a line id to
    {role, currentPath, archivePath, channels}; every old release becomes a legacy entry."""
    lines = []
    for ol in old["lines"]:
        cfg = line_config[ol["line"]]
        rels = []
        for r in ol["releases"]:
            wd = cfg["role"] == "preview"
            rels.append({"version": r["version"], "channel": channel_of(r["version"]), "url": r["url"],
                         "status": "withdrawn" if wd else "published", "listed": not wd, "identity": "legacy"})
        rels.sort(key=lambda r: precedence(r["version"]), reverse=True)
        pub = [r["version"] for r in rels if r["status"] == "published"]
        if cfg["role"] == "stable":
            cur_v = ol["current"]["version"]
        else:
            cur_v = max(pub, key=precedence) if pub else None
        label = f"Current: {ol['line']}" if cfg["role"] == "stable" else f"{ol['line']} preview"
        lines.append({"line": ol["line"], "role": cfg["role"], "currentPath": cfg["currentPath"], "archivePath": cfg["archivePath"],
                      "channels": cfg["channels"], "current": {"label": label, "url": ol["current"]["url"], "version": cur_v}, "releases": rels})
    lines.sort(key=lambda l: int(re.match(r"^v(\d+)", l["line"])[1]))
    return {"schemaVersion": 2, "siteBase": old["siteBase"], "lines": lines}


# ---------------------------------------------------------------- menu
def menu_model(m, active_base: str | None):
    active = norm_url(active_base) if active_base else None
    groups, stale = [], None
    for ln in m["lines"]:
        cur = ln["current"]
        pub = [r for r in ln["releases"] if r["status"] == "published"]
        latest = max((r["version"] for r in pub), key=precedence) if (ln["role"] == "preview" and pub) else None
        if ln["role"] == "stable":
            name = f"Current stable release {ln['line']}, version {cur['version']}"
        elif latest:
            name = f"Preview line {ln['line']}, latest prerelease {latest}"
        else:
            name = f"Preview line {ln['line']}, no prerelease published"
        items = [{
            "kind": "current", "label": cur["label"], "href": cur["url"], "accessibleName": name,
            "current": norm_url(cur["url"]) == active, "badge": None, "latest": False,
            "candidateId": None,
        }]
        for r in ln["releases"]:
            if r["status"] != "published" or not r["listed"]:
                continue
            ch = r["channel"]
            nm = f"{ch.capitalize()} prerelease {r['version']}" if ch != "stable" else f"Archived release {r['version']}"
            is_latest = r["version"] == latest
            if is_latest:
                nm += ", latest prerelease"
            is_active = norm_url(r["url"]) == active
            if is_active:
                stale = STALE_NOTICE
            items.append({
                "kind": "release", "label": r["version"], "href": r["url"], "accessibleName": nm,
                "current": is_active, "badge": ch if ch != "stable" else None, "latest": is_latest,
                "candidateId": r["candidate"]["candidateId"] if r["identity"] == "candidate" else None,
            })
        groups.append({"heading": ln["line"], "items": items})
    return {"note": MENU_NOTE, "staleNotice": stale, "groups": groups}


def render_menu_html(model, manifest_url: str) -> str:
    e = html.escape
    out = ['<details class="release-menu">', f'<summary class="chipbtn target">{MENU_LABEL}</summary>',
           f'<nav aria-label="{NAV_LABEL}">', f'<p class="release-menu__note">{e(model["note"])}</p>']
    if model["staleNotice"]:
        out.append(f'<p class="release-menu__stale">{e(model["staleNotice"])}</p>')
    out.append(f'<ul class="release-menu__list" data-release-manifest="{e(manifest_url)}">')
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
    out += ["</ul>", "</nav>", "</details>"]
    return "\n".join(out) + "\n"


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.canonical = None
        self.meta = {}
        self.refs = []          # (attr value, in_menu)
        self.text = []
        self.notice = None
        self.menu = None        # extracted model
        self.edit = []
        self._nav = False
        self._summary = False
        self._group = None
        self._item = None
        self._h2 = False
        self._cls = None
        self._note = False
        self._stale = False
        self._notice = False
        self._badge = False
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag == "meta" and a.get("name"):
            self.meta[a["name"]] = a.get("content")
        if tag == "aside" and "prerelease-notice" in (a.get("class") or ""):
            self._notice = True
            self.notice = {"channel": a.get("data-channel"), "text": "", "links": []}
        if tag == "nav" and a.get("aria-label") == NAV_LABEL:
            self._nav = True
            self.menu = {"note": None, "staleNotice": None, "groups": []}
        if self._nav:
            c = a.get("class") or ""
            if tag == "p" and "release-menu__note" in c:
                self._note = True
            if tag == "p" and "release-menu__stale" in c:
                self._stale = True
            if tag == "h2":
                self._h2 = True
                self._group = {"heading": "", "items": []}
                self.menu["groups"].append(self._group)
            if tag == "span" and "release-menu__badge" in c:
                self._badge = True
            if tag == "a":
                self._item = {"kind": a.get("data-kind"), "label": "", "href": a.get("href"),
                              "accessibleName": a.get("aria-label"), "current": a.get("aria-current") == "page",
                              "badge": None, "latest": a.get("data-latest") == "true",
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
        if tag == "nav":
            self._nav = False
        if tag in ("h2",):
            self._h2 = False
        if tag == "p":
            self._note = self._stale = False
        if tag == "span":
            self._badge = False
        if tag == "a":
            self._item = None
        if tag == "aside":
            self._notice = False

    def handle_data(self, d):
        if self._skip:
            return
        self.text.append(d)
        if self._notice:
            self.notice["text"] += d
        if self._note:
            self.menu["note"] = (self.menu["note"] or "") + d
        elif self._stale:
            self.menu["staleNotice"] = (self.menu["staleNotice"] or "") + d
        elif self._h2:
            self._group["heading"] += d
        elif self._badge and self._item is not None:
            self._item["badge"] = d
        elif self._item is not None:
            self._item["label"] += d


def parse_page(text: str) -> _Page:
    p = _Page()
    p.feed(text)
    return p


def extract_menu(text: str):
    mn = parse_page(text).menu
    if mn is not None:
        mn["note"] = (mn["note"] or "").strip()
        mn["staleNotice"] = mn["staleNotice"].strip() if mn["staleNotice"] else None
        for g in mn["groups"]:
            g["heading"] = g["heading"].strip()
            for i in g["items"]:
                i["label"] = i["label"].strip()
    return mn


# ---------------------------------------------------------------- navigation
def resolve_nav(entry_url, current_base, page_path, existing, js):
    """href and explanation for one menu entry seen from page_path of the site rooted at current_base."""
    if js and page_path and page_path in existing:
        return {"href": norm_url(entry_url) + page_path, "equivalent": True, "explanation": None}
    expl = None
    if js and page_path:
        expl = "No equivalent page exists there; opening its home page."
    return {"href": entry_url, "equivalent": False, "explanation": expl}


# ---------------------------------------------------------------- notice
def notice_text(version, channel):
    return f"This is the documentation of aibox {version}, an {channel} prerelease. It is not the current product release." \
        if channel == "alpha" else \
        f"This is the documentation of aibox {version}, a {channel} prerelease. It is not the current product release."


# ---------------------------------------------------------------- preservation
def owner(path: str, m):
    """('shared'|'archive'|'current'|'unowned', line, version)."""
    if path in SHARED_FILES:
        return ("shared", None, None)
    for ln in m["lines"]:
        ap = ln["archivePath"]
        if ap and path.startswith(ap):
            seg = path[len(ap):].split("/")[0]
            if VERSION_RE.match(seg) and "/" in path[len(ap):]:
                return ("archive", ln["line"], seg)
    best = None
    for ln in m["lines"]:
        cp = ln["currentPath"]
        if cp and path.startswith(cp) and (best is None or len(cp) > len(best["currentPath"])):
            best = ln
    if best:
        return ("current", best["line"], None)
    if any(ln["archivePath"] and path.startswith(ln["archivePath"]) for ln in m["lines"]):
        return ("unowned", None, None)
    root = [ln for ln in m["lines"] if ln["currentPath"] == ""]
    return ("current", root[0]["line"], None) if root else ("unowned", None, None)


def release_map(m):
    return {(ln["line"], r["version"]): r for ln in m["lines"] for r in ln["releases"]}


def preservation(deploy, before_listing, after_listing, before_m, after_m):
    """Report {verdict, violations[{rule,path}]} for a deploy of deploy['line'] (optionally deploy['version'])."""
    v = set()
    line, ver = deploy["line"], deploy.get("version")
    b, a = before_listing, after_listing
    if after_m["schemaVersion"] < before_m["schemaVersion"]:
        v.add(("manifest_downgrade", "releases.json"))
    existing_archives = {(o[1], o[2]) for p in b for o in [owner(p, before_m)] if o[0] == "archive"}
    for p in sorted(set(b) | set(a)):
        o = owner(p, before_m)
        bd, ad = b.get(p), a.get(p)
        if bd == ad:
            continue
        kind, oline, over = o
        if kind == "shared":
            continue
        if kind == "archive":
            if (oline, over) in existing_archives:
                v.add(("archive_removed" if ad is None else "archive_modified", p))
            elif not (oline == line and over == ver):
                v.add(("path_outside_area", p))
            continue
        if kind == "current":
            if oline != line:
                v.add(("foreign_current_changed", p))
            continue
        v.add(("path_outside_area", p))
    if not any(r == "manifest_downgrade" for r, _ in v):
        bm, am = release_map(before_m), release_map(after_m)
        for key, r in bm.items():
            if key not in am:
                v.add(("manifest_entry_removed", f"releases.json#{key[0]}/{key[1]}"))
                continue
            n = am[key]
            if key[0] != line:
                if n != r:
                    v.add(("manifest_foreign_changed", f"releases.json#{key[0]}/{key[1]}"))
            else:
                if n.get("identity") != r.get("identity") or n.get("candidate") != r.get("candidate") or n["url"] != r["url"]:
                    v.add(("manifest_identity_changed", f"releases.json#{key[0]}/{key[1]}"))
                elif r["status"] == "withdrawn" and n["status"] != "withdrawn":
                    v.add(("manifest_identity_changed", f"releases.json#{key[0]}/{key[1]}"))
        for key in am:
            if key not in bm and key != (line, ver):
                v.add(("manifest_foreign_changed" if key[0] != line else "manifest_unexpected_entry", f"releases.json#{key[0]}/{key[1]}"))
        bl = {l["line"]: l for l in before_m["lines"]}
        for l in after_m["lines"]:
            if l["line"] != line and (l["current"] != bl[l["line"]]["current"] or {k: l[k] for k in l if k not in ("current", "releases")} != {k: bl[l["line"]][k] for k in bl[l["line"]] if k not in ("current", "releases")}):
                v.add(("manifest_foreign_changed", f"releases.json#{l['line']}"))
        # every published entry has its archive, every archive dir has a published or withdrawn entry
        dirs = {(o[1], o[2]) for p in a for o in [owner(p, after_m)] if o[0] == "archive"}
        for key, r in am.items():
            if key not in dirs:
                v.add(("manifest_entry_without_archive", f"releases.json#{key[0]}/{key[1]}"))
        listed = set(am)
        for d in dirs:
            if d not in listed:
                v.add(("archive_not_in_manifest", f"{[l for l in after_m['lines'] if l['line'] == d[0]][0]['archivePath']}{d[1]}/"))
    viol = [{"rule": r, "path": p} for r, p in sorted(v)]
    return {"verdict": "fail" if viol else "pass", "violations": viol}


def apply_ops(listing, ops):
    out = dict(listing)
    for o in ops:
        if o["op"] == "delete":
            out.pop(o["path"], None)
        else:
            out[o["path"]] = o["sha256"]
    return out


# ---------------------------------------------------------------- archive check
def check_archive(root: Path, m, base_url: str, role: str, line: str, version: str | None, docs_prefix_of_base: str):
    """Violations {rule,path} of one archive or preview-root tree against manifest m.

    role: 'archive' or 'preview-root'. base_url is the URL the tree is served at.
    """
    v = set()
    base = norm_url(base_url)
    ln = [l for l in m["lines"] if l["line"] == line][0]
    entry = None
    if role == "archive":
        entry = [r for r in ln["releases"] if r["version"] == version][0]
    else:
        pub = [r for r in ln["releases"] if r["status"] == "published"]
        entry = max(pub, key=lambda r: precedence(r["version"])) if pub else None
    legacy = entry is not None and entry["identity"] == "legacy"
    excl = VERSION_RE if role == "preview-root" else None
    for f in REQUIRED_ARCHIVE_FILES:
        if f == STAMP and legacy:
            continue
        if not (root / f).is_file():
            v.add(("stamp_missing" if f == STAMP else "required_file_missing", f))
    stamp = None
    if (root / STAMP).is_file():
        stamp = json.loads((root / STAMP).read_text())
    if stamp is not None and entry is not None and not legacy:
        c = entry["candidate"]
        if (stamp["baseURL"] != base or stamp["role"] != role or stamp["version"] != entry["version"]
                or stamp["channel"] != entry["channel"] or stamp["commit"] != c["commit"]
                or stamp["binaries"] != c["binaries"] or stamp["candidateId"] != c["candidateId"]):
            v.add(("stamp_manifest_mismatch", STAMP))
        if stamp["candidateId"] != candidate_id(stamp["version"], stamp["commit"], stamp["binaries"]):
            v.add(("candidate_id_mismatch", STAMP))
        dig = tree_digest(root, excl)
        if stamp["treeSha256"] != dig or (role == "archive" and c["docsTreeSha256"] != dig):
            v.add(("tree_digest_mismatch", ""))
    if stamp is not None and entry is None and stamp["candidateId"] is not None:
        v.add(("stamp_manifest_mismatch", STAMP))
    # the manifest entry is the authority for what the pages must say
    cid = entry["candidate"]["candidateId"] if entry and not legacy else None
    commit = entry["candidate"]["commit"] if entry and not legacy else None
    channel = stamp["channel"] if stamp else (entry["channel"] if entry else None)
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if role == "preview-root" and VERSION_RE.match(rel.split("/")[0]) and "/" in rel:
            continue
        data = p.read_text(errors="replace")
        if rel.endswith(".html"):
            pg = parse_page(data)
            want = base + (rel[:-len("index.html")] if rel.endswith("index.html") else rel)
            if pg.canonical != want:
                v.add(("canonical_mismatch", rel))
            if cid and pg.meta.get("aibox-docs-candidate") != cid:
                v.add(("candidate_meta_mismatch", rel))
            if pg.menu is not None:
                pg.menu = extract_menu(data)
            if pg.menu is None:
                v.add(("menu_missing", rel))
            else:
                act = [i for g in pg.menu["groups"] for i in g["items"] if i["current"]]
                ok = len(act) == 1 and norm_url(act[0]["href"]) == base and act[0]["candidateId"] == cid
                if role == "preview-root" and len(act) == 1 and act[0]["kind"] == "current":
                    ok = norm_url(act[0]["href"]) == base
                if not ok:
                    v.add(("menu_active_mismatch", rel))
            if channel in ("alpha", "beta") and role == "archive":
                n = pg.notice
                want_link = [l for l in m["lines"] if l["role"] == "stable"]
                if (not n or n["channel"] != channel or not n["text"].strip().startswith(notice_text(version or stamp["version"], channel))
                        or not (want_link and want_link[0]["current"]["url"] in n["links"])):
                    v.add(("prerelease_notice_missing", rel))
            for ref, in_menu, tag, cls in pg.refs:
                if in_menu or "current-docs-link" in cls:
                    continue
                if ref.startswith(base):
                    tail = ref[len(base):].split("#")[0].split("?")[0]
                    t = root / (tail or "index.html")
                    if tail.endswith("/") or tail == "":
                        t = root / tail / "index.html"
                    if not t.exists():
                        v.add(("asset_unresolved", rel))
                elif ref.startswith("#") or ref.startswith("mailto:"):
                    pass
                elif ref.startswith("https://github.com/"):
                    pass
                else:
                    v.add(("reference_escapes_archive", rel))
                if ln["role"] == "preview" and STALE_ASSET_RE.search(ref):
                    v.add(("stale_asset", rel))
            for e in pg.edit:
                if not (commit and f"/blob/{commit}/" in e):
                    v.add(("edit_link_mismatch", rel))
            if ln["role"] == "preview" and not rel.startswith(STALE_EXEMPT_PREFIX):
                body = "".join(pg.text)
                if STALE_TEXT_RE.search(body):
                    v.add(("stale_claim", rel))
        elif rel in ("sitemap.xml", "llms.txt", "index.json"):
            urls = re.findall(r"https?://[^\s<>\"']+", data)
            for u in urls:
                if not u.startswith(base) and not u.startswith("https://github.com/") and not u.startswith("http://www.sitemaps.org/"):
                    v.add(("url_containment", rel))
        if ln["role"] == "preview" and STALE_ASSET_RE.search(rel):
            v.add(("stale_asset", rel))
    if stamp is not None:
        rn = stamp.get("releaseNotes")
        if rn and not ((root / rn["page"]).is_file() and stamp["version"] in (root / rn["page"]).read_text()):
            v.add(("release_notes_page_missing", rn["page"]))
        for j in stamp["journeys"]:
            pg = root / j["page"]
            if not (pg.is_file() and " ".join(j["command"]) in html.unescape(pg.read_text())):
                v.add(("journey_not_documented", j["page"]))
    return [{"rule": r, "path": p} for r, p in sorted(v)]


def match_candidate(entry, stamp, binary_sha256: str, target: str, version_output: str):
    """Rules broken when a downloaded binary does not belong to the archive of entry."""
    errs = set()
    c = entry["candidate"]
    bn = [b for b in c["binaries"] if b["target"] == target]
    if not bn or bn[0]["sha256"] != binary_sha256:
        errs.add("binary_digest_mismatch")
    if version_output.strip().lstrip("v") != entry["version"].lstrip("v"):
        errs.add("binary_version_mismatch")
    if stamp["candidateId"] != c["candidateId"] or stamp["binaries"] != c["binaries"] or stamp["commit"] != c["commit"]:
        errs.add("stamp_manifest_mismatch")
    return sorted(errs)
