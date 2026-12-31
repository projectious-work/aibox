"""Deployment of one documentation line to the publication branch (interfaces.json deploy, DM-070 to DM-078, DM-090).

The deployment never touches the repository it runs from: it fetches the remote head H into a disposable repository, stages the
build output there, creates exactly one commit whose single parent is H, runs the guard on that exact commit and pushes it
once, as a fast-forward and without any force. Every failure before the push leaves the remote as it was.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from . import archive, buildcfg, core, gitio, guard, stamping
from .core import DocsMatrixError, norm_url
from .htmlpage import extract_menu
from .schemas import schema_errors

ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER_DIGEST = "0" * 64
WORKFLOWS = ".github/workflows/"


class Usage(DocsMatrixError):
    """Wrong arguments: exit 2 before any build and without side effect."""


class Refused(Exception):
    """A precondition, a check or the guard refused the deployment, or the push was rejected: exit 1, nothing published."""

    def __init__(self, message: str, report=None):
        super().__init__(message)
        self.report = report


def say(msg: str) -> None:
    sys.stderr.write(f"docs-deploy: {msg}\n")


def read_json_file(path, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Usage(f"cannot read {what} {path}: {exc}") from exc


# ---------------------------------------------------------------- plan
class Plan:
    """What this run does, derived from the arguments and the previous manifest."""

    def __init__(self):
        self.op = "refresh"           # publish | withdraw | unlist | migrate | refresh
        self.version = None
        self.record = None
        self.record_path = None
        self.root_record = None       # record the current area is rebuilt from, None for none or the empty state
        self.rebuild_root = False
        self.empty_root = False
        self.new_entry = False


def parse(a, profile):
    plan = Plan()
    if not a.line:
        raise Usage("--line is required")
    if a.line != profile["line"]:
        raise Usage(f"this source tree publishes only {profile['line']} (its profile): --line {a.line} is refused")
    ops = [name for name, val in (("publish", a.version), ("withdraw", a.withdraw), ("unlist", a.unlist), ("migrate", a.migrate)) if val]
    if len(ops) > 1:
        raise Usage("--version, --withdraw, --unlist and --migrate are exclusive")
    for opt, val in (("--version", a.version), ("--withdraw", a.withdraw), ("--unlist", a.unlist)):
        if val:
            if core.parse_version(val) is None:
                raise Usage(f"{opt} {val}: not a version of this contract (alpha, beta or stable; v<major>.<minor>.<patch>[-alpha.N|-beta.N])")
            if core.line_of(val) != a.line:
                raise Usage(f"{opt} {val} does not belong to {a.line}")
    if ops:
        plan.op = ops[0]
    plan.version = a.version or a.withdraw or a.unlist
    if a.candidate:
        plan.record_path = Path(a.candidate)
        plan.record = read_json_file(a.candidate, "the candidate record")
        errs = schema_errors("candidate-record", plan.record)
        if errs:
            raise Usage(f"{a.candidate} is not a candidate record: {errs[0]}")
        if plan.record["line"] != a.line:
            raise Usage(f"the candidate record is of line {plan.record['line']}, not {a.line}")
    if plan.op == "publish":
        if plan.record is None:
            raise Usage("--version needs --candidate: a release is published only from its candidate record")
        if plan.record["version"] != a.version:
            raise Usage(f"the candidate record is of {plan.record['version']}, not {a.version}")
    return plan


def decide(plan: Plan, prev, line: str):
    """Fill the plan from the previous manifest: the new entry, the current area and its record. Returns the manifest to build with."""
    ln = core.find_line(prev, line)
    preview = ln["role"] == "preview"
    shown_before = core.newest(ln["releases"])
    if plan.op == "migrate":
        if not preview:
            raise Usage("--migrate is run from the source tree of a preview line: it replaces that line's current area by the empty state")
        plan.rebuild_root = plan.empty_root = True
        return prev
    if plan.op == "publish":
        existing = [r for r, _ in core.entries(ln) if r["version"] == plan.version]
        plan.new_entry = not existing
        if plan.new_entry:
            top = core.newest(ln["releases"])
            if top is None or core.precedence(plan.version) > core.precedence(top["version"]):
                plan.rebuild_root, plan.root_record = True, plan.record
        return prev
    if plan.op in ("withdraw", "unlist"):
        status = "withdrawn" if plan.op == "withdraw" else "published"
        try:
            after, changed = core.hide_release(prev, line, plan.version, status)
        except DocsMatrixError as exc:
            raise Refused(str(exc)) from exc
        if not changed:
            return prev
        top = core.newest(core.find_line(after, line)["releases"])
        moved = (shown_before or {}).get("version") != (top or {}).get("version")
        if preview and moved:
            plan.rebuild_root = True
            if top is None:
                plan.empty_root = True
            else:
                if plan.record is None or plan.record["version"] != top["version"]:
                    raise Usage(f"the newest release becomes {top['version']}: pass its candidate record with --candidate to rebuild the preview root")
                plan.root_record = plan.record
        return after
    # refresh: rebuild the current area of the line
    if preview:
        if shown_before is None or plan.record is None or plan.record["version"] != shown_before["version"]:
            raise Usage("a preview line without --version is rebuilt only from the candidate record of its newest shown release "
                        "(--candidate); with no shown release there is nothing to rebuild")
        plan.rebuild_root, plan.root_record = True, plan.record
    else:
        plan.rebuild_root = True
        if plan.record is not None:
            cur = ln["current"]["release"]
            if plan.record["version"] != cur:
                raise Usage(f"the candidate record is of {plan.record['version']}, the current release of {line} is {cur}")
            plan.root_record = plan.record
    return prev


# ---------------------------------------------------------------- git, remote and probes
def run_git(cwd: Path, *args: str, env=None, check=True, input=None) -> subprocess.CompletedProcess:
    full_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}
    proc = subprocess.run(["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", "-c", "core.symlinks=true",
                           "-c", "core.fileMode=true", *args], capture_output=True, env=full_env, input=input)
    if check and proc.returncode != 0:
        raise Refused(f"git {args[0]} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc


def is_local_remote(url: str) -> bool:
    """Local means a file:// URL or an existing path (DM-077); every other form, an scp-style address and an SSH alias included, is hosted."""
    return url.startswith("file://") or os.path.exists(url)


def resolve_remote(name: str) -> str:
    """PAGES_REMOTE is a git remote path or URL, or the name of a remote of the source repository."""
    if os.path.exists(name) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", name) or re.match(r"^[^/@\s]+@[^/:\s]+:", name):
        return str(Path(name).resolve()) if os.path.exists(name) else name
    proc = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", name], capture_output=True, text=True)
    if proc.returncode != 0:
        raise Refused(f"PAGES_REMOTE {name} is neither a path, a URL nor a remote of this repository")
    return proc.stdout.strip()


def github_slug(url: str):
    m = re.match(r"^(?:https?://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    return (m[1], m[2]) if m else None


def pages_source_ok(url: str, branch: str) -> None:
    """A read-only probe that the Pages source of the repository is the publication branch at /. Every failure refuses."""
    slug = github_slug(url)
    if slug is None:
        raise Refused(f"cannot probe the Pages source of {redact(url)}: it is not a GitHub repository URL")
    api = f"repos/{slug[0]}/{slug[1]}/pages"
    doc = None
    if shutil.which("gh"):
        proc = subprocess.run(["gh", "api", api], capture_output=True, text=True)
        if proc.returncode == 0:
            doc = proc.stdout
    if doc is None:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        req = urllib.request.Request(f"https://api.github.com/{api}", headers={"Accept": "application/vnd.github+json", "User-Agent": "docs-matrix"})
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 - fixed https host
                doc = resp.read().decode()
        except Exception as exc:  # noqa: BLE001 - every probe failure refuses
            raise Refused(f"the Pages source probe failed: {exc}") from exc
    try:
        src = json.loads(doc)["source"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Refused("the Pages source probe returned no source") from exc
    if src.get("branch") != branch or src.get("path") != "/":
        raise Refused(f"the Pages source is {src.get('branch')} at {src.get('path')}, not {branch} at /")


def redact(url: str) -> str:
    return re.sub(r"(https?://)[^/@]+@", r"\1", url)


# ---------------------------------------------------------------- building
def build(root: Path, manifest_path: Path, base_url: str, dest: Path, record_path):
    cmd = [str(root / "scripts/build-docs.sh"), *(["--candidate", str(record_path)] if record_path else []), "--destination", str(dest)]
    env = {**os.environ, "DOCS_RELEASES_MANIFEST": str(manifest_path), "DOCS_BASE_URL": base_url, "HUGO_DOCS_DEPLOYMENT": "1"}
    env.pop("DOCS_CANDIDATE", None)
    say(f"building {base_url}")
    # A Hugo process that stops making progress (it was seen waiting on a futex at 0% CPU) must not hang a release: each attempt has a time
    # limit (DOCS_BUILD_TIMEOUT seconds, default 600), a stalled attempt is killed with its process group and the build is repeated once.
    limit = float(os.environ.get("DOCS_BUILD_TIMEOUT", "600"))
    for attempt in (1, 2):
        shutil.rmtree(dest, ignore_errors=True)
        proc = subprocess.Popen(cmd, env=env, cwd=root, stdout=sys.stderr, stderr=sys.stderr, start_new_session=True)
        try:
            rc = proc.wait(timeout=limit)
            break
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            say(f"the documentation build of {base_url} made no progress for {limit:g} s (attempt {attempt} of 2)")
            rc = None
    if rc is None:
        raise Refused(f"the documentation build of {base_url} did not finish within {limit:g} s in two attempts")
    if rc != 0:
        raise Refused(f"the documentation build of {base_url} failed")
    if not (dest / "index.html").is_file():
        raise Refused(f"the build of {base_url} produced no index.html")


def clear_area(stage: Path, manifest, line: str) -> None:
    """Remove every tracked file the line's current area owns (never an archive, a shared file or another line's area)."""
    listed = run_git(stage, "ls-files", "-z").stdout.split(b"\0")
    for raw in listed:
        if not raw:
            continue
        path = raw.decode("utf-8")
        kind, oline, _ = guard.owner(path, manifest)
        if kind == "current" and oline == line:
            target = stage / path
            if target.is_symlink() or target.is_file():
                target.unlink()
    for d in sorted((p for p in stage.rglob("*") if p.is_dir() and ".git" not in p.relative_to(stage).parts), key=lambda p: -len(p.parts)):
        if not any(d.iterdir()):
            d.rmdir()


def copy_tree(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True, copy_function=shutil.copy2)


def trailers(source_commit: str, source_tree: str, built: dict, remote_url: str) -> str:
    gen = f"Hugo {built['hugo']}; {built['theme']['module']} {built['theme']['version']}" if built else "docs-matrix (no build)"
    return (f"Source-Repository: {source_repository()}\nSource-Commit: {source_commit}\nSource-Tree: {source_tree}\n"
            f"Generator: {gen}\nBuild-Timestamp-Policy: none\n")


def source_repository() -> str:
    proc = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"], capture_output=True, text=True)
    return redact(proc.stdout.strip()) if proc.returncode == 0 and proc.stdout.strip() else "unknown"


def identity_env() -> dict:
    def cfg(key, fallback):
        proc = subprocess.run(["git", "-C", str(ROOT), "config", key], capture_output=True, text=True)
        return proc.stdout.strip() or fallback
    name, email = cfg("user.name", "docs-matrix"), cfg("user.email", "docs-matrix@localhost")
    return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}


def staged_listing(stage: Path, rev: str, cache: dict) -> dict:
    return gitio.listing_of(stage, rev, cache)


def probe_published(manifest, version, line) -> list[str]:
    """After a real push to a hosted site: the home page, the manifest, the All releases page and the new archive answer 200 (DM-075)."""
    base = manifest["siteBase"]
    ln = core.find_line(manifest, line)
    urls = [ln["current"]["url"], base + "releases.json", base + "releases/"]
    if version:
        urls.append(base + ln["archivePath"] + version + "/")
    bad = []
    for u in urls:
        ok = False
        for _ in range(6):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "docs-matrix"}), timeout=20) as resp:  # noqa: S310
                    ok = resp.status == 200
                    body = resp.read() if u.endswith("releases.json") else b""
                    if ok and u.endswith("releases.json") and json.loads(body) != manifest:
                        ok = False
            except Exception:  # noqa: BLE001
                ok = False
            if ok:
                break
            import time
            time.sleep(10)
        if not ok:
            bad.append(u)
    return bad


# ---------------------------------------------------------------- the run
def run(a) -> int:
    try:
        return _run(a)
    except Refused as exc:
        say(f"refused: {exc}")
        if exc.report is not None:
            sys.stdout.write(json.dumps(exc.report, indent=2, sort_keys=True) + "\n")
        return 1


def _run(a) -> int:
    profile_path = Path(a.profile) if a.profile else ROOT / "docs-site/docs-matrix.json"
    profile = read_json_file(profile_path, "the site profile")
    perrs = schema_errors("site-profile", profile)
    if perrs:
        raise Usage(f"{profile_path} is not a site profile: {perrs[0]}")
    plan = parse(a, profile)
    line = a.line
    branch = os.environ.get("PAGES_BRANCH", "gh-pages")
    remote_name = os.environ.get("PAGES_REMOTE", "origin")

    # preconditions on the source tree (exit 1): a clean worktree and, with a record, the tree of HEAD
    if run_git(ROOT, "status", "--porcelain", "--untracked-files=all").stdout.strip():
        raise Refused("the source worktree is not clean")
    head = run_git(ROOT, "rev-parse", "HEAD").stdout.decode().strip()
    head_tree = run_git(ROOT, "rev-parse", "HEAD^{tree}").stdout.decode().strip()
    if plan.record is not None and plan.record["sourceTree"] != head_tree:
        raise Refused(f"the tree of HEAD ({head_tree}) is not the sourceTree of the candidate record ({plan.record['sourceTree']})")

    remote = resolve_remote(remote_name)
    local = is_local_remote(remote)
    work = Path(tempfile.mkdtemp(prefix="docs-deploy-"))
    try:
        return _deploy(a, profile, profile_path, plan, line, branch, remote, local, head, head_tree, work)
    except Usage:
        raise
    except DocsMatrixError as exc:
        raise Refused(str(exc)) from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _deploy(a, profile, profile_path, plan, line, branch, remote, local, head, head_tree, work: Path) -> int:
    stage = work / "stage"
    stage.mkdir()
    run_git(stage, "init", "-q")
    say(f"fetching {branch} from {redact(remote)}")
    run_git(stage, "fetch", "-q", "--no-tags", "--depth=1", remote, f"refs/heads/{branch}")
    fetched = run_git(stage, "rev-parse", "FETCH_HEAD").stdout.decode().strip()
    run_git(stage, "checkout", "-q", "--detach", fetched)

    report_flags = {"authorizationChecked": False, "pagesSourceChecked": False}
    if not local:
        pages_source_ok(remote, branch)
        report_flags["pagesSourceChecked"] = True
    if not a.dry_run:
        auth = run_git(stage, "push", "--dry-run", remote, f"{fetched}:refs/heads/{branch}", check=False)
        if auth.returncode != 0:
            raise Refused(f"the publisher is not authorized to push {branch}: {auth.stderr.decode(errors='replace').strip()}")
        report_flags["authorizationChecked"] = True

    # the previous manifest, read from the fetched head
    shown = run_git(stage, "show", f"{fetched}:releases.json", check=False)
    if shown.returncode != 0:
        raise Refused(f"{branch} holds no releases.json at {fetched[:12]}")
    try:
        prev = json.loads(shown.stdout)
    except ValueError as exc:
        raise Refused("the previous releases.json is not JSON") from exc
    site_env = os.environ.get("SITE_BASE_URL")
    site_base = prev.get("siteBase") if isinstance(prev, dict) else None
    if site_env is not None and site_env != site_base:
        raise Refused(f"site_base_mismatch: SITE_BASE_URL {site_env} is not the siteBase of the previous manifest ({site_base})")
    lines_cfg = None
    before_listing = after_listing = None
    cache: dict = {}
    if isinstance(prev, dict) and prev.get("schemaVersion") == 1:
        if not plan.op == "migrate":
            raise Refused("the previous releases.json is schema version 1: run the one-off migration (--migrate) first")
        lines_path = Path(a.lines) if a.lines else ROOT / "docs-site/docs-matrix-lines.json"
        lines_cfg = read_json_file(lines_path, "the line configuration")
        before_listing = staged_listing(stage, fetched, cache)
        prev_eff = core.migrate_legacy(prev, lines_cfg, before_listing)
    elif isinstance(prev, dict) and prev.get("schemaVersion") == core.SCHEMA_VERSION:
        if plan.op == "migrate":
            raise Refused("the previous releases.json is already schema version 2: nothing to migrate")
        if schema_errors("release-manifest", prev) or core.manifest_errors(prev):
            raise Refused("the previous releases.json is not a valid schema version 2 manifest")
        prev_eff = prev
    else:
        raise Refused("the previous releases.json has an unknown schema version")

    base_manifest = decide(plan, prev_eff, line)
    ln_prev = core.find_line(prev_eff, line)
    cur_url = ln_prev["current"]["url"]

    built = None
    manifest_path = work / "releases.json"
    archive_dir = work / "archive"
    root_dir = work / "current"
    manifest = base_manifest
    existing = None

    if plan.op == "publish":
        existing = next((r for r, _ in core.entries(ln_prev) if r["version"] == plan.version), None)
        rid = core.candidate_id(plan.record["version"], plan.record["sourceTree"], plan.record["binaries"])
        fail = lambda why: Refused(f"manifest_identity_changed: {why}", dict(report_flags, verdict="fail", violations=[
            {"rule": "manifest_identity_changed", "path": f"releases.json#{line}/{plan.version}"}]))
        if existing is not None:
            # DM-008: a repeat is judged by identity and by the digest recorded at publication, never by a rebuild: the dropdown of
            # an archive lists later releases, so a rebuild today differs from the archive of that day (B1 of the verification).
            if existing["identity"] == "candidate" and existing["candidate"]["candidateId"] != rid:
                raise fail(f"{plan.version} is already published with another identity")
            published = stage / ln_prev["archivePath"] / plan.version
            if not published.is_dir() or archive.tree_digest(published) != existing["docsTreeSha256"]:
                raise fail(f"the published archive of {plan.version} does not have the digest of its manifest entry")
            # the whole published site must be sound (a replaced stamp, an added link or a changed file is not a repeat of anything), and for
            # a candidate entry the stamp of the archive must name the identity and the digest of the entry (round 2 O9)
            aud = guard.audit(staged_listing(stage, fetched, cache), prev_eff)
            if aud["verdict"] != "pass":
                raise Refused("the published site fails its audit: nothing is repeated onto it", dict(report_flags, **aud))
            if existing["identity"] == "candidate":
                try:
                    st = json.loads((published / core.STAMP).read_text())
                except (OSError, ValueError):
                    st = {}
                if st.get("candidateId") != rid or st.get("treeSha256") != existing["docsTreeSha256"]:
                    raise fail(f"the stamp of the published archive of {plan.version} does not name the identity and the digest of its manifest entry")
                say(f"{plan.version} is already published with the same candidate (identity and stamp) and tree: nothing to change")
            else:
                say(f"{plan.version} is a legacy entry: its published tree has the digest of its manifest entry; the record was not compared "
                    "(a legacy entry has no identity): nothing to change")
            sys.stdout.write(json.dumps(dict(report_flags, verdict="pass", violations=[]), indent=2, sort_keys=True) + "\n")
            return 0
        pre = core.next_manifest(base_manifest, plan.record, PLACEHOLDER_DIGEST)
        manifest_path.write_text(core.canonical_manifest_text(pre), encoding="utf-8")
        archive_url = pre["siteBase"] + ln_prev["archivePath"] + plan.version + "/"
        build(ROOT, manifest_path, archive_url, archive_dir, plan.record_path)
        stamp = json.loads((archive_dir / core.STAMP).read_text())
        built = stamp["builtWith"]
        manifest = core.next_manifest(base_manifest, plan.record, stamp["treeSha256"])

    manifest_text = core.canonical_manifest_text(manifest)
    manifest_path.write_text(manifest_text, encoding="utf-8")
    bad_manifest = (["schema"] if schema_errors("release-manifest", manifest) else
                    sorted(set(core.manifest_errors(manifest)) | set(core.manifest_text_errors(manifest_text))))
    if bad_manifest:
        raise Refused(f"the new manifest is invalid: {', '.join(bad_manifest)}")

    if plan.rebuild_root:
        if plan.empty_root:
            built = built or stamping.built_with(None, None, None, Path(profile_path).resolve().parent)
            stamping.write_empty_preview(root_dir, manifest, profile, cur_url, built)
        else:
            build(ROOT, manifest_path, cur_url, root_dir, plan.record_path if plan.root_record else None)
            if (root_dir / core.STAMP).is_file():
                built = built or json.loads((root_dir / core.STAMP).read_text(encoding="utf-8"))["builtWith"]

    # stage: the archive, the current area, the shared files
    ap = ln_prev["archivePath"]
    if plan.op == "publish":
        target = stage / ap / plan.version
        if target.exists():
            raise Refused(f"{ap}{plan.version}/ already exists on {branch} but has no entry: refusing to overwrite an archive")
        copy_tree(archive_dir, target)
    if plan.rebuild_root:
        clear_area(stage, prev_eff, line)
        copy_tree(root_dir, stage / ln_prev["currentPath"])
    (stage / "releases").mkdir(exist_ok=True)
    (stage / "releases/index.html").write_text(core.render_releases_page(manifest), encoding="utf-8")
    (stage / "releases.json").write_text(manifest_text, encoding="utf-8")
    (stage / ".nojekyll").write_text("", encoding="utf-8")
    run_git(stage, "add", "-A", "-f")
    names = run_git(stage, "diff", "--cached", "--name-status", "-z").stdout.split(b"\0")
    changed = [x.decode() for x in names if x]
    if not changed:
        say("no documentation changes to deploy")
        sys.stdout.write(json.dumps(dict(report_flags, verdict="pass", violations=[]), indent=2, sort_keys=True) + "\n")
        return 0

    # checks on the staged trees
    problems = []
    if plan.op == "publish":
        v = archive.check_archive(stage / ap / plan.version, manifest, manifest["siteBase"] + ap + plan.version + "/", "archive", line,
                                  plan.version, profile, ROOT)
        problems += [f"archive check {plan.version}: {x['rule']} {x['path']}" for x in v]
        problems += _menu_problems(stage / ap / plan.version / "index.html", manifest, manifest["siteBase"] + ap + plan.version + "/", profile)
    if plan.rebuild_root:
        rbase = cur_url
        if ln_prev["role"] == "preview":
            v = archive.check_archive(stage / ln_prev["currentPath"], manifest, rbase, "preview-root", line, None, profile, ROOT)
            problems += [f"preview root check: {x['rule']} {x['path']}" for x in v]
        problems += _menu_problems(stage / ln_prev["currentPath"] / "index.html", manifest, rbase, profile)
    if problems:
        raise Refused("the staged trees do not pass their checks:\n  " + "\n  ".join(problems[:40]))

    # one commit with exactly one parent, the fetched head
    gen = built or _built_with_or_none(profile_path)
    message = f"docs: deploy {line}{(' ' + plan.version) if plan.op == 'publish' else ''}\n"
    if plan.op in ("withdraw", "unlist", "migrate"):
        message += f"\nOperation: {plan.op}{(' ' + plan.version) if plan.version else ''}\n"
    message += "\n" + trailers(head, head_tree, gen, remote)
    run_git(stage, "commit", "-q", "-m", message, env=identity_env())
    commit = run_git(stage, "rev-parse", "HEAD").stdout.decode().strip()
    parents = run_git(stage, "rev-list", "--parents", "-n", "1", commit).stdout.decode().split()
    if parents != [commit, fetched]:
        raise Refused(f"the commit {commit[:12]} does not have exactly one parent, the fetched head {fetched[:12]}")

    # the guard on the exact commit, against the fetched head
    if before_listing is None:
        before_listing = staged_listing(stage, fetched, cache)
    after_listing = staged_listing(stage, commit, cache)
    wf = [p for p in after_listing if p.startswith(WORKFLOWS)]
    deploy_desc = {"line": line, "version": plan.version if plan.op == "publish" else None, "migrate": plan.op == "migrate"}
    rep = guard.preservation(deploy_desc, before_listing, after_listing, prev, manifest, lines_cfg)
    if wf:
        rep["violations"] = sorted(rep["violations"] + [{"rule": "path_outside_area", "path": p} for p in wf], key=lambda x: (x["rule"], x["path"]))
        rep["verdict"] = "fail"
    if rep["verdict"] == "pass":
        aud = guard.audit(after_listing, manifest)
        if aud["verdict"] != "pass":
            rep = aud
    report = dict(report_flags, **rep)
    if report["verdict"] != "pass":
        raise Refused("the guard refused the deployment", report)
    changed_paths = [x for x in run_git(stage, "diff", "--name-status", fetched, commit).stdout.decode().splitlines()]
    say(f"{len(changed_paths)} changed paths:")
    for line_ in changed_paths:
        sys.stderr.write(f"  {line_}\n")
    sys.stdout.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if a.dry_run:
        say("dry run: nothing was pushed and no branch was changed")
        return 0
    if not a.yes:
        sys.stderr.write(f"Push {commit[:12]} to {branch} of {redact(remote)}? [y/N] ")
        sys.stderr.flush()
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            raise Refused("not confirmed")
    # the remote must still be at the fetched head, then a plain push: a fast-forward, never forced
    now = run_git(stage, "ls-remote", remote, f"refs/heads/{branch}", check=False).stdout.decode().split()
    if not now or now[0] != fetched:
        raise Refused(f"{branch} moved on the remote since it was fetched: repeat the command from the start")
    pushed = run_git(stage, "push", remote, f"{commit}:refs/heads/{branch}", check=False)
    if pushed.returncode != 0:
        raise Refused(f"the push was rejected: {pushed.stderr.decode(errors='replace').strip()}")
    say(f"published {commit[:12]} on {branch}")
    if not local:
        bad = probe_published(manifest, plan.version if plan.op == "publish" else None, line)
        if bad:
            say("WARNING: these canonical URLs did not answer 200 with the pushed content yet: " + ", ".join(bad))
    return 0


def _built_with_or_none(profile_path: Path):
    try:
        return stamping.built_with(None, None, None, Path(profile_path).resolve().parent)
    except DocsMatrixError:
        return None


def _menu_problems(index: Path, manifest, base: str, profile) -> list[str]:
    """The dropdown of a staged home page is the one rebuilt from the new manifest (the model of `menu render`)."""
    got = extract_menu(index.read_text(encoding="utf-8")) if index.is_file() else None
    want = core.menu_model(manifest, base)
    return [] if got == want else [f"the dropdown of {index.parent.name or 'root'}/index.html is not the dropdown of the new manifest"]
