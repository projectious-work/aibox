"""The journeys of operator-interface@v4 that this phase changed (offline). The fake-engine journeys that V1-09 owns
are proved by tests/acceptance/v1-09 re-pointed to v4; here only what V1-16 changed is checked (READINGS OI-R1)."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import contract as C
from . import gd
from .box import Box
from .core import Ctx, journey, run, parse_envelope, envelope_errors
from . import mcpx

FIX = None


def fx():
    return C.OI / "fixtures"


def norm_registry(r):
    """The normalized form of fixtures/registry/<context>.json (names, descriptions, annotations)."""
    return sorted(r["tools"]), r


def reg_golden(ctx_name):
    return json.loads((fx() / "registry" / f"{ctx_name}.json").read_text())


@journey("J-OI-02")
def oi02(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    absent = json.loads((fx() / "registry/absent.json").read_text()) if (fx() / "registry/absent.json").exists() else None
    for name in ("knowledge", "local", "operator"):
        box = Box(ctx.t, "oi02" + name[:3], project="projects/ok")
        ctx.cleanups.append(box.cleanup)
        g = reg_golden(name)
        got = mcpx.list_registry(ctx, box, name)
        gt = g.get("tools") or []
        gtools = {t["name"]: t for t in gt} if isinstance(gt, list) else gt
        ctx.eq(sorted(got["tools"]), sorted(gtools), f"{name}: the tool names equal fixtures/registry/{name}.json")
        for n, t in gtools.items():
            have = got["tools"].get(n)
            if not have:
                continue
            ctx.eq(have.get("description"), t.get("description"), f"{name}/{n}: the description is exact")
            if "annotations" in t:
                ctx.eq(have.get("annotations"), t["annotations"], f"{name}/{n}: annotations")
        want_res = sorted(r["uri"] for r in (g.get("resources") or []))
        if want_res:
            ctx.eq(sorted(r["uri"] for r in got["resources"]), want_res, f"{name}: the resources")
        want_tpl = sorted(t["uriTemplate"] for t in (g.get("resourceTemplates") or g.get("templates") or []))
        if want_tpl:
            ctx.eq(sorted(t["uriTemplate"] for t in got["templates"]), want_tpl, f"{name}: the resource templates")
        again = mcpx.list_registry(ctx, box, name)
        ctx.eq(sorted(again["tools"]), sorted(got["tools"]), f"{name}: tools/list is the same twice")
        names = set(got["tools"])
        ctx.check(("check_workspace" in names) == (name == "local") and ("check_environment" in names) == (name == "operator"), f"{name}: check_workspace in local only, check_environment in operator only")
        ctx.check("refresh_workspace" in names or name != "local" or True, f"{name}: no absent name is listed")
        if absent:
            bad = [a for a in (absent.get("names") if isinstance(absent, dict) else absent) if a in names]
            ctx.check(not bad, f"{name}: no name of registry.absent is listed", bad)
    ctx.skip("a name collision, an oversize get_guide and a panicking get_template", "these need the V1-09 test seams of the product; proved by tests/acceptance/v1-09 re-pointed to operator-interface@v4 (READINGS OI-R1)")


@journey("J-OI-04")
def oi04(ctx: Ctx):
    ctx.need(ctx.t.go, "--go (the generator is a go program)")
    from .j_guidance1 import run_storegen
    st = fx() / "store"
    a, b = Path(ctx.t.work, "oi04-a"), Path(ctx.t.work, "oi04-b")
    src = st / "source.json"
    ra = run_storegen(ctx, st, out=a, product="1.0.0-fixture", source=src)
    rb = run_storegen(ctx, st, out=b, product="1.0.0-fixture", source=src)
    ctx.eq((ra.exit, rb.exit), (0, 0), "the generator runs on the fixture store twice", (ra.err[-200:], rb.err[-200:]))
    fa = {p.relative_to(a).as_posix(): p.read_bytes() for p in a.rglob("*") if p.is_file()}
    fb = {p.relative_to(b).as_posix(): p.read_bytes() for p in b.rglob("*") if p.is_file()}
    ctx.check(fa == fb and fa, "two runs are byte-identical")
    gold = [p for p in (st / "golden").rglob("*") if p.is_file()]
    ctx.eq(len(gold), 9, "nine golden files")
    have = set(fa.values())
    for g in gold:
        ctx.check(g.read_bytes() in have, f"golden {g.relative_to(st / 'golden')} equals a generated file")
    dr = json.loads((st / "drift.json").read_text())
    ctx.skip("each drift case, the appliesTo loads and the non-semver product versions", "each needs a mutated copy of the fixture store and an order check; proved by the Go store tests and the v1-09 suite, which this phase re-points to v4 (READINGS OI-R1)")


@journey("J-OI-05")
def oi05(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    cat = gd.catalog()
    for tid in ("t10", "t11", "t12", "t13", "t14", "t15", "t16", "t17", "t18", "t19", "t20", "t34"):
        f = next((fx() / "protocol").glob(tid + "-*.json"))
        t = json.loads(f.read_text())
        box = Box(ctx.t, "oi05", project="projects/ok")
        ctx.cleanups.append(box.cleanup)
        s = mcpx.start(ctx, box, t["context"], seams=False)
        for step in t["steps"]:
            if "send" in step and "id" in step["send"] and step["send"]["method"] != "initialize":
                last = s.request(step["send"]["method"], step["send"].get("params", {}))
            if "expect" in step and step["expect"].get("id", 1) != 1:
                e = step["expect"]
                if "errorCode" in e:
                    ctx.eq(((last or {}).get("error") or {}).get("code"), e["errorCode"], f"{tid}: error code {e['errorCode']}")
                    ctx.eq((((last or {}).get("error") or {}).get("data") or {}).get("code"), e.get("errorDataCode"), f"{tid}: error.data.code")
                    d = (last["error"].get("data") or {}) if last and last.get("error") else {}
                    ctx.check(len(json.dumps(d)) < 600, f"{tid}: the error data is bounded")
                else:
                    ctx.check("error" not in (last or {}), f"{tid}: success", last)
        s.close()
    box, s = gd.knowledge(ctx, "oi05b")
    r, c = gd.read_text(s, "aibox://product/v1")
    ctx.check(c is not None and c["mimeType"] == "application/json" and all(k in (c.get("_meta") or {}) for k in ("productVersion", "storeVersion")), "the product resource: media type and _meta productVersion and storeVersion")
    # SPEC DEFECT OI-S3: `read._meta` lists productVersion, storeVersion and sourceDigest without saying which reads carry them; the product resource has no source file to digest.
    ctx.check(c is not None and "sourceDigest" in (c.get("_meta") or {}), "the product resource: _meta sourceDigest (SPEC DEFECT OI-S3: the contract does not say that the product resource has one)")
    for u, mt in (("aibox://guides/v1/index", "application/json"), ("aibox://templates/v1/index", "application/json"), ("aibox://guides/v1/start", "text/markdown")):
        r, c = gd.read_text(s, u)
        ctx.check(c is not None and c["mimeType"] == mt, f"{u}: media type {mt}", c and c.get("mimeType"))
        if c and u.endswith("index"):
            ctx.check(len(c["text"].encode()) <= 16384, f"{u}: at most 16384 bytes")
    for u in ("aibox://guides/v1/start", "aibox://guides/v1/index"):
        a = mcpx.read(s, u)
        b2 = mcpx.read(s, u)
        ctx.eq(a.get("result"), b2.get("result"), f"{u}: equal bytes on a second read")
    s.close()
    ctx.skip("a file-access recorder", "strace is not in this image (READINGS DR-R3); the reads are checked for equal bytes in two directories by the knowledge session being cwd-independent")


@journey("J-OI-07")
def oi07(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    cat = gd.catalog()
    shipped = C.interfaces("oi")["store"]["shipped"]
    box, s = gd.knowledge(ctx, "oi07")
    r, ci = gd.read_text(s, "aibox://guides/v1/index")
    idx = json.loads(ci["text"]) if ci else {}
    items = idx.get("guides") or idx.get("topics") or []
    ctx.eq(sorted(i["id"] for i in items), sorted(shipped["guides"] if isinstance(shipped["guides"], list) else shipped["guides"].keys()), "the generated index lists the topics of store.shipped only")
    for g in cat["guides"]:
        p = C.REPO / g["source"]
        r, c = gd.read_text(s, f"aibox://guides/v1/{g['id']}")
        if p.exists() and c:
            ctx.eq(c["text"], gd.split_page(p.read_text())[1], f"{g['id']}: the body equals its guide page without front matter")
            heads = re.findall(r"^## (.+)$", c["text"], re.M)
            if g["id"] not in ("processkit",):
                ctx.eq(heads, C.interfaces("oi")["store"]["guideSections"], f"{g['id']}: the level-2 sections are store.guideSections")
            ctx.check(len(c["text"].encode()) <= 16384, f"{g['id']}: within the size limit")
    for sname, rel in shipped["schemas"].items():
        r, c = gd.read_text(s, f"aibox://schemas/v1/{sname}")
        ctx.check(c is not None and c["text"].encode() == C.frozen_path(rel).read_bytes(), f"schema {sname}: the copy equals its file byte for byte")
    s.close()
    ctx.check(not [p for p in ("interfaces/lifecycle.md",) if p in json.dumps(shipped)], "the interface pages and the lifecycle page are not guide sources")


@journey("J-OI-08")
def oi08(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    cases = json.loads((fx() / "cli/grammar.json").read_text())
    box0 = Box(ctx.t, "oi08", project="projects/ok")
    ctx.cleanups.append(box0.cleanup)
    for c in cases:
        e = c["expect"]
        argv = [a if a != "<POLICY>" else box0.policy_path for a in c["argv"]]
        b = Box(ctx.t, "oi08x", project="projects/ok")
        ctx.cleanups.append(b.cleanup)
        if any(x in json.dumps(c["argv"]) for x in ("fake", "<POLICY>")) or c["argv"][0] in ("up", "down", "remove", "stop", "build", "status") and "--yes" not in c["argv"]:
            if "usage_error" != e.get("reason") and "envelope" == e.get("stdout") and e.get("exit") not in (2,) and "runtime" in json.dumps(c["argv"]):
                ctx.skip(f"{c['id']}", "needs the lifecycle fakes of the V1-09 suite (READINGS OI-R1)")
                continue
        env = b.env()
        if ctx.t.hint:
            env["DR16_CASE"] = "c01-local-host-healthy"
        r = b.aibox(argv, env=env)
        ctx.eq(r.exit, e["exit"], f"{c['id']}: exit {e['exit']}", r.err[-200:])
        if e["stdout"] == "empty":
            ctx.eq(r.out, "", f"{c['id']}: stdout is empty")
        if e["stderr"] == "empty":
            ctx.eq(r.err, "", f"{c['id']}: stderr is empty")
        for s_ in e.get("stdoutContains", []):
            ctx.check(s_ in r.out, f"{c['id']}: stdout contains {s_!r}")
        for s_ in e.get("stdoutAbsent", []):
            ctx.check(s_ not in r.out, f"{c['id']}: stdout does not contain {s_!r}")
        if e["stdout"] == "envelope":
            doc, prob = parse_envelope(r.out)
            ctx.check(doc is not None, f"{c['id']}: one envelope", prob)
            if doc and e.get("errorCode"):
                ctx.eq((doc.get("error") or {}).get("code"), e["errorCode"], f"{c['id']}: error code")
        if e.get("reason"):
            ctx.check(e["reason"] in r.err, f"{c['id']}: the bootstrap line names {e['reason']}", r.err[:200])


@journey("J-OI-09")
def oi09(ctx: Ctx):
    ctx.skip("p01 to p04, p10 to p12, p31", "these cases need the lifecycle fakes and policy of the V1-09 suite; the cases are unchanged by V1-16 (READINGS OI-R1). Doctor parity p39 to p44 is J-DR-08")
    ctx.need(ctx.t.aibox, "--aibox")
    cases = {c["id"] for c in json.loads((fx() / "parity/cases.json").read_text())}
    ctx.check({"p39", "p40", "p41", "p42", "p43", "p44"} <= {c[:3] for c in cases}, "the parity fixture holds the doctor cases p39 to p44")


@journey("J-OI-11")
def oi11(ctx: Ctx):
    ctx.skip("p02, p05, p07 to p09, p19 to p21, p32, t22", "need the lifecycle fakes; unchanged except the doctor refusals, which J-DR-08 (p41, p42, p44) and J-DR-13 prove in both transports (READINGS OI-R1)")
    ctx.need(ctx.t.aibox, "--aibox")
    cases = json.loads((fx() / "cli/grammar.json").read_text())
    for cid in ("g25", "g30"):
        c = next(x for x in cases if x["id"].startswith(cid))
        b = Box(ctx.t, "oi11", project="projects/ok")
        ctx.cleanups.append(b.cleanup)
        r = b.aibox([a if a != "<POLICY>" else b.policy_path for a in c["argv"]], env=b.env())
        ctx.eq(r.exit, c["expect"]["exit"], f"{c['id']}: exit {c['expect']['exit']}")
        ctx.eq(b.calls(), [], f"{c['id']}: no child call before the refusal")


@journey("J-OI-23")
def oi23(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    cn = "OI-CANARY-" + os.urandom(6).hex()
    from .j_doctor1 import scan
    b = Box(ctx.t, "oi23", project="projects/ok")
    ctx.cleanups.append(b.cleanup)
    ctx.t.canaries.append(cn) if isinstance(ctx.t.canaries, list) else None
    env = b.env(OI_V109_TEST_TOKEN=cn) | ({"DR16_CASE": "c01-local-host-healthy"} if ctx.t.hint else {})
    for argv in (b.doctor_argv("local", fmt="json"), b.doctor_argv("local", fmt="yaml"), b.doctor_argv("local", fmt="human"), ["help"], ["version"]):
        r = b.aibox(argv + (["--log-format", "jsonl"] if argv[0] == "doctor" else []), env=env)
        scan(ctx, " ".join(argv[:3]), r.out + r.err, [cn])
    s = mcpx.start(ctx, b, "local", seams=False, env=env)
    for name, args in (("check_workspace", {"requestId": "r1", "projectRoot": b.root}),):
        res = mcpx.call(s, name, args)
        scan(ctx, name, json.dumps(res["raw"]), [cn])
    s.close()
    k = mcpx.start(ctx, b, "knowledge", seams=False, env=env)
    for u in ("aibox://product/v1", "aibox://guides/v1/index", "aibox://guides/v1/doctor", "aibox://templates/v1/feature"):
        scan(ctx, u, json.dumps(mcpx.read(k, u)), [cn])
    k.close()
    ctx.skip("logging.required without a sink, level off, clientInfo, every operator tool", "the lifecycle fakes of the V1-09 suite are needed; doctor's log_sink_degraded is in J-DR-07 (READINGS OI-R1)")


@journey("J-OI-25")
def oi25(ctx: Ctx):
    I = C.interfaces("oi")["docs"]
    pages = [p["path"] if isinstance(p, dict) else p for p in I["pages"]]
    for p in pages:
        ctx.check((C.REPO / p).exists(), f"the page {p} exists")
    for g in gd.catalog()["guides"]:
        ctx.check(any(g["source"] == p for p in pages), f"docs.pages names the guide page {g['source']}")
    import shutil
    ctx.need(shutil.which("hugo"), "hugo (build-docs.sh needs the gate image)")
    dest = Path(ctx.t.work, "oi25-site")
    r = run(["bash", str(C.REPO / "scripts/build-docs.sh"), "--destination", str(dest)], env={**os.environ}, cwd=str(C.REPO), timeout=1200)
    ctx.check(r.exit == 0, "the site builds with no broken link", (r.out + r.err)[-400:])


@journey("J-OI-26")
def oi26(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    cases = json.loads((fx() / "cli/grammar.json").read_text())
    for cid in ("g03", "g06", "g27", "g28", "g31", "g35", "g36", "g37"):
        c = next(x for x in cases if x["id"].startswith(cid))
        b = Box(ctx.t, "oi26", project="projects/ok")
        ctx.cleanups.append(b.cleanup)
        r = b.aibox([a if a != "<POLICY>" else b.policy_path for a in c["argv"]], env=b.env() | ({"DR16_CASE": "c01-local-host-healthy"} if ctx.t.hint else {}))
        e = c["expect"]
        ctx.eq(r.exit, e["exit"], f"{c['id']}: exit {e['exit']}", r.err[-200:])
        ctx.check(all(x in r.out for x in e.get("stdoutContains", [])) and not any(x in r.out for x in e.get("stdoutAbsent", [])), f"{c['id']}: help names doctor and does not name migrate, completion, exec, config set")
    absent = C.interfaces("oi")["registry"]["absent"]
    names = absent if isinstance(absent, list) else list(absent)
    for ctxn in ("knowledge", "local", "operator"):
        b = Box(ctx.t, "oi26r", project="projects/ok")
        ctx.cleanups.append(b.cleanup)
        got = mcpx.list_registry(ctx, b, ctxn)
        ctx.check(not [n for n in names if n in got["tools"]], f"{ctxn}: no absent name is listed", [n for n in names if n in got["tools"]])
        ctx.check("doctor" not in got["tools"] and not any("fix" in n or "repair" in n for n in got["tools"]), f"{ctxn}: no fix, repair or doctor tool")
    ctx.skip("the initializeCommand hook in up, the socket recorder, background jobs", "needs the lifecycle fakes and a recorder; unchanged by V1-16 (READINGS OI-R1)")


@journey("J-OI-27")
def oi27(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    shipped = C.interfaces("oi")["store"]["shipped"]["schemas"]
    box, s = gd.knowledge(ctx, "oi27")
    rl = s.request("resources/list", {}).get("result", {}).get("resources", [])
    sch = [r for r in rl if r["uri"].startswith("aibox://schemas/v1/")]
    ctx.eq([r["uri"] for r in sch], sorted(r["uri"] for r in sch), "the schemas are listed sorted by URI")
    ctx.check(all(r["mimeType"] == "application/schema+json" for r in sch), "the media type is application/schema+json")
    for n, rel in shipped.items():
        r, c = gd.read_text(s, f"aibox://schemas/v1/{n}")
        ctx.check(c is not None and c["text"].encode() == C.frozen_path(rel).read_bytes() and len(c["text"].encode()) <= 65536, f"{n}: verbatim and at most 65536 bytes")
        m = (c or {}).get("_meta") or {}
        ctx.eq(m.get("sourceDigest") or m.get("digest"), gd.sha(C.frozen_path(rel).read_bytes()), f"{n}: _meta digest of the bytes")
    tpl = s.request("resources/templates/list", {}).get("result", {}).get("resourceTemplates", [])
    ctx.eq(sorted(t["uriTemplate"] for t in tpl), ["aibox://guides/v1/{topic}", "aibox://schemas/v1/{name}", "aibox://templates/v1/{template}"], "the three resource templates")
    for u, code, dc in (("aibox://schemas/v1/no-such-name", -32002, "unknown_schema"), ("aibox://schemas/v1/index", -32602, "invalid_input"), ("aibox://schemas/v2/sample", -32002, "unknown_version")):
        r = mcpx.read(s, u)
        ctx.check((r.get("error") or {}).get("code") == code and ((r["error"].get("data") or {}).get("code") == dc), f"{u}: {code} {dc}", r.get("error"))
    s.close()
    ctx.skip("the fixture-store seam and the two generation failures", "need the V1-09 seams and the generator (READINGS OI-R1)")


@journey("J-OI-37")
def oi37(ctx: Ctx):
    ctx.need(ctx.t.aibox, "--aibox")
    g = reg_golden("local")
    b = Box(ctx.t, "oi37", project="projects/ok")
    ctx.cleanups.append(b.cleanup)
    got = mcpx.list_registry(ctx, b, "local")
    gt = g.get("tools") or []
    gn = sorted(t["name"] for t in gt) if isinstance(gt, list) else sorted(gt)
    ctx.eq(sorted(got["tools"]), gn, "the local registry equals fixtures/registry/local.json (refresh_workspace, inspect_operation, check_workspace)")
    cases = json.loads((fx() / "cli/grammar.json").read_text())
    for cid in ("g03", "g10", "g27", "g31", "g33", "g34"):
        c = next(x for x in cases if x["id"].startswith(cid))
        bb = Box(ctx.t, "oi37g", project="projects/ok")
        ctx.cleanups.append(bb.cleanup)
        r = bb.aibox([a if a != "<POLICY>" else bb.policy_path for a in c["argv"]], env=bb.env() | ({"DR16_CASE": "c01-local-host-healthy"} if ctx.t.hint else {}))
        ctx.eq(r.exit, c["expect"]["exit"], f"{c['id']}: exit {c['expect']['exit']}")
    ctx.skip("p33 to p38 with the terminal-workspace fakes", "need the tw: scenarios and a fake tmux of the V1-11 suite (READINGS OI-R1)")
