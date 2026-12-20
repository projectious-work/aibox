"""J-PV-14 (LaTeX configuration), J-PV-15 (build with fake engines), J-PV-16 (watch), J-PV-17 (TeX absent, check and clean)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import threading
import time
from pathlib import Path

from .lib import (Box, PvTools, T, canary_leaks, exe_of, journey, jeq, kill_all, pids_alive, pv, run, sha256_file, tex_project, tree_changes, tree_files,
                  wait_until, write)

LATEX_FAKES = {"lualatex": ["latexmk", "lualatex"], "pdflatex": ["latexmk", "pdflatex"], "xelatex": ["latexmk", "xelatex"], "tectonic": ["tectonic"]}
INHERITED = {"TEXINPUTS": "/inh/tex:", "BIBINPUTS": "/inh/bib:", "BSTINPUTS": "/inh/bst:", "TEXMFHOME": "/inh/texmf", "SOURCE_DATE_EPOCH": "1700000000", "TEXFOO": "1", "BIBFOO": "2", "BSTFOO": "3"}
SCRUB = {"http_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "AIBOX_TOKEN": "x", "GH_TOKEN": "x", "GITHUB_TOKEN": "x", "ANTHROPIC_API_KEY": "x", "OPENAI_API_KEY": "x", "AWS_SECRET_ACCESS_KEY": "x"}
SHELL_ESCAPE = ("shell-escape", "shell-restricted")


def tex_box(t: T, label: str, cfg: dict, installed: list[str] | None = None, *, sources: bool = True) -> Box:
    engine = cfg.get("engine", "lualatex") if isinstance(cfg, dict) else "lualatex"
    box = Box(t, label=label, fakes=installed if installed is not None else LATEX_FAKES.get(engine, []), seccomp=None)
    tex_project(box, cfg, sources=sources)
    return box


def tbuild(box: Box, args: list[str] | None = None, *, cmd: str = "build", extra=None, timeout: float = 120, fmt: bool = True):
    a = [cmd, *(args or []), "--project", str(box.ws)] + (["--format", "json"] if fmt else [])
    return box.tex(a, extra=extra, timeout=timeout)


def jres(r):
    try:
        return r.json()
    except ValueError:
        return None


def has_escape(engine: str, opts: list[str]) -> bool:
    norm = [re.sub(r"^--?", "-", o) for o in opts]
    for i, o in enumerate(norm):
        name = re.split(r"[= ]", o, 1)[0]
        if engine != "tectonic" and name in ("-shell-escape", "-shell-restricted"):
            return True
        if engine == "tectonic" and ((name == "-Z" and o.split(" ", 1)[-1].startswith(SHELL_ESCAPE)) or (o == "-Z" and i + 1 < len(norm) and norm[i + 1].startswith("shell-escape"))):
            return True
    return False


def cache_snapshot(box: Box, cache_dir: str = ".latex-cache") -> dict:
    root = box.ws / cache_dir
    return tree_files(root) if root.exists() else {}


def doc_project(d: dict) -> dict:
    return {k: d.get(k) for k in ("name", "source", "outputDir", "pdf", "status", "lastGoodPdf", "published")}


# ------------------------------------------------------------------------------------------------------ J-PV-14

@journey("J-PV-14", "offline", ["PV-120", "PV-121", "PV-122", "PV-129", "PV-133", "PV-235"])
def j14(t: T) -> None:
    c = pv(t)
    norm = c.fixture("latex/normalized.golden.json")
    manifests = c.fixture("latex/manifests.golden.json")
    for name in sorted(norm):
        with t.case("valid " + name):
            cfg = c.fixture("latex/valid/" + name)
            box = tex_box(t, "v-" + name[:8], cfg)
            before = tree_files(box.ws)
            r = tbuild(box, cmd="list")
            doc = jres(r)
            want = norm[name]
            t.check(r.exit == 0 and doc is not None, "list exits 0 and prints one JSON object", reqs=["PV-120", "PV-133"], result=r)
            if doc is None:
                continue
            t.eq(c.validate("tex-result", doc), [], "the result validates against tex-result.schema.json", reqs="PV-126", result=r)
            t.eq(doc.get("engine"), want["engine"], "engine equals the normalized golden", reqs="PV-120", result=r)
            t.eq([(d["name"], d["source"], d["outputDir"]) for d in doc["documents"]], [(d["name"], d["source"], d["output_dir"]) for d in want["documents"]],
                 "documents, sources and output directories equal the normalized golden (definition order)", reqs=["PV-120", "PV-122", "PV-133"], result=r)
            esc = has_escape(want["engine"], want["options"])
            t.eq("shell_escape_enabled" in [f["id"] for f in doc.get("findings", [])], esc, "shell_escape_enabled is reported exactly where the options enable escape", reqs="PV-129", result=r)
            r2 = tbuild(box, cmd="list")
            t.eq(r2.stdout, r.stdout, "list is deterministic", reqs="PV-133")
            after = tree_files(box.ws)
            ch = [k for k in tree_changes(before, after) if not (k.startswith(want["cache_dir"]) or want["cache_dir"].startswith(k.rstrip("/") + "/"))]     # the parents of a nested cache_dir are created with it
            t.eq(ch, [], "list writes only below the cache directory (no AGENTS.md and no file of the project root)", reqs=["PV-133", "PV-127"], actual=ch)
            t.check(not (box.ws / "AGENTS.md").exists(), "no AGENTS.md is written", reqs="PV-133")
            if name in manifests:
                p = box.ws / want["cache_dir"] / "preview" / "documents.json"
                t.check(p.is_file(), "list writes the preview manifest", reqs="PV-180", actual=str(p))
                if p.is_file():
                    t.eq(json.loads(p.read_text()), manifests[name], "the manifest equals manifests.golden.json", reqs="PV-180")
                    t.eq(c.validate("preview-site", json.loads(p.read_text())), [], "and validates against preview-site.schema.json", reqs="PV-180")
    gold = c.fixture("latex/invalid-cases.golden.json")
    cases = c.fixture("latex/invalid-cases.json")["cases"]
    for case in cases:
        with t.case(case["id"]):
            cfg = case["config"]
            box = tex_box(t, case["id"][:10], cfg, installed=["latexmk", "lualatex", "pdflatex", "xelatex", "tectonic"], sources=False)
            before = tree_files(box.ws)
            r = tbuild(box, cmd="list")
            doc = jres(r)
            want = gold[case["id"]]
            if not want["ok"]:
                t.eq(r.exit, 4, "an invalid configuration gives exit 4", reqs="PV-120", result=r)
                t.check(doc is not None and doc.get("error") == "latex_config_invalid", "the error is latex_config_invalid", reqs="PV-120", result=r)
                t.eq(sorted(f["id"] for f in (doc or {}).get("findings", [])), sorted(want["errors"]), "the sorted rule identifiers equal the golden", reqs=["PV-120", "PV-121", "PV-122", "PV-129"], result=r)
                t.eq(tree_files(box.ws), before, "nothing is written before the validation fails", reqs="PV-120")
            else:
                t.eq(r.exit, 0, "a valid configuration lists with exit 0", reqs="PV-120", result=r)
                t.eq([f["id"] for f in (doc or {}).get("findings", []) if f["id"] != "shell_escape_enabled"], [], "no rule finding for a valid configuration", reqs="PV-129", result=r)
                if cfg.get("options") is not None:
                    t.eq("shell_escape_enabled" in [f["id"] for f in (doc or {}).get("findings", [])], has_escape(cfg.get("engine", "lualatex"), cfg["options"]),
                         "shell_escape_enabled follows the options", reqs="PV-129", result=r)
    # the fixtures of fixtures/latex/invalid (reference result: one rule each)
    for name, rule in (("doc-md.json", "document_source_not_tex"), ("doc-no-name.json", "document_name_invalid"), ("engine-context.json", "engine_unsupported"),
                       ("option-empty.json", "option_invalid"), ("preview-port.json", "unknown_member")):
        with t.case("invalid file " + name):
            box = tex_box(t, "inv", c.fixture("latex/invalid/" + name), installed=["latexmk", "lualatex"], sources=False)
            r = tbuild(box, cmd="list")
            t.eq(r.exit, 4, "exit 4", reqs="PV-120", result=r)
            t.eq(sorted(f["id"] for f in (jres(r) or {}).get("findings", [])), [rule], "exactly the expected rule", reqs=["PV-120", "PV-121"], result=r)
    with t.case("definition with comments; walking up from a subdirectory; project not found"):
        box = tex_box(t, "walk", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        sub = box.ws / "a" / "b"
        sub.mkdir(parents=True)
        r = box.tex(["list", "--format", "json"], cwd=sub)
        t.eq(r.exit, 0, "the definition is found by walking up from the current directory", reqs="PV-120", result=r)
        empty = Box(t, label="noproj", seccomp=None)
        r = empty.tex(["list", "--format", "json"])
        t.eq((r.exit, (jres(r) or {}).get("error")), (4, "project_not_found"), "no project: exit 4, project_not_found", reqs="PV-126", result=r)
    with t.case("shell-escape options in plans"):
        for name in ("lualatex-shell-escape.json", "lualatex-double-hyphen-escape.json"):
            box = tex_box(t, "esc", c.fixture("latex/valid/" + name))
            r = tbuild(box)
            argvs = [x["argv"] for x in box.records(fn=".builds.jsonl")]
            t.check(argvs and all("-no-shell-escape" not in a for a in argvs), "aibox adds nothing where the options enable shell escape", reqs="PV-129", actual=argvs)
            t.check("shell_escape_enabled" in [f["id"] for f in (jres(r) or {}).get("findings", [])], "and reports shell_escape_enabled", reqs="PV-129", result=r)


# ------------------------------------------------------------------------------------------------------ J-PV-15

def expected_plan(plan: dict, proj: str) -> dict:
    # one pass: the project path itself ends in /ws, so a second replacement would expand it again
    g = json.loads(re.sub(r'(?<![\w.-])/ws(?=[/"])', lambda m: proj, json.dumps(plan)))
    return g


@journey("J-PV-15", "offline", ["PV-122", "PV-123", "PV-124", "PV-125", "PV-126", "PV-127", "PV-129", "PV-134", "PV-135", "PV-180", "PV-234", "PV-236"])
def j15(t: T) -> None:
    c = pv(t)
    plans = c.fixture("latex/plans.golden.json")
    for fname, docs in sorted(plans.items()):
        with t.case("plan " + fname):
            cfg = c.fixture("latex/valid/" + fname)
            box = tex_box(t, "pl", cfg)
            box.extra.update({**INHERITED, **SCRUB})
            r = tbuild(box)
            proj = str(box.ws.resolve())
            recs = box.records(fn=".builds.jsonl")
            by_stem = {os.path.basename(d["argv"][-1])[:-4]: d for d in docs.values()}      # the engine is started with the source, whose stem need not be the name
            t.eq(sorted(x["stem"] for x in recs), sorted(by_stem), "one engine run per document", reqs="PV-122", result=r)
            for rec in recs:
                want = by_stem[rec["stem"]]
                w = expected_plan(want, proj)
                t.eq(rec["argv"], w["argv"][1:], "the argument vector equals plans.golden.json", reqs=["PV-123", "PV-129"], result=r)
                t.eq(os.path.realpath(rec["cwd"]), proj, "the working directory is the workspace root", reqs="PV-123")
                env = dict(w["env"])
                env["HOME"], env["PATH"] = box.env()["HOME"], box.env()["PATH"]
                t.eq(rec["env"], {**env, **INHERITED}, "the environment is exactly the plan's plus the inherited TEX, BIB and BST variables and SOURCE_DATE_EPOCH (proxies, AIBOX_, GH_ ... are gone)", reqs=["PV-123", "PV-129"], result=r)
                pdf = box.ws / w["publishedPdf"]
                t.check(pdf.is_file() and pdf.read_bytes().startswith(b"%PDF-"), "the PDF is published at <output_dir>/<name>.pdf", reqs="PV-124", actual=str(pdf))
                for key, mode in (("buildLog", 0o600), ("texLog", 0o600), ("state", 0o600)):
                    p = box.ws / w[key]
                    t.check(p.is_file() and stat.S_IMODE(p.stat().st_mode) == mode, f"{key} exists with mode {oct(mode)}", reqs="PV-127", actual=str(p))
                if cfg.get("engine") == "tectonic":
                    t.check("--only-cached" in rec["argv"], "a tectonic plan holds --only-cached", reqs="PV-123")
                elif not has_escape(cfg.get("engine", "lualatex"), cfg.get("options", [])):
                    t.check("-no-shell-escape" in rec["argv"], "a latexmk plan holds -no-shell-escape", reqs="PV-129")
            if fname in c.fixture("latex/manifests.golden.json"):
                mp = box.ws / cfg.get("cache_dir", ".latex-cache") / "preview" / "documents.json"
                t.check(mp.is_file() and json.loads(mp.read_text()) == c.fixture("latex/manifests.golden.json")[fname], "the manifest equals manifests.golden.json after the publish", reqs="PV-180", actual=str(mp))
    # the build cases
    bc = c.fixture("latex/build-cases.json")["cases"]
    bg = c.fixture("latex/build-cases.golden.json")
    for case in bc:
        with t.case(case["id"]):
            run_build_case(t, c, case, bg[case["id"]])
    retention(t, c)
    logs_and_state(t, c)
    with t.case("aliases"):
        box = tex_box(t, "alias", {"engine": "pdflatex", "documents": [{"name": "overview", "source": "overview.tex"}, {"name": "appendix", "source": "appendix.tex"}]})
        r = box.run("aibox_tex", ["appendix"], argv0="aibox-latex-build", cwd=box.ws, timeout=90)
        t.check(r.exit == 0 and (box.ws / ".latex-cache/appendix/appendix.pdf").is_file() and not (box.ws / ".latex-cache/overview/overview.pdf").exists(),
                "aibox-latex-build NAME is aibox-tex build NAME", reqs="PV-135", result=r)
        r = box.run("aibox_tex", [], argv0="aibox-latex-build", cwd=box.ws, timeout=90)
        t.check(r.exit == 0 and (box.ws / ".latex-cache/overview/overview.pdf").is_file(), "aibox-latex-build without names builds every document", reqs="PV-135", result=r)
        r = box.run("aibox_tex", ["--version"], timeout=20)
        t.check(r.exit == 0 and re.search(r"\b1\.0\.0\b", r.out + r.err) is not None, "aibox-tex --version prints the Feature version", reqs="PV-135", result=r)


def run_build_case(t: T, c, case: dict, want: dict) -> None:
    cfg = case["config"]
    engine = cfg.get("engine", "lualatex")
    allf = LATEX_FAKES.get(engine, [])
    box = Box(t, label=case["id"], fakes=sorted(set(allf) | set(case["installed"])), seccomp=None)
    tex_project(box, cfg, sources=False)
    for s in case["sources"]:
        write(box.ws / s, "\\documentclass{article}\\begin{document}x\\end{document}\n")
    for name in case.get("lastGood", []):
        r0 = tbuild(box, [name])           # a previous successful build gives the document a last good PDF
        t.check(r0.exit == 0, f"(setup) the earlier build of {name} succeeds", reqs="PV-124", result=r0)
    box.records()  # no-op: the log keeps the setup builds, the case compares from here
    n0 = len(box.records(fn=".builds.jsonl"))
    have = set(case["installed"])
    for n in list(LATEX_FAKES.get(engine, [])) + ["latexmk"]:
        if n not in have:
            box.remove(n)
    box.behavior.setdefault("latexmk", {})
    outcomes = {k: v for k, v in case.get("outcomes", {}).items()}
    docs = {k: ("fail" if v == "fail" else "timeout" if v == "timeout" else "ok") for k, v in outcomes.items()}
    tool = "tectonic" if engine == "tectonic" else "latexmk"
    box.set(tool, docs=docs)
    args = list(case["names"]) + (["--timeout", "10"] if "timeout" in outcomes.values() else [])
    r = tbuild(box, args, timeout=90)
    doc = jres(r)
    if not t.check(doc is not None, "build --format json prints one JSON object", reqs="PV-126", result=r):
        return
    t.eq(c.validate("tex-result", doc), [], "the result validates against tex-result.schema.json", reqs="PV-126", result=r)
    t.eq(r.exit, want["exit"], "the exit code follows latex.build.exit", reqs="PV-126", result=r)
    for k in ("schemaVersion", "command", "status", "engine", "error"):
        t.eq(doc.get(k), want[k], f"{k} equals the golden", reqs="PV-126", result=r)
    t.eq([doc_project(d) for d in doc["documents"]], want["documents"], "per-document status, paths, lastGoodPdf and published equal the golden", reqs=["PV-122", "PV-124", "PV-126"], result=r)
    t.eq(sorted(doc["findings"], key=lambda f: f["id"]), sorted(want["findings"], key=lambda f: f["id"]), "findings equal the golden", reqs=["PV-126", "PV-130", "PV-129"], result=r)
    t.eq(doc["missingTools"], want["missingTools"], "missingTools name the catalog Feature ids", reqs=["PV-130", "PV-126"], result=r)
    runs = box.records(fn=".builds.jsonl")[n0:]
    if want["status"] == "toolchain_missing":
        t.eq(runs, [], "no process was started", reqs="PV-130")
        t.check(not list(box.ws.glob(".latex-cache/*/.stage")), "no stage directory was created", reqs="PV-130")
    order = [x["stem"] for x in runs]
    t.eq(order, [d["name"] for d in want["documents"] if d["status"] in ("built", "failed", "timeout")], "documents are built sequentially in definition order and a failure does not stop the next", reqs="PV-122", actual=order)
    pids = [x["pid"] for x in runs] + [x["child"] for x in box.records(fn=".children.jsonl")]
    t.check(wait_until(lambda: not pids_alive(pids), 3), "no engine process or child remains", reqs="PV-125", actual=pids_alive(pids))
    kill_all(pids_alive(pids))


def retention(t: T, c) -> None:
    cfg = {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]}
    for label, mode in (("failing", "fail"), ("damaged PDF", "damaged"), ("timeout", "timeout")):
        with t.case("retention: " + label):
            box = tex_box(t, "ret", cfg)
            r0 = tbuild(box)
            pdf, man = box.ws / ".latex-cache/a/a.pdf", box.ws / ".latex-cache/preview/documents.json"
            state = box.ws / ".latex-cache/state/a.json"
            if not t.check(r0.exit == 0 and pdf.is_file(), "(setup) the first build publishes a PDF", reqs="PV-124", result=r0):
                continue
            keep = (pdf.read_bytes(), man.read_bytes(), json.loads(state.read_text()).get("lastGood"))
            box.set("latexmk", docs={"a": mode})
            r = tbuild(box, ["--timeout", "10"] if mode == "timeout" else [], timeout=60)
            want_status = {"fail": "failed", "damaged": "failed", "timeout": "timeout"}[mode]
            doc = jres(r) or {}
            t.eq([d["status"] for d in doc.get("documents", [])], [want_status], f"status {want_status}", reqs="PV-124", result=r)
            t.eq(r.exit, 1, "exit 1", reqs="PV-126", result=r)
            t.eq(pdf.read_bytes(), keep[0], "the published PDF is byte-identical", reqs="PV-124")
            t.eq(man.read_bytes(), keep[1], "the manifest is byte-identical", reqs="PV-124")
            t.eq(json.loads(state.read_text()).get("lastGood"), keep[2], "the state's lastGood is unchanged", reqs="PV-124")
            t.check(not (box.ws / ".latex-cache/a/.a.pdf.tmp").exists(), "no temporary publish file remains", reqs="PV-124")
    with t.case("missing source and unknown name"):
        box = tex_box(t, "ms", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}, {"name": "b", "source": "b.tex"}]})
        (box.ws / "a.tex").unlink()
        r = tbuild(box)
        t.eq((r.exit, [d["status"] for d in (jres(r) or {}).get("documents", [])]), (1, ["missing_source", "built"]), "a missing source is exit 1 with the status missing_source and the next document builds", reqs="PV-126", result=r)
        t.eq((jres(r) or {}).get("error"), None, "and no error id", reqs="PV-126")
        r = tbuild(box, ["nope"])
        t.eq((r.exit, (jres(r) or {}).get("error")), (4, "unknown_document"), "an unknown name is exit 4", reqs="PV-126", result=r)


def logs_and_state(t: T, c) -> None:
    with t.case("logs, state and modes"):
        box = tex_box(t, "log", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        box.set("latexmk", docs={"a": "fail"}, spam=80000)
        r = tbuild(box, timeout=120)
        root = box.ws / ".latex-cache"
        bl = root / "logs/a.build.log"
        if t.check(bl.is_file(), "the build log exists", reqs="PV-127", result=r):
            data = bl.read_bytes()
            t.check(len(data) <= 4194304 + 64, "the build log is capped at 4194304 bytes (plus the marker line)", reqs="PV-127", actual=len(data))
            marker = b"[... truncated ...]"
            t.check(marker in data, "the truncation marker line is present", reqs="PV-127")
            if marker in data:
                head, tail = data.split(marker, 1)
                t.check(abs(len(head) - 1048576) <= 2 and abs(len(tail) - 3145728) <= 2, "the first 1048576 bytes, the marker, then the last 3145728 bytes", reqs="PV-127", actual=(len(head), len(tail)))
                t.check(data.startswith(b"line 0000000 ") and data.rstrip().endswith(b"fake latexmk build of a: fail"), "head and tail are those of the engine output", reqs="PV-127")
            t.eq(stat.S_IMODE(bl.stat().st_mode), 0o600, "the build log has mode 0600", reqs="PV-127")
        st = root / "state/a.json"
        if t.check(st.is_file(), "the state file exists after the attempt", reqs="PV-127"):
            t.eq(c.validate("tex-state", json.loads(st.read_text())), [], "the state validates against tex-state.schema.json", reqs="PV-127")
            t.eq(json.loads(st.read_text()).get("status"), "failed", "status failed", reqs="PV-127")
        for d, mode in ((root, 0o755), (root / "preview", 0o755), (root / "logs", 0o700), (root / "state", 0o700)):
            if d.exists():
                t.eq(stat.S_IMODE(d.stat().st_mode), mode, f"{d.name} has mode {oct(mode)}", reqs="PV-127")
        box.set("latexmk", docs={"a": "ok"}, spam=0)
        r = tbuild(box)
        data2 = bl.read_bytes()
        t.check(b"line 0000000" not in data2 and b"fake latexmk build of a: ok" in data2, "the build log is overwritten by the next attempt", reqs="PV-127")
        for d, mode in ((root / "a", 0o755), (root / "a/a.pdf", 0o644), (root / "preview/documents.json", 0o644), (root / "logs/a.tex.log", 0o600), (root / "state/a.json", 0o600)):
            if d.exists():
                t.eq(stat.S_IMODE(d.stat().st_mode), mode, f"{d.relative_to(root)} has mode {oct(mode)}", reqs="PV-127")
            else:
                t.check(False, f"{d.relative_to(root)} exists", reqs="PV-127")
        # logs command
        r = box.tex(["logs", "a", "--tail", "2", "--project", str(box.ws)])
        t.check(r.exit == 0 and len(r.out.strip().splitlines()) <= 2 and "fake latexmk build" in r.out, "logs NAME --tail N prints the last N lines", reqs="PV-134", result=r)
        bl.write_bytes(b"ok\n\x1b]52;c;QUJD\x07evil\x1b[2J\n" + (box.canary or "").encode() + b"\n")
        r = box.tex(["logs", "a", "--project", str(box.ws)])
        t.check(b"\x1b" not in r.stdout, "logs prints through the sanitizer class data", reqs="PV-134", result=r)
        r = box.tex(["logs", "nope", "--project", str(box.ws)])
        t.eq(r.exit, 4, "an unknown document: exit 4", reqs="PV-134", result=r)
        box2 = tex_box(t, "nolog", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        r = box2.tex(["logs", "a", "--project", str(box2.ws)])
        t.check(r.exit == 0 and r.stdout == b"", "no log yet: exit 0 and no output", reqs="PV-134", result=r)
    with t.case("timeout flag bounds"):
        box = tex_box(t, "tb", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        for bad in ("9", "3601", "x"):
            r = tbuild(box, ["--timeout", bad])
            t.eq(r.exit, 2, f"--timeout {bad} is a usage error", reqs="PV-125", result=r)


# ------------------------------------------------------------------------------------------------------ J-PV-17

@journey("J-PV-17", "offline", ["PV-126", "PV-130", "PV-131", "PV-132", "PV-238"])
def j17(t: T) -> None:
    c = pv(t)
    cfg = {"engine": "lualatex", "documents": [{"name": "a", "source": "a.tex"}, {"name": "b", "source": "b.tex"}]}
    variants = [("no latexmk", ["lualatex"], {"latexmk": "latex/recommended"}), ("no engine", ["latexmk"], {"lualatex": "latex/fonts"}),
                ("only tectonic", ["tectonic"], {"latexmk": "latex/recommended", "lualatex": "latex/fonts"}), ("nothing", [], {"latexmk": "latex/recommended", "lualatex": "latex/fonts"})]
    for label, installed, missing in variants:
        for cmd in ("build", "watch"):
            with t.case(f"{label}: {cmd}"):
                box = tex_box(t, "abs", cfg, installed=["latexmk", "lualatex"])
                r0 = tbuild(box)
                t.check(r0.exit == 0, "(setup) an earlier build publishes PDFs", reqs="PV-130", result=r0)
                for n in ("latexmk", "lualatex"):
                    box.remove(n)
                box.install(installed)
                snap = cache_snapshot(box)
                n0 = len(box.records(fn=".builds.jsonl"))
                r = tbuild(box, ["a"] if cmd == "watch" else [], cmd=cmd, timeout=40)
                doc = jres(r)
                t.eq(r.exit, 3, "exit 3 (bounded fallback)", reqs="PV-130", result=r)
                if doc:
                    t.check("toolchain_missing" in [f["id"] for f in doc.get("findings", [])] or doc.get("status") == "toolchain_missing", "toolchain_missing is reported", reqs="PV-130", result=r)
                    t.eq({m["tool"]: m["feature"] for m in doc.get("missingTools", [])}, missing, "missingTools carry the catalog Feature ids", reqs="PV-130", result=r)
                    t.eq(sorted({d["status"] for d in doc.get("documents", [])}), ["not_attempted"], "every selected document is not_attempted", reqs="PV-130")
                else:
                    t.check(False, "a JSON result is printed", reqs="PV-130", result=r)
                t.eq(len(box.records(fn=".builds.jsonl")), n0, "no process was started", reqs="PV-130")
                t.check(not list(box.ws.glob(".latex-cache/*/.stage")), "no stage directory was created", reqs="PV-130")
                after = cache_snapshot(box)
                changed = [k for k in tree_changes(snap, after) if not k.startswith("state/")]
                t.eq(changed, [], "every earlier PDF, log and the manifest are byte-identical", reqs="PV-130", actual=changed[:5])
    with t.case("tectonic project without tectonic"):
        box = tex_box(t, "tect", {"engine": "tectonic", "documents": [{"name": "n", "source": "n.tex"}]}, installed=["latexmk"])
        r = tbuild(box)
        doc = jres(r) or {}
        t.eq((r.exit, doc.get("missingTools")), (3, [{"tool": "tectonic", "feature": None}]), "tectonic is user supplied: no Feature id", reqs="PV-130", result=r)
    # check
    with t.case("check"):
        box = tex_box(t, "chk", {"engine": "pdflatex", "options": ["-shell-escape"], "documents": [{"name": "a", "source": "a.tex"}, {"name": "gone", "source": "gone.tex"}]}, installed=["latexmk"])
        (box.ws / "gone.tex").unlink(missing_ok=True)
        before = tree_files(box.ws)
        r = tbuild(box, cmd="check")
        doc = jres(r)
        t.check(r.exit == 0 and doc is not None, "check exits 0 and prints JSON", reqs="PV-132", result=r)
        if doc:
            ids = [f["id"] for f in doc["findings"]]
            for want in ("toolchain_missing", "optional_tool_missing", "shell_escape_enabled"):
                t.check(want in ids, f"check reports {want}", reqs="PV-132", actual=ids)
            t.check("pdflatex" in [m["tool"] for m in doc["missingTools"]], "check lists the missing engine with its Feature", reqs="PV-132", actual=doc["missingTools"])
            t.check(any("gone" in json.dumps(x) for x in doc["documents"]) and any(d["name"] == "gone" and d["status"] in ("missing_source", "never_built") for d in doc["documents"]),
                    "check lists the document whose source is missing", reqs="PV-132", actual=doc["documents"])
            t.eq(c.validate("tex-result", doc), [], "validates against the schema", reqs="PV-132")
        t.eq(tree_files(box.ws), before, "check writes nothing", reqs="PV-132")
        t.eq(box.records(fn=".builds.jsonl"), [], "check starts no engine", reqs="PV-132")
        bad = tex_box(t, "chkbad", {"engine": "nope", "documents": []}, installed=[])
        r = tbuild(bad, cmd="check")
        t.eq(r.exit, 4, "an invalid configuration gives exit 4", reqs="PV-132", result=r)
    # clean
    with t.case("clean"):
        box = tex_box(t, "cln", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}, {"name": "b", "source": "b.tex"}]})
        tbuild(box)
        root = box.ws / ".latex-cache"
        for n in ("a", "b"):
            write(root / n / ".stage" / "junk.aux", "x")
        keep = {k: v for k, v in tree_files(root).items() if ".stage" not in k}
        r = tbuild(box, ["a"], cmd="clean")
        t.eq(r.exit, 0, "clean NAME exits 0", reqs="PV-131", result=r)
        t.check(not (root / "a/.stage").exists() and (root / "b/.stage").exists(), "clean removes the stage of the selected document only", reqs="PV-131")
        t.check((root / "a/a.pdf").is_file() and (root / "logs/a.build.log").is_file() and (root / "state/a.json").is_file(), "and keeps the PDF, logs and state", reqs="PV-131")
        r = tbuild(box, ["--all"], cmd="clean")
        t.check(not (root / "b/.stage").exists() and (box.ws / "a.tex").is_file() and (box.ws / "b.tex").is_file(), "clean --all removes every stage and deletes no source", reqs="PV-131", result=r)
        r = tbuild(box, ["b", "--deep"], cmd="clean")
        t.check(not (root / "b/b.pdf").exists() and not (root / "logs/b.build.log").exists() and not (root / "state/b.json").exists() and not (root / "texmf-var").exists() and not (root / "texmf-config").exists(),
                "clean --deep removes the PDF, logs, state and texmf directories", reqs="PV-131", result=r)
        man = json.loads((root / "preview/documents.json").read_text()) if (root / "preview/documents.json").exists() else {}
        # PV-R18: the manifest lists the documents of the definition (manifests.golden.json lists never-built documents); a deep clean rewrites it
        # and does not drop the document
        t.check(man.get("schemaVersion") == "aibox.preview-site/v1" and [d["name"] for d in man.get("documents", [])] == ["a", "b"] and (box.ws / "b.tex").is_file(),
                "and rewrites the manifest (it still lists the documents of the definition); no source is deleted", reqs=["PV-131", "PV-180"], actual=man)
        r = tbuild(box, cmd="clean")
        t.eq(r.exit, 2, "clean without a selection is a usage error", reqs="PV-131", result=r)
    with t.case("clean through a symbolic link"):
        box = tex_box(t, "cln-link", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        victim = box.root / "victim"
        write(victim / ".stage" / "precious.txt", box.canary or "x")
        write(victim / "a.pdf", "x")
        root = box.ws / ".latex-cache"
        root.mkdir(parents=True)
        os.symlink(victim, root / "a")
        before = tree_files(victim)
        r = tbuild(box, ["a"], cmd="clean")
        t.eq((r.exit, (jres(r) or {}).get("error")), (4, "clean_outside_cache"), "exit 4 and clean_outside_cache", reqs="PV-131", result=r)
        r2 = tbuild(box, ["a", "--deep"], cmd="clean")
        t.eq(tree_files(victim), before, "nothing is deleted through the link (plain and --deep)", reqs="PV-131", result=r2)
        t.check((box.ws / "a.tex").is_file(), "no source file is deleted", reqs="PV-131")
    with t.case("clean with an output_dir that is a link to /tmp"):
        box = tex_box(t, "cln-tmp", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        target = box.root / "tmp-like"
        write(target / "x.txt", "x")
        (box.ws / ".latex-cache").mkdir()
        os.symlink(target, box.ws / ".latex-cache" / "a")
        r = tbuild(box, ["--all"], cmd="clean")
        t.eq((r.exit, (jres(r) or {}).get("error"), (target / "x.txt").exists()), (4, "clean_outside_cache", True), "the link target is untouched", reqs="PV-131", result=r)


# ------------------------------------------------------------------------------------------------------ J-PV-16

@journey("J-PV-16", "offline", ["PV-124", "PV-128", "PV-236"])
def j16(t: T) -> None:
    c = pv(t)
    wc = c.fixture("latex/watch-cases.json")
    gold = c.fixture("latex/watch-cases.golden.json")
    runs = []
    for case in wc["cases"]:
        box = tex_box(t, case["id"][:6], {"engine": "pdflatex", "documents": [{"name": "doc", "source": "doc.tex"}]})
        seq = [{"mode": ("fail" if (case.get("results") or ["ok"] * 9)[min(i, len(case.get("results") or ["ok"] * 9) - 1)] == "fail" else "ok"), "delay": d / 1000.0}
               for i, d in enumerate(case["durations"])]
        box.set("latexmk", seq=seq, fls="")
        p = subprocess.Popen([exe_of(t, "aibox_tex"), "watch", "doc", "--project", str(box.ws), "--format", "json"], env=box.env(), cwd=str(box.ws),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        runs.append((case, box, p))
    t0s = {}
    # one driver thread per case: it only touches files at the times of the case
    def drive(case, box, p):
        base = None
        end = time.monotonic() + 8
        while base is None and time.monotonic() < end:     # time zero is the first build start (the initial build is immediate)
            recs = box.records(fn=".builds.jsonl")
            if recs:
                base = recs[0]["t"]
            else:
                time.sleep(0.01)
        t0s[case["id"]] = base
        if base is None:
            return
        for i, ev in enumerate(case["events"]):
            delay = base + ev["t"] / 1000.0 - time.time()
            if delay > 0:
                time.sleep(delay)
            if ev["kind"] == "ignored":
                f = box.ws / ".latex-cache" / "doc" / ".stage" / "doc.aux"
                write(f, str(i))
            else:
                (box.ws / "doc.tex").write_text("\\documentclass{article}\\begin{document}change %d\\end{document}\n" % i)
    threads = [threading.Thread(target=drive, args=r, daemon=True) for r in runs]
    for th in threads:
        th.start()
    last = max(max(e["t"] for e in c_["events"]) + sum(c_["durations"]) for c_, _, _ in runs) / 1000.0 + 5
    for th in threads:
        th.join(last + 15)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        time.sleep(0.1)
    for case, box, p in runs:
        with t.case(case["id"]):
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, 9)
                t.check(False, "watch ends on SIGTERM within 10 s", reqs="PV-128")
                continue
            t.eq(p.returncode, 0, "SIGTERM ends the watcher with exit 0", reqs="PV-128")
            recs = box.records(fn=".builds.jsonl")
            base = t0s.get(case["id"])
            want = gold["schedules"][case["id"]]
            if base is None:
                t.check(False, "the initial build starts immediately", reqs="PV-128")
                continue
            starts = [round((r["t"] - base) * 1000) for r in recs]
            t.eq(len(starts), len(want), "the number of build starts equals the golden schedule", reqs="PV-128", actual=starts)
            for got, w in zip(starts, want):
                t.check(abs(got - w["start"]) <= 700, f"a build starts at {w['start']} ms (real clock, tolerance 700 ms: READINGS PV-R6)", reqs="PV-128", actual=got)
            t.check(all(b["start"] - a["end"] >= -0 for a, b in zip(want, want[1:])), "(golden) at most one build at a time", reqs="PV-128")
            ends = [x["t"] for x in recs]
            pub = box.ws / ".latex-cache/doc/doc.pdf"
            wb = want[-1]["publishedBuild"]
            if wb is None:
                t.check(not pub.exists(), "no PDF is published while every build failed", reqs="PV-124")
            else:
                m = re.search(rb"% build (\d+)", pub.read_bytes()) if pub.exists() else None
                t.eq(int(m.group(1)) if m else None, wb, "the published PDF is that of the golden build (a failing build keeps the last good PDF)", reqs=["PV-124", "PV-128"])
    # signals during a build, and the refusals
    for sig in (signal.SIGINT, signal.SIGTERM):
        with t.case(f"{sig.name} during a build"):
            box = tex_box(t, "sig", {"engine": "pdflatex", "documents": [{"name": "doc", "source": "doc.tex"}]})
            r0 = tbuild(box)
            pdf = box.ws / ".latex-cache/doc/doc.pdf"
            keep = pdf.read_bytes()
            man = (box.ws / ".latex-cache/preview/documents.json").read_bytes()
            box.set("latexmk", seq=[{"mode": "timeout", "delay": 0}])
            p = subprocess.Popen([exe_of(t, "aibox_tex"), "watch", "doc", "--project", str(box.ws)], env=box.env(), cwd=str(box.ws), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            started = wait_until(lambda: len(box.records(fn=".builds.jsonl")) >= 2, 10)
            t.check(started, "the build is running", reqs="PV-128")
            os.killpg(p.pid, 0)
            os.kill(p.pid, sig)
            try:
                p.wait(15)
                ended = True
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, 9)
                ended = False
            t.check(ended and p.returncode == 0, f"{sig.name} ends watch with exit 0", reqs="PV-128", actual=p.returncode)
            pids = [x["pid"] for x in box.records(fn=".builds.jsonl")] + [x["child"] for x in box.records(fn=".children.jsonl")]
            t.check(wait_until(lambda: not pids_alive(pids), 5), "the running build's process group is killed", reqs="PV-128", actual=pids_alive(pids))
            kill_all(pids_alive(pids))
            t.eq((pdf.read_bytes(), (box.ws / ".latex-cache/preview/documents.json").read_bytes()), (keep, man), "published files are unchanged", reqs=["PV-124", "PV-128"])
    with t.case("refusals"):
        box = tex_box(t, "ref", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}, {"name": "b", "source": "b.tex"}]})
        r = box.tex(["watch", "--project", str(box.ws)], timeout=20)
        t.eq(r.exit, 2, "watch without a name with two documents exits 2", reqs="PV-128", result=r)
        box2 = tex_box(t, "ref2", {"engine": "tectonic", "documents": [{"name": "a", "source": "a.tex"}]})
        r = box2.tex(["watch", "a", "--project", str(box2.ws)], timeout=20)
        t.check(r.exit == 2 and "watch requires a latexmk engine" in r.out + r.err, "tectonic: exit 2 with `watch requires a latexmk engine`", reqs="PV-128", result=r)
        t.eq(box2.records(fn=".builds.jsonl"), [], "and no build", reqs="PV-128")
    # the watch set: INPUT files of the previous run
    with t.case("watch set"):
        box = tex_box(t, "wset", {"engine": "pdflatex", "documents": [{"name": "overview", "source": "docs/overview.tex"}]})
        proj = str(box.ws.resolve())
        fls = ("PWD %s\nINPUT /usr/share/texlive/article.cls\nINPUT %s/docs/overview.tex\nINPUT %s/docs/chapter.tex\nINPUT docs/refs.bib\nINPUT %s/.latex-cache/overview/.stage/overview.aux\n"
               "INPUT .latex-cache/texmf-var/x.cfg\nOUTPUT %s/.latex-cache/overview/.stage/overview.pdf\n") % (proj, proj, proj, proj, proj)
        write(box.ws / "docs/chapter.tex", "chapter")
        write(box.ws / "docs/refs.bib", "refs")
        box.set("latexmk", fls=fls, seq=[{"mode": "ok", "delay": 0.2}])
        p = subprocess.Popen([exe_of(t, "aibox_tex"), "watch", "overview", "--project", str(box.ws)], env=box.env(), cwd=str(box.ws), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        n = lambda: len(box.records(fn=".builds.jsonl"))
        try:
            t.check(wait_until(lambda: n() >= 1, 10), "the initial build runs", reqs="PV-128")
            time.sleep(1.0)
            for rel, expect, why in (("docs/chapter.tex", 2, "a changed INPUT file of the previous run"), (".latex-cache/overview/.stage/overview.aux", 2, "a file under <cache_dir> is ignored"),
                                     ("docs/refs.bib", 3, "a relative INPUT file of the previous run")):
                time.sleep(0.3)
                write(box.ws / rel, "changed %f" % time.time())
                wait_until(lambda: n() >= expect, 4)
                time.sleep(1.5)
                t.eq(n(), expect, f"{why}: {'one more build' if expect > n() - 1 else 'no build'} (total {expect})", reqs="PV-128")
        finally:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, 9)
