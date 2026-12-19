"""Reading trees of a git repository as site listings (path -> sha256, or {mode, sha256})."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .core import DocsMatrixError, sha256_hex


def git(repo: Path, *args: str, check=True, input=None) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, input=input)
    if check and proc.returncode != 0:
        raise DocsMatrixError(f"git {' '.join(args)} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc


def ls_tree(repo: Path, rev: str):
    """[(mode, type, oid, path)] of every entry of the tree of rev, recursively (git ls-tree -r)."""
    raw = git(repo, "ls-tree", "-r", "-z", "--full-tree", rev).stdout
    out = []
    for rec in raw.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        out.append((mode, kind, oid, path.decode("utf-8")))
    return out


def blob_sha256(repo: Path, oids, cache: dict) -> None:
    """Fill cache oid -> sha256 of the blob content, reading every unseen blob once."""
    todo = [o for o in dict.fromkeys(oids) if o not in cache]
    if not todo:
        return
    proc = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert proc.stdin and proc.stdout
    try:
        for oid in todo:
            proc.stdin.write(oid.encode() + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                raise DocsMatrixError(f"cannot read object {oid}")
            data = proc.stdout.read(int(header[2]))
            proc.stdout.read(1)
            cache[oid] = sha256_hex(data)
    finally:
        proc.stdin.close()
        proc.stdout.close()
        proc.wait()


def listing_of(repo: Path, rev: str, cache: dict | None = None) -> dict:
    """The site listing of a revision. A non-regular entry (symlink, submodule) is listed with its mode."""
    cache = {} if cache is None else cache
    rows = ls_tree(repo, rev)
    blob_sha256(repo, [oid for mode, kind, oid, _ in rows if kind == "blob" and mode != "120000"], cache)
    out = {}
    for mode, kind, oid, path in rows:
        if kind == "blob" and mode == "100644":
            out[path] = cache[oid]
        else:
            out[path] = {"mode": mode, "sha256": cache.get(oid) or sha256_hex(oid.encode())}
    return out
