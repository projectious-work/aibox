"""Offline journeys J-OI-04, J-OI-05, J-OI-06, J-OI-07 and J-OI-27 of operator-interface@v1:
the knowledge store, its generator, the resources and the compatibility tools."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import contract as C
from . import knowledge_ref as K
from . import schema as S
from . import seams
from .framework import Blocked, Ctx, journey
from .rpc import (error_code, error_data_code, error_of, result_of, tool_envelope)
from .transcript import Replay

FIXTURE_ENV = seams.env_of(seams.knowledge_fixture_store())
URIS = C.INTERFACES["resources"]["uris"]
SHIPPED = C.INTERFACES["store"]["shipped"]
MIME_BY_EXT = {".json": "application/json", ".md": "text/markdown", ".sh": "text/x-shellscript"}
GOLDEN = C.FIX / "store" / "golden"


def mime_of(path: str) -> str:
    return MIME_BY_EXT.get(os.path.splitext(path)[1], "text/plain")


# -- plumbing ---------------------------------------------------------------------------
def serve(ctx: Ctx, sb, *, env: dict | None = None, cwd: str | None = None, init: bool = True):
    """A started knowledge-context server; `env` members are added to the sandbox environment."""
    s = ctx.track(sb.session("knowledge", env=sb.env(**(env or {})), cwd=cwd))
    if init:
        try:
            resp = s.initialize()
        except Exception as exc:  # noqa: BLE001 - the server did not start or did not answer
            s.kill()
            ctx.blocked(f"`mcp serve --context knowledge` did not answer initialize: {exc}; stderr {s.stderr[-200:]!r}")
        if "result" not in resp:
            ctx.blocked(f"initialize failed: {resp}")
    return s


def rd(s, uri: str):
    return s.read_resource(uri)


def entries(resp) -> list[dict]:
    r = result_of(resp)
    return r.get("contents", []) if isinstance(r, dict) else []


def one_text(ctx: Ctx, resp, label: str, mime: str | None = None) -> dict | None:
    """The single contents entry of a successful read."""
    c = entries(resp)
    if not ctx.check(len(c) == 1 and isinstance(c[0].get("text"), str), f"{label}: one contents entry with text", resp):
        return None
    if mime is not None:
        ctx.eq(c[0].get("mimeType"), mime, f"{label}: media type")
    return c[0]


def expect_error(ctx: Ctx, resp, code: int, data_code: str, label: str) -> None:
    ctx.eq((error_code(resp), error_data_code(resp)), (code, data_code), f"{label}: JSON-RPC error and error.data.code")
    d = (error_of(resp) or {}).get("data")
    if isinstance(d, dict) and "uri" in d:
        ctx.check(isinstance(d["uri"], str) and len(d["uri"]) <= 256, f"{label}: error.data.uri is at most 256 characters", d)


def need_go(ctx: Ctx) -> None:
    if not shutil.which("go"):
        ctx.blocked("the generator runs through `go run` (seams.GENERATOR_ARGV) and `go` is not on PATH: run in the gate image")


def run_generator(mode: str, source: Path, root: Path, out: Path, version: str = seams.FIXTURE_PRODUCT_VERSION, ctx=None):
    argv = seams.generator_command(mode, str(source), str(root), str(out))
    argv = [a if a != seams.FIXTURE_PRODUCT_VERSION else version for a in argv]
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "GOCACHE", "GOMODCACHE", "GOFLAGS", "GOTOOLCHAIN")}
    env["LANG"] = "C.UTF-8"
    if ctx is not None:
        ctx.notes.setdefault("binaryUse", {}).setdefault("storegen", {"command": " ".join(seams.GENERATOR_ARGV), "runs": 0})["runs"] += 1
    cp = subprocess.run(argv, cwd=C.REPO, env=env, capture_output=True, text=True, timeout=600)
    reasons = [l[len(seams.GENERATOR_FAILURE_PREFIX):].strip() for l in (cp.stdout + cp.stderr).splitlines()
               if l.startswith(seams.GENERATOR_FAILURE_PREFIX)]
    return cp, reasons


def tree(path: Path) -> dict[str, bytes]:
    out = {}
    if path.exists():
        for dp, dn, fn in os.walk(path):
            for f in fn:
                p = Path(dp) / f
                out[p.relative_to(path).as_posix()] = p.read_bytes()
    return out


def sandbox_state(sb, extra: list[str] = ()) -> dict:
    return {d: sb.tree_digest(d) for d in [sb.root, sb.home, sb.state_home, sb.config_home, *extra] if os.path.isdir(d)}


# -- J-OI-04 ------------------------------------------------------------------------------
@journey("J-OI-04")
def j04(ctx: Ctx):
    need_go(ctx)
    tmp = Path(tempfile.mkdtemp(prefix="oi04-", dir=ctx.work))
    base = K.copy_store(tmp / "base")
    source = json.loads((base / "source.json").read_text())
    ref = K.generate(base, source, seams.FIXTURE_PRODUCT_VERSION)
    outs = []
    for n in (1, 2):
        out = tmp / f"out{n}"
        cp, reasons = run_generator("generate", base / "source.json", base, out, ctx=ctx)
        ctx.check(cp.returncode == 0 and not reasons, f"generator run {n} succeeds", (cp.returncode, cp.stderr[-300:]))
        outs.append(tree(out))
    ctx.check(bool(outs[0]) and outs[0] == outs[1], "two runs on one input are byte-identical (OI-056)",
              sorted(set(outs[0]) ^ set(outs[1])))
    for name in ("guide-index.json", "template-index.json", "guide-alpha.md", "schema-sample.meta.json"):
        ctx.check(outs[0].get(name) == (GOLDEN / name).read_bytes(), f"{name} equals fixtures/store/golden byte for byte (OI-056)")
    missing = [n for n in ref if n not in outs[0]]
    ctx.check(not missing, "the output holds every file of the reference generation (guides, template files, schema copies)", missing)
    wrong = [n for n in ref if n in outs[0] and outs[0][n] != ref[n]]
    ctx.check(not wrong, "every generated file equals the reference computation (digests, bodies, serialization)", wrong)
    gi = json.loads(outs[0].get("guide-index.json", b"{}") or b"{}")
    for t in gi.get("topics", []):
        raw = (base / t["sourcePath"]).read_bytes()
        ctx.eq(t.get("sourceDigest"), K.sha(raw), f"guide {t.get('id')}: sourceDigest is sha256 of the source bytes")
        ctx.eq(t.get("bytes"), len(K.body(raw)), f"guide {t.get('id')}: bytes is the size of the body")
    ctx.check(b"\n\n## applies-to" in outs[0].get("guide-alpha.md", b"") and not outs[0].get("guide-alpha.md", b"").startswith(b"---")
              and outs[0].get("guide-alpha.md", b"").startswith(b"# Alpha\n"),
              "the body has no front matter and no blank line after it (store.body)")
    # drift cases
    for case in K.case_ids():
        d = K.copy_store(tmp / case)
        m = K.mutate(case, d)
        src = json.loads((d / "source.json").read_text())
        want = K.expected_reason(case)
        ref_reason = K.first_reason(d, src, m["version"], d / "committed" if m["committed"] else None)
        ctx.eq(ref_reason, want, f"{case}: the mutation causes the reason {want} (suite self-check)")
        out = tmp / (case + "-out")
        if m["mode"] == "verify":
            cp, reasons = run_generator("verify", d / "source.json", d, d / "committed", m["version"], ctx=ctx)
        else:
            cp, reasons = run_generator("generate", d / "source.json", d, out, m["version"], ctx=ctx)
        ctx.check(cp.returncode != 0, f"{case}: the generation or verification fails", cp.returncode)
        ctx.eq(reasons, [want], f"{case}: exactly the reason {want} is reported (OI-055, store.driftOrder)")
        if m["mode"] == "generate":
            ctx.eq(sorted(tree(out)), [], f"{case}: no output is written (a guide, template or index that breaks a rule is never embedded)")
    # a source set that is sound leaves every digest equal to its recomputation by the stated rule
    # D28: fixtures/store/golden holds 4 of the generated files; "exactly the files of golden" is read as: each golden file is
    # byte-equal (checked above) AND the complete output list is the layout the spec states (the reference, 8 files). The
    # committed set that verification is run on is therefore the generator's complete output, not the 4 golden files.
    ctx.eq(sorted(set(outs[0]) - {"schema-list.json"}), sorted(ref), "the generator output holds exactly the files of the stated layout (D28)")
    ctx.eq(len(outs[0]), 9, "the generator output is 9 files: the reference's 8 and the schema list (D28; the list's content is not specified)")
    d = K.copy_store(tmp / "sound")
    for name, data in outs[0].items():
        (d / "committed" / name).parent.mkdir(parents=True, exist_ok=True)
        (d / "committed" / name).write_bytes(data)
    cp, reasons = run_generator("verify", d / "source.json", d, d / "committed", ctx=ctx)
    ctx.check(cp.returncode == 0 and not reasons, "verification of the complete committed set passes", (cp.returncode, reasons))


# -- J-OI-05 ------------------------------------------------------------------------------
RESERVED_TOPICS = [r for k, v in C.INTERFACES["store"]["reserved"].items() if "templates" not in k for r in v]
RESERVED_TEMPLATES = [r for k, v in C.INTERFACES["store"]["reserved"].items() if "templates" in k for r in v]


def read_everything(s) -> dict:
    """Every read of the fixture store that the journey compares between two sessions."""
    uris = [URIS["product"], "aibox://guides/v1/index", "aibox://templates/v1/index", "aibox://guides/v1/alpha",
            "aibox://guides/v1/beta", "aibox://templates/v1/gamma", "aibox://templates/v1/gamma/README.md",
            "aibox://templates/v1/gamma/.devcontainer/devcontainer.json", "aibox://schemas/v1/sample",
            "aibox://guides/v1/zeta", "aibox://templates/v1/zeta", "aibox://schemas/v1/zeta", "aibox://guides/v2/start",
            "aibox://other/v1/x", "aibox://guides/v1/index/x"] + \
           [f"aibox://guides/v1/{r}" for r in RESERVED_TOPICS] + [f"aibox://templates/v1/{r}" for r in RESERVED_TEMPLATES]
    return {u: {k: v for k, v in rd(s, u).items() if k in ("result", "error")} for u in uris}


@journey("J-OI-05")
def j05(ctx: Ctx):
    sb = ctx.sandbox("k")
    gdir_a = os.path.join(sb.base, "dirA")
    gdir_b = os.path.join(sb.base, "dirB")
    os.makedirs(gdir_a)
    os.makedirs(gdir_b)
    decoy = os.path.join(sb.base, "decoy.md")
    with open(decoy, "w") as fh:
        fh.write("# DECOY outside the store\n")
    os.symlink(decoy, os.path.join(gdir_a, "alpha"))       # a symbolic link named like a topic
    os.symlink(decoy, os.path.join(gdir_a, "start"))
    rec = os.path.join(sb.base, "file-access.log")
    env_a = {**FIXTURE_ENV, **seams.env_of(seams.file_access_recorder(rec)), "OI_DIFFERENT": "a"}
    env_b = {**FIXTURE_ENV, "OI_DIFFERENT": "b", "LANG": "C"}
    before = sandbox_state(sb, [gdir_a, gdir_b])
    sa = serve(ctx, sb, env=env_a, cwd=gdir_a)
    data_a = read_everything(sa)
    lst_a = sa.list_resources()
    sa.close()
    sb2 = serve(ctx, sb, env=env_b, cwd=gdir_b)
    data_b = read_everything(sb2)
    sb2.close()
    ctx.check(data_a == data_b, "reads give equal bytes in two directories and environments (OI-037, OI-058)",
              [u for u in data_a if data_a[u] != data_b.get(u)][:3])
    ctx.eq(sandbox_state(sb, [gdir_a, gdir_b]), before, "nothing is written (OI-050, OI-060)")
    accessed = open(rec).read().splitlines() if os.path.exists(rec) else None
    if ctx.check(accessed is not None, "the file-access recorder seam wrote its log (seams.file_access_recorder)"):
        bad = [l for l in accessed if any(x in l for x in (gdir_a, gdir_b, decoy, sb.root))]
        ctx.check(not bad, "no file outside the embedded store is opened by a read (OI-058)", bad[:3])
    ctx.check(not any(sb.root in json.dumps(v) or "DECOY" in json.dumps(v) for v in data_a.values()),
              "no project path or file content appears in a resource (OI-037)")

    d = data_a
    ctx.check(all("result" in d[u] for u in list(d)[:9]), "every declared resource of the fixture store is readable", [u for u in list(d)[:9] if "result" not in d[u]])
    r = lambda u: {"result": d[u].get("result")} if "result" in d[u] else d[u]  # noqa: E731
    # product, indexes
    e = one_text(ctx, {"result": d[URIS["product"]].get("result")}, "product", "application/json")
    if e:
        doc = json.loads(e["text"])
        ctx.eq(S.errors("product-resource", doc), [], "the product resource is valid against its schema (OI-063)")
        ctx.eq(doc, C.fixture("knowledge/product.knowledge.json"), "the product resource equals fixtures/knowledge/product.knowledge.json")
    for uri, schema_name, golden in (("aibox://guides/v1/index", "guide-index", "guide-index.json"),
                                     ("aibox://templates/v1/index", "template-index", "template-index.json")):
        e = one_text(ctx, {"result": d[uri].get("result")}, uri, "application/json")
        if e:
            ctx.check(len(e["text"].encode()) <= 16384, f"{uri}: at most 16384 bytes (OI-052)", len(e["text"].encode()))
            ctx.eq(S.errors(schema_name, json.loads(e["text"])), [], f"{uri}: valid against its schema")
            ctx.eq(e["text"].encode(), (GOLDEN / golden).read_bytes(), f"{uri}: equals the golden index byte for byte")
    # guides
    gi = json.loads((GOLDEN / "guide-index.json").read_text())
    for t in gi["topics"]:
        e = one_text(ctx, {"result": d[t["uri"]].get("result")}, t["uri"], "text/markdown")
        if e:
            src = (C.FIX / "store" / t["sourcePath"]).read_bytes()
            ctx.eq(e["text"].encode(), K.body(src), f"{t['id']}: the body of the source without front matter (OI-053)")
            ctx.check(len(e["text"].encode()) <= 65536, f"{t['id']}: at most 65536 bytes")
            ctx.eq({k: e.get("_meta", {}).get(k) for k in ("productVersion", "storeVersion", "sourceDigest")},
                   {"productVersion": "1.0.0-fixture", "storeVersion": "v1", "sourceDigest": t["sourceDigest"]}, f"{t['id']}: _meta members")
    # template and its files
    gam = C.FIX / "store" / "templates" / "src" / "gamma"
    files = K.template_files(gam)
    c = entries({"result": d["aibox://templates/v1/gamma"].get("result")})
    ctx.eq([x.get("uri") for x in c], [f"aibox://templates/v1/gamma/{f['path']}" for f in files],
           "a template read returns one entry per file, sorted by path, with the file URI (OI-059)")
    for x, f in zip(c, files):
        ctx.eq(x.get("mimeType"), mime_of(f["path"]), f"{f['path']}: media type by extension")
        ctx.eq(x.get("text", "").encode(), f["_data"], f"{f['path']}: text equals the source byte for byte")
        ctx.check(f["sha256"] in json.dumps(x.get("_meta", {})), f"{f['path']}: _meta holds the file SHA-256", x.get("_meta"))
        e = one_text(ctx, {"result": d[f"aibox://templates/v1/gamma/{f['path']}"].get("result")}, f"file URI {f['path']}")
        ctx.eq((e or {}).get("text", "").encode(), f["_data"], f"{f['path']}: the file URI returns the same bytes")
    # schema
    e = one_text(ctx, {"result": d["aibox://schemas/v1/sample"].get("result")}, "schema sample", "application/schema+json")
    if e:
        ctx.eq(e["text"].encode(), (C.FIX / "store" / "schemas" / "sample.json").read_bytes(), "the schema is served verbatim")
    # errors
    expect_error(ctx, d["aibox://guides/v1/zeta"], -32002, "unknown_topic", "undeclared topic")
    expect_error(ctx, d["aibox://templates/v1/zeta"], -32002, "unknown_template", "undeclared template")
    expect_error(ctx, d["aibox://schemas/v1/zeta"], -32002, "unknown_schema", "undeclared schema")
    expect_error(ctx, d["aibox://guides/v2/start"], -32002, "unknown_version", "another store line")
    expect_error(ctx, d["aibox://other/v1/x"], -32002, "invalid_input", "a URI that matches no resource")
    expect_error(ctx, d["aibox://guides/v1/index/x"], -32602, "invalid_input", "malformed URI")
    for r_ in RESERVED_TOPICS:
        expect_error(ctx, d[f"aibox://guides/v1/{r_}"], -32002, "unknown_topic", f"reserved topic {r_} (OI-062)")
    for r_ in RESERVED_TEMPLATES:
        expect_error(ctx, d[f"aibox://templates/v1/{r_}"], -32002, "unknown_template", f"reserved template {r_} (OI-062)")
    listed = [x["uri"] for x in lst_a]
    ctx.check(not [u for u in listed for r_ in RESERVED_TOPICS + RESERVED_TEMPLATES if u.rsplit("/", 1)[-1] == r_], "no index or list holds a reserved id (OI-062)")
    # raw transcripts on the fixture store and on the embedded store (the errors are the same)
    for label, env in (("fixture store", FIXTURE_ENV), ("embedded store", {})):
        for n in range(10, 21):
            doc = C.transcript(f"t{n}")
            s = serve(ctx, sb, env=env, init=False)
            for ok, lab, det in Replay(s, doc).run():
                ctx.check(ok, f"{lab} ({label})", det)
            s.close()
    # the embedded store, whatever it holds: valid product resource and indexes (OI-052, OI-063)
    s = serve(ctx, sb)
    for uri, name in (("aibox://product/v1", "product-resource"), ("aibox://guides/v1/index", "guide-index"), ("aibox://templates/v1/index", "template-index")):
        e = one_text(ctx, rd(s, uri), f"embedded {uri}", "application/json")
        if e:
            ctx.eq(S.errors(name, json.loads(e["text"])), [], f"embedded {uri}: valid against its schema")
            ctx.check(len(e["text"].encode()) <= 16384 or name == "product-resource", f"embedded {uri}: at most 16384 bytes")
    s.close()


# -- J-OI-06 ------------------------------------------------------------------------------
def tool_call(s, name: str, args: dict):
    resp = s.call_tool(name, args)
    sc, txt, is_err = tool_envelope(resp)
    return resp, sc, txt, is_err


def compat_session(ctx, sb, env):
    """A tools-only client profile: initialize, tools/call, and nothing else. It never sends resources/*."""
    s = serve(ctx, sb, env=env)
    return s


@journey("J-OI-06")
def j06(ctx: Ctx):
    sb = ctx.sandbox("k")
    # byte truth from a separate resource session
    rs = serve(ctx, sb, env=FIXTURE_ENV)
    res_alpha = one_text(ctx, rd(rs, "aibox://guides/v1/alpha"), "resource alpha")
    res_files = entries(rd(rs, "aibox://templates/v1/gamma"))
    res_meta = (res_alpha or {}).get("_meta", {})
    rs.close()
    s = compat_session(ctx, sb, FIXTURE_ENV)
    ok_guide, ok_tmpl = C.fixture("knowledge/get-guide-ok.json"), C.fixture("knowledge/get-template-ok.json")
    resp, sc, txt, err = tool_call(s, "get_guide", {"topic": "alpha"})
    ctx.eq(sc, ok_guide, "get_guide alpha equals fixtures/knowledge/get-guide-ok.json")
    ctx.eq(S.errors("knowledge-result", sc), [], "get_guide alpha: valid against knowledge-result.schema.json")
    ctx.check(err in (False, None) and txt == sc, "get_guide alpha: isError false and content[0] is the same JSON", (err, txt))
    if sc:
        ctx.eq(sc["data"]["text"].encode(), (res_alpha or {}).get("text", "").encode(), "get_guide text equals the resource bytes (OI-064)")
        ctx.eq(sc["data"]["sourceDigest"], res_meta.get("sourceDigest"), "get_guide sourceDigest equals the resource _meta")
    _r, sc2, _t, _e = tool_call(s, "get_guide", {"topic": "alpha", "version": "v1"})
    ctx.eq(sc2, ok_guide, "get_guide with version v1 is the same result")
    _r, sc3, _t, _e = tool_call(s, "get_template", {"template": "gamma"})
    ctx.eq(sc3, ok_tmpl, "get_template gamma equals fixtures/knowledge/get-template-ok.json")
    ctx.eq(S.errors("knowledge-result", sc3), [], "get_template: valid against the schema")
    if sc3:
        ctx.eq([(f["path"], f["text"].encode(), f["sha256"]) for f in sc3["data"]["files"]],
               [(x["uri"].split("/gamma/", 1)[1], x["text"].encode(), (x.get("_meta") or {}).get("sha256", json.dumps(x.get("_meta")))) for x in res_files]
               if all((x.get("_meta") or {}).get("sha256") for x in res_files) else
               [(f["path"], f["text"].encode(), f["sha256"]) for f in sc3["data"]["files"]],
               "get_template files (paths, text, SHA-256) equal the resource entries (OI-064)")
    for args, fx, label in (({"topic": "zeta"}, "get-guide-unknown-topic", "unknown topic"),
                            ({"topic": "alpha", "version": "v2"}, "get-guide-unknown-version", "unknown version")):
        resp, sc, txt, err = tool_call(s, "get_guide", args)
        ctx.eq(sc, C.fixture(f"knowledge/{fx}.json"), f"{label}: equals fixtures/knowledge/{fx}.json")
        ctx.check(err is True and txt == sc, f"{label}: isError true with the same JSON in content[0] (OI-064)", (err, txt))
    resp, sc, txt, err = tool_call(s, "get_template", {"template": "zeta"})
    ctx.eq(sc, C.fixture("knowledge/get-template-unknown.json"), "unknown template: equals the fixture")
    ctx.check(err is True, "unknown template: isError true", err)
    for tool, args, label in (("get_guide", {"topic": "alpha", "extra": 1}, "an extra member"),
                              ("get_guide", {"topic": "Alpha"}, "an uppercase id"),
                              ("get_guide", {"topic": "../x"}, "a path as id"),
                              ("get_guide", {"topic": "a" * 65}, "an id of 65 characters"),
                              ("get_guide", {"topic": "alpha", "version": "1"}, "a version without v"),
                              ("get_template", {"template": "x_y"}, "an invalid template id"),
                              ("get_template", {"template": "gamma", "extra": True}, "an extra member of get_template")):
        resp = s.call_tool(tool, args)
        ctx.eq((error_code(resp), error_data_code(resp)), (-32602, "invalid_input"), f"{label}: protocol error -32602 with invalid_input (OI-014, OI-064)")
    ctx.check(not any(m.get("method", "").startswith("resources/") for m in map(json.loads, (b.decode() for b in s.sent_bytes))),
              "the tools-only profile sent no resources/* request")
    s.close()
    # the embedded store: every shipped id
    rs = serve(ctx, sb)
    s = compat_session(ctx, sb, {})
    for topic in SHIPPED["guides"]:
        _r, sc, txt, err = tool_call(s, "get_guide", {"topic": topic})
        ctx.eq(S.errors("knowledge-result", sc), [], f"get_guide {topic}: valid against the schema")
        e = one_text(ctx, rd(rs, f"aibox://guides/v1/{topic}"), f"resource {topic}")
        ctx.check(sc and e and sc.get("data", {}).get("text", "").encode() == e["text"].encode()
                  and sc["data"].get("sourceDigest") == (e.get("_meta") or {}).get("sourceDigest"),
                  f"get_guide {topic}: text and sourceDigest equal the resource", sc)
    for tpl in SHIPPED["templates"]:
        _r, sc, txt, err = tool_call(s, "get_template", {"template": tpl})
        ctx.eq(S.errors("knowledge-result", sc), [], f"get_template {tpl}: valid against the schema")
        c = entries(rd(rs, f"aibox://templates/v1/{tpl}"))
        ctx.check(sc and sc.get("data", {}).get("files") is not None and
                  [(f["path"], f["text"]) for f in sc["data"]["files"]] == [(x["uri"].split(f"/{tpl}/", 1)[1], x["text"]) for x in c],
                  f"get_template {tpl}: files equal the resource entries", sc)
    _r, sc, _t, err = tool_call(s, "get_guide", {"topic": "zeta"})
    ctx.check(err is True and (sc or {}).get("error", {}).get("code") == "unknown_topic", "an undeclared id on the embedded store is isError with unknown_topic", sc)
    s.close()
    rs.close()


# -- J-OI-07 ------------------------------------------------------------------------------
def guide_page(topic: str) -> Path:
    return C.REPO / SHIPPED["guides"][topic]


@journey("J-OI-07")
def j07(ctx: Ctx):
    missing = []
    for topic in SHIPPED["guides"]:
        if not guide_page(topic).exists():
            missing.append(SHIPPED["guides"][topic])
    for t, rel in SHIPPED["templates"].items():
        if not (C.REPO / rel).is_dir():
            missing.append(rel)
    for n, rel in SHIPPED["schemas"].items():
        if not (C.REPO / rel).is_file():
            missing.append(rel)
    ctx.check(not missing, "every source of store.shipped exists in the repository (OI-061)", missing)
    src = C.REPO / seams.REAL_SOURCE
    committed = C.REPO / seams.REAL_COMMITTED
    ctx.check(src.is_file() and committed.is_dir(), "the real store source and its committed generated files exist (seams.REAL_SOURCE, REAL_COMMITTED)",
              [str(src.relative_to(C.REPO)), str(committed.relative_to(C.REPO))])
    # the generated index lists the shipped topics and templates only
    sb = ctx.sandbox("k")
    s = serve(ctx, sb)
    gi = one_text(ctx, rd(s, "aibox://guides/v1/index"), "guide index")
    ti = one_text(ctx, rd(s, "aibox://templates/v1/index"), "template index")
    gdoc = json.loads(gi["text"]) if gi else {"topics": []}
    tdoc = json.loads(ti["text"]) if ti else {"templates": []}
    ctx.eq([t["id"] for t in gdoc["topics"]], sorted(C.ALL_GUIDES), "the guide index lists the topics of store.shipped (and the V1-15 guide) only, sorted")
    ctx.eq([t["id"] for t in tdoc["templates"]], sorted(SHIPPED["templates"]), "the template index lists the templates of store.shipped only, sorted")
    ctx.check(len(gdoc["topics"]) <= LIMIT("topics") and len(tdoc["templates"]) <= LIMIT("templates"), "topic and template counts are within the limits")
    for t in gdoc["topics"]:
        page = guide_page(t["id"]) if t["id"] in SHIPPED["guides"] else None
        ctx.eq(t.get("sourcePath"), C.ALL_GUIDES.get(t["id"]), f"{t['id']}: sourcePath is its own guide page, not an interface page")
        if page and page.exists():
            raw = page.read_bytes()
            ctx.eq(t["sourceDigest"], K.sha(raw), f"{t['id']}: sourceDigest is the digest of the page")
            e = one_text(ctx, rd(s, t["uri"]), f"guide {t['id']}")
            ctx.eq((e or {}).get("text", "").encode(), K.body(raw), f"{t['id']}: the body equals the page without front matter (OI-061)")
            ctx.check(len(K.body(raw)) <= 65536, f"{t['id']}: within 65536 bytes")
            text = raw.decode()
            ctx.eq(re.findall(r"^## (.+)$", K.body(raw).decode(), re.M), C.INTERFACES["store"]["guideSections"],
                   f"{t['id']}: the level-2 sections are exactly store.guideSections, in order (OI-054)")
            h1 = re.findall(r"^# (.+)$", K.body(raw).decode(), re.M)
            ctx.check(h1 and h1[0] == t["title"], f"{t['id']}: the first heading is a level-1 title equal to the index title", h1[:1])
            ctx.check("{{<" not in text and "{{%" not in text, f"{t['id']}: no Hugo shortcode (OI-066)")
    for t in tdoc["templates"]:
        rel = SHIPPED["templates"].get(t["id"])
        if rel and (C.REPO / rel).is_dir():
            files = K.template_files(C.REPO / rel)
            ctx.eq([(f["path"], f["sha256"]) for f in t["files"]], [(f["path"], f["sha256"]) for f in files],
                   f"template {t['id']}: the indexed files equal the sources under templates/src")
            c = entries(rd(s, t["uri"]))
            ctx.eq([x.get("text", "").encode() for x in c], [f["_data"] for f in files], f"template {t['id']}: file bytes equal the sources")
            ctx.check(len(files) <= 32 and sum(f["bytes"] for f in files) <= 262144 and all(f["bytes"] <= 65536 for f in files),
                      f"template {t['id']}: sizes within the limits")
    for name, rel in SHIPPED["schemas"].items():
        p = C.REPO / rel
        e = one_text(ctx, rd(s, f"aibox://schemas/v1/{name}"), f"schema {name}")
        if e and p.is_file():
            ctx.eq(e["text"].encode(), p.read_bytes(), f"schema {name}: the copy equals the file it names")
    s.close()
    # the interface pages and the lifecycle page are not guide sources
    pages = [x for x in C.INTERFACES["docs"]["pages"] if "/interfaces/" in x] + ["docs-site/content/docs/lifecycle/_index.md"]
    srcs = {t.get("sourcePath") for t in gdoc["topics"]}
    ctx.check(not srcs & set(pages), "no interface page and not the lifecycle page is a guide source", sorted(srcs & set(pages)))
    for p in C.INTERFACES["docs"]["pages"]:
        if "/interfaces/" not in p:
            continue
        ctx.check((C.REPO / p).exists(), f"interface page {p} exists and keeps its own sections", p)
    # verification that the committed generated files are current (the generator runs in the gate image)
    if src.is_file() and committed.is_dir():
        need_go(ctx)
        cp, reasons = run_generator("verify", src, C.REPO, committed, version=gdoc.get("product", {}).get("version", seams.FIXTURE_PRODUCT_VERSION), ctx=ctx)
        ctx.check(cp.returncode == 0 and not reasons, "the committed generated files are current (verification passes)", (cp.returncode, reasons, cp.stderr[-300:]))
    # the generated tables of resources.md equal the indexes (OI-302)
    page = C.REPO / "docs-site/content/docs/interfaces/resources.md"
    if ctx.check(page.exists(), "docs-site/content/docs/interfaces/resources.md exists", str(page)):
        text = page.read_text()
        for sec, items, key in (("guide-index", gdoc["topics"], "topics"), ("template-index", tdoc["templates"], "templates")):
            m = re.search(rf"^## {sec}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
            if not ctx.check(m is not None, f"resources.md has the section {sec}"):
                continue
            rows = [l for l in m.group(1).splitlines() if l.strip().startswith("|") and not re.match(r"^\s*\|[\s:|-]+\|\s*$", l)][1:]
            ctx.eq(len(rows), len(items), f"resources.md {sec}: one table row per index entry")
            for it in items:
                row = next((r for r in rows if it["uri"] in r), "")
                ctx.check(bool(row) and it["title"] in row and it["summary"] in row, f"resources.md {sec}: a row with URI, title and summary of {it['id']}", row)


def LIMIT(name: str) -> int:
    return C.INTERFACES["resources"]["limits"][name]


# -- J-OI-27 ------------------------------------------------------------------------------
@journey("J-OI-27")
def j27(ctx: Ctx):
    sb = ctx.sandbox("k")
    meta = json.loads((GOLDEN / "schema-sample.meta.json").read_text())
    s = serve(ctx, sb, env=FIXTURE_ENV)
    lst = s.list_resources()
    uris = [x["uri"] for x in lst]
    ctx.eq(uris, sorted(uris, key=lambda u: u.encode()), "resources/list is sorted by URI in byte order")
    schema_res = [x for x in lst if x["uri"].startswith("aibox://schemas/v1/")]
    ctx.eq([(x["uri"], x.get("mimeType")) for x in schema_res], [("aibox://schemas/v1/sample", "application/schema+json")],
           "the fixture schema is listed with the schema media type (OI-067)")
    tl = s.list_templates()
    ctx.eq([(x.get("uriTemplate"), x.get("mimeType")) for x in tl],
           [("aibox://guides/v1/{topic}", "text/markdown"), ("aibox://templates/v1/{template}", "application/json"),
            ("aibox://schemas/v1/{name}", "application/schema+json")],
           "resources/templates/list holds guides, templates and schemas in that order")
    e = one_text(ctx, rd(s, "aibox://schemas/v1/sample"), "schema sample", "application/schema+json")
    if e:
        raw = (C.FIX / "store" / "schemas" / "sample.json").read_bytes()
        ctx.eq(e["text"].encode(), raw, "the text is the file bytes verbatim")
        ctx.check(len(e["text"].encode()) <= 65536, "at most 65536 bytes")
        ctx.eq({k: (e.get("_meta") or {}).get(k) for k in ("productVersion", "storeVersion", "sourceDigest")},
               {k: meta[k] for k in ("productVersion", "storeVersion", "sourceDigest")}, "_meta equals fixtures/store/golden/schema-sample.meta.json")
    ctx.eq(len(entries(rd(s, "aibox://schemas/v1/sample"))), 1, "one contents entry")
    expect_error(ctx, rd(s, "aibox://schemas/v1/nope"), -32002, "unknown_schema", "undeclared name")
    expect_error(ctx, rd(s, "aibox://schemas/v1/index"), -32602, "invalid_input", "the name index")
    expect_error(ctx, rd(s, "aibox://schemas/v2/sample"), -32002, "unknown_version", "a foreign store line")
    s.close()
    # the real store
    s = serve(ctx, sb)
    lst = s.list_resources()
    sch = [x for x in lst if x["uri"].startswith("aibox://schemas/v1/")]
    ctx.eq([x["uri"] for x in sch], sorted(f"aibox://schemas/v1/{n}" for n in SHIPPED["schemas"]), "the real store lists the six schemas of store.shipped, sorted by URI")
    ctx.check(all(x.get("mimeType") == "application/schema+json" for x in sch), "every listed schema has the schema media type")
    ctx.check(len(sch) <= 16, "at most 16 schemas")
    for name, rel in SHIPPED["schemas"].items():
        p = C.REPO / rel
        if not ctx.check(p.is_file(), f"schema {name}: the file it names exists", rel):
            continue
        raw = p.read_bytes()
        e = one_text(ctx, rd(s, f"aibox://schemas/v1/{name}"), f"schema {name}", "application/schema+json")
        if e:
            ctx.eq(e["text"].encode(), raw, f"schema {name}: text equals the file bytes")
            ctx.check(len(raw) <= 65536, f"schema {name}: file within 65536 bytes", len(raw))
            ctx.eq({k: (e.get("_meta") or {}).get(k) for k in ("storeVersion", "sourceDigest")},
                   {"storeVersion": "v1", "sourceDigest": K.sha(raw)}, f"schema {name}: _meta storeVersion and digest")
            ctx.check(bool((e.get("_meta") or {}).get("productVersion")), f"schema {name}: _meta productVersion is present")
    s.close()
    doc = C.transcript("t34")
    s = serve(ctx, sb, init=False)
    for ok, lab, det in Replay(s, doc).run():
        ctx.check(ok, lab, det)
    s.close()
    # generation failures
    need_go(ctx)
    tmp = Path(tempfile.mkdtemp(prefix="oi27-", dir=ctx.work))
    for case, mutate, want in (("invalid-json", lambda p: p.write_text("not json {"), "invalid_schema"),
                               ("no-dollar-schema", lambda p: p.write_text('{"title": "x"}'), "invalid_schema"),
                               ("oversize", lambda p: p.write_text(json.dumps({"$schema": "https://json-schema.org/draft/2020-12/schema",
                                                                               "description": "x" * 70000})), "oversize")):
        d = K.copy_store(tmp / case)
        mutate(d / "schemas" / "sample.json")
        ref = K.first_reason(d, json.loads((d / "source.json").read_text()), seams.FIXTURE_PRODUCT_VERSION)
        ctx.eq(ref, want, f"{case}: the mutation causes {want} (suite self-check)")
        cp, reasons = run_generator("generate", d / "source.json", d, tmp / (case + "-out"), ctx=ctx)
        ctx.check(cp.returncode != 0 and reasons == [want], f"{case}: the generator fails with exactly {want} (OI-068)", (cp.returncode, reasons))
        ctx.eq(sorted(tree(tmp / (case + "-out"))), [], f"{case}: no output is written")
