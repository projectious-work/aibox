"""J-HS-08: documentation site, example, roadmap and path registration."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from . import schema as js
from .build import go_env
from .core import MissingInput, T, journey, run
from .j_plan import INSPECT

PAGES_DIR = "docs-site/content/docs/harnesses"
EXPECTED_PANES = ["claude", "opencode"]


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("`", "").replace("*", "")).strip()


def strip_jsonc(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("//"))


def comment_names(schema: dict) -> set[str]:
    out: set[str] = set()

    def walk(n):
        if isinstance(n, dict):
            for k, v in n.items():
                if k == "properties" and isinstance(v, dict):
                    for kk, vv in v.items():
                        out.add(kk)
                        walk(vv)
                else:
                    walk(v)
        elif isinstance(n, list):
            for x in n:
                walk(x)
    walk(schema)
    return out


def missing_names(text: str, names: set[str]) -> set[str]:
    return {n for n in names if f'"{n}"' not in text}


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


def anchors_of(md: str) -> set[str]:
    out = set()
    for h in sections(md):
        m = re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", h)
        if m:
            out.add(m.group(1))
    return out


def feature_list_ok(keys, listed) -> bool:
    """R30: the example's Features are the listed ones, plus the node Feature that ai/codex and ai/pi require (node/node)."""
    extra = sorted(set(keys) - set(listed))
    prefixes = {k.rsplit("/ai/", 1)[0] for k in listed if "/ai/" in k} | {k.rsplit("/workspace/", 1)[0] for k in listed if "/workspace/" in k}
    ok_extra = all(any(k == f"{pre}/node/node" or re.fullmatch(re.escape(pre) + r"/node/node:[^/]+", k) for pre in prefixes) for k in extra)
    return not (set(listed) - set(keys)) and ok_extra and len(extra) <= 1


def cursor_problems(heading_and_body: str) -> list[str]:
    """R28: the Cursor section (heading included) says host-only or 'on the host', and that the container has no executable."""
    s = norm(heading_and_body).lower()
    probs = []
    if not re.search(r"host[- ]only|on the host", s):
        probs.append("not host-only")
    if not re.search(r"no (in-container|cursor cli in the container|feature|executable)|not installed in the container|has no executable", s):
        probs.append("no statement that the container has no Cursor executable")
    return probs


def unpublished_comment(text: str) -> bool:
    """R29: a full-line comment states that the Feature references are not published."""
    comments = "\n".join(ln for ln in text.splitlines() if ln.lstrip().startswith("//")).lower()
    return re.search(r"unpublished|not (yet )?published", comments) is not None


def section_by_anchor(md: str, anchor: str) -> str | None:
    for h, body in sections(md).items():
        m = re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", h)
        if m and m.group(1) == anchor:
            return h + "\n" + body
    return None


DELETE_RE = re.compile(r"\b(rm|rmdir|unlink)\b|volume rm")


def delete_commands(md: str) -> dict[str, list[str]]:
    """R26: native delete commands per harness id, from fenced blocks in which a comment line
    `# <id>` introduces the commands of that harness."""
    out: dict[str, list[str]] = {}
    infence, cur = False, None
    for ln in md.splitlines():
        if ln.lstrip().startswith("```"):
            infence, cur = not infence, None
            continue
        if not infence:
            continue
        m = re.match(r"^\s*#\s*([a-z][a-z0-9_-]*)\s*$", ln)
        if m:
            cur = m.group(1)
        elif cur and DELETE_RE.search(ln):
            out.setdefault(cur, []).append(ln.strip())
    return out


def harness_row_problems(text: str, ident: dict) -> list[str]:
    """A table row names the Feature id, the pin and every stateDir; a native delete command for
    the harness appears on the pages, in its row or in a native-cleanup fence (HS-113)."""
    rows = [ln for ln in text.splitlines() if ln.lstrip().startswith("|") and f"ai/{ident['id']}" in ln.replace("`", "")]
    best: list[str] | None = None
    for row in rows:
        r = row.replace("`", "")
        need = []
        if ident["pinnedVersion"] not in r:
            need.append("pin")
        for sd in ident["stateDirs"]:
            if sd not in r:
                need.append(f"stateDir {sd}")
        if need and (best is None or len(need) < len(best)):
            best = need
        if not need:
            best = []
            break
    if best is None:
        return [f"no table row with ai/{ident['id']}"]
    if not best:
        have = bool(delete_commands(text).get(ident["id"])) or any(DELETE_RE.search(r) for r in rows if ident["pinnedVersion"] in r)
        if not have:
            best = ["native delete command"]
    return best


def code_fence_violations(md: str, patterns: list[str]) -> list[str]:
    """Pattern hits outside fenced blocks marked as native cleanup commands."""
    hits, infence, marked, prev = [], False, False, ""
    for n, ln in enumerate(md.splitlines(), 1):
        s = ln.lstrip()
        if s.startswith("```"):
            if not infence:
                info = s[3:].strip().lower()
                marked = "native" in info or "cleanup" in info or bool(re.search(r"native[- ]cleanup|native command", prev.lower()))
            infence = not infence
            if not infence:
                marked = False
            prev = ln
            continue
        if not (infence and marked):
            for p in patterns:
                if p in ln:
                    hits.append(f"line {n}: {p}")
        if ln.strip():
            prev = ln
    return hits


@journey("J-HS-08", ["HS-122", "HS-003", "HS-034", "HS-085", "HS-106", "HS-110", "HS-112", "HS-113", "HS-114", "HS-115", "HS-128"])
def j_hs_08(t: T) -> None:
    c = t.c
    d = c.interfaces
    docs = d["docs"]
    repo = c.repo
    # the site build
    site = None
    if not (repo / "scripts/build-docs.sh").is_file():
        t.missing("scripts/build-docs.sh", "the v1 docs build", reqs="HS-112")
    elif not t.tools.hugo:
        t.missing("hugo", "Hugo extended for scripts/build-docs.sh", reqs="HS-112")
    else:
        dest = t.tmp("site")
        path = os.pathsep.join(dict.fromkeys([os.path.dirname(t.tools.hugo), os.path.dirname(t.tools.go or "/usr/bin/go"), "/usr/bin", "/bin"]))
        env = {"PATH": path, "HOME": str(t.tmp("hugo-home")), "LANG": "C", "HUGO_CACHEDIR": str(t.tmp("hugo-cache"))}
        if t.tools.go:
            env.update({k: v for k, v in go_env(t.tools.go, {}).items() if k.startswith("GO") and k != "GOFLAGS"})
        res = run(["bash", "scripts/build-docs.sh", "--destination", str(dest / "public")], env=env, cwd=repo, timeout=1800)
        if t.check(res.exit == 0, "the v1 Hugo site builds", reqs="HS-112", result=res):
            site = dest / "public"
    pages_text: dict[str, str] = {}
    for page, spec in docs["pages"].items():
        with t.case(page):
            f = repo / PAGES_DIR / page
            if not f.is_file():
                t.missing(f"{PAGES_DIR}/{page}", "documentation page", reqs="HS-112")
                continue
            md = f.read_text()
            pages_text[page] = md
            t.check(re.search(r"^title:\s*\S", md, re.M) is not None, "the page has a title in its front matter", reqs="HS-112")
            html = None
            if site is not None:
                stem = page[:-3]
                cand = site / "docs" / "harnesses" / ("" if stem == "_index" else stem) / "index.html"
                html = cand.read_text() if cand.is_file() else None
                t.check(html is not None, "the built site has the page", reqs="HS-112", actual=str(cand.relative_to(site)))
            have = anchors_of(md)
            for sec in spec["sections"]:
                anchor = sec.replace("_", "-")
                in_html = html is not None and re.search(rf'<h2[^>]*\bid="{re.escape(anchor)}"', html) is not None
                t.check(anchor in have or in_html, f"level-2 section {sec} with the anchor {anchor}", reqs="HS-112")
    allnorm = norm("\n".join(pages_text.values()))
    for stmt in docs["requiredStatements"]:
        t.check(norm(stmt) in allnorm, f"required statement: {stmt[:70]}", reqs=["HS-113", "HS-085", "HS-110", "HS-128", "HS-122", "HS-003"])
    # per harness rows
    ident = d["harnesses"]["identities"]
    alltext = "\n".join(pages_text.values())
    for i in ident:
        if i["kind"] != "container":
            continue
        with t.case(f"row {i['id']}"):
            t.eq(harness_row_problems(alltext, i), [], "a row lists the Feature id, pin, stateDirs and the native delete commands", reqs="HS-113")
        low = alltext.lower()
        line = next((ln for ln in alltext.splitlines() if re.search(rf"\b{i['id']}\b", ln, re.I) and ("none documented" in ln.lower() or re.search(r"\b[A-Z][A-Z0-9_]{4,}\b", ln))), None)
        t.check(line is not None, f"{i['id']}: the upstream self-update switch is listed, or `none documented`", reqs="HS-106")
    t.check("DISABLE_UPDATES" in alltext, "the Claude Code switch DISABLE_UPDATES is listed as upstream information", reqs="HS-106")
    # Cursor
    sec = None
    for page, md in pages_text.items():
        sec = section_by_anchor(md, "host-only-cursor") or sec
    if sec is None:
        t.missing("section host_only_cursor of local-agent-limits.md", "the page on Cursor", reqs="HS-003")
    else:
        probs = cursor_problems(sec)
        t.check("not host-only" not in probs, "the Cursor section says host-only or on the host", reqs="HS-003")
        t.check(len(probs) == (1 if "not host-only" in probs else 0), "it states that no Cursor executable exists in the container", reqs="HS-003")
    # example
    ex = repo / "examples" / "harnesses"
    dc = ex / ".devcontainer" / "devcontainer.json"
    if not dc.is_file():
        t.missing("examples/harnesses/.devcontainer/devcontainer.json", "the V1-10 example", reqs="HS-114")
    else:
        text = dc.read_text()
        try:
            doc = json.loads(strip_jsonc(text))
        except ValueError as exc:
            t.check(False, f"the example is JSONC: {exc}", reqs="HS-114")
            doc = {}
        for f in ("Dockerfile", "install-tools.sh"):
            t.check((ex / ".devcontainer" / f).is_file(), f".devcontainer/{f} exists", reqs="HS-114")
        t.check("build" in doc and "image" not in doc and "dockerComposeFile" not in doc and "aibox" not in doc, "build only: no image, no dockerComposeFile, no top-level aibox member", reqs="HS-114")
        t.eq((doc.get("containerUser"), doc.get("remoteUser")), ("aibox", "aibox"), "containerUser and remoteUser are aibox", reqs="HS-114")
        mounts = doc.get("mounts")
        t.check(isinstance(mounts, list) and len(mounts) == 1, "exactly one home mount", reqs=["HS-114", "HS-060"])
        t.check(feature_list_ok(doc.get("features", {}), d["example"]["features"]), "the Feature references of example.features (and the node/node Feature they require)", reqs="HS-114", actual=sorted(doc.get("features", {})))
        aib = (doc.get("customizations") or {}).get("aibox", {})
        t.eq(aib.get("harnesses"), d["example"]["harnesses"], "customizations.aibox.harnesses is order [claude, opencode], codex disabled", reqs="HS-114")
        cust = c.json("spec/workspace-customization/v1/schemas/customization.schema.json", base="repo")
        t.eq(js.validate(aib, cust)[:4], [], "customizations.aibox validates against the customization schema", reqs="HS-114")
        names = comment_names(cust)
        ref = repo / "examples/customized/.devcontainer/devcontainer.json"
        base_missing = missing_names(ref.read_text(), names) if ref.is_file() else set()
        t.eq(sorted(missing_names(text, names) - base_missing), [], "every option of the customization schema is shown (as the customized example shows them: as comments)", reqs="HS-114")
        t.check(unpublished_comment(text), "a comment of the example states that its Feature references are not published", reqs="HS-114")
        me = ex / ".devcontainer" / "managed-entries.example.json"
        if not me.is_file():
            t.missing("examples/harnesses/.devcontainer/managed-entries.example.json", "managed-entries sample", reqs="HS-114")
        else:
            m = json.loads(me.read_text())
            t.eq(js.validate(m, c.schema("managed-entries"))[:4], [], "the managed-entries sample validates", reqs="HS-114")
            t.check(m.get("owner") == "aibox" and len(m.get("mcpServers", [])) == 1 and len(m.get("hooks", [])) == 1, "owner aibox, one local server, one hook", reqs="HS-114")
        # inspect
        home = t.tmp("exhome")
        res = t.aibox([*INSPECT, "--project", str(ex)], home=home)
        try:
            st = res.json()["data"]["harnessState"]
        except (ValueError, KeyError, TypeError):
            st = None
        if t.check(st is not None and res.exit == 0, "inspect of the example succeeds with harnessState", reqs="HS-114", result=res):
            t.eq(st["panes"], EXPECTED_PANES, "panes are claude and opencode", reqs="HS-114", result=res)
            status = {h["id"]: h["status"] for h in st["harnesses"]}
            for hid, want in d["example"]["expectedStatuses"].items():
                t.eq(status.get(hid), want, f"{hid} is {want}", reqs="HS-114", result=res)
    # example checks of native-starters
    node = t.tools.node or shutil.which("node")
    if not (repo / "scripts/spec/validate-examples.mjs").is_file():
        t.missing("scripts/spec/validate-examples.mjs", "the examples checks", reqs="HS-114")
    elif not node:
        t.missing("node", "scripts/spec/validate-examples.mjs needs Node.js", reqs="HS-114")
    else:
        res = run([node, "scripts/spec/validate-examples.mjs"], env={"PATH": os.path.dirname(node) + ":/usr/bin:/bin", "HOME": str(t.tmp("nhome")), "LANG": "C"}, cwd=repo, timeout=600)
        t.check(res.exit == 0, "the examples checks of native-starters@v1 pass", reqs="HS-114", result=res)
    # roadmap and path files
    rm = (repo / "roadmap.yaml").read_text()
    m = re.search(r'\{"id":"V1-10".*?"specs":\[([^\]]*)\]', rm)
    t.check(m is not None and [x.strip().strip('"') for x in m.group(1).split(",")] == ["harness-state@v1"], 'roadmap.yaml V1-10 specs is ["harness-state@v1"]', reqs="HS-115",
            actual=m.group(1) if m else None)
    m = re.search(r'"V1-10":\s*\{"run":"([^"]*)"', rm)
    t.eq(m.group(1) if m else None, "aibox inspect --context local --project examples/harnesses --format json", "the V1-10 demo run inspects examples/harnesses", reqs="HS-115")
    for rel in ("scripts/spec/spec_paths.py", "scripts/spec/paths.mjs"):
        txt = (repo / rel).read_text()
        t.check("spec/harness-state/v1" in txt, f"{rel} registers harness-state/v1", reqs="HS-115")
