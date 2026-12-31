"""Tools of a guided release: checks what is there, and on Linux fetches Go and Hugo Extended into dist/ when they are missing.

The dev container of the v0 line has Node, git, gh, jq and ssh-keygen, but neither Go nor Hugo. Nothing is installed into the system.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
import platform
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from .core import GO_TOOLCHAIN, ROOT, Refused, run

# The h1 sums of sum.golang.org for the toolchain modules, and the digests of the checksum file of the Hugo release.
# The Hugo version is the one of tools/docs-build/Containerfile.
GO_SUMS = {"amd64": "h1:sPYjVmg/vHAi/rEghTfQ5CSKqd8QbAv6L5gH4KGPkms=", "arm64": "h1:xqtd9UKflCdYzddKKf91/hK230lMTqlPHPimV/aLMlw="}
HUGO_VERSION = "0.167.0"
HUGO_SHA256 = {"amd64": "0163f5c3deddac1f494a1629ddc40c65d18de9d5794facd98f7f96ac2c7d8957",
               "arm64": "c73eaba13738754b50de4d07606670d5c0cd2eaaf2057af657cec9efd3b01876"}
BREW = {"node": "node", "jq": "jq", "gh": "gh", "go": "go", "hugo": "hugo", "npm": "node", "git": "git", "ssh-keygen": "openssh"}


def architecture():
    return {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine(), "")


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=300) as resp:
            return resp.read()
    except (urllib.error.URLError, OSError) as exc:
        raise Refused(f"cannot download {url}: {exc}") from exc


def go_module_sum(archive):
    """The h1 sum of a module zip, as Go computes it: SHA-256 over the sorted lines "digest  name"."""
    lines = "".join(f"{hashlib.sha256(archive.read(n)).hexdigest()}  {n}\n" for n in sorted(archive.namelist()))
    return "h1:" + base64.b64encode(hashlib.sha256(lines.encode()).digest()).decode()


def unpack_go(data, expected, target):
    """Unpacks a toolchain module as the go command does: without its prefix, _go.mod back to go.mod, tools executable."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    if go_module_sum(archive) != expected:
        raise Refused("the downloaded Go toolchain does not have the expected checksum")
    for name in archive.namelist():
        parts = name.split("/", 2)[2].split("/")
        if parts[-1] == "_go.mod":
            parts[-1] = "go.mod"
        path = target.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(archive.read(name))
        if parts[0] == "bin" or parts[:2] == ["pkg", "tool"]:
            path.chmod(0o755)


def unpack_hugo(data, expected, target):
    if hashlib.sha256(data).hexdigest() != expected:
        raise Refused("the downloaded Hugo does not have the expected checksum")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        (target / "bin").mkdir(parents=True)
        (target / "bin/hugo").write_bytes(tar.extractfile("hugo").read())
        (target / "bin/hugo").chmod(0o755)


def provide(name, store, say):
    """The bin directory of a downloaded tool. The directory gets its name only when it is complete."""
    arch = architecture()
    if platform.system() != "Linux" or arch not in GO_SUMS:
        raise Refused(f"{name} is missing or too old. On macOS: brew install {BREW[name]}")
    version = GO_TOOLCHAIN if name == "go" else f"hugo{HUGO_VERSION}"
    target = store / f"{version}-linux-{arch}"
    if not target.is_dir():
        say(f"{name} is missing: downloading {version} for linux/{arch} into {store.relative_to(ROOT) if store.is_relative_to(ROOT) else store}")
        store.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=store) as tmp:
            stage = Path(tmp) / "stage"
            if name == "go":
                unpack_go(fetch(f"https://proxy.golang.org/golang.org/toolchain/@v/v0.0.1-{GO_TOOLCHAIN}.linux-{arch}.zip"), GO_SUMS[arch], stage)
            else:
                unpack_hugo(fetch(f"https://github.com/gohugoio/hugo/releases/download/v{HUGO_VERSION}/hugo_extended_{HUGO_VERSION}_linux-{arch}.tar.gz"),
                            HUGO_SHA256[arch], stage)
            stage.rename(target)
    return target / "bin"


def usable(name):
    if not shutil.which(name):
        return False
    if name == "go":  # a Go of 1.21 or later fetches the pinned toolchain itself
        cp = run(["go", "version"], env={"GOTOOLCHAIN": GO_TOOLCHAIN}, check=False)
        return cp.returncode == 0 and cp.stdout.split()[2:3] == [GO_TOOLCHAIN]
    if name == "hugo":
        return "extended" in run(["hugo", "version"], check=False).stdout
    return True


def ensure(say, store=None):
    """Puts every tool on PATH, or says what to install."""
    missing = [n for n in ("git", "node", "npm", "jq", "ssh-keygen") if not shutil.which(n)]
    if missing:
        names = " ".join(sorted({BREW[n] for n in missing}))
        raise Refused(f"not installed: {', '.join(missing)}. On macOS: brew install {names}. In the dev container: sudo apt-get install the same tools")
    for name in ("go", "hugo"):
        if not usable(name):
            os.environ["PATH"] = f"{provide(name, store or ROOT / 'dist/release-tools', say)}{os.pathsep}{os.environ['PATH']}"
            if not usable(name):
                raise Refused(f"the downloaded {name} does not run here")
