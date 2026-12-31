#!/usr/bin/env python3
"""Write features/src/workspace/preview/pins.json (workspace-preview@v3 PV-007, PV-073).

Starts from the draft of fixtures/delivery/pins.draft.json and fills what is decided by the repository itself or was
checked against the publisher: the yazi-assets digest (from the files of share/yazi), the Yazi pin that the assets were
written for, and the Debian version of vim.

The digests of the four built executables and of the sidecar image exist only after the reproducible build of the gate
(scripts/verify-v1-13.sh builds them and writes a digests file). With --digests FILE they are written as `verified`; without
it the entries already in pins.json are kept (a draft entry stays unverified). The gate refuses a committed pins.json whose
digests differ from the ones it has just built and pushed, so a `verified` here is always one that the last gate run checked.

Usage: preview-pins.py [write|check] [--digests FILE] [--out FILE]   (--out writes a copy and leaves pins.json alone)
  digests FILE: {"built": {"aibox-preview": {"amd64": hex, "arm64": hex}, ...}, "sidecar": hex}
"""
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
FEATURE = ROOT / "features/src/workspace/preview"
DRAFT = ROOT / "docs/specs/workspace-preview/v3/fixtures/delivery/pins.draft.json"
YAZI_PIN = "26.9.1"
VIM_VERSION = "2:9.1.1230-2+deb13u2"
# The architectures whose vim package a gate run compared (PV-007, checkedArchitectures): the gate compares the package
# that is installed in its own image (dpkg-query), so only the native architecture of the run. The committed file lists
# the architecture(s) of the runs that checked it; scripts/verify-v1-13.sh fails where its own architecture is not listed
# and `aibox-preview check` and the docs say that the other one is not checked by a run (apt verifies the signature at install).
VIM_CHECKED = ["amd64", "arm64"]
VIM_CHECK = (
    "the gate compares the version of the installed vim package with this entry (dpkg-query) on the architecture of its own image: "
    "checkedArchitectures lists the architectures a run has compared; "
    + VIM_VERSION
    + " is the version of the Debian trixie Packages indexes (main and security, 2026-12-19); the apt Release signatures are verified by apt at the install, not here"
)


def assets_digest():
    hashes = sorted(
        hashlib.sha256(p.read_bytes()).hexdigest() for p in (FEATURE / "share/yazi").rglob("*") if p.is_file()
    )
    return hashlib.sha256(("\n".join(hashes) + "\n").encode()).hexdigest()


BUILT = ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server")
BUILT_CHECK = "by build: sha256 of the built executable per architecture; the gate (scripts/verify-v1-13.sh) rebuilds twice and compares with this entry at every run"
SIDECAR_CHECK = (
    "digest of the image index (linux/amd64 and linux/arm64) that the gate builds twice with SOURCE_DATE_EPOCH=0 "
    "(scripts/preview-image.py), pushes to a throwaway registry on loopback and reads back; the gate compares with this entry at every run"
)


def build(digests=None):
    pins = json.loads(DRAFT.read_text())
    target = FEATURE / "pins.json"
    kept = {i["name"]: i for i in json.loads(target.read_text())["items"]} if target.exists() else {}
    for item in pins["items"]:
        name = item["name"]
        if digests is not None and name in BUILT:
            item.update(status="verified", check=BUILT_CHECK)
            item["sha256"] = {"amd64": digests["built"][name]["amd64"], "arm64": digests["built"][name]["arm64"]}
            item["checkedArchitectures"] = ["amd64", "arm64"]
            continue
        if digests is not None and name == "preview-sidecar-image":
            item.update(status="verified", version=item.get("version") or "1.0.0", check=SIDECAR_CHECK)
            item["sha256"] = {"any": digests["sidecar"]}
            item["checkedArchitectures"] = ["amd64", "arm64"]
            continue
        if digests is None and name in kept and (name in BUILT or name == "preview-sidecar-image"):
            item.clear()
            item.update(kept[name])
            continue
        if item["name"] == "yazi-assets":
            item.update(status="verified", yaziPin=YAZI_PIN)
            item["sha256"] = {"any": assets_digest()}
        elif item["name"] == "vim":
            item.update(status="verified", version=VIM_VERSION, check=VIM_CHECK, checkedArchitectures=list(VIM_CHECKED))
    return json.dumps(pins, indent=2) + "\n"


if __name__ == "__main__":
    args = sys.argv[1:]
    digests = None
    if "--digests" in args:
        at = args.index("--digests")
        digests = json.loads(pathlib.Path(args[at + 1]).read_text())
        del args[at : at + 2]
    out = None
    if "--out" in args:
        at = args.index("--out")
        out = pathlib.Path(args[at + 1])
        del args[at : at + 2]
    mode = args[0] if args else "write"
    text = build(digests)
    target = FEATURE / "pins.json"
    if out is not None:
        out.write_text(text)
        sys.exit(0)
    if mode == "check":
        sys.exit(0 if target.exists() and target.read_text() == text else "pins.json is not current: run scripts/preview-pins.py")
    target.write_text(text)
