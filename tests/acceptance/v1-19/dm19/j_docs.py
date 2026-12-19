"""J-DM-13: documentation and obligations."""

from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from . import model as M
from .core import T, journey
from .j_deploy import V_A, refused
from .matrix import ensure_matrix
from .site import extract, head

TOPICS = {
    "the manifest": r"releases\.json|release manifest",
    "the candidate record": r"candidate record",
    "the profile": r"docs-matrix\.json|site profile",
    "the stamp": r"candidate\.json|stamp",
    "the archive layout": r"archive (layout|director)|archivePath|v1\.x/v1\.|<version>/",
    "immutability": r"immutab",
    "the guard": r"\bguard\b",
    "the deployment options": r"--line[\s\S]*--version[\s\S]*--candidate|--candidate[\s\S]*--version",
    "the dry run": r"--dry-run|dry run",
    "the withdrawal": r"--withdraw|withdraw",
    "the unlisting": r"--unlist|unlist",
    "the migration": r"--migrate|migration",
    "recovery": r"recover|repeat (the|it)|interrupted",
}


class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def page_text(path: Path) -> str:
    p = Text()
    p.feed(path.read_text(encoding="utf-8", errors="replace"))
    return " ".join(p.parts)


def named_commands(text: str) -> dict[str, set[str]]:
    return {"scripts": {m.rstrip(".,;:)`") for m in re.findall(r"scripts/[A-Za-z0-9_./-]+", text)},
            "maintain": set(re.findall(r"maintain\.sh\s+([a-z][a-z0-9-]+)", text)),
            "docs-matrix": {" ".join(m.split()[:2]) for m in re.findall(r"docs-matrix\s+((?:manifest|menu|nav|archive|preserve|site)\s+[a-z-]+|tree-digest|match)", text)}}


@journey("J-DM-13", ["DM-073", "DM-074", "DM-085", "DM-090", "DM-092"])
def j13(t: T):
    """J-DM-13 covers DM-073, DM-074, DM-085, DM-090, DM-092: documents, entry points and the lts/v0 port."""
    if not t.need_gate():
        return
    repo = t.tools.repo
    lts0 = t.tools.lts0_commit
    mx = ensure_matrix(t)
    if not t.check(mx is not None, "the matrix was built (the v1 site with its maintainer pages; the lts/v0 deploy ran against a schema version 2 manifest)", reqs=["DM-074", "DM-092"]):
        return
    ctx, state = mx
    docs = {}
    for rel in ("docs-site/README.md", "CONTRIBUTING.md"):
        p = repo / rel
        if p.is_file():
            docs[rel] = p.read_text(encoding="utf-8")
        else:
            t.missing(rel, reqs="DM-092")
    root = extract(state["snapshot"], head(state["snapshot"]), "v1.x/", ctx.work / "docs-root", drop_archives=True)
    pages = {p.relative_to(root).as_posix(): page_text(p) for p in sorted(root.rglob("*.html"))}
    maint = {k: v for k, v in pages.items() if "docs-deploy" in v}
    if not t.check(bool(maint), "the maintainer pages of the built v1 site document docs-deploy", reqs="DM-092"):
        maint = {}
    maint_text = "\n".join(maint.values())
    for label, topic in TOPICS.items():
        if "docs-site/README.md" in docs:
            t.check(bool(re.search(topic, docs["docs-site/README.md"], re.I)), f"docs-site/README.md describes {label}", reqs="DM-092")
        t.check(bool(re.search(topic, maint_text, re.I)), f"the maintainer pages describe {label}", reqs="DM-092")
    if "CONTRIBUTING.md" in docs:
        for word in ("docs-deploy", "docs-matrix", "--candidate"):
            t.check(word in docs["CONTRIBUTING.md"], f"CONTRIBUTING.md lists {word}", reqs="DM-092")
    # every command named exists
    maintain = (repo / "scripts" / "maintain.sh").read_text() if (repo / "scripts" / "maintain.sh").is_file() else ""
    iface_cmds = {" ".join(k.split()[:2]) if k.split()[0] in ("manifest", "menu", "nav", "archive", "preserve", "site") else k.split()[0] for k in t.c.interfaces["checker"]["commands"]}
    for name, text in (("docs-site/README.md", docs.get("docs-site/README.md", "")), ("CONTRIBUTING.md", docs.get("CONTRIBUTING.md", "")), ("the maintainer pages", maint_text)):
        found = named_commands(text)
        with t.case(name):
            t.eq(sorted(p for p in found["scripts"] if not (repo / p).exists() and "*" not in p and not p.endswith("/")), [], "every script path named exists in the checkout", reqs="DM-092")
            t.eq(sorted(c for c in found["maintain"] if not re.search(rf"^\s*{re.escape(c)}\)", maintain, re.M)), [], "every maintain.sh command named is a command of maintain.sh", reqs="DM-092")
            t.eq(sorted(found["docs-matrix"] - iface_cmds), [], "every docs-matrix command named is a command of interfaces.json checker", reqs="DM-092")
    # entry points
    with t.case("maintain.sh docs-deploy"):
        src = ctx.src1
        calls = ctx.env.hugo_calls()
        scratch = ctx.work / "no-remote.git"
        res = ctx.env.run(src, scratch, ["--line", "v1.x", "--version", "v1.9.0-alpha.1", "--yes"])
        t.check(res.exit == 2 and ctx.env.hugo_calls() == calls, "an alpha without --candidate is a usage error (exit 2) before any build", reqs=["DM-090", "DM-073"], result=res)
        res = ctx.env.run(src, scratch, ["--line", "v1.x", "--version", "v1.9.0-beta.1", "--yes"])
        t.check(res.exit == 2, "a beta without --candidate is a usage error (exit 2)", reqs="DM-090", result=res)
        res = ctx.env.run(src, scratch, ["--line", "v1.x", "--version", "v1.9.0-alpha.1", "--candidate", str(ctx.work / "absent.record.json"), "--yes"])
        t.check(res.exit not in (0, None) and not re.search(r"unknown (argument|option)", res.out + res.err, re.I) and ctx.env.hugo_calls() == calls,
                "--candidate is passed through (no unknown-option error) and an absent record fails before any build", reqs="DM-090", result=res)
    # the gate image and the absence of workflows
    cf = repo / "tools" / "docs-build" / "Containerfile"
    t.check(cf.is_file() and re.search(r"\bjq\b", cf.read_text()), "the Containerfile installs jq", reqs="DM-085")
    t.check((repo / "tools" / "docs-build" / "prime.sh").is_file(), "tools/docs-build/prime.sh exists", reqs="DM-085")
    t.check(not (repo / ".github" / "workflows").exists(), "no .github/workflows directory exists in the checkout", reqs="DM-073")
    tracked = M.git(["ls-files", ".github/workflows"], repo).stdout.decode().strip()
    t.eq(tracked, "", "no workflow file is tracked", reqs="DM-073")
    # lts/v0
    def show(path: str) -> str | None:
        cp = M.git(["show", f"{lts0}:{path}"], repo, check=False)
        return cp.stdout.decode() if cp.returncode == 0 else None
    with t.case(f"lts/v0 at {lts0[:12]}"):
        deploy = show("scripts/deploy-docs.sh")
        if t.check(deploy is not None, "scripts/deploy-docs.sh exists", reqs="DM-074"):
            for opt in ("--line", "--version", "--candidate", "--withdraw", "--unlist", "--migrate", "--dry-run", "--yes"):
                t.check(opt in deploy, f"the lts/v0 deploy script implements {opt}", reqs=["DM-074", "DM-078"])
            t.check("docs-matrix" in deploy, "the lts/v0 deploy script uses the checker", reqs="DM-074")
        t.check(show("scripts/docs-matrix") is not None, "scripts/docs-matrix exists on lts/v0", reqs="DM-074")
        t.check(show("docs-site/static/js/release-menu.js") is not None, "docs-site/static/js/release-menu.js exists", reqs=["DM-033", "DM-074"])
        prof = show("docs-site/docs-matrix.json")
        if t.check(prof is not None, "docs-site/docs-matrix.json exists", reqs="DM-074"):
            t.eq(json.loads(prof).get("line"), "v0.x", "its profile declares line v0.x", reqs=["DM-073", "DM-074"])
        wf = M.git(["ls-tree", "-r", "--name-only", lts0, "--", ".github/workflows"], repo).stdout.decode().strip()
        t.eq(wf, "", "no workflow file on lts/v0", reqs="DM-073")
