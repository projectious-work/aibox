"""J-DM-01: contract coherence."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from .core import SPEC_REL, journey, run
from .model import git


def parse_requirements(text: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for line in text.splitlines():
        m = re.match(r"^\| (DM-\d{3}) \|", line)
        if m:
            out[m[1]] = set(re.findall(r"J-DM-\d\d", line.rsplit("|", 2)[-2]))
    return out


def parse_journeys(text: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for block in re.split(r"^### ", text, flags=re.M)[1:]:
        m = re.match(r"(J-DM-\d\d):", block)
        if not m:
            continue
        cov = re.search(r"\*\*Covers:\*\*\s*(.*)", block)
        out[m[1]] = set(re.findall(r"DM-\d{3}", cov[1])) if cov else set()
    return out


@journey("J-DM-01", ["DM-094"])
def j01(t):
    """J-DM-01 covers DM-094: the contract checks itself and is internally coherent."""
    c = t.c
    repo = t.tools.repo
    env = {"PATH": t.tools.path_env, "HOME": str(t.tmp("home")), "LANG": "C", "UV_OFFLINE": "1"}
    # (1) the fixture checker, as the journey states it
    if not shutil.which("uv"):
        t.missing("uv (the fixture checker runs as `uv run --script`)", reqs="DM-094")
    else:
        # the uv cache of the user is needed for the pinned jsonschema; UV_OFFLINE keeps it offline
        env.update({k: os.environ[k] for k in ("UV_CACHE_DIR", "XDG_CACHE_HOME") if k in os.environ})
        if "UV_CACHE_DIR" not in env and "XDG_CACHE_HOME" not in env and os.environ.get("HOME"):
            env["UV_CACHE_DIR"] = os.path.join(os.environ["HOME"], ".cache", "uv")
        res = run(["uv", "run", "--script", "scripts/spec/check-docs-matrix-fixtures.py"], env=env, cwd=repo, timeout=300)
        if res.exit != 0 and re.search(r"(No solution found|Failed to (fetch|download)|offline|network)", res.err):
            t.missing("jsonschema[format]==4.23.0 and referencing==0.35.1 in the uv cache (prime online once)", res.err.strip()[:160], reqs="DM-094")
        else:
            t.check(res.exit == 0 and "docs-matrix fixtures: ok" in res.out, "the fixture checker reports ok", reqs="DM-094", result=res)
    # (2) check-specs: no error for a path under docs/specs/docs-matrix/
    standards = repo / ".standards" / "standards.py"
    if not standards.is_file():
        t.missing(".standards/standards.py", reqs="DM-094")
    else:
        base = "origin/main"
        if git(["rev-parse", "--verify", "-q", base], repo, check=False).returncode != 0:
            t.missing("origin/main in the checkout (check-specs --base origin/main)", reqs="DM-094")
        else:
            res = run(["python3", ".standards/standards.py", "check-specs", "--base", base], env=env, cwd=repo, timeout=300)
            bad = [l for l in res.out.splitlines() + res.err.splitlines() if re.search(r"(^|\s)(error: )?docs/specs/docs-matrix/", l)]
            t.eq(bad, [], "check-specs reports no error for a path under docs/specs/docs-matrix/", reqs="DM-094", result=res)
    # (3) requirements and journeys cite each other with equal sets; every owner question is cited
    req = parse_requirements(c.text("requirements.md", base="spec"))
    jour = parse_journeys(c.text("journeys.md", base="spec"))
    t.check(len(req) >= 70 and len(jour) >= 18, "requirements and journeys were parsed", actual={"requirements": len(req), "journeys": len(jour)}, reqs="DM-094")
    from_req = {j: {d for d, js in req.items() if j in js} for j in jour}
    t.eq({j: sorted(v) for j, v in from_req.items() if v != jour[j]}, {}, "every journey covers exactly the requirements that cite it", reqs="DM-094")
    t.eq(sorted(d for d, js in req.items() if not js), [], "every requirement is verified by a journey", reqs="DM-094")
    t.eq(sorted({j for js in req.values() for j in js} - set(jour)), [], "no requirement cites an unknown journey", reqs="DM-094")
    owner_q = c.interfaces.get("ownerQuestions", {})
    rt = c.text("requirements.md", base="spec")
    t.eq(sorted(q for q in owner_q if f"(Q{q[1:]})" not in rt and f"*(Q{q[1:]})*" not in rt), [], "every ownerQuestions entry is cited by (Qn)", reqs="DM-094")
    # (4) the inventory equals the files on disk, tracked and unignored
    index = set(c.json("INDEX.json")["files"])
    disk = {p.relative_to(c.fx).as_posix() for p in c.fx.rglob("*") if p.is_file() and p.name != "INDEX.json"}
    t.eq(sorted(index ^ disk), [], "fixtures/INDEX.json lists exactly the fixture files on disk", reqs="DM-094")
    if git(["rev-parse", "--is-inside-work-tree"], repo, check=False).returncode != 0:
        t.missing("a git checkout (tracked files must equal files on disk)", reqs="DM-094")
    else:
        tracked = {l for l in git(["ls-files", "-z", SPEC_REL], repo).stdout.decode().split("\0") if l}
        on_disk = {p.relative_to(repo).as_posix() for p in (repo / SPEC_REL).rglob("*") if p.is_file()}
        t.eq(sorted(tracked ^ on_disk), [], "tracked files equal files on disk below docs/specs/docs-matrix/v1", reqs="DM-094")
        ign = git(["status", "--ignored", "--porcelain", "--", SPEC_REL], repo).stdout.decode().splitlines()
        t.eq([l for l in ign if l.startswith("!!")], [], "nothing below docs/specs/docs-matrix/v1 is ignored", reqs="DM-094")
    fz = c.freeze_problems()
    t.eq(fz, {"missing": [], "changed": []}, "the frozen files equal FREEZE.sha256", reqs="DM-094")
