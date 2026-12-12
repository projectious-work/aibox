#!/usr/bin/env python3
"""J-DM-11 and J-DM-12: build the documentation matrix and check it (needs Hugo, Go and Node: the gate image).

From a clean clone of the repository this builds, through scripts/build-docs.sh, the v1 preview root, an alpha archive and a
beta archive of test candidate records created from the clone (committed release notes and changelog pages, so every record
names the tree of a real commit), and, where a checkout of lts/v0 with the port applied is given, the v0 current site. It
then runs `archive check` on every tree, builds the alpha archive twice, compares the dropdown of the home page and of a
nested page of every site with `menu render`, and checks that the build refuses a dirty worktree and a wrong tree.

  python3 scripts/docs_matrix/matrix_check.py [--repo DIR] [--work DIR] [--v0-repo DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from docs_matrix import core, testkit  # noqa: E402
from docs_matrix.htmlpage import extract_menu  # noqa: E402

failures: list[str] = []
checks = 0


def check(cond: bool, what: str) -> None:
    global checks
    checks += 1
    if not cond:
        failures.append(what)
        print(f"FAIL {what}", file=sys.stderr)
    else:
        print(f"ok   {what}")


def run(cmd, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def add_release_files(src: Path, version: str) -> str:
    notes = src / "release-notes" / f"{version}.md"
    notes.parent.mkdir(exist_ok=True)
    notes.write_text(f"# aibox {version}\n\nTest candidate notes for {version}.\n")
    page = src / "docs-site/content/changelog" / f"release-{version.replace('.', '-')}.md"
    page.write_text(f'---\ntitle: "aibox {version}"\ndescription: "Release notes of {version}."\n---\n\n# aibox {version}\n\nRelease notes of {version}.\n')
    testkit.git(src, "add", "-A")
    testkit.git(src, "commit", "-q", "-m", f"test: candidate {version}")
    return core.sha256_hex(notes.read_bytes())


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=str(root))
    ap.add_argument("--work", default=None)
    ap.add_argument("--v0-repo", default=None)
    a = ap.parse_args()
    work = Path(a.work or tempfile.mkdtemp(prefix="docs-matrix-matrix-")).resolve()
    work.mkdir(parents=True, exist_ok=True)
    src = work / "src"
    if src.exists():
        shutil.rmtree(src)
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", a.repo, str(src)], check=True)
    env = {**os.environ, "HUGO_DOCS_DEPLOYMENT": "1"}
    checker = src / "scripts/docs-matrix"
    profile = src / "docs-site/docs-matrix.json"
    site_base = testkit.SITE_BASE
    v1_root = site_base + "v1.x/"

    # test candidates: alpha at commit A, beta at commit B (HEAD of the clone)
    recs, commits = {}, {}
    for v in ("v1.1.0-alpha.1", "v1.1.0-beta.1"):
        sha = add_release_files(src, v)
        tree = testkit.git(src, "rev-parse", "HEAD^{tree}")
        commit = testkit.git(src, "rev-parse", "HEAD")
        rec = testkit.make_record(v, "v1.x", tree, commit, sha)
        recs[v] = work / f"{v}.record.json"
        recs[v].write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
        commits[v] = commit

    def build(manifest: Path, base: str, dest: Path, record=None, cwd=src, extra_env=None):
        if dest.exists():
            shutil.rmtree(dest)
        cmd = [cwd / "scripts/build-docs.sh", *(["--candidate", record] if record else []), "--destination", dest]
        return run(cmd, env={**env, "DOCS_RELEASES_MANIFEST": str(manifest), "DOCS_BASE_URL": base, **(extra_env or {})}, cwd=cwd)

    manifest = testkit.initial_manifest()
    trees = {}      # name -> (dir, role, line, version, base, repo-for-check)
    for v in ("v1.1.0-alpha.1", "v1.1.0-beta.1"):
        testkit.git(src, "checkout", "-q", "--detach", commits[v])
        rec = json.loads(recs[v].read_text())
        placeholder = "0" * 64
        pre = core.next_manifest(manifest, rec, placeholder)
        pre_path = work / f"manifest-pre-{v}.json"
        testkit.write_manifest(pre_path, pre)
        base = f"{v1_root}{v}/"
        dest = work / f"archive-{v}"
        r = build(pre_path, base, dest, recs[v])
        check(r.returncode == 0, f"build of the archive {v}: {r.stderr[-300:] if r.returncode else 'ok'}")
        if r.returncode:
            continue
        stamp = json.loads((dest / "candidate.json").read_text())
        manifest = core.next_manifest(manifest, rec, stamp["treeSha256"])
        post_path = work / f"manifest-{v}.json"
        testkit.write_manifest(post_path, manifest)
        trees[f"archive {v}"] = (dest, "archive", "v1.x", v, base, post_path)
        check(stamp["builtWith"]["theme"]["version"] == "v0.3.4" and stamp["role"] == "archive", f"stamp of {v} names role and theme")
        # DM-032: a second build of the same candidate has the same digest
        if v == "v1.1.0-alpha.1":
            again = work / "archive-again"
            r2 = build(pre_path, base, again, recs[v])
            check(r2.returncode == 0 and json.loads((again / "candidate.json").read_text())["treeSha256"] == stamp["treeSha256"],
                  "two builds of the alpha archive have the same treeSha256")
    final = work / "manifest.json"
    testkit.write_manifest(final, manifest)
    check(run([checker, "manifest", "check", final]).returncode == 0, "the matrix manifest is valid")

    # the preview root: HEAD is the beta commit, the newest shown release
    testkit.git(src, "checkout", "-q", "--detach", commits["v1.1.0-beta.1"])
    dest = work / "preview-root"
    r = build(final, v1_root, dest, recs["v1.1.0-beta.1"])
    check(r.returncode == 0, f"build of the preview root: {r.stderr[-300:] if r.returncode else 'ok'}")
    if r.returncode == 0:
        trees["v1 preview root"] = (dest, "preview-root", "v1.x", None, v1_root, final)

    # DM-005: the build refuses a dirty worktree and a tree that is not the record's
    (src / "docs-site/content/dirty.md").write_text("---\ntitle: dirty\n---\n")
    r = build(final, v1_root, work / "dirty", recs["v1.1.0-beta.1"])
    check(r.returncode != 0 and "not clean" in r.stderr, "the build refuses a dirty worktree")
    (src / "docs-site/content/dirty.md").unlink()
    testkit.git(src, "checkout", "-q", "--detach", commits["v1.1.0-alpha.1"])
    r = build(final, v1_root, work / "wrong-tree", recs["v1.1.0-beta.1"])
    check(r.returncode != 0 and "sourceTree" in r.stderr, "the build refuses a HEAD whose tree is not the record's")
    testkit.git(src, "checkout", "-q", "--detach", commits["v1.1.0-beta.1"])

    # J-DM-11: the archive check of every tree, with the repository at the candidate tree
    for name, (d, role, line, version, base, used) in trees.items():
        if role == "current":
            continue
        args = [checker, "archive", "check", d, "--manifest", used, "--profile", profile, "--role", role, "--line", line,
                "--base-url", base, "--repo", src]
        if version:
            args += ["--version", version]
        r = run(args)
        check(r.returncode == 0, f"archive check of {name}: {(r.stdout.strip()[:400] + r.stderr[-300:]) if r.returncode else 'no violation'}")

    # the v0 current site, from a checkout of lts/v0 that carries the port
    if a.v0_repo:
        v0 = work / "v0-src"
        if v0.exists():
            shutil.rmtree(v0)
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", a.v0_repo, str(v0)], check=True)
        dest = work / "v0-current"
        r = build(final, site_base, dest, None, cwd=v0)
        check(r.returncode == 0, f"build of the v0 current site: {r.stderr[-300:] if r.returncode else 'ok'}")
        if r.returncode == 0:
            trees["v0 current"] = (dest, "current", "v0.x", None, site_base, final)

    # J-DM-12: the dropdown rendered by Hugo equals the model of `menu render` on the home page and a nested page
    for name, (d, role, line, version, base, used) in trees.items():
        want = json.loads(run([checker, "menu", "render", "--manifest", used, "--active-base", base, "--profile",
                               (v0 / "docs-site/docs-matrix.json") if name == "v0 current" else profile]).stdout)
        nested = sorted(p for p in d.rglob("index.html") if p.parent != d)
        for page in (d / "index.html", nested[0] if nested else None):
            if page is None:
                continue
            got = extract_menu(page.read_text())
            check(got == want, f"dropdown of {name}, {page.relative_to(d)} equals the model")
    # built from the same manifest, both lines show the same entries: the preview root and the v0 current site (DM-051)
    models = {n: extract_menu((d / "index.html").read_text()) for n, (d, *_r) in trees.items() if n in ("v1 preview root", "v0 current")}
    flat = {n: [(i["label"], i["href"], i["accessibleName"], i["badge"], i["candidateId"]) for g in m["groups"] for i in g["items"]]
            for n, m in models.items()}
    check(len({json.dumps(v) for v in flat.values()}) == 1, "every site lists the same entries in the same order")
    check(len({tuple(i["href"] for g in m["groups"] for i in g["items"] if i["current"]) for m in models.values()}) == len(models),
          "the active entry differs per site")
    check(len({i["href"] for n, (d, *_r) in trees.items() for i in [next(i for g in extract_menu((d / "index.html").read_text())["groups"]
                                                                          for i in g["items"] if i["current"])]}) == len(trees),
          "every built site has its own active entry")
    for name, (d, *_r) in trees.items():
        check("<script" not in (d / "index.html").read_text().split("release-menu__list")[1].split("</ul>")[0],
              f"the dropdown of {name} needs no script")
    shutil.rmtree(src / "docs-site/node_modules", ignore_errors=True)
    print(f"matrix check: {checks - len(failures)} of {checks} checks ok")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
