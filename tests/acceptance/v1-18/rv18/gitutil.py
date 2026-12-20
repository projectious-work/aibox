"""Helpers for reading what git children were given and for building small repositories of the journeys."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
GIT_ENV = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0",
           "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_NAME": "Fixture",
           "GIT_COMMITTER_EMAIL": "fixture@example.invalid", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}


def git(repo: Path | str, *args: str, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    """The harness's own git (never the product's), isolated from every user and system setting."""
    e = {**GIT_ENV, "HOME": str(repo), **(env or {})}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=e, check=check, timeout=60)


def strip_ansi(data: bytes) -> bytes:
    return ANSI.sub(b"", data)


def prefix(contract) -> list[str]:
    return contract.interfaces["tasks"]["gitInvocation"]["argvPrefix"][1:]


def subcommand(argv: list[str], pre: list[str], extra: list[str] | None = None) -> str | None:
    """The git subcommand of a recorded child argv, after the fixed prefix (and the extra -c options of pr fetch)."""
    rest = argv[len(pre):]
    extra = extra or []
    if rest[:len(extra)] == extra:
        rest = rest[len(extra):]
    return rest[0] if rest else None


def prefix_problems(calls: list[dict], pre: list[str], extra: list[str] | None = None) -> list[str]:
    out = []
    for c in calls:
        want = pre + (extra or [] if (c["argv"] and "fetch" in c["argv"]) else [])
        if c["argv"][:len(pre)] != pre:
            out.append(f"git child without the argument prefix: {c['argv'][:len(pre) + 2]}")
        elif extra and "fetch" in c["argv"] and c["argv"][len(pre):len(pre) + len(extra)] != extra:
            out.append("the pr fetch child lacks -c transfer.credentialsInUrl=die")
    return out


def make_pull_remote(base: Path) -> tuple[Path, Path, str, str]:
    """A bare repository B with `main` and refs/pull/7/head (a commit that main lacks), and a clone R with remote origin.
    Returns (B, R, main commit, pr commit)."""
    b, seed, r = base / "B.git", base / "seed", base / "R"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(b)], check=True, env={**GIT_ENV, "HOME": str(base)})
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    (seed / "a.txt").write_text("one\ntwo\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "base")
    main_sha = git(seed, "rev-parse", "HEAD").stdout.decode().strip()
    git(seed, "push", "-q", str(b), "main:main")
    git(seed, "checkout", "-q", "-b", "pr")
    (seed / "a.txt").write_text("one\ntwo\nthree\n")
    (seed / "pr-new.txt").write_text("from the pull request\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "pr")
    pr_sha = git(seed, "rev-parse", "HEAD").stdout.decode().strip()
    git(seed, "push", "-q", str(b), "pr:refs/pull/7/head")
    subprocess.run(["git", "clone", "-q", str(b), str(r)], check=True, env={**GIT_ENV, "HOME": str(base)})
    return b, r, main_sha, pr_sha


def refs(repo: Path) -> dict[str, str]:
    out = git(repo, "for-each-ref", "--format=%(refname) %(objectname)").stdout.decode().splitlines()
    return dict(line.split(" ", 1) for line in out)
