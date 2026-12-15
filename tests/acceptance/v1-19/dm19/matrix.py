"""The documentation matrix of J-DM-11 and J-DM-12, built by the deployment tool itself, and the migration and withdrawal chain of J-DM-10.

The build route of the contract is `scripts/build-docs.sh`; its command line is not part of the contract (SPEC DEFECT SD-4), so
the matrix is built by the one documented entry point that runs it, `scripts/maintain.sh docs-deploy`, into local bare remotes.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import model as M
from .core import T
from .j_deploy import (Ctx, V_A, V_B, V_OLD, V_V0, V_B2, ma_path, check_commit, check_release, profile_of, refused, run_json_report, unchanged,
                       get_ctx)
from .site import BRANCH, commit_info, copy_bare, extract, git_out, head, remote_file, remote_listing, remote_manifest, set_hook, updates


class StepFailed(Exception):
    pass


def step(t: T, ctx: Ctx, bare: Path, src: Path, args: list[str], label: str, reqs) -> str:
    """Run one deployment that is expected to push; returns the previous head."""
    before = head(bare)
    res = ctx.env.run(src, bare, args)
    if not t.check(res.exit == 0, f"{label}: exits 0", reqs=reqs, result=res):
        raise StepFailed(label)
    if not t.check(head(bare) != before, f"{label}: a commit was pushed", reqs=reqs, result=res):
        raise StepFailed(label)
    return before


def entry_state(m: dict, line: str, version: str):
    ln = M.line_of(m, line)
    for r, shown in M.entries(ln):
        if r["version"] == version:
            return ("shown" if shown else "hidden", r["status"], r)
    return None


def migration_step(t: T, ctx: Ctx, R: Path, verify: bool) -> None:
    env, src = ctx.env, ctx.src1
    h0 = head(R)
    old_listing = remote_listing(R, h0)
    old_manifest = remote_manifest(R, h0)
    if verify:
        with t.case("migration"):
            res = env.run(src, R, ["--line", "v1.x", "--migrate", "--dry-run"])
            t.check(res.exit == 0, "--migrate --dry-run exits 0", reqs=["DM-018", "DM-071"], result=res)
            unchanged(t, R, h0, "migration dry run", res, ("DM-071",))
            rep = run_json_report(res)
            t.check(rep is not None and rep.get("verdict") == "pass", "the dry run prints a passing report", reqs="DM-065", result=res)
            # without --migrate the schema version 1 site is refused
            res = env.run(src, R, ["--line", "v1.x", "--version", V_A, "--candidate", str(ctx.rec(V_A)), "--yes"])
            refused(t, ctx, R, h0, res, "a schema version 1 manifest without --migrate", reqs=("DM-018",))
    before = step(t, ctx, R, src, ["--line", "v1.x", "--migrate", "--yes"], "migration", ["DM-018"])
    if not verify:
        return
    with t.case("migration"):
        after = head(R)
        mnew = check_commit(t, ctx, R, before, after, src, "v1.x", None, "migration", False, migrate=True)
        la = remote_listing(R, after)
        t.eq({p: v for p, v in old_listing.items() if p.startswith("v0.x/") or p.startswith("v1.x/v1.")}, {p: la.get(p) for p in old_listing if p.startswith("v0.x/") or p.startswith("v1.x/v1.")}, "every old archive is kept byte for byte", reqs=["DM-018", "DM-029"])
        exp_new = {}
        for ol in old_manifest["lines"]:
            for r in ol["releases"]:
                exp_new[(ol["line"], r["version"])] = M.listing_digest(old_listing, r["url"][len(old_manifest["siteBase"]):])
        got = {}
        for ln in mnew["lines"]:
            for r, shown in M.entries(ln):
                got[(ln["line"], r["version"])] = (r["identity"], r["status"], shown, r["docsTreeSha256"], ln["role"])
        t.eq(sorted(got), sorted(exp_new), "every old entry is an entry of the migrated manifest", reqs=["DM-018", "DM-017"])
        t.check(all(v[0] == "legacy" for v in got.values()), "every old entry is identity legacy", reqs="DM-018")
        t.eq({k: v[3] for k, v in got.items()}, exp_new, "docsTreeSha256 of every legacy entry is the digest of its directory as migrated", reqs="DM-018")
        t.check(all((v[1], v[2]) == ("withdrawn", False) for k, v in got.items() if v[4] == "preview"), "the old v1 alpha is hidden and withdrawn", reqs="DM-018")
        t.check(all((v[1], v[2]) == ("published", True) for k, v in got.items() if v[4] == "stable"), "the v0 entries stay shown and published", reqs="DM-018")
        migrated = ctx.work / "expected-migrated.json"
        lf = ctx.work / "expected-listing.json"
        lf.write_text(json.dumps(M.listing_doc(old_listing)))
        mo = ctx.work / "old-manifest.json"
        mo.write_bytes(remote_file(R, before, "releases.json"))
        res = t.dm(["manifest", "migrate", mo, "--lines", t.fx("manifests/legacy-line-config.json"), "--listing", lf])
        t.check(res.exit == 0 and res.stdout == remote_file(R, after, "releases.json"), "the pushed manifest is exactly the migration of the old one", reqs="DM-018", result=res)
        root = {p[len("v1.x/"):] for p in la if p.startswith("v1.x/") and not M.is_archive_dir_name(p.split("/")[1])}
        t.eq(sorted(root), ["candidate.json", "index.html"], "the old preview root was replaced by the empty state (index.html and candidate.json only)", reqs="DM-018")
        rdir = extract(R, after, "v1.x/", ctx.work / "x-empty-root", drop_archives=True)
        res = t.dm(["archive", "check", rdir, "--manifest", ma_path(ctx, R, after), "--profile", profile_of(src), "--role", "preview-root",
                    "--line", "v1.x", "--base-url", M.line_of(mnew, "v1.x")["current"]["url"]])
        t.check(res.exit == 0, "the empty-state preview root passes the archive check", reqs=["DM-030", "DM-018"], result=res)
        t.check("No prerelease has been published yet." in (rdir / "index.html").read_text(), "the empty state says so", reqs="DM-030")
        t.eq(json.loads((rdir / "candidate.json").read_text()).get("candidateId"), None, "the empty-state stamp has every candidate member null", reqs="DM-030")
        changed = {p for p in set(old_listing) | set(la) if old_listing.get(p) != la.get(p)}
        t.check(all(p in ("releases.json", "releases/index.html", ".nojekyll") or p.startswith("v1.x/") for p in changed), "the migration touched only shared files and the preview line's current area", reqs=["DM-018", "DM-061"])
        res = env.run(src, R, ["--line", "v1.x", "--migrate", "--yes"])
        t.check(res.exit != 0 or head(R) == after, "migrate on a schema version 2 manifest changes nothing", reqs=["DM-018"], result=res)
        unchanged(t, R, after, "migrate repeat", res, ("DM-018",))


def build_matrix(t: T, ctx: Ctx, verify: bool) -> dict:
    """migration, alpha A, beta B, the v0 release, then the preview-root rebuild; returns the state of the matrix."""
    env = ctx.env
    R = ctx.remote("legacy", "matrix")
    state: dict = {"bare": R, "heads": {}}
    migration_step(t, ctx, R, verify)
    state["migrated"] = copy_bare(R, ctx.work / "matrix-migrated.git")
    state["heads"]["migrated"] = head(R)
    for key, ver in (("alpha", V_A), ("beta", V_B)):
        rec = ctx.rec(ver)
        before = step(t, ctx, R, ctx.src1, ["--line", "v1.x", "--version", ver, "--candidate", str(rec), "--yes"], f"matrix {ver}", ["DM-080"])
        if verify:
            with t.case(f"matrix {ver}"):
                check_release(t, ctx, R, before, ctx.src1, "v1.x", ver, rec, f"matrix {ver}")
        state["heads"][key] = head(R)
    rec = ctx.rec(V_V0)
    before = step(t, ctx, R, ctx.src0, ["--line", "v0.x", "--version", V_V0, "--candidate", str(rec), "--yes"], f"matrix {V_V0}", ["DM-080"])
    if verify:
        with t.case(f"matrix {V_V0}"):
            check_release(t, ctx, R, before, ctx.src0, "v0.x", V_V0, rec, f"matrix {V_V0}")
    state["heads"]["v0"] = head(R)
    with t.case("matrix preview-root rebuild"):
        recb = ctx.rec(V_B)
        before = step(t, ctx, R, ctx.src1, ["--line", "v1.x", "--candidate", str(recb), "--yes"], "rebuild of the preview root", ["DM-030"])
        if verify:
            after = head(R)
            check_commit(t, ctx, R, before, after, ctx.src1, "v1.x", None, "preview-root rebuild", False)
            t.eq(remote_file(R, after, "releases.json"), remote_file(R, before, "releases.json"), "a rebuild of the preview root leaves the manifest unchanged", reqs="DM-030")
            stamp = json.loads(remote_file(R, after, "v1.x/candidate.json"))
            t.eq((stamp.get("role"), stamp.get("version")), ("preview-root", V_B), "the rebuilt preview root names the newest release", reqs="DM-030")
    state["heads"]["rebuild"] = head(R)
    state["snapshot"] = copy_bare(R, ctx.work / "matrix-final.git")
    return state


def ensure_matrix(t: T) -> tuple[Ctx, dict] | None:
    """The matrix, built once per run (by J-DM-10 or by the first journey that needs it); None when a step failed."""
    ctx = get_ctx(t)
    if "matrix" not in t.tools.cache:
        try:
            t.tools.cache["matrix"] = build_matrix(t, ctx, verify=False)
        except StepFailed:
            t.tools.cache["matrix"] = None
    m = t.tools.cache["matrix"]
    return (ctx, m) if m else None


def chain_scenarios(t: T, ctx: Ctx):
    """J-DM-10: the migration, the matrix and then backfill, unlisting, withdrawal and the preview rebuild on the same remote."""
    try:
        state = build_matrix(t, ctx, verify=True)
    except StepFailed:
        t.tools.cache["matrix"] = None
        return
    t.tools.cache["matrix"] = state
    R, env, src = state["bare"], ctx.env, ctx.src1
    for label, args, version in (("backfill", ["--line", "v1.x", "--version", V_OLD, "--candidate", str(ctx.rec(V_OLD)), "--yes"], V_OLD),):
        with t.case(label):
            before = head(R)
            old_root = {p: v for p, v in remote_listing(R, before).items() if p.startswith("v1.x/") and not M.is_archive_dir_name(p.split("/")[1])}
            old_m = remote_manifest(R, before)
            res = env.run(src, R, args)
            if t.check(res.exit == 0 and head(R) != before, "a backfill of an older version publishes", reqs=["DM-030", "DM-017"], result=res):
                check_release(t, ctx, R, before, src, "v1.x", version, ctx.rec(version), "backfill", newest=False)
                after = head(R)
                new_root = {p: v for p, v in remote_listing(R, after).items() if p.startswith("v1.x/") and not M.is_archive_dir_name(p.split("/")[1])}
                t.eq(new_root, old_root, "the preview root is unchanged by a backfill", reqs="DM-030")
                t.eq(M.line_of(remote_manifest(R, after), "v1.x")["current"], M.line_of(old_m, "v1.x")["current"], "the current pointer is unchanged by a backfill", reqs="DM-030")
    with t.case("unlist"):
        before = head(R)
        res = env.run(src, R, ["--line", "v1.x", "--unlist", V_A, "--yes"])
        if t.check(res.exit == 0 and head(R) != before, "--unlist publishes", reqs="DM-078", result=res):
            after = head(R)
            mnew = check_commit(t, ctx, R, before, after, src, "v1.x", None, "unlist", False)
            st = entry_state(mnew, "v1.x", V_A)
            t.eq(st[:2] if st else None, ("hidden", "published"), "the entry is hidden and still published", reqs="DM-078")
            t.eq({p: v for p, v in remote_listing(R, before).items() if p.startswith(f"v1.x/{V_A}/")}, {p: v for p, v in remote_listing(R, after).items() if p.startswith(f"v1.x/{V_A}/")}, "no archive file changed", reqs=["DM-078", "DM-029"])
    with t.case("withdraw the newest release with a remaining release"):
        before = head(R)
        res = env.run(src, R, ["--line", "v1.x", "--withdraw", V_B, "--candidate", str(ctx.rec(V_OLD)), "--yes"])
        if t.check(res.exit == 0 and head(R) != before, "--withdraw publishes", reqs="DM-078", result=res):
            after = head(R)
            mnew = check_commit(t, ctx, R, before, after, src, "v1.x", None, "withdraw", False)
            st = entry_state(mnew, "v1.x", V_B)
            t.eq(st[:2] if st else None, ("hidden", "withdrawn"), "the entry is hidden and withdrawn", reqs="DM-078")
            t.eq({p: v for p, v in remote_listing(R, before).items() if p.startswith(f"v1.x/{V_B}/")}, {p: v for p, v in remote_listing(R, after).items() if p.startswith(f"v1.x/{V_B}/")}, "no archive file changed (the archive stays crawlable)", reqs=["DM-078", "DM-029"])
            stamp = json.loads(remote_file(R, after, "v1.x/candidate.json"))
            t.eq((stamp.get("role"), stamp.get("version")), ("preview-root", V_OLD), "the preview root was rebuilt from the record of the new newest release", reqs="DM-030")
            t.eq(M.line_of(mnew, "v1.x")["current"]["release"], V_OLD, "the current pointer names the new newest release", reqs="DM-030")
    with t.case("withdraw an unlisted entry"):
        before = head(R)
        res = env.run(src, R, ["--line", "v1.x", "--withdraw", V_A, "--yes"])
        if t.check(res.exit == 0 and head(R) != before, "an unlisted entry can be withdrawn", reqs="DM-078", result=res):
            st = entry_state(remote_manifest(R, head(R)), "v1.x", V_A)
            t.eq(st[:2] if st else None, ("hidden", "withdrawn"), "hidden and withdrawn", reqs="DM-078")
    with t.case("preview line without --version"):
        before = head(R)
        res = env.run(src, R, ["--line", "v1.x", "--candidate", str(ctx.rec(V_A)), "--yes"])
        refused(t, ctx, R, before, res, "a record that is not the newest release's", code=2, reqs=("DM-030",))
        res = env.run(src, R, ["--line", "v1.x", "--yes"])
        refused(t, ctx, R, before, res, "no record", code=2, reqs=("DM-030",))
        res = env.run(src, R, ["--line", "v1.x", "--candidate", str(ctx.rec(V_OLD)), "--yes"])
        t.check(res.exit == 0, "the record of the newest release rebuilds the root (or finds nothing to change)", reqs="DM-030", result=res)
    with t.case("withdraw the last release"):
        before = head(R)
        res = env.run(src, R, ["--line", "v1.x", "--withdraw", V_OLD, "--yes"])
        if t.check(res.exit == 0 and head(R) != before, "the last release can be withdrawn", reqs="DM-078", result=res):
            after = head(R)
            mnew = check_commit(t, ctx, R, before, after, src, "v1.x", None, "withdraw last", False)
            ln = M.line_of(mnew, "v1.x")
            t.eq((ln["releases"], ln["current"]["release"], ln["current"]["version"]), ([], None, "preview"), "no shown release and no current release remain", reqs="DM-030")
            la = remote_listing(R, after)
            root = sorted(p[len("v1.x/"):] for p in la if p.startswith("v1.x/") and not M.is_archive_dir_name(p.split("/")[1]))
            t.eq(root, ["candidate.json", "index.html"], "the preview root is the empty state", reqs="DM-030")
