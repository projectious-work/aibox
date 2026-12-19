"""J-DM-06 (dropdown model and HTML), J-DM-09 (navigation), J-DM-14 (published scripts and the All releases page)."""

from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path

from . import model as M
from .core import MissingInput, journey, run

JS_DIR = Path(__file__).resolve().parent.parent / "js"


@journey("J-DM-06", ["DM-003", "DM-014", "DM-015", "DM-040", "DM-041", "DM-042", "DM-043", "DM-044", "DM-045", "DM-046", "DM-091"])
def j06(t):
    """J-DM-06 covers DM-003, DM-014, DM-015, DM-040 to DM-046, DM-091: the dropdown model and its HTML."""
    c = t.c
    menu_schema = c.schema("menu-model")
    from . import schema as js
    cases = c.json("menus/cases.json")["cases"]
    for case in cases:
        with t.case(case["id"]):
            manifest = c.json(case["manifest"])
            prof = c.json(case["profile"])
            model = c.json(case["model"])
            golden = c.path(case["html"]).read_text(encoding="utf-8")
            t.eq(js.validate(model, menu_schema)[:4], [], "the model validates under menu-model.schema.json", reqs="DM-040")
            base = ["menu", "render", "--manifest", t.fx(case["manifest"]), "--active-base", case["activeBaseURL"], "--profile", t.fx(case["profile"])]
            r1 = t.dm(base)
            if t.check(r1.exit == 0 and r1.stdout.strip() != b"", "menu render (model) succeeds", reqs="DM-040", result=r1):
                t.eq(r1.json(), model, "the rendered model equals the model", reqs=["DM-040", "DM-041", "DM-043"], result=r1)
            r2 = t.dm(base + ["--format", "html"])
            t.check(r2.exit == 0 and r2.out == golden, "the rendered HTML equals the golden byte for byte", reqs=["DM-040", "DM-045"], result=r2)
            ext = M.extract_menu(golden)
            if t.check(ext is not None, "an independent parser finds the dropdown in the golden HTML", reqs="DM-040"):
                t.eq(M.strip_meta(ext), model, "the model extracted from the HTML equals the model", reqs="DM-040")
                meta = ext["_meta"]
                t.eq(meta["summary"], "Releases", "the visible label is Releases", reqs="DM-040")
                t.eq(meta["summaryClass"], prof["menu"]["summaryClass"], "the summary class comes from the profile", reqs=["DM-040", "DM-093"])
                t.eq(meta["navLabel"], "Documentation releases", "the nav is labelled", reqs="DM-040")
                t.eq(meta["manifestUrl"], manifest["siteBase"] + "releases.json", "data-release-manifest names the manifest", reqs="DM-040")
            # properties named by the journey
            groups = model["groups"]
            t.eq([g["heading"] for g in groups], [l["line"] for l in manifest["lines"]], "one group per manifest line in manifest order", reqs="DM-040")
            items = [i for g in groups for i in g["items"]]
            hidden = [r["url"] for ln in manifest["lines"] for r in ln.get("hidden", [])]
            t.eq([h for h in hidden if h in [i["href"] for i in items]], [], "hidden (withdrawn and unlisted) entries are absent", reqs=["DM-014", "DM-015", "DM-042"])
            for g, ln in zip(groups, manifest["lines"]):
                t.eq([i["href"] for i in g["items"][1:]], [r["url"] for r in ln["releases"]], f"{ln['line']}: every shown entry, in manifest order", reqs="DM-041")
                t.eq(g["items"][0]["label"], ln["current"]["label"], f"{ln['line']}: the current item carries the manifest label", reqs=["DM-003", "DM-091"])
                if ln["role"] == "preview":
                    t.check(not any(i["label"].startswith("Current") for i in g["items"]), f"{ln['line']}: a preview line is never labelled Current", reqs="DM-091")
                    shown = ln["releases"]
                    latest = [i for i in g["items"] if i["latest"]]
                    newest = max((r["version"] for r in shown), key=M.precedence) if shown else None
                    t.eq([i["label"] for i in latest], [newest] if newest else [], f"{ln['line']}: the newest shown prerelease is latest", reqs="DM-043")
                    for i in latest:
                        t.check(i["accessibleName"].endswith(", latest prerelease") and i["badge"] in ("alpha", "beta"),
                                f"{ln['line']}: latest has its accessible name and a badge", reqs="DM-043")
                for i, r in zip(g["items"][1:], ln["releases"]):
                    t.eq(i["candidateId"], r.get("candidate", {}).get("candidateId"), f"{r['version']}: data-candidate-id", reqs="DM-045")
            active = [i for i in items if i["current"]]
            expect_active = 0 if "local-build" in case["id"] else 1
            t.eq(len(active), expect_active, "aria-current marks exactly one item where the base matches, none for a local build", reqs="DM-044")
            t.check(model["allReleases"]["href"] == manifest["siteBase"] + "releases/" and golden.rfind('class="release-menu__all"') > golden.rfind('data-kind="release"'),
                    "the dropdown ends with the All releases link", reqs="DM-040")
            t.check("complete when this page was built" in model["note"] and "All releases is always current" in model["note"], "the note says the list is a snapshot", reqs="DM-046")
            if case["id"] == "mn08-generic":
                t.check("aibox" not in golden.lower(), "the generic site renders with no product text", reqs="DM-093")


@journey("J-DM-09", ["DM-050"])
def j09(t):
    """J-DM-09 covers DM-050: cross-version navigation."""
    for case in t.c.json("navigation/cases.json")["cases"]:
        with t.case(case["id"]):
            args = ["nav", "resolve", "--target-url", case["targetUrl"], "--page-path", case["pagePath"]]
            for p in case["targetExistingPaths"]:
                args += ["--exists", p]
            if case["javascript"]:
                args.append("--javascript")
            res = t.dm(args)
            if t.check(res.exit == 0 and res.stdout.strip() != b"", "nav resolve answers", reqs="DM-050", result=res):
                t.eq(res.json(), case["expected"], "the result equals expected", reqs="DM-050", result=res)


def _node(t) -> str:
    if not t.tools.node:
        raise MissingInput("node", "needed to run the legacy release-menu.js clients (J-DM-14)")
    return t.tools.node


def legacy_run(t, script: Path, manifest: Path, page: str, base: str | None):
    argv = [_node(t), str(t.c.fx / "legacy-client" / "harness.mjs"), str(script), str(manifest), page] + ([base] if base else [])
    return run(argv, env=t.env(t.tmp("node-home")), cwd=t.c.fx / "legacy-client", timeout=60)


CURRENT_PRERELEASE = re.compile(r"^Current \((null|undefined|v\d+\.\d+\.\d+-(alpha|beta)\.\d+)\)")


@journey("J-DM-14", ["DM-052", "DM-053", "DM-046", "DM-048"])
def j14(t):
    """J-DM-14 covers DM-046, DM-048, DM-052, DM-053: the published scripts, the checkout script and the All releases page."""
    c = t.c
    lc = c.json("legacy-client/cases.json")
    scripts = lc["scripts"] if isinstance(lc.get("scripts"), list) else sorted({k for case in lc["cases"] for k in case["expected"]})
    # (a) both published blobs against the fixture manifests
    for case in lc["cases"]:
        manifest = c.json(case["manifest"])
        hidden = {r["url"] for ln in manifest["lines"] for r in ln.get("hidden", [])}
        for script, expected in case["expected"].items():
            with t.case(f"{case['id']} / {Path(script).name}"):
                res = legacy_run(t, c.path(script), c.path(case["manifest"]), case["pageUrl"], case.get("currentBase"))
                if not t.check(res.exit == 0 and res.stdout.strip() != b"", "the script renders under node", reqs="DM-052", result=res):
                    continue
                got = res.json()
                t.eq(got, expected, "entries and labels equal the case", reqs="DM-052", result=res)
                t.eq([i for i in got if i.get("href") in hidden], [], "no withdrawn or unlisted entry is rendered", reqs="DM-052")
                t.eq([i["label"] for i in got if CURRENT_PRERELEASE.match(i.get("label", ""))], [], "no label reads Current ( followed by a prerelease or null", reqs="DM-052")
    # the same blobs against every other valid manifest and the checker's own outputs
    others = [r for r in ("manifests/m01-initial.json", "manifests/m02-first-alpha.json", "manifests/m03-matrix.json", "manifests/m04-withdrawn-unlisted.json", "manifests/m07-after-v0-35-7.json")]
    produced: list[tuple[str, Path]] = [(r, c.path(r)) for r in others]
    mig = t.dm(["manifest", "migrate", t.fx("manifests/legacy-v1-shape.json"), "--lines", t.fx("manifests/legacy-line-config.json"), "--listing", t.fx("preservation/legacy.listing.json")])
    if mig.exit == 0:
        p = t.tmp("mig") / "migrated.json"
        p.write_bytes(mig.stdout)
        produced.append(("checker migrate output", p))
    for label, path in produced:
        manifest = json.loads(path.read_text())
        hidden = {r["url"] for ln in manifest["lines"] for r in ln.get("hidden", [])}
        shown = {r["url"] for ln in manifest["lines"] for r in ln["releases"]}
        for script in scripts:
            with t.case(f"{label} / {Path(script).name}"):
                res = legacy_run(t, c.path(script), path, manifest["siteBase"], None)
                if t.check(res.exit == 0 and res.stdout.strip() != b"", "the script renders under node", reqs="DM-052", result=res):
                    got = res.json()
                    hrefs = {i["href"] for i in got if "href" in i}
                    t.eq(sorted(hrefs & hidden), [], "no hidden entry is rendered", reqs="DM-052")
                    t.check(shown <= hrefs, "every releases[] entry is rendered", reqs="DM-052")
                    t.eq([i["label"] for i in got if CURRENT_PRERELEASE.match(i.get("label", ""))], [], "no Current ( prerelease or null", reqs="DM-052")
    # (b) the script of the checkout
    js_path = t.tools.repo / "docs-site" / "static" / "js" / "release-menu.js"
    if not js_path.is_file():
        t.missing("docs-site/static/js/release-menu.js in the checkout", reqs="DM-048")
    else:
        bad_schema = t.tmp("badm") / "unknown.json"
        bad_schema.write_text(json.dumps({"schemaVersion": 99, "siteBase": "https://x.example/a/", "lines": []}))
        invalid = t.tmp("badm2") / "invalid.json"
        invalid.write_text(json.dumps({"schemaVersion": 2, "siteBase": 3, "lines": "no"}))
        scenarios = [("unknown schemaVersion", "ok", bad_schema), ("invalid manifest", "ok", invalid), ("unparsable body", "badjson", None),
                     ("http failure", "status", None), ("failing fetch", "reject", None)]
        page = "https://projectious-work.github.io/aibox/v1.x/v1.1.0-beta.1/docs/"
        for label, mode, mf in scenarios:
            with t.case(f"checkout script: {label}"):
                res = run([_node(t), str(JS_DIR / "probe.mjs"), str(js_path), mode, page] + ([str(mf)] if mf else []), env=t.env(t.tmp("nh")), cwd=JS_DIR, timeout=60)
                if t.check(res.exit == 0 and res.stdout.strip() != b"", "the probe ran", reqs="DM-048", result=res):
                    got = res.json()
                    t.eq(got["mutations"], [], "the Hugo-rendered list is left untouched and nothing visible is raised", reqs="DM-048", result=res)
                    t.eq(got["uncaught"], [], "no uncaught error", reqs="DM-048", result=res)
        with t.case("checkout script: schema version 2 renders releases[] only"):
            m4 = c.path("manifests/m04-withdrawn-unlisted.json")
            res = run([_node(t), str(JS_DIR / "probe.mjs"), str(js_path), "ok", "https://projectious-work.github.io/aibox/", str(m4)], env=t.env(t.tmp("nh2")), cwd=JS_DIR, timeout=60)
            if t.check(res.exit == 0 and res.stdout.strip() != b"", "the probe ran", reqs="DM-048", result=res):
                got = res.json()
                man = json.loads(m4.read_text())
                text = "\n".join(got["strings"])
                hidden = [r for ln in man["lines"] for r in ln["hidden"]]
                shown = [r for ln in man["lines"] for r in ln["releases"]]
                t.check(got["rendered"], "a schema version 2 manifest is rendered", reqs="DM-048", result=res)
                t.eq([r["version"] for r in hidden if r["url"] in text], [], "a hidden entry is never rendered", reqs=["DM-048", "DM-052"])
                t.eq([r["version"] for r in shown if r["url"] not in text], [], "every releases[] entry is rendered", reqs=["DM-048", "DM-052"])
    # (c) the All releases page
    for case in c.json("releases/cases.json")["cases"]:
        with t.case(case["id"]):
            res = t.dm(["site", "releases-page", "--manifest", t.fx(case["manifest"])])
            t.check(res.exit == 0 and res.out == c.path(case["html"]).read_text(encoding="utf-8"), "the page equals the golden byte for byte", reqs=["DM-053", "DM-046"], result=res)
            man = c.json(case["manifest"])
            page = c.path(case["html"]).read_text(encoding="utf-8")
            wd = [r["url"] for ln in man["lines"] for r in ln["hidden"] if r["status"] == "withdrawn"]
            t.eq([u for u in wd if u in page], [], "(golden) withdrawn entries are omitted", reqs="DM-053")
            t.check(all(r["url"] in page for ln in man["lines"] for r in ln["releases"]) and all(ln["current"]["url"] in page for ln in man["lines"]),
                    "(golden) every current link and shown entry is listed", reqs="DM-053")
