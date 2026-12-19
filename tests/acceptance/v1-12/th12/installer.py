"""The installer of `workspace/theme` run against fakes (J-TH-13): a fake root, `dpkg` and `curl` of features/test/fakes and a
generated archive in place of the Starship release. The package is the one `scripts/v1-05-features.mjs stage` builds from the
sources; the binaries it packs are small scripts that name their architecture, since the journey compares installation, not code."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from tw11.core import Result, T, run, write

FAKES = "features/test/fakes"
BASHRC = "# Debian bashrc\n[ -z \"$PS1\" ] && return\n"


def stage(t: T, name: str) -> Path | None:
    """Stage workspace/theme into a fresh directory; None where node is missing (the caller records the missing input)."""
    node = _which("node")
    if not node:
        return None
    repo = t.tools.repo
    bins = t.tmp(f"{name}-bins")
    for arch in ("amd64", "arm64"):
        write(bins / f"aibox-theme-linux-{arch}", f"#!/bin/sh\necho aibox-theme 1.0.0 {arch}\n", 0o755)
    out = t.tmp(f"{name}-stage")
    r = run([node, "scripts/v1-05-features.mjs", "stage", "--registry", "localhost:5000/aibox-features", "--out", str(out), "--feature", "workspace/theme",
             "--runtime-bin-dir", str(bins)], env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(t.tmp(f"{name}-home"))}, cwd=repo, timeout=300)
    if r.exit != 0:
        raise RuntimeError(f"stage failed: {r.err[-300:]}")
    return out / "namespace-1" / "theme"


def _which(name: str) -> str | None:
    for d in os.environ.get("PATH", "").split(":"):
        p = Path(d) / name
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


class Container:
    """A fake root and the state of the fake dpkg and curl."""

    def __init__(self, t: T, name: str, arch: str, pins: dict):
        self.t, self.arch = t, arch
        self.root = t.tmp(f"{name}-root")
        self.state = t.tmp(f"{name}-state")
        write(self.root / "etc" / "os-release",
              'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nNAME="Debian GNU/Linux"\nVERSION_ID="13"\nVERSION="13 (trixie)"\nVERSION_CODENAME=trixie\nID=debian\n')
        write(self.root / "etc" / "bash.bashrc", BASHRC)
        write(self.state / "arch", arch + "\n")
        write(self.state / "available", "")
        write(self.state / "installed", "")
        # the archive of the release: a gzip tar holding an executable `starship`
        item = next(i for i in pins["items"] if i["name"] == "starship")
        src = t.tmp(f"{name}-archive")
        write(src / "starship", f"#!/bin/sh\necho starship {item['version']}\n", 0o755)
        archive = src / "starship.tar.gz"
        subprocess.run(["tar", "-czf", str(archive), "--sort=name", "--mtime=@0", "--owner=0", "--group=0", "-C", str(src), "starship"], check=True)
        self.sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        arch_name = "x86_64" if arch == "amd64" else "aarch64"
        write(self.state / "urls", f"https://github.com/starship/starship/releases/download/v{item['version']}/starship-{arch_name}-unknown-linux-musl.tar.gz {archive}\n")
        self.starship_version = item["version"]

    def tree(self) -> dict[str, str]:
        out = {}
        for p in sorted(self.root.rglob("*")):
            rel = str(p.relative_to(self.root))
            out[rel] = "dir" if p.is_dir() and not p.is_symlink() else hashlib.sha256(p.read_bytes()).hexdigest()
        return out

    def run(self, t: T, package: Path, *, version: str | None = None, pins_file: Path | None = None) -> Result:
        env = {"PATH": f"{t.tools.repo / FAKES}:/usr/bin:/bin", "HOME": str(self.state), "TMPDIR": str(self.state), "AIBOX_FEATURE_ROOT": str(self.root),
               "FAKE_STATE": str(self.state)}
        if version is not None:
            env["VERSION"] = version
        if pins_file is not None:
            env["AIBOX_THEME_PINS_FILE"] = str(pins_file)
        return run([str(package / "install.sh")], env=env, cwd=package, timeout=120)


def test_pins(t: T, name: str, real: dict, sha: str, **changes) -> Path:
    """The product's pins.json with the digests of the generated archive (the seam of install.sh, used only with a fake root)."""
    pins = json.loads(json.dumps(real))
    for item in pins["items"]:
        if item["name"] == "starship":
            item["sha256"] = {"amd64": sha, "arm64": sha}
            item.update(changes)
    p = t.tmp(f"{name}-pins") / "pins.json"
    write(p, json.dumps(pins, indent=2) + "\n")
    return p
