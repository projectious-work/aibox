"""Drives the Feature installer in a test root (install_probe.mjs) for the journeys that check what it did (PV-008, PV-009, PV-011, PV-090)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .lib import MissingInput, T

PROBE = Path(__file__).resolve().parent / "install_probe.mjs"


def probe(t: T, **spec) -> dict:
    """Run install.sh of workspace/preview in a fresh test root; the caller removes the directories with `cleanup`."""
    node = shutil.which("node")
    if not node:
        raise MissingInput("node", "the installer probe needs node (gate image)")
    p = subprocess.run([node, str(PROBE), str(t.tools.repo), json.dumps(spec)], capture_output=True, text=True, timeout=120, cwd=str(t.tools.repo))
    if p.returncode != 0 or not p.stdout.strip():
        raise MissingInput("install_probe.mjs", f"the installer probe failed: {p.stderr[-400:]}")
    out = json.loads(p.stdout.strip().splitlines()[-1])
    out["rootPath"] = Path(out["root"])
    return out


def cleanup(r: dict) -> None:
    shutil.rmtree(r["keep"], ignore_errors=True)
