#!/usr/bin/env python3
"""A fake scripts/maintain.sh docs-deploy for the unit tests. It follows interfaces.json `deploy` closely enough that the
J-DM-10 to J-DM-13 journeys can run against it; archives are the fixture trees rewritten for the new version.

usage: fake_deploy.py MUTATIONS ARGS... (run in the source worktree). Mutations (comma list or "-"):
  force_push        pushes with --force-with-lease semantics replaced by --force and retries a rejected push forcibly
  force_fetch       moves the local branch with a forced fetch (+gh-pages:gh-pages)
  no_dirty_check    deploys from a dirty worktree
  wrong_tree_ok     ignores the tree of the record
  skip_guard        does not run the guard
  rewrite_archive   re-writes an existing archive when the version is repeated
  no_noop           commits again when nothing changes
  dry_run_pushes    pushes although --dry-run
  empty_on_noncandidate  (unused)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
sys.path.insert(0, str(REPO / "scripts" / "spec"))
import docs_matrix_reference as R  # noqa: E402

MUT = set(filter(None, sys.argv[1].split(","))) if sys.argv[1] != "-" else set()
ARGV = sys.argv[2:]
SRC = Path.cwd()
SPEC = SRC / "docs" / "specs" / "docs-matrix" / "v1"
FX = SPEC / "fixtures"
DM = str(SRC / "scripts" / "docs-matrix")
ENV = os.environ
REMOTE = ENV.get("PAGES_REMOTE", "origin")
BRANCH = ENV.get("PAGES_BRANCH", "gh-pages")
NULL = "0" * 40


def die(code, msg):
    sys.stderr.write(msg + "\n")
    sys.exit(code)


def sh(argv, cwd=None, check=True, input=None):
    cp = subprocess.run(argv, cwd=cwd or SRC, capture_output=True, input=input, env=dict(ENV))
    if check and cp.returncode != 0:
        die(1, f"{' '.join(map(str, argv))} failed: {cp.stderr.decode()[:300]}")
    return cp


def git(args, cwd=None, check=True):
    return sh(["git", *args], cwd, check).stdout.decode().strip()


def dm(args, check=True):
    cp = sh([DM, *map(str, args)], check=False)
    if check and cp.returncode != 0:
        die(1, f"docs-matrix {' '.join(map(str, args))} failed: {cp.stdout.decode()[:300]}{cp.stderr.decode()[:300]}")
    return cp


def canon(m):
    return json.dumps(m, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def parse():
    o = {"line": None, "version": None, "candidate": None, "withdraw": None, "unlist": None, "migrate": False, "yes": False, "dry": False}
    a, i = ARGV, 0
    while i < len(a):
        k = a[i]
        if k in ("--line", "--version", "--candidate", "--withdraw", "--unlist"):
            if i + 1 >= len(a):
                die(2, f"{k} needs a value")
            o[k[2:]] = a[i + 1]
            i += 2
        elif k == "--migrate":
            o["migrate"] = True
            i += 1
        elif k == "--yes":
            o["yes"] = True
            i += 1
        elif k == "--dry-run":
            o["dry"] = True
            i += 1
        else:
            die(2, f"Unknown argument: {k}")
    return o


def main():
    o = parse()
    prof_path = SRC / "docs-site" / "docs-matrix.json"
    if not prof_path.is_file():
        die(2, "no site profile")
    prof = json.loads(prof_path.read_text())
    if not o["line"]:
        die(2, "--line is required")
    if o["line"] != prof["line"]:
        die(2, f"this source tree publishes {prof['line']}, not {o['line']}")
    ver = o["version"]
    if ver:
        if not R.VERSION_RE.match(ver):
            die(2, f"{ver} is not a version of the contract")
        if f"v{R.parse_version(ver)[0]}.x" != o["line"]:
            die(2, "--version must belong to --line")
        if not o["candidate"]:
            die(2, "--candidate is required with --version")
    if o["candidate"] and not Path(o["candidate"]).is_file():
        die(1, f"candidate record {o['candidate']} not found")
    ops = [x for x in (ver, o["withdraw"], o["unlist"], o["migrate"] or None) if x]
    if len(ops) > 1:
        die(2, "one operation per run")
    rebuild = not ops
    if rebuild and not o["candidate"]:
        die(2, "the preview line without --version needs --candidate")
    public = Path(tempfile.mkdtemp(prefix="fake-public-"))
    bp = sh(["hugo", "--destination", str(public)], check=False)  # the build: the unit tests count these calls
    if bp.returncode != 0:
        die(1, "the build failed")
    # preconditions
    if "no_dirty_check" not in MUT and git(["status", "--porcelain"]):
        die(1, "the source worktree is not clean")
    rec = json.loads(Path(o["candidate"]).read_text()) if o["candidate"] else None
    if rec and "wrong_tree_ok" not in MUT and git(["rev-parse", "HEAD^{tree}"]) != rec["sourceTree"]:
        die(1, "the tree of HEAD is not the sourceTree of the record")
    if "force_fetch" in MUT:
        sh(["git", "fetch", "-q", REMOTE, f"+{BRANCH}:{BRANCH}"], check=False)
    # fetch H and stage
    stage = Path(tempfile.mkdtemp(prefix="fake-stage-"))
    url = git(["remote", "get-url", REMOTE], check=False) if not os.path.exists(REMOTE) else REMOTE
    url = url or REMOTE
    sh(["git", "clone", "-q", "--no-checkout", url, str(stage)])
    git(["checkout", "-q", "--detach", f"origin/{BRANCH}"], cwd=stage)
    git(["config", "user.name", "fake"], cwd=stage)
    git(["config", "user.email", "fake@example.invalid"], cwd=stage)
    h = git(["rev-parse", "HEAD"], cwd=stage)
    old_m = json.loads((stage / "releases.json").read_text())
    site_base = ENV.get("SITE_BASE_URL", old_m["siteBase"])
    if site_base != old_m["siteBase"]:
        die(1, "site_base_mismatch: SITE_BASE_URL differs from the manifest")
    if old_m["schemaVersion"] == 1 and not o["migrate"]:
        die(1, "migration_required: the manifest is schema version 1")
    if old_m["schemaVersion"] == 2 and o["migrate"]:
        die(1, "migration_required: the manifest is already schema version 2")
    work = Path(tempfile.mkdtemp(prefix="fake-work-"))
    old_path = work / "old.json"
    old_path.write_text(json.dumps(old_m))
    # new manifest
    new_m = None
    root_from = None   # (record, kind) for the preview/current area
    archive = None
    if o["migrate"]:
        lst = work / "listing.json"
        lst.write_text(json.dumps({"schema": "docs-matrix.site-listing/v1", "files": listing(stage)}))
        out = dm(["manifest", "migrate", old_path, "--lines", FX / "manifests" / "legacy-line-config.json", "--listing", lst])
        new_m = json.loads(out.stdout)
        root_from = ("empty", None)
    else:
        ln = next(l for l in old_m["lines"] if l["line"] == o["line"])
        if ver:
            ex = [r for r, _ in R.entries(ln) if r["version"] == ver]
            cid = R.candidate_id(ver, rec["sourceTree"], rec["binaries"])
            if ex:
                if ex[0].get("identity") == "candidate" and ex[0]["candidate"]["candidateId"] == cid and "rewrite_archive" not in MUT:
                    print("nothing to change: the version is already published")
                    sys.exit(0)
                if ex[0].get("identity") != "candidate" or ex[0]["candidate"]["candidateId"] != cid:
                    die(1, "manifest_identity_changed: the version exists with another identity")
            kind = {"alpha": "alpha", "beta": "beta", "stable": "stable"}[R.channel_of(ver)]
            archive = ("archive", gen(kind, ver, rec, old_m, ln, work))
            newest_shown = max((r["version"] for r in ln["releases"]), key=R.precedence, default=None)
            backfill = newest_shown is not None and R.precedence(ver) < R.precedence(newest_shown)
            stamp = work / "stamp.json"
            stamp.write_text((archive[1] / "candidate.json").read_text())
            nxt = dm(["manifest", "next", "--previous", old_path, "--candidate", o["candidate"], "--stamp", stamp])
            new_m = json.loads(nxt.stdout)
            if not backfill:
                root_from = ("root", rec)
        elif o["withdraw"] or o["unlist"]:
            v = o["withdraw"] or o["unlist"]
            new_m = json.loads(json.dumps(old_m))
            nl = next(l for l in new_m["lines"] if l["line"] == o["line"])
            shown = [r for r in nl["releases"] if r["version"] == v]
            hidden = [r for r in nl["hidden"] if r["version"] == v]
            if o["unlist"]:
                if not shown:
                    die(1, "no such shown entry")
                nl["releases"].remove(shown[0])
                nl["hidden"].append(shown[0])
            else:
                if shown:
                    e = shown[0]
                    nl["releases"].remove(e)
                    nl["hidden"].append(e)
                elif hidden and hidden[0]["status"] == "published":
                    e = hidden[0]
                else:
                    die(1, "no such entry to withdraw")
                e["status"] = "withdrawn"
            nl["hidden"].sort(key=lambda r: R.precedence(r["version"]), reverse=True)
            if nl["role"] == "preview" and nl["current"]["release"] == v:
                rest = nl["releases"]
                nl["current"]["release"] = rest[0]["version"] if rest else None
                if rest:
                    if not rec or rec["version"] != rest[0]["version"] or git(["rev-parse", "HEAD^{tree}"]) != rec["sourceTree"]:
                        die(2, "--candidate must be the record of the new newest release")
                    root_from = ("root", rec)
                else:
                    root_from = ("empty", None)
        else:  # rebuild of the preview root
            if ln["role"] != "preview":
                die(2, "only a preview line is rebuilt without --version")
            if ln["current"]["release"] != rec["version"]:
                die(2, "the record is not that of the newest release")
            new_m = json.loads(json.dumps(old_m))
            root_from = ("root", rec)
    new_path = work / "new.json"
    new_path.write_text(canon(new_m))
    # write the stage
    nl = next(l for l in new_m["lines"] if l["line"] == o["line"])
    if archive and (stage / nl["archivePath"] / ver).exists() and "rewrite_archive" not in MUT:
        die(1, "the archive exists")
    if archive:
        dst = stage / nl["archivePath"] / ver
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(archive[1], dst, symlinks=True)
    if root_from:
        replace_current(stage, nl, new_m, root_from, o, work, prof)
    if public.exists() and any(public.iterdir()):
        shutil.copytree(public, stage / nl["currentPath"], symlinks=True, dirs_exist_ok=True)
    (stage / "releases.json").write_text(canon(new_m))
    (stage / "releases").mkdir(exist_ok=True)
    (stage / "releases" / "index.html").write_text(dm(["site", "releases-page", "--manifest", new_path]).stdout.decode())
    (stage / ".nojekyll").write_text("")
    git(["add", "-A", "-f"], cwd=stage)
    if git(["status", "--porcelain"], cwd=stage) == "" and "no_noop" not in MUT:
        print("nothing to change")
        sys.exit(0)
    subject = f"docs: deploy {o['line']}" + (f" {ver}" if ver else "")
    trailers = (f"Source-Repository: {git(['remote', 'get-url', 'origin'], check=False)}\nSource-Commit: {git(['rev-parse', 'HEAD'])}\n"
                f"Source-Tree: {git(['rev-parse', 'HEAD^{tree}'])}\nGenerator: hugo v0.165.0 brand-theme-hugo-vanilla v0.3.4\nBuild-Timestamp-Policy: none")
    git(["commit", "-q", "-m", f"{subject}\n\n{trailers}"], cwd=stage)
    new_c = git(["rev-parse", "HEAD"], cwd=stage)
    report = {"verdict": "pass", "violations": []}
    if "skip_guard" not in MUT:
        bl, al = work / "bl.json", work / "al.json"
        bl.write_text(json.dumps({"schema": "docs-matrix.site-listing/v1", "files": listing(stage, h)}))
        al.write_text(json.dumps({"schema": "docs-matrix.site-listing/v1", "files": listing(stage)}))
        args = ["preserve", "check", "--before-listing", bl, "--after-listing", al, "--before-manifest", old_path, "--after-manifest", new_path, "--line", o["line"]]
        if ver:
            args += ["--version", ver]
        if o["migrate"]:
            args += ["--migrate", "--lines", FX / "manifests" / "legacy-line-config.json"]
        cp = dm(args, check=False)
        report = json.loads(cp.stdout or b'{"verdict":"fail","violations":[]}')
        if cp.returncode != 0:
            print(json.dumps(report))
            die(1, "the guard refused the deployment")
    report = dict(report, authorizationChecked=not o["dry"], pagesSourceChecked=False)
    changed = git(["diff", "--name-status", h, new_c], cwd=stage)
    print(json.dumps(report))
    print(changed)
    if o["dry"] and "dry_run_pushes" not in MUT:
        sys.exit(0)
    if not o["yes"] and not o["dry"]:
        die(1, "not confirmed")
    # authorization: the remote must accept a push of the branch (named remotes use their push URL)
    push_target = REMOTE
    if not os.path.exists(REMOTE):
        probe = sh(["git", "-C", str(SRC), "ls-remote", "--get-url", REMOTE], check=False)
        push_url = git(["config", f"remote.{REMOTE}.pushurl"], check=False) or probe.stdout.decode().strip()
        if not os.path.isdir(push_url):
            die(1, f"not authorized: cannot push to {push_url}")
        push_target = push_url
    force = ["--force"] if "force_push" in MUT else []
    cp = sh(["git", "push", "-q", *force, push_target, f"{new_c}:refs/heads/{BRANCH}"], cwd=stage, check=False)
    if cp.returncode != 0 and "force_push" in MUT:
        cp = sh(["git", "push", "-q", "--force", push_target, f"+{new_c}:refs/heads/{BRANCH}"], cwd=stage, check=False)
    if cp.returncode != 0:
        die(1, "the push was rejected: " + cp.stderr.decode()[:200])
    shutil.rmtree(stage, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)


def listing(repo, rev="HEAD"):
    files = {}
    out = subprocess.run(["git", "ls-tree", "-r", "-z", rev], cwd=repo, capture_output=True, check=True).stdout
    for rec in out.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, typ, oid = meta.decode().split()
        import hashlib
        blob = subprocess.run(["git", "cat-file", "blob", oid], cwd=repo, capture_output=True, check=True).stdout if typ == "blob" else oid.encode()
        d = hashlib.sha256(blob).hexdigest()
        files[path.decode()] = d if mode == "100644" else {"mode": mode, "sha256": d}
    return files


MENU = re.compile(r'<details class="release-menu">.*?</details>\n?', re.S)


def regen_menus(root: Path, manifest: Path, active: str):
    prof = SRC / "docs-site" / "docs-matrix.json"
    menu = dm(["menu", "render", "--manifest", manifest, "--active-base", active, "--profile", prof, "--format", "html"]).stdout.decode()
    for p in root.rglob("*.html"):
        t = p.read_text()
        if MENU.search(t):
            p.write_text(MENU.sub(lambda m: menu, t))


def gen(kind, ver, rec, old_m, ln, work):
    """The archive tree of `ver`: a fixture tree rewritten for the new version."""
    fx = FX / "archives"
    srcname = {"alpha": "alpha-1", "beta": "beta-1", "stable": "v0-new", "root": "preview-root"}[kind]
    old = json.loads((fx / srcname / "candidate.json").read_text())
    out = Path(tempfile.mkdtemp(prefix="fake-gen-", dir=work)) / "t"
    shutil.copytree(fx / srcname, out)
    for d in list(out.iterdir()):
        if d.is_dir() and R.VERSION_RE.match(d.name):
            shutil.rmtree(d)
    base = old_m["siteBase"] + (ln["archivePath"] + ver + "/" if kind != "root" else ln["currentPath"])
    cid = R.candidate_id(ver, rec["sourceTree"], rec["binaries"])
    repl = [(old["baseURL"], base), (old["candidateId"], cid), (old["version"].replace(".", "-"), ver.replace(".", "-")), (old["version"], ver)]
    for p in out.rglob("*"):
        if p.is_file() and p.name != "candidate.json":
            tx = p.read_text()
            for a, b in repl:
                tx = tx.replace(a, b)
            p.write_text(tx)
    old_dir = out / old["releaseNotes"]["page"].rsplit("/", 1)[0]
    new_dir = out / rec["releaseNotes"]["page"].rsplit("/", 1)[0]
    if old_dir.exists() and old_dir != new_dir:
        new_dir.parent.mkdir(parents=True, exist_ok=True)
        old_dir.rename(new_dir)
    if kind == "root":
        mp = out / "docs" / "maintainers"
        mp.mkdir(parents=True, exist_ok=True)
        readme = (SRC / "docs-site" / "README.md").read_text() if (SRC / "docs-site" / "README.md").is_file() else ""
        import html as H
        gs = (out / "docs" / "getting-started" / "index.html").read_text()
        body = "".join(f"<p>{H.escape(l)}</p>" for l in readme.splitlines() if l.strip())
        (mp / "index.html").write_text(re.sub(r"<main>.*?</main>", lambda m: f"<main><h1>Maintainers</h1>{body}</main>", gs, flags=re.S).replace("<title>Getting started</title>", "<title>Maintainers</title>").replace("docs/getting-started/", "docs/maintainers/"))
    js_src = SRC / "docs-site" / "static" / "js" / "release-menu.js"
    (out / "js").mkdir(exist_ok=True)
    shutil.copy2(js_src, out / "js" / "release-menu.js")
    for p in out.rglob("index.html"):
        tx = p.read_text()
        if "release-menu.js" not in tx:
            p.write_text(tx.replace("</body>", f'<script src="{base}js/release-menu.js"></script></body>', 1))
    # the manifest the menus are rendered from is built later; a placeholder manifest with the new entry is used now
    return finish(out, kind, ver, rec, old, base, old_m, ln, work, cid)


def finish(out, kind, ver, rec, old, base, old_m, ln, work, cid):
    tmp_m = json.loads(json.dumps(old_m))
    tl = next(l for l in tmp_m["lines"] if l["line"] == ln["line"])
    entry = {"candidate": {"binaries": rec["binaries"], "candidateId": cid, "sourceTree": rec["sourceTree"]}, "channel": R.channel_of(ver),
             "docsTreeSha256": "0" * 64, "identity": "candidate", "status": "published", "url": old_m["siteBase"] + ln["archivePath"] + ver + "/", "version": ver}
    if not any(r["version"] == ver for r, _ in R.entries(tl)):
        tl["releases"].append(entry)
    tl["releases"].sort(key=lambda r: R.precedence(r["version"]), reverse=True)
    if tl["releases"]:
        tl["current"]["release"] = tl["releases"][0]["version"]
        if tl["role"] == "stable":
            tl["current"]["version"] = tl["releases"][0]["version"]
    tm = work / f"menu-{ver}-{kind}.json"
    tm.write_text(canon(tmp_m))
    regen_menus(out, tm, base)
    stamp = dict(old)
    stamp.update({"baseURL": base, "binaries": rec["binaries"], "candidateId": cid, "channel": R.channel_of(ver) if kind != "root" else old["channel"],
                  "journeys": rec["journeys"], "line": ln["line"], "releaseNotes": rec["releaseNotes"], "sourceTree": rec["sourceTree"], "version": ver})
    if kind == "root":
        stamp["channel"] = R.channel_of(ver)
    if (out / "candidate.json").exists():
        (out / "candidate.json").write_text(canon(stamp))
    digest = dm(["tree-digest", out] + (["--root-of-line"] if kind == "root" else [])).stdout.decode().strip()
    stamp["treeSha256"] = digest
    (out / "candidate.json").write_text(canon(stamp))
    return out


def replace_current(stage, nl, new_m, root_from, o, work, prof):
    kind, rec = root_from
    cur = nl["currentPath"]
    area = stage / cur if cur else stage
    keep = {"releases.json", ".nojekyll", "releases", ".git"} | {l["archivePath"].strip("/") for l in new_m["lines"]} | {l["currentPath"].strip("/") for l in new_m["lines"] if l["currentPath"]}
    for e in list(area.iterdir()):
        if cur == "" and e.name in keep:
            continue
        if cur != "" and (R.VERSION_RE.match(e.name)):
            continue
        shutil.rmtree(e) if e.is_dir() else e.unlink()
    area.mkdir(parents=True, exist_ok=True)
    mpath = work / "menu-final.json"
    mpath.write_text(canon(new_m))
    if kind == "empty":
        out = Path(tempfile.mkdtemp(dir=work)) / "e"
        dm(["site", "empty-preview", "--manifest", mpath, "--profile", SRC / "docs-site" / "docs-matrix.json", "--base-url", nl["current"]["url"], "--out", out])
        regen_menus(out, mpath, nl["current"]["url"])
        st = json.loads((out / "candidate.json").read_text())
        st["treeSha256"] = dm(["tree-digest", out, "--root-of-line"]).stdout.decode().strip()
        (out / "candidate.json").write_text(canon(st))
        tree = out
    elif nl["role"] == "preview":
        tree = gen("root", rec["version"], rec, new_m, nl, work)
        regen_menus(tree, mpath, nl["current"]["url"])
        st = json.loads((tree / "candidate.json").read_text())
        st["treeSha256"] = dm(["tree-digest", tree, "--root-of-line"]).stdout.decode().strip()
        (tree / "candidate.json").write_text(canon(st))
    else:  # a stable line: the current area is the legacy tree with the new menu
        tree = Path(tempfile.mkdtemp(dir=work)) / "c"
        shutil.copytree(FX / "archives" / "v0-legacy", tree)
        regen_menus(tree, mpath, nl["current"]["url"])
        (tree / "js").mkdir(exist_ok=True)
        shutil.copy2(SRC / "docs-site" / "static" / "js" / "release-menu.js", tree / "js" / "release-menu.js")
        for p in tree.rglob("index.html"):
            tx = p.read_text()
            if "release-menu.js" not in tx:
                p.write_text(tx.replace("</body>", f'<script src="{nl["current"]["url"]}js/release-menu.js"></script></body>', 1))
        (tree / "version.txt").write_text(f"current release {nl['current']['release']}\n")
    shutil.copytree(tree, area, symlinks=True, dirs_exist_ok=True)


if __name__ == "__main__":
    main()
