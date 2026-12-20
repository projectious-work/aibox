"""Shared helpers of the unit tests: wrapper executables around the fakes and the suite runner."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
REPO = SUITE.parents[2]
FAKES = HERE / "fakes"
RUNNER = SUITE / "runner.py"


def wrapper(path: Path, script: str, mutations=(), extra=()) -> Path:
    path.write_text("#!/bin/sh\nexec %s %s %s %s \"$@\"\n" % (sys.executable, FAKES / script, ",".join(mutations) or "-", " ".join(extra)))
    path.chmod(0o755)
    return path


def git(args, cwd, check=True):
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), "GIT_AUTHOR_NAME": "u", "GIT_AUTHOR_EMAIL": "u@e.invalid",
           "GIT_COMMITTER_NAME": "u", "GIT_COMMITTER_EMAIL": "u@e.invalid", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=check).stdout.strip()


README = """# docs-site

## Release documentation (maintainers)

The site publishes one manifest, `releases.json`, at the root of the publication branch. A candidate record names the version, the
source tree, the binaries, the journeys and the release notes of a candidate. A site profile, `docs-site/docs-matrix.json`, names
the product, the meta prefix and the notices of a source tree. Every archive carries a stamp, `candidate.json`.

The archive layout is `<archivePath><version>/` below the site base. An archive is immutable: no file of it changes after its
deployment. The guard compares the tree of the fetched head with the tree of the commit to be pushed and refuses a change outside the
shared files, the current area of the deployed line and the new archive.

Deploy with `scripts/maintain.sh docs-deploy --line v1.x --version <V> --candidate <record>`; the options are `--line`, `--version`,
`--candidate`, `--dry-run`, `--yes`, `--withdraw VERSION`, `--unlist VERSION` and `--migrate`. A dry run builds and checks everything
and changes nothing. A withdrawal hides an entry and changes no archive file. The migration converts a schema version 1 manifest.
Recovery: an interrupted deployment leaves the branch unchanged; repeat the command from the start.

The checker is `scripts/docs-matrix`; see `scripts/docs-matrix manifest check` and `scripts/docs-matrix site audit`.
"""
CONTRIB = """# Contributing

Documentation commands: `scripts/maintain.sh docs-deploy --line v1.x --version <V> --candidate <record>` publishes an archive;
`scripts/docs-matrix manifest check releases.json` validates the manifest.
"""
JS = """(function () {
  var list = document.querySelector('[data-release-manifest]');
  if (!list) { return; }
  fetch(list.dataset.releaseManifest).then(function (r) { if (!r.ok) { throw new Error('http'); } return r.json(); }).then(function (m) {
    if (!m || m.schemaVersion !== 2 || !Array.isArray(m.lines)) { return; }
    var frag = document.createDocumentFragment();
    m.lines.forEach(function (l) {
      (l.releases || []).forEach(function (r) { var a = document.createElement('a'); a.href = r.url; a.textContent = r.version; frag.appendChild(a); });
    });
    list.replaceChildren(frag);
  }).catch(function () {});
})();
"""
DEPLOY_SH = """#!/usr/bin/env bash
# fake lts/v0 copy of the deploy contract: --line --version --candidate --withdraw --unlist --migrate --dry-run --yes; uses scripts/docs-matrix
"""
CONTAINERFILE = "FROM docker.io/library/debian:13\nRUN apt-get update && apt-get install -y jq git\n"


def build_repo(dst: Path, dm_mutations=(), deploy_mutations=()) -> tuple[Path, str, str]:
    """A git repository with two commits: lts/v0 (profile v0.x) and main (profile v1.x). Returns (repo, main sha, lts0 sha)."""
    dst.mkdir(parents=True)
    git(["init", "-q", "-b", "main"], dst)
    for sub in ("docs/specs/docs-matrix/v1", "docs/specs/operator-interface/v2", ".standards"):
        src = REPO / sub
        if sub == "docs/specs/operator-interface/v2":
            (dst / sub).mkdir(parents=True)
            shutil.copy2(src / "interfaces.json", dst / sub / "interfaces.json")
        else:
            shutil.copytree(src, dst / sub)
    shutil.copytree(REPO / "scripts/spec", dst / "scripts" / "spec", ignore=shutil.ignore_patterns("__pycache__"))
    wrapper(dst / "scripts" / "docs-matrix", "fake_docs_matrix.py", ())
    (dst / "scripts" / "maintain.sh").write_text("#!/bin/sh\ncase \"$1\" in\n  docs-deploy)\n    shift\n    exec %s %s %s \"$@\" ;;\nesac\nexit 2\n" % (
        sys.executable, FAKES / "fake_deploy.py", ",".join(deploy_mutations) or "-"))
    (dst / "scripts" / "maintain.sh").chmod(0o755)
    (dst / "scripts" / "deploy-docs.sh").write_text(DEPLOY_SH)
    (dst / "docs-site" / "static" / "js").mkdir(parents=True)
    (dst / "docs-site" / "static" / "js" / "release-menu.js").write_text(JS)
    (dst / "docs-site" / "layouts" / "partials").mkdir(parents=True)
    (dst / "docs-site" / "layouts" / "partials" / "version-menu.html").write_text("<!-- dropdown -->\n")
    (dst / "docs-site" / "go.mod").write_text("module x\nrequire github.com/projectious-work/brand-theme-hugo-vanilla v0.3.4\n")
    (dst / "docs-site" / "README.md").write_text(README)
    (dst / "CONTRIBUTING.md").write_text(CONTRIB)
    (dst / "tools" / "docs-build").mkdir(parents=True)
    (dst / "tools" / "docs-build" / "Containerfile").write_text(CONTAINERFILE)
    (dst / "tools" / "docs-build" / "prime.sh").write_text("#!/bin/sh\n")
    (dst / "examples" / "minimal").mkdir(parents=True)
    (dst / "examples" / "minimal" / "aibox.toml").write_text("name = 'minimal'\n")
    (dst / "release-notes").mkdir()
    (dst / "release-notes" / "README.md").write_text("notes\n")
    (dst / "docs-site" / "docs-matrix.json").write_text((REPO / "docs/specs/docs-matrix/v1/fixtures/profiles/aibox-v0.json").read_text())
    git(["add", "-A", "-f"], dst)
    git(["commit", "-q", "-m", "lts/v0"], dst)
    lts0 = git(["rev-parse", "HEAD"], dst)
    git(["update-ref", "refs/remotes/origin/main", lts0], dst)
    git(["tag", "docs/specs/docs-matrix/v1", lts0], dst)
    (dst / "docs-site" / "docs-matrix.json").write_text((REPO / "docs/specs/docs-matrix/v1/fixtures/profiles/aibox.json").read_text())
    git(["commit", "-q", "-am", "main"], dst)
    return dst, git(["rev-parse", "HEAD"], dst), lts0


def make_product(root: Path, dm_mut=(), aibox_mut=()):
    root.mkdir(parents=True, exist_ok=True)
    return wrapper(root / "docs-matrix", "fake_docs_matrix.py", dm_mut), wrapper(root / "aibox", "fake_aibox.py", aibox_mut)


def run_suite(workdir: Path, repo: Path, lts0: str, dm_mut=(), aibox_mut=(), journeys=(), extra=(), selftest=True):
    dm, aibox = make_product(workdir / "product", dm_mut, aibox_mut)
    ev = workdir / "evidence"
    cmd = [sys.executable, "-I", str(RUNNER), "--docs-matrix", str(dm), "--aibox", str(aibox), "--evidence", str(ev), "--work-dir", str(workdir),
           "--repo", str(repo), "--lts0-commit", lts0, "--gate-image-digest", "sha256:" + "1" * 64, "--hugo", str(FAKES / "fake_hugo.sh"), *extra]
    if selftest:
        cmd += ["--gate-mode", "selftest"]
    for j in journeys:
        cmd += ["--journey", j]
    cp = subprocess.run(cmd, capture_output=True, text=True, timeout=3000)
    try:
        summary = json.loads((ev / "summary.json").read_text())
    except (OSError, ValueError):
        summary = {}
    return cp.returncode, summary, ev, cp


def failed_journeys(summary):
    return sorted(j["journey"] for j in summary.get("journeys", []) if j["outcome"] == "failed")
