"""Writing the candidate stamp of a built tree and the empty-state preview root."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from . import archive, core
from .core import DocsMatrixError, norm_url
from .schemas import schema_errors


def _hugo_version() -> str:
    try:
        text = subprocess.run(["hugo", "version"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise DocsMatrixError("cannot detect the Hugo version: pass --hugo-version or install hugo") from exc
    m = re.search(r"v(\d+\.\d+\.\d+)", text)
    if not m:
        raise DocsMatrixError(f"cannot read the Hugo version from: {text.strip()}")
    return m[1]


def _theme_from_go_mod(docs_dir: Path):
    gomod = docs_dir / "go.mod"
    if not gomod.is_file():
        raise DocsMatrixError(f"cannot detect the theme module: {gomod} does not exist")
    reqs = re.findall(r"^\s*(?:require\s+)?([a-z0-9.-]+(?:/[A-Za-z0-9._-]+)+)\s+(v\d+\.\d+\.\d+)\s*$", gomod.read_text(), re.M)
    reqs = [r for r in reqs if r[0] != "module"]
    themed = [r for r in reqs if "theme" in r[0]] or reqs
    if len(themed) != 1:
        raise DocsMatrixError(f"cannot pick the theme module from {gomod}")
    return themed[0]


def built_with(hugo=None, theme_module=None, theme_version=None, docs_dir: Path | None = None) -> dict:
    """builtWith of a stamp: explicit values, else DOCS_MATRIX_* environment, else the running hugo and docs-site/go.mod."""
    hugo = hugo or os.environ.get("DOCS_MATRIX_HUGO_VERSION") or _hugo_version()
    module = theme_module or os.environ.get("DOCS_MATRIX_THEME_MODULE")
    version = theme_version or os.environ.get("DOCS_MATRIX_THEME_VERSION")
    if not (module and version):
        module, version = _theme_from_go_mod(docs_dir or Path("docs-site"))
    return {"hugo": hugo, "theme": {"module": module, "version": version}}


def _write_stamp_file(root: Path, stamp: dict) -> None:
    errs = schema_errors("candidate-stamp", stamp)
    if errs:
        raise DocsMatrixError(f"the stamp would not be valid: {errs[0]}")
    (root / core.STAMP).write_text(archive.stamp_text(stamp), encoding="utf-8")


def role_of(manifest, line: str, base_url: str) -> str:
    ln = core.find_line(manifest, line)
    base = norm_url(base_url)
    if any(r["url"] == base for r, _ in core.entries(ln)):
        return "archive"
    if ln["current"]["url"] == base:
        return "preview-root"
    raise DocsMatrixError(f"{base} is neither the current URL nor an archive URL of {line}")


def write_stamp(a) -> None:
    """stamp write DIR: write candidate.json into a built tree (the digest excludes candidate.json itself)."""
    root = Path(a.dir)
    if not root.is_dir():
        raise DocsMatrixError(f"{a.dir} is not a directory")
    from .cli import load_manifest, load_profile, load_record  # local import: cli imports this module lazily
    manifest, profile = load_manifest(a.manifest), load_profile(a.profile)
    line = a.line or profile["line"]
    role = a.role or role_of(manifest, line, a.base_url)
    record = load_record(a.record) if a.record else None
    if record is None and role == "archive":
        raise DocsMatrixError("an archive needs --record")
    if record is not None and record["line"] != line:
        raise DocsMatrixError(f"the record is of line {record['line']}, not {line}")
    bw = built_with(a.hugo_version, a.theme_module, a.theme_version, Path(a.profile).resolve().parent)
    _write_stamp_file(root, archive.build_stamp(root, record, role, line, a.base_url, bw))


def write_empty_preview(out: Path, manifest, profile, base_url: str, bw: dict) -> None:
    """The empty state of a preview root: index.html and candidate.json with every candidate member null."""
    line = profile["line"]
    ln = core.find_line(manifest, line)
    if ln["role"] != "preview":
        raise DocsMatrixError(f"{line} is not a preview line")
    if ln["releases"]:
        raise DocsMatrixError(f"{line} has a shown release: its preview root is not empty")
    if norm_url(base_url) != ln["current"]["url"]:
        raise DocsMatrixError(f"{base_url} is not the current URL of {line}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(core.empty_preview_page(manifest, profile, base_url), encoding="utf-8")
    _write_stamp_file(out, archive.build_stamp(out, None, "preview-root", line, base_url, bw))
