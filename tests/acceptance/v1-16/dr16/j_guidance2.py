"""J-GD-06 to J-GD-10, J-GD-20, J-GD-21 (guidance@v1, offline)."""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from . import contract as C
from . import gd
from .box import Box
from .core import Ctx, journey, run, parse_envelope, envelope_errors, check_result_errors
from . import mcpx
from .j_doctor1 import scan

import guidance_reference as G  # noqa: E402

FX = None


def fxdir():
    return C.GUI / "fixtures"


@journey("J-GD-06")
def g06(ctx: Ctx):
    gold = json.loads((fxdir() / "guides/lint.golden.json").read_text())
    pages = gd.guide_pages()
    base = gd.lint_ctx(None, pages)
    for key, want in gold.items():
        name = key.split(" ")[0]
        p = fxdir() / "guides" / name
        body = gd.split_page(p.read_text())[1]
        c = dict(base)
        c["id"] = "processkit" if "processkit" in name and "ordinary" not in key else "sample"
        ctx.eq(G.lint(body, c), want, f"{key}: the lint result equals the golden (oracle guidance_reference.lint)")
    # the profile of the candidate: the stale pattern
    prof_p = C.REPO / "docs-site/guide-lint.json"
    if ctx.check(prof_p.is_file(), "docs-site/guide-lint.json exists"):
        prof = json.loads(prof_p.read_text())
        want = C.interfaces("guidance")["lint"]["stale"]["textPattern"]
        pat = json.dumps(prof)
        ctx.check(want in json.dumps(prof) or json.loads(json.dumps(prof)).get("stale", {}).get("textPattern") == want, "the profile holds the stale pattern of the contract")
        changed = dict(base)
        changed["profile"] = {"stale": {"textPattern": "zzz-never-matches"}}
        body = gd.split_page((fxdir() / "guides/bad/stale-claim.md").read_text())[1]
        ctx.check("stale_claim" in G.lint(body, base) and "stale_claim" not in G.lint(body, changed), "a changed pattern changes the stale result without a code change")
    dm = C.REPO / "docs-site/docs-matrix.json"
    if dm.exists():
        m = json.loads(dm.read_text())
        pm = (m.get("stale") or {}).get("textPattern")
        pg = C.interfaces("guidance")["lint"]["stale"]["textPattern"]
        if pm:
            for sample in ("aibox.toml", "aibox sync", "aibox apply"):
                ctx.check(re.search(pm, sample) is not None and re.search(pg, sample) is not None, f"both patterns match '{sample}' (every string of the docs-matrix pattern is matched by the guide pattern)")
            ctx.check(all(x in pg for x in ("aibox\\.toml", "sync", "apply")), "the guide pattern contains the alternatives of the docs-matrix pattern")


GRAMMAR_FLAGS = None


def fenced_aibox_lines(body):
    out = []
    for blk in re.findall(r"```(?:sh|bash|shell)?\n(.*?)```", body, re.S):
        for l in blk.splitlines():
            l = l.strip()
            if l.startswith("aibox "):
                out.append(l)
    return out


def example_exit(fm, line):
    m = re.search(re.escape(line) + r"[^\n]*\n?\s*(?:exit|exitCode)\s*:\s*(\d+)", fm)
    if m:
        return int(m.group(1))
    m = re.search(re.escape(line) + r"['\"]?\s*:\s*(\d+)", fm)
    return int(m.group(1)) if m else 0


@journey("J-GD-07")
def g07(ctx: Ctx):
    cat = gd.catalog()
    gram = json.loads((fxdir() / "guides/grammar.json").read_text())
    pages = gd.guide_pages()
    n = ran = 0
    for g in cat["guides"]:
        p = C.REPO / g["source"]
        if not p.exists():
            ctx.check(False, f"{g['id']}: page exists")
            continue
        fm, body = gd.split_page(p.read_text())
        lines = fenced_aibox_lines(body)
        res = G.lint(body, gd.lint_ctx(g["id"], pages))
        ctx.check(not [r for r in res if r in ("unknown_command", "unknown_flag", "unknown_uri", "link_broken")], f"{g['id']}: every command parses and every URI and link resolves", res)
        for line in lines:
            n += 1
            m = re.search(r"examples/([A-Za-z0-9_.-]+)", line)
            if not m:
                continue
            src = C.REPO / "examples" / m.group(1)
            if not ctx.check(src.is_dir(), f"{g['id']}: the example project {m.group(0)} exists"):
                continue
            ctx.need(ctx.t.aibox, "--aibox")
            b = Box(ctx.t, "g07" + g["id"][:4], project=src)
            ctx.cleanups.append(b.cleanup)
            argv = line.split()[1:]
            argv = [b.root if a.rstrip("/") == f"examples/{m.group(1)}" or a == m.group(0) else a for a in argv]
            env = b.env() | ({"DR16_CASE": "c06-demo-fault" if "fault" in line else "c01-local-host-healthy"} if ctx.t.hint else {})
            r = b.aibox(argv, env=env)
            ran += 1
            ctx.eq(r.exit, example_exit(fm, line), f"{g['id']}: `{line}` exits as the front matter says (default 0)")
            if "--format json" in line or "--format=json" in line:
                doc, prob = parse_envelope(r.out)
                ctx.check(doc is not None and not envelope_errors(doc), f"{g['id']}: the envelope validates", (prob, envelope_errors(doc)[:2] if doc else None))
    ctx.check(n > 0, f"{n} fenced aibox lines found, {ran} run")


@journey("J-GD-08")
def g08(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    cat = gd.catalog()
    cn = "GD-CANARY-" + os.urandom(6).hex()
    ctx.t.canaries.append(cn) if hasattr(ctx.t, "canaries") and isinstance(ctx.t.canaries, list) else None
    box, s = gd.knowledge(ctx)
    for g in cat["guides"]:
        p = C.REPO / g["source"]
        if not p.exists():
            continue
        want = gd.split_page(p.read_text())[1]
        r, c = gd.read_text(s, f"aibox://guides/v1/{g['id']}")
        t = mcpx.call(s, "get_guide", {"topic": g["id"]})
        st = t["structured"] or {}
        data = st.get("data") or st
        if c:
            ctx.eq(c["text"], want, f"{g['id']}: the resource text equals the source body byte for byte")
            ctx.check(not c["text"].startswith("---"), f"{g['id']}: no front matter and nothing prefixed")
            if data.get("text") is not None:
                ctx.eq(data["text"], c["text"], f"{g['id']}: get_guide and the resource give equal text")
                ctx.eq(gd.sha(data["text"]), gd.sha(c["text"]), f"{g['id']}: equal SHA-256")
        ctx.check(t["isError"] is not True, f"{g['id']}: get_guide is not an error", str(t["raw"])[:200])
    for t_ in cat["templates"]:
        r = mcpx.read(s, f"aibox://templates/v1/{t_['id']}")
        txt = json.dumps(r)
        ctx.check("error" not in r, f"template {t_['id']}: readable", r.get("error"))
        ctx.check(cn not in txt, f"template {t_['id']}: no canary")
    s.close()
    ctx.skip("the generator refuses a hostile sample (injection phrase, hidden comment, secret shape)", "the generator is a go program (internal/knowledge/cmd/storegen) and the hostile store fixtures are proven by the v1-09 suite re-pointed to operator-interface@v4 (READINGS GD-R5)")


def tree_of(d: Path):
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


@journey("J-GD-09")
def g09(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    box, s = gd.knowledge(ctx)
    ft = fxdir() / "templates"
    man = json.loads((ft / "manifest.golden.json").read_text())
    for tid in ("feature", "local-feature"):
        want = tree_of(ft / tid)
        if tid == "feature":
            want["lib/aibox-feature.sh"] = (C.REPO / "features/lib/aibox-feature.sh").read_bytes()
        got = {}
        r = mcpx.read(s, f"aibox://templates/v1/{tid}")
        cs = ((r.get("result") or {}).get("contents")) or []
        for c in cs:
            got[c["uri"].split(f"aibox://templates/v1/{tid}/", 1)[-1]] = c["text"].encode()
        ctx.eq(sorted(got), sorted(want), f"template {tid}: the file set")
        for k, v in want.items():
            ctx.check(got.get(k) == v, f"template {tid}: {k} is byte-equal to the fixture")
    s.close()
    mj = json.loads((ft / "feature/devcontainer-feature.json").read_text())
    forb = C.load(C.REPO / "docs/specs/tool-catalog/v1/interfaces.json")["forbiddenMetadata"]
    ctx.check(not (set(forb) & set(mj)), "the manifest has none of the forbidden metadata of tool-catalog@v1", sorted(set(forb) & set(mj)))
    ctx.check("0" * 64 in (ft / "feature/install.sh").read_text(), "the placeholder digest is 64 zeros")
    ctx.check(all(k in (ft / "local-feature/.devcontainer/devcontainer.json").read_text() for k in ('"customizations"', '"aibox"')), "local-feature is a definition with the aibox customization")
    # doctor on a project that holds the template
    b = Box(ctx.t, "g09", project="projects/ok")
    ctx.cleanups.append(b.cleanup)
    d = Path(b.root, ".devcontainer/features/k9s-copy")
    shutil.rmtree(d)
    for k, v in want_tree(ft).items():
        q = d / k
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_bytes(v)
    os.chmod(d / "install.sh", 0o755)
    b.chown_tree(b.base)
    if ctx.t.hint:
        ctx.skip("doctor reports feature.adaptation digest_malformed for the template", "the stand-in takes its facts from the case file (self-test)")
        return
    r = b.aibox(b.doctor_argv("local"), env=b.env())
    doc, prob = parse_envelope(r.out)
    fs = (doc or {}).get("data", {}).get("findings", [])
    ctx.check(any(f["code"] == "feature.adaptation" and f["message"].startswith("[digest_malformed]") for f in fs), "doctor reports feature.adaptation digest_malformed on the template", [(f["code"], f["message"][:30]) for f in fs if f["status"] == "failed"])


def want_tree(ft):
    t = tree_of(ft / "feature")
    t["lib/aibox-feature.sh"] = (C.REPO / "features/lib/aibox-feature.sh").read_bytes()
    return t


@journey("J-GD-10")
def g10(ctx: Ctx):
    cat = gd.catalog()
    rs = C.REPO / "docs-site/content/docs/interfaces/resources.md"
    ctx.check(rs.is_file(), "interfaces/resources.md exists")
    t = rs.read_text() if rs.exists() else ""
    ctx.check("optional" in t.lower() and "reserved" in t.lower(), "resources.md says that the resources are optional and names the reserved identifiers")
    for g in cat["guides"]:
        ctx.check(g["id"] in t, f"resources.md lists the guide {g['id']}")
    for t_ in cat["templates"]:
        ctx.check(t_["id"] in t, f"resources.md lists the template {t_['id']}")
    import shutil as sh
    ctx.need(sh.which("hugo"), "hugo (the v1 site build needs the gate image)")
    dest = Path(ctx.t.work, "site")
    r = run(["bash", str(C.REPO / "scripts/build-docs.sh"), "--destination", str(dest)], env={**os.environ}, cwd=str(C.REPO), timeout=1200)
    ctx.check(r.exit == 0, "the v1 site builds with links and headings checked", (r.out + r.err)[-400:])
    for pth in dest.rglob("llms.txt"):
        txt = pth.read_text()
        for g in cat["guides"]:
            ctx.check(g["title"] in txt, f"{pth.name}: lists the guide {g['id']} with the index title")
        ctx.check("aibox://" in txt and "optional" in txt.lower(), "llms.txt names the resource URI as optional")
        break
    else:
        ctx.check(False, "the build contains llms.txt")


@journey("J-GD-20")
def g20(ctx: Ctx):
    fx = fxdir() / "adapt"
    prm = json.loads((fx / "params.json").read_text())
    gold = json.loads((fx / "recipe.golden.json").read_text())
    src, ad = tree_of(fx / "source"), tree_of(fx / "adapted")
    srct = {k: v.decode() for k, v in src.items()}
    out = G.apply_recipe(srct, prm["newId"], prm["version"], gold["digests"])
    ctx.eq({k: v for k, v in out.items()}, {k: v.decode() for k, v in ad.items()}, "R1 to R5 on the snapshot equal fixtures/adapt/adapted byte for byte (oracle: the reference recipe)")
    ctx.eq(sorted(k for k in ad if ad[k] != src.get(k)), gold["changedFiles"], "only devcontainer-feature.json, install.sh and lib/catalog.sh changed")
    for sk in ("R1", "R2", "R3", "R4"):
        o = G.apply_recipe(srct, prm["newId"], prm["version"], gold["digests"], skip=(sk,))
        ctx.check(o != {k: v.decode() for k, v in ad.items()}, f"omitting {sk} changes the result (the omission is detectable)")
    live = C.REPO / "features/src/kubernetes/k9s"
    if live.is_dir():
        lt = {k: v.decode() for k, v in tree_of(live).items()}
        dig = {a: G.sha(G.fixture_archive("99.0.0", a))[7:] for a in ("amd64", "arm64")}
        o = G.apply_recipe(lt, prm["newId"], "99.0.0", dig)
        ctx.eq(G.normal_form(lt, o, prm["newId"], "99.0.0", dig), [], "the live exemplar adapted to 99.0.0 is in normal form")
    guide = C.REPO / "docs-site/content/docs/guides/adapt-feature.md"
    if ctx.check(guide.exists(), "the guide adapt-feature exists"):
        body = gd.split_page(guide.read_text())[1]
        ctx.eq(re.findall(r"\(R(\d)\)", body.split("## validation")[0]), [str(i) for i in range(1, 9)], "the guide steps are R1 to R8 in order")
        proc = re.search(r"## procedure\n(.*?)\n## ", body, re.S).group(1)
        ctx.check(all(w in proc for w in ("devcontainer-feature.json", "catalog.sh", "install.sh", "devcontainer.json")), "the procedure names the files it changes")
        ctx.check(all(re.search(w, proc, re.I) for w in ("enum", "AIBOX_FEATURE_VERSIONS", "sha-?256|digest", "ascending")), "the procedure states the enum, the version list, the digests and the order")
    # doctor on the adapted tree and the variants (real binary)
    ctx.need(ctx.t.aibox, "--aibox")
    if ctx.t.hint:
        ctx.skip("doctor on the adapted tree and the three variants", "the stand-in takes its facts from the case file (self-test)")
        return
    variants = {"adapted": {}, "catalog-not-edited": {"lib/catalog.sh": src["lib/catalog.sh"]}, "digests-not-added": {"install.sh": src["install.sh"]},
                "manifest-not-edited": {"devcontainer-feature.json": src["devcontainer-feature.json"]}, "copy-missing": None}
    for name, over in variants.items():
        b = Box(ctx.t, "g20", project="projects/ok")
        ctx.cleanups.append(b.cleanup)
        d = Path(b.root, ".devcontainer/features/k9s-copy")
        shutil.rmtree(d, ignore_errors=True)
        if over is not None:
            for k, v in ad.items():
                q = d / k
                q.parent.mkdir(parents=True, exist_ok=True)
                q.write_bytes(over.get(k, v))
            os.chmod(d / "install.sh", 0o755)
        b.chown_tree(b.base)
        r = b.aibox(b.doctor_argv("local"), env=b.env())
        doc, prob = parse_envelope(r.out)
        fs = [f for f in (doc or {}).get("data", {}).get("findings", []) if f["status"] == "failed" and f["code"].startswith("feature.")]
        got = sorted((f["code"], re.match(r"\[(\w+)\]", f["message"]).group(1)) for f in fs)
        ctx.eq(got, sorted(tuple(x) for x in gold["doctor"][name]), f"doctor on the variant {name} shows the reasons of recipe.golden.json")


@journey("J-GD-21")
def g21(ctx: Ctx):
    ctx.need(ctx.t.uv, "--uv (emit-live needs uv with jsonschema 4.23.0)")
    ctx.need(ctx.t.node, "--node")
    out = Path(ctx.t.work, "emit-live")
    r = run([ctx.t.uv, "run", "--script", str(C.REPO / "scripts/spec/check-guidance-fixtures.py"), "emit-live", str(out)], env={**os.environ}, cwd=str(C.REPO), timeout=300)
    ctx.eq(r.exit, 0, "emit-live runs", (r.out + r.err)[-300:])
    exemplar = C.REPO / "features/src/kubernetes/k9s"
    before = {k: v for k, v in tree_of(exemplar).items()}
    r = run([ctx.t.node, str(C.REPO / "scripts/spec/check-adaptation-install.mjs"), str(out)], env={**os.environ}, cwd=str(C.REPO), timeout=600)
    ctx.eq(r.exit, 0, "the install check passes: the added version installs, an unlisted version and a corrupted archive fail with their codes, R3 and R4 omissions fail", (r.out + r.err)[-500:])
    ctx.eq(tree_of(exemplar), before, "the exemplar source is byte-unchanged")
    ctx.need(ctx.t.aibox, "--aibox")
    if not ctx.t.hint:
        b = Box(ctx.t, "g21", project="projects/ok")
        ctx.cleanups.append(b.cleanup)
        d = Path(b.root, ".devcontainer/features/k9s-copy")
        shutil.rmtree(d)
        shutil.copytree(out / "tree", d)
        # the project selects the version of the fixture copy (0.50.0); the live exemplar adapted to 99.0.0 lists that version instead (GD-R2)
        dj = Path(b.root, ".devcontainer/devcontainer.json")
        txt = dj.read_text()
        key = txt.index('"./features/k9s-copy"')
        dj.write_text(txt[:key] + txt[key:].replace('"version": "0.50.0"', '"version": "99.0.0"', 1))
        b.chown_tree(b.base)
        r = b.aibox(["inspect", "--context", "local", "--project", b.root, "--format", "json"], env=b.env())
        ctx.check("k9s-copy" in r.out, "inspect lists the copy")
        r = b.aibox(b.doctor_argv("local"), env=b.env())
        doc, prob = parse_envelope(r.out)
        ctx.check(doc is not None and not [f for f in doc["data"]["findings"] if f["status"] == "failed" and f["severity"] == "error" and f["code"].startswith("feature.")], "doctor shows no failed error for the adapted copy", prob)
        for omit in ("omit-R1", "omit-R2"):
            pass
    guide = C.REPO / "docs-site/content/docs/guides/adapt-feature.md"
    body = gd.split_page(guide.read_text())[1] if guide.exists() else ""
    ctx.eq(re.findall(r"\(R(\d)\)", body.split("## validation")[0]), [str(i) for i in range(1, 9)], "the guide markers are R1 to R8 in order")
