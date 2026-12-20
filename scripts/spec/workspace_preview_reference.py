"""Reference model of workspace-preview@v3 (roadmap V1-13).

Computes, from docs/specs/workspace-preview/v3/interfaces.json alone, every golden of the fixtures:
classification and render plans of the format matrix, the sanitizer, the Yazi previewer rows and keymap,
the clipboard plan, the LaTeX configuration rules, command lines, build results and watch schedules,
the preview server's request decisions, the Compose exposure findings and the YAML of the recipes.

It is a model of the contract, not the implementation: it runs no tool and opens no socket.
"""
import base64
import hashlib
import json
import math
import posixpath
import re

from spec_paths import WORKSPACE_PREVIEW as ROOT

CACHE_ROOT = "/cache/preview"


def load():
    return json.loads((ROOT / "interfaces.json").read_text())


# ----------------------------------------------------------------------------- classification

def _split_ext(name):
    base = name.rsplit("/", 1)[-1].lower()
    for compound in ("tar.gz", "tar.bz2", "tar.xz"):
        if base.endswith("." + compound) and len(base) > len(compound) + 1:
            return compound
    if "." not in base.lstrip("."):
        return ""
    return base.rsplit(".", 1)[-1]


def _magic_ok(entry, head):
    hexes = entry["hex"] if isinstance(entry["hex"], list) else [entry["hex"]]
    off = entry.get("offset", 0)
    window = entry.get("window", 0)
    ok = False
    for h in hexes:
        b = bytes.fromhex(h)
        if window:
            ok = ok or head[:window].find(b) >= 0
        else:
            ok = ok or head[off:off + len(b)] == b
    also = entry.get("also")
    if ok and also:
        b = bytes.fromhex(also["hex"])
        ok = head[also["offset"]:also["offset"] + len(b)] == b
    return ok


def classify(I, name, head=b"", kind="file"):
    """Return {format, extension, findings: [ids]}."""
    if kind == "directory":
        return {"format": "directory", "extension": "", "findings": []}
    if kind != "file":
        return {"format": "binary", "extension": "", "findings": ["not_regular_file"]}
    ext = _split_ext(name)
    c = I["classification"]
    by_ext = {}
    for f in I["formats"]:
        for e in f["extensions"]:
            by_ext.setdefault(e, f["id"])
    if ext in by_ext:
        fid = by_ext[ext]
        fmt = next(f for f in I["formats"] if f["id"] == fid)
        entries = [m for m in fmt["magic"] if ext in m["ext"]]
        if entries and not any(_magic_ok(m, head) for m in entries):
            return {"format": "binary", "extension": ext, "findings": ["magic_mismatch"]}
        return {"format": fid, "extension": ext, "findings": []}
    if ext in c["unsupportedExtensions"]:
        return {"format": "binary", "extension": ext, "findings": ["unsupported_format"]}
    probe = head[: c["textProbeBytes"]]
    for s in c["unsupportedSignatures"]:
        if probe.startswith(bytes.fromhex(s["hex"])):
            return {"format": "binary", "extension": ext, "findings": ["unsupported_format"]}
    try:
        probe.decode("utf-8")
        is_text = b"\x00" not in probe
    except UnicodeDecodeError:
        # a cut in the middle of a multi-byte character at the probe boundary is not an error
        try:
            probe[:-3].decode("utf-8")
            is_text = b"\x00" not in probe and len(head) > len(probe)
        except UnicodeDecodeError:
            is_text = False
    return {"format": "text" if is_text else "binary", "extension": ext, "findings": []}


# ----------------------------------------------------------------------------- render plans

def cache_key(path, size, mtime_ns, fmt, mode, page, cols, rows):
    doc = {"path": path, "size": size, "mtimeNs": mtime_ns, "format": fmt, "mode": mode, "page": page,
           "cols": cols, "rows": rows, "matrix": "1"}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:32]


def _fill(I, argv, ctx):
    rep = {"{file}": ctx["path"], "{cols}": str(ctx["cols"]), "{rows}": str(ctx["rows"]), "{lines}": str(ctx["rows"]),
           "{pxWidth}": str(ctx["cols"] * 4), "{pxHeight}": str(ctx["rows"] * 4), "{page}": str(ctx["page"]),
           "{out}": f"{CACHE_ROOT}/tmp/<renderId>/out.png", "{outBase}": f"{CACHE_ROOT}/tmp/<renderId>/out",
           "{emptyDir}": f"{CACHE_ROOT}/tmp/<renderId>/empty", "{sql}": I["sqliteSchemaQuery"]}
    out = []
    for a in argv:
        for k, v in rep.items():
            a = a.replace(k, v)
        out.append(a)
    return out


def plan_render(I, case):
    """case: path, kind, head (hex), size, installed [tools], outcomes {tool: ok|fail|timeout|truncated}, width, height, page, mode, pixels."""
    path = case["path"]
    kind = case.get("kind", "file")
    head = bytes.fromhex(case.get("head", ""))
    size = case.get("size", len(head))
    installed = set(case.get("installed", []))
    outcomes = case.get("outcomes", {})
    cols, rows = case.get("width", 80), case.get("height", 24)
    page, mode = case.get("page", 1), case.get("mode", "auto")
    cls = classify(I, path, head, kind)
    findings = {}

    def add(fid, **kw):
        findings[(fid, kw.get("tool", ""))] = {"id": fid, **kw}

    res = {"schemaVersion": "aibox.preview-result/v1", "path": path, "format": cls["format"]}
    if kind not in ("file", "directory"):
        res.update(status="refused", previewer="aibox-preview", tool=None, fallbackLevel=0,
                   output={"kind": "card", "mediaType": "text/plain"}, argv=None,
                   findings=[{"id": "not_regular_file"}])
        return res
    for f in cls["findings"]:
        add(f)
    fmt = next(f for f in I["formats"] if f["id"] == cls["format"])
    key = cache_key(path, size, case.get("mtimeNs", 0), fmt["id"], mode, page, cols, rows)
    ctx = {"path": path, "cols": cols, "rows": rows, "page": page, "key": key}
    chain = [s for s in fmt["chain"] if not ("modes" in s and mode not in s["modes"])]
    assert mode != "text" or all(s.get("output") != "png-file" and s.get("builtin") != "image-native" for s in chain)
    too_large = bool(fmt["bounds"]["maxInputBytes"]) and size > fmt["bounds"]["maxInputBytes"]
    if too_large:
        add("input_too_large")
    status, level, tool, argv, out = None, 0, None, None, None
    for i, st in enumerate(chain):
        b = st.get("builtin")
        if too_large and not (b in ("text-head", "card")):
            continue
        if too_large and b == "text-head" and not fmt["textLike"]:
            continue
        if b == "yazi-dir":
            status, out = "rendered", {"kind": "text", "mediaType": "text/plain"}
        elif b == "image-native":
            if mode == "text":
                continue
            px = case.get("pixels", 0)
            if px is None or px > I["limits"]["maxPixels"]:
                add("pixel_limit")
                continue
            status, out = "rendered", {"kind": "image", "mediaType": "image/*"}
        elif b == "text-head":
            status, out = "fallback", {"kind": "text", "mediaType": "text/plain"}
        elif b == "card":
            status, out = "card", {"kind": "card", "mediaType": "text/plain"}
        else:
            missing = [t for t in [st["tool"]] + ([st["pipe"]["tool"]] if "pipe" in st else []) if t not in installed]
            if missing:
                for t in missing:
                    add("tool_missing", tool=t, feature=I["toolFeatures"][t])
                continue
            oc = outcomes.get(st["tool"], "ok")
            if oc == "timeout":
                add("timeout", tool=st["tool"])
                continue
            if oc == "fail":
                add("tool_failed", tool=st["tool"])
                continue
            if oc == "truncated":
                add("output_truncated")
            tool = st["tool"]
            argv = _fill(I, st["argv"], ctx)
            if "pipe" in st:
                argv = [argv, _fill(I, st["pipe"]["argv"], ctx)]
            status = "rendered"
            out = {"kind": "image" if st["output"] == "png-file" else "text", "mediaType": "image/png" if st["output"] == "png-file" else "text/plain"}
        level = i
        break
    if status != "card":
        status = "rendered" if level == 0 else "fallback"
    # level is the index in the mode-filtered chain
    res.update(status=status, previewer=fmt["previewer"], tool=tool, fallbackLevel=level, output=out, argv=argv,
               findings=[findings[k] for k in sorted(findings)])
    return res


def key_of(f):
    return (f["id"], f.get("tool", ""))


# ----------------------------------------------------------------------------- sanitizer

_CSI = re.compile(r"\x1b\[([0-?]*)([ -/]*)([@-~])")


def sanitize(data: bytes, cls: str) -> str:
    if cls == "none":
        return data.decode("latin-1")
    s = data.decode("utf-8", errors="replace")
    out = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        o = ord(ch)
        if ch == "\x1b" and cls == "sgr":
            m = _CSI.match(s, i)
            if m and m.group(3) == "m" and not m.group(2) and re.fullmatch(r"[0-9;:]*", m.group(1)):
                out.append(m.group(0))
                i = m.end()
                continue
            if m:
                i = m.end()
                continue
            nxt = s[i + 1:i + 2]
            if nxt in ("]", "P", "X", "^", "_"):
                j = i + 2
                while j < n:
                    if s[j] == "\x07":
                        j += 1
                        break
                    if s[j] == "\x1b" and s[j + 1:j + 2] == "\\":
                        j += 2
                        break
                    j += 1
                i = j
                continue
            i += 2 if nxt else 1
            continue
        if ch == "\r":
            i += 1
            continue
        if ch in ("\n", "\t"):
            out.append(ch)
        elif o < 0x20 or o == 0x7F or 0x80 <= o <= 0x9F:
            out.append("�")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def cap_text(text, max_lines, max_bytes, max_cols=1000):
    lines = text.split("\n")
    truncated = False
    if len(lines) > max_lines:
        lines, truncated = lines[:max_lines], True
    cut = []
    for ln in lines:
        if len(ln) > max_cols:
            ln, truncated = ln[:max_cols], True
        cut.append(ln)
    text = "\n".join(cut)
    b = text.encode("utf-8")
    if len(b) > max_bytes:
        text, truncated = b[:max_bytes].decode("utf-8", errors="ignore"), True
    return text, truncated


# ----------------------------------------------------------------------------- Yazi

def _ci(ext):
    return "".join(f"[{c.lower()}{c.upper()}]" if c.isalpha() else c for c in ext)


def yazi_previewers(I):
    rows = [dict(I["yazi"]["previewerRows"]["first"])]
    seen = []
    for f in I["formats"]:
        if f["previewer"] != "aibox-preview":
            continue
        for e in f["extensions"]:
            last = e.rsplit(".", 1)[-1]
            if last not in seen:
                seen.append(last)
    for e in seen:
        rows.append({"url": "*." + _ci(e), "run": "aibox-preview"})
    rows.append(dict(I["yazi"]["previewerRows"]["last"]))
    return rows


# ----------------------------------------------------------------------------- clipboard

def copy_plan(I, case):
    c = I["clipboard"]
    payload = bytes.fromhex(case["payloadHex"]) if "payloadHex" in case else b"x" * case["payloadLen"]
    limit = case.get("maxBytes", c["maxBytes"])
    env = case.get("env", {})
    if limit > c["maxBytes"] or limit < 1:
        return {"exit": 2, "actions": [], "stderr": "usage"}
    if not payload:
        return {"exit": 0, "actions": [], "stderr": None}
    if len(payload) > limit:
        return {"exit": 3, "actions": [], "stderr": "payload_too_large"}
    b64 = base64.b64encode(payload).decode()
    direct = "\x1b]52;c;" + b64 + "\x07"
    actions = []
    attempted = False
    if env.get("tmux") and env.get("tmuxBinary"):
        attempted = True
        actions.append({"dest": "tmux-buffer", "argv": ["tmux", "load-buffer", "-w", "-"], "stdinBytes": len(payload)})
        if env.get("tmuxOk", True):
            return {"exit": 0, "actions": actions, "stderr": None}
    if env.get("tty"):
        seq = ("\x1bPtmux;" + direct.replace("\x1b", "\x1b\x1b") + "\x1b\\") if env.get("tmux") else direct
        actions.append({"dest": "tty-osc52", "sequence": seq})
        return {"exit": 0, "actions": actions, "stderr": None}
    return {"exit": 4, "actions": actions, "stderr": "destination_failed" if attempted else "no_destination"}


# ----------------------------------------------------------------------------- LaTeX

def norm_path(p):
    if not isinstance(p, str) or not p or len(p) > 256 or "\x00" in p or "\\" in p or p.startswith("/") or p.startswith("~"):
        return None
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if any(x == ".." for x in parts):
        return None
    return "/".join(parts) or "."


def opt_norm(o):
    return "-" + o[2:] if o.startswith("--") else o


def opt_name(o):
    return re.match(r"[^= ]*", opt_norm(o)).group(0)


def opt_forbidden(v, o, engine="pdflatex"):
    """Allowlist (workspace-preview@v2, M9): an option is valid only if, after turning a leading `--` into `-`, it equals
    a name of allowedOptions of its engine exactly. The denylists are for the record."""
    if engine == "tectonic":
        return o not in v["allowedOptions"]["tectonic"]
    return opt_norm(o) not in v["allowedOptions"]["latexmk"]


def latex_validate(I, cfg):
    L = I["latex"]
    v = L["validation"]
    errs = set()
    allowed = {"engine", "cache_dir", "options", "documents", "preview"}
    if not isinstance(cfg, dict) or set(cfg) - allowed:
        errs.add("unknown_member")
    cfg = cfg if isinstance(cfg, dict) else {}
    engine = cfg.get("engine", L["defaults"]["engine"])
    if engine not in L["engines"]:
        errs.add("engine_unsupported")
    cache = norm_path(cfg.get("cache_dir", L["defaults"]["cache_dir"]))
    if cache is None or cache == ".":
        errs.add("cache_dir_unsafe")
        cache = None
    opts = cfg.get("options", [])
    if len(opts) > v["limits"]["options"]:
        errs.add("options_too_many")
    skip = False
    for i, o in enumerate(opts):
        if skip:
            skip = False
            continue
        if not isinstance(o, str) or not o or len(o) > v["limits"]["optionLength"] or re.search(r"[\x00\r\n]", o):
            errs.add("option_invalid")
        elif engine == "tectonic" and o == "-Z":
            # two-element form: `-Z` followed by a value that completes an allowed `-Z <value>`
            nxt = opts[i + 1] if i + 1 < len(opts) else None
            if isinstance(nxt, str) and ("-Z " + nxt) in v["allowedOptions"]["tectonic"]:
                skip = True
            else:
                errs.add("option_forbidden")
        elif opt_forbidden(v, o, engine):
            errs.add("option_forbidden")
    docs_in = cfg.get("documents", [])
    if len(docs_in) > v["limits"]["documents"]:
        errs.add("documents_too_many")
    names, docs = set(), []
    for d in docs_in:
        if not isinstance(d, dict) or set(d) - {"name", "source", "output_dir"}:
            errs.add("unknown_member")
            d = d if isinstance(d, dict) else {}
        name = d.get("name")
        if not isinstance(name, str) or not re.fullmatch(v["nameRegex"], name):
            errs.add("document_name_invalid")
        elif name in names:
            errs.add("document_name_duplicate")
        names.add(name)
        src = norm_path(d.get("source"))
        if src is None:
            errs.add("document_source_unsafe")
        elif not src.endswith(".tex"):
            errs.add("document_source_not_tex")
        if "output_dir" in d:
            out = norm_path(d["output_dir"])
            if out is None:
                errs.add("document_output_dir_unsafe")
        else:
            out = (cache + "/" + name) if (cache and isinstance(name, str)) else None
        if out is not None and cache is not None and not out.startswith(cache + "/"):
            errs.add("document_output_dir_outside_cache")
        docs.append({"name": name, "source": src, "output_dir": out})
    outs = [d["output_dir"] for d in docs if d["output_dir"]]
    for i, a in enumerate(outs):
        for b in outs[i + 1:]:
            if a == b or a.startswith(b + "/") or b.startswith(a + "/"):
                errs.add("document_output_dir_duplicate")
    pv = cfg.get("preview", {})
    if not isinstance(pv, dict) or set(pv) - {"document"}:
        errs.add("unknown_member")
        pv = pv if isinstance(pv, dict) else {}
    if "document" in pv and pv["document"] not in names:
        errs.add("preview_document_unknown")
    ok = not errs
    return {"ok": ok, "errors": sorted(errs), "engine": engine, "cache_dir": cache, "options": list(opts),
            "documents": docs if ok else [], "preview_document": pv.get("document")}


def latex_findings(opts):
    norm = [opt_norm(o) for o in opts]
    hit = any(opt_name(o) in ("-shell-escape", "-shell-restricted") for o in opts)
    for i, o in enumerate(norm):
        if o.startswith("-Z") and o[2:].strip().startswith("shell-escape"):
            hit = True
        if o == "-Z" and i + 1 < len(norm) and norm[i + 1].startswith("shell-escape"):
            hit = True
    return ["shell_escape_enabled"] if hit else []


def latex_plan(I, cfg, name, workspace="/ws"):
    v = latex_validate(I, cfg)
    assert v["ok"], v["errors"]
    L = I["latex"]
    doc = next(d for d in v["documents"] if d["name"] == name)
    stage = doc["output_dir"] + "/.stage"
    eng = L["engines"][v["engine"]]
    if v["engine"] == "tectonic":
        argv = ["tectonic", "--only-cached", "--outdir", stage] + v["options"] + [doc["source"]]
    else:
        argv = ["latexmk", eng["flag"], "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-recorder",
                ] + ([] if latex_findings(v["options"]) else ["-no-shell-escape"]) + [f"-outdir={stage}"] + v["options"] + [doc["source"]]
    env = {"HOME": "<inherited>", "PATH": "<inherited>", "LANG": "C.UTF-8", "TERM": "dumb",
           "TEXMFVAR": f"{workspace}/{v['cache_dir']}/texmf-var", "TEXMFCONFIG": f"{workspace}/{v['cache_dir']}/texmf-config",
           "openout_any": "p"}
    stem = posixpath.splitext(posixpath.basename(doc["source"]))[0]
    return {"name": name, "engine": v["engine"], "cwd": workspace, "argv": argv, "env": env, "stage": stage,
            "stagePdf": f"{stage}/{stem}.pdf", "publishedPdf": f"{doc['output_dir']}/{name}.pdf",
            "buildLog": f"{v['cache_dir']}/logs/{name}.build.log", "texLog": f"{v['cache_dir']}/logs/{name}.tex.log",
            "state": f"{v['cache_dir']}/state/{name}.json", "findings": latex_findings(v["options"])}


def preview_manifest(I, cfg):
    v = latex_validate(I, cfg)
    assert v["ok"]
    docs = []
    for d in v["documents"]:
        docs.append({"name": d["name"], "pdf": d["output_dir"][len(v["cache_dir"]) + 1:] + "/" + d["name"] + ".pdf"})
    pref = v["preview_document"] or (docs[0]["name"] if docs else None)
    return {"schemaVersion": "aibox.preview-site/v1", "preferred": pref, "documents": docs}


def build_result(I, case):
    L = I["latex"]
    cfg = case["config"]
    names = case.get("names", [])
    installed = set(case.get("installed", []))
    outcomes = case.get("outcomes", {})
    sources = set(case.get("sources", []))
    prior = set(case.get("lastGood", []))
    base = {"schemaVersion": "aibox.tex-result/v1", "command": "build"}
    v = latex_validate(I, cfg)
    if not v["ok"]:
        return {**base, "status": "config_invalid", "exit": 4, "engine": None, "documents": [], "findings": [{"id": e} for e in v["errors"]],
                "missingTools": [], "error": "latex_config_invalid"}
    if not v["documents"]:
        return {**base, "status": "config_invalid", "exit": 4, "engine": v["engine"], "documents": [], "findings": [], "missingTools": [], "error": "no_documents"}
    allnames = [d["name"] for d in v["documents"]]
    if any(n not in allnames for n in names):
        return {**base, "status": "config_invalid", "exit": 4, "engine": v["engine"], "documents": [], "findings": [], "missingTools": [], "error": "unknown_document"}
    sel = [d for d in v["documents"] if not names or d["name"] in names]
    findings = [{"id": f} for f in latex_findings(v["options"])]
    req = L["engines"][v["engine"]]["requires"]
    missing = [t for t in req if t not in installed]
    docs = []
    if missing:
        for d in sel:
            docs.append({"name": d["name"], "source": d["source"], "outputDir": d["output_dir"], "pdf": f"{d['output_dir']}/{d['name']}.pdf",
                         "status": "not_attempted", "lastGoodPdf": d["name"] in prior, "published": False})
        mt = [{"tool": t, "feature": I["toolFeatures"].get(t)} for t in missing]
        findings.append({"id": "toolchain_missing"})
        return {**base, "status": "toolchain_missing", "exit": 3, "engine": v["engine"], "documents": docs, "findings": sorted(findings, key=lambda f: f["id"]), "missingTools": mt, "error": None}
    bad = False
    for d in sel:
        if d["source"] not in sources:
            st = "missing_source"
        else:
            st = {"ok": "built", "fail": "failed", "timeout": "timeout"}[outcomes.get(d["name"], "ok")]
        bad = bad or st != "built"
        docs.append({"name": d["name"], "source": d["source"], "outputDir": d["output_dir"], "pdf": f"{d['output_dir']}/{d['name']}.pdf",
                     "status": st, "lastGoodPdf": st == "built" or d["name"] in prior, "published": st == "built"})
    return {**base, "status": "failed" if bad else "ok", "exit": 1 if bad else 0, "engine": v["engine"], "documents": docs,
            "findings": sorted(findings, key=lambda f: f["id"]), "missingTools": [], "error": None}


def _tick(t, poll):
    return int(math.ceil(t / poll) * poll)


def watch_schedule(I, case):
    w = I["latex"]["watch"]["loop"]
    poll, deb = w["pollMilliseconds"], w["debounceMilliseconds"]
    durations = case["durations"]
    results = case.get("results", ["ok"] * len(durations))
    obs = sorted(_tick(e["t"], poll) for e in case["events"] if e["kind"] == "change")
    builds = [{"start": 0, "end": durations[0], "reason": "initial", "status": results[0]}]
    k = 1
    while k < len(durations):
        last = builds[-1]
        pending = [o for o in obs if o > last["start"]]
        if not pending:
            break
        cand = _tick(max(last["end"], pending[0] + deb), poll)
        while True:
            lastobs = max(o for o in pending if o <= cand) if any(o <= cand for o in pending) else pending[0]
            nxt = _tick(max(last["end"], lastobs + deb), poll)
            if nxt == cand:
                break
            cand = nxt
        builds.append({"start": cand, "end": cand + durations[k], "reason": "change", "status": results[k]})
        k += 1
    published = None
    for i, b in enumerate(builds):
        if b["status"] == "ok":
            published = i
        b["publishedBuild"] = published
    return builds


def watch_set(I, case):
    ws, cache, src = case["workspace"], case["cache_dir"], case["source"]
    s = {src}
    for line in case.get("fls", "").splitlines():
        if not line.startswith("INPUT "):
            continue
        p = line[6:].strip()
        if p.startswith("/"):
            if not p.startswith(ws + "/"):
                continue
            p = p[len(ws) + 1:]
        p = posixpath.normpath(p)
        if p == cache or p.startswith(cache + "/"):
            continue
        s.add(p)
    return sorted(s)


# ----------------------------------------------------------------------------- preview server

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _decode_once(path):
    return re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), path)


def server_headers(I, kind, name=None):
    H = I["previewSite"]["server"]["headers"]
    h = dict(H["all"])
    if kind == "html":
        h.update(H["html"])
    elif kind == "pdf":
        h.update({k: v.replace("<name>", name or "") for k, v in H["pdf"].items()})
    return dict(sorted(h.items()))


def server_decide(I, case):
    S = I["previewSite"]["server"]
    req = case["request"]
    manifest = case["manifest"]
    fs = case.get("fs", {})
    streams = case.get("openStreams", 0)

    def err(status, ident, allow=None):
        r = {"status": status, "type": "application/json", "body": {"error": ident}, "headers": server_headers(I, "json")}
        if allow:
            r["headers"] = dict(sorted({**r["headers"], "Allow": allow}.items()))
        return r

    target = req["target"]
    hosts = [h for h in req.get("headers", []) if h[0].lower() == "host"]
    if len(hosts) > 1 or req.get("body"):
        return err(400, "bad_request")
    if not target.startswith("/") or "\x00" in target or "\\" in target or "//" in target.split("?")[0]:
        return err(400, "bad_request")
    rawpath = target.split("?")[0]
    dec = _decode_once(rawpath)
    if re.search(r"%2[fF]|%5[cC]|%00", rawpath) or "\x00" in dec or "\\" in dec or "//" in dec or any(p == ".." for p in dec.split("/")) or re.search(r"%2[eE]", rawpath) and ".." in dec:
        return err(400, "bad_request")
    if re.search(r"%2[fF]|%5[cC]|%00", rawpath):
        return err(400, "bad_request")
    allowed = ["localhost", "127.0.0.1", "[::1]"] + list(case.get("allowedHosts", []))
    if not hosts:
        return err(403, "host_not_allowed")
    hv = hosts[0][1]
    # the value is `<host>` or `<host>:<port>` (1 to 5 digits) and nothing else (workspace-preview@v2, m5)
    hm = re.fullmatch(r"(\[[0-9A-Fa-f:.]+\]|[^:\[\]]*)(?::([0-9]{1,5}))?", hv)
    hostpart = hm.group(1) if hm else None
    if hostpart not in allowed:
        return err(403, "host_not_allowed")
    if any(h[0].lower() == "sec-fetch-site" and h[1].strip().lower() not in ("same-origin", "none") for h in req.get("headers", [])):
        return err(403, "cross_site_refused")
    method = req["method"]
    if method not in S["methods"]:
        return err(405, "method_not_allowed", "GET, HEAD")
    path = dec
    docs = {d["name"]: d for d in manifest["documents"]}

    def view(name=None):
        kind = "viewer" if name else ("viewer-single" if len(docs) == 1 else "index")
        return kind

    if path == "/health":
        return {"status": 200, "type": "application/json", "body": {"status": "ok"}, "headers": server_headers(I, "json")}
    if path == "/":
        if len(docs) == 1:
            return {"status": 200, "type": "text/html; charset=utf-8", "view": "viewer:" + next(iter(docs)), "headers": server_headers(I, "html")}
        return {"status": 200, "type": "text/html; charset=utf-8", "view": "index", "headers": server_headers(I, "html")}
    if path in ("/assets/viewer.js", "/assets/viewer.css"):
        t = "text/javascript; charset=utf-8" if path.endswith(".js") else "text/css; charset=utf-8"
        return {"status": 200, "type": t, "view": "asset", "headers": server_headers(I, "html")}
    name, endpoint = None, None
    if path in ("/document.pdf", "/events"):
        name, endpoint = manifest.get("preferred"), path[1:]
        if name not in docs:
            return err(404, "not_found")
    else:
        parts = path.strip("/").split("/")
        if parts[0] != "documents" or len(parts) not in (2, 3):
            return err(404, "not_found")
        if not _NAME.fullmatch(parts[1]):
            return err(400, "bad_request")
        name = parts[1]
        if name not in docs:
            return err(404, "not_found")
        endpoint = parts[2] if len(parts) == 3 else ""
    if endpoint == "":
        return {"status": 200, "type": "text/html; charset=utf-8", "view": "viewer:" + name, "headers": server_headers(I, "html")}
    if endpoint == "events":
        if method != "GET":
            return err(405, "method_not_allowed", "GET")
        if streams >= S["limits"]["maxEventStreams"]:
            return err(503, "too_many_streams")
        return {"status": 200, "type": "text/event-stream", "view": "events:" + name,
                "headers": dict(sorted({**server_headers(I, "json")}.items()))}
    if endpoint == "document.pdf":
        f = fs.get(docs[name]["pdf"], {"kind": "missing"})
        k = f["kind"]
        if k in ("missing", "link-out"):
            return err(404, "not_built")
        if k == "nonpdf":
            return err(404, "not_a_pdf")
        if f.get("size", 0) > S["limits"]["maxPdfBytes"]:
            return err(404, "too_large")
        rng = [v for (h, v) in req.get("headers", []) if h.lower() == "range"]
        status = 206 if (rng and re.fullmatch(r"bytes=\d*-\d*", rng[0]) and rng[0] != "bytes=-") else 200
        return {"status": status, "type": "application/pdf", "view": "pdf:" + name, "headers": server_headers(I, "pdf", name)}
    return err(404, "not_found")


# ----------------------------------------------------------------------------- exposure analysis

LOOP = ("127.0.0.1", "::1", "localhost")


def _is_loop(h):
    return h is not None and (h in LOOP or h.startswith("127."))


def _port_entries(svc):
    out = []
    for p in svc.get("ports", []) or []:
        if isinstance(p, dict):
            out.append((p.get("host_ip"), int(p.get("target", 0))))
        else:
            s = str(p).split("/")[0]
            host = None
            if s.startswith("["):
                host, rest = s[1:].split("]", 1)
                parts = rest.lstrip(":").split(":")
            else:
                parts = s.split(":")
                if len(parts) == 3:
                    host = parts[0]
            out.append((host, int(parts[-1])))
    return out


def _mounts(svc):
    out = []
    for v in svc.get("volumes", []) or []:
        if isinstance(v, dict):
            out.append({"type": v.get("type", "volume"), "source": v.get("source"), "ro": bool(v.get("read_only"))})
        else:
            parts = str(v).split(":")
            ro = parts[-1] == "ro" if len(parts) >= 3 else False
            typ = "bind" if parts[0].startswith((".", "/", "~")) else "volume"
            out.append({"type": typ, "source": parts[0], "ro": ro})
    return out


def exposure_findings(I, case):
    comp = case["compose"]
    svc = (comp.get("services") or {}).get(I["previewSite"]["serviceName"])
    if svc is None:
        return ["preview_service_absent"]
    f = set()
    cache = posixpath.normpath(case["cacheDir"])
    for host, _t in _port_entries(svc):
        if not _is_loop(host):
            f.add("preview_public_bind")
    for m in _mounts(svc):
        if m["type"] == "tmpfs" or not m["ro"]:
            f.add("preview_writable_mount")
        if m["type"] == "bind":
            src = posixpath.normpath(posixpath.join(case["composeDir"], m["source"]))
            if src != cache:
                f.add("preview_mounts_workspace")
            if m["source"] in ("/var/run/docker.sock", "/run/docker.sock"):
                f.add("preview_privileged")
    if svc.get("privileged") or svc.get("cap_add") or svc.get("devices") or any(k in svc for k in ("network_mode", "pid", "ipc", "volumes_from", "security_opt")):
        f.add("preview_privileged")
    if "@sha256:" not in str(svc.get("image", "")):
        f.add("preview_image_unpinned")
    if svc.get("environment") or svc.get("env_file") or svc.get("secrets"):
        f.add("preview_environment_set")
    if svc.get("read_only") is not True:
        f.add("preview_rootfs_writable")
    if str(svc.get("user", "")).split(":")[0] in ("", "0", "root"):
        f.add("preview_user_root")
    cmd = svc.get("command") or []
    port = int(cmd[cmd.index("--port") + 1]) if "--port" in cmd else 8765
    pe = _port_entries(svc)
    if len(pe) > 1 or any(t != port for _h, t in pe):
        f.add("preview_publishes_extra_port")
    return sorted(f)


def exposure_line(I, ids):
    errs = {k for k, v in I["findings"].items() if v[0] == "error"}
    return "preview exposure: not read-only loopback" if any(i in errs for i in ids) else "preview exposure: loopback, read-only"


# ----------------------------------------------------------------------------- YAML (minimal, deterministic)

def to_yaml(obj, indent=0):
    pad = "  " * indent
    lines = []

    def scalar(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return json.dumps(v)
        if v is None:
            return "null"
        return json.dumps(v, ensure_ascii=False)

    def key(k):
        return k if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", k) else json.dumps(k)

    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{pad}{key(k)}:")
                lines.append(to_yaml(v, indent + 1))
            elif isinstance(v, dict):
                lines.append(f"{pad}{key(k)}: {{}}")
            elif isinstance(v, list):
                lines.append(f"{pad}{key(k)}: []")
            else:
                lines.append(f"{pad}{key(k)}: {scalar(v)}")
    else:
        for v in obj:
            if isinstance(v, dict) and v:
                first = True
                body = to_yaml(v, indent + 1).split("\n")
                for ln in body:
                    lines.append((f"{pad}- " + ln.lstrip()) if first else ln)
                    first = False
            elif isinstance(v, list):
                lines.append(f"{pad}-")
                lines.append(to_yaml(v, indent + 1))
            else:
                lines.append(f"{pad}- {scalar(v)}")
    return "\n".join(lines)


def tex_exit(case):
    return build_result(load(), case)["exit"]


# ----------------------------------------------------------------------------- seccomp policy and Vim background

def filter_decide(I, case):
    """case: arch (x86_64|aarch64|other), nr (symbolic name), x32 (bool, x86_64 only), domain (AF_* name or null)."""
    P = I["sandbox"]["network"]["filterPolicy"]
    if case["arch"] not in P["architectures"]:
        return "KILL"
    if case.get("x32") and case["arch"] == "x86_64":
        return "EPERM"
    nr = case["nr"]
    if nr in P["denySyscalls"]:
        return "EPERM"
    if nr in P["socketCalls"] and case.get("domain") != "AF_UNIX":
        return "EPERM"
    return "ALLOW"


def vim_background(I, text):
    """text: content of theme/selection.json or None where the file is absent; returns the value of 'background'."""
    B = I["vim"]["background"]
    if text is None:
        return B["fallback"]
    try:
        doc = json.loads(text)
        m = doc.get("effectiveMode") if isinstance(doc, dict) else None
    except ValueError:
        m = None
    return m if m in ("light", "dark") else B["fallback"]


# ---------------------------------------------------------------- git safety (B1, F8, F19)
def _git_isspace(c):
    return c in " \t\n\v\f\r"


def _git_keychar(c):
    return c.isascii() and (c.isalnum() or c == "-")


def parse_git_config(text):
    """Tokenize a git configuration file the way git's parser (config.c git_parse_source) does, without evaluating it.

    Returns (entries, ok): an entry is (section, subsection or None, name, value or None); section and name are lower
    case, the subsection is as written (a backslash escapes the next character), a legacy `[a.b]` header keeps its dot in
    the section. ok is False where git itself would report a syntax error."""
    s = text.replace("\r\n", "\n")
    n = len(s)
    i = 0
    out = []
    sec = sub = None
    have = False
    comment = False
    while i < n:
        c = s[i]
        i += 1
        if c == "\n":
            comment = False
            continue
        if comment or _git_isspace(c):
            continue
        if c in "#;":
            comment = True
            continue
        if c == "[":
            name = ""
            sub = None
            while True:
                if i >= n:
                    return out, False
                c = s[i]
                i += 1
                if c == "]":
                    break
                if _git_isspace(c):
                    # extended form: [base "sub"]
                    while True:
                        if c == "\n":
                            return out, False
                        if i >= n:
                            return out, False
                        c = s[i]
                        i += 1
                        if not _git_isspace(c):
                            break
                    if c != '"':
                        return out, False
                    sb = ""
                    while True:
                        if i >= n:
                            return out, False
                        c = s[i]
                        i += 1
                        if c == "\n":
                            return out, False
                        if c == '"':
                            break
                        if c == "\\":
                            if i >= n:
                                return out, False
                            c = s[i]
                            i += 1
                            if c == "\n":
                                return out, False
                        sb += c
                    if i >= n or s[i] != "]":
                        return out, False
                    i += 1
                    sub = sb
                    break
                if not (_git_keychar(c) or c == "."):
                    return out, False
                name += c.lower()
            if not name:
                return out, False
            sec, have = name, True
            continue
        if not (c.isascii() and c.isalpha()):
            return out, False
        if not have:
            return out, False
        key = c.lower()
        while i < n and _git_keychar(s[i]):
            key += s[i].lower()
            i += 1
        while i < n and s[i] in " \t":
            i += 1
        if i < n and s[i] != "\n":
            if s[i] != "=":
                return out, False
            i += 1
            val = ""
            quote = cm = False
            space = 0
            while True:
                if i >= n:
                    if quote:
                        return out, False
                    break
                c = s[i]
                i += 1
                if c == "\n":
                    if quote:
                        return out, False
                    break
                if cm:
                    continue
                if _git_isspace(c) and not quote:
                    if val:
                        space += 1
                    continue
                if not quote and c in ";#":
                    cm = True
                    continue
                if space:
                    val += " " * space
                    space = 0
                if c == "\\":
                    if i >= n:
                        return out, False
                    c = s[i]
                    i += 1
                    if c == "\n":
                        continue
                    if c == "t":
                        c = "\t"
                    elif c == "b":
                        c = "\b"
                    elif c == "n":
                        c = "\n"
                    elif c not in '\\"':
                        return out, False
                    val += c
                    continue
                if c == '"':
                    quote = not quote
                    continue
                val += c
            out.append((sec, sub, key, val))
        else:
            out.append((sec, sub, key, None))
    return out, True


def _glob(pat, s):
    return re.fullmatch(re.escape(pat).replace(r"\*", ".*"), s, re.I | re.S) is not None


def _allowed_key(I, sec, sub, name):
    A = I["gitSafety"]["configAllowlist"]
    shape = f"{sec}.<name>.{name}" if sub is not None else f"{sec}.{name}"
    if shape in A["keys"]:
        return True
    for fam in A["families"]:
        if fam["section"] != sec:
            continue
        if sub is None:
            pass
        elif fam["subsection"] != "any":
            continue
        if any(_glob(g, name) for g in fam["exceptNames"]):
            continue
        if sub is not None and any(_glob(g, sub) for g in fam["exceptSubsections"]):
            continue
        return True
    return False


def _bare_false(val):
    return val is not None and val.lower() in ("false", "no", "off", "0")


def git_decide(I, case):
    """case: dir, entries {path: dir|file|link|fifo}, owner (me|other), foreign [paths], files {path: text}, config (legacy: text of <found .git>/config)."""
    G = I["gitSafety"]
    ents = case.get("entries", {})
    files = case.get("files", {})
    foreign = set(case.get("foreign", []))
    allother = case.get("owner", "me") != "me"

    def etype(p):
        t = ents.get(p)
        if t is None and (p == "/" or any(k.startswith(p.rstrip("/") + "/") for k in ents)):
            return "dir"
        return t

    def mine(p):
        return not allother and p not in foreign

    d = case["dir"]
    while True:
        gp = (d.rstrip("/") + "/.git") if d != "/" else "/.git"
        t = ents.get(gp)
        if t is not None:
            break
        if d == "/":
            t = None
            break
        d = posixpath.dirname(d) or "/"
    if t is None:
        if all(ents.get(case["dir"].rstrip("/") + "/" + n) for n in ("HEAD", "objects", "refs")):
            return {"decision": "refuse", "reason": "bare_repository"}
        return {"decision": "none", "reason": "not_repository"}
    wt = posixpath.dirname(gp) or "/"

    def text_of(p):
        if p in files:
            return files[p]
        if p == gp + "/config" and "config" in case:
            return case["config"]
        return ""

    def one_line(s):
        if s.endswith("\n"):
            s = s[:-1]
        if "\n" in s or "\x00" in s or not s or len(s) > 4096:
            return None
        return s

    def walk(base, rel):
        p = rel if rel.startswith("/") else posixpath.join(base, rel)
        cur = "/"
        for comp in p.split("/"):
            if comp in ("", "."):
                continue
            if comp == "..":
                cur = posixpath.dirname(cur) or "/"
                continue
            cur = cur.rstrip("/") + "/" + comp
            if etype(cur) != "dir":
                return None
        return cur

    link = {"decision": "refuse", "reason": "gitdir_link"}
    if t == "dir":
        gd = cd = gp
        if ents.get(gd + "/commondir"):
            return link
        entries_to_own = [wt, gp, gd]
    elif t == "file":
        s = one_line(text_of(gp))
        if s is None or not s.startswith("gitdir: ") or len(text_of(gp).encode()) > 4096:
            return link
        gd = walk(wt, s[len("gitdir: "):])
        if gd is None:
            return link
        cd = gd
        entries_to_own = [wt, gp, gd]
        if ents.get(gd + "/commondir") == "file":
            cs = one_line(text_of(gd + "/commondir"))
            if cs is None:
                return link
            cd = walk(gd, cs)
            if cd is None:
                return link
            bs = one_line(text_of(gd + "/gitdir"))
            if ents.get(gd + "/gitdir") != "file" or bs is None:
                return link
            back = posixpath.normpath(bs if bs.startswith("/") else posixpath.join(gd, bs))
            if back != gp:
                return link
            entries_to_own += [cd, gd + "/commondir", gd + "/gitdir"]
        elif ents.get(gd + "/commondir"):
            return link
    else:
        return link
    if not all(mine(p) for p in entries_to_own):
        return {"decision": "refuse", "reason": "foreign_owner"}
    for fpath, reason, first in ((cd + "/config", "config_unreadable", True), (gd + "/config.worktree", "config_worktree", False)):
        ty = ents.get(fpath)
        if ty is None and not first:
            continue
        if ty != "file" or not mine(fpath):
            if ty == "file":
                return {"decision": "refuse", "reason": "foreign_owner"} if first else {"decision": "refuse", "reason": reason}
            return {"decision": "refuse", "reason": reason}
        txt = text_of(fpath)
        if len(txt.encode()) > 1048576:
            return {"decision": "refuse", "reason": reason}
        keys, ok = parse_git_config(txt)
        if not ok:
            return {"decision": "refuse", "reason": reason}
        for sec, sub, name, val in keys:
            full = sec + ("." + sub if sub is not None else "") + "." + name
            if not _allowed_key(I, sec, sub, name):
                return {"decision": "refuse", "reason": "repository_config_unsafe", "key": full[:64]}
            if sec == "core" and sub is None and name == "bare" and not _bare_false(val):
                return {"decision": "refuse", "reason": "bare_repository"}
    return {"decision": "run", "argvPrefix": G["argvPrefix"], "gitDir": gd, "commonDir": cd, "workTree": wt}
