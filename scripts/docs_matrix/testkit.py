"""Builders of candidate records, manifests and seeded publication remotes for the tests and the matrix check.
Nothing here is used by the checker or the deployment itself."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from . import core
from .core import canonical_manifest_text, sha256_hex

SITE_BASE = "https://projectious-work.github.io/aibox/"
TARGETS = ("linux/amd64", "linux/arm64")


def stand_in_binaries(version: str):
    out = []
    for target in TARGETS:
        os_, arch = target.split("/")
        name = f"aibox_{version}_{os_}_{arch}"
        out.append({"target": target, "file": name, "sha256": sha256_hex(f"stand-in binary {name}\n".encode())})
    return out


def release_notes_page(version: str) -> str:
    return f"changelog/release-{version.replace('.', '-')}/index.html"


def make_record(version: str, line: str, source_tree: str, source_commit: str, notes_sha: str,
                journey_page="docs/guides/start/index.html", project="examples/minimal"):
    return {"schema": "docs-matrix.candidate-record/v1", "version": version, "line": line, "sourceTree": source_tree,
            "sourceCommit": source_commit, "binaries": stand_in_binaries(version),
            "journeys": [{"id": "inspect-minimal", "command": ["aibox", "inspect", "--context", "local", "--project", project,
                                                               "--format", "json"], "page": journey_page, "project": project}],
            "releaseNotes": {"file": f"release-notes/{version}.md", "sha256": notes_sha, "page": release_notes_page(version)}}


def legacy_entry(line_url_base: str, version: str, digest: str):
    return {"version": version, "channel": core.channel_of(version), "url": f"{line_url_base}{version}/", "status": "published",
            "identity": "legacy", "docsTreeSha256": digest}


def initial_manifest(site_base=SITE_BASE, v0_versions=("v0.35.6", "v0.35.5")):
    """v0 stable line with legacy archives, v1 preview line with no release."""
    digest = sha256_hex(b"legacy")
    v0 = sorted(v0_versions, key=core.precedence, reverse=True)
    return {"schemaVersion": 2, "siteBase": site_base, "lines": [
        {"line": "v0.x", "role": "stable", "currentPath": "", "archivePath": "v0.x/", "channels": ["stable"],
         "current": {"label": "Current: v0.x", "url": site_base, "version": v0[0], "release": v0[0]},
         "releases": [legacy_entry(site_base + "v0.x/", v, digest) for v in v0], "hidden": []},
        {"line": "v1.x", "role": "preview", "currentPath": "v1.x/", "archivePath": "v1.x/", "channels": ["alpha", "beta"],
         "current": {"label": "v1.x preview", "url": site_base + "v1.x/", "version": "preview", "release": None},
         "releases": [], "hidden": []}]}


def write_manifest(path: Path, manifest) -> None:
    path.write_text(canonical_manifest_text(manifest), encoding="utf-8")


def git(repo: Path, *args: str, env=None) -> str:
    proc = subprocess.run(["git", "-C", str(repo), "-c", "user.name=docs-matrix test", "-c", "user.email=test@invalid", *args],
                          capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout.strip()


# ---------------------------------------------------------------- seeded publication remotes
def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _dir_digest(root: Path, rel: str) -> str:
    from . import archive
    return archive.tree_digest(root / rel)


def seed_remote(bare: Path, schema: int = 2, v0_versions=("v0.35.6", "v0.35.5"), branch: str = "gh-pages") -> dict:
    """A bare repository whose branch holds a published site: schema 2 (the matrix manifest with legacy v0 archives and the empty
    preview root) or schema 1 (the site as published today: v0 archives, the old v1 alpha archive and a v1 root)."""
    work = bare.parent / (bare.name + "-seed")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    git(work, "init", "-q", "-b", branch)
    _write(work, ".nojekyll", "")
    _write(work, "index.html", "<!doctype html><title>v0 current</title><p>v0 current documentation</p>\n")
    for v in v0_versions:
        _write(work, f"v0.x/{v}/index.html", f"<!doctype html><title>{v}</title><p>archive {v}</p>\n")
    if schema == 1:
        _write(work, "v1.x/index.html", "<!doctype html><title>docsy</title><p>old v1 root</p>\n")
        _write(work, "v1.x/css/docsy.css", "body{}\n")
        _write(work, "v1.x/v1.0.0-alpha.1/index.html", "<!doctype html><p>old alpha</p>\n")
        v0 = sorted(v0_versions, key=core.precedence, reverse=True)
        manifest = {"schemaVersion": 1, "siteBase": SITE_BASE, "lines": [
            {"line": "v0.x", "current": {"version": v0[0], "url": SITE_BASE}, "releases": [{"version": v, "url": f"{SITE_BASE}v0.x/{v}/"} for v in v0]},
            {"line": "v1.x", "current": {"version": "preview", "url": SITE_BASE + "v1.x/"},
             "releases": [{"version": "v1.0.0-alpha.1", "url": f"{SITE_BASE}v1.x/v1.0.0-alpha.1/"}]}]}
        _write(work, "releases.json", json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    else:
        manifest = initial_manifest(SITE_BASE, v0_versions)
        for ln in manifest["lines"]:
            for r in ln["releases"]:
                r["docsTreeSha256"] = _dir_digest(work, ln["archivePath"] + r["version"])
        from . import archive as arch
        _write(work, "v1.x/index.html", "placeholder\n")
        (work / "v1.x/index.html").unlink()
        built = {"hugo": "0.167.0", "theme": {"module": "github.com/projectious-work/brand-theme-hugo-vanilla", "version": "v0.3.4"}}
        profile = json.loads((Path(__file__).resolve().parents[2] / "docs-site/docs-matrix.json").read_text())
        from . import stamping
        stamping.write_empty_preview(work / "v1.x", manifest, profile, SITE_BASE + "v1.x/", built)
        _write(work, "releases.json", canonical_manifest_text(manifest))
        _write(work, "releases/index.html", core.render_releases_page(manifest))
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "seed")
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(work, "push", "-q", str(bare), f"HEAD:refs/heads/{branch}")
    subprocess.run(["git", "-C", str(bare), "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
    shutil.rmtree(work)
    return manifest



# ---------------------------------------------------------------- a source clone with test candidates
def add_release_files(src: Path, version: str) -> str:
    """Commit the release notes and the changelog page of a test release; returns the digest of the notes file."""
    notes = src / "release-notes" / f"{version}.md"
    notes.parent.mkdir(exist_ok=True)
    notes.write_text(f"# aibox {version}\n\nTest candidate notes for {version}.\n")
    page = src / "docs-site/content/changelog" / f"release-{version.replace('.', '-')}.md"
    page.write_text(f'---\ntitle: "aibox {version}"\ndescription: "Release notes of {version}."\n---\n\n# aibox {version}\n\nRelease notes of {version}.\n')
    git(src, "add", "-A")
    git(src, "commit", "-q", "-m", f"test: candidate {version}")
    return sha256_hex(notes.read_bytes())


def make_source(repo: Path, dest: Path, versions, line: str = "v1.x") -> dict:
    """Clone repo to dest and commit one test candidate per version (a commit each); returns records, commits and paths.
    The records name the tree of their commit. docs-site/node_modules of the original is reused when it is complete."""
    if dest.exists():
        shutil.rmtree(dest)
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(repo), str(dest)], check=True)
    nm = repo / "docs-site/node_modules"
    if (nm / "mermaid/dist/mermaid.min.js").is_file() and (nm / "@tabler/icons/icons/outline").is_dir():
        (dest / "docs-site/node_modules").symlink_to(nm)
    out = {"src": dest, "records": {}, "commits": {}, "recordFiles": {}}
    for v in versions:
        sha = add_release_files(dest, v)
        tree, commit = git(dest, "rev-parse", "HEAD^{tree}"), git(dest, "rev-parse", "HEAD")
        rec = make_record(v, line, tree, commit, sha)
        f = dest.parent / f"{dest.name}-{v}.record.json"
        f.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
        out["records"][v], out["commits"][v], out["recordFiles"][v] = rec, commit, f
    return out
