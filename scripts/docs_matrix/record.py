"""`docs-matrix candidate record`: write the candidate record of a release (docs-matrix@v1 DM-004; V1-19 verification round 2, O5).

The record is made from the clean HEAD of the release branch after the binaries are built and before the tag: version, line,
sourceTree and sourceCommit of HEAD, the published binaries with their SHA-256, the documented journeys and the release-notes file with
its digest. It validates the record against the schema, refuses a dirty tree, a missing binary or notes file and an existing record that
differs, and never tags, publishes or deploys."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .core import DocsMatrixError, sha256_hex
from .schemas import schema_errors

TARGET_RE = re.compile(r"^(linux|darwin)/(amd64|arm64)$")


class RecordRefused(DocsMatrixError):
    pass


def git(repo: Path, *args: str) -> str:
    cp = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if cp.returncode != 0:
        raise RecordRefused(f"git {' '.join(args)} failed: {cp.stderr.strip()}")
    return cp.stdout


def release_notes_page(version: str) -> str:
    return f"changelog/release-{version.replace('.', '-')}/index.html"


def build_record(repo: Path, version: str, binaries: list[str], journeys_file: Path, notes_file: str | None, notes_page: str | None,
                 targets: list[str] | None) -> dict:
    repo = Path(repo)
    if not version.startswith("v"):
        version = "v" + version
    if git(repo, "status", "--porcelain", "--untracked-files=all").strip():
        raise RecordRefused("the working tree is not clean: commit or stash everything first (the record names the tree of HEAD)")
    bins, seen = [], set()
    for item in binaries:
        target, sep, path = item.partition("=")
        if not sep or not TARGET_RE.match(target):
            raise RecordRefused(f"--binary {item!r}: expected TARGET=FILE with TARGET one of linux/amd64, linux/arm64, darwin/amd64, darwin/arm64")
        if target in seen:
            raise RecordRefused(f"target {target} is given twice")
        seen.add(target)
        p = Path(path)
        if not p.is_file():
            raise RecordRefused(f"the binary of {target} is missing: {path}")
        bins.append({"target": target, "file": p.name, "sha256": sha256_hex(p.read_bytes())})
    if not bins:
        raise RecordRefused("no binary: pass --binary TARGET=FILE for every target the release publishes")
    for t in targets or []:
        if t not in seen:
            raise RecordRefused(f"the release publishes {t} but no --binary was given for it")
    bins.sort(key=lambda b: b["target"])
    notes_rel = notes_file or f"release-notes/{version}.md"
    notes_path = repo / notes_rel
    if not notes_path.is_file():
        raise RecordRefused(f"the release-notes file is missing: {notes_rel}")
    if not git(repo, "ls-files", "--", notes_rel).strip():
        raise RecordRefused(f"the release-notes file {notes_rel} is not committed")
    jf = Path(journeys_file)
    if not jf.is_file():
        raise RecordRefused(f"the journeys file is missing: {jf}")
    try:
        journeys = json.loads(jf.read_text())
    except ValueError as exc:
        raise RecordRefused(f"{jf} is not JSON: {exc}") from exc
    m = re.match(r"^v(\d+)\.", version)
    if not m:
        raise RecordRefused(f"{version} is not a version")
    rec = {"schema": "docs-matrix.candidate-record/v1", "version": version, "line": f"v{m.group(1)}.x",
           "sourceTree": git(repo, "rev-parse", "HEAD^{tree}").strip(), "sourceCommit": git(repo, "rev-parse", "HEAD").strip(),
           "binaries": bins, "journeys": journeys,
           "releaseNotes": {"file": notes_rel, "sha256": sha256_hex(notes_path.read_bytes()), "page": notes_page or release_notes_page(version)}}
    errs = schema_errors("candidate-record", rec)
    if errs:
        raise RecordRefused(f"the record does not validate against the schema: {errs[0]}")
    return rec


def run(a) -> int:
    import sys
    repo = Path(a.repo)
    rec = build_record(repo, a.version, a.binary or [], Path(a.journeys) if a.journeys else repo / "docs-site/candidate-journeys.json",
                       a.release_notes, a.notes_page, [t for t in (a.targets or "").split(",") if t])
    out = Path(a.output) if a.output else repo / "dist" / f"candidate-{rec['version']}.json"
    text = json.dumps(rec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if out.exists():
        if out.read_text() == text:
            sys.stderr.write(f"docs-matrix: {out} already holds this record; nothing to change\n")
            return 0
        raise RecordRefused(f"{out} exists and differs from the record made now: inspect it, and remove it only if it is stale")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    sys.stderr.write(f"docs-matrix: wrote {out}\n")
    return 0
