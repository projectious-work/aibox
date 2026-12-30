"""Digests of the executables of the Feature workspace/preview for the release toolchain (PV-007)."""
from __future__ import annotations

import tempfile
from pathlib import Path

from .build import PINNED, go_build
from .core import ROOT, run, sha256_file, write_json


def refresh(out):
    """Builds the four executables and the preview image with the release toolchain and writes the filled pins file to `out`."""
    with tempfile.TemporaryDirectory(prefix="aibox-pins-") as tmp:
        work = Path(tmp)
        for name in PINNED:
            for arch in ("amd64", "arm64"):
                go_build(name, "linux", arch, work / f"{name}-linux-{arch}")
        digest = run(["python3", ROOT / "scripts/preview-image.py", "build", "--containerfile", ROOT / "features/src/workspace/preview/share/image/Containerfile",
                      "--bin-dir", work, "--out", work / "image"], env={"SOURCE_DATE_EPOCH": "0"}).stdout.strip()
        built = {n: {a: sha256_file(work / f"{n}-linux-{a}") for a in ("amd64", "arm64")} for n in PINNED}
        write_json(work / "digests.json", {"built": built, "sidecar": digest[len("sha256:"):]})
        run(["python3", ROOT / "scripts/preview-pins.py", "--digests", work / "digests.json", "--out", out])
