"""Building the v1 Hugo site for J-CT-03 and J-CT-04 (once per run)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .proc import Result, run

GATE_IMAGE = "localhost/aibox-docs-build:go1.27.0"
SAFE_PATH = "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin"


def build(repo: Path, dest: str, timeout: int = 900) -> tuple[bool, Result | None, str]:
    """Build the site into `dest` with scripts/build-docs.sh, with a local `hugo` or in
    the gate image through podman. Returns (built, result, how)."""
    script = repo / "scripts" / "build-docs.sh"
    if not script.is_file():
        return False, None, "scripts/build-docs.sh missing"
    path = os.environ.get("PATH", SAFE_PATH)
    if shutil.which("hugo"):
        env = {"PATH": path, "HOME": os.environ.get("HOME", "/nonexistent"), "LANG": "C.UTF-8"}
        res = run(["bash", str(script), "--destination", dest], env=env, cwd=str(repo), timeout=timeout)
        return res.exit == 0, res, "hugo on PATH"
    podman = shutil.which("podman")
    if podman:
        env = {"PATH": path, "HOME": os.environ.get("HOME", "/nonexistent")}
        res = run([podman, "run", "--rm", "-v", f"{repo}:/w:Z", "-v", f"{dest}:/out:Z", "-w", "/w",
                   GATE_IMAGE, "./scripts/build-docs.sh", "--destination", "/out"],
                  env=env, cwd=str(repo), timeout=timeout)
        return res.exit == 0, res, f"podman {GATE_IMAGE}"
    return False, None, "neither hugo nor podman is available (use --site DIR)"


def page_html(site: Path, mode: str) -> Path | None:
    """The built page of a recipe: <site>/**/credentials/<mode>/index.html."""
    for p in site.rglob("index.html"):
        if p.parent.name == mode and p.parent.parent.name == "credentials":
            return p
    return None
