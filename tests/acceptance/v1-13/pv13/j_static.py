"""J-PV-01 (contract coherence), J-PV-02 (Feature package), J-PV-21 (documentation), J-PV-22 (v0 mapping, roadmap, example), J-PV-23 (refresh)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

from .j_latex import jres
from .j_vim_yazi import find_assets
from .lib import FEATURE_SRC, Box, MissingInput, PLUGIN_ENV, T, exe_of, journey, pv, run, sha256_file, write

SPEC = "docs/specs/workspace-preview/v3"


def sh(t: T, argv: list[str], timeout: float = 600, extra: dict | None = None):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(t.tmp("h")), "LANG": "C.UTF-8", **(extra or {})}
    return run(argv, env=env, cwd=t.tools.repo, timeout=timeout)


def req_table(c) -> dict[str, list[str]]:
    out = {}
    for ln in c.text("requirements.md").splitlines():
        m = re.match(r"\| (PV-\d{3}) \|", ln)
        if m:
            out[m.group(1)] = sorted(set(re.findall(r"J-PV-\d\d", ln.split("|")[-2])))
    return out


def journey_table(c) -> dict[str, list[str]]:
    out = {}
    for m in re.finditer(r"^### (J-PV-\d\d): .*?\n(.*?)(?=^### |\Z)", c.text("journeys.md"), re.M | re.S):
        cv = re.search(r"\*\*Covers:\*\* ([^\n]+)", m.group(2))
        out[m.group(1)] = sorted(set(re.findall(r"PV-\d{3}", cv.group(1)))) if cv else []
    return out


@journey("J-PV-01", "offline", ["PV-001", "PV-225", "PV-226", "PV-227"])
def j01(t: T) -> None:
    c = pv(t)
    repo = t.tools.repo
    with t.case("requirements and journeys cite each other"):
        reqs, jr = req_table(c), journey_table(c)
        t.check(len(reqs) > 100 and len(jr) >= 30, "the tables parse", reqs="PV-226", actual=(len(reqs), len(jr)))
        orphan_r = [r for r, js in reqs.items() if not js]
        orphan_j = [j for j, rs in jr.items() if not rs]
        t.eq(orphan_r + orphan_j, [], "no requirement without a journey and no journey without a requirement", reqs="PV-226")
        bad = [r for r, js in reqs.items() for j in js if r not in jr.get(j, [])]
        t.eq(bad[:10], [], "every `Verified by` entry is a journey that covers the requirement", reqs="PV-226")
    with t.case("INDEX.json lists exactly the files of fixtures/"):
        idx = c.fixture("INDEX.json")
        listed = sorted(idx["files"] if isinstance(idx, dict) and "files" in idx else (idx if isinstance(idx, list) else []))
        listed = sorted(x if isinstance(x, str) else x.get("path") for x in listed)
        disk = sorted(str(p.relative_to(c.spec / "fixtures")) for p in (c.spec / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json")
        t.eq([x for x in listed if x != "INDEX.json"], disk, "INDEX.json lists exactly the files on disk", reqs="PV-226")
    with t.case("the freeze"):
        fp = c.freeze_problems()
        t.eq({k: fp[k] for k in ("missing", "changed")}, {"missing": [], "changed": []}, "no file of the frozen specification changed (a draft has none to compare)", reqs="PV-001")
    with t.case("product-specific names"):
        pat = re.compile(r"processkit|claude|codex", re.I)
        hits = []
        for p in list((repo / SPEC / "fixtures").rglob("*")) + [repo / "scripts/spec/workspace_preview_reference.py"]:
            if p.is_file():
                for i, ln in enumerate(p.read_text(errors="replace").splitlines(), 1):
                    if pat.search(ln):
                        hits.append(f"{p.relative_to(repo)}:{i}")
        t.eq(hits[:10], [], "the fixtures and the reference model hold no processkit-specific, harness-specific or product-specific name", reqs="PV-225", actual=hits[:10])
    steps = [("fixtures checker", ["uv", "run", "--script", "scripts/spec/check-preview-fixtures.py", "check"], "uv", "PV-227"),
             ("standards check", ["python3", ".standards/standards.py", "check"], None, "PV-001"),
             ("check-specs", ["python3", ".standards/standards.py", "check-specs", "--base", "origin/main"], None, "PV-227"),
             ("schema validation", ["node", "scripts/spec/validate.mjs"], "node", "PV-226")]
    for label, argv, need, rq in steps:
        with t.case(label):
            if need and not (shutil.which(need) or (need == "uv" and t.tools.uv)):
                t.missing(need, f"{label} needs {need}", rq)
                continue
            if label == "check-specs":
                g = run(["git", "rev-parse", "--verify", "-q", "origin/main"], env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"}, cwd=repo)
                if g.exit != 0:
                    t.missing("the git ref origin/main", "check-specs --base origin/main needs it; this clone has no remote (READINGS PV-R12)", rq)
                    continue
            r = sh(t, argv, timeout=600)
            if label == "check-specs":
                bad = [ln for ln in (r.out + r.err).splitlines() if "workspace-preview" in ln and ("error" in ln.lower() or "ERROR" in ln)
                       and "basis entry 'architecture@v1' does not resolve" not in ln]   # architecture@v1 is a draft on its own branch: the one expected error
                t.eq(bad[:5], [], "check-specs reports no error for a path under docs/specs/workspace-preview/", reqs=rq, result=r)
            elif label == "fixtures checker" and r.exit != 0 and all("origin/lts/v0" in ln for ln in r.out.splitlines() if ln.strip()):
                t.missing("the git ref origin/lts/v0", "the fixtures checker reads the v0 sources from that ref; this clone has no remote (READINGS PV-R12)", rq)
            else:
                t.eq(r.exit, 0, f"{label} passes", reqs=rq, result=r)


# ------------------------------------------------------------------------------------------------------ J-PV-02

def feature_dir(t: T) -> Path:
    d = t.tools.repo / FEATURE_SRC
    if not d.is_dir():
        raise MissingInput(FEATURE_SRC, "the Feature source of workspace/preview")
    return d


@journey("J-PV-02", "offline", ["PV-002", "PV-003", "PV-006", "PV-007", "PV-008", "PV-009", "PV-010", "PV-011", "PV-012", "PV-135"])
def j02(t: T) -> None:
    c = pv(t)
    F = c.interfaces["feature"]
    fd = feature_dir(t)
    with t.case("pins.json"):
        # The gate fills a copy of pins.json with the digests that it has just built and pushed and names it here (PV-007); without
        # the variable the committed file is read.
        pins_file = Path(os.environ["AIBOX_V113_PINS_FILE"]) if os.environ.get("AIBOX_V113_PINS_FILE") else fd / "pins.json"
        pins = json.loads(pins_file.read_text())
        t.eq(c.validate("pins", pins), [], "pins.json validates against pins.schema.json", reqs="PV-007")
        items = pins.get("items", pins if isinstance(pins, list) else [])
        t.eq(sorted(i["name"] for i in items), sorted(x["name"] for x in F["pinnedItems"]), "one entry per item of feature.pinnedItems (eight)", reqs="PV-007")
        t.eq(len(items), 8, "eight items", reqs="PV-007")
        unver = sorted(i["name"] for i in items if i.get("status") != "verified")
        t.eq(unver, ["preview-sidecar-image-release"], "every item is verified except preview-sidecar-image-release", reqs="PV-007", actual=unver)
        ya = next((i for i in items if i["name"] == "yazi-assets"), {})
        t.check(re.fullmatch(r"\d+\.\d+\.\d+", str(ya.get("yaziPin"))) is not None, "yazi-assets carries a yaziPin that is a bare x.y.z", reqs=["PV-007", "PV-073"], actual=ya.get("yaziPin"))
        for p in sorted((c.spec / "fixtures" / "delivery" / "invalid").glob("*.json")):
            t.check(c.validate("pins", json.loads(p.read_text())) != [], f"the invalid pins fixture {p.name} is rejected", reqs="PV-007")
        t.eq(c.validate("pins", c.fixture("delivery/pins.verified-example.json")), [], "the verified example validates", reqs="PV-007")
        gate_ok = lambda doc: all(i.get("status") == "verified" or i["name"] == "preview-sidecar-image-release" for i in (doc.get("items") if isinstance(doc, dict) else doc))
        mod = json.loads(json.dumps(pins))
        for i in (mod.get("items") if isinstance(mod, dict) else mod):
            if i["name"] == "vim":
                i["status"] = "unverified"
        t.eq((gate_ok(pins), gate_ok(mod)), (True, False), "a copy with another unverified item is refused by the gate rule (PV-007)", reqs="PV-007")
    with t.case("devcontainer-feature.json"):
        m = json.loads((fd / "devcontainer-feature.json").read_text())
        t.eq(sorted((m.get("options") or {}).keys()), ["version"], "the Feature declares the option version only", reqs="PV-002")
        forb = ["mounts", "privileged", "capAdd", "securityOpt", "init", "entrypoint", "onCreateCommand", "updateContentCommand", "postCreateCommand", "postStartCommand", "postAttachCommand", "initializeCommand",
                "containerEnv", "ports", "forwardPorts", "customizations", "dependsOn"]
        t.eq([k for k in forb if k in m and m[k]], [], "none of feature.forbiddenMetadata, no dependsOn", reqs=["PV-002", "PV-006"])
        t.check(any("workspace/terminal" in x for x in m.get("installsAfter", [])), "installsAfter holds workspace/terminal", reqs="PV-002", actual=m.get("installsAfter"))
        t.check(not [x for x in (m.get("installsAfter") or []) if re.search(r"/(latex|data|preview)/", x)], "no dependency on a tool Feature", reqs="PV-006")
        t.eq(m.get("version") or m.get("options", {}).get("version", {}).get("default"), F["featureVersion"], "the Feature version is 1.0.0", reqs="PV-012")
    with t.case("install.sh"):
        txt = (fd / "install.sh").read_text()
        code = "\n".join(ln for ln in txt.splitlines() if not ln.lstrip().startswith("#"))      # comments describe, they do not act
        sourced = "\n".join(p.read_text(errors="replace") for p in sorted((fd / "lib").glob("*.sh"))) if (fd / "lib").is_dir() else ""
        # PV-R19: install.sh sources the shared Feature library (lib/), which holds the guards and the error codes; the text is read over both
        for needle in ("dpkg --print-architecture", "/etc/os-release", "SHA256SUMS"):
            t.check(needle in code + "\n" + sourced, f"install.sh (with the library it sources) mentions {needle}", reqs=["PV-008", "PV-011"])
        t.check(not re.search(r"\bwget\b|git clone|\bcurl\b", code), "install.sh itself never calls curl, wget or git clone", reqs="PV-009", actual=re.findall(r"\bwget\b|git clone|\bcurl\b", code)[:3])
        called = re.findall(r"\baf_(?:download|fetch_item|fetch)\w*", code)
        t.eq(called, [], "install.sh calls no download function of the shared library", reqs="PV-009")
        for path in [x for x in F["installs"] if x.startswith("/usr/local/bin/")]:
            t.check(os.path.basename(path) in txt, f"install.sh installs {path}", reqs="PV-003")
        for alias, target in c.interfaces["executables"]["aliases"].items():
            t.check(alias in txt, f"install.sh creates the alias {alias}", reqs=["PV-003", "PV-135"])
        t.check(not re.search(r"/etc/profile\.d", code) and "/home/" not in code, "install.sh writes no /etc/profile.d file and no home directory", reqs="PV-003")
    with t.case("install.sh run in a test root"):
        from . import install as inst
        ok = inst.probe(t)
        try:
            t.eq(ok["status"], 0, "the installer succeeds on a supported base", reqs="PV-011", actual=ok["output"][-300:])
            t.eq(ok["curl"], [], "nothing is downloaded at build time (curl never ran)", reqs="PV-009", actual=ok["curl"])
            t.eq(ok["installed"], ["vim"], "the only package installed is vim", reqs=["PV-009", "PV-090"], actual=ok["installed"])
            inst_lines = [ln for ln in ok["apt"] if re.search(r"\binstall\b", ln)]
            t.check(inst_lines and all("--no-install-recommends" in ln for ln in inst_lines), "apt installs with --no-install-recommends", reqs=["PV-009"], actual=inst_lines)
            root = ok["rootPath"]
            t.check(not (root / "etc/profile.d").exists() and not (root / "home").exists() and not (root / "root").exists(), "no /etc/profile.d file and no home directory is written", reqs="PV-003")
        finally:
            inst.cleanup(ok)
        for label, spec, code_name in (("an unsupported base", {"os": "debian-12"}, "AIBOX_FEATURE_UNSUPPORTED_TARGET"),
                                       ("a changed shipped file", {"tamper": "share/vim/aibox.vim"}, "AIBOX_FEATURE_VERIFICATION_FAILED"),
                                       ("a file without an entry in SHA256SUMS", {"dropEntry": "share/vim/aibox.vim"}, "AIBOX_FEATURE_VERIFICATION_FAILED")):
            r = inst.probe(t, **spec)
            try:
                t.check(r["status"] != 0 and code_name in r["output"], f"{label}: the installer fails with {code_name}", reqs=["PV-008", "PV-011"], actual=(r["status"], r["output"][-200:]))
                t.check(not (r["rootPath"] / "usr/local/bin/aibox-preview").exists() and not (r["rootPath"] / "etc/vim/vimrc.local").exists(), f"{label}: nothing was changed", reqs=["PV-008", "PV-011"])
            finally:
                inst.cleanup(r)
    with t.case("image/Containerfile"):
        cf = next(iter(sorted(fd.rglob("Containerfile"))), None)
        if t.check(cf is not None, "image/Containerfile exists", reqs="PV-172"):
            lines = [ln.strip() for ln in cf.read_text().splitlines() if ln.strip() and not ln.strip().startswith("#")]
            t.check(lines[0].upper() == "FROM SCRATCH", "FROM scratch", reqs="PV-172")
            t.eq(len([ln for ln in lines if ln.upper().startswith("COPY")]), 1, "exactly one COPY", reqs="PV-172")
            t.eq([ln for ln in lines if ln.upper().startswith("RUN")], [], "no RUN", reqs="PV-172")
            t.check("USER 65532:65532" in lines, "USER 65532:65532", reqs="PV-172")
            t.check(any(ln.upper().startswith("ENTRYPOINT") and "aibox-pdf-server" in ln for ln in lines), "the entrypoint is aibox-pdf-server", reqs="PV-172")
    with t.case("reproducible builds"):
        go = t.tools.go
        if not go:
            t.missing("go", "the reproducibility check builds each executable twice (the gate image has go)", "PV-010")
        else:
            for arch in ("amd64", "arm64"):
                for name in ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server"):
                    digs = []
                    for n in (1, 2):
                        out = t.tmp("b") / name
                        env = {**os.environ, "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch, "GOFLAGS": "-buildvcs=false"}
                        r = run([go, "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out), "./cmd/" + name], env=env, cwd=t.tools.repo, timeout=900)
                        if r.exit != 0:
                            t.check(False, f"{name} {arch} builds", reqs="PV-010", result=r)
                            break
                        digs.append(sha256_file(out))
                    if len(digs) == 2:
                        t.eq(digs[0], digs[1], f"two builds of {name} for {arch} are byte-identical", reqs="PV-010")
    with t.case("versions and aliases"):
        box = Box(t, label="ver", seccomp=None)
        for key in ("aibox_preview", "aibox_tex", "aibox_copy", "aibox_pdf_server"):
            r = box.run(key, ["--version"], timeout=20)
            t.check(r.exit == 0 and F["featureVersion"] in r.out + r.err, f"{key} --version prints the Feature version", reqs="PV-012", result=r)


# ------------------------------------------------------------------------------------------------------ J-PV-21

STATEMENTS = {
    "preview.md": [("untrusted", "bounds", "network", "cache"), ("preview/enhanced/", "preview/archive/"), ("rar", "card")],
    "vim-clipboard.md": [("OSC 52", "terminal", "headless", "clipboard"), ("--theme=ansi", "colour scheme", "dark")],
    "latex.md": [("-no-shell-escape", "latexmkrc", "container"), ("exit",), ("tectonic", "cache")],
    "latex-preview.md": [("authentication", "loopback", "approval", "port", "stop"), ("Dev Container CLI", "docker exec")],
    "yazi.md": [("refresh", "~/.config/yazi")],
}


@journey("J-PV-21", "offline", ["PV-030", "PV-096", "PV-113", "PV-129", "PV-183", "PV-184", "PV-210", "PV-211"])
def j21(t: T) -> None:
    c = pv(t)
    I = c.interfaces
    repo = t.tools.repo
    pages = {}
    for pg in I["docs"]["pages"]:
        p = repo / pg["path"]
        if not t.check(p.is_file(), f"the page {pg['path']} exists", reqs="PV-210"):
            continue
        pages[os.path.basename(pg["path"])] = (pg, p.read_text())
    for name, (pg, txt) in pages.items():
        with t.case(name):
            heads = [re.sub(r"\s*\{#[A-Za-z0-9_-]+\}\s*$", "", m.group(1)).strip() for m in re.finditer(r"^##\s+(.+)$", txt, re.M)]     # Hugo heading ids are not part of the title
            idx = [heads.index(s) if s in heads else -1 for s in pg["sections"]]
            t.check(-1 not in idx and idx == sorted(idx), "the sections are present in the listed order", reqs="PV-210", expected=pg["sections"], actual=heads)
            low = txt.lower()
            for group in STATEMENTS.get(name, []):
                miss = [w for w in group if w.lower() not in low]
                t.eq(miss, [], "the statement of docs.statements is present (key terms)", reqs=["PV-096", "PV-129", "PV-183", "PV-184", "PV-210"], actual=group)
            t.check(not re.search(r"aibox set addon|aibox apply\b", re.sub(r"`[^`]*dropped[^`]*`", "", txt)) or "no longer" in low or "dropped" in low, "no v0 command that this version drops is shown as current", reqs="PV-210")
    if "preview.md" in pages:
        txt = pages["preview.md"][1]
        with t.case("tables"):
            for f in I["formats"]:
                if f["id"] in ("binary",):
                    continue
                for ext in f["extensions"][:1]:
                    t.check(ext in txt or f["id"] in txt, f"the format table has a row for {f['id']}", reqs=["PV-030", "PV-211"])
            for tool, feat in I["toolFeatures"].items():
                if feat is None:        # user supplied (tectonic): no Feature id
                    continue
                t.check(feat in txt, f"the page names the Feature {feat} of {tool}", reqs="PV-210")
            t.check(str(I["formats"][3]["bounds"]["maxInputBytes"]) in txt.replace(",", "").replace("_", "") or "MiB" in txt, "the limits table states the bounds", reqs="PV-211")
    if "yazi.md" in pages:
        txt = pages["yazi.md"][1]
        gold = c.fixture("yazi/keymap.golden.json")
        with t.case("keys table"):
            miss = [b["desc"] for b in gold if b["desc"] not in txt]
            t.eq(miss, [], "one row per binding of yazi.keymap (every description appears)", reqs="PV-211")
    if "viewers.md" in pages:
        txt = pages["viewers.md"][1]
        t.eq([w for w in I["viewers"]["direct"] if w not in txt], [], "the viewers page names the direct tools of the catalog Features", reqs="PV-113")
    if "latex-preview.md" in pages:
        txt = re.sub(r"\s+", " ", pages["latex-preview.md"][1])
        for name in ("compose-loopback", "compose-forward-port"):
            want = c.path(f"fixtures/recipes/rendered/{name}.yml").read_text()
            body = [ln for ln in want.splitlines()[2:] if ln.strip()]
            t.check(all(ln.strip() in pages["latex-preview.md"][1] for ln in body[:40]), f"the page shows the service of {name} as the fixture renders it", reqs="PV-211")
    if "latex.md" in pages:
        want = json.dumps(c.fixture("latex/valid/two-documents.json"), sort_keys=True)
        doc = c.fixture("latex/valid/two-documents.json")
        t.check(all(d["source"] in pages["latex.md"][1] for d in doc["documents"]) and "customizations" in pages["latex.md"][1], "the configuration snippet shows the documents of fixtures/latex/valid/two-documents.json", reqs="PV-211")
    with t.case("site build"):
        hugo = t.tools.hugo or shutil.which("hugo")
        script = repo / "scripts" / "build-docs.sh"
        if not hugo:
            t.missing("hugo", "the v1 site build (the gate image has Hugo)", "PV-210")
            return
        dest = t.tmp("site")
        env = {"PATH": os.path.dirname(hugo) + ":/usr/local/go/bin:/usr/bin:/bin", "HOME": str(t.tmp("hh")), "LANG": "C.UTF-8"}
        r = run(["bash", str(script), "--destination", str(dest)], env=env, cwd=repo, timeout=900)
        t.eq(r.exit, 0, "the v1 site builds", reqs="PV-210", result=r)
        warn = [ln for ln in (r.out + r.err).splitlines() if re.search(r"WARN|warning", ln) and re.search(r"workspace/(preview|yazi|vim-clipboard|viewers|latex|latex-preview)", ln)]
        t.eq(warn[:5], [], "no warning for the six pages", reqs="PV-210")
        checker = repo / "scripts" / "spec" / "check-preview-docs.py"
        if checker.is_file():
            r2 = run(["python3", str(checker)], env=env, cwd=repo, timeout=300)
            t.eq(r2.exit, 0, "the page checker of the implementation track passes", reqs="PV-210", result=r2)


# ------------------------------------------------------------------------------------------------------ J-PV-22

@journey("J-PV-22", "offline", ["PV-001", "PV-133", "PV-220", "PV-222", "PV-223", "PV-230"])
def j22(t: T) -> None:
    c = pv(t)
    I = c.interfaces
    repo = t.tools.repo
    with t.case("v0 mapping"):
        disp = I["v0Disposition"]
        inv = I["v0Inventory"]
        reqs = set(req_table(c))
        rows = disp if isinstance(disp, list) else disp.get("rows", [])
        t.check(len(rows) > 20, "the disposition has rows", reqs="PV-220", actual=len(rows))
        for r in rows:
            ok = r.get("disposition") in ("preserved", "changed", "dropped", "added") and r.get("reason") and all(x in reqs for x in r.get("requirements", [])) and r.get("requirements")
            t.check(bool(ok), f"row {r.get('item') or r.get('id')} has a disposition, a reason and existing requirements", reqs="PV-220")
        ids = [r.get("item") or r.get("id") for r in rows]
        t.eq(len(ids), len(set(ids)), "every item appears once", reqs="PV-220")
        srcs = set()
        for r in rows:
            for s in ([r["source"]] if isinstance(r.get("source"), str) else r.get("source", [])):
                srcs.add(s.split("#")[0].split(":")[0].strip())
        for s in sorted(x for x in srcs if "/" in x and " " not in x):
            g = run(["git", "cat-file", "-e", f"origin/lts/v0:{s}"], env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"}, cwd=repo)
            if g.exit != 0:
                t.missing(f"origin/lts/v0:{s}", "the v0 source must exist in origin/lts/v0 (this clone may lack the ref: READINGS PV-R12)", "PV-220")
                break
    with t.case("roadmap"):
        rm = (repo / "roadmap.yaml").read_text() if (repo / "roadmap.yaml").exists() else ""
        m = re.search(r"""["']?id["']?\s*:\s*["']V1-13["'].*?(?=["']?id["']?\s*:\s*["']V1-\d+["']|\Z)""", rm, re.S)     # flow style ({"id":"V1-13",...}) or block style
        if t.check(m is not None, "V1-13 exists in roadmap.yaml", reqs="PV-222"):
            blk = m.group(0)
            t.check("workspace-preview@v3" in blk, "V1-13 names workspace-preview@v3 in specs", reqs="PV-222")
            dm = re.search(r"""["']V1-13["']\s*:\s*\{\s*["']run["']\s*:\s*["']([^"']+)["']""", rm)      # the demos are a map of the roadmap, apart from the phase list
            t.check(dm is not None and dm.group(1) == I["demo"]["cli"], "and the demo path of demo.cli (the demo entry of V1-13)", reqs="PV-222", actual=(I["demo"]["cli"], dm.group(1) if dm else None))
        g = run(["git", "diff", "--stat", "origin/main", "--", "roadmap.yaml"], env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"}, cwd=repo)
        if g.exit != 0:
            t.missing("origin/main", "the comparison of roadmap.yaml with main needs the ref (READINGS PV-R12)", "PV-222")
        else:
            # other phases move on with their own work: only the entry of V1-13 is compared
            main_text = run(["git", "show", "origin/main:roadmap.yaml"], env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"}, cwd=repo).out
            entries = [[ln for ln in text.splitlines() if re.search(r"""["']id["']\s*:\s*["']V1-13["']""", ln)] for text in (rm, main_text)]
            fields = [{k: v for k, v in json.loads(found[0].strip().rstrip(",")).items() if k != "specs"} if len(found) == 1 else None for found in entries]
            t.check(fields[0] is not None and fields[0] == fields[1], "no field of V1-13 other than specs and the demo path differs from main", reqs="PV-222", actual=fields)
    with t.case("examples"):
        ex = repo / "examples" / "preview"
        if t.check(ex.is_dir(), "examples/preview exists", reqs="PV-223"):
            for f in I["demo"]["example"]["files"]:
                t.check((ex / f).is_file(), f"examples/preview/{f} exists", reqs="PV-223")
            dc = (ex / ".devcontainer" / "devcontainer.json").read_text() if (ex / ".devcontainer" / "devcontainer.json").exists() else ""
            for sel in I["demo"]["example"]["selects"]:
                t.check(sel in dc, f"the definition selects {sel}", reqs="PV-223")
            t.check(not re.search(r'"(initializeCommand|onCreateCommand|updateContentCommand|postCreateCommand|postStartCommand|postAttachCommand)"', dc), "no lifecycle command", reqs="PV-223")
            t.check("latex-preview" in (ex / ".devcontainer" / "docker-compose.yml").read_text(), "the Compose file holds the service latex-preview", reqs="PV-223")
        offenders = []
        for root in ("examples", "starters", "templates"):
            for p in sorted((repo / root).rglob("*")) if (repo / root).is_dir() else []:
                if p.is_file() and "examples/preview" not in str(p) and p.stat().st_size < 1 << 20:
                    try:
                        s = p.read_text()
                    except UnicodeDecodeError:
                        continue
                    s = "\n".join(ln for ln in s.splitlines() if not ln.lstrip().startswith("//"))     # a commented example of a key is documentation, not a selection
                    if "workspace/preview" in s or re.search(r'"latex"\s*:', s):
                        offenders.append(str(p.relative_to(repo)))
        t.eq(offenders, [], "no other example, starter or template selects workspace/preview or has a latex customization", reqs="PV-223", actual=offenders[:5])
    with t.case("dropped by decision Q14"):
        dropped = [r for r in (I["v0Disposition"] if isinstance(I["v0Disposition"], list) else I["v0Disposition"].get("rows", [])) if r.get("disposition") == "dropped"]
        txt = json.dumps(dropped)
        t.check("xdg-open" in txt and "inputrc" in txt, "the xdg-open shim and the inputrc bindings are recorded as dropped", reqs="PV-230")
        tree = "\n".join(str(p) for p in (repo / FEATURE_SRC).rglob("*")) if (repo / FEATURE_SRC).is_dir() else ""
        t.check("xdg-open" not in tree and "inputrc" not in tree, "and this version delivers neither", reqs="PV-230")
    with t.case("no AGENTS.md written"):
        box = Box(t, label="agents", fakes=["latexmk", "pdflatex"], seccomp=None)
        from .lib import tex_project
        tex_project(box, {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        for cmd in ("list", "build", "check"):
            box.tex([cmd, "--project", str(box.ws), "--format", "json"], timeout=60)
        t.check(not (box.ws / "AGENTS.md").exists() and not [p for p in box.ws.iterdir() if p.name not in (".devcontainer", ".latex-cache", "a.tex")], "no command writes AGENTS.md or another file of the project root", reqs="PV-133", actual=[p.name for p in box.ws.iterdir()])
