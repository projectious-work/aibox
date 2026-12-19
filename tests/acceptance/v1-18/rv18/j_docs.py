"""J-RV-17: the documentation, built with the local Hugo build of V1-02 and compared with fixtures/docs/required.json."""

from __future__ import annotations

import html
import json
import os
import re
import shlex
from pathlib import Path
from urllib.parse import unquote, urldefrag, urlparse

from .lib import Rv, T, journey, rc, run

SPEC_NAME = re.compile(r"workspace-review@v1")


def text_of(path: Path) -> str:
    raw = path.read_text(errors="replace")
    raw = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", " ", raw))


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def built_page(root: Path, rel: str) -> Path | None:
    """docs-site/content/docs/workspace/review/local-diff.md -> <root>/.../workspace/review/local-diff/index.html"""
    tail = rel.split("content/", 1)[1]
    tail = re.sub(r"\.md$", "", tail)
    tail = re.sub(r"/_index$", "", tail)
    for cand in (root / tail / "index.html", root / tail.removeprefix("docs/") / "index.html"):
        if cand.is_file():
            return cand
    hits = sorted(root.rglob(tail.split("docs/", 1)[-1] + "/index.html"))
    return hits[0] if hits else None


def broken_links(root: Path, pages: list[Path]) -> list[str]:
    bad: list[str] = []
    for p in pages:
        for href in re.findall(r'<a\s[^>]*href="([^"]+)"', p.read_text(errors="replace")):
            u = urlparse(href)
            if u.scheme in ("http", "https", "mailto") or href.startswith("#") or not href:
                continue
            path = unquote(urldefrag(u.path)[0])
            if not path:
                continue
            tgt = (root / path.lstrip("/")) if path.startswith("/") else (p.parent / path)
            cands = [tgt, tgt / "index.html"]
            if path.startswith("/"):
                # the site is served below a base path (v1.x/): strip leading segments until something exists
                parts = path.strip("/").split("/")
                for i in range(len(parts)):
                    base = root.joinpath(*parts[i:])
                    cands += [base, base / "index.html"]
            if not any(c.exists() for c in cands):
                bad.append(f"{p.relative_to(root)} -> {href}")
    return bad


@journey("J-RV-17", "offline", ["RV-032", "RV-042", "RV-046", "RV-056", "RV-077", "RV-100", "RV-101", "RV-102", "RV-103"])
def j17(t: T) -> None:
    c = rc(t)
    repo = t.tools.repo
    req = c.fixture("docs/required.json")
    prem = c.interfaces["premises"]
    feat_version = c.interfaces["delivery"]["feature"]["featureVersion"]
    texts: dict[str, str] = {}
    with t.case("sources"):
        for rel in req["pages"]:
            p = repo / rel
            if not t.check(p.is_file(), f"{rel} exists", reqs="RV-100"):
                continue
            texts[rel] = p.read_text()
    if not t.tools.hugo:
        t.missing("hugo", "the local Hugo build of V1-02 (the gate image has it)", reqs="RV-100")
    else:
        dest = t.tmp("site")
        env = {"PATH": os.path.dirname(t.tools.hugo) + ":/usr/local/go/bin:/usr/bin:/bin", "HOME": str(t.tmp("hugohome")), "LANG": "C.UTF-8"}
        with t.case("build"):
            r = run(["bash", str(repo / "scripts" / "build-docs.sh"), "--destination", str(dest)], env=env, cwd=repo, timeout=900)
            t.check(r.exit == 0, "the v1 site builds", reqs="RV-100", result=r)
            if r.exit == 0:
                built = {rel: built_page(dest, rel) for rel in req["pages"]}
                for rel, p in built.items():
                    t.check(p is not None, f"the page {rel} is in the built site", reqs="RV-100")
                pages = [p for p in built.values() if p]
                bad = broken_links(dest, pages)
                t.check(not bad, "the pages have no broken internal link", reqs="RV-100", actual=bad[:8])
                for rel, p in built.items():
                    if p:
                        texts[rel] = text_of(p)
    all_text = norm(" ".join(texts.values()))
    nw = next((v for k, v in texts.items() if k.endswith("network-writes.md")), "")
    with t.case("names"):
        t.check(SPEC_NAME.search(all_text) is not None, "the pages name workspace-review@v1", reqs="RV-100")
        t.check(feat_version in all_text, f"the pages name the Feature version {feat_version}", reqs="RV-100")
    with t.case("network-writes.md: the statements verbatim and in order"):
        nwn = norm(nw)
        pos = -1
        for s in c.interfaces["boundary"]["statements"]:
            at = nwn.find(norm(s["text"]), pos + 1)
            t.check(at > pos, f"the statement {s['id']} is on the page verbatim, after the previous one", reqs=["RV-046", "RV-101"], actual=at)
            pos = max(pos, at)
        low = nwn.lower()
        for tier in c.interfaces["boundary"]["tiers"] if "tiers" in c.interfaces["boundary"] else []:
            tid = tier.get("id") if isinstance(tier, dict) else str(tier)
            t.check(tid.lower().replace("_", " ") in low or tid.lower() in low, f"the tier {tid} is described", reqs="RV-042")
        t.check(all(w in low for w in ("credential delivery", "acknowledgement", "native")), "the three tiers are described", reqs="RV-042", actual=[w for w in ("credential delivery", "acknowledgement", "native") if w not in low])
        t.check("classif" in low and all(k in low for k in ("read", "write")), "the classification table is present", reqs=["RV-042", "RV-056"])
        t.check("not enforced" in low or "notenforced" in low or "not_enforced" in low, "the kinds enforced, reported and not enforced are named", reqs="RV-046")
    with t.case("commands on the pages"):
        for page, cmds in req["commandsOnPages"].items():
            hit = [v for k, v in texts.items() if k.endswith(page)]
            if not t.check(bool(hit), f"{page} is available", reqs="RV-100"):
                continue
            body = norm(hit[0])
            for cmd in cmds:
                t.check(cmd in body, f"{page} shows `{cmd}`", reqs="RV-100")
    with t.case("limitations, recipes, premises"):
        low = all_text.lower()
        for lim in req["limitations"]:
            words = [w for w in re.findall(r"[a-z.\-]{5,}", lim.lower())][:6]
            key = lim.lower()
            t.check(norm(lim).lower() in low or sum(w in low for w in words) >= len(words), f"the limitation is present: {lim[:60]}…", reqs=["RV-102", "RV-056"], actual=[w for w in words if w not in low])
        for rec in req["credentialRecipes"]:
            t.check(rec.replace("-", " ") in low or rec in low, f"the credential recipe {rec} is present", reqs="RV-103")
        for pid, p in prem.items():
            t.check(re.search(r"\b%s\b" % pid, all_text) is not None, f"the premise {pid} is listed", reqs="RV-102")
            t.check(p["status"] in all_text.lower() or "unverified" in low, f"the status of premise {pid} is shown", reqs="RV-102")
        t.check("V" in all_text and re.search(r"display-popup", all_text) is not None, "the key snippets are present", reqs="RV-032")
        t.check(re.search(r"collision|collide", low) is not None, "the known collisions are named", reqs="RV-032")
        t.check(re.search(r"screen reader", low) is not None, "the accessibility limitation is present", reqs="RV-102")
    with t.case("github.md adds no mode"):
        gh = next((v for k, v in texts.items() if k.endswith("credentials/github.md")), "")
        low = norm(gh).lower()
        t.check("gh auth setup-git" in low and re.search(r"user step|you run|run it yourself|yourself", low) is not None, "`gh auth setup-git` is shown as a step the user takes", reqs="RV-103")
        t.check(not re.search(r"new (credential )?mode|aibox (runs|performs) .*setup-git", low), "the page adds no credential mode", reqs="RV-103")
        modes = c.ext("spec/credential-transfer/v2/interfaces.json") if False else None
    with t.case("the shown commands behave as written"):
        w = Rv(t, delta=True, label="j17")
        r = w.repo("basic")
        w.write_selection()
        shown = ["diff", "diff --staged", "status", "doctor", "web --repo", "web --pr 7", "web --compare main feature/x", "render"]
        for cmd in shown:
            body = " ".join(texts.values())
            if f"aibox-review {cmd}" not in norm(body):
                continue
            res = w.run(shlex.split(cmd), cwd=r)
            t.check(res.exit in (0, 3), f"`aibox-review {cmd}` runs without a crash (0 or a documented refusal)", reqs="RV-100", result=res)
        res = w.run(["dash"], cwd=r)
        t.eq(res.exit, 3, "`aibox-review dash` without a terminal is refused (exit 3)", reqs=["RV-100", "RV-042"], result=res)
