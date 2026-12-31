"""Shared helpers: refusals, subprocesses, digests, versions, the identity of the candidate and the release record."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "projectious-work/aibox"
# The one toolchain of a release. tools/docs-build/Containerfile and the digests of
# features/src/workspace/preview/pins.json belong to it: change the three together.
GO_TOOLCHAIN = "go1.27.5"
TARGETS = (("darwin", "amd64"), ("darwin", "arm64"), ("linux", "amd64"), ("linux", "arm64"))
VERSION_RE = re.compile(r"^v?(1\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-(?:alpha|beta|rc)\.(?:0|[1-9]\d*))?)$")


class Refused(Exception):
    """The step stops and has changed nothing outside its output directory."""


def version_of(text):
    """The version without the leading v; only versions of the v1 line."""
    m = VERSION_RE.match(text)
    if not m:
        raise Refused(f"{text!r} is not a v1 version (1.MINOR.PATCH, optionally -alpha.N, -beta.N or -rc.N)")
    return m.group(1)


def is_prerelease(version):
    return "-" in version


def run(args, cwd=ROOT, env=None, check=True, echo=False):
    if echo:
        print("+ " + " ".join(str(a) for a in args), flush=True)
    try:
        cp = subprocess.run([str(a) for a in args], cwd=str(cwd), env={**os.environ, **(env or {})}, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise Refused(f"{args[0]} is not installed") from exc
    if check and cp.returncode != 0:
        raise Refused(f"{' '.join(str(a) for a in args[:4])} failed ({cp.returncode}): {(cp.stderr or cp.stdout).strip()[-2000:]}")
    return cp


def git(*args, check=True):
    return run(["git", *args], check=check).stdout.strip()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256(Path(path).read_bytes())


def write_json(path, doc):
    Path(path).write_text(json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"cannot read {path}: {exc}") from exc


def go_env(goos=None, goarch=None):
    env = {"GOTOOLCHAIN": GO_TOOLCHAIN, "CGO_ENABLED": "0", "GOFLAGS": ""}
    if goos:
        env.update(GOOS=goos, GOARCH=goarch)
    return env


def head():
    """Commit, tree and commit time of a clean HEAD."""
    if git("status", "--porcelain", "--untracked-files=all"):
        raise Refused("the working tree is not clean: a release is built only from a committed tree")
    return {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"), "epoch": int(git("log", "-1", "--format=%ct"))}


def release_dir(version, out=None):
    return Path(out).resolve() if out else ROOT / "dist" / "release" / f"v{version}"


class Record:
    """release-record.json (VER-040): what was built from which tree, and every step with its real outcome."""

    def __init__(self, directory):
        self.path = Path(directory) / "release-record.json"
        self.doc = read_json(self.path)

    @classmethod
    def create(cls, directory, doc):
        write_json(Path(directory) / "release-record.json", {**doc, "steps": []})
        return cls(directory)

    def step(self, name, outcome, **details):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.doc["steps"].append({"step": name, "outcome": outcome, "at": now, **details})
        write_json(self.path, self.doc)

    def last(self, name):
        found = [s for s in self.doc["steps"] if s["step"] == name]
        return found[-1] if found else None
