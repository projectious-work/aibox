"""Tools of a guided release: checks what is there, and on Linux fetches Go and Hugo Extended into dist/ when they are missing.

The dev container of the v0 line has Node, git, gh and jq, but neither Go nor Hugo. Nothing is installed into the system.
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
# The first gh with `release verify` is 2.81; the dev container of the v0 line has 2.46.
GH_VERSION = "2.89.0"
GH_SHA256 = {"amd64": "d0422caade520530e76c1c558da47daebaa8e1203d6b7ff10ad7d6faba3490d8",
             "arm64": "9e64a623dfc242990aa5d9b3f507111149c4282f66b68eaad1dc79eeb13b9ce5"}
BREW = {"node": "node", "jq": "jq", "gh": "gh", "go": "go", "hugo": "hugo", "npm": "node", "git": "git"}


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


def unpack_binary(name, member, data, expected, target):
    if hashlib.sha256(data).hexdigest() != expected:
        raise Refused(f"the downloaded {name} does not have the expected checksum")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        (target / "bin").mkdir(parents=True)
        (target / "bin" / name).write_bytes(tar.extractfile(member).read())
        (target / "bin" / name).chmod(0o755)


def provide(name, store, say):
    """The bin directory of a downloaded tool. The directory gets its name only when it is complete."""
    arch = architecture()
    if platform.system() != "Linux" or arch not in GO_SUMS:
        raise Refused(f"{name} is missing or too old. On macOS: brew install {BREW[name]}, or brew upgrade {BREW[name]}")
    version = {"go": GO_TOOLCHAIN, "hugo": f"hugo{HUGO_VERSION}", "gh": f"gh{GH_VERSION}"}[name]
    target = store / f"{version}-linux-{arch}"
    if not target.is_dir():
        say(f"{name} is missing or too old: downloading {version} for linux/{arch} into {store.relative_to(ROOT) if store.is_relative_to(ROOT) else store}")
        store.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=store) as tmp:
            stage = Path(tmp) / "stage"
            if name == "go":
                unpack_go(fetch(f"https://proxy.golang.org/golang.org/toolchain/@v/v0.0.1-{GO_TOOLCHAIN}.linux-{arch}.zip"), GO_SUMS[arch], stage)
            elif name == "gh":
                unpack_binary("gh", f"gh_{GH_VERSION}_linux_{arch}/bin/gh",
                              fetch(f"https://github.com/cli/cli/releases/download/v{GH_VERSION}/gh_{GH_VERSION}_linux_{arch}.tar.gz"), GH_SHA256[arch], stage)
            else:
                unpack_binary("hugo", "hugo", fetch(f"https://github.com/gohugoio/hugo/releases/download/v{HUGO_VERSION}/hugo_extended_{HUGO_VERSION}_linux-{arch}.tar.gz"),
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
    if name == "gh":
        return "gh release verify " in run(["gh", "release", "verify", "--help"], check=False).stdout
    return True


def require(name, say, store=None):
    """Puts a tool on PATH that can do what the release needs."""
    if usable(name):
        return
    os.environ["PATH"] = f"{provide(name, store or ROOT / 'dist/release-tools', say)}{os.pathsep}{os.environ['PATH']}"
    if not usable(name):
        raise Refused(f"the downloaded {name} does not run here")


def ensure(say, store=None):
    """Puts every tool on PATH, or says what to install."""
    missing = [n for n in ("git", "node", "npm", "jq") if not shutil.which(n)]
    if missing:
        names = " ".join(sorted({BREW[n] for n in missing}))
        raise Refused(f"not installed: {', '.join(missing)}. On macOS: brew install {names}. In the dev container: sudo apt-get install the same tools")
    for name in ("go", "hugo"):
        require(name, say, store)
