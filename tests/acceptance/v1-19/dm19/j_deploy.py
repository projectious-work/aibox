"""J-DM-10: deployment against local publication remotes."""

from __future__ import annotations

import copy
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import model as M
from . import schema as js
from .core import MissingInput, T, journey
from .site import (BRANCH, Env, commit_info, copy_bare, empty_commit_on, extract, git_out, head, legacy_tree, m03_tree, make_bare,
                   make_record, make_source, prepare_source, remote_file, remote_listing, remote_manifest, report_from, set_hook, updates)

V_B2, V_B3 = "v1.1.0-beta.2", "v1.1.0-beta.3"
V_A, V_B, V_OLD = "v1.2.0-alpha.1", "v1.2.0-beta.1", "v1.1.9-alpha.1"
V_V0 = "v0.35.8"
SITE = "https://projectious-work.github.io/aibox/"


@dataclass
class Ctx:
    env: Env
    work: Path
    repo: Path
    src1: Path
    src0: Path
    recs: dict
    bases: dict
    planted: str
    n: int = 0
    log: list = field(default_factory=list)

    def remote(self, base: str, name: str | None = None) -> Path:
        self.n += 1
        return copy_bare(self.bases[base], self.work / f"{name or base}-{self.n}.git")

    def rec(self, version: str, variant: str = "a") -> Path:
        return self.recs[(version, variant)]



def get_ctx(t: T) -> Ctx:
    """One context per run: the matrix of J-DM-11 and J-DM-12 is built from the remotes of J-DM-10."""
    if "ctx" not in t.tools.cache:
        t.tools.cache["ctx"] = build_ctx(t)
    return t.tools.cache["ctx"]


def build_ctx(t: T) -> Ctx:
    c = t.c
    work = t.tools.work / "deploy"
    work.mkdir(exist_ok=True)
    env = Env(work, t.tools)
    repo = t.tools.repo
    rev1 = git_out(["rev-parse", "HEAD"], repo)
    lts0 = t.tools.lts0_commit
    if M.git(["cat-file", "-e", f"{lts0}^{{commit}}"], repo, check=False).returncode != 0:
        raise MissingInput(f"the lts/v0 commit {lts0} in the repository (git cat-file -e fails)")
    src1 = make_source(work, "src-main", repo, rev1)
    versions1 = [V_B2, V_B3, V_A, V_B, V_OLD]
    prepare_source(src1, versions1)
    src0 = make_source(work, "src-lts0", repo, lts0)
    prepare_source(src0, [V_V0])
    planted = git_out(["rev-parse", "HEAD~1"], src1)
    git_out(["branch", BRANCH, planted], src1)
    recs = {}
    rdir = work / "records"
    for v in versions1:
        recs[(v, "a")] = make_record(src1, rdir, v, "v1.x", "a")
    recs[(V_B2, "b")] = make_record(src1, rdir, V_B2, "v1.x", "b")
    recs[(V_B3, "wrongtree")] = make_record(src1, rdir, V_B3, "v1.x", "w", tree="0123456789abcdef0123456789abcdef01234567")
    recs[(V_V0, "a")] = make_record(src0, rdir, V_V0, "v0.x", "a")
    bases = {}
    tree = work / "base-m03-tree"
    m03_tree(c, tree)
    bases["m03"] = make_bare(work, "base-m03", tree)
    ltree = work / "base-legacy-tree"
    legacy_tree(c, ltree)
    bases["legacy"] = make_bare(work, "base-legacy", ltree)
    ctx = Ctx(env, work, repo, src1, src0, recs, bases, planted)
    # the base sites must be what the contract calls clean: they audit with no violation
    for name, bare in bases.items():
        if name == "m03":
            lf = work / f"{name}.listing.json"
            lf.write_text(json.dumps(M.listing_doc(remote_listing(bare, BRANCH))))
            mf = work / f"{name}.manifest.json"
            mf.write_bytes(remote_file(bare, BRANCH, "releases.json"))
            res = t.dm(["site", "audit", "--listing", lf, "--manifest", mf])
            if not t.check(res.stdout.strip() != b"" and res.json().get("verdict") == "pass", "the expanded base site audits clean (the test remote is sound)", reqs="DM-068", result=res):
                raise MissingInput("a sound base site (the checker's audit rejects the expanded fixture site)")
    return ctx


# ------------------------------------------------------------------ verification
def profile_of(src: Path) -> Path:
    p = src / "docs-site" / "docs-matrix.json"
    if not p.is_file():
        raise MissingInput("docs-site/docs-matrix.json in the source tree (the site profile)")
    return p


def unchanged(t: T, bare: Path, before: str, label: str, res=None, reqs=("DM-072",)) -> bool:
    ok = head(bare) == before
    t.check(ok, f"{label}: the remote head is unchanged", reqs=list(reqs), result=res)
    t.check(not [u for u in updates(bare) if u["kind"] != "ff"], f"{label}: no non-fast-forward, forced or deleting update reached the remote", reqs="DM-076")
    return ok


def run_json_report(res) -> dict | None:
    return report_from(res.out) or report_from(res.err)


def changed_paths(bare: Path, before: str, after: str) -> dict[str, str]:
    a, b = remote_listing(bare, before), remote_listing(bare, after)
    out = {}
    for p in sorted(set(a) | set(b)):
        if p not in b:
            out[p] = "deleted"
        elif p not in a:
            out[p] = "added"
        elif a[p] != b[p]:
            out[p] = "modified"
    return out


def check_commit(t: T, ctx: Ctx, bare: Path, before: str, after: str, src: Path, line: str, version: str | None, label: str,
                 allow_new_archive: bool, migrate: bool = False) -> dict:
    """The invariants of every successful deployment (DM-017, 029, 060 to 067, 070, 076)."""
    info = commit_info(bare, after)
    t.eq(info["parents"], [before], f"{label}: exactly one new commit whose only parent is the fetched head", reqs=["DM-067", "DM-070", "DM-076"])
    t.check(M.git(["merge-base", "--is-ancestor", before, after], bare, check=False).returncode == 0, f"{label}: a fast-forward of the remote head", reqs="DM-076")
    t.eq([u["kind"] for u in updates(bare)][-1:], ["ff"], f"{label}: the remote saw a fast-forward update", reqs="DM-076")
    t.check(not [u for u in updates(bare) if u["kind"] in ("nonff", "delete")], f"{label}: never a forced update or a replacement of the branch", reqs="DM-076")
    t.eq(info["subject"], f"docs: deploy {line}" + (f" {version}" if version else ""), f"{label}: the commit message", reqs="DM-070")
    tr = info["trailers"]
    t.check(set(tr) >= {"Source-Repository", "Source-Commit", "Source-Tree", "Generator", "Build-Timestamp-Policy"}, f"{label}: the commit trailers of deploy.commit", reqs="DM-070", actual=tr)
    t.eq(tr.get("Build-Timestamp-Policy"), "none", f"{label}: Build-Timestamp-Policy: none", reqs="DM-070")
    t.eq(tr.get("Source-Commit"), git_out(["rev-parse", "HEAD"], src), f"{label}: Source-Commit is the source HEAD", reqs="DM-070")
    t.eq(tr.get("Source-Tree"), git_out(["rev-parse", "HEAD^{tree}"], src), f"{label}: Source-Tree is the source tree", reqs="DM-070")
    t.check("hugo" in tr.get("Generator", "").lower(), f"{label}: Generator names Hugo", reqs="DM-070", actual=tr.get("Generator"))
    mnew = remote_manifest(bare, after)
    ch = changed_paths(bare, before, after)
    lb = remote_listing(bare, before)
    bad = []
    for path, kind in ch.items():
        own, who = M.owner(path, mnew)
        if own == "shared":
            continue
        if own == "current" and who == line:
            continue
        ap = M.line_of(mnew, line)["archivePath"]
        if own == "archive" and allow_new_archive and who == f"{line}/{version}" and not any(p.startswith(f"{ap}{version}/") for p in lb):
            continue
        bad.append(f"{kind} {path} ({own})")
    t.eq(bad, [], f"{label}: only shared files, the current area of {line} and the new archive changed", reqs=["DM-061", "DM-062", "DM-029", "DM-060"])
    t.check(not [p for p in remote_listing(bare, after) if p.startswith(".github/")], f"{label}: nothing under .github/ is written to the remote", reqs="DM-073")
    la = remote_listing(bare, after)
    t.eq([p for p, v in la.items() if (v if isinstance(v, str) else v["mode"]) not in ("100644", "100755") and not isinstance(v, str)], [], f"{label}: no mode other than 100644 and 100755", reqs="DM-067")
    # the checker re-verifies the exact outcome
    lfb, lfa = ctx.work / "chk-before.json", ctx.work / "chk-after.json"
    lfb.write_text(json.dumps(M.listing_doc(lb)))
    lfa.write_text(json.dumps(M.listing_doc(la)))
    mb, ma = ctx.work / "chk-mbefore.json", ctx.work / "chk-mafter.json"
    mb.write_bytes(remote_file(bare, before, "releases.json"))
    ma.write_bytes(remote_file(bare, after, "releases.json"))
    args = ["preserve", "check", "--before-listing", lfb, "--after-listing", lfa, "--before-manifest", mb, "--after-manifest", ma, "--line", line]
    if version:
        args += ["--version", version]
    if migrate:
        args += ["--migrate", "--lines", t.fx("manifests/legacy-line-config.json")]
    res = t.dm(args)
    t.check(res.exit == 0 and res.stdout.strip() != b"" and res.json().get("verdict") == "pass", f"{label}: the guard passes the exact outcome in this direction", reqs=["DM-064", "DM-065"], result=res)
    res = t.dm(["manifest", "check", ma])
    t.check(res.exit == 0, f"{label}: the new manifest is valid and canonical", reqs=["DM-010", "DM-017"], result=res)
    res = t.dm(["site", "audit", "--listing", lfa, "--manifest", ma])
    t.check(res.exit == 0, f"{label}: site audit of the published tree passes", reqs="DM-068", result=res)
    res = t.dm(["site", "releases-page", "--manifest", ma])
    t.check(res.exit == 0 and res.stdout == remote_file(bare, after, "releases/index.html"), f"{label}: releases/index.html is the page of the new manifest", reqs="DM-053", result=res)
    t.check(remote_file(bare, after, ".nojekyll") is not None, f"{label}: .nojekyll is written", reqs="DM-053")
    return mnew


def check_release(t: T, ctx: Ctx, bare: Path, before: str, src: Path, line: str, version: str, rec: Path, label: str, newest: bool = True) -> bool:
    after = head(bare)
    if after == before:
        return t.check(False, f"{label}: the run pushed a commit", reqs="DM-070")
    mnew = check_commit(t, ctx, bare, before, after, src, line, version, label, True)
    record = json.loads(rec.read_text())
    ln = M.line_of(mnew, line)
    mold = remote_manifest(bare, before)
    entry = next((r for r, shown in M.entries(ln) if r["version"] == version), None)
    if not t.check(entry is not None, f"{label}: the manifest holds an entry for {version}", reqs="DM-017"):
        return False
    t.eq(entry["identity"], "candidate", f"{label}: identity candidate", reqs="DM-004")
    t.eq(entry["candidate"]["candidateId"], M.candidate_id(version, record["sourceTree"], record["binaries"]), f"{label}: the entry carries the candidate identity of the record", reqs=["DM-004", "DM-021"])
    t.eq(entry["status"], "published", f"{label}: status published", reqs="DM-017")
    t.check(any(r["version"] == version for r in ln["releases"]), f"{label}: the new entry is shown", reqs="DM-017")
    for other in mold["lines"]:
        if other["line"] != line:
            t.eq(M.line_of(mnew, other["line"]), other, f"{label}: the other line's entries and current pointer are equal", reqs=["DM-017", "DM-063"])
    old_entries = {r["version"]: r for r, _ in M.entries(M.line_of(mold, line))}
    t.eq({v: r for v, r in {r["version"]: r for r, _ in M.entries(ln)}.items() if v in old_entries}, old_entries, f"{label}: every old entry is carried forward unchanged", reqs=["DM-017", "DM-063"])
    prefix = ln["archivePath"] + version + "/"
    la = remote_listing(bare, after)
    files = {p[len(prefix):] for p in la if p.startswith(prefix)}
    t.check({"index.html", "index.json", "llms.txt", "sitemap.xml", "candidate.json"} <= files, f"{label}: the archive has the required files", reqs="DM-020")
    adir = extract(bare, after, prefix, ctx.work / f"x-{ctx.n}-{version}-arch")
    ctx.n += 1
    t.eq(entry["docsTreeSha256"], M.tree_digest(adir), f"{label}: docsTreeSha256 is the digest of the published directory", reqs=["DM-021", "DM-022"])
    stamp = json.loads((adir / "candidate.json").read_text()) if (adir / "candidate.json").is_file() else {}
    t.eq(js.validate(stamp, t.c.schema("candidate-stamp"))[:3], [], f"{label}: the stamp validates under candidate-stamp.schema.json", reqs="DM-021")
    t.eq((stamp.get("role"), stamp.get("version"), stamp.get("candidateId"), stamp.get("sourceTree")), ("archive", version, entry["candidate"]["candidateId"], record["sourceTree"]), f"{label}: the stamp names the candidate", reqs=["DM-021", "DM-022"])
    t.eq(stamp.get("treeSha256"), entry["docsTreeSha256"], f"{label}: the stamp digest equals the manifest digest", reqs="DM-022")
    t.check(bool(stamp.get("builtWith", {}).get("hugo")) and bool(stamp.get("builtWith", {}).get("theme", {}).get("version")), f"{label}: the stamp records the Hugo and theme versions", reqs="DM-031")
    prof = profile_of(src)
    base_url = mnew["siteBase"] + prefix
    res = t.dm(["archive", "check", adir, "--manifest", ma_path(ctx, bare, after), "--profile", prof, "--role", "archive", "--line", line, "--version", version,
                "--base-url", base_url, "--repo", src])
    t.check(res.exit == 0 and res.stdout.strip() != b"" and res.json().get("verdict") == "pass", f"{label}: the archive check of the staged archive passes with --repo at the candidate tree", reqs=["DM-070", "DM-007"], result=res)
    if ln["role"] == "preview":
        root = extract(bare, after, ln["currentPath"], ctx.work / f"x-{ctx.n}-{version}-root", drop_archives=True)
        ctx.n += 1
        rstamp = json.loads((root / "candidate.json").read_text()) if (root / "candidate.json").is_file() else {}
        want = version if newest else None
        if newest:
            t.eq((rstamp.get("role"), rstamp.get("version"), rstamp.get("candidateId")), ("preview-root", version, entry["candidate"]["candidateId"]), f"{label}: the preview root names the newest release", reqs=["DM-030"])
        res = t.dm(["archive", "check", root, "--manifest", ma_path(ctx, bare, after), "--profile", prof, "--role", "preview-root", "--line", line,
                    "--base-url", ln["current"]["url"], "--repo", src])
        t.check(res.exit == 0 and res.stdout.strip() != b"" and res.json().get("verdict") == "pass", f"{label}: the archive check of the preview root passes", reqs=["DM-030", "DM-070"], result=res)
    return True


def ma_path(ctx: Ctx, bare: Path, rev: str) -> Path:
    p = ctx.work / f"manifest-{rev[:8]}.json"
    p.write_bytes(remote_file(bare, rev, "releases.json"))
    return p


def refused(t: T, ctx: Ctx, bare: Path, before: str, res, label: str, code: int = 1, mention: str | None = None, reqs=("DM-072",), no_build: bool = False,
            calls_before: int | None = None) -> bool:
    ok = t.check(res.exit == code and not res.timed_out, f"{label}: exit {code}", reqs=list(reqs), result=res)
    unchanged(t, bare, before, label, res, reqs)
    if mention:
        t.check(mention in (res.out + res.err), f"{label}: the output names {mention}", reqs=list(reqs), result=res)
    if no_build and calls_before is not None:
        t.eq(ctx.env.hugo_calls(), calls_before, f"{label}: refused before any build", reqs=list(reqs))
    return ok


# ------------------------------------------------------------------ the journey
@journey("J-DM-10", ["DM-008", "DM-010", "DM-017", "DM-018", "DM-053", "DM-029", "DM-030", "DM-064", "DM-065", "DM-067", "DM-070", "DM-071", "DM-072", "DM-073", "DM-074", "DM-076", "DM-077", "DM-078", "DM-085", "DM-090"])
def j10(t: T):
    """J-DM-10 covers DM-008, DM-010, DM-017, DM-018, DM-029, DM-030, DM-053, DM-064, DM-065, DM-067, DM-070 to DM-074, DM-076 to DM-078, DM-085, DM-090: the deployment tool against local bare remotes."""
    if not t.need_gate():
        return
    ctx = get_ctx(t)
    main_remote_scenarios(t, ctx)
    v0_scenarios(t, ctx)
    from .matrix import chain_scenarios
    chain_scenarios(t, ctx)
    t.check(not (ctx.src1 / ".github" / "workflows").exists() and not (ctx.src0 / ".github" / "workflows").exists(), "no .github/workflows directory exists in the checkouts after the runs", reqs="DM-073")
    t.eq(git_out(["rev-parse", BRANCH], ctx.src1), ctx.planted, "the local branch of the publication branch name was never moved (no forced fetch)", reqs="DM-076")


def main_remote_scenarios(t: T, ctx: Ctx):
    env, src = ctx.env, ctx.src1
    R = ctx.remote("m03", "main")
    h0 = head(R)
    rec = ctx.rec(V_B2)
    calls = env.hugo_calls()
    with t.case("usage errors exit 2 before any build"):
        for label, args in (("--line v0.x from the v1 source tree", ["--line", "v0.x", "--version", V_V0, "--candidate", str(ctx.rec(V_B2)), "--yes"]),
                            ("a new alpha/beta without --candidate", ["--line", "v1.x", "--version", V_B2, "--yes"]),
                            ("a new stable release without --candidate", ["--line", "v1.x", "--version", "v1.2.0", "--yes"]),
                            ("a version that is not a version of the contract", ["--line", "v1.x", "--version", "v1.2.0-rc.1", "--candidate", str(rec), "--yes"]),
                            ("a version of another line", ["--line", "v1.x", "--version", "v0.35.9", "--candidate", str(rec), "--yes"])):
            res = env.run(src, R, args)
            refused(t, ctx, R, h0, res, label, code=2, reqs=("DM-073", "DM-090"), no_build=True, calls_before=calls)
        res = env.run(src, R, ["--line", "v0.x", "--yes"])
        refused(t, ctx, R, h0, res, "--line v0.x from the v1 source with no version", code=2, reqs=("DM-073",), no_build=True, calls_before=calls)
    with t.case("dry run"):
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B2, "--candidate", str(rec), "--dry-run"])
        t.check(res.exit == 0, "--dry-run exits 0", reqs="DM-071", result=res)
        unchanged(t, R, h0, "--dry-run", res, ("DM-071",))
        rep = run_json_report(res)
        if t.check(rep is not None, "the report is printed as JSON with a verdict", reqs="DM-065", result=res):
            t.eq(rep.get("verdict"), "pass", "the guard report passes", reqs="DM-065")
            t.eq(rep.get("authorizationChecked"), False, "authorizationChecked is false for a dry run", reqs="DM-077")
            t.eq(rep.get("pagesSourceChecked"), False, "pagesSourceChecked is false for a local-path remote", reqs="DM-077")
        t.check(bool(re.search(rf"^  A\t{re.escape(f'v1.x/{V_B2}/index.html')}$", res.err, re.M)) and bool(re.search(r"^  [AM]\treleases\.json$", res.err, re.M)),
                "the changed paths are printed (the archive's files and the manifest, as name-status lines)", reqs="DM-071", result=res)
        t.eq(git_out(["rev-parse", BRANCH], src), ctx.planted, "--dry-run left the local branch untouched", reqs="DM-071")
    with t.case("first deployment"):
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B2, "--candidate", str(rec), "--yes"])
        t.check(res.exit == 0, "the deployment exits 0", reqs="DM-070", result=res)
        rep = run_json_report(res)
        t.check(rep is not None and rep.get("verdict") == "pass" and rep.get("authorizationChecked") is True, "the printed report passes with authorizationChecked true", reqs=["DM-065", "DM-077"], result=res)
        if res.exit == 0:
            check_release(t, ctx, R, h0, src, "v1.x", V_B2, rec, "first run")
            # the v0 line is byte for byte what it was
            lb, la = remote_listing(R, h0), remote_listing(R, head(R))
            t.eq({p: v for p, v in la.items() if M.owner(p, remote_manifest(R, head(R)))[1] in ("v0.x",) or p.startswith("v0.x/")}, {p: v for p, v in lb.items() if M.owner(p, remote_manifest(R, h0))[1] in ("v0.x",) or p.startswith("v0.x/")}, "v0 root and v0 archives are equal after the v1 deployment", reqs=["DM-064", "DM-061"])
    h1 = head(R)
    with t.case("repeat"):
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B2, "--candidate", str(rec), "--yes"])
        t.check(res.exit == 0, "a repeat exits 0", reqs=["DM-008", "DM-072"], result=res)
        unchanged(t, R, h1, "repeat", res, ("DM-008", "DM-072"))
    with t.case("another candidate for the same version"):
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B2, "--candidate", str(ctx.rec(V_B2, "b")), "--yes"])
        refused(t, ctx, R, h1, res, "another candidate", mention="manifest_identity_changed", reqs=("DM-008",))
    rec3 = ctx.rec(V_B3)
    with t.case("dirty worktree"):
        f = src / "CONTRIBUTING.md"
        original = f.read_bytes()
        f.write_bytes(original + b"\nlocal edit\n")
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B3, "--candidate", str(rec3), "--yes"])
        refused(t, ctx, R, h1, res, "dirty worktree", reqs=("DM-005", "DM-072"))
        f.write_bytes(original)
        t.eq(git_out(["status", "--porcelain"], src), "", "the source worktree is clean again", reqs="DM-005")
    with t.case("the tree of HEAD is not the record's"):
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B3, "--candidate", str(ctx.rec(V_B3, "wrongtree")), "--yes"])
        refused(t, ctx, R, h1, res, "wrong tree", reqs=("DM-005", "DM-072"))
    with t.case("failing build"):
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B3, "--candidate", str(rec3), "--yes"], extra={"DM_HUGO_FAIL": "1"})
        refused(t, ctx, R, h1, res, "failing build", reqs=("DM-072", "DM-070"))
    with t.case("failing guard"):
        stray = ctx.remote("m03", "stray")
        wt = ctx.work / f"stray-wt-{ctx.n}"
        git_out(["clone", "-q", str(stray), str(wt)], ctx.work)
        (wt / "v0.x" / "v0.35.99").mkdir()
        (wt / "v0.x" / "v0.35.99" / "index.html").write_text("<p>stray archive</p>\n")
        git_out(["add", "-A"], wt)
        git_out(["commit", "-q", "-m", "stray archive"], wt)
        git_out(["push", "-q", "origin", f"HEAD:{BRANCH}"], wt)
        sh = head(stray)
        res = env.run(src, stray, ["--line", "v1.x", "--version", V_B3, "--candidate", str(rec3), "--yes"])
        refused(t, ctx, stray, sh, res, "guard failure (an archive without an entry)", reqs=("DM-065", "DM-017"))
    with t.case("SITE_BASE_URL differs from the manifest"):
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B3, "--candidate", str(rec3), "--yes"], extra={"SITE_BASE_URL": "https://example.invalid/other/"})
        refused(t, ctx, R, h1, res, "differing base URL", mention="site_base_mismatch", reqs=("DM-077",))
    with t.case("a killed run"):
        res = env.run_killable(src, R, ["--line", "v1.x", "--version", V_B3, "--candidate", str(rec3), "--yes"])
        set_hook(R, None)
        t.check(res.exit is None or res.exit != 0, "the run did not complete", reqs="DM-072", result=res)
        unchanged(t, R, h1, "killed run", res, ("DM-072",))
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B3, "--candidate", str(rec3), "--yes"])
        t.check(res.exit == 0, "repeating the command from the start completes it", reqs="DM-072", result=res)
        if res.exit == 0:
            check_release(t, ctx, R, h1, src, "v1.x", V_B3, rec3, "after the killed run")
    h2 = head(R)
    with t.case("another publisher advances the branch between the guard and the push"):
        R2 = ctx.remote("m03", "race")
        r0 = head(R2)
        race = empty_commit_on(R2, r0)
        set_hook(R2, "race", race)
        res = env.run(src, R2, ["--line", "v1.x", "--version", V_B2, "--candidate", str(rec), "--yes"])
        set_hook(R2, None)
        t.check(res.exit == 1, "the rejected push exits 1", reqs="DM-076", result=res)
        t.eq(head(R2), race, "the other publisher's commit is the head: nothing of the run was published", reqs=["DM-072", "DM-076"])
        t.check(not [u for u in updates(R2) if u["kind"] in ("nonff", "delete")], "no forced update or replacement was attempted", reqs="DM-076")
        res = env.run(src, R2, ["--line", "v1.x", "--version", V_B2, "--candidate", str(rec), "--yes"])
        t.check(res.exit == 0, "repeating from the start completes the deployment", reqs="DM-076", result=res)
        if res.exit == 0:
            check_release(t, ctx, R2, race, src, "v1.x", V_B2, rec, "after the race")
    with t.case("a symbolic link is injected into the staged tree"):
        R3 = ctx.remote("m03", "symlink")
        s0 = head(R3)
        res = env.run(src, R3, ["--line", "v1.x", "--version", V_B2, "--candidate", str(rec), "--yes"], extra={"DM_INJECT_SYMLINK": "1"})
        refused(t, ctx, R3, s0, res, "symbolic link in the staged tree", reqs=("DM-067",))
    with t.case("a dry run by a reader without push rights"):
        R4 = ctx.remote("m03", "reader")
        r4 = head(R4)
        git_out(["remote", "add", "readonly", str(R4)], src, check=False)
        git_out(["config", "remote.readonly.pushurl", "/nonexistent/no-push.git"], src)
        res = env.run(src, "readonly", ["--line", "v1.x", "--version", V_B2, "--candidate", str(rec), "--dry-run"])
        t.check(res.exit == 0, "a dry run needs no push right", reqs="DM-077", result=res)
        rep = run_json_report(res)
        t.check(rep is not None and rep.get("verdict") == "pass" and rep.get("authorizationChecked") is False, "and reports authorizationChecked false", reqs="DM-077", result=res)
        unchanged(t, R4, r4, "reader dry run", res, ("DM-071",))


def v0_scenarios(t: T, ctx: Ctx):
    env, src = ctx.env, ctx.src0
    R = ctx.remote("m03", "v0")
    h0 = head(R)
    rec = ctx.rec(V_V0)
    with t.case("v0.x from lts/v0"):
        calls = env.hugo_calls()
        res = env.run(src, R, ["--line", "v1.x", "--version", V_B2, "--candidate", str(ctx.rec(V_B2)), "--yes"])
        refused(t, ctx, R, h0, res, "--line v1.x from the lts/v0 tree", code=2, reqs=("DM-073", "DM-074"), no_build=True, calls_before=calls)
        res = env.run(src, R, ["--line", "v0.x", "--version", V_V0, "--yes"])
        refused(t, ctx, R, h0, res, "v0 release without --candidate", code=2, reqs=("DM-090", "DM-074"))
        res = env.run(src, R, ["--line", "v0.x", "--version", V_V0, "--candidate", str(rec), "--dry-run"])
        t.check(res.exit == 0, "the v0 dry run exits 0", reqs=["DM-071", "DM-074"], result=res)
        unchanged(t, R, h0, "v0 dry run", res, ("DM-071",))
        res = env.run(src, R, ["--line", "v0.x", "--version", V_V0, "--candidate", str(rec), "--yes"])
        t.check(res.exit == 0, "the v0 deployment exits 0", reqs=["DM-074", "DM-070"], result=res)
        if res.exit == 0:
            check_release(t, ctx, R, h0, src, "v0.x", V_V0, rec, "v0 run")
            la, lb = remote_listing(R, head(R)), remote_listing(R, h0)
            t.eq({p: v for p, v in la.items() if p.startswith("v1.x/")}, {p: v for p, v in lb.items() if p.startswith("v1.x/")}, "every v1 file is equal after the v0 deployment", reqs=["DM-064", "DM-074"])
            mnew, mold = remote_manifest(R, head(R)), remote_manifest(R, h0)
            t.eq(M.line_of(mnew, "v1.x"), M.line_of(mold, "v1.x"), "every v1 entry and the v1 current pointer are equal", reqs=["DM-064", "DM-074"])
            h1 = head(R)
            res = env.run(src, R, ["--line", "v0.x", "--version", V_V0, "--candidate", str(rec), "--yes"])
            t.check(res.exit == 0, "a v0 repeat exits 0", reqs="DM-008", result=res)
            unchanged(t, R, h1, "v0 repeat", res, ("DM-008",))
    # round 2 O9: the repeat of a LEGACY entry is judged by its tree digest alone and says so (a legacy entry has no identity to compare)
    with t.case("v0 repeat of a legacy entry"):
        R3 = ctx.remote("m03", "v0legacy")
        legacy = next((r["version"] for r, _ in M.entries(M.line_of(remote_manifest(R3, head(R3)), "v0.x")) if r["identity"] == "legacy"), None)
        if t.check(legacy is not None, "the fixture holds a legacy v0 entry", reqs="DM-008"):
            lrec = json.loads(rec.read_text())
            lrec["version"] = legacy
            lfile = ctx.work / f"legacy-{legacy}.record.json"
            lfile.write_text(json.dumps(lrec))
            h3 = head(R3)
            res = env.run(src, R3, ["--line", "v0.x", "--version", legacy, "--candidate", str(lfile), "--yes"])
            t.check(res.exit == 0 and "legacy entry" in res.err and "same candidate" not in res.err, "the repeat of a legacy entry exits 0 and names it a legacy entry", reqs="DM-008", result=res)
            unchanged(t, R3, h3, "legacy repeat", res, ("DM-008",))
    # round 2 O6: the root of the v0 line is an area like the preview root: its old files go when a v0 release rebuilds it
    with t.case("the v0 root drops its stale files"):
        R2 = ctx.remote("m03", "v0stale")
        wc = ctx.work / "plant-v0stale"
        shutil.rmtree(wc, ignore_errors=True)
        git_out(["clone", "-q", "--branch", BRANCH, str(R2), str(wc)], ctx.work)
        for rel in ("stale-section/index.html", "stale-root-file.txt"):
            (wc / rel).parent.mkdir(parents=True, exist_ok=True)
            (wc / rel).write_text("a page of an earlier v0 build\n")
        git_out(["add", "-A"], wc)
        git_out(["commit", "-qm", "plant stale v0 root files"], wc)
        git_out(["push", "-q", "origin", BRANCH], wc)
        planted_files = remote_listing(R2, head(R2))
        t.check("stale-section/index.html" in planted_files and "stale-root-file.txt" in planted_files, "the stale files are on the remote before the deployment", reqs="DM-070")
        res = env.run(src, R2, ["--line", "v0.x", "--version", V_V0, "--candidate", str(rec), "--yes"])
        if t.check(res.exit == 0, "the v0 deployment onto a branch with stale root files exits 0", reqs=["DM-074", "DM-070"], result=res):
            after_files = remote_listing(R2, head(R2))
            t.eq(sorted(p for p in ("stale-section/index.html", "stale-root-file.txt") if p in after_files), [], "the stale files of the v0 root are gone", reqs=["DM-070", "DM-074"])
            t.check(any(p.startswith(f"v0.x/{V_V0}/") for p in after_files) and "index.html" in after_files, "the new archive and the rebuilt root are there", reqs="DM-070")
