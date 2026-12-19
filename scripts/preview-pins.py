#!/usr/bin/env python3
"""Write features/src/workspace/preview/pins.json (workspace-preview@v1 PV-007, PV-073).

Starts from the draft of fixtures/delivery/pins.draft.json and fills what is decided by the repository itself or was
checked against the publisher: the yazi-assets digest (from the files of share/yazi), the Yazi pin that the assets were
written for, and the Debian version of vim. The built executables and the sidecar image stay unverified here: their
digests exist only after the reproducible build of the gate.

Usage: preview-pins.py [write|check]
"""
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
FEATURE = ROOT / "features/src/workspace/preview"
DRAFT = ROOT / "spec/workspace-preview/v1/fixtures/delivery/pins.draft.json"
YAZI_PIN = "26.9.1"
VIM_VERSION = "2:9.1.1230-2+deb13u2"
VIM_CHECK = (
    "2026-12-19: the Debian trixie Packages indexes (main and security, amd64 and arm64) list vim "
    + VIM_VERSION
    + "; the apt Release signatures are verified by apt at the image build, not here"
)


def assets_digest():
    hashes = sorted(
        hashlib.sha256(p.read_bytes()).hexdigest() for p in (FEATURE / "share/yazi").rglob("*") if p.is_file()
    )
    return hashlib.sha256(("\n".join(hashes) + "\n").encode()).hexdigest()


def build():
    pins = json.loads(DRAFT.read_text())
    for item in pins["items"]:
        if item["name"] == "yazi-assets":
            item.update(status="verified", yaziPin=YAZI_PIN)
            item["sha256"] = {"any": assets_digest()}
        elif item["name"] == "vim":
            item.update(status="verified", version=VIM_VERSION, check=VIM_CHECK)
    return json.dumps(pins, indent=2) + "\n"


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "write"
    text = build()
    target = FEATURE / "pins.json"
    if mode == "check":
        sys.exit(0 if target.exists() and target.read_text() == text else "pins.json is not current: run scripts/preview-pins.py")
    target.write_text(text)
