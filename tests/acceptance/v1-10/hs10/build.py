"""Building the shipped aibox-harness with the command of
interfaces.json ownedFeatures[workspace/runtime].tool.build."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from .core import MissingInput, Result, run, sha256_file

SKIP_DIRS = {".git", "cli", "docs-site", "archive", "evidence", "node_modules", "target", "tests",
             "ledger", "docs", "images", "addons", "templates", "assets", "release-notes"}  # docs holds docs/specs and docs/dev-notes
BUILD_FLAGS = ["build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o"]
PACKAGE = "./cmd/aibox-harness"


def go_env(go: str, extra: dict[str, str]) -> dict[str, str]:
    """An allowlisted environment for the Go toolchain. Module cache, proxy and
    flags come from the toolchain's own view of the runner environment."""
    cp = subprocess.run([go, "env", "-json", "GOMODCACHE", "GOPATH", "GOPROXY", "GOFLAGS", "GOSUMDB"],
                        capture_output=True, text=True, timeout=60)
    cfg = json.loads(cp.stdout) if cp.returncode == 0 and cp.stdout.strip().startswith("{") else {}
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": extra.get("HOME", "/nonexistent"),
           "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=readonly"}
    for k in ("GOMODCACHE", "GOPATH", "GOPROXY", "GOSUMDB"):
        if cfg.get(k):
            env[k] = cfg[k]
    env.update(extra)
    return env


def copy_source(repo: Path, dest: Path) -> Path:
    """A copy of the module sources in `dest` (a different directory per build)."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("go.mod", "go.sum"):
        src = repo / name
        if not src.exists():
            raise MissingInput(name, "the Go module of this repository")
        shutil.copy2(src, dest / name)
    for entry in sorted(repo.iterdir()):
        if entry.is_dir() and entry.name not in SKIP_DIRS and not entry.name.startswith("."):
            if entry.name in ("cmd", "internal", "pkg") or _has_go(entry):
                shutil.copytree(entry, dest / entry.name, symlinks=True)
    return dest


def _has_go(d: Path) -> bool:
    return any(d.rglob("*.go"))


def build(go: str | None, repo: Path, workdir: Path, goarch: str, tag: str | None = None,
          label: str = "build") -> tuple[Result, Path]:
    """Build ./cmd/aibox-harness (or with a build tag) from a fresh copy of the
    sources in workdir/src; returns the result and the output path."""
    if not go:
        raise MissingInput("go", "the Go toolchain of the gate image (needed to build ./cmd/aibox-harness)")
    if not (repo / "cmd" / "aibox-harness").is_dir():
        raise MissingInput("cmd/aibox-harness", "the package of the launcher (HS-118)")
    src = copy_source(repo, workdir / "src")
    out = workdir / ("aibox-harness" + (f"-{tag}" if tag else ""))
    env = go_env(go, {"HOME": str(workdir), "GOCACHE": str(workdir / "gocache"), "CGO_ENABLED": "0",
                      "GOOS": "linux", "GOARCH": goarch})
    argv = [go, *BUILD_FLAGS[:-1]]
    if tag:
        argv += ["-tags", tag]
    argv += ["-o", str(out), PACKAGE]
    res = run(argv, env=env, cwd=src, timeout=1200)
    return res, out


def host_goarch() -> str:
    return {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "amd64")


def build_shipped(tools, workdir: Path, t) -> str:
    res, out = build(tools.go, tools.repo, workdir, host_goarch())
    if res.exit != 0 or not out.exists():
        t.check(False, "the shipped aibox-harness builds with the command of ownedFeatures[workspace/runtime]",
                reqs="HS-123", result=res)
        raise MissingInput("shipped aibox-harness", "go build ./cmd/aibox-harness failed")
    os.chmod(out, 0o755)
    return str(out)


def go_list_deps(go: str | None, repo: Path, workdir: Path) -> tuple[Result, list[str]]:
    if not go:
        raise MissingInput("go", "the Go toolchain (go list -deps ./cmd/aibox-harness)")
    env = go_env(go, {"HOME": str(workdir), "GOCACHE": str(workdir / "gocache"), "CGO_ENABLED": "0",
                      "GOOS": "linux", "GOARCH": host_goarch()})
    res = run([go, "list", "-deps", PACKAGE], env=env, cwd=repo, timeout=600)
    return res, [ln.strip() for ln in res.out.splitlines() if ln.strip()]


def digest(path: Path) -> str:
    return sha256_file(path)
