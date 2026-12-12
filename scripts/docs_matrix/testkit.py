"""Builders of candidate records, manifests and seeded publication remotes for the tests and the matrix check.
Nothing here is used by the checker or the deployment itself."""
from __future__ import annotations

import json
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
