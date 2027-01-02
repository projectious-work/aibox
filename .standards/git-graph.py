#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 projectious.work
"""Render a Git repository's history, releases, and specifications as one HTML file.

The output is a single self-contained page (inline CSS and JavaScript, no
network requests) with three tabs: History (commit graph with filters and
multi-select), Releases (SemVer tags with CHANGELOG sections), and
Specifications (docs/specs/<slug>/vN/ with freeze tags). Python 3.11+
standard library only; git is called with argument lists, never a shell.

The look comes from a theme (UID-044): the file that theme.file names in the
standards.toml of the repository, else the neutral theme beside this script.
standards.py, in the same directory, reads and checks it.

A squash merge is linked to the commits of its pull request when these were
fetched before (refs/pull/<n>/head); the tool itself never fetches.
"""
from __future__ import annotations  # parses on Python < 3.10 to report the version

import argparse, base64, hashlib, html, importlib.util, json, os, re, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

__version__ = "1.2.0"
EXAMPLES = """\
examples:
  git-graph.py                          write ./git-graph.html for the current repo
  git-graph.py --repo ~/src/app -o app.html
  git-graph.py --branch main --branch lts/v1 --max-commits 2000
  git-graph.py --output - > graph.html  write the page to stdout

to show the commits behind squash merges, fetch them once before:
  git fetch origin '+refs/pull/*/head:refs/pull/*/head'
"""
NUM = r"(?:0|[1-9][0-9]*)"
PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = re.compile(rf"v({NUM})\.({NUM})\.({NUM})(?:-({PRE_ID}(?:\.{PRE_ID})*))?")  # fullmatch
SPEC_TAG = re.compile(r"^spec/([^/]+)/v(\d+)$")
SPEC_DIR = re.compile(r"^(docs/specs|spec)/([^/]+)/v(\d+)/")
CHERRY = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")
LTS = re.compile(r"(?:^|/)(lts/v\d+)$")
PULL_REF = re.compile(r"refs/pull/([1-9][0-9]{0,8})/head")  # fullmatch
PULL_TITLE = re.compile(r"\(#([1-9][0-9]{0,8})\)$")
MAIN, OTHER = 0, 1  # lane colors: the main line, and every other one
DASHED = 8  # added to a lane color for the line from a squash merge to its branch
MAIN_NAMES = ("main", "master", "origin/main", "origin/master")
SPEC_FIELDS = ("slug", "version", "status", "kind", "basis", "supersedes")


class ToolError(Exception):
    """A runtime failure reported as cause, location, fix (exit code 1)."""

    def __init__(self, cause: str, location: str, fix: str) -> None:
        super().__init__(cause)
        self.cause, self.location, self.fix = cause, location, fix


def printable(text: str) -> str:
    """Escape what a terminal could take for a command; the text can come from the repository."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode()
                   for c in text)


def git(repo: str, *args: str, check: bool = True, lines: list[str] | None = None) -> str:
    """Run git with an argument list, lines as its input, and return decoded stdout
    ('' on failure if not check)."""
    cmd = ["git", "-C", repo, "--no-pager", "-c", "core.quotepath=off",
           "-c", "log.showSignature=false", *args]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=600, check=False,
                           input="".join(f"{x}\n" for x in lines or []).encode(),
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


FIELDS = 7  # hash, parents, author, date, commit time, subject, body


def load_commits(repo: str, branches: list[str], limit: int,
                 extra: list[str] | None = None) -> list[dict]:
    """Read commits newest first in topological order, from branches and extra hashes.

    Every field ends in NUL, which git never prints inside a field, so free
    text such as commit bodies can never act as a delimiter.
    """
    fmt = "%H%x00%P%x00%an%x00%aI%x00%ct%x00%s%x00%B%x00"
    args = ["log", "--topo-order", "--parents", f"--format={fmt}", "-n", str(limit)]
    if branches:
        args += [*branches, "--stdin"] if extra else branches
    else:
        args.append("--all")
        if git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).strip():
            args.append("HEAD")
    try:
        out = git(repo, *args, "--", lines=extra)
    except ToolError as err:
        if not branches:
            raise
        raise ToolError(err.cause, "--branch " + " ".join(branches),
                        "check the --branch REF names, for example with "
                        "'git rev-parse --verify REF'") from err
    parts = out.split("\x00")
    commits: list[dict] = []
    for i in range(0, len(parts) - FIELDS + 1, FIELDS):
        f = parts[i:i + FIELDS]
        f[0] = f[0].lstrip("\n")
        found = CHERRY.findall(f[6])
        commits.append({"h": f[0], "p": f[1].split(), "a": f[2], "d": f[3], "s": f[5],
                        "m": f[6].strip(), "r": [], "cp": found[-1] if found else None,
                        "ct": int(f[4] or 0)})
    return commits


def pull_number(commit: dict) -> int | None:
    """Return n if the commit has one parent and a title that ends in '(#n)'."""
    m = PULL_TITLE.search(commit["s"]) if len(commit["p"]) == 1 else None
    return int(m.group(1)) if m else None


def link_squashes(commits: list[dict], pulls: dict[int, str], own: set[str]) -> list[dict]:
    """Mark squash merges and return the commits in an order that fits the links.

    A commit c gets c["pr"], the number in its title, and c["sq"], the last
    commit of that pull request, if c is its squash merge. Only commits in own
    are candidates: those on a branch or tag, not those that exist only in a
    pull request, because anyone can write these. Of several candidates, one
    that is not a marked cherry-pick and is not older than the pull request is
    preferred, then the oldest.
    """
    by = {c["h"]: c for c in commits}
    pairs = []
    for c in commits:
        c["pr"], c["sq"] = pull_number(c), None
        if c["h"] in own and pulls.get(c["pr"]) in by:
            pairs.append((c["h"], pulls[c["pr"]]))
    if not pairs:
        return commits
    chosen: dict[int, tuple[tuple, dict]] = {}
    apart = unrelated(commits, pairs)
    for c in reversed(commits):  # the lower one wins a tie
        head = pulls.get(c["pr"])
        if (c["h"], head) in apart:
            rank = (bool(c["cp"]), c["ct"] < by[head]["ct"], c["ct"])
            if c["pr"] not in chosen or rank < chosen[c["pr"]][0]:
                chosen[c["pr"]] = (rank, c)
    for n, (_, c) in chosen.items():
        c["sq"] = pulls[n]
    ordered, rest = topo_order(commits)
    if rest:  # links form a cycle: drop those on it
        stuck = {commits[i]["h"] for i in rest}
        for i in rest:
            if commits[i]["sq"] in stuck:
                commits[i]["sq"] = None
        ordered, _ = topo_order(commits)
    return ordered


def unrelated(commits: list[dict], pairs: list[tuple[str, str]]) -> set[tuple[str, str]]:
    """Return the pairs in which neither commit is reachable from the other.

    Every commit gets a bit mask of the marked commits it can reach; parents
    come after children in commits. Pairs are taken in groups to limit memory.
    """
    apart, size = set(), 2000
    for start in range(0, len(pairs), size):
        group = pairs[start:start + size]
        bit = {h: 1 << i for i, h in enumerate(dict.fromkeys(h for pair in group for h in pair))}
        mask: dict[str, int] = {}
        for c in reversed(commits):
            m = bit.get(c["h"], 0)
            for p in c["p"]:
                m |= mask.get(p, 0)
            mask[c["h"]] = m
        apart.update((a, b) for a, b in group if not (mask[a] & bit[b] or mask[b] & bit[a]))
    return apart


def topo_order(commits: list[dict]) -> tuple[list[dict], list[int]]:
    """Order children before parents, a squash merge before its branch, lines together.

    If that is impossible, also return the indices of the commits on a cycle or
    between two cycles.
    """
    pos = {c["h"]: i for i, c in enumerate(commits)}
    below = [[pos[h] for h in dict.fromkeys([*c["p"], c["sq"]]) if h in pos] for c in commits]
    above: list[list[int]] = [[] for _ in commits]
    for i, targets in enumerate(below):
        for j in targets:
            above[j].append(i)
    order = peel(below, above)
    left = set(range(len(commits))) - set(order)
    if left:  # peel from the other side too: what stays lies on or between cycles
        left -= set(peel(above, below))
    return [commits[i] for i in order], sorted(left)


def peel(after: list[list[int]], before: list[list[int]]) -> list[int]:
    """Take away nodes with nothing left before them, the last one freed first."""
    waiting = [len(x) for x in before]
    stack = [i for i in range(len(before) - 1, -1, -1) if not waiting[i]]
    order = []
    while stack:
        i = stack.pop()
        order.append(i)
        for j in after[i]:
            waiting[j] -= 1
            if not waiting[j]:
                stack.append(j)
    return order


def load_refs(repo: str) -> list[dict]:
    """Return branches, remote branches, tags, and pull requests with their commit."""
    fmt = "%(refname)%00%(objectname)%00%(*objectname)%00%(objecttype)%00%(creatordate:iso-strict)"
    refs = []
    for line in git(repo, "for-each-ref", f"--format={fmt}",
                    "refs/heads", "refs/remotes", "refs/tags", "refs/pull").splitlines():
        name, obj, peeled, otype, date = (line.split("\x00") + [""] * 5)[:5]
        if name.endswith("/HEAD"):
            continue
        pull = PULL_REF.fullmatch(name)
        if pull:
            refs.append({"n": f"pull/{pull.group(1)}", "k": "pull", "h": peeled or obj,
                         "ann": False, "d": date})
        for prefix, kind in (("refs/heads/", "branch"), ("refs/remotes/", "remote"),
                             ("refs/tags/", "tag")):
            if name.startswith(prefix):
                refs.append({"n": name[len(prefix):], "k": kind, "h": peeled or obj,
                             "ann": otype == "tag", "d": date})
    return refs


def main_line(repo: str) -> set[str]:
    """Return the first-parent chain of main, else master, else HEAD, from git.

    A local copy can be behind origin or ahead of it; then the longer chain counts. If
    both have commits of their own, the local one counts, so the line never splits."""
    for name in ("main", "master"):
        chains = [git(repo, "rev-list", "--first-parent", ref, "--", check=False).split()
                  for ref in (f"refs/heads/{name}", f"refs/remotes/origin/{name}")]
        local, remote = chains
        if local or remote:
            return set(remote if not local or local[0] in remote else local)
    return set(git(repo, "rev-list", "--first-parent", "HEAD", "--", check=False).split())


def layout(commits: list[dict], main: set[str] = frozenset()) -> int:
    """Assign lanes and edges to each commit (newest first); return the lane count.

    Each commit gets g = [lane, color, ins, passes, outs]: ins are edges from
    the row top into the commit, passes are lanes running straight through, and
    outs are edges from the commit to the row bottom (toward its parents). The
    line from a squash merge to its branch is an edge whose color is raised by
    DASHED. Commits in main, and the lines between them, have the color MAIN.
    """
    known = {c["h"] for c in commits}
    lanes: list[tuple[str, int] | None] = []
    widest = 0

    def free() -> int:
        for i, v in enumerate(lanes):
            if v is None:
                return i
        lanes.append(None)
        return len(lanes) - 1

    for c in commits:
        mine = [i for i, v in enumerate(lanes) if v and v[0] == c["h"]]
        if mine:  # the main line keeps its lane, others join it
            lane = next((i for i in mine if lanes[i][1] == MAIN), mine[0])
        else:
            lane = free()
        color = MAIN if c["h"] in main else OTHER
        ins = [[i, lane, lanes[i][1]] for i in mine]
        passes = [[i, v[1]] for i, v in enumerate(lanes) if v and v[0] != c["h"]]
        for i in mine:
            lanes[i] = None
        outs = []
        targets = [(p, 0) for p in c["p"] if p in known]
        if c.get("sq"):
            targets.append((c["sq"], DASHED))
        for k, (p, dash) in enumerate(targets):
            there = [i for i, v in enumerate(lanes) if v and v[0] == p]
            ex = next((i for i in there if lanes[i][1] == MAIN), next(iter(there), None))
            if k == 0 and color == MAIN and p in main:
                lanes[lane] = (p, MAIN)
                outs.append([lane, lane, MAIN])
            elif ex is not None and dash == lanes[ex][1] // DASHED * DASHED:
                outs.append([lane, ex, OTHER + dash])
            elif k == 0 and not dash:
                lanes[lane] = (p, OTHER)
                outs.append([lane, lane, OTHER])
            else:
                j = free()
                lanes[j] = (p, OTHER + dash)
                outs.append([lane, j, OTHER + dash])
        while lanes and lanes[-1] is None:
            lanes.pop()
        used = [lane, *(e[0] for e in ins), *(e[1] for e in outs), *(e[0] for e in passes)]
        widest = max(widest, max(used) + 1)
        c["g"] = [lane, color, ins, passes, outs]
    return widest


def reachable(start: list[str], parents: dict[str, list[str]]) -> set[str]:
    """Return all commits reachable from start (inclusive) within the loaded set."""
    seen: set[str] = set()
    stack = [h for h in start if h in parents]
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
    base = next((tips[n] for n in MAIN_NAMES if n in tips), None)
    main_set = reachable([base], parents) if base else set()
    lts_sets = sorted((m.group(1), reachable([h], parents)) for n, h in tips.items()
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
    refs = load_refs(repo)
    head = git(repo, "rev-parse", "HEAD", check=False).strip()
    if branches:
        own = {c["h"] for c in commits}
    else:
        own = reachable([head, *(r["h"] for r in refs if r["k"] != "pull")],
                        {c["h"]: c["p"] for c in commits})
    pulls = {int(r["n"][5:]): r["h"] for r in refs if r["k"] == "pull"}
    if branches:  # a squash merge brings its branch along, as a merge commit does
        used = sorted({n for c in commits if (n := pull_number(c)) in pulls})
        if used:
            commits = load_commits(repo, branches, limit, [pulls[n] for n in used])
    commits = link_squashes(commits, pulls, own)
    width = layout(commits, main_line(repo))
    idx = {c["h"]: c for c in commits}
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
        "pullHeads": pulls,
        "shallow": git(repo, "rev-parse", "--is-shallow-repository", check=False).strip() == "true",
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


def load_look(repo: str) -> dict:
    """Return the style sheet, logo, path, and digest of the theme for a repository."""
    here = Path(__file__).resolve().parent
    tool = here / "standards.py"
    if not tool.is_file():
        raise ToolError("standards.py is missing", f"directory {here}",
                        "install the standards; an install brings git-graph.py and standards.py")
    spec = importlib.util.spec_from_file_location("standards", tool)
    standards = importlib.util.module_from_spec(spec)
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no cache beside the script
    try:
        spec.loader.exec_module(standards)
        lock, load, css, logo = (getattr(standards, n) for n in
                                 ("LOCK", "load_theme", "theme_css", "logo_html"))
    except (Exception, SystemExit) as err:  # a broken file or one of another release
        raise ToolError("standards.py does not fit this git-graph.py", f"file {tool}",
                        "install one release of the standards, which brings both") from err
    finally:
        sys.dont_write_bytecode = keep
    root = git(repo, "rev-parse", "--show-toplevel", check=False).strip()
    problems: list[str] = []
    bundle = here if (here / lock).is_file() else here.parent / "standards"
    theme = load(Path(root or repo), bundle, problems)
    if not theme:
        cause, _, fix = (problems or [f"{bundle / 'theme.toml'} is missing; fix: install the "
                                      "standards, or name a theme in standards.toml"]
                         )[0].rpartition("; fix: ")
        raise ToolError(cause, "the theme of the page", fix)
    return {"css": css(theme), "logo": logo(theme),
            "name": theme["name"], "path": theme["path"], "digest": theme["digest"],
            "fonts": bool(theme.get("typeface")), "images": bool(theme.get("logo"))}


def render(data: dict, look: dict) -> str:
    """Build the complete HTML document."""
    csp = ("default-src 'none'; script-src " + sha256_b64(JS) + "; style-src "
           + sha256_b64(look["css"]) + " " + sha256_b64(CSS)
           + ("; font-src data:" if look["fonts"] else "")
           + ("; img-src data:" if look["images"] else "")
           + "; base-uri 'none'; form-action 'none'")
    parts = {"__TITLE__": html.escape(f"Git graph - {data['repo']}"),
             "__CSP__": html.escape(csp, quote=True), "__THEME__": look["css"],
             "__CSS__": CSS, "__JS__": JS, "__DATA__": embed_json(data),
             "__LOGO__": look["logo"], "__MARKS__": marks_html(),
             "__LOOK__": f"{html.escape(look['name'])}, {html.escape(look['path'])}, "
                         f"SHA-256 <code>{look['digest']}</code>"}
    return re.sub("__(?:TITLE|CSP|THEME|CSS|JS|DATA|LOGO|MARKS|LOOK)__",
                  lambda m: parts[m.group(0)], TEMPLATE)


MARKS = (  # the marks of the graph, drawn for the legend: text, shape
    ("Commit", '<circle cx="13" cy="9" r="5"/>'),
    ("Merge", '<path d="M13 3l6 6-6 6-6-6z"/>'),
    ("Squash merge", '<rect x="8" y="4" width="10" height="10"/>'),
    ("Cherry-pick", '<circle class="ring" cx="13" cy="9" r="5"/>'),
    ("First commit", '<path d="M13 3l6 11H7z"/>'),
    ("Main line", '<path class="line" d="M1 9h24"/>'),
    ("Other branch", '<path class="line other" d="M1 9h24"/>'),
    ("From a squash merge to the commits of its pull request",
     '<path class="line other sq" d="M1 9h24"/>'))


def marks_html() -> str:
    """The legend of the graph."""
    return "\n".join(f'<li><svg viewBox="0 0 26 18" aria-hidden="true">{shape}</svg>{text}</li>'
                     for text, shape in MARKS)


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
                    help="newest commits to include, those of pull requests counted "
                         "(default: 50000)")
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
        page = render(collect(args.repo, args.branch, args.max_commits), load_look(args.repo))
        if args.output == "-":
            sys.stdout.buffer.write(page.encode())
        else:
            if args.output == ap.get_default("output") and Path(args.output).is_symlink():
                raise ToolError("the default output is a symlink", args.output,
                                "remove it, or name the file with --output")
            try:
                Path(args.output).write_text(page, encoding="utf-8")
            except OSError as err:
                raise ToolError(f"cannot write output: {err.strerror}", args.output,
                                "choose a writable path with --output") from err
    except ToolError as err:
        sys.stderr.write("".join(f"{label}: {printable(text)}\n" for label, text in (
            ("git-graph: error", err.cause), ("  location", err.location), ("  fix", err.fix))))
        return 1
    return 0


CSS = r"""
:root{--gw:60px;--rh:32px}
*{box-sizing:border-box}
body{margin:0;background:var(--ground);color:var(--ink);font:16px/1.5 var(--font-body)}
header,main,[role=tablist],footer{max-width:1240px;margin:auto;padding:8px 16px}
header{display:flex;flex-wrap:wrap;gap:16px;align-items:center;padding-top:24px}header>div{flex:1 1 16rem;min-width:0}
.logo{height:40px;width:auto;max-width:100%;object-fit:contain}.logo.dark{display:none}
@media (prefers-color-scheme:dark){.logo.light{display:none}.logo.dark{display:block}}
h1,h2{font-family:var(--font-heading);font-weight:var(--heading-weight);color:var(--heading);line-height:1.2}
h1{font-size:1.75rem;margin:0 0 4px;overflow-wrap:anywhere}h2{font-size:1.25rem}
.meta,footer{color:var(--soft);margin:0;overflow-wrap:anywhere}
footer{font-size:14px;margin:auto;padding-bottom:32px}
:focus-visible{outline:3px solid var(--link);outline-offset:1px}
[role=tablist]{display:flex;gap:4px;border-bottom:1px solid var(--line);padding:0 16px;flex-wrap:wrap}
[role=tab]{background:none;color:var(--ink);border:1px solid transparent;border-bottom:3px solid transparent;border-radius:0;min-height:44px;padding:6px 14px;font:inherit;font-family:var(--font-heading);cursor:pointer}
[role=tab][aria-selected=true]{border-bottom-color:var(--accent);font-weight:700}
.filters{display:flex;gap:8px 12px;flex-wrap:wrap;align-items:end;margin:8px 0}
.filters label{display:flex;flex-direction:column;font-size:14px;color:var(--soft)}
input,select,button{font:inherit;color:var(--ink);background:var(--surface);border:1px solid var(--soft);min-height:40px;padding:4px 10px;border-radius:min(var(--radius),12px)}
button{cursor:pointer}
.legend{color:var(--soft);font-size:15px;margin:8px 0;overflow-wrap:anywhere}summary{cursor:pointer;min-height:32px}
.marks{display:flex;flex-wrap:wrap;gap:6px 20px;list-style:none;margin:12px 0;padding:0;font-size:15px}
.marks li{display:flex;gap:7px;align-items:center}.marks svg{width:26px;height:18px;flex:none}
.marks svg *{fill:var(--series-1);stroke:var(--series-1);stroke-width:2.5}.marks .ring{fill:var(--ground)}
.marks .line{fill:none}.marks .other{stroke:var(--series-3)}.marks .sq{stroke-dasharray:4 3}
.row{display:grid;grid-template-columns:var(--gw) 5.2rem minmax(0,1fr) 9rem 6.5rem;align-items:center;min-height:var(--rh);cursor:pointer}
.row:hover{background:var(--surface)}
.row[aria-selected=true]{background:var(--accent-soft);color:var(--on-accent-soft)}
.head{font-weight:700;color:var(--soft);cursor:default;border-bottom:1px solid var(--soft)}
.head:hover{background:none}
.row>div{padding:0 6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.row>.s{line-height:1.8}.row>.g{padding:0;background:var(--ground)}.g svg{display:block}
.hash,code,pre{font-family:var(--font-code);font-size:.9375em}
.badge{border:1px solid var(--soft);border-radius:min(var(--radius),4px);padding:0 5px;margin-right:4px;font-size:14px;line-height:1.4;display:inline-block}
.badge.tag{border-radius:min(var(--radius),10px)}.badge.pull{border-style:dotted}.badge.remote{border-style:dashed}.badge.head{font-weight:700;border:2px solid var(--accent)}
.row.detail{display:block;padding:8px 12px 12px calc(var(--gw) + 6px);border-block:1px solid var(--line);background:var(--surface);cursor:default}
.row.detail>div{white-space:normal}
.detail dl{display:grid;grid-template-columns:9.5rem 1fr;gap:4px 8px;margin:0}
.detail ul{list-style:none;margin:4px 0;padding:0;max-height:20rem;overflow:auto}.detail li{margin:4px 0}.detail button{text-align:left;overflow-wrap:anywhere;background:none;border:0;padding:4px 0;min-height:28px;color:var(--link);text-decoration:underline}
.detail dt{color:var(--soft)}.detail dd{margin:0;overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:4px 0}
.frame{overflow-x:auto;margin:16px 0}
table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid var(--line);padding:8px 12px 8px 0;text-align:left;vertical-align:top}
thead th{color:var(--soft)}
.e{fill:none;stroke-width:2.5}.e.sq{stroke-dasharray:4 3}.n{stroke:var(--ground);stroke-width:1}
.e.c0,.n.ring.c0{stroke:var(--series-1)}.e.c1,.n.ring.c1{stroke:var(--series-3)}
.n.c0{fill:var(--series-1)}.n.c1{fill:var(--series-3)}
.n.ring{fill:var(--ground);stroke-width:2}
@media (min-width:761px){#filterbox>summary{display:none}}
@media (max-width:760px){:root{--rh:56px}.row.head{display:none}
.row{grid-template-columns:var(--gw) auto minmax(0,1fr);grid-template-rows:auto auto;align-content:center}
.row>.g{grid-row:1/3}.row>.hash{grid-row:2;grid-column:2}.row>.s{grid-row:1;grid-column:2/4;min-width:0}.row>.a{display:none}.row>.d{grid-row:2;grid-column:3;text-align:right}
.row>.hash,.row>.d{color:var(--soft);font-size:14px}.row[aria-selected=true]>div{color:inherit}
.row.detail{padding:8px 12px}.detail dl{grid-template-columns:minmax(0,1fr)}.detail dd{margin-bottom:6px}
.filters label{flex:1 1 40%}.filters label:first-child{flex-basis:100%}.filters :is(input,select){width:100%}.frame table{min-width:46rem}}
@media print{.filters,[role=tablist],#more{display:none}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
"""

JS = r"""
"use strict";
const D = JSON.parse(document.getElementById("data").textContent);
const NS = "http://www.w3.org/2000/svg", BATCH = 400, LIST = 100;
const narrow = matchMedia("(max-width:760px)");
let RH, LW; // height of a row, as --rh in the style sheet, and width of a lane
function measure() {
  RH = narrow.matches ? 56 : 32;
  LW = narrow.matches ? Math.min(14, 112 / Math.min(D.width, 30)) : 14; // many lanes stand closer on a phone
}
measure();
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
const squashOf = new Map();
C.forEach((c, i) => { if (c.sq) squashOf.set(c.sq, [...(squashOf.get(c.sq) || []), i]); });
C.forEach((c) => {
  c.pi = c.p.map((x) => byHash.get(x)).filter((x) => x !== undefined);
  if (c.sq) c.kind = "squash merge";
  else c.kind = c.p.length === 0 ? "root commit" : c.p.length > 1 ? "merge commit" : c.cp ? "cherry-picked commit" : "commit";
  const m = /^([A-Za-z]+)(\([^)]*\))?!?:/.exec(c.s);
  c.t = m ? m[1].toLowerCase() : "";
  c.q = (c.s + "\n" + c.m + "\n" + c.h + "\n" + c.a).toLowerCase();
});
const fmtDate = (d) => (d || "").slice(0, 10);
const refsText = (c) => (c.r.length ? " [" + c.r.map((r) => r[1]).join(", ") + "]" : "");
const rowText = (c) => `${c.h.slice(0, 7)} ${fmtDate(c.d)} ${c.a} ${c.s}${refsText(c)}`;

/* header */
$("title").textContent = `How ${D.repo} came about`;
$("meta").textContent = `Generated ${D.generated}. HEAD ${D.head.slice(0, 7)}${D.headRef ? " (" + D.headRef + ")" : " (detached)"}. ` +
  [[C.length, "commit"], [D.authors, "author"], [D.refs.length, "ref"], [D.releases.length, "release"], [D.specs.groups.length, "specification"]]
    .map(([n, name]) => `${n} ${name}${n === 1 ? "" : "s"}`).join(", ") + ".";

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

const unfetched = C.filter((c) => c.pr && !D.pullHeads[c.pr]).length;
if (unfetched) {
  $("pullnote").hidden = false;
  $("pullnote").prepend(`Commit titles that end in a number without a pull request in this repository: ${unfetched}. If these are pull requests, this command fetches their commits; then create the page again: `);
}

/* history state */
const f = { q: "", author: "", ref: "", from: "", to: "", type: "" };
let vis = [], shown = BATCH, anchor = null, focusI = null;
const sel = new Set(), open = new Set(), rowEls = new Map(), body = $("rows");
const filtered = () => Object.values(f).some((v) => v);

/* commits reachable from the start indices, without those in the set "not" */
function reach(commits, start, not) {
  const seen = new Set(), st = [...start];
  while (st.length) { const i = st.pop(); if (!seen.has(i) && !(not && not.has(i))) { seen.add(i); st.push(...commits[i].pi); } }
  return seen;
}
const reachOf = (name) => reach(C, D.refs.filter((r) => r.n === name).map((r) => byHash.get(r.h)).filter((x) => x !== undefined));
const squashed = (c) => [...reach(C, [byHash.get(c.sq)], reach(C, c.pi))].sort((a, b) => C[b].ct - C[a].ct || a - b);
/* history that ends early (--max-commits, shallow clone) hides where a branch began */
const cutOff = (c, all) => [c, ...all.map((i) => C[i])].some((x) => x.pi.length < x.p.length || (D.shallow && !x.p.length));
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
  if (c.sq) return sv("rect", { class: cls, x: cx - 4, y: y - 4, width: 8, height: 8 });
  if (c.p.length === 0) return sv("polygon", { class: cls, points: `${cx},${y - 5} ${cx + 5},${y + 4} ${cx - 5},${y + 4}` });
  if (c.p.length > 1) return sv("polygon", { class: cls, points: `${cx},${y - 5} ${cx + 5},${y} ${cx},${y + 5} ${cx - 5},${y}` });
  return sv("circle", { class: c.cp ? cls + " ring" : cls, cx, cy: y, r: 4 });
}
function graphSvg(c) {
  const w = Math.min(D.width, 30) * LW + 6, [lane, , ins, passes, outs] = c.g, X = (l) => 7 + l * LW, y = RH / 2;
  const s = sv("svg", { width: w, height: RH, viewBox: `0 0 ${w} ${RH}`, role: "img" });
  const title = sv("title", {});
  title.textContent = `${c.kind}, lane ${lane + 1}`;
  s.append(title);
  if (!filtered()) {
    const line = (x1, y1, x2, y2, col) => sv("path", { class: "e c" + (col % 8) + (col > 7 ? " sq" : ""), d: x1 === x2 ? `M${x1} ${y1}V${y2}` : `M${x1} ${y1}C${x1} ${(y1 + y2) / 2} ${x2} ${(y1 + y2) / 2} ${x2} ${y2}` });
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
  const jump = (j) => h("button", { type: "button", onclick: () => goTo(j) }, C[j].h.slice(0, 7) + " " + C[j].s);
  if (c.sq) {
    const all = squashed(c);
    add("Pull request", String(c.pr));
    add("Squashed commits", h("div", {}, `${all.length}, newest first${cutOff(c, all) ? " (the history here is incomplete, so commits from before the branch may be listed)" : ""}`, h("ul", {}, ...all.slice(0, LIST).map((j) => h("li", {}, jump(j), ` ${C[j].a}, ${fmtDate(C[j].d)}`))),
      all.length > LIST ? `${all.length - LIST} more; follow the dashed line in the graph.` : null));
  } else if (c.pr && !D.pullHeads[c.pr]) add("Number in title", `${c.pr}; no commits of a pull request ${c.pr} in this repository`);
  else if (c.pr && !byHash.has(D.pullHeads[c.pr])) add("Pull request", `${c.pr}; its commits are not in this view`);
  (squashOf.get(c.h) || []).forEach((j) => add("Squash-merged as", jump(j)));
  if (c.cp) {
    const j = byHash.get(c.cp);
    add("Cherry-picked from", j === undefined ? c.cp + " (not in this view)" :
      jump(j));
  }
  add("Message", h("pre", {}, c.m));
  return h("div", { class: "row detail", role: "row", "data-d": i }, h("div", { role: "gridcell" }, dl));
}
function rowEl(i) {
  const c = C[i], gw = h("div", { class: "g", role: "gridcell" }, graphSvg(c));
  const subj = h("div", { class: "s", role: "gridcell", title: c.s }, ...c.r.map((r) => h("span", { class: "badge " + r[0] }, (r[0] === "tag" ? "tag: " : "") + r[1])), c.s);
  const r = h("div", { class: "row", role: "row", "aria-selected": sel.has(i), tabindex: i === focusI ? 0 : -1, "data-i": i },
    gw, h("div", { class: "hash", role: "gridcell" }, c.h.slice(0, 7)), subj,
    h("div", { class: "a", role: "gridcell", title: c.a }, c.a), h("div", { class: "d", role: "gridcell" }, fmtDate(c.d)));
  r.addEventListener("click", (e) => onClick(e, i));
  rowEls.set(i, r);
  return r;
}
function summary() {
  $("count").textContent = `Showing ${Math.min(shown, vis.length)} of ${vis.length} matching commits (${C.length} total). ${sel.size} selected.`;
}
function renderRows() {
  body.replaceChildren(); rowEls.clear();
  document.documentElement.style.setProperty("--gw", Math.max(Math.min(D.width, 30) * LW + 6, narrow.matches ? 0 : 68) + "px");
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
$("filterbox").open = !narrow.matches; // the wide page always shows the filters
narrow.addEventListener("change", () => { measure(); $("filterbox").open = !narrow.matches; renderRows(); });
$("more").addEventListener("click", () => { shown += BATCH * 2; renderRows(); });

/* releases and specifications */
const td = (...k) => h("td", {}, ...k);
function table(name, heads, rows) {
  return h("div", { class: "frame", role: "region", "aria-label": name, tabindex: 0 }, h("table", {}, h("thead", {}, h("tr", {}, ...heads.map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, ...rows)));
}
const short = (x) => (x ? x.slice(0, 7) : "");
$("releases").append(D.releases.length ? table("Releases", ["Version", "Date", "Commit", "Line", "Type", "Changelog"], D.releases.map((r) => h("tr", {},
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
  sp.append(table("Specifications", ["Version", "Status", "Kind", "Basis", "Supersedes", "Freeze tag", "Freeze date", "Path or note"], rows));
}
if (D.specs.orphans.length) {
  sp.append(h("h2", {}, "Spec tags without a directory at HEAD"),
    table("Spec tags without a directory", ["Tag", "Date", "Commit"], D.specs.orphans.map((o) => h("tr", {}, td(o.tag), td(fmtDate(o.d)), td(short(o.h))))));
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
<style id="theme">__THEME__</style>
<style id="layout">__CSS__</style>
</head>
<body>
<header>__LOGO__
<div><h1 id="title"></h1>
<p class="meta" id="meta"></p></div>
</header>
<div role="tablist" aria-label="Views">
<button role="tab" id="t-hist" aria-controls="p-hist" aria-selected="true">History</button>
<button role="tab" id="t-rel" aria-controls="p-rel" aria-selected="false" tabindex="-1">Releases</button>
<button role="tab" id="t-spec" aria-controls="p-spec" aria-selected="false" tabindex="-1">Specifications</button>
</div>
<main>
<noscript><p>This page needs JavaScript to show the repository data.</p></noscript>
<section role="tabpanel" id="p-hist" aria-labelledby="t-hist">
<details id="filterbox" open><summary>Filter and copy</summary>
<div class="filters" id="filters" role="search" aria-label="Filter commits"></div></details>
<ul class="marks" aria-label="Marks in the graph">
__MARKS__
</ul>
<details class="legend"><summary>Keyboard and selection</summary>Newest commits stand at the top. Click selects and expands; Ctrl/Cmd-click toggles; Shift-click selects a range; arrow keys move, Shift+arrows extend, Space toggles, Enter expands, Ctrl/Cmd+C copies.</details>
<p class="legend" id="graphnote" hidden>Filters are active: graph lines are hidden, only nodes are shown.</p>
<p class="legend" id="pullnote" hidden><code>git fetch origin '+refs/pull/*/head:refs/pull/*/head'</code></p>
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
<footer>Theme: __LOOK__</footer>
<script id="data" type="application/json">__DATA__</script>
<script>__JS__</script>
</body>
</html>
"""

if __name__ == "__main__":
    sys.exit(main())
