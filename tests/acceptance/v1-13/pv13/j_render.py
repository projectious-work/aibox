"""J-PV-03 (format matrix and classification), J-PV-04 (render chains), J-PV-05 (bounds, caps, sanitizing), J-PV-08 (hostile files)."""

from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
import zipfile
from pathlib import Path

from .lib import (Box, Listener, PvTools, T, cache_key, canary_leaks, exe_of, fix_paths, hexb, journey, jeq, pids_alive, kill_all, png_head, pv,
                  sha256_bytes, tree_files, write)

PNG_OUT = {"resvg", "rsvg-convert", "gs", "pdftoppm", "mutool", "ffmpeg"}
CLASSIFY_FINDINGS = {"magic_mismatch", "unsupported_format", "not_regular_file"}
RUN_FIELDS = ("schemaVersion", "path", "format", "status", "previewer", "tool", "fallbackLevel", "argv", "findings")


def build_case(box: Box, case: dict, *, installed: list[str] | None = None) -> Path:
    rel = case["path"][len("/w/"):]
    kind = case.get("kind", "file")
    p = box.ws / rel
    if kind == "directory":
        p.mkdir(parents=True, exist_ok=True)
        write(p / "a.txt", "x")
    elif kind == "fifo":
        p.parent.mkdir(parents=True, exist_ok=True)
        os.mkfifo(p)
    else:
        head = hexb(case["headHex"])
        if "pixels" in case:
            h = 1000 if case["pixels"] <= 10_000_000 else 10000
            head = png_head(case["pixels"] // h, h)
        elif head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) < 33:
            head = png_head(10, 10)
        box.file(rel, head, size=case.get("size"))
    box.install(case["installed"] if installed is None else installed)
    return p


def set_behaviors(box: Box, case: dict) -> None:
    outcomes = case.get("outcomes", {})
    for tool in case["installed"]:
        kw: dict = {"mode": {"ok": "ok", "fail": "fail", "timeout": "timeout", "truncated": "truncated"}.get(outcomes.get(tool, "ok"), "ok")}
        if tool in PNG_OUT:
            kw["png"] = True
        box.set(tool, **kw)


def expected_for(box: Box, case: dict, golden: dict, p: Path) -> dict:
    """The golden with the virtual workspace, cache root and key replaced by the real ones (the key formula is the spec's)."""
    st = p.lstat()
    fmt, mode = golden["format"], case.get("mode", "auto")
    cols, rows, page = case.get("width", 80), case.get("height", 24), case.get("page", 1)
    vsize = case.get("size", len(hexb(case["headHex"])))
    vkey = cache_key(case["path"], vsize, 0, fmt, mode, page, cols, rows)
    rkey = cache_key(str(p), st.st_size, st.st_mtime_ns, fmt, mode, page, cols, rows)
    g = fix_paths(golden, str(box.ws))
    txt = json.dumps(g).replace("/cache/preview", str(box.cache)).replace(vkey, rkey)
    return json.loads(txt)


def argv_equal(got, want, cache: Path) -> bool:
    if got is None or want is None:
        return got == want
    if isinstance(want[0], list):
        return isinstance(got, list) and len(got) == len(want) and all(argv_equal(g, w, cache) for g, w in zip(got, want))
    if len(got) != len(want):
        return False
    for g, w in zip(got, want):
        m = re.fullmatch(re.escape(str(cache)) + r"/tmp/([0-9a-f]{32})/empty", w)
        if m:   # READINGS PV-R4: the golden names the key where the spec names <renderId>; any one directory name below tmp/ is accepted
            if not re.fullmatch(re.escape(str(cache)) + r"/tmp/[^/]+/empty", g):
                return False
        elif g != w:
            return False
    return True


def render_args(case: dict, p: Path) -> list[str]:
    a = ["render", str(p)]
    for k, f in (("width", "--width"), ("height", "--height"), ("page", "--page"), ("mode", "--mode")):
        if k in case:
            a += [f, str(case[k])]
    return a + ["--format", "json"]


def try_json(r):
    try:
        return r.json()
    except ValueError:
        return None


def projection(res: dict) -> dict:
    out = {k: res.get(k) for k in RUN_FIELDS}
    out["output"] = {k: (res.get("output") or {}).get(k) for k in ("kind", "mediaType")}
    return out


# ------------------------------------------------------------------------------------------------------ J-PV-03

@journey("J-PV-03", "offline", ["PV-030", "PV-031", "PV-043"])
def j03(t: T) -> None:
    c = pv(t)
    box = Box(t, label="matrix")
    with t.case("formats --format json"):
        r = box.preview(["formats", "--format", "json"])
        t.check(r.exit == 0, "formats exits 0", reqs="PV-030", result=r)
        t.eq(try_json(r), c.fixture("matrix/formats.golden.json"), "the matrix equals fixtures/matrix/formats.golden.json", reqs="PV-030", result=r)
        r2 = box.preview(["formats"])
        t.check(r2.exit == 0 and "markdown" in r2.out and "sqlite" in r2.out, "formats in text form names the formats", reqs="PV-030", result=r2)
    cases = c.fixture("matrix/classification.json")["cases"]
    gold = c.fixture("matrix/classification.golden.json")
    for case in cases:
        with t.case(case["id"] + " " + case["path"]):
            b = Box(t, label=case["id"])      # no tool is installed: the result holds the classification and tool_missing only
            p = build_case(b, {**case, "installed": []})
            r = b.preview(["render", str(p), "--format", "json"])
            res = try_json(r)
            want = gold[case["id"]]
            if not t.check(res is not None, "render prints one JSON object", reqs="PV-031", result=r):
                continue
            t.eq(res.get("format"), want["format"], "format equals the classification golden", reqs=["PV-031", "PV-043"], result=r)
            got_f = sorted({f["id"] for f in res.get("findings", []) if f["id"] in CLASSIFY_FINDINGS})
            t.eq(got_f, sorted(want["findings"]), "classification findings equal the golden (magic_mismatch, unsupported_format, not_regular_file)", reqs="PV-031", result=r)
            if want["findings"] == ["not_regular_file"]:
                t.eq(r.exit, 4, "a FIFO is refused with exit 4", reqs="PV-058")
            else:
                t.eq(r.exit, 0, "a classified file renders (exit 0)", reqs="PV-031")
    # PV-031: case-insensitive extensions are part of the golden (c01 .PNG, c05 .DB, c13 .Pdf); a second probe of the 8192-byte text rule
    with t.case("text probe boundary"):
        b = Box(t, label="probe")
        b.file("late-nul", b"a" * 8192 + b"\x00tail")          # NUL after the first 8192 bytes: still text
        b.file("early-nul", b"a" * 8191 + b"\x00")             # NUL inside: binary
        r1 = try_json(b.preview(["render", str(b.ws / "late-nul"), "--format", "json"]))
        r2 = try_json(b.preview(["render", str(b.ws / "early-nul"), "--format", "json"]))
        t.eq((r1 or {}).get("format"), "text", "only the first 8192 bytes decide: a NUL after them is text", reqs="PV-031")
        t.eq((r2 or {}).get("format"), "binary", "a NUL inside the first 8192 bytes is binary", reqs="PV-031")


# ------------------------------------------------------------------------------------------------------ J-PV-04

@journey("J-PV-04", "offline", ["PV-006", "PV-033", "PV-034", "PV-035", "PV-036", "PV-039", "PV-040", "PV-041", "PV-042", "PV-043", "PV-044",
    "PV-045", "PV-046", "PV-047", "PV-048", "PV-049", "PV-098", "PV-233"])
def j04(t: T) -> None:
    c = pv(t)
    cases = c.fixture("matrix/render-cases.json")["cases"]
    gold = c.fixture("matrix/render-cases.golden.json")
    fmtmap = {f["id"]: f for f in c.interfaces["formats"]}
    for case in cases:
        with t.case(case["id"]):
            box = Box(t, label=case["id"])
            p = build_case(box, case)
            set_behaviors(box, case)
            want = expected_for(box, case, gold[case["id"]], p)
            # the executed vector of the winning step is the only one the fake accepts (a vector outside the case fails the journey)
            if want.get("argv"):
                vecs = want["argv"] if isinstance(want["argv"][0], list) else [want["argv"]]
                for v in vecs:
                    if v[0] in case["installed"]:
                        box.set(v[0], expect=[v] if not any(re.search(r"/tmp/[0-9a-f]{32}/empty", a) for a in v) else None)
            r = box.preview(render_args(case, p), timeout=45)
            res = try_json(r)
            if not t.check(res is not None, "render --format json prints exactly one JSON object and nothing else", reqs="PV-035", result=r):
                continue
            t.eq(c.validate("preview-result", res), [], "the result validates against preview-result.schema.json", reqs="PV-035", result=r)
            got = projection(res)
            w = projection(want)
            if "input_too_large" in [f["id"] for f in w["findings"]] and "output_truncated" not in [f["id"] for f in w["findings"]]:
                # PV-R22: the text head of a file above its bound is a cut of that file; the content of the padding is not in the case, and a
                # single long line is cut at 1000 columns by the sanitizer rule (interfaces sanitizer.linesAndColumns), so output_truncated may
                # accompany input_too_large; every other finding must equal the golden
                got = {**got, "findings": [f for f in got["findings"] if f["id"] != "output_truncated"]}
            for k in ("schemaVersion", "path", "format", "status", "previewer", "tool", "fallbackLevel", "findings", "output"):
                t.eq(got[k], w[k], f"{k} equals the golden", reqs=["PV-033", "PV-034", "PV-036"], result=r)
            t.check(argv_equal(got["argv"], w["argv"], box.cache), "the executed argument vector equals the golden (placeholders resolved)", reqs=["PV-033", "PV-040", "PV-041", "PV-042", "PV-043", "PV-044", "PV-045", "PV-046", "PV-047", "PV-048"],
                    expected=w["argv"], actual=got["argv"], result=r)
            t.eq(r.exit, 4 if want["status"] == "refused" else 0, "exit status", reqs=["PV-034", "PV-058"], result=r)
            t.eq(box.violations(), [], "no fake received an argument vector outside its case", reqs="PV-033")
            if "input_too_large" in [f["id"] for f in want["findings"]]:
                t.eq(box.records(), [], "an input above its bound starts no renderer", reqs="PV-037")
            for rec in box.records("bat"):
                t.check("--theme=ansi" in rec["argv"], "every bat argument vector holds --theme=ansi", reqs="PV-098", actual=rec["argv"])
            for f in res.get("findings", []):
                if f["id"] == "tool_missing":
                    spec_feat = c.interfaces["toolFeatures"].get(f.get("tool"))
                    t.eq(f.get("feature"), spec_feat, "tool_missing names the catalog Feature id", reqs="PV-036")
            canary_leaks(t, [r.out, r.err], "the output and the diagnostics of a render", "PV-062")
            for rec in box.records():
                for a in rec["argv"]:
                    t.check("addon" not in a, "no v0 command in an argument", reqs="PV-036")
            # PV-039: the card shows the file name, format label, size and findings
            if want["status"] == "card" and not case.get("kind"):
                txt = subprocess_plain(box, case, p)
                t.check(Path(p).name in txt, "the card shows the file name", reqs="PV-039", actual=txt[:200])
    # PV-035: without --format json only the content (text kind) or the image path (image kind) reaches standard output
    with t.case("plain output"):
        box = Box(t, label="plain")
        p = box.file("readme.md", "# Hello\n")
        box.install(["glow"])
        box.set("glow", stdout="rendered text\n")
        r = box.preview(["render", str(p)])
        t.check(r.exit == 0 and r.out.strip() == "rendered text", "text kind: standard output holds only the sanitized content", reqs="PV-035", result=r)
        box2 = Box(t, label="plain-img")
        sv = box2.file("d.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>")
        box2.install(["resvg"])
        box2.set("resvg", png=True)
        r = box2.preview(["render", str(sv)])
        path = r.out.strip()
        t.check(r.exit == 0 and path.startswith(str(box2.cache)) and os.path.isfile(path), "image kind: standard output is the path of the image below the cache root", reqs="PV-035", result=r)
    with t.case("determinism"):
        box = Box(t, label="det")
        p = box.file("readme.md", "# Hello\n")
        box.install(["glow"])
        a = try_json(box.preview(["render", str(p), "--format", "json"]))
        b = try_json(box.preview(["render", str(p), "--format", "json"]))
        strip = lambda d: {k: ({kk: vv for kk, vv in v.items() if kk not in ("path", "bytes")} if k == "output" else v) for k, v in (d or {}).items() if k != "timing"}
        t.eq(strip(a), strip(b), "equal inputs give equal results in every member except output.path, output.bytes and timing", reqs="PV-035")
    # PV-049: check
    check_journey_part(t)
    with t.case("pages and width limits"):
        box = Box(t, label="page")
        p = box.file("p.pdf", b"%PDF-1.7\n")
        for bad in ("0", "100001", "x"):
            r = box.preview(["render", str(p), "--page", bad, "--format", "json"])
            t.check(r.exit == 2, f"--page {bad} is a usage error (exit 2)", reqs="PV-040", result=r)


def subprocess_plain(box: Box, case: dict, p: Path) -> str:
    a = ["render", str(p)] + [x for k, f in (("width", "--width"), ("height", "--height"), ("page", "--page"), ("mode", "--mode")) for x in ([f, str(case[k])] if k in case else [])]
    return box.preview(a, timeout=45).out


def check_journey_part(t: T) -> None:
    c = pv(t)
    with t.case("check"):
        full = Box(t, label="check-full", fakes=sorted(c.interfaces["toolFeatures"]))
        none = Box(t, label="check-none")
        part = Box(t, label="check-part", fakes=["bat"])
        for name, b, kind in (("all tools", full, "full"), ("no tool", none, "text-only"), ("only bat", part, "degraded")):
            before = b.digest(b.home, b.ws)
            r = b.preview(["check", "--format", "json"])
            doc = try_json(r)
            t.check(r.exit == 0 and doc is not None, f"check ({name}) exits 0 and prints JSON", reqs="PV-049", result=r)
            if doc is None:
                continue
            t.eq(c.validate("preview-check", doc), [], "the check result validates against preview-check.schema.json", reqs="PV-049", result=r)
            fm = {f["id"]: f for f in doc["formats"]}
            if name == "all tools":
                t.check(all(f["availability"] == "full" and not f["missingTools"] for k, f in fm.items() if k not in ("binary", "directory", "text", "excalidraw")), "every format with all tools present is full", reqs="PV-049")
            if name == "no tool":
                t.eq(fm["markdown"]["availability"], "text-only", "markdown with no tool is text-only", reqs="PV-049")
                t.check({m["tool"] for m in fm["markdown"]["missingTools"]} == {"glow", "bat"}, "missing tools of markdown are glow and bat", reqs="PV-049")
                t.eq({m["tool"]: m["feature"] for m in fm["markdown"]["missingTools"]}, {"glow": "preview/enhanced/glow", "bat": "preview/enhanced/bat"}, "missing tools carry the catalog Feature ids", reqs=["PV-049", "PV-036"])
            if name == "only bat":
                t.eq(fm["markdown"]["availability"], "degraded", "markdown with bat only is degraded", reqs="PV-049")
            t.eq(b.digest(b.home, b.ws), before, "check writes nothing", reqs="PV-049")
            t.eq(b.records(), [], "check starts no fake tool", reqs="PV-049")
        t.eq(c.validate("preview-check", {"schemaVersion": "aibox.preview-check/v1", "sandbox": {"networkFilter": True}, "formats": [{"id": "x", "availability": "nope", "missingTools": []}], "findings": []}) != [], True,
             "(self-check) the schema rejects an unknown availability", reqs="PV-049")


# ------------------------------------------------------------------------------------------------------ J-PV-05

@journey("J-PV-05", "offline", ["PV-037", "PV-038", "PV-045", "PV-059", "PV-232"])
def j05(t: T) -> None:
    c = pv(t)
    cases = c.fixture("matrix/render-cases.json")["cases"]
    # size cases
    for case in [x for x in cases if x["id"] in ("r38-csv-too-large", "r39-pdf-too-large", "r40-markdown-too-large", "r41-svg-large-head")]:
        with t.case(case["id"]):
            box = Box(t, label=case["id"])
            p = build_case(box, case)
            set_behaviors(box, case)
            r = box.preview(render_args(case, p), timeout=45)
            res = try_json(r) or {}
            t.check("input_too_large" in [f["id"] for f in res.get("findings", [])], "input_too_large is reported", reqs="PV-037", result=r)
            t.eq(box.records(), [], "no renderer was started for a file above the bound of its format", reqs=["PV-037", "PV-045"], result=r)
            t.check(res.get("status") in ("fallback", "card"), "the chain continues with the text head or the card", reqs="PV-037", actual=res.get("status"))
            if res.get("format") in ("csv", "svg", "markdown"):
                t.eq(res.get("status"), "fallback", "a text-like format continues with the text head", reqs="PV-037")
            else:
                t.eq(res.get("status"), "card", "another format ends in the card", reqs="PV-037")
    # output caps
    bounds = c.fixture("matrix/bounds-cases.json")["cases"]
    bgold = c.fixture("matrix/bounds-cases.golden.json")
    for bc in bounds:
        with t.case(bc["id"]):
            box = Box(t, label=bc["id"])
            arch = bc["id"].startswith("b05")
            p = box.file("a.zip" if arch else "m.md", b"PK\x03\x04\x00" if arch else "# x\n")
            tool = "7z" if arch else "glow"
            box.install([tool])
            text = "\n".join("x" * bc["gen"]["cols"] for _ in range(bc["gen"]["lines"]))
            box.set(tool, stdout=text)
            r = box.preview(["render", str(p)], timeout=45)
            out = r.out.rstrip("\n")       # READINGS PV-R5: a final line feed of the printer is not counted
            lines = len(out.split("\n"))
            g = bgold[bc["id"]]
            t.eq({"lines": lines, "bytes": len(out.encode())}, {"lines": g["lines"], "bytes": g["bytes"]}, "line and byte counts of the capped output equal the golden", reqs="PV-038", result=r)
            res = try_json(box.preview(["render", str(p), "--format", "json"], timeout=45)) or {}
            t.eq("output_truncated" in [f["id"] for f in res.get("findings", [])], g["truncated"], "output_truncated is set exactly where the output was cut", reqs="PV-038")
    with t.case("a tool that prints 10 MiB is killed"):
        box = Box(t, label="flood")
        p = box.file("m.md", "# x\n")
        box.install(["glow"])
        box.set("glow", mode="flood")
        t0 = time.monotonic()
        r = box.preview(["render", str(p), "--format", "json"], timeout=40)
        res = try_json(r) or {}
        t.check(len(r.stdout) <= 262144 * 2, "standard output stays within the cap", reqs="PV-038", actual=len(r.stdout))
        t.check("output_truncated" in [f["id"] for f in res.get("findings", [])], "output_truncated is reported", reqs="PV-038", result=r)
        t.check(time.monotonic() - t0 < 15, "the render ends well before the timeout (the writer was killed)", reqs="PV-038")
        pids = [x["pid"] for x in box.records("glow")]
        t.check(not pids_alive(pids), "the renderer that wrote beyond the cap is gone", reqs="PV-038")
        kill_all(pids_alive(pids))
    # sanitizer
    scases = c.fixture("sanitizer/cases.json")["cases"]
    sgold = c.fixture("sanitizer/cases.golden.json")
    for sc in scases:
        with t.case(sc["id"]):
            box = Box(t, label=sc["id"])
            if sc["class"] == "sgr":
                p = box.file("m.md", "# x\n")
                tool = "glow"
            else:
                p = box.file("t.csv", "a,b\n")
                tool = "csvlook"
            box.install([tool])
            box.set(tool, stdout_hex=sc["inputHex"])
            r = box.preview(["render", str(p)])
            got = r.out
            want = sgold[sc["id"]]
            t.check(got == want or got == want + "\n" or got.rstrip("\n") == want.rstrip("\n"), f"sanitized output (class {sc['class']}) equals the golden", reqs="PV-059", expected=want, actual=got, result=r)
            res = try_json(box.preview(["render", str(p), "--format", "json"])) or {}
            txt = (res.get("output") or {}).get("text")
            if txt is not None:
                t.check(txt.rstrip("\n") == want.rstrip("\n"), "the text member of the result is sanitized in the same way", reqs="PV-059", expected=want, actual=txt)
            t.check(b"\x1b]" not in r.stdout and b"\x9b" not in r.stdout and b"\x1bP" not in r.stdout, "no OSC, DCS or C1 introducer reaches standard output", reqs="PV-059")
    with t.case("view and the sanitizer"):
        box = Box(t, label="view", fakes=["less"])
        p = box.file("m.md", "# x\n")
        box.install(["glow"])
        box.set("glow", stdout_hex="611b5d35323b633b51554a440762")
        r = box.preview(["view", str(p)], extra={"PAGER": None})
        piped = "".join(x.get("stdinText", "") for x in box.records("less"))
        t.check("\x1b]52" not in piped and "\x1b]52" not in r.out, "view writes through the sanitizer: no OSC 52 reaches the pager", reqs="PV-059", actual=piped[:80], result=r)


# ------------------------------------------------------------------------------------------------------ J-PV-08

def hostile_files(box: Box, port: int) -> dict[str, Path]:
    ws = box.ws
    out: dict[str, Path] = {}
    os.mkfifo(ws / "pipe.txt")
    out["fifo"] = ws / "pipe.txt"
    os.symlink("loop-b", ws / "loop-a")
    os.symlink("loop-a", ws / "loop-b")
    out["loop"] = ws / "loop-a"
    os.symlink("/etc/passwd", ws / "passwd-link.txt")
    out["etc-link"] = ws / "passwd-link.txt"
    with zipfile.ZipFile(ws / "fake.png", "w") as z:
        z.writestr("a.txt", "x")
    out["png-zip"] = ws / "fake.png"
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' width='10' height='10'>"
           f"<script>alert(1)</script><image xlink:href='file:///etc/passwd'/><image href='http://127.0.0.1:{port}/x.png'/>"
           f"<use href='http://127.0.0.1:{port}/u.svg#a'/></svg>")
    box.file("evil.svg", svg)
    out["svg"] = ws / "evil.svg"
    box.file("cells.csv", "a,b\n\x1b]52;c;QUJD\x07x,\x1b[2Jy\n\x1bPtmux;\x1b\x1b]52;c;QQ==\x07\x1b\\,z\n")
    out["csv"] = ws / "cells.csv"
    box.file("evil.sqlite", b"SQLite format 3\x00" + b"\x00" * 100 + b"CREATE VIEW v AS SELECT load_extension('/tmp/x'); CREATE TRIGGER t AFTER INSERT ON x BEGIN SELECT writefile('pwned_sqlite','x'); END;")
    out["sqlite"] = ws / "evil.sqlite"
    with zipfile.ZipFile(ws / "evil.zip", "w") as z:
        z.writestr("../pwned_zip_parent", "x")
        z.writestr("/tmp/pwned_zip_abs", "x")
        z.writestr("ok/inner.txt", "x" * 100)
    out["zip"] = ws / "evil.zip"
    box.file("bomb.7z", b"7z\xbc\xaf\x27\x1c\x00\x04" + b"\xff" * 64)
    out["bomb"] = ws / "bomb.7z"
    box.file("list.mp4", f"#EXTM3U\nhttp://127.0.0.1:{port}/seg.ts\nconcat:http://127.0.0.1:{port}/a|file:/etc/passwd\n")
    out["playlist"] = ws / "list.mp4"
    box.file("js.pdf", b"%PDF-1.7\n1 0 obj << /Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert\\(1\\)) >> /AA << /O << /S /Launch /F (cmd.exe) >> >> >> endobj\n%%EOF\n")
    out["pdf"] = ws / "js.pdf"
    box.file("nb.ipynb", json.dumps({"cells": [{"cell_type": "code", "source": ["open('pwned_nb', 'w').write('x')\n"], "outputs": []}], "nbformat": 4}))
    out["notebook"] = ws / "nb.ipynb"
    with zipfile.ZipFile(ws / "macro.xlsx", "w") as z:
        z.writestr("xl/vbaProject.bin", b"Sub Auto_Open()\nShell \"touch pwned_xlsx\"\nEnd Sub")
        z.writestr("[Content_Types].xml", "<Types/>")
    out["xlsx"] = ws / "macro.xlsx"
    box.file("$(touch pwned_name).md", "# name\n")
    out["name-subst"] = ws / "$(touch pwned_name).md"
    box.file("-rf.md", "# dash\n")
    out["name-dash"] = ws / "-rf.md"
    box.file("a;b.md", "# semi\n")
    out["name-semi"] = ws / "a;b.md"
    box.file("n\nl.md", "# newline\n")
    out["name-nl"] = ws / "n\nl.md"
    box.file("x" * 200 + ".md", "# long\n")
    out["name-long"] = ws / ("x" * 200 + ".md")
    return out


@journey("J-PV-08", "offline", ["PV-031", "PV-039", "PV-042", "PV-044", "PV-047", "PV-048", "PV-050", "PV-058", "PV-059", "PV-060", "PV-079", "PV-231"])
def j08(t: T) -> None:
    c = pv(t)
    lis = Listener()
    try:
        all_tools = sorted(c.interfaces["toolFeatures"])
        for mode_name, tools in (("with tools", all_tools), ("without tools", [])):
            box = Box(t, label="hostile-" + mode_name.split()[1], fakes=tools)
            files = hostile_files(box, lis.port)
            for tl in tools:
                box.set(tl, png=tl in PNG_OUT, stdout="listing\x1b]52;c;QUJD\x07\n")
            planted = {str(p.relative_to(box.root)) for p in box.root.rglob("*") if p.name.startswith("pwned")}
            before_ws = {k: v for k, v in tree_files(box.ws, content=True).items()}
            for name, p in files.items():
                with t.case(f"{mode_name}: {name}"):
                    t0 = time.monotonic()
                    r = box.preview(["render", str(p), "--format", "json"], timeout=40)
                    res = try_json(r)
                    refused = name in ("fifo", "loop")
                    t.eq(r.exit, 4 if refused else 0, "exit 4 for a refused path, otherwise 0", reqs=["PV-058", "PV-031"], result=r)
                    t.check(time.monotonic() - t0 < 35, "the render ends within the time bounds", reqs="PV-058")
                    if res is not None:
                        t.eq(c.validate("preview-result", res), [], "the result validates against the schema", reqs="PV-035", result=r)
                        if refused:
                            t.eq(res.get("status"), "refused", "a FIFO and a symbolic link loop are refused", reqs="PV-058")
                        else:
                            t.check(res.get("status") in ("rendered", "fallback", "card"), "status is rendered, fallback or card", reqs="PV-034", actual=res.get("status"))
                    else:
                        t.check(refused, "a JSON result exists (a refusal may print an error)", reqs="PV-035", result=r)
                    if name == "png-zip":
                        t.eq((res or {}).get("format"), "binary", "a PNG that is a ZIP is binary", reqs="PV-031")
                        t.check("magic_mismatch" in [f["id"] for f in (res or {}).get("findings", [])], "with magic_mismatch", reqs="PV-031")
                        t.eq((res or {}).get("status"), "card", "shown as a card", reqs="PV-039")
                    plain = box.preview(["render", str(p)], timeout=40)
                    t.check(b"\x1b]" not in plain.stdout and b"\x1bP" not in plain.stdout and b"\x1b[2J" not in plain.stdout and b"\x9b" not in plain.stdout,
                            "terminal escapes of cells, names and tools never reach standard output", reqs="PV-059", actual=plain.stdout[:100])
                    if name == "etc-link" and not tools:
                        t.check("root:" in plain.out, "the link to /etc/passwd is followed as a read and rendered as the text of its target", reqs="PV-058", actual=plain.out[:80])
                    if name == "name-subst":
                        t.check(not (box.ws / "pwned_name").exists() and not Path("pwned_name").exists(), "a file name with $(...) is never run", reqs="PV-050")
            t.eq(lis.hits, 0, f"the loopback listener recorded no connection ({mode_name})", reqs=["PV-042", "PV-047"])
            found = {str(p.relative_to(box.root)) for p in box.root.rglob("*") if p.name.startswith("pwned") or p.name.startswith("pwned_")} - planted
            t.eq(sorted(found), [], f"no file named by an entry, a script, a cell or a name appears ({mode_name})", reqs=["PV-044", "PV-060"])
            for stray in ("/tmp/pwned_zip_abs", "/pwned_zip_parent", str(box.root.parent / "pwned_zip_parent")):
                t.check(not os.path.exists(stray), f"archive entry {stray} was not extracted", reqs="PV-044")
            after_ws = tree_files(box.ws, content=True)
            t.eq(after_ws, before_ws, f"the hostile files and their directory are byte-identical after the renders ({mode_name})", reqs="PV-055")
            if tools:
                for rec in box.records("ffmpeg") + box.records("ffprobe"):
                    t.check("-protocol_whitelist" in rec["argv"] and rec["argv"][rec["argv"].index("-protocol_whitelist") + 1] == "file", "ffmpeg and ffprobe run with -protocol_whitelist file", reqs="PV-047", actual=rec["argv"])
                for rec in box.records("resvg"):
                    t.check("--resources-dir" in rec["argv"], "resvg runs with --resources-dir (an empty directory)", reqs="PV-042", actual=rec["argv"])
                for rec in box.records("7z"):
                    t.check(rec["argv"][:3] == ["l", "-ba", rec["argv"][2]] and not any(a in ("x", "e", "t") for a in rec["argv"][:1]), "archives are only listed", reqs="PV-044", actual=rec["argv"])
                for rec in box.records("gs"):
                    t.check("-dSAFER" in rec["argv"], "ghostscript runs with -dSAFER", reqs="PV-048")
                for rec in box.records("sqlite3"):
                    t.check(all(a in rec["argv"] for a in ("-readonly", "-safe")), "sqlite3 opens the database read-only and safe", reqs="PV-043", actual=rec["argv"])
                for rec in box.records():
                    t.check("-rf.md" not in rec["argv"], "a name starting with - is never passed as an option", reqs="PV-050", actual=rec["argv"])
                    for a in rec["argv"]:
                        if a.endswith("-rf.md"):
                            t.check(a.startswith("/"), "the file argument is an absolute path", reqs="PV-050", actual=a)
    finally:
        lis.close()
