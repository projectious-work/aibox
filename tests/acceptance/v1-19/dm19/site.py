"""Local publication remotes, source copies, candidate records and the deployment runner (J-DM-10 to J-DM-13).

Everything here goes to local bare repositories under the run's work directory.
Nothing contacts a network, and nothing touches the real gh-pages branch.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import model as M
from .core import Result, Tools, T, run

BRANCH = "gh-pages"
NULL = "0" * 40
IDENT = {"GIT_AUTHOR_NAME": "dm19", "GIT_AUTHOR_EMAIL": "dm19@example.invalid", "GIT_COMMITTER_NAME": "dm19",
         "GIT_COMMITTER_EMAIL": "dm19@example.invalid"}
PASS_ENV = ("HUGO_CACHEDIR", "NPM_CONFIG_CACHE", "npm_config_cache", "GOMODCACHE", "GOPATH", "GOFLAGS", "GOPROXY", "GOCACHE",
            "GONOSUMDB", "GONOSUMCHECK", "GOTOOLCHAIN", "GOSUMDB", "GOFLAGS", "NODE_OPTIONS", "HUGO_ENVIRONMENT")

PRE_RECEIVE = """#!/bin/sh
# dm19 test hook: log every ref update, optionally simulate a race or kill the client.
dir=$(pwd)
mode=$(cat "$dir/dm-hook-mode" 2>/dev/null)
while read old new ref; do
  kind=ff
  if [ "$new" = "%(null)s" ]; then kind=delete
  elif [ "$old" != "%(null)s" ] && ! git merge-base --is-ancestor "$old" "$new" 2>/dev/null; then kind=nonff; fi
  echo "$old $new $ref $kind" >> "$dir/dm-updates.log"
  case "$mode" in
    race) rm -f "$dir/dm-hook-mode"; env -u GIT_QUARANTINE_PATH -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES git update-ref "$ref" "$(cat "$dir/dm-race-commit")" "$old" ;;
    kill:*) rm -f "$dir/dm-hook-mode"; kill -s KILL -- "-${mode#kill:}" ;;
  esac
done
exit 0
""" % {"null": NULL}


def synthetic(path: str) -> bytes:
    if path == ".nojekyll":
        return b""
    return f"<!doctype html>\n<title>{path}</title>\n<p>synthetic published content of {path}</p>\n".encode()


def git_env(extra: dict | None = None) -> dict:
    return {**IDENT, **(extra or {})}


def git_out(args: list[str], cwd, **kw) -> str:
    return M.git(args, cwd, env=git_env(kw.get("env")), check=kw.get("check", True)).stdout.decode().strip()


# ------------------------------------------------------------------ trees
def fixture_sha_index(fx: Path) -> dict[str, Path]:
    idx: dict[str, Path] = {}
    for p in sorted(fx.rglob("*")):
        if p.is_file():
            idx.setdefault(M.sha256_file(p), p)
    return idx


def legacy_tree(contract, dst: Path) -> None:
    """Expand fixtures/preservation/legacy.listing.json into files.

    A listing holds digests only (SPEC DEFECT SD-1). Content is taken from a fixture file with that digest where one exists and is
    otherwise synthetic and deterministic; releases.json is the schema version 1 fixture manifest."""
    fx = contract.fx
    idx = fixture_sha_index(fx)
    listing = contract.json("preservation/legacy.listing.json")["files"]
    for path, val in listing.items():
        sha = val if isinstance(val, str) else val["sha256"]
        out = dst / path
        out.parent.mkdir(parents=True, exist_ok=True)
        if path == "releases.json":
            out.write_bytes(contract.path("manifests/legacy-v1-shape.json").read_bytes())
        elif sha in idx and path != ".nojekyll":
            out.write_bytes(idx[sha].read_bytes())
        else:
            out.write_bytes(synthetic(path))


def m03_tree(contract, dst: Path) -> dict:
    """The schema version 2 base site of J-DM-10: m03-matrix with digests recomputed for the synthetic legacy archives.

    Returns the manifest written. Archives alpha-1 and beta-1 and the preview root are the fixture trees."""
    fx = contract.fx
    legacy_tree(contract, dst)
    (dst / "releases.json").unlink()
    shutil.rmtree(dst / "v1.x" / "docs", ignore_errors=True)
    shutil.rmtree(dst / "v1.x" / "css", ignore_errors=True)
    (dst / "v1.x" / "index.html").unlink()
    root = fx / "archives" / "preview-root"
    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not rel.startswith("v1.1.0-beta.1/"):
            (dst / "v1.x" / rel).parent.mkdir(parents=True, exist_ok=True)
            (dst / "v1.x" / rel).write_bytes(p.read_bytes())
    for name, ver in (("alpha-1", "v1.1.0-alpha.1"), ("beta-1", "v1.1.0-beta.1")):
        shutil.copytree(fx / "archives" / name, dst / "v1.x" / ver)
    m = json.loads(contract.path("manifests/m03-matrix.json").read_text())
    for ln in m["lines"]:
        for r, _ in M.entries(ln):
            if r["identity"] == "legacy":
                prefix = r["url"][len(m["siteBase"]):]
                r["docsTreeSha256"] = M.tree_digest(dst / prefix)
    (dst / "releases.json").write_text(M.manifest_text(m), encoding="utf-8")
    (dst / "releases").mkdir(exist_ok=True)
    (dst / "releases" / "index.html").write_bytes(contract.path("releases/m03.releases.html").read_bytes())
    return m


def make_bare(work: Path, name: str, tree: Path, branch: str = BRANCH) -> Path:
    """A bare repository whose `branch` holds `tree` in one commit, with the dm19 hook and denyNonFastForwards."""
    bare = work / f"{name}.git"
    git_out(["init", "-q", "--bare", "-b", branch, str(bare)], work)
    git_out(["config", "receive.denyNonFastForwards", "true"], bare)
    git_out(["config", "receive.denyDeletes", "true"], bare)
    hook = bare / "hooks" / "pre-receive"
    hook.write_text(PRE_RECEIVE)
    hook.chmod(0o755)
    wt = work / f"{name}.seed"
    shutil.copytree(tree, wt, symlinks=True)
    git_out(["init", "-q", "-b", branch], wt)
    git_out(["add", "-A", "-f"], wt)
    git_out(["commit", "-q", "-m", "seed"], wt)
    git_out(["push", "-q", str(bare), f"{branch}:{branch}"], wt)
    shutil.rmtree(wt)
    (bare / "dm-updates.log").write_text("")
    return bare


def copy_bare(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, symlinks=True)
    (dst / "dm-updates.log").write_text("")
    return dst


def head(bare: Path, branch: str = BRANCH) -> str:
    return git_out(["rev-parse", branch], bare)


def updates(bare: Path) -> list[dict]:
    out = []
    for line in (bare / "dm-updates.log").read_text().splitlines():
        old, new, ref, kind = line.split()
        out.append({"old": old, "new": new, "ref": ref, "kind": kind})
    return out


def set_hook(bare: Path, mode: str | None, race_commit: str | None = None) -> None:
    f = bare / "dm-hook-mode"
    if mode is None:
        f.unlink(missing_ok=True)
        return
    f.write_text(mode)
    if race_commit:
        (bare / "dm-race-commit").write_text(race_commit)


def empty_commit_on(bare: Path, parent: str) -> str:
    """A dangling commit object (same tree, parent `parent`) used to simulate another publisher."""
    tree = git_out(["rev-parse", f"{parent}^{{tree}}"], bare)
    return git_out(["commit-tree", tree, "-p", parent, "-m", "another publisher"], bare)


def commit_info(bare: Path, rev: str) -> dict:
    raw = git_out(["cat-file", "-p", rev], bare)
    header, _, body = raw.partition("\n\n")
    parents = [l.split()[1] for l in header.splitlines() if l.startswith("parent ")]
    lines = body.splitlines()
    trailers: dict[str, str] = {}
    for l in reversed(lines):
        if not l.strip():
            break
        if ": " in l:
            k, v = l.split(": ", 1)
            trailers[k] = v
    return {"parents": parents, "subject": lines[0] if lines else "", "trailers": trailers, "body": body}


def remote_listing(bare: Path, rev: str) -> dict:
    return M.git_listing(bare, rev)


def remote_file(bare: Path, rev: str, path: str) -> bytes | None:
    cp = M.git(["cat-file", "blob", f"{rev}:{path}"], bare, check=False)
    return cp.stdout if cp.returncode == 0 else None


def remote_manifest(bare: Path, rev: str) -> dict:
    return json.loads(remote_file(bare, rev, "releases.json"))


def extract(bare: Path, rev: str, prefix: str, dst: Path, drop_archives: bool = False) -> Path:
    """Extract the tree below `prefix` ('' for the root) into dst."""
    dst.mkdir(parents=True, exist_ok=True)
    spec = f"{rev}:{prefix.rstrip('/')}" if prefix else rev
    tar = subprocess.run(["git", "archive", "--format=tar", spec], cwd=bare, capture_output=True, check=True,
                         env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **IDENT}).stdout
    subprocess.run(["tar", "-x", "-C", str(dst)], input=tar, check=True)
    if drop_archives:
        for d in list(dst.iterdir()):
            if d.is_dir() and M.is_archive_dir_name(d.name):
                shutil.rmtree(d)
    return dst


# ------------------------------------------------------------------ source copies and records
def make_source(work: Path, name: str, repo: Path, rev: str) -> Path:
    """A clean copy of `repo` at `rev` (a shared clone: objects are found through alternates, so any commit works)."""
    dst = work / name
    git_out(["clone", "-q", "--shared", "--no-checkout", str(repo), str(dst)], work)
    git_out(["checkout", "-q", "--detach", rev], dst)
    git_out(["config", "user.name", "dm19"], dst)
    git_out(["config", "user.email", "dm19@example.invalid"], dst)
    return dst


def notes_text(version: str) -> str:
    return f"# aibox {version}\n\nRelease notes of the test candidate {version}.\n"


def notes_page_name(version: str) -> str:
    return f"changelog/release-{version.replace('.', '-')}/index.html"


def prepare_source(src: Path, versions: list[str]) -> str:
    """Write release-notes/<version>.md and its release-notes page (docs-site/content/changelog/release-<v>.md, the content
    root of interfaces.json editLinks) for every version in one commit; returns the new HEAD tree id (READINGS R-9)."""
    for v in versions:
        p = src / "release-notes" / f"{v}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(notes_text(v))
        page = src / "docs-site/content/changelog" / f"release-{v.replace('.', '-')}.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(f'---\ntitle: "aibox {v}"\ndescription: "Release notes of {v}."\n---\n\n{notes_text(v)}')
    git_out(["add", "-f", "release-notes", "docs-site/content/changelog"], src)
    git_out(["commit", "-q", "-m", "test: release notes of the test candidates"], src)
    return git_out(["rev-parse", "HEAD^{tree}"], src)


JOURNEY = ["aibox", "inspect", "--context", "local", "--project", "examples/minimal", "--format", "json"]


def journey_of(src: Path, line: str) -> tuple[list[str], str]:
    """The documented journey (command, built page) of a checkout (READINGS R-9): the v1 journey of the fixtures on the page that
    documents it; where no page of the checkout does (the v0 line has no `inspect`), the first command `aibox <word>` written in
    inline code on the getting-started index page; the fixture page when nothing is found."""
    content = src / "docs-site/content"
    text = " ".join(JOURNEY)
    for md in sorted(content.rglob("*.md")) if content.is_dir() else []:
        if text in md.read_text(errors="replace"):
            rel = md.relative_to(content).with_suffix("")
            if rel.name == "_index":
                rel = rel.parent
            return list(JOURNEY), (rel / "index.html").as_posix()
    start = content / "docs/getting-started/_index.md"
    if start.is_file():
        m = re.search(r"`(aibox [a-z][a-z-]*)`", start.read_text(errors="replace"))
        if m:
            return m.group(1).split(), "docs/getting-started/index.html"
    return list(JOURNEY), "docs/getting-started/index.html"


def make_record(src: Path, outdir: Path, version: str, line: str, variant: str = "a", tree: str | None = None) -> Path:
    """A candidate record for `version` whose sourceTree is the tree of HEAD of `src` (the fixture conventions for pages)."""
    outdir.mkdir(parents=True, exist_ok=True)
    notes = src / "release-notes" / f"{version}.md"
    command, page = journey_of(src, line)
    binaries = []
    for target in ("linux/amd64", "linux/arm64"):
        fname = f"aibox_{version}_{target.replace('/', '_')}"
        data = f"#!/bin/sh\necho {version} {variant} {target}\n".encode()
        (outdir / fname).write_bytes(data)
        binaries.append({"file": fname, "sha256": M.sha256_bytes(data), "target": target})
    rec = {"schema": "docs-matrix.candidate-record/v1", "version": version, "line": line,
           "sourceTree": tree or git_out(["rev-parse", "HEAD^{tree}"], src), "sourceCommit": git_out(["rev-parse", "HEAD"], src),
           "binaries": binaries,
           "journeys": [{"id": "inspect-minimal", "project": "examples/minimal", "page": page,
                         "command": command}],
           "releaseNotes": {"file": f"release-notes/{version}.md", "sha256": M.sha256_file(notes),
                            "page": notes_page_name(version)}}
    p = outdir / f"{version}.{variant}.record.json"
    p.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    return p


# ------------------------------------------------------------------ the deployment runner
@dataclass
class Env:
    """The shim directory and the environment of deployment runs."""
    work: Path
    tools: Tools
    shim: Path = None
    hugo_log: Path = None
    home: Path = None

    def __post_init__(self):
        self.shim = self.work / "shims"
        self.shim.mkdir(exist_ok=True)
        self.hugo_log = self.work / "hugo-calls.log"
        self.hugo_log.write_text("")
        self.home = self.work / "deploy-home"
        self.home.mkdir(exist_ok=True)
        real = self.tools.hugo or "/nonexistent/hugo"
        sh = self.shim / "hugo"
        sh.write_text(f"""#!/bin/sh
echo "$*" >> "{self.hugo_log}"
if [ -n "$DM_HUGO_FAIL" ]; then echo "dm19: forced hugo failure" >&2; exit 3; fi
"{real}" "$@"
rc=$?
if [ $rc -eq 0 ] && [ -n "$DM_INJECT_SYMLINK" ]; then
  dest=public; src=.; prev=""
  for a in "$@"; do
    case "$prev" in -d|--destination) dest=$a;; --source|-s) src=$a;; esac
    case "$a" in --destination=*) dest=${{a#--destination=}};; --source=*) src=${{a#--source=}};; esac
    prev=$a
  done
  case "$dest" in /*) ;; *) if [ -d "$src/$dest" ]; then dest="$src/$dest"; fi;; esac
  [ -d "$dest" ] && ln -s /etc/passwd "$dest/dm19-injected-link"
fi
exit $rc
""")
        sh.chmod(0o755)

    def path(self) -> str:
        dirs = [str(self.shim)]
        for exe in (self.tools.hugo, self.tools.go, self.tools.npm, self.tools.node):
            if exe:
                d = str(Path(exe).resolve().parent)
                if d not in dirs:
                    dirs.append(d)
        dirs += ["/usr/local/bin", "/usr/bin", "/bin"]
        return ":".join(dict.fromkeys(dirs))

    def hugo_calls(self) -> int:
        return len([l for l in self.hugo_log.read_text().splitlines() if l.strip()])

    def run(self, src: Path, remote: str | Path, args: list[str], extra: dict | None = None, timeout: float = 1500,
            on_start=None) -> Result:
        env = {"PATH": self.path(), "HOME": str(self.home), "LANG": "C", "PAGES_REMOTE": str(remote), "PAGES_BRANCH": BRANCH, **IDENT}
        for k in PASS_ENV:
            if k in os.environ:
                env[k] = os.environ[k]
        env.update(extra or {})
        return run(["scripts/maintain.sh", "docs-deploy", *args], env=env, cwd=src, timeout=timeout, on_start=on_start)

    def run_killable(self, src: Path, bare: Path, args: list[str], extra: dict | None = None, timeout: float = 1500) -> Result:
        """Run with a pre-receive hook that kills the process group of the run when the push reaches the remote."""
        def arm(proc):
            set_hook(bare, f"kill:{proc.pid}")
        return self.run(src, bare, args, extra, timeout, on_start=arm)


def report_from(out: str) -> dict | None:
    """The guard report printed by a run: the first JSON object holding `verdict`."""
    dec = json.JSONDecoder()
    i = 0
    while True:
        i = out.find("{", i)
        if i < 0:
            return None
        try:
            obj, end = dec.raw_decode(out, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict) and "verdict" in obj:
            return obj
        if isinstance(obj, dict) and isinstance(obj.get("report"), dict) and "verdict" in obj["report"]:
            return obj["report"]
        i += 1
