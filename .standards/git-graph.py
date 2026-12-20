#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 projectious.work
"""Render a Git repository's history, releases, and specifications as one HTML file.

The output is a single self-contained page (inline CSS and JavaScript, no
network requests) with three tabs: History (commit graph with filters and
multi-select), Releases (SemVer tags with CHANGELOG sections), and
Specifications (docs/specs/<slug>/vN/ with freeze tags). Python 3.11+
standard library only; git is called with argument lists, never a shell.
"""
from __future__ import annotations  # parses on Python < 3.10 to report the version

import argparse, base64, hashlib, html, json, os, re, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

__version__ = "1.0.0"
EXAMPLES = """\
examples:
  git-graph.py                          write ./git-graph.html for the current repo
  git-graph.py --repo ~/src/app -o app.html
  git-graph.py --branch main --branch lts/v1 --max-commits 2000
  git-graph.py --output - > graph.html  write the page to stdout
"""
NUM = r"(?:0|[1-9][0-9]*)"
PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = re.compile(rf"v({NUM})\.({NUM})\.({NUM})(?:-({PRE_ID}(?:\.{PRE_ID})*))?")  # fullmatch
SPEC_TAG = re.compile(r"^spec/([^/]+)/v(\d+)$")
SPEC_DIR = re.compile(r"^(docs/specs|spec)/([^/]+)/v(\d+)/")
CHERRY = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")
LTS = re.compile(r"(?:^|/)(lts/v\d+)$")
SPEC_FIELDS = ("slug", "version", "status", "kind", "basis", "supersedes")


class ToolError(Exception):
    """A runtime failure reported as cause, location, fix (exit code 1)."""

    def __init__(self, cause: str, location: str, fix: str) -> None:
        super().__init__(cause)
        self.cause, self.location, self.fix = cause, location, fix


def git(repo: str, *args: str, check: bool = True) -> str:
    """Run git with an argument list and return decoded stdout ('' on failure if not check)."""
    cmd = ["git", "-C", repo, "--no-pager", "-c", "core.quotepath=off",
           "-c", "log.showSignature=false", *args]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=600, check=False,
                           stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_OPTIONAL_LOCKS": "0",
                                "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError as err:
        raise ToolError("git is not installed or not on PATH", "executable 'git'",
                        "install git and retry") from err
    except subprocess.TimeoutExpired as err:
        raise ToolError("git timed out after 600 s", f"git {args[0]} in {repo}",
                        "narrow the history with --branch or --max-commits") from err
    if p.returncode != 0:
        if not check:
            return ""
        msg = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ToolError(msg[-1] if msg else f"git {args[0]} failed", f"repository {repo}",
                        "check that --repo is a readable git repository")
    return p.stdout.decode("utf-8", "replace")


def repo_name(repo: str) -> str:
    """Return the repository directory name (works for bare repositories too)."""
    top = git(repo, "rev-parse", "--show-toplevel", check=False).strip()
    if not top:
        top = git(repo, "rev-parse", "--absolute-git-dir").strip()
    return Path(top).name or top


FIELDS = 6  # hash, parents, author, date, subject, body


def load_commits(repo: str, branches: list[str], limit: int) -> list[dict]:
    """Read commits newest first in topological order.

    Every field ends in NUL, which git never prints inside a field, so free
    text such as commit bodies can never act as a delimiter.
    """
    fmt = "%H%x00%P%x00%an%x00%aI%x00%s%x00%B%x00"
    args = ["log", "--topo-order", "--parents", f"--format={fmt}", "-n", str(limit)]
    if branches:
        args += branches
    else:
        args.append("--all")
        if git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).strip():
            args.append("HEAD")
    try:
        out = git(repo, *args, "--")
    except ToolError as err:
        if not branches:
            raise
        raise ToolError(err.cause, "--branch " + " ".join(branches),
                        "check the --branch REF names, for example with "
                        "'git rev-parse --verify REF'") from err
    parts = out.split("\x00")
    commits = []
    for i in range(0, len(parts) - FIELDS + 1, FIELDS):
        f = parts[i:i + FIELDS]
        f[0] = f[0].lstrip("\n")
        found = CHERRY.findall(f[5])
        commits.append({"h": f[0], "p": f[1].split(), "a": f[2], "d": f[3], "s": f[4],
                        "m": f[5].strip(), "r": [], "cp": found[-1] if found else None})
    return commits


def load_refs(repo: str) -> list[dict]:
    """Return branches, remote branches, and tags with the commit they name."""
    fmt = "%(refname)%00%(objectname)%00%(*objectname)%00%(objecttype)%00%(creatordate:iso-strict)"
    refs = []
    for line in git(repo, "for-each-ref", f"--format={fmt}",
                    "refs/heads", "refs/remotes", "refs/tags").splitlines():
        name, obj, peeled, otype, date = (line.split("\x00") + [""] * 5)[:5]
        if name.endswith("/HEAD"):
            continue
        for prefix, kind in (("refs/heads/", "branch"), ("refs/remotes/", "remote"),
                             ("refs/tags/", "tag")):
            if name.startswith(prefix):
                refs.append({"n": name[len(prefix):], "k": kind, "h": peeled or obj,
                             "ann": otype == "tag", "d": date})
    return refs


def layout(commits: list[dict]) -> int:
    """Assign lanes and edges to each commit (newest first); return the lane count.

    Each commit gets g = [lane, color, ins, passes, outs]: ins are edges from
    the row top into the commit, passes are lanes running straight through, and
    outs are edges from the commit to the row bottom (toward its parents).
    """
    known = {c["h"] for c in commits}
    lanes: list[tuple[str, int] | None] = []
    ncolor = widest = 0

    def free() -> int:
        for i, v in enumerate(lanes):
            if v is None:
                return i
        lanes.append(None)
        return len(lanes) - 1

    for c in commits:
        mine = [i for i, v in enumerate(lanes) if v and v[0] == c["h"]]
        if mine:
            lane, color = mine[0], lanes[mine[0]][1]
        else:
            lane, color = free(), ncolor % 8
            ncolor += 1
        ins = [[i, lane, lanes[i][1]] for i in mine]
        passes = [[i, v[1]] for i, v in enumerate(lanes) if v and v[0] != c["h"]]
        for i in mine:
            lanes[i] = None
        outs = []
        for k, p in enumerate(x for x in c["p"] if x in known):
            ex = next((i for i, v in enumerate(lanes) if v and v[0] == p), None)
            if ex is not None:
                outs.append([lane, ex, lanes[ex][1]])
            elif k == 0:
                lanes[lane] = (p, color)
                outs.append([lane, lane, color])
            else:
                j = free()
                lanes[j] = (p, ncolor % 8)
                outs.append([lane, j, ncolor % 8])
                ncolor += 1
        while lanes and lanes[-1] is None:
            lanes.pop()
        used = [lane, *(e[0] for e in ins), *(e[1] for e in outs), *(e[0] for e in passes)]
        widest = max(widest, max(used) + 1)
        c["g"] = [lane, color, ins, passes, outs]
    return widest


def reachable(start: str, parents: dict[str, list[str]]) -> set[str]:
    """Return all commits reachable from start (inclusive) within the loaded set."""
    seen: set[str] = set()
    stack = [start] if start in parents else []
    while stack:
        h = stack.pop()
        if h not in seen:
            seen.add(h)
            stack.extend(p for p in parents[h] if p in parents)
    return seen


def changelog_section(repo: str, tag: str, version: str) -> str:
    """Return the '## [version]' section of CHANGELOG.md at tag, or ''."""
    text = git(repo, "show", f"refs/tags/{tag}:CHANGELOG.md", check=False)
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.M | re.S)
    return m.group(0).strip() if m else ""


def build_releases(repo: str, refs: list[dict], commits: list[dict]) -> list[dict]:
    """List SemVer tags newest first with line (main or lts/vN) and changelog text."""
    parents = {c["h"]: c["p"] for c in commits}
    tips = {r["n"]: r["h"] for r in refs if r["k"] != "tag"}
    base = next((tips[n] for n in ("main", "master", "origin/main", "origin/master")
                 if n in tips), None)
    main_set = reachable(base, parents) if base else set()
    lts_sets = sorted((m.group(1), reachable(h, parents)) for n, h in tips.items()
                      if (m := LTS.search(n)))
    out = []
    for r in refs:
        m = SEMVER.fullmatch(r["n"]) if r["k"] == "tag" else None
        if not m:
            continue
        line = "main" if r["h"] in main_set else next(
            (n for n, s in lts_sets if r["h"] in s), "unknown")
        ver = r["n"][1:]
        key = (int(m.group(1)), int(m.group(2)), int(m.group(3)),
               0 if m.group(4) else 1, prerelease_key(m.group(4)))
        out.append({"v": ver, "tag": r["n"], "ann": r["ann"], "pre": bool(m.group(4)),
                    "d": r["d"], "h": r["h"], "line": line,
                    "log": changelog_section(repo, r["n"], ver), "key": key})
    out.sort(key=lambda x: x["key"], reverse=True)
    for o in out:
        del o["key"]
    return out


def prerelease_key(pre: str | None) -> tuple:
    """SemVer 2.0.0 precedence of a pre-release: numeric identifiers compare
    as numbers and sort before alphanumeric ones; a longer list wins a tie."""
    if not pre:
        return ()
    return tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split("."))


def fmt_field(v: object) -> str:
    """Render a TOML value as display text."""
    if v is None:
        return ""
    return ", ".join(map(str, v)) if isinstance(v, list) else str(v)


def build_specs(repo: str, refs: list[dict]) -> dict:
    """Collect spec versions at HEAD (SPEC.toml) and their freeze tags."""
    tags = {}
    for r in refs:
        m = SPEC_TAG.match(r["n"]) if r["k"] == "tag" else None
        if m:
            tags[(m.group(1), int(m.group(2)))] = r
    try:
        import tomllib
    except ImportError as err:
        raise ToolError(f"Python {sys.version.split()[0]} has no tomllib; "
                        "git-graph.py needs Python 3.11 or later",
                        "interpreter " + sys.executable,
                        "run it with python3.11 or newer") from err
    dirs: dict[tuple[str, int], str] = {}
    for path in git(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD", check=False).split("\x00"):
        m = SPEC_DIR.match(path)
        if m:
            dirs.setdefault((m.group(2), int(m.group(3))), f"{m.group(1)}/{m.group(2)}/v{m.group(3)}")
    groups: dict[str, dict] = {}
    for (slug, n), path in sorted(dirs.items()):
        notes: list[str] = []
        meta: dict = {}
        raw = git(repo, "show", f"HEAD:{path}/SPEC.toml", check=False)
        if not raw:
            notes.append("SPEC.toml missing or empty")
        else:
            try:
                meta = tomllib.loads(raw)
            except tomllib.TOMLDecodeError as err:
                notes.append(f"invalid SPEC.toml: {err}")
            if meta.get("slug") not in (None, slug):
                notes.append(f"slug field '{meta.get('slug')}' differs from directory")
        row = {f: fmt_field(meta.get(f)) for f in SPEC_FIELDS}
        t = tags.pop((slug, n), None)
        row.update({"n": n, "path": path, "notes": notes, "tag": t["n"] if t else "",
                    "tagDate": t["d"] if t else "", "tagCommit": t["h"] if t else ""})
        g = groups.setdefault(slug, {"slug": slug, "kind": "", "versions": []})
        g["kind"] = g["kind"] or row["kind"]
        g["versions"].append(row)
    orphans = [{"tag": t["n"], "d": t["d"], "h": t["h"]} for _, t in sorted(tags.items())]
    return {"groups": list(groups.values()), "orphans": orphans}


def collect(repo: str, branches: list[str], limit: int) -> dict:
    """Gather all repository data embedded in the page."""
    if not git(repo, "rev-parse", "--git-dir", check=False).strip():
        raise ToolError("not a git repository", f"path {repo}",
                        "pass --repo PATH to a repository, or run inside one")
    commits = load_commits(repo, branches, limit)
    if not commits:
        raise ToolError("repository has no commits to show", f"repository {repo}",
                        "make a commit, or choose refs that exist with --branch")
    width = layout(commits)
    idx = {c["h"]: c for c in commits}
    refs = load_refs(repo)
    head = git(repo, "rev-parse", "HEAD", check=False).strip()
    branch = git(repo, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
    for r in refs:
        if r["h"] in idx:
            idx[r["h"]]["r"].append([r["k"], r["n"]])
    if head in idx:
        idx[head]["r"].insert(0, ["head", f"HEAD -> {branch}" if branch else "HEAD"])
    return {
        "repo": repo_name(repo), "head": head, "headRef": branch, "width": width,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "commits": commits, "refs": [r for r in refs if r["h"] in idx],
        "releases": build_releases(repo, refs, commits), "specs": build_specs(repo, refs),
        "authors": len({c["a"] for c in commits}),
    }


def embed_json(data: object) -> str:
    """Serialize data so it cannot terminate or alter the surrounding script element."""
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for ch, esc in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"),
                    (" ", "\\u2028"), (" ", "\\u2029")):
        s = s.replace(ch, esc)
    return s


def sha256_b64(text: str) -> str:
    """Return the CSP hash source for an inline block."""
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def render(data: dict) -> str:
    """Build the complete HTML document."""
    csp = ("default-src 'none'; script-src " + sha256_b64(JS) + "; style-src "
           + sha256_b64(CSS) + "; base-uri 'none'; form-action 'none'")
    parts = {"__TITLE__": html.escape(f"Git graph - {data['repo']}"),
             "__CSP__": html.escape(csp, quote=True), "__CSS__": CSS, "__JS__": JS,
             "__DATA__": embed_json(data)}
    return re.sub("__(?:TITLE|CSP|CSS|JS|DATA)__", lambda m: parts[m.group(0)], TEMPLATE)


class Parser(argparse.ArgumentParser):
    """Argument parser whose errors state cause, location, and fix; exit code 2."""

    def error(self, message: str):  # argparse API; always exits with 2
        self.print_usage(sys.stderr)
        sys.stderr.write(f"git-graph: error: {message}\n  location: command line\n"
                         "  fix: run with --help for options and examples\n")
        sys.exit(2)


def positive(s: str) -> int:
    """argparse type: integer >= 1."""
    try:
        n = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{s}' is not an integer") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"{s} is not >= 1")
    return n


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; returns the exit code."""
    ap = Parser(prog="git-graph.py", formatter_class=argparse.RawDescriptionHelpFormatter,
                usage="git-graph.py [--repo PATH] [--output FILE|-] [--max-commits N] "
                      "[--all | --branch REF ...]",
                description=EXAMPLES + "\nWrite one self-contained HTML history view of a git repository.")
    ap.add_argument("-r", "--repo", default=".", metavar="PATH", help="repository path (default: .)")
    ap.add_argument("-o", "--output", default="git-graph.html", metavar="FILE",
                    help="output file, or - for stdout (default: git-graph.html)")
    ap.add_argument("-n", "--max-commits", type=positive, default=50000, metavar="N",
                    help="newest commits to include (default: 50000)")
    sel = ap.add_mutually_exclusive_group()
    sel.add_argument("-a", "--all", action="store_true", help="include every ref (default)")
    sel.add_argument("-b", "--branch", action="append", default=[], metavar="REF",
                     help="include only this ref; repeatable")
    ap.add_argument("--version", action="version", version=f"git-graph.py {__version__}")
    args = ap.parse_args(argv)
    if sys.version_info < (3, 11):
        sys.stderr.write(f"git-graph: error: Python {sys.version.split()[0]} is too old; "
                         "git-graph.py needs Python 3.11 or later\n"
                         f"  location: interpreter {sys.executable}\n"
                         "  fix: run it with python3.11 or newer\n")
        return 1
    for b in args.branch:
        if b.startswith("-"):
            ap.error(f"ref '{b}' must not start with '-'")
    try:
        page = render(collect(args.repo, args.branch, args.max_commits))
        if args.output == "-":
            sys.stdout.buffer.write(page.encode())
        else:
            try:
                Path(args.output).write_text(page, encoding="utf-8")
            except OSError as err:
                raise ToolError(f"cannot write output: {err.strerror}", args.output,
                                "choose a writable path with --output") from err
    except ToolError as err:
        sys.stderr.write(f"git-graph: error: {err.cause}\n  location: {err.location}\n  fix: {err.fix}\n")
        return 1
    return 0


CSS = r"""
:root{--bg:#fff;--fg:#1a1a1a;--mut:#505050;--bd:#c8c8c8;--sel:#dbe9ff;--hov:#f2f2f2;--focus:#0050c8;
--l0:#0b6bcb;--l1:#c2410c;--l2:#15803d;--l3:#7e22ce;--l4:#b91c1c;--l5:#0e7490;--l6:#8a5a00;--l7:#be185d;--gw:60px}
@media (prefers-color-scheme:dark){:root{--bg:#14161a;--fg:#ececec;--mut:#b4b4b4;--bd:#454a52;--sel:#1f3a5f;--hov:#1e2127;--focus:#79b8ff;
--l0:#6cb6ff;--l1:#ffa657;--l2:#56d364;--l3:#d2a8ff;--l4:#ff7b72;--l5:#39c5cf;--l6:#e3b341;--l7:#ff8ec7}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
header,main{padding:8px 16px}
h1{font-size:1.2rem;margin:.2rem 0}
.meta{color:var(--mut);margin:0;overflow-wrap:anywhere}
:focus-visible{outline:3px solid var(--focus);outline-offset:1px}
[role=tablist]{display:flex;gap:4px;border-bottom:1px solid var(--bd);padding:0 16px;flex-wrap:wrap}
[role=tab]{background:none;color:var(--fg);border:1px solid transparent;border-bottom:3px solid transparent;padding:6px 14px;font:inherit;cursor:pointer}
[role=tab][aria-selected=true]{border-bottom-color:var(--focus);font-weight:700}
.filters{display:flex;gap:8px 12px;flex-wrap:wrap;align-items:end;margin:8px 0}
.filters label{display:flex;flex-direction:column;font-size:12px;color:var(--mut)}
input,select,button{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--bd);padding:3px 6px;border-radius:3px}
button{cursor:pointer}
.legend{color:var(--mut);font-size:12px;margin:4px 0}
.row{display:grid;grid-template-columns:var(--gw) 4.5rem minmax(0,1fr) 9rem 6.5rem;align-items:center;min-height:24px;border-bottom:1px solid transparent;cursor:pointer}
.row:hover{background:var(--hov)}
.row[aria-selected=true]{background:var(--sel);border-bottom-color:var(--bd)}
.head{font-weight:700;color:var(--mut);cursor:default;border-bottom:1px solid var(--bd)}
.head:hover{background:none}
.row>div{padding:0 6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.row>.g{padding:0}
.hash{font-family:ui-monospace,monospace}
.badge{border:1px solid var(--fg);border-radius:3px;padding:0 4px;margin-right:4px;font-size:12px}
.badge.tag{border-radius:9px}.badge.remote{border-style:dashed}.badge.head{font-weight:700;border-width:2px}
.detail{display:block;padding:6px 12px 10px calc(var(--gw) + 6px);border-bottom:1px solid var(--bd);background:var(--hov);cursor:default}
.detail dl{display:grid;grid-template-columns:8rem 1fr;gap:2px 8px;margin:0}
.detail dt{color:var(--mut)}.detail dd{margin:0;overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:4px 0;font-family:ui-monospace,monospace}
table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid var(--bd);padding:4px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
.e{fill:none;stroke-width:2}.n{stroke:var(--fg);stroke-width:1}
.e.c0{stroke:var(--l0)}.e.c1{stroke:var(--l1)}.e.c2{stroke:var(--l2)}.e.c3{stroke:var(--l3)}
.e.c4{stroke:var(--l4)}.e.c5{stroke:var(--l5)}.e.c6{stroke:var(--l6)}.e.c7{stroke:var(--l7)}
.n.c0{fill:var(--l0)}.n.c1{fill:var(--l1)}.n.c2{fill:var(--l2)}.n.c3{fill:var(--l3)}
.n.c4{fill:var(--l4)}.n.c5{fill:var(--l5)}.n.c6{fill:var(--l6)}.n.c7{fill:var(--l7)}
.n.ring{fill:var(--bg);stroke-width:2}
.n.ring.c0{stroke:var(--l0)}.n.ring.c1{stroke:var(--l1)}.n.ring.c2{stroke:var(--l2)}.n.ring.c3{stroke:var(--l3)}
.n.ring.c4{stroke:var(--l4)}.n.ring.c5{stroke:var(--l5)}.n.ring.c6{stroke:var(--l6)}.n.ring.c7{stroke:var(--l7)}
@media (max-width:760px){.row{grid-template-columns:var(--gw) 4.5rem minmax(0,1fr) 6rem}.row>.a{display:none}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
"""

JS = r"""
"use strict";
const D = JSON.parse(document.getElementById("data").textContent);
const NS = "http://www.w3.org/2000/svg", BATCH = 400, RH = 24, LW = 14;
const $ = (id) => document.getElementById(id);
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
  }
  e.append(...kids.filter((x) => x != null));
  return e;
}
function sv(tag, attrs) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
}
const C = D.commits, byHash = new Map(C.map((c, i) => [c.h, i]));
C.forEach((c) => {
  c.pi = c.p.map((x) => byHash.get(x)).filter((x) => x !== undefined);
  const m = /^([A-Za-z]+)(\([^)]*\))?!?:/.exec(c.s);
  c.t = m ? m[1].toLowerCase() : "";
  c.q = (c.s + "\n" + c.m + "\n" + c.h + "\n" + c.a).toLowerCase();
});
const fmtDate = (d) => (d || "").slice(0, 10);
const refsText = (c) => (c.r.length ? " [" + c.r.map((r) => r[1]).join(", ") + "]" : "");
const rowText = (c) => `${c.h.slice(0, 7)} ${fmtDate(c.d)} ${c.a} ${c.s}${refsText(c)}`;

/* header */
$("title").textContent = D.repo;
$("meta").textContent = `Generated ${D.generated}. HEAD ${D.head.slice(0, 7)}${D.headRef ? " (" + D.headRef + ")" : " (detached)"}. ` +
  `${C.length} commits, ${D.authors} authors, ${D.refs.length} refs, ${D.releases.length} releases, ${D.specs.groups.length} specifications.`;

/* tabs */
const tabs = [...document.querySelectorAll("[role=tab]")];
function selectTab(t, focus) {
  tabs.forEach((x) => {
    const on = x === t;
    x.setAttribute("aria-selected", on);
    x.tabIndex = on ? 0 : -1;
    $(x.getAttribute("aria-controls")).hidden = !on;
  });
  if (focus) t.focus();
}
tabs.forEach((t, i) => {
  t.addEventListener("click", () => selectTab(t, false));
  t.addEventListener("keydown", (e) => {
    const k = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (k === undefined) return;
    e.preventDefault();
    selectTab(tabs[(k + tabs.length) % tabs.length], true);
  });
});

/* history state */
const f = { q: "", author: "", ref: "", from: "", to: "", type: "" };
let vis = [], shown = BATCH, anchor = null, focusI = null;
const sel = new Set(), open = new Set(), rowEls = new Map(), body = $("rows");
const filtered = () => Object.values(f).some((v) => v);

function reachOf(name) {
  const seen = new Set(), st = D.refs.filter((r) => r.n === name).map((r) => byHash.get(r.h)).filter((x) => x !== undefined);
  while (st.length) { const i = st.pop(); if (!seen.has(i)) { seen.add(i); st.push(...C[i].pi); } }
  return seen;
}
function applyFilters() {
  const q = f.q.toLowerCase(), reach = f.ref ? reachOf(f.ref) : null;
  vis = [];
  for (let i = 0; i < C.length; i++) {
    const c = C[i], day = fmtDate(c.d);
    if (reach && !reach.has(i)) continue;
    if (f.author && c.a !== f.author) continue;
    if (f.type && c.t !== f.type) continue;
    if (f.from && day < f.from) continue;
    if (f.to && day > f.to) continue;
    if (q && !c.q.includes(q)) continue;
    vis.push(i);
  }
  const keep = new Set(vis);
  for (const i of [...sel]) if (!keep.has(i)) sel.delete(i);
  if (anchor !== null && !keep.has(anchor)) anchor = null;
  shown = BATCH;
  renderRows();
}

function node(c) {
  const cls = "n c" + c.g[1], y = RH / 2, cx = 7 + c.g[0] * LW;
  if (c.p.length === 0) return sv("polygon", { class: cls, points: `${cx},${y - 5} ${cx + 5},${y + 4} ${cx - 5},${y + 4}` });
  if (c.p.length > 1) return sv("polygon", { class: cls, points: `${cx},${y - 5} ${cx + 5},${y} ${cx},${y + 5} ${cx - 5},${y}` });
  return sv("circle", { class: c.cp ? cls + " ring" : cls, cx, cy: y, r: 4 });
}
function graphSvg(c) {
  const w = Math.min(D.width, 30) * LW + 6, [lane, , ins, passes, outs] = c.g, X = (l) => 7 + l * LW, y = RH / 2;
  const s = sv("svg", { width: w, height: RH, viewBox: `0 0 ${w} ${RH}`, role: "img" });
  const kind = c.p.length === 0 ? "root commit" : c.p.length > 1 ? "merge commit" : c.cp ? "cherry-picked commit" : "commit";
  const title = sv("title", {});
  title.textContent = `${kind}, lane ${lane + 1}`;
  s.append(title);
  if (!filtered()) {
    const line = (x1, y1, x2, y2, col) => sv("path", { class: "e c" + col, d: x1 === x2 ? `M${x1} ${y1}V${y2}` : `M${x1} ${y1}C${x1} ${(y1 + y2) / 2} ${x2} ${(y1 + y2) / 2} ${x2} ${y2}` });
    passes.forEach(([l, col]) => s.append(line(X(l), 0, X(l), RH, col)));
    ins.forEach(([a, b, col]) => s.append(line(X(a), 0, X(b), y, col)));
    outs.forEach(([a, b, col]) => s.append(line(X(a), y, X(b), RH, col)));
  }
  s.append(node(c));
  return s;
}
function detailEl(i) {
  const c = C[i], dl = h("dl");
  const add = (k, v) => dl.append(h("dt", {}, k), h("dd", {}, v));
  add("Commit", c.h);
  add("Parents", c.p.length ? c.p.join(" ") : "none (root commit)");
  add("Author", c.a);
  add("Date", c.d);
  if (c.r.length) add("Refs", c.r.map((r) => r[1]).join(", "));
  if (c.cp) {
    const j = byHash.get(c.cp);
    add("Cherry-picked from", j === undefined ? c.cp + " (not in this view)" :
      h("button", { type: "button", onclick: () => goTo(j) }, c.cp.slice(0, 7) + " " + C[j].s));
  }
  add("Message", h("pre", {}, c.m));
  return h("div", { class: "row detail", role: "row", "data-d": i }, h("div", { role: "gridcell" }, dl));
}
function rowEl(i) {
  const c = C[i], gw = h("div", { class: "g", role: "gridcell" }, graphSvg(c));
  const subj = h("div", { role: "gridcell", title: c.s }, ...c.r.map((r) => h("span", { class: "badge " + r[0] }, (r[0] === "tag" ? "tag: " : "") + r[1])), c.s);
  const r = h("div", { class: "row", role: "row", "aria-selected": sel.has(i), tabindex: i === focusI ? 0 : -1, "data-i": i },
    gw, h("div", { class: "hash", role: "gridcell" }, c.h.slice(0, 7)), subj,
    h("div", { class: "a", role: "gridcell", title: c.a }, c.a), h("div", { role: "gridcell" }, fmtDate(c.d)));
  r.addEventListener("click", (e) => onClick(e, i));
  rowEls.set(i, r);
  return r;
}
function summary() {
  $("count").textContent = `Showing ${Math.min(shown, vis.length)} of ${vis.length} matching commits (${C.length} total). ${sel.size} selected.`;
}
function renderRows() {
  body.replaceChildren(); rowEls.clear();
  document.documentElement.style.setProperty("--gw", Math.min(D.width, 30) * LW + 6 + "px");
  if (focusI === null || !vis.includes(focusI)) focusI = vis.length ? vis[0] : null;
  const frag = document.createDocumentFragment();
  for (const i of vis.slice(0, shown)) {
    frag.append(rowEl(i));
    if (open.has(i)) frag.append(detailEl(i));
  }
  body.append(frag);
  $("more").hidden = shown >= vis.length;
  $("graphnote").hidden = !filtered();
  summary();
}
function paintSel() {
  rowEls.forEach((r, i) => r.setAttribute("aria-selected", sel.has(i)));
  summary();
}
function toggleDetail(i) {
  const r = rowEls.get(i);
  if (open.has(i)) { open.delete(i); if (r.nextSibling && r.nextSibling.dataset.d === String(i)) r.nextSibling.remove(); }
  else { open.add(i); r.after(detailEl(i)); }
}
function range(a, b) {
  const x = vis.indexOf(a), y = vis.indexOf(b);
  return vis.slice(Math.min(x, y), Math.max(x, y) + 1);
}
function setFocus(i) {
  const old = rowEls.get(focusI);
  if (old) old.tabIndex = -1;
  focusI = i;
  const r = rowEls.get(i);
  if (r) { r.tabIndex = 0; r.focus(); }
}
function onClick(e, i) {
  if (e.target.closest(".detail")) return;
  if (e.shiftKey && anchor !== null && vis.includes(anchor)) {
    if (!(e.ctrlKey || e.metaKey)) sel.clear();
    range(anchor, i).forEach((j) => sel.add(j));
  } else if (e.ctrlKey || e.metaKey) {
    if (sel.has(i)) sel.delete(i); else sel.add(i);
    anchor = i;
  } else {
    sel.clear(); sel.add(i); anchor = i; toggleDetail(i);
  }
  paintSel(); setFocus(i);
}
body.addEventListener("keydown", (e) => {
  if (focusI === null || e.target.tagName === "BUTTON") return;
  const pos = vis.indexOf(focusI), key = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
  const move = { arrowdown: pos + 1, arrowup: pos - 1, home: 0, end: vis.length - 1 }[key];
  if (move !== undefined) {
    e.preventDefault();
    const to = Math.max(0, Math.min(vis.length - 1, move));
    while (to >= shown && shown < vis.length) { shown += BATCH; renderRows(); }
    if (e.shiftKey) { if (anchor === null || !vis.includes(anchor)) anchor = focusI; sel.clear(); range(anchor, vis[to]).forEach((j) => sel.add(j)); paintSel(); }
    setFocus(vis[to]);
  } else if (key === " ") {
    e.preventDefault();
    if (sel.has(focusI)) sel.delete(focusI); else sel.add(focusI);
    anchor = focusI; paintSel();
  } else if (key === "enter") {
    e.preventDefault(); toggleDetail(focusI);
  } else if (mod && key === "a") {
    e.preventDefault(); vis.forEach((j) => sel.add(j)); paintSel();
  } else if (mod && key === "c" && sel.size) {
    e.preventDefault(); copySelected();
  }
});
function goTo(j) {
  if (!vis.includes(j)) { Object.keys(f).forEach((k) => (f[k] = "")); syncInputs(); applyFilters(); }
  while (vis.indexOf(j) >= shown) shown += BATCH;
  renderRows(); setFocus(j); rowEls.get(j).scrollIntoView({ block: "center" });
}
function say(msg) { $("status").textContent = msg; }
function copySelected() {
  const text = [...sel].sort((a, b) => a - b).map((i) => rowText(C[i])).join("\n");
  if (!text) { say("Nothing selected."); return; }
  const fallback = () => {
    const ta = h("textarea", { "aria-hidden": "true", readonly: "" });
    ta.value = text; document.body.append(ta); ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
    ta.remove(); say(ok ? `Copied ${sel.size} rows.` : "Copy failed; select the text manually.");
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => say(`Copied ${sel.size} rows.`), fallback);
  } else fallback();
}

/* filters */
const inputs = {};
function field(key, label, el) {
  inputs[key] = el;
  const live = el.tagName === "INPUT" && el.type === "search";
  let timer;
  el.addEventListener(live ? "input" : "change", () => {
    clearTimeout(timer);
    timer = setTimeout(() => { f[key] = el.value; applyFilters(); }, live ? 150 : 0);
  });
  return h("label", {}, label, el);
}
function syncInputs() { for (const k in inputs) inputs[k].value = f[k]; }
function choice(items) {
  const s = h("select", {}, h("option", { value: "" }, "All"));
  items.forEach((v) => s.append(h("option", { value: v }, v)));
  return s;
}
const uniq = (xs) => [...new Set(xs)].sort();
$("filters").append(
  field("q", "Search subject, body, hash", h("input", { type: "search", size: 24 })),
  field("author", "Author", choice(uniq(C.map((c) => c.a)))),
  field("ref", "Branch or tag", choice(uniq(D.refs.map((r) => r.n)))),
  field("type", "Commit type", choice(uniq(C.map((c) => c.t).filter(Boolean)))),
  field("from", "From date", h("input", { type: "date" })),
  field("to", "To date", h("input", { type: "date" })),
  h("button", { type: "button", onclick: () => { Object.keys(f).forEach((k) => (f[k] = "")); syncInputs(); applyFilters(); } }, "Clear filters"),
  h("button", { type: "button", onclick: copySelected }, "Copy as text"));
$("more").addEventListener("click", () => { shown += BATCH * 2; renderRows(); });

/* releases and specifications */
const td = (...k) => h("td", {}, ...k);
function table(heads, rows) {
  return h("table", {}, h("thead", {}, h("tr", {}, ...heads.map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, ...rows));
}
const short = (x) => (x ? x.slice(0, 7) : "");
$("releases").append(D.releases.length ? table(["Version", "Date", "Commit", "Line", "Type", "Changelog"], D.releases.map((r) => h("tr", {},
  td(r.tag + (r.ann ? " (annotated)" : "")), td(fmtDate(r.d)), td(short(r.h)), td(r.line), td(r.pre ? "pre-release" : "stable"),
  td(r.log ? h("details", {}, h("summary", {}, "Show section"), h("pre", {}, r.log)) : "no CHANGELOG section")))) : h("p", {}, "No SemVer tags (vMAJOR.MINOR.PATCH) found."));
const sp = $("specs");
if (!D.specs.groups.length) sp.append(h("p", {}, "No specification directories (docs/specs/<slug>/vN/ or spec/<slug>/vN/) at HEAD."));
else {
  const rows = [];
  D.specs.groups.forEach((g) => {
    rows.push(h("tr", {}, h("th", { scope: "colgroup", colspan: 8 }, `${g.slug}${g.kind ? " (kind: " + g.kind + ")" : ""}`)));
    g.versions.forEach((v) => rows.push(h("tr", {}, td("v" + v.n), td(v.status), td(v.kind), td(v.basis), td(v.supersedes),
      td(v.tag || "not frozen"), td(fmtDate(v.tagDate)), td(v.notes.length ? "Note: " + v.notes.join("; ") : v.path))));
  });
  sp.append(table(["Version", "Status", "Kind", "Basis", "Supersedes", "Freeze tag", "Freeze date", "Path or note"], rows));
}
if (D.specs.orphans.length) {
  sp.append(h("h2", {}, "Spec tags without a directory at HEAD"),
    table(["Tag", "Date", "Commit"], D.specs.orphans.map((o) => h("tr", {}, td(o.tag), td(fmtDate(o.d)), td(short(o.h))))));
}
applyFilters();
"""

TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="__CSP__">
<meta name="color-scheme" content="light dark">
<title>__TITLE__</title>
<style>__CSS__</style>
</head>
<body>
<header>
<h1 id="title"></h1>
<p class="meta" id="meta"></p>
</header>
<div role="tablist" aria-label="Views">
<button role="tab" id="t-hist" aria-controls="p-hist" aria-selected="true">History</button>
<button role="tab" id="t-rel" aria-controls="p-rel" aria-selected="false" tabindex="-1">Releases</button>
<button role="tab" id="t-spec" aria-controls="p-spec" aria-selected="false" tabindex="-1">Specifications</button>
</div>
<main>
<noscript><p>This page needs JavaScript to show the repository data.</p></noscript>
<section role="tabpanel" id="p-hist" aria-labelledby="t-hist">
<div class="filters" id="filters" role="search" aria-label="Filter commits"></div>
<p class="legend">Newest commits at the top. Node shapes: circle = commit, diamond = merge, triangle = root commit, ring = cherry-pick. Click selects and expands; Ctrl/Cmd-click toggles; Shift-click selects a range; arrow keys move, Shift+arrows extend, Space toggles, Enter expands, Ctrl/Cmd+C copies.</p>
<p class="legend" id="graphnote" hidden>Filters are active: graph lines are hidden, only nodes are shown.</p>
<p class="legend" id="count"></p>
<p class="legend" id="status" role="status"></p>
<div id="grid" role="grid" aria-label="Commit history" aria-multiselectable="true">
<div class="row head" role="row"><div role="columnheader">Graph</div><div role="columnheader">Hash</div><div role="columnheader">Subject</div><div role="columnheader" class="a">Author</div><div role="columnheader">Date</div></div>
<div id="rows" role="rowgroup"></div>
</div>
<p><button type="button" id="more">Show more commits</button></p>
</section>
<section role="tabpanel" id="p-rel" aria-labelledby="t-rel" hidden><div id="releases"></div></section>
<section role="tabpanel" id="p-spec" aria-labelledby="t-spec" hidden><div id="specs"></div></section>
</main>
<script id="data" type="application/json">__DATA__</script>
<script>__JS__</script>
</body>
</html>
"""

if __name__ == "__main__":
    sys.exit(main())
