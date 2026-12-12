"""Rules of docs-matrix@v1 that need no file system: versions, identity, manifests, menu, pages, navigation.

Nothing here names a product, a site or a theme. Lines, paths, the site base and the channels come from
the manifest; every product string (meta names, notices, summary class) comes from a site profile.
"""
from __future__ import annotations

import hashlib
import html
import json
import re

VERSION_RE = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-(alpha|beta)\.([1-9][0-9]*))?$")
STAMP = "candidate.json"
SHARED_FILES = ("releases.json", ".nojekyll", "releases/index.html")
MODES_ALLOWED = ("100644", "100755")
MENU_LABEL = "Releases"
NAV_LABEL = "Documentation releases"
MENU_NOTE = ("Each link opens that release line's documentation home. This list was complete when this page was "
             "built; All releases is always current.")
ALL_LABEL = "All releases"
PREVIEW_DISPLAY = "preview"
ROLE_CHANNELS = {"stable": ["stable"], "preview": ["alpha", "beta"]}
NAV_EXPLANATION = "No equivalent page exists there; opening its home page."
EMPTY_SENTENCE = "No prerelease has been published yet."
SCHEMA_VERSION = 2


class DocsMatrixError(Exception):
    """A usage or input error: the command exits 2."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(obj) -> str:
    """Keys sorted, no whitespace, no ASCII escaping: the text hashed by candidateId."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_manifest_text(manifest) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- versions
def parse_version(v):
    """(major, minor, patch, channel-or-None, n) or None when v is not a version of this contract."""
    if not isinstance(v, str):
        return None
    m = VERSION_RE.match(v)
    if not m:
        return None
    return int(m[1]), int(m[2]), int(m[3]), m[4], int(m[5]) if m[5] else 0


def channel_of(v: str):
    p = parse_version(v)
    return None if p is None else (p[3] or "stable")


def precedence(v: str):
    p = parse_version(v)
    return p[0], p[1], p[2], {"alpha": 0, "beta": 1, None: 2}[p[3]], p[4]


def line_number(line: str) -> int:
    return int(re.match(r"^v(\d+)", line)[1])


def line_of(v: str):
    p = parse_version(v)
    return None if p is None else f"v{p[0]}.x"


def candidate_id(version, source_tree, binaries) -> str:
    return "sha256:" + sha256_hex(canonical_json({"binaries": binaries, "sourceTree": source_tree, "version": version}).encode())


def norm_url(u: str) -> str:
    return u if u.endswith("/") else u + "/"


# ---------------------------------------------------------------- tree digests
def digest_of(v):
    return v if isinstance(v, str) else v["sha256"]


def mode_of(v):
    return "100644" if isinstance(v, str) else v["mode"]


def digest_text(items) -> str:
    """The text hashed by treeSha256: '<sha256>  <path>\\n' per file, sorted by the UTF-8 bytes of the path."""
    return "".join(f"{d}  {p}\n" for p, d in sorted(items, key=lambda t: t[0].encode()))


def is_archive_member(rel: str) -> bool:
    """A path below an archive directory (a version-named first segment with content below it)."""
    return "/" in rel and VERSION_RE.match(rel.split("/")[0]) is not None


def digest_items(items, exclude_archives=False) -> str:
    keep = [(p, d) for p, d in items if p != STAMP and not (exclude_archives and is_archive_member(p))]
    return sha256_hex(digest_text(keep).encode())


def listing_tree_digest(listing, prefix: str, exclude_archives=False) -> str:
    return digest_items([(p[len(prefix):], digest_of(v)) for p, v in listing.items() if p.startswith(prefix)], exclude_archives)


# ---------------------------------------------------------------- manifest helpers
def entries(line):
    """(entry, shown) of every entry of a line: releases[] are shown, hidden[] are not."""
    return [(r, True) for r in line["releases"]] + [(r, False) for r in line.get("hidden", [])]


def release_map(m):
    return {(ln["line"], r["version"]): (r, shown) for ln in m["lines"] for r, shown in entries(ln)}


def find_line(m, line: str):
    for ln in m["lines"]:
        if ln["line"] == line:
            return ln
    raise DocsMatrixError(f"the manifest has no line {line}")


def newest(releases):
    return max(releases, key=lambda r: precedence(r["version"])) if releases else None


def manifest_errors(m) -> list[str]:
    """Codes of the semantic rules the schema cannot express; sorted, unique. Needs a schema-valid manifest."""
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
            if v in versions:
                errs.add("duplicate_version")
            versions.add(v)
            if r["channel"] != channel_of(v):
                errs.add("channel_mismatch")
            if parse_version(v)[0] != line_number(ln["line"]):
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
                targets = [b["target"] for b in c["binaries"]]
                if targets != sorted(set(targets)):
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
    if [ln["line"] for ln in m["lines"]] != sorted((ln["line"] for ln in m["lines"]), key=line_number):
        errs.add("line_order")
    return sorted(errs)


def manifest_text_errors(text: str) -> list[str]:
    try:
        return [] if text == canonical_manifest_text(json.loads(text)) else ["not_canonical"]
    except ValueError:
        return ["not_canonical"]


def line_label(line: str, role: str) -> str:
    return f"Current: {line}" if role == "stable" else f"{line} preview"


def migrate_legacy(old, line_config, listing):
    """schemaVersion 1 manifest -> schemaVersion 2. Every old release becomes a legacy entry with the digest of
    its directory in the listing; on a preview line it is hidden and withdrawn (owner question Q7)."""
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
        if cfg["role"] == "stable":
            cur_v = ol["current"]["version"]
        else:
            cur_v = max((r["version"] for r in shown), key=precedence) if shown else None
        lines.append({"line": ol["line"], "role": cfg["role"], "currentPath": cfg["currentPath"], "archivePath": cfg["archivePath"],
                      "channels": cfg["channels"],
                      "current": {"label": line_label(ol["line"], cfg["role"]), "url": ol["current"]["url"],
                                  "version": cur_v if cfg["role"] == "stable" else PREVIEW_DISPLAY, "release": cur_v},
                      "releases": shown, "hidden": hidden})
    lines.sort(key=lambda ln: line_number(ln["line"]))
    return {"schemaVersion": SCHEMA_VERSION, "siteBase": old["siteBase"], "lines": lines}


# ---------------------------------------------------------------- manifest changes of a deployment
def _sorted_desc(lst):
    lst.sort(key=lambda r: precedence(r["version"]), reverse=True)


def _set_current(ln, release_version):
    ln["current"]["release"] = release_version
    ln["current"]["version"] = release_version if ln["role"] == "stable" else PREVIEW_DISPLAY


def next_manifest(previous, record, docs_tree_sha256: str):
    """The manifest after adding the release of a candidate record: a new shown, published entry of identity candidate.
    The pointer of the line moves when the release is newer than every shown one (a backfill leaves it)."""
    m = json.loads(json.dumps(previous))
    ln = find_line(m, record["line"])
    v = record["version"]
    if any(r["version"] == v for r, _ in entries(ln)):
        raise DocsMatrixError(f"{v} already has an entry in {ln['line']}")
    entry = {"version": v, "channel": channel_of(v), "url": m["siteBase"] + ln["archivePath"] + v + "/",
             "status": "published", "identity": "candidate", "docsTreeSha256": docs_tree_sha256,
             "candidate": {"candidateId": candidate_id(v, record["sourceTree"], record["binaries"]),
                           "sourceTree": record["sourceTree"], "binaries": record["binaries"]}}
    top = newest(ln["releases"])
    ln["releases"].append(entry)
    _sorted_desc(ln["releases"])
    if top is None or precedence(v) > precedence(top["version"]):
        _set_current(ln, v)
    return m


def hide_release(previous, line: str, version: str, status: str):
    """Move an entry to hidden[] with status 'published' (unlist) or 'withdrawn'. Returns (manifest, changed)."""
    m = json.loads(json.dumps(previous))
    ln = find_line(m, line)
    shown = [r for r in ln["releases"] if r["version"] == version]
    hid = [r for r in ln["hidden"] if r["version"] == version]
    if not shown and not hid:
        raise DocsMatrixError(f"{line} has no entry for {version}")
    if shown:
        e = shown[0]
        ln["releases"].remove(e)
        e["status"] = status
        ln["hidden"].append(e)
        _sorted_desc(ln["hidden"])
    else:
        e = hid[0]
        if e["status"] == status:
            return m, False
        if e["status"] == "withdrawn":
            raise DocsMatrixError(f"{version} is withdrawn and cannot be unlisted: a withdrawn entry never goes back")
        e["status"] = status
    top = newest(ln["releases"])
    if ln["role"] == "stable":
        if top is None:
            raise DocsMatrixError(f"{line} would have no current release")
        if ln["current"]["release"] not in [r["version"] for r in ln["releases"]]:
            _set_current(ln, top["version"])
    else:
        _set_current(ln, top["version"] if top else None)
    return m, True


# ---------------------------------------------------------------- menu
def menu_model(m, active_base):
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


def render_menu_html(model, manifest_url: str, profile) -> str:
    e = html.escape
    out = ['<details class="release-menu">', f'<summary class="{profile["menu"]["summaryClass"]}">{MENU_LABEL}</summary>',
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
    """The shared All releases page: self-contained, no theme, derived from the manifest alone (no profile)."""
    e = html.escape
    out = ["<!doctype html>", '<html lang="en"><head><meta charset="utf-8">', f"<title>Releases of {e(m['siteBase'])}</title>",
           f'<link rel="canonical" href="{e(m["siteBase"])}releases/"></head><body><main>', "<h1>Releases</h1>"]
    for ln in m["lines"]:
        out.append(f'<section data-line="{ln["line"]}"><h2>{ln["line"]}</h2>')
        out.append(f'<p><a href="{e(ln["current"]["url"])}" data-kind="current">{e(ln["current"]["label"])}</a></p><ul>')
        for r, _ in sorted(entries(ln), key=lambda t: precedence(t[0]["version"]), reverse=True):
            if r["status"] != "published":
                continue
            out.append(f'<li><a href="{e(r["url"])}" data-kind="release">{r["version"]}</a> {r["channel"]}</li>')
        out.append("</ul></section>")
    out.append("</main></body></html>")
    return "\n".join(out) + "\n"


def releases_page_digest(m) -> str:
    return sha256_hex(render_releases_page(m).encode())


# ---------------------------------------------------------------- navigation and notices
def resolve_nav(entry_url: str, page_path: str, existing, javascript: bool):
    if javascript and page_path and page_path in existing:
        return {"href": norm_url(entry_url) + page_path, "equivalent": True, "explanation": None}
    explanation = NAV_EXPLANATION if (javascript and page_path) else None
    return {"href": entry_url, "equivalent": False, "explanation": explanation}


def notice_text(profile, version, channel) -> str:
    key = channel if channel in ("alpha", "beta") else "archived"
    return profile["notices"][key].format(product=profile["product"], version=version)


def empty_preview_page(manifest, profile, base_url: str) -> str:
    """index.html of the empty-state preview root: the menu, the canonical link and one sentence."""
    model = menu_model(manifest, base_url)
    menu = render_menu_html(model, manifest["siteBase"] + "releases.json", profile)
    e = html.escape
    return ("<!doctype html>\n"
            '<html lang="en"><head><meta charset="utf-8">\n'
            f"<title>{e(profile['product'])} preview</title>\n"
            f'<link rel="canonical" href="{e(norm_url(base_url))}"></head><body>\n'
            f"{menu}\n"
            f"<main><h1>{e(profile['product'])} preview</h1><p>{EMPTY_SENTENCE}</p></main></body></html>\n")
