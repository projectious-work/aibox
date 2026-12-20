"""J-DM-11 (build matrix) and J-DM-12 (rendered dropdown on both lines)."""

from __future__ import annotations

import json
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import model as M
from .core import T, journey
from .j_deploy import V_A, V_B, V_V0, ma_path, profile_of, refused, unchanged
from .matrix import ensure_matrix
from .site import BRANCH, copy_bare, extract, git_out, head, remote_file, remote_listing, remote_manifest

SITE_HOST = "https://projectious-work.github.io"


class Refs(HTMLParser):
    """href and src values of a page outside the Releases dropdown and the current-documentation link, edit links and scripts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.refs: list[str] = []
        self.edit: list[str] = []
        self.scripts: list[str] = []
        self._menu = 0
        self._stack: list[bool] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        in_menu = tag == "details" and "release-menu" in cls
        if tag not in ("meta", "link", "img", "br", "hr", "input", "source"):
            self._stack.append(in_menu)
        if in_menu:
            self._menu += 1
        if tag == "script" and a.get("src"):
            self.scripts.append(a["src"])
        if self._menu:
            return
        if tag == "a" and "edit-link" in cls and a.get("href"):
            self.edit.append(a["href"])
            return
        if tag == "a" and "current-docs-link" in cls:
            return
        for k in ("href", "src"):
            if a.get(k):
                self.refs.append(a[k])

    def handle_endtag(self, tag):
        if self._stack and tag not in ("meta", "link", "img", "br", "hr", "input", "source"):
            if self._stack.pop():
                self._menu -= 1


def html_files(root: Path):
    return sorted(p for p in root.rglob("*.html") if p.is_file())


def escapes(root: Path, base_url: str) -> list[str]:
    """References that leave the tree (an independent reading of archive.pageRules.references)."""
    base = urlsplit(base_url)
    bad = []
    for page in html_files(root):
        rel = page.relative_to(root).as_posix()
        purl = base_url + ("" if rel == "index.html" else rel[: -len("index.html")] if rel.endswith("/index.html") else rel)
        p = Refs()
        p.feed(page.read_text(encoding="utf-8", errors="replace"))
        for ref in p.refs:
            if ref.startswith(("#", "mailto:", "data:", "javascript:")):
                continue
            u = urlsplit(urljoin(purl, ref))
            if u.scheme and (u.scheme, u.netloc) != (base.scheme, base.netloc):
                continue  # other hosts (repository links) are the profile's business
            if not u.path.startswith(base.path):
                bad.append(f"{rel}: {ref}")
    return bad


def wrong_line(root: Path, base_url: str) -> list[str]:
    """References of the v0 current site that resolve below the base path into the v1 line (an independent reading of READINGS R-14)."""
    base = urlsplit(base_url)
    bad = []
    for page in html_files(root):
        rel = page.relative_to(root).as_posix()
        purl = base_url + ("" if rel == "index.html" else rel[: -len("index.html")] if rel.endswith("/index.html") else rel)
        p = Refs()
        p.feed(page.read_text(encoding="utf-8", errors="replace"))
        for ref in p.refs:
            u = urlsplit(urljoin(purl, ref))
            if (u.scheme, u.netloc) in ((base.scheme, base.netloc), ("", "")) and u.path.startswith(base.path + "v1.x/"):
                bad.append(f"{rel}: {ref}")
    return bad


def v0_current_allowed(newest_candidate: bool, clean: bool) -> list:
    """What the archive rules may report on the v0 current site (READINGS R-14): other websites, Print pages, the /blog/ and list redirects
    and the missing stamp; the candidate meta and edit links only when the newest v0 entry is a candidate; the two reference rules only
    when the independent readings find no own-site escape and no wrong-line link."""
    rules = [("stamp_missing", r"candidate\.json"), ("menu_missing", r"(.*/)?print\.html"),
             ("canonical_mismatch", r"(.*/)?print\.html|blog/index\.html|.*/page/\d+/index\.html")]
    if newest_candidate:
        rules += [("candidate_meta_mismatch", r".*"), ("edit_link_mismatch", r".*")]
    if clean:
        rules += [("reference_escapes_archive", r".*"), ("url_containment", r".*")]
    return rules


def stamp_of(root: Path) -> dict:
    return json.loads((root / "candidate.json").read_text())


def go_theme_version(src: Path) -> str | None:
    gm = src / "docs-site" / "go.mod"
    if not gm.is_file():
        return None
    m = re.search(r"brand-theme-hugo-vanilla\s+(v[0-9][^\s]*)", gm.read_text())
    return m[1] if m else None


def hugo_version(t: T) -> str | None:
    from .core import run
    res = run([t.tools.hugo, "version"], env={"PATH": t.tools.path_env, "HOME": str(t.tmp("hv")), "LANG": "C"}, cwd=t.tools.work, timeout=60)
    m = re.search(r"v?(\d+\.\d+\.\d+)", res.out)
    return m[1] if m else None


def matrix_trees(ctx, state) -> dict[str, dict]:
    """The four sites of the matrix, extracted from the final head, with what is needed to check each."""
    R = state["snapshot"]
    h = head(R)
    m = remote_manifest(R, h)
    out = {}
    base = m["siteBase"]
    out["v1 alpha archive"] = {"dir": extract(R, h, f"v1.x/{V_A}/", ctx.work / "mx-alpha"), "role": "archive", "line": "v1.x", "version": V_A,
                               "url": f"{base}v1.x/{V_A}/", "src": ctx.src1, "commit": state["heads"]["alpha"]}
    out["v1 beta archive"] = {"dir": extract(R, h, f"v1.x/{V_B}/", ctx.work / "mx-beta"), "role": "archive", "line": "v1.x", "version": V_B,
                              "url": f"{base}v1.x/{V_B}/", "src": ctx.src1, "commit": state["heads"]["beta"]}
    out["v1 preview root"] = {"dir": extract(R, h, "v1.x/", ctx.work / "mx-root1", drop_archives=True), "role": "preview-root", "line": "v1.x", "version": None,
                              "url": f"{base}v1.x/", "src": ctx.src1, "commit": state["heads"]["rebuild"]}
    out["v0 archive"] = {"dir": extract(R, h, f"v0.x/{V_V0}/", ctx.work / "mx-v0a"), "role": "archive", "line": "v0.x", "version": V_V0,
                         "url": f"{base}v0.x/{V_V0}/", "src": ctx.src0, "commit": state["heads"]["v0"]}
    v0root = extract(R, h, "", ctx.work / "mx-v0root")
    for d in list(v0root.iterdir()):
        if d.is_dir() and d.name in ("v0.x", "v1.x", "releases"):
            shutil.rmtree(d)
    out["v0 current"] = {"dir": v0root, "role": None, "line": "v0.x", "version": None, "url": base, "src": ctx.src0, "commit": state["heads"]["v0"]}
    return out


@journey("J-DM-11", ["DM-005", "DM-020", "DM-026", "DM-027", "DM-028", "DM-031", "DM-032", "DM-033", "DM-080", "DM-085"])
def j11(t: T):
    """J-DM-11 covers DM-005, DM-020, DM-026 to DM-028, DM-031 to DM-033, DM-080, DM-085: the four builds of the matrix."""
    if not t.need_gate():
        return
    mx = ensure_matrix(t)
    if not t.check(mx is not None, "the matrix (migration, alpha, beta, v0 release, preview rebuild) was built by the deployment tool", reqs="DM-080"):
        return
    ctx, state = mx
    R = state["snapshot"]
    final = remote_manifest(R, head(R))
    sites = matrix_trees(ctx, state)
    ghugo = hugo_version(t)
    stamps = {k: stamp_of(v["dir"]) for k, v in sites.items() if v["role"]}
    hugos = {s["builtWith"]["hugo"] for s in stamps.values()}
    themes = {s["builtWith"]["theme"]["version"] for s in stamps.values()}
    t.eq(sorted(hugos), [ghugo], "all stamped builds record the one Hugo version of the gate image", reqs=["DM-031", "DM-085"])
    t.eq(sorted(themes), [go_theme_version(ctx.src1)], "all stamped builds record the one pinned theme version of docs-site/go.mod", reqs="DM-031")
    t.eq(go_theme_version(ctx.src0), go_theme_version(ctx.src1), "both lines pin the same theme version", reqs="DM-031")
    for name, s in sites.items():
        with t.case(name):
            prof = json.loads(profile_of(s["src"]).read_text())
            if s["role"]:
                args = ["archive", "check", s["dir"], "--manifest", ma_path(ctx, R, head(R)), "--profile", profile_of(s["src"]), "--role", s["role"],
                        "--line", s["line"], "--base-url", s["url"], "--repo", s["src"]]
                if s["version"]:
                    args += ["--version", s["version"]]
                res = t.dm(args)
                t.check(res.exit == 0 and res.stdout.strip() != b"" and res.json() == {"verdict": "pass", "violations": []}, "the archive check reports nothing", reqs=["DM-080", "DM-020"], result=res)
            else:
                # the v0 current site (DM-080 "the legacy rules"): the archive rules run with the preview-root role on the stable line, whose newest
                # entry is legacy (no stamp). The port keeps this site's external links, Print pages, /blog/ redirect and list redirects (READINGS R-14):
                # only these differences may be reported.
                res = t.dm(["archive", "check", s["dir"], "--manifest", ma_path(ctx, R, head(R)), "--profile", profile_of(s["src"]), "--role", "preview-root",
                            "--line", s["line"], "--base-url", s["url"], "--repo", s["src"]])
                got = res.json().get("violations", []) if res.json() else [{"rule": "unreadable", "path": ""}]
                own = escapes(s["dir"], s["url"]) + wrong_line(s["dir"], s["url"])
                v0line = next(x for x in final["lines"] if x["line"] == "v0.x")
                newest_candidate = bool(v0line["releases"]) and max(v0line["releases"], key=lambda r: [int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", r["version"].lstrip("v"))])["identity"] == "candidate"
                t.eq(own, [], "the v0 current site links to other websites only, never outside its base path or into another line, and no image is broken (READINGS R-14)", reqs=["DM-026", "DM-080"])
                extra = [v for v in got if not any(v["rule"] == r and re.fullmatch(pat, v["path"]) for r, pat in v0_current_allowed(newest_candidate, not own))]
                t.check(not extra, "the archive rules report only the named differences of the v0 current site (READINGS R-14)", reqs=["DM-080"], result=res)
                t.check(not [v for v in got if v["rule"] in ("required_file_missing", "tree_digest_mismatch", "stamp_manifest_mismatch", "asset_unresolved", "stale_asset", "stale_claim")],
                        "the v0 current site has no missing file, unresolved asset or digest problem", reqs="DM-080")
            if s["role"]:
                t.eq(escapes(s["dir"], s["url"]), [], "relative and root-relative references stay inside the tree", reqs="DM-026")
            paths = [p.relative_to(s["dir"]).as_posix() for p in s["dir"].rglob("*") if p.is_file()]
            t.eq([p for p in paths if re.search("docsy", p, re.I)], [], "no Docsy asset is present", reqs=["DM-027", "DM-031"])
            t.eq([p for p in paths if prof["line"] == "v1.x" and re.search(prof["stale"]["assetPattern"], p, re.I)], [], "no path matches the profile's stale asset pattern", reqs="DM-027")
            # the dropdown partial and the script are the repository's own and the script is loaded
            repo_js = s["src"] / "docs-site" / "static" / "js" / "release-menu.js"
            t.check(repo_js.is_file() and (s["src"] / "docs-site" / "layouts" / "partials" / "version-menu.html").is_file(), "docs-site holds version-menu.html and static/js/release-menu.js", reqs="DM-033")
            built = [p for p in s["dir"].rglob("release-menu.js")]
            t.check(bool(built) and built[0].read_bytes() == repo_js.read_bytes(), "the built script is the repository's own file", reqs="DM-033")
            home = Refs()
            home.feed((s["dir"] / "index.html").read_text(encoding="utf-8", errors="replace"))
            t.check(any("release-menu" in x for x in home.scripts), "the home page loads release-menu.js", reqs="DM-033")
            if s["role"]:
                st = stamp_of(s["dir"])
                notes = s["dir"] / st["releaseNotes"]["page"]
                t.check(notes.is_file() and st["version"] in notes.read_text(), "the release-notes page exists and holds the version", reqs="DM-028")
                t.eq(M.sha256_file(s["src"] / st["releaseNotes"]["file"]), st["releaseNotes"]["sha256"], "the release-notes digest matches the file at the candidate tree", reqs="DM-028")
                if s["role"] == "archive":
                    tag = f"{prof['repositoryURL']}/blob/{s['version']}/"
                    edits = [e for page in html_files(s["dir"]) for e in (lambda p: (p.feed(page.read_text(errors='replace')), p.edit)[1])(Refs())]
                    t.check(bool(edits) and all(e.startswith(tag) for e in edits), "edit links point to the tag", reqs=["DM-025", "DM-028"], actual=edits[:3])
    # two builds of one candidate
    with t.case("the alpha archive built twice"):
        R2 = copy_bare(state["migrated"], ctx.work / "alpha-twice.git")
        res = ctx.env.run(ctx.src1, R2, ["--line", "v1.x", "--version", V_A, "--candidate", str(ctx.rec(V_A)), "--yes"])
        if t.check(res.exit == 0, "the second alpha deployment succeeds", reqs="DM-032", result=res):
            d2 = extract(R2, head(R2), f"v1.x/{V_A}/", ctx.work / "mx-alpha2")
            t.eq(M.tree_digest(d2), M.tree_digest(sites["v1 alpha archive"]["dir"]), "the two alpha builds have equal treeSha256", reqs="DM-032")
            t.eq(stamp_of(d2)["treeSha256"], stamp_of(sites["v1 alpha archive"]["dir"])["treeSha256"], "and equal stamps", reqs="DM-032")
    # refusals of the build
    with t.case("build refusals"):
        R3 = copy_bare(state["migrated"], ctx.work / "refusals.git")
        h3 = head(R3)
        f = ctx.src1 / "CONTRIBUTING.md"
        orig = f.read_bytes()
        f.write_bytes(orig + b"\nedit\n")
        res = ctx.env.run(ctx.src1, R3, ["--line", "v1.x", "--version", V_A, "--candidate", str(ctx.rec(V_A)), "--yes"])
        refused(t, ctx, R3, h3, res, "a dirty worktree is refused", reqs=("DM-005",))
        f.write_bytes(orig)
        res = ctx.env.run(ctx.src1, R3, ["--line", "v1.x", "--version", "v1.1.0-beta.3", "--candidate", str(ctx.rec("v1.1.0-beta.3", "wrongtree")), "--yes"])
        refused(t, ctx, R3, h3, res, "a HEAD whose tree is not the record's is refused", reqs=("DM-005",))


@journey("J-DM-12", ["DM-010", "DM-025", "DM-033", "DM-040", "DM-047", "DM-051", "DM-080"])
def j12(t: T):
    """J-DM-12 covers DM-010, DM-025, DM-033, DM-040, DM-047, DM-051, DM-080: the dropdown as built on the four sites."""
    if not t.need_gate():
        return
    mx = ensure_matrix(t)
    if not t.check(mx is not None, "the matrix was built by the deployment tool", reqs="DM-080"):
        return
    ctx, state = mx
    R = state["snapshot"]
    sites = matrix_trees(ctx, state)
    models: dict[str, dict] = {}
    for name, s in sites.items():
        manifest_at = ctx.work / f"manifest-at-{name.replace(' ', '-')}.json"
        manifest_at.write_bytes(remote_file(R, s["commit"], "releases.json"))
        prof = profile_of(s["src"])
        pages = {"home": s["dir"] / "index.html"}
        nested = [p for p in html_files(s["dir"]) if p.name == "index.html" and p.parent != s["dir"]]
        t.check(bool(nested), f"{name}: the site has a nested page", reqs="DM-040")
        if nested:
            pages["nested"] = nested[0]
        for kind, page in pages.items():
            with t.case(f"{name} {kind}"):
                res = t.dm(["menu", "render", "--manifest", manifest_at, "--active-base", s["url"], "--profile", prof])
                if not t.check(res.exit == 0 and res.stdout.strip() != b"", "menu render of the manifest used by the build", reqs="DM-010", result=res):
                    continue
                want = res.json()
                text = M.remove_scripts(page.read_text(encoding="utf-8", errors="replace"))
                got = M.extract_menu(text)
                if t.check(got is not None, "the page holds the dropdown with no script", reqs=["DM-040", "DM-047"]):
                    t.eq(M.strip_meta(got), want, "entries, order, labels, accessible names, badges and the All releases item equal the model", reqs=["DM-040", "DM-047", "DM-051"])
                    t.eq(got["_meta"]["summary"], "Releases", "the visible label is Releases", reqs="DM-040")
                    if kind == "home":
                        models[name] = M.strip_meta(got)
                    if s["role"] == "archive":
                        active = [i for g in got["groups"] for i in g["items"] if i["current"]]
                        stamp = stamp_of(s["dir"])
                        t.eq([i["candidateId"] for i in active], [stamp["candidateId"]], "the active entry of an archive carries the candidate id of its stamp", reqs=["DM-040", "DM-025"])
    actives = {n: [i["href"] for g in m["groups"] for i in g["items"] if i["current"]] for n, m in models.items()}
    t.check(all(len(v) == 1 for v in actives.values()) and len({v[0] for v in actives.values()}) == len(actives), "the active entry differs per site", reqs="DM-051", actual=actives)

    def flat(m):
        return [{k: v for k, v in i.items() if k != "current"} for g in m["groups"] for i in g["items"]]
    if "v0 current" in models and "v1 preview root" in models:
        t.eq(flat(models["v0 current"]), flat(models["v1 preview root"]), "built from the same manifest, both lines show the same entries, order, labels and badges", reqs="DM-051")
    # the archives name only their own URLs
    for name, s in sites.items():
        with t.case(f"{name} containment"):
            bad = []
            prof = json.loads(profile_of(s["src"]).read_text())
            for p in s["dir"].rglob("*"):
                if not p.is_file() or p.suffix not in (".xml", ".md", ".txt", ".json"):
                    continue
                if p.name == "candidate.json":
                    continue
                body = p.read_text(encoding="utf-8", errors="replace")
                if p.suffix == ".md":
                    # code is never rewritten (READINGS R-15): a command or a quoted configuration comment may name another URL of the site host
                    body = re.sub(r"^(```|~~~).*?^\1[ \t]*$", "", body, flags=re.S | re.M)
                    body = re.sub(r"`[^`\n]*`", "", body)
                for url in re.findall(r"https?://[^\s\"'<>)\]]+", body):
                    if url.startswith(("http://www.sitemaps.org", prof["repositoryURL"])):
                        continue
                    if url.startswith(SITE_HOST) and not url.startswith(s["url"]):
                        bad.append(f"{p.relative_to(s['dir']).as_posix()}: {url}")
            t.eq(bad[:5], [], "sitemap, llms.txt, Markdown projections, RSS and the search index name only the tree's own URLs", reqs="DM-025")
