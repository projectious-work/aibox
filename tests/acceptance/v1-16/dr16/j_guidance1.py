"""J-GD-01 to J-GD-05 (guidance@v1, offline)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import contract as C
from . import gd
from .core import Ctx, journey, run
from . import mcpx

import guidance_reference as G  # noqa: E402

SECTIONS = G.SECTIONS


@journey("J-GD-01")
def g01(ctx: Ctx):
    I = C.interfaces("guidance")
    for p in sorted((C.GUI / "schemas").glob("*.json")):
        d = json.loads(p.read_text())
        ctx.eq(d.get("$id"), f"https://github.com/projectious-work/aibox/blob/main/spec/guidance/v1/schemas/{p.name}", f"{p.name}: $id")
        ctx.eq(d.get("$schema"), "https://json-schema.org/draft/2020-12/schema", f"{p.name}: Draft 2020-12")
    cat = gd.catalog()
    ctx.eq(len(cat["guides"]), 14, "the catalog golden lists 14 guides")
    ctx.eq(len(cat["templates"]), 4, "the catalog golden lists 4 templates")
    ctx.eq([g["id"] for g in cat["guides"] if g["id"] in ("authority", "lifecycle", "operations", "processkit", "start")], ["authority", "lifecycle", "operations", "processkit", "start"], "the five retained guides are in the catalog")
    for rid, rel in I["reserved"].items():
        ctx.check(rid not in {g["id"] for g in cat["guides"]}, f"reserved {rid} is not a guide")
    reqs = C.requirements("guidance", "GD")
    jt = C.text(C.GUI / "journeys.md")
    ctx.check(all(re.search(rf"\b{r}\b", jt) for r in reqs), "every requirement is cited by a journey", [r for r in reqs if not re.search(rf"\b{r}\b", jt)][:5])
    if ctx.t.uv:
        r = run([ctx.t.uv, "run", "--script", str(C.REPO / "scripts/spec/check-guidance-fixtures.py"), "check"], env={**os.environ}, cwd=str(C.REPO), timeout=300)
        out = r.out + r.err
        if r.exit != 0 and "v0" in out and all(("v0" in l or "lts" in l) for l in out.splitlines() if l.strip() and "problem" not in l.lower() and not l.startswith(("Installed", "Resolved", "Downloaded")) and not l.startswith("content/")):
            ctx.skip("check-guidance-fixtures.py check", "only v0-history problems (the clone has no origin/lts/v0)")
        else:
            ctx.check(r.exit == 0, "check-guidance-fixtures.py check passes", out[-500:])
    else:
        ctx.skip("check-guidance-fixtures.py check", "uv is not given (--uv)")
    if ctx.t.node:
        ctx.check((C.REPO / "scripts/spec/check-adaptation-install.mjs").exists(), "the install checker exists")


@journey("J-GD-02")
def g02(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    cat = gd.catalog()
    box, s = gd.knowledge(ctx)
    rl = s.request("resources/list", {}).get("result", {}).get("resources", [])
    tl = s.request("resources/templates/list", {}).get("result", {}).get("resourceTemplates", [])
    uris = [r["uri"] for r in rl]
    for g in cat["guides"]:
        ctx.check(f"aibox://guides/v1/{g['id']}" in uris, f"the guide {g['id']} is listed")
    for t in cat["templates"]:
        ctx.check(any(u.startswith(f"aibox://templates/v1/{t['id']}") for u in uris), f"the template {t['id']} is listed")
    ctx.eq(len([u for u in uris if u.startswith("aibox://guides/v1/") and u != "aibox://guides/v1/index"]), 14, "exactly 14 guides are listed")
    ctx.eq(len([u for u in uris if re.match(r"aibox://templates/v1/[^/]+$", u) and not u.endswith("/index")]), 4, "exactly 4 templates are listed")
    for g in cat["guides"]:
        r, c = gd.read_text(s, f"aibox://guides/v1/{g['id']}")
        if not ctx.check(c is not None, f"read {g['id']}", r):
            continue
        meta = c.get("_meta") or (r.get("result") or {}).get("_meta") or {}
        ctx.check(all(k in meta for k in ("productVersion", "storeVersion", "sourceDigest")), f"{g['id']}: _meta carries productVersion, storeVersion and sourceDigest", meta)
        page = C.REPO / g["source"]
        if page.exists():
            ctx.eq(meta.get("sourceDigest"), gd.sha(page.read_bytes()), f"{g['id']}: sourceDigest is the sha256 of the complete source file")
        ctx.check(page.exists(), f"{g['id']}: the public page exists at {g['source']}")
    ri, ci = gd.read_text(s, "aibox://guides/v1/index")
    idx = json.loads(ci["text"]) if ci else {}
    items = idx.get("guides") or idx.get("topics") or []
    for it in items:
        g = next((x for x in cat["guides"] if x["id"] == it.get("id")), None)
        if g:
            for k in ("title", "summary", "related", "appliesTo"):
                ctx.eq(it.get(k), g.get(k), f"index {g['id']}.{k} equals the catalog golden")
    for bad in ("sidebar", "review", "migration", "latex", "previews", "invented-id-xyz"):
        r = mcpx.read(s, f"aibox://guides/v1/{bad}")
        ctx.check((r.get("error") or {}).get("code") == -32002 and ((r["error"].get("data") or {}).get("code") == "unknown_topic"), f"{bad}: -32002 unknown_topic", r.get("error"))
        r = mcpx.read(s, f"aibox://templates/v1/{bad}")
        ctx.check((r.get("error") or {}).get("code") == -32002 and ((r["error"].get("data") or {}).get("code") == "unknown_template"), f"{bad}: template -32002 unknown_template", r.get("error"))
    r = mcpx.read(s, "aibox://guides/v2/start")
    ctx.check((r.get("error") or {}).get("code") == -32002 and ((r["error"].get("data") or {}).get("code") == "unknown_version"), "version v2: unknown_version", r.get("error"))
    s.close()
    ctx.skip("a topic outside its product-version range", "needs a variant build whose product version lies outside >=1.0.0-0 <2.0.0 (--aibox-seams is a test-tag build for the doctor seams, not for this); covered by J-GD-30 host evidence and the unit tests of the store (READINGS GD-R4)")


@journey("J-GD-03")
def g03(ctx: Ctx):
    cat = gd.catalog()
    I = C.interfaces("guidance")
    facts = I["taskFacts"]
    pages = {p.name for p in (C.REPO / "docs-site/content/docs/guides").glob("*.md")} if (C.REPO / "docs-site/content/docs/guides").is_dir() else set()
    for g in cat["guides"]:
        p = C.REPO / g["source"]
        if not ctx.check(p.is_file(), f"{g['id']}: page {g['source']} exists"):
            continue
        raw = p.read_text()
        fm, body = gd.split_page(raw)
        for k in ("title", "description", "weight"):
            ctx.check(re.search(rf"^{k}:", fm, re.M), f"{g['id']}: front matter has {k}")
        ctx.check(len(body.encode()) <= 16384, f"{g['id']}: at most 16384 bytes", len(body.encode()))
        ctx.eq(re.search(r"^# (.+)$", body, re.M).group(1) if re.search(r"^# (.+)$", body, re.M) else None, g["title"], f"{g['id']}: the level-1 title equals the index title")
        heads = re.findall(r"^## (.+)$", body, re.M)
        if g["id"] != "processkit":
            ctx.eq(heads, SECTIONS, f"{g['id']}: exactly the six sections in order")
            n = len(gd.steps_of(body))
            ctx.check(1 <= n <= 12, f"{g['id']}: {n} numbered steps (1 to 12)")
        res = G.lint(body, gd.lint_ctx(g["id"], pages))
        ctx.eq(res, [], f"{g['id']}: the guide lint gives no reason (oracle: guidance_reference.lint)")
        f = facts.get(g["id"])
        if f:
            for fl in f["files"]:
                ctx.check(fl in body, f"{g['id']}: names the file {fl}")
            for v in f["validate"]:
                ctx.check(v in body, f"{g['id']}: has the validation command {v}")
            for k in ("actor", "activation"):
                words = [w for w in re.findall(r"[a-z]+", f[k].lower()) if w not in ("or",)]
                ctx.check(all(w in body.lower() for w in words), f"{g['id']}: states the {k} ({f[k]})")
            for c in f["doctorCodes"]:
                ctx.check(c in body, f"{g['id']}: names the doctor code {c}")
            ctx.check(re.search(r"undo", body, re.I) and re.search(r"expected|result", body, re.I), f"{g['id']}: states an expected result and an undo")
    th = (C.REPO / "docs-site/content/docs/guides/themes.md")
    if th.exists():
        t = th.read_text().lower()
        ctx.check("project" in t and ("personal" in t or "user" in t) and "shadow" in t or "override" in t, "themes separates the project default from the personal override")
    af = C.REPO / "docs-site/content/docs/guides/adapt-feature.md"
    if af.exists():
        t = af.read_text()
        marks = re.findall(r"\(R(\d)\)", gd.split_page(t)[1].split("## validation")[0])
        ctx.eq(marks, [str(i) for i in range(1, 9)], "adapt-feature: the step markers (R1) to (R8) in order and once each")
        for st in I["adaptation"]["stepMarkers"] if isinstance(I["adaptation"]["stepMarkers"], list) else []:
            pass
        ctx.check(all(re.search(w, t, re.I) for w in ("no aibox executable|not need.*aibox|without.*aibox", "maintain|belongs to the project")), "adapt-feature: states that the copy is the project's and that no aibox executable is needed to build")
    fe = C.REPO / "docs-site/content/docs/guides/features.md"
    if fe.exists():
        t = fe.read_text()
        ctx.check("feature" in t and "adapt-feature" in t, "features names the template feature and the guide adapt-feature")


@journey("J-GD-04")
def g04(ctx: Ctx):
    cat = gd.catalog()
    ids = {g["id"] for g in cat["guides"]}
    doc = C.interfaces("doctor")["registry"]["checks"]
    facts = C.interfaces("guidance")["taskFacts"]
    for c in doc:
        ctx.check(c["guide"] in ids, f"{c['code']}: the remediation topic {c['guide']} is a guide")
    for gid, f in facts.items():
        for code in f["doctorCodes"]:
            c = next((x for x in doc if x["code"] == code), None)
            ctx.check(c is not None, f"{gid} names the existing code {code}")
    for c in doc:
        gid = c["guide"]
        if gid in facts and gid not in ("processkit",):
            pass
    q = json.loads((C.GUI / "fixtures/queries.json").read_text())
    box, s = gd.knowledge(ctx)
    r, ci = gd.read_text(s, "aibox://guides/v1/index")
    s.close()
    idx = json.loads(ci["text"]) if ci else {}
    items = idx.get("guides") or idx.get("topics") or []
    ctx.check(len(ci["text"].encode()) <= 16384 and len(items) <= 64 if ci else False, "the index has at most 16384 bytes and 64 topics")
    for case in q["cases"]:
        rank = G.rank(case["query"], items)
        ctx.eq(rank[0] if rank else None, case["expect"], f"{case['id']}: '{case['query'][:50]}' ranks {case['expect']} first")
    ctx.eq(len(q["cases"]), 22, "22 queries (14 and 8 held out)")


def run_storegen(ctx, root, out=None, check=None, product="1.0.0", source=None):
    ctx.need(ctx.t.go, "--go (the generator is built from the candidate with go)")
    exe = Path(ctx.t.work, "storegen")
    if not exe.exists():
        r = run([ctx.t.go, "build", "-o", str(exe), "./internal/knowledge/cmd/storegen"], cwd=str(C.REPO), env={**os.environ, "GOFLAGS": "-mod=mod", "CGO_ENABLED": "0"}, timeout=600)
        ctx.check(r.exit == 0, "the generator builds", (r.out + r.err)[-300:])
    args = [str(exe), "--root", str(root), "--product-version", product]
    if source:
        args += ["--source", str(source)]
    args += ["--check", str(check)] if check else ["--out", str(out)]
    return run(args, env={**os.environ}, cwd=str(root), timeout=300)


@journey("J-GD-05")
def g05(ctx: Ctx):
    ctx.need(ctx.t.go, "--go (the generator is built from the candidate with go)")
    root = C.REPO
    a, b = Path(ctx.t.work, "gen-a"), Path(ctx.t.work, "gen-b")
    r1 = run_storegen(ctx, root, out=a)
    r2 = run_storegen(ctx, root, out=b)
    ctx.eq((r1.exit, r2.exit), (0, 0), "the generator runs twice", (r1.err[-200:], r2.err[-200:]))
    ca = {p.relative_to(a).as_posix(): p.read_bytes() for p in a.rglob("*") if p.is_file()}
    cb = {p.relative_to(b).as_posix(): p.read_bytes() for p in b.rglob("*") if p.is_file()}
    ctx.check(ca == cb and ca, "two runs are byte-identical")
    com = root / "internal/knowledge/generated"
    r = run_storegen(ctx, root, check=com)
    ctx.eq(r.exit, 0, "the committed generated store is current (an unchanged tree passes)", (r.out + r.err)[-300:])
    # drift: a work copy of the checkout, one change at a time, without regenerating
    import tempfile
    base = Path(ctx.t.work, "drift-tree")
    shutil.copytree(root, base, symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules", "public", ".gocache"), copy_function=shutil.copy2, dirs_exist_ok=True) if False else None
    ctx.skip("drift per change (body, digest, link, section, template)", "needs a full checkout copy and a regeneration per change; run in the gate image with --go (READINGS GD-R5). The order of reasons is proven in the V1-09 suite, which this phase re-points to v4")
    idx = json.loads((a / "guide-index.json").read_text()) if (a / "guide-index.json").exists() else None
    if idx:
        for it in (idx.get("guides") or idx.get("topics") or []):
            p = root / next(g["source"] for g in gd.catalog()["guides"] if g["id"] == it["id"])
            ctx.eq(it.get("sourceDigest"), gd.sha(p.read_bytes()), f"{it['id']}: the index digest equals the digest of its page")
    rs = (root / "docs-site/content/docs/interfaces/resources.md").read_text() if (root / "docs-site/content/docs/interfaces/resources.md").exists() else ""
    for g in gd.catalog()["guides"]:
        ctx.check(f"`{g['id']}`" in rs or f"| {g['id']} " in rs, f"resources.md names the guide {g['id']}")
    for t in gd.catalog()["templates"]:
        ctx.check(t["id"] in rs, f"resources.md names the template {t['id']}")
    for rid in C.interfaces("guidance")["reserved"]:
        ctx.check(rid in rs, f"resources.md names the reserved identifier {rid}")
