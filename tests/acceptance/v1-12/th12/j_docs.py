"""J-TH-17: documentation and gallery, built with the local Hugo build of V1-02."""

from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path

from tw11.core import T, run

from .lib import journey, th

PAGES = {"themes": "themes", "theme-gallery": "theme-gallery", "prompts": "prompts", "native-overrides": "native-overrides", "live-versus-rebuild": "live-versus-rebuild"}


def text_of(path: Path) -> str:
    raw = path.read_text(errors="replace")
    raw = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", " ", raw))


def find_page(root: Path, slug: str) -> Path | None:
    for cand in (root / "docs" / "workspace" / slug / "index.html", root / "workspace" / slug / "index.html"):
        if cand.is_file():
            return cand
    hits = sorted(root.rglob(f"workspace/{slug}/index.html"))
    return hits[0] if hits else None


@journey("J-TH-17", "offline", ["TH-014", "TH-016", "TH-049", "TH-052", "TH-074", "TH-082", "TH-110", "TH-111", "TH-112"])
def j17(t: T) -> None:
    c = th(t)
    repo = t.tools.repo
    script = repo / "scripts" / "build-docs.sh"
    if not t.tools.hugo:
        t.missing("hugo", "the local Hugo build of V1-02 (the gate image has it)", reqs="TH-110")
        return
    dest = t.tmp("site")
    env = {"PATH": os.path.dirname(t.tools.hugo) + ":/usr/local/go/bin:/usr/bin:/bin", "HOME": str(t.tmp("hugohome")), "LANG": "C.UTF-8"}
    r = run(["bash", str(script), "--destination", str(dest)], env=env, cwd=repo, timeout=900)
    t.check(r.exit == 0, "the v1 site builds", reqs="TH-110", result=r)
    if r.exit != 0:
        return
    pages = {}
    with t.case("pages exist and are in the navigation"):
        for slug in PAGES:
            p = find_page(dest, slug)
            t.check(p is not None, f"the page workspace/{slug} exists", reqs="TH-110")
            if p:
                pages[slug] = text_of(p)
                t.check(f"/workspace/{slug}" in (find_page(dest, "themes").read_text() if find_page(dest, "themes") else ""), f"{slug} is linked in the navigation of the workspace section", reqs="TH-110")
        for rel in c.interfaces["docs"]["pages"]:
            t.check((repo / rel).is_file(), f"{rel} exists in the source", reqs="TH-110")
    gal = c.fixture("docs/gallery.json")
    with t.case("gallery"):
        g = pages.get("theme-gallery", "")
        raw = find_page(dest, "theme-gallery").read_text(errors="replace") if find_page(dest, "theme-gallery") else ""
        t.eq(gal["count"], 82, "the golden lists 82 entries", reqs="TH-111")
        for e in gal["entries"]:
            n = len(re.findall(r"(?<![A-Za-z0-9_-])%s(?![A-Za-z0-9_-])" % re.escape(e["id"]), g))
            t.check(n >= 1, f"the gallery lists {e['id']}", reqs="TH-111", actual=n)
            t.check(e["accessibleName"] in html.unescape(raw), f"{e['id']}: the accessible name is present", reqs=["TH-111", "TH-049"])
            for k, v in e["specimen"].items():
                if v not in g:
                    t.check(False, f"{e['id']}: the colour value {v} ({k}) is present as text", reqs="TH-111")
                    break
            else:
                t.check(True, f"{e['id']}: the ten colour values are present as text", reqs="TH-111")
            t.check(f"{e['minTextRatio']:.2f}" in g or str(e["minTextRatio"]) in g, f"{e['id']}: the minimum ratio {e['minTextRatio']} is shown", reqs="TH-049")
        # READINGS TH-R24: the accessible name of a specimen is its aria-label; the page may also print the name as visible text
        ids_named = re.findall(r'aria-label="([a-z0-9-]+): (?:dark|light) theme of the family', html.unescape(raw))
        t.eq(sorted(ids_named), sorted(e["id"] for e in gal["entries"]), "every id appears exactly once as an accessible name (none missing, none twice)", reqs="TH-111")
        for ex in gal["exceptions"]:
            t.check(ex["id"] in g and ex["check"] in g, f"the exception {ex['id']} {ex['check']} is shown", reqs=["TH-049", "TH-016"])
        suspects = c.interfaces["catalog"]["suspectPalettes"]
        t.check(all(s in g for s in suspects) and re.search(r"suspect", g, re.I) is not None, "the suspect flags are shown", reqs="TH-016")
        t.check(re.search(r"NO_COLOR", pages.get("themes", "")) is not None and re.search(r"contrast|mono|phosphor", pages.get("themes", ""), re.I) is not None, "the theme page explains the accessibility families and NO_COLOR", reqs="TH-049")
    with t.case("prompts"):
        p = pages.get("prompts", "")
        for e in gal["prompts"]:
            t.check(e["id"] in p and e["fontClass"] in p, f"the prompt {e['id']} is listed with its font class {e['fontClass']}", reqs=["TH-052", "TH-014"])
        t.check(re.search(r"Nerd Font", p) is not None, "the Nerd Font note is present", reqs="TH-052")
    with t.case("states, surfaces, scope theme and auto"):
        allp = " ".join(pages.values())
        for st in ("live", "next_prompt", "next_start", "native_override", "rebuild", "unavailable"):
            t.check(st in pages.get("live-versus-rebuild", ""), f"the state {st} is documented", reqs=["TH-074", "TH-110"])
        for sf in ("tmux", "starship", "shell", "yazi", "lnav"):
            t.check(sf in pages.get("live-versus-rebuild", ""), f"the surface {sf} is documented", reqs="TH-110")
        lvr = pages.get("live-versus-rebuild", "")
        t.check(re.search(r"scope\s+`?theme`?|--scope theme", lvr + allp) is not None and re.search(r"not offered|is not a scope|no scope", allp, re.I) is not None, "the documentation states that the scope theme is not offered", reqs="TH-112")
        t.check("aibox refresh" in allp and re.search(r"outside the container", allp) is not None, "it says a theme change needs aibox refresh and that refresh outside the container is refused", reqs="TH-112")
        t.check(re.search(r"persistent home|persistent", pages.get("native-overrides", ""), re.I) is not None, "the overrides page says they survive only with a persistent home", reqs="TH-082")
        t.check(re.search(r"auto", pages.get("themes", "")) and re.search(r"aibox-tmux session", pages.get("themes", "")) and re.search(r"next .{0,12}aibox refresh|at the next", pages.get("themes", "")), "the theme page says auto follows the signals recorded by aibox-tmux session, at the next refresh, not at once", reqs="TH-110")
    with t.case("response examples equal the fixtures"):
        for anchor, fx in c.interfaces["docs"]["responseExamples"].items():
            rel = "docs/specs/" + fx[len("spec/"):] if fx.startswith("spec/") else fx   # frozen text names the former location
            doc = json.loads((repo / rel).read_text()) if fx.startswith("spec/") else c.fixture(fx.removeprefix("fixtures/"))
            page, _, _ = anchor.partition("#")
            body = pages.get(page.replace(".md", ""), "")
            keys = [json.dumps(k)[1:-1] for k in ("schemaVersion", "outcome")]
            t.check(all(k in body for k in keys), f"{anchor}: the example appears on the page", reqs="TH-110", actual=body[:80])
            squeezed = re.sub(r"\s+", "", body)
            t.check(re.sub(r"\s+", "", json.dumps(doc, indent=2)) in squeezed or re.sub(r"\s+", "", json.dumps(doc, separators=(",", ":"))) in squeezed, f"{anchor}: the example equals {fx} byte for byte (whitespace aside)", reqs="TH-110")
    with t.case("the v0 site build is unchanged"):
        t.note("the v0 site build is compared by the host journey of V1-02; here the v1 build alone is exercised")
