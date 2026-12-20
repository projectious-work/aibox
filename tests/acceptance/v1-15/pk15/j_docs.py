"""J-PK-05: the documentation site, the knowledge guide, the roadmap entry, the path files and the product-description deltas."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from .core import MissingInput, T, journey, norm, run
from .mcp import MCPError, MCPSession

PAGES_DIR = "docs-site/content/docs/content-features"
GUIDE_SRC = "docs-site/content/docs/guides/processkit.md"
RUNTIME_KEY = "ghcr.io/projectious-work/aibox-features/workspace/runtime:1"
PLACEHOLDER_KEY = "<processkit-feature-reference>@sha256:<digest>"
OLD_DELEGATE = "Optional processkit Feature/integration and processkit-owned configuration"
NEW_DELEGATE = "Optional third-party processkit Feature (publisher-owned); aibox holds no processkit code and no entity engine"

# R-PK-5: keywords that a section of the recipe and of the pages must hold (the contract's own words), compared case-insensitively
SECTION_WORDS = {
    "guide:pin": ["@sha256:", "devcontainer-lock.json", "tag"],
    "guide:forks": ["fork"],
    "guide:owner_and_merge": ["owner", "aibox-harness merge", "postCreateCommand", "aibox", "migration", "processkit", "convention"],
    "guide:first_run": ["git status", "container"],
    "guide:detach_first": ["detach", "before"],
    "guide:status": ["status", "--dry-run"],
    "guide:trust": ["publisher", "authority", "metadata"],
    "write-a-content-feature.md:contract": ["CF-1", "CF-11"],
    "write-a-content-feature.md:owner_name": ["^[a-z][a-z0-9-]{0,31}$", "aibox", "migration", "processkit"],
    "write-a-content-feature.md:postcreate_merge": ["postCreateCommand", "install.sh", "installsAfter", "workspace/runtime", "--source", "--project", "--kind all"],
    "write-a-content-feature.md:harness_member": ["harnesses", "cursor"],
    "write-a-content-feature.md:cursor_is_host": ["host", "cursor"],
    "write-a-content-feature.md:no_permissions": ["permission", "allow", "approval"],
    "write-a-content-feature.md:absent_helper": ["path", "exit 0", "one line"],
    "write-a-content-feature.md:refused_merge": ["postCreateCommand", "exit 0", "one line"],
    "write-a-content-feature.md:authority": ["privileged", "capAdd", "securityOpt", "entrypoint", "mounts", "containerEnv"],
    "personal-entries.md:collisions": ["name_collision", "foreign_owner"],
    "personal-entries.md:edited_entries": ["user_edited"],
    "personal-entries.md:removal": ["detach", "empty source"],
    "personal-entries.md:status_gap": ["harness-state@v3", "status", "inspect"],
    "v0-differences.md:migration_is_v1_20": ["V1-20"],
    "v0-differences.md:dropped": ["dropped"],
    "_index.md:aibox_does_not_install": ["install"],
    "_index.md:harness_only": ["harness-only"],
}


# ---------------------------------------------------------------- markdown helpers

def sections(md: str) -> dict[str, str]:
    """level-2 heading line -> body up to the next level-2 heading (fences respected)."""
    out, cur, infence = {}, None, False
    for ln in md.splitlines():
        if ln.lstrip().startswith("```"):
            infence = not infence
        if not infence and ln.startswith("## "):
            cur = ln
            out[cur] = ""
        elif cur is not None:
            out[cur] += ln + "\n"
    return out


def section_by_anchor(md: str, anchor: str) -> str | None:
    for h, body in sections(md).items():
        m = re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", h)
        slug = re.sub(r"[^a-z0-9]+", "-", h[3:].lower()).strip("-")
        if (m and m.group(1) == anchor) or (not m and slug == anchor):
            return h + "\n" + body
    return None


def front_matter_split(text: str) -> tuple[str, str]:
    """(front matter, body): the body is the source without the front matter and the blank lines that follow it."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0] in ("---", "+++"):
        for i in range(1, len(lines)):
            if lines[i] == lines[0]:
                rest = lines[i + 1:]
                while rest and not rest[0].strip():
                    rest.pop(0)
                return "\n".join(lines[:i + 1]), "\n".join(rest)
    return "", text.replace("\r\n", "\n")


def fenced_blocks(md: str) -> list[tuple[str, str]]:
    out, cur, info = [], None, ""
    for ln in md.splitlines():
        if ln.lstrip().startswith("```"):
            if cur is None:
                cur, info = [], ln.lstrip()[3:].strip()
            else:
                out.append((info, "\n".join(cur)))
                cur = None
        elif cur is not None:
            cur.append(ln)
    return out


def html_has_anchor(html: str | None, anchor: str) -> bool:
    """An <h2> of the built page with this id, quoted or not (minified Hugo output writes `<h2 id=snippet>`)."""
    return html is not None and re.search(rf'<h2\b[^>]*\bid=["\']?{re.escape(anchor)}["\']?[\s>]', html) is not None


def table_rows(md: str) -> list[str]:
    return [ln for ln in md.splitlines() if ln.lstrip().startswith("|") and not re.match(r"^\s*\|[\s:|-]+\|\s*$", ln)]


def row_matches(row: str, v0: str) -> bool:
    """R-PK-6: a row stands for a v0Mapping row when it holds the v0 text (markdown escapes of `|` removed) or all its key tokens."""
    r = norm(row.replace("\\|", "|"))
    v = norm(v0)
    if v in r:
        return True
    tokens = re.findall(r"\[[a-z_.]+\](?:\.[\w/*-]+)*|[A-Za-z_][\w-]*\.[\w./*\[\]-]+|[A-Za-z_]+_[a-z_]+|aibox\.lock|AGENTS\.md|context/", v)
    return bool(tokens) and all(tok in r for tok in tokens)


def go_env(go: str, home: Path) -> dict[str, str]:
    cp = subprocess.run([go, "env", "-json", "GOMODCACHE", "GOPATH", "GOPROXY", "GOSUMDB"], capture_output=True, text=True, timeout=60)
    cfg = json.loads(cp.stdout) if cp.returncode == 0 and cp.stdout.strip().startswith("{") else {}
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=readonly", "LANG": "C"}
    for k in ("GOMODCACHE", "GOPATH", "GOPROXY", "GOSUMDB"):
        if cfg.get(k):
            env[k] = cfg[k]
    env["GOCACHE"] = str(home / "gocache")
    return env


# ---------------------------------------------------------------- the journey

@journey("J-PK-05", ["PK-114", "PK-131", "PK-132", "PK-151", "PK-160", "PK-161", "PK-162", "PK-166", "PK-167", "PK-169", "PK-171", "PK-173", "PK-176"])
def j_pk_05(t: T) -> None:
    c = t.c
    d = c.interfaces
    docs = d["docs"]
    repo = c.repo
    # ---- the site and the knowledge store build
    site = None
    if not (repo / "scripts/build-docs.sh").is_file():
        t.missing("scripts/build-docs.sh", "the v1 docs build", reqs="PK-131")
    elif not t.tools.hugo:
        t.missing("hugo", "Hugo extended for scripts/build-docs.sh (the gate image holds it)", reqs="PK-131")
    else:
        dest = t.tmp("site")
        path = os.pathsep.join(dict.fromkeys([os.path.dirname(t.tools.hugo), os.path.dirname(t.tools.go or "/usr/bin/go"), "/usr/bin", "/bin"]))
        env = {"PATH": path, "HOME": str(t.tmp("hugo-home")), "LANG": "C", "HUGO_CACHEDIR": str(t.tmp("hugo-cache"))}
        if t.tools.go:
            env.update({k: v for k, v in go_env(t.tools.go, t.tmp("go-home")).items() if k.startswith("GO") and k != "GOFLAGS"})
        res = run(["bash", "scripts/build-docs.sh", "--destination", str(dest / "public")], env=env, cwd=repo, timeout=1800)
        if t.check(res.exit == 0, "the v1 Hugo site builds", reqs="PK-131", result=res):
            site = dest / "public"
    store_src = repo / "internal/knowledge/store.source.json"
    generated = repo / "internal/knowledge/generated"
    if not store_src.is_file():
        t.missing("internal/knowledge/store.source.json", "the knowledge store source", reqs="PK-131")
    else:
        if not t.tools.go:
            t.missing("go", "go run ./internal/knowledge/cmd/storegen --check builds the knowledge store check", reqs="PK-131")
        else:
            env = go_env(t.tools.go, t.tmp("storegen-home"))
            res = run([t.tools.go, "run", "./internal/knowledge/cmd/storegen", "--check", str(generated)], env=env, cwd=repo, timeout=1800)
            t.check(res.exit == 0, "the knowledge store builds and the committed store is current (storegen --check)", reqs="PK-131", result=res)
        manifest = json.loads(store_src.read_text())
        guide = next((g for g in manifest.get("guides", []) if g.get("id") == "processkit"), None)
        if t.check(guide is not None, "the knowledge store source registers the guide `processkit`", reqs="PK-131"):
            t.eq(guide.get("source"), GUIDE_SRC, "its source is the recipe", reqs="PK-131")
    # ---- the pages
    pages_text: dict[str, str] = {}
    page_specs = {}
    for key, spec in docs["pages"].items():
        if key.startswith("guide:"):
            page_specs["guide:processkit.md"] = (repo / GUIDE_SRC, spec, "docs/guides/processkit")
        else:
            stem = key[:-3]
            page_specs[key] = (repo / PAGES_DIR / key, spec, "docs/content-features" + ("" if stem == "_index" else f"/{stem}"))
    for key, (f, spec, urlpath) in page_specs.items():
        with t.case(key):
            if not f.is_file():
                t.missing(str(f.relative_to(repo)), "documentation page", reqs="PK-131")
                continue
            md = f.read_text()
            pages_text[key] = md
            t.check(re.search(r"^title:\s*\S", md, re.M) is not None, "the page has a title in its front matter", reqs="PK-131")
            html = None
            if site is not None:
                cand = site / urlpath / "index.html"
                html = cand.read_text() if cand.is_file() else None
                t.check(html is not None, "the built site has the page", reqs="PK-131", actual=str(cand.relative_to(site)))
            heads = [re.sub(r"\s*\{#[^}]*\}\s*$", "", h[3:]).strip() for h in sections(md)]
            have = {m.group(1) if m else re.sub(r"[^a-z0-9]+", "-", h[3:].lower()).strip("-") for h in sections(md) for m in [re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", h)]}
            for sec in spec["sections"]:
                anchor = sec.replace("_", "-")
                in_html = html_has_anchor(html, anchor)
                # the source has the anchor; with a built site the built page must have it too (Hugo minifies `id=x` unquoted)
                t.check(anchor in have and (html is None or in_html), f"level-2 section {sec} with the anchor {anchor}", reqs="PK-131", actual=heads)
            key_words = SECTION_WORDS
            for sec in spec["sections"]:
                words = key_words.get(f"guide:{sec}" if key.startswith("guide:") else f"{key}:{sec}")
                if not words:
                    continue
                body = section_by_anchor(md, sec.replace("_", "-"))
                if body is None:
                    continue
                low = norm(body).lower()
                missing = [w for w in words if norm(w).lower() not in low]
                t.eq(missing, [], f"section {sec} holds its contract words", reqs=["PK-131", "PK-160", "PK-161", "PK-162", "PK-166", "PK-167", "PK-171", "PK-176"])
    allnorm = norm("\n".join(pages_text.values()))
    for stmt in docs["requiredStatements"]:
        t.check(norm(stmt) in allnorm, f"required statement: {stmt[:80]}", reqs=["PK-131", "PK-114", "PK-160", "PK-161", "PK-162", "PK-166", "PK-167", "PK-171", "PK-173", "PK-176", "PK-151"])
    # ---- the recipe
    recipe = pages_text.get("guide:processkit.md")
    if recipe is not None:
        t.check(recipe.lstrip().startswith("---") and "title:" in recipe.split("---")[1], "the recipe has front matter with a title", reqs="PK-131")
        title = docs["pages"]["guide: processkit.md"]["title"]
        t.check(title in recipe, "the recipe carries the title 'Add processkit (or another content product) as a Dev Container Feature'", reqs="PK-131")
        snippet = section_by_anchor(recipe, "snippet") or ""
        blocks = [b for info, b in fenced_blocks(snippet) if info in ("json", "jsonc", "")]
        parsed = None
        for b in blocks:
            try:
                parsed = json.loads("\n".join(ln for ln in b.splitlines() if not ln.lstrip().startswith("//")))
                break
            except ValueError:
                continue
        if t.check(parsed is not None, "the snippet section holds a devcontainer.json snippet that parses", reqs="PK-131"):
            feats = (parsed or {}).get("features", {})
            t.eq(feats, docs["snippet"]["json"]["features"], "the snippet equals the specified snippet: the runtime Feature and the placeholder reference pinned by digest", reqs=["PK-131", "PK-161"])
            t.check(RUNTIME_KEY in feats and PLACEHOLDER_KEY in feats, "the snippet holds the runtime Feature and a placeholder reference, no invented reference", reqs=["PK-131", "PK-173"])
    # ---- the v0 table
    v0 = pages_text.get("v0-differences.md")
    if v0 is not None:
        rows = table_rows(v0)
        for m in d["v0Mapping"]:
            with t.case(f"v0 row: {m['v0'][:50]}"):
                hit = [r for r in rows if row_matches(r, m["v0"])]
                if t.check(bool(hit), "the table has a row for this v0Mapping row", reqs=["PK-132", "PK-133"]):
                    t.check(any(m["disposition"] in norm(r).lower() for r in hit), f"the row states the disposition {m['disposition']}", reqs="PK-132")
        low = norm(v0).lower()
        t.check("v1-20" in low and "recommendation" in low and "installs nothing" in low, "the page states that conversion is V1-20 and a recommendation that installs nothing", reqs=["PK-132", "PK-173"])
        t.check(("invent" in low and "digest" in low) or "does not invent" in low, "the page states that the converter invents no reference or digest", reqs="PK-173")
        t.check("agents.md" in low and "context/" in low, "the page states that a v0 context/ and AGENTS.md stay untouched", reqs="PK-173")
    # ---- the guide is served from the recipe
    if recipe is not None and store_src.is_file():
        _fm, body = front_matter_split(recipe)
        gen = generated / "guide-processkit.md"
        if t.check(gen.is_file(), "the generated store holds guide-processkit.md", reqs="PK-131"):
            t.check(gen.read_text() == body.rstrip("\n") + "\n" or gen.read_text().rstrip("\n") == body.rstrip("\n"), "the generated topic body is the recipe without its front matter", reqs="PK-131")
        index = generated / "guide-index.json"
        if index.is_file():
            idx_doc = json.loads(index.read_text())
            ids = [g.get("id") for g in (idx_doc.get("topics") or idx_doc.get("guides") or [])]
            t.check("processkit" in ids, "the generated guide index lists the topic `processkit`", reqs="PK-131", actual=ids)
        if not t.tools.aibox:
            t.missing("--aibox", "the built aibox (the guide is served by aibox mcp serve)", reqs="PK-131")
        else:
            session = MCPSession([t.tools.aibox, "mcp", "serve"], t.env(t.tmp("kh")), str(t.tmp("kcwd")))
            try:
                session.initialize()
                resp = session.request("resources/read", {"uri": "aibox://guides/v1/processkit"})
                contents = (resp.get("result") or {}).get("contents") or []
                text = contents[0].get("text") if contents else None
            except MCPError as exc:
                text = None
                t.check(False, f"mcp serve answered: {exc}", reqs="PK-131")
            finally:
                session.close()
            if t.check(isinstance(text, str), "aibox://guides/v1/processkit is served", reqs="PK-131"):
                t.check(text.rstrip("\n") == body.rstrip("\n"), "the served guide is the recipe without its front matter", reqs="PK-131")
    # ---- roadmap.yaml and the path files
    road = c.json("roadmap.yaml", base="repo")
    word = d["roadmapWording"]
    phase = next((p for g in road.get("groups", []) for p in g.get("items", []) if p.get("id") == "V1-15"), None)
    if t.check(phase is not None, "roadmap.yaml has the entry V1-15", reqs="PK-169"):
        for k in ("title", "summary", "docs"):
            t.eq(phase.get(k), word[k], f"roadmap.yaml V1-15 {k} equals roadmapWording", reqs="PK-169")
        t.eq(phase.get("dependencies"), ["V1-10"], "roadmap.yaml V1-15 depends on V1-10 only", reqs="PK-169")
        t.eq(phase.get("specs"), ["processkit-integration@v1"], "roadmap.yaml V1-15 names processkit-integration@v1 in specs", reqs="PK-169")
    demo = (road.get("demos") or {}).get("V1-15")
    if t.check(isinstance(demo, dict), "roadmap.yaml has the V1-15 demo", reqs="PK-169"):
        run_cmd = re.sub(r"\s*\([^)]*\)\s*$", "", word["demoRun"])  # R-PK-7 (SPEC DEFECT SD-3): the parenthetical of roadmapWording.demoRun is a gloss, not part of the command
        run_cmd = re.sub(r"(?<![\w./-])spec/(?=[a-z])", "docs/specs/", run_cmd)  # the frozen wording names the location before MIG-002; the roadmap names the file that exists
        t.eq(demo.get("run"), run_cmd, "the demo run is the inspect command of roadmapWording", reqs="PK-169")
        m = re.search(r"demo `expect`:\*\* (.+?)\.?\s*$", c.text("overview.md"), re.M)
        want = (m.group(1) if m else "").strip().rstrip(".")
        t.check(bool(want) and demo.get("expect", "").strip().rstrip(".").lower() == want.lower(), "the demo expect is the sentence of overview.md (Roadmap wording)", reqs="PK-169",
                expected=want, actual=demo.get("expect"))
    t.check("docs/specs/processkit-integration/v1" in c.text("scripts/spec/spec_paths.py", base="repo") and "PROCESSKIT_INTEGRATION" in c.text("scripts/spec/spec_paths.py", base="repo"),
            "scripts/spec/spec_paths.py registers the specification", reqs="PK-169")
    t.check("docs/specs/processkit-integration/v1" in c.text("scripts/spec/paths.mjs", base="repo"), "scripts/spec/paths.mjs registers the specification", reqs="PK-169")
    # ---- product-description deltas
    delta_expect = {
        "docs/product/v1/05-acceptance.md": ["third-party Dev Container Feature", "aibox-harness merge", "fixture content Feature"],
        "docs/product/v1/11-workspace-experience.md": ["third-party Dev Container Feature", "aibox-harness merge", "fixture content Feature"],
        "docs/product/v1/08-native-artifacts.md": ["devcontainer-lock.json"],
        "docs/product/v1/19-configuration-realization.md": ["Not read by aibox v1", "installs nothing"],
    }
    for edit in d["productDeltas"]["edits"]:
        f = edit["file"].split(" ")[0]
        if f == "roadmap.yaml":
            continue
        if f.startswith("ledger/"):
            continue
        with t.case(f"delta {f}"):
            text = norm(c.text(f, base="repo"))
            t.check(norm(edit["was"])[:40] not in text, "the old wording is gone", reqs="PK-131")
            for word_ in delta_expect.get(f, []):
                t.check(word_.lower() in text.lower(), f"the file holds `{word_}`", reqs="PK-131")
    ac = c.text("docs/product/v1/05-acceptance.md", base="repo")
    t.check("### AC-PK" in ac, "the identifier AC-PK is kept", reqs="PK-131")
    with t.case("delta ledger"):
        led = c.json("ledger/v0-parity/configuration.json", base="repo")
        rows = [r for r in led if isinstance(r, dict) and r.get("disposition") == "delegate-processkit"]
        t.check(len(rows) > 0, "the ledger keeps the disposition id delegate-processkit", reqs="PK-131", actual=len(rows))
        t.eq(sorted({r.get("target") for r in rows}), [NEW_DELEGATE], "every delegate-processkit row has the new target text", reqs="PK-131")
        md = c.text("ledger/v0-parity/configuration.md", base="repo")
        t.check(OLD_DELEGATE not in md and NEW_DELEGATE in md, "configuration.md holds the new target text only", reqs="PK-131")
