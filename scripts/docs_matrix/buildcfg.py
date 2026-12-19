"""What a Hugo build needs to know about the candidate it builds: the page metadata, the archive notice and the
edit-link base, written as a Hugo configuration override. The dropdown itself is rendered by Hugo from the manifest."""
from __future__ import annotations

import json
from pathlib import Path

from . import core
from .core import DocsMatrixError, norm_url


def build_context(manifest, profile, base_url: str, record, content_path: str = "docs-site/content/") -> dict:
    line = profile["line"]
    ln = core.find_line(manifest, line)
    base = norm_url(base_url)
    entry, role = None, "local"
    for r, _ in core.entries(ln):
        if r["url"] == base:
            entry, role = r, "archive"
    if role == "local" and ln["current"]["url"] == base:
        if ln["role"] == "preview":
            entry, role = core.newest(ln["releases"]), "preview-root"
        else:
            role = "current"
            entry = next((r for r in ln["releases"] if r["version"] == ln["current"]["release"]), None)
    if record is not None:
        if record["line"] != line:
            raise DocsMatrixError(f"the record is of line {record['line']}, not {line}")
        if entry is None or entry["version"] != record["version"] or entry["identity"] != "candidate":
            raise DocsMatrixError(f"the record of {record['version']} is not the manifest entry this build ({role}) shows")
        if entry["candidate"]["candidateId"] != core.candidate_id(record["version"], record["sourceTree"], record["binaries"]):
            raise DocsMatrixError("the record does not match the candidate of the manifest entry")
    dm = {"metaPrefix": profile["metaPrefix"], "product": profile["product"], "role": role, "version": "", "channel": "",
          "candidateId": "", "noticeClass": "", "noticeText": "", "currentDocsURL": ""}
    config: dict = {"params": {"docsmatrix": dm}}
    if role in ("archive", "preview-root"):
        # An archive or a preview root is immutable and reproducible (DM-023, DM-032): no alias redirect pages, no git dates, no Print output and
        # one page per list. The v1 hugo.yaml says the same; a line whose current site keeps its aliases (v0) gets this from the role only.
        config.update({"disableAliases": True, "enableGitInfo": False, "outputs": {"section": ["HTML", "RSS", "Markdown"]},
                       "pagination": {"pagerSize": 1000, "disableAliases": True}})
    if entry is not None and entry["identity"] == "candidate" and record is not None:
        dm.update({"version": entry["version"], "channel": entry["channel"], "candidateId": entry["candidate"]["candidateId"]})
        config["params"]["editURL"] = {"default": f"{profile['repositoryURL']}/blob/{entry['version']}/{content_path}"}
        if role == "archive":
            stable = [x for x in manifest["lines"] if x["role"] == "stable"]
            dm.update({"noticeClass": "prerelease-notice" if entry["channel"] in ("alpha", "beta") else "archive-notice",
                       "noticeText": core.notice_text(profile, entry["version"], entry["channel"]),
                       "currentDocsURL": stable[0]["current"]["url"] if stable else ""})
    return config


def write_config(out: Path, config: dict) -> None:
    out.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def reserved_paths(root: Path, manifest, base_url: str) -> list[str]:
    """Files of a build whose published path is a shared file of the site (the build must not emit them)."""
    base, site = norm_url(base_url), manifest["siteBase"]
    if not base.startswith(site):
        return []
    prefix = base[len(site):]
    found = []
    for p in sorted(root.rglob("*")):
        if p.is_file() or p.is_symlink():
            rel = p.relative_to(root).as_posix()
            if prefix + rel in core.SHARED_FILES and rel != ".nojekyll":
                found.append(rel)
    return found
