"""The preservation guard: ownership of every path of the publication branch, the manifest rules and the audit.

Generic: the areas are derived from the manifest. It fails closed: a manifest of an unknown shape, a schema
failure or any exception while evaluating gives verdict fail with manifest_invalid only.
"""
from __future__ import annotations

from . import core
from .core import MODES_ALLOWED, SHARED_FILES, VERSION_RE, digest_of, entries, listing_tree_digest, mode_of, release_map
from .schemas import schema_errors

IDENTITY_KEYS = ("identity", "candidate", "docsTreeSha256", "url")
LINE_SETTINGS = ("role", "currentPath", "archivePath", "channels")
MANIFEST_PATH = "releases.json"


def owner(path: str, m):
    """('shared'|'archive'|'current'|'unowned', line, version) by site.areas.rule."""
    if path in SHARED_FILES:
        return "shared", None, None
    for ln in m["lines"]:
        ap = ln["archivePath"]
        if path.startswith(ap):
            rest = path[len(ap):]
            seg = rest.split("/")[0]
            if VERSION_RE.match(seg) and "/" in rest:
                return "archive", ln["line"], seg
    best = None
    for ln in m["lines"]:
        cp = ln["currentPath"]
        if cp and path.startswith(cp) and (best is None or len(cp) > len(best["currentPath"])):
            best = ln
    if best:
        return "current", best["line"], None
    if any(path.startswith(ln["archivePath"]) for ln in m["lines"]):
        return "unowned", None, None
    root = [ln for ln in m["lines"] if ln["currentPath"] == ""]
    return ("current", root[0]["line"], None) if root else ("unowned", None, None)


def shape_valid(m) -> bool:
    """A schema version 2 manifest that satisfies release-manifest.schema.json."""
    return isinstance(m, dict) and m.get("schemaVersion") == core.SCHEMA_VERSION and not schema_errors("release-manifest", m)


def _violations(violations):
    return [{"rule": r, "path": p} for r, p in sorted(violations)]


def preservation(deploy, before_l, after_l, before_m, after_m, line_config=None):
    """Report {verdict, violations[{rule,path}]} for a deployment. deploy: {line, version|None, migrate}.

    before_l/after_l: listings (path -> sha256 or {mode, sha256}). Any exception becomes manifest_invalid."""
    try:
        found = _preservation(deploy, before_l, after_l, before_m, after_m, line_config)
    except Exception:  # noqa: BLE001 - the guard never reports a pass after an internal error
        found = {("manifest_invalid", MANIFEST_PATH)}
    out = _violations(found)
    return {"verdict": "fail" if out else "pass", "violations": out}


def _preservation(deploy, b, a, before_m, after_m, line_config):
    v = set()
    line, ver, migrate = deploy["line"], deploy.get("version"), deploy.get("migrate", False)
    bv, av = before_m.get("schemaVersion"), after_m.get("schemaVersion")
    if bv not in (1, 2) or av not in (1, 2):
        return {("manifest_invalid", MANIFEST_PATH)}
    if bv == 2 and not shape_valid(before_m):
        return {("manifest_invalid", MANIFEST_PATH)}
    if av < bv:
        return {("manifest_downgrade", MANIFEST_PATH)}
    if av == 2 and not shape_valid(after_m):
        return {("manifest_invalid", MANIFEST_PATH)}
    before_eff = before_m
    if bv == 1:
        before_eff = core.migrate_legacy(before_m, line_config, b)
        if not migrate:
            v.add(("migration_required", MANIFEST_PATH))
        elif core.canonical_manifest_text(after_m) != core.canonical_manifest_text(before_eff):
            v.add(("migration_mismatch", MANIFEST_PATH))
    elif migrate:
        v.add(("migration_required", MANIFEST_PATH))
    if av == 2 and core.manifest_errors(after_m):
        v.add(("manifest_invalid", MANIFEST_PATH))
    for p, val in a.items():
        if mode_of(val) not in MODES_ALLOWED:
            v.add(("path_mode_forbidden", p))
    existing = {(o[1], o[2]) for p in b for o in [owner(p, before_eff)] if o[0] == "archive"}
    for p in sorted(set(b) | set(a)):
        bd, ad = b.get(p), a.get(p)
        if bd == ad:
            continue
        kind, oline, over = owner(p, before_eff)
        if kind == "shared":
            continue
        if kind == "archive":
            if (oline, over) in existing:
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
    if core.releases_page_digest(after_m) != digest_of(a.get("releases/index.html", "")):
        v.add(("releases_page_mismatch", "releases/index.html"))
    if migrate:
        return v
    _manifest_rules(v, line, ver, before_eff, after_m, a)
    return v


def _manifest_rules(v, line, ver, before_eff, after_m, a):
    if after_m["siteBase"] != before_eff["siteBase"] or [x["line"] for x in after_m["lines"]] != [x["line"] for x in before_eff["lines"]]:
        v.add(("manifest_settings_changed", f"{MANIFEST_PATH}#settings"))
    after_lines = {x["line"]: x for x in after_m["lines"]}
    for bl in before_eff["lines"]:
        nl = after_lines.get(bl["line"])
        if nl is None:
            continue
        same = (all(nl[k] == bl[k] for k in LINE_SETTINGS) and nl["current"]["label"] == bl["current"]["label"]
                and nl["current"]["url"] == bl["current"]["url"])
        if bl["line"] == line:
            if not same:
                v.add(("manifest_settings_changed", f"{MANIFEST_PATH}#{bl['line']}"))
        elif not same or nl["current"] != bl["current"]:
            v.add(("manifest_foreign_changed", f"{MANIFEST_PATH}#{bl['line']}"))
    bm, am = release_map(before_eff), release_map(after_m)
    for key, (r, shown) in bm.items():
        path = f"{MANIFEST_PATH}#{key[0]}/{key[1]}"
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
            unlisting = shown and not nshown
            withdrawing_hidden = (not shown) and (not nshown) and r["status"] == "published" and n["status"] == "withdrawn"
            if not (unlisting or withdrawing_hidden):
                v.add(("manifest_entry_changed", path))
    for key, (n, nshown) in am.items():
        if key in bm:
            continue
        path = f"{MANIFEST_PATH}#{key[0]}/{key[1]}"
        if key[0] != line:
            v.add(("manifest_foreign_changed", path))
        elif key[1] != ver or n["identity"] != "candidate" or not nshown or n["status"] != "published":
            v.add(("manifest_unexpected_entry", path))
    dirs = {(o[1], o[2]) for p in a for o in [owner(p, after_m)] if o[0] == "archive"}
    for key in am:
        if key not in dirs:
            v.add(("manifest_entry_without_archive", f"{MANIFEST_PATH}#{key[0]}/{key[1]}"))
    for d in dirs:
        if d not in am:
            v.add(("archive_not_in_manifest", f"{core.find_line(after_m, d[0])['archivePath']}{d[1]}/"))
    if ver is not None and (line, ver) in am and (line, ver) not in bm:
        n = am[(line, ver)][0]
        ap = core.find_line(after_m, line)["archivePath"]
        if any(p.startswith(f"{ap}{ver}/") for p in a) and n["docsTreeSha256"] != listing_tree_digest(a, f"{ap}{ver}/"):
            v.add(("archive_digest_mismatch", f"{ap}{ver}/"))


def audit(listing, m):
    """Re-verify a published tree against its manifest: digests, entries, directories, the All releases page and modes."""
    v = set()
    try:
        if not shape_valid(m):
            v.add(("manifest_invalid", MANIFEST_PATH))
        else:
            _audit(v, listing, m)
    except Exception:  # noqa: BLE001
        v = {("manifest_invalid", MANIFEST_PATH)}
    out = _violations(v)
    return {"verdict": "fail" if out else "pass", "violations": out}


def _audit(v, listing, m):
    for p, val in listing.items():
        if mode_of(val) not in MODES_ALLOWED:
            v.add(("path_mode_forbidden", p))
    if core.releases_page_digest(m) != digest_of(listing.get("releases/index.html", "")):
        v.add(("releases_page_mismatch", "releases/index.html"))
    dirs = {(o[1], o[2]) for p in listing for o in [owner(p, m)] if o[0] == "archive"}
    am = release_map(m)
    for (ln, ver), (r, _shown) in am.items():
        ap = core.find_line(m, ln)["archivePath"]
        if (ln, ver) not in dirs:
            v.add(("manifest_entry_without_archive", f"{MANIFEST_PATH}#{ln}/{ver}"))
        elif r["docsTreeSha256"] != listing_tree_digest(listing, f"{ap}{ver}/"):
            v.add(("archive_digest_mismatch", f"{ap}{ver}/"))
    for d in dirs:
        if d not in am:
            v.add(("archive_not_in_manifest", f"{core.find_line(m, d[0])['archivePath']}{d[1]}/"))


def apply_ops(listing, ops):
    out = dict(listing)
    for o in ops:
        if o["op"] == "delete":
            out.pop(o["path"], None)
        else:
            out[o["path"]] = o["value"] if "value" in o else o["sha256"]
    return out
