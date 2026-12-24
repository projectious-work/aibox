"""Reading a devcontainer.json (JSONC) the way inspection.scope describes it, and
small static helpers (mount strings, .gitignore entries, never-tracked globs)."""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from . import jsonc

LOCAL_REF = re.compile(r"\$\{(?:localEnv|env):([A-Za-z_][A-Za-z0-9_]*)[^}]*\}")


def load(path: Path) -> dict:
    return jsonc.loads(path.read_text())


def esc(key: str) -> str:
    """RFC 6901 escape of one reference token."""
    return key.replace("~", "~0").replace("/", "~1")


def scope_members(cfg: dict) -> list[tuple[str, object]]:
    """(pointer, value) of each member of inspection.scope, in document order."""
    out: list[tuple[str, object]] = []

    def arr(name: str, value) -> None:
        if isinstance(value, list):
            out.extend((f"/{name}/{i}", v) for i, v in enumerate(value))

    def obj(name: str, value) -> None:
        if isinstance(value, dict):
            out.extend((f"/{name}/{esc(k)}", v) for k, v in value.items())

    for key, value in cfg.items():
        if key in ("mounts", "runArgs", "capAdd", "securityOpt"):
            arr(key, value)
        elif key in ("workspaceMount", "privileged", "initializeCommand", "dockerComposeFile"):
            out.append((f"/{key}", value))
        elif key in ("containerEnv", "remoteEnv"):
            obj(key, value)
        elif key == "build" and isinstance(value, dict):
            for sub, v in value.items():
                if sub == "args":
                    obj("build/args", v)
                elif sub == "options":
                    arr("build/options", v)
                elif sub == "cacheFrom":        # credential-transfer@v3: one value or a list
                    arr("build/cacheFrom", v) if isinstance(v, list) else out.append(("/build/cacheFrom", v))
        elif key == "features" and isinstance(value, dict):
            for fid, opts in value.items():
                out.append((f"/features/{esc(fid)}", opts))
                if isinstance(opts, dict):
                    out.extend((f"/features/{esc(fid)}/{esc(k)}", v) for k, v in opts.items())
    return out


def parse_mount(m) -> dict | None:
    """A mount string or object as key -> value; None if it is neither."""
    if isinstance(m, dict):
        return {k: v for k, v in m.items()}
    if not isinstance(m, str):
        return None
    out: dict[str, object] = {}
    depth = 0
    part = ""
    parts = []
    for c in m:           # ${...} spans are opaque
        if c == "$":
            part += c
        elif c == "{" and part.endswith("$"):
            depth += 1
            part += c
        elif c == "}" and depth:
            depth -= 1
            part += c
        elif c == "," and not depth:
            parts.append(part)
            part = ""
        else:
            part += c
    parts.append(part)
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            out[k.strip()] = v
        elif p.strip():
            out[p.strip()] = True
    return out


def mount_source(m: dict) -> str | None:
    for k in ("source", "src"):
        if k in m:
            return str(m[k])
    return None


def mount_target(m: dict) -> str | None:
    for k in ("target", "destination", "dst"):
        if k in m:
            return str(m[k])
    return None


def mount_readonly(m: dict) -> bool:
    for k in ("readonly", "ro", "readOnly"):
        if k in m:
            v = m[k]
            return v is True or str(v).lower() in ("true", "1")
    return False


def gitignore_entries(*paths: Path) -> set[str]:
    out: set[str] = set()
    for p in paths:
        if p.is_file():
            for line in p.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    out.add(line)
    return out


def matches_never_tracked(rel_path: str, patterns: list[str]) -> list[str]:
    """Patterns that match a path relative to the example root. A pattern with a
    slash is matched against the whole relative path, any other against each segment."""
    hits = []
    segments = rel_path.split("/")
    for pat in patterns:
        if "/" in pat:
            if fnmatch.fnmatchcase(rel_path, pat):
                hits.append(pat)
        elif any(fnmatch.fnmatchcase(s, pat) for s in segments):
            hits.append(pat)
    return hits


def marker_region(text: str, mode: str) -> list[str] | None:
    """The lines between `// BEGIN recipe:<mode>` and `// END recipe:<mode>`, markers
    excluded; None unless there is exactly one well-ordered pair."""
    lines = text.split("\n")
    begin = [i for i, ln in enumerate(lines) if ln.strip() == f"// BEGIN recipe:{mode}"]
    end = [i for i, ln in enumerate(lines) if ln.strip() == f"// END recipe:{mode}"]
    if len(begin) != 1 or len(end) != 1 or begin[0] >= end[0]:
        return None
    return lines[begin[0] + 1:end[0]]


def references(value) -> list[str]:
    """Names of host variables a JSON value refers to with ${localEnv:} or ${env:}."""
    return LOCAL_REF.findall(json.dumps(value))
