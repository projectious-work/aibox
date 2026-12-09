"""The Go SDK client of the pinned module (OI-177): built once from tests/acceptance/v1-09/sdkclient, run per context.

The program prints one JSON object of what the SDK client saw; it judges nothing. The checks are in the journey.
Building needs `go` and the module cache (the gate image); without them the journey fails with that reason."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import contract as C

SDK_DIR = "./tests/acceptance/v1-09/sdkclient"
GO_ENV_NAMES = ("PATH", "HOME", "GOCACHE", "GOMODCACHE", "GOFLAGS", "GOTOOLCHAIN", "GOPATH", "GOPROXY", "GOFLAGS")
_built: dict[str, str] = {}


class SdkUnavailable(Exception):
    pass


def build(work: str) -> str:
    """The path of the built client (cached per work dir)."""
    if work in _built and os.path.exists(_built[work]):
        return _built[work]
    if shutil.which("go") is None:
        raise SdkUnavailable("the Go SDK client is built with `go build` and `go` is not on PATH: run in the gate image")
    env = {k: v for k, v in os.environ.items() if k in GO_ENV_NAMES}
    env["LANG"] = "C.UTF-8"
    out = os.path.join(work, "sdkclient")
    cp = subprocess.run(["go", "build", "-o", out, SDK_DIR], cwd=C.REPO, env=env, capture_output=True, text=True, timeout=600)
    if cp.returncode != 0:
        raise SdkUnavailable("go build of the SDK client failed: " + (cp.stderr or cp.stdout)[-600:])
    _built[work] = out
    return out


def run(client: str, aibox: str, serve_args: list[str], env: dict, cwd: str, *, call: str | None = None, args: dict | None = None,
        read: str | None = None, timeout: float = 90) -> dict:
    """Run the client; its environment is `env` (the aibox it starts inherits it). `serve_args` follow `mcp serve`."""
    argv = [client, "-bin", aibox]
    if call:
        argv += ["-call", call, "-args", json.dumps(args or {})]
    if read:
        argv += ["-read", read]
    argv += ["--"] + serve_args
    cp = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    lines = [l for l in cp.stdout.splitlines() if l.strip()]
    try:
        rep = json.loads(lines[-1])
    except (IndexError, ValueError):
        return {"connected": False, "errors": [f"the SDK client printed no report (exit {cp.returncode}): {cp.stderr[-300:]}"], "closed": False}
    rep["exit"] = cp.returncode
    return rep
