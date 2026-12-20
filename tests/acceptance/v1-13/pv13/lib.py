"""Shared plumbing of the V1-13 suite. The framework of the V1-11 suite (`tw11`: journey runner, `T`, process runner, JSON Schema
validator, sandbox of `aibox refresh`) is imported, not copied. This module adds the preview contract, the registry of this suite,
the seams of the `pvtest` build (ONE place: change here only), the sandbox `Box` of the executables of workspace/preview and the
helpers that every journey uses (fake tools, logs, canonical comparison with goldens)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUITE = Path(__file__).resolve().parent.parent
REPO = SUITE.parent.parent.parent
V111 = SUITE.parent / "v1-11"
if str(V111) not in sys.path:
    sys.path.insert(0, str(V111))

from tw11 import schema as jschema  # noqa: E402
from tw11.core import (ABSENT, InfrastructureError, Journey, MissingInput, Result, T, Tools, canon, jeq, run, run_journey,  # noqa: E402,F401
                       sha256_bytes, sha256_file, subst, write)
from . import fakeprog  # noqa: E402

SPEC_REL = "docs/specs/workspace-preview/v3"
SPEC_ID = "workspace-preview@v3"
TW_SPEC = "docs/specs/terminal-workspace/v3"   # READINGS PV-R1: the spec was frozen against terminal-workspace@v2; v3 keeps TW-290..292 unchanged
BUILD_TAG = "pvtest"

# ------------------------------------------------------------------------------------------------ seams (READINGS PV-R2)
# interfaces.json `executables.testSeams` names six seams and says what they do in a sentence, but not their value formats.
# The readings below are the ONLY place that gives them a meaning; the journeys use these constants and nothing else.
SEAM_PATH = "PV_TEST_PATH"              # DIR (or a colon list): the directory that the executables search for tools instead of PATH
SEAM_CLOCK = "PV_TEST_CLOCK"            # not used: the suite reads the real clock (READINGS PV-R6); the name is listed for the check of absence
SEAM_TTY = "PV_TEST_TTY"                # FILE written instead of /dev/tty (the terminal recorder of aibox-copy)
SEAM_CACHE = "PV_TEST_CACHE_ROOT"       # DIR used as the cache root instead of ${XDG_CACHE_HOME:-$HOME/.cache}/aibox/preview
SEAM_SECCOMP = "PV_TEST_SECCOMP"        # "ok" | "fail": forces the install of the socket filter to succeed or to fail
SEAM_CONNECT_LOG = "PV_TEST_CONNECT_LOG"  # FILE: every connect and socket call that the executable itself makes
ALL_SEAMS = [SEAM_PATH, SEAM_CLOCK, SEAM_TTY, SEAM_CACHE, SEAM_SECCOMP, SEAM_CONNECT_LOG]
SEAM_OPEN_LOG = "PV_TEST_OPEN_LOG"      # READINGS PV-R7: FILE: the `open` flags of aibox-pdf-server ("the seam that logs open flags", J-PV-18); name open in the spec
PLUGIN_ENV = "AIBOX_TEST_TW_PREVIEW_MARKER_ROOT"   # terminal-workspace seam (TW v3 delivery.feature.testSeams)

FEATURE_SRC = "features/src/workspace/preview"
FEATURE_REF = "ghcr.io/projectious-work/aibox-features/workspace/preview:1"
ALL_FAKES = ["glow", "bat", "chafa", "resvg", "rsvg-convert", "gs", "pdftoppm", "mutool", "pdftotext", "ffmpeg", "ffprobe", "7z", "csvlook",
             "in2csv", "sqlite3", "timg", "latexmk", "lualatex", "pdflatex", "xelatex", "tectonic", "tmux", "less", "vim"]
CANARY_ENV = "PV_CANARY_VAR"


class _PrefixValidator(jschema.Validator):
    """The shared validator of tw11 lacks `prefixItems` (JSON Schema 2020-12), which preview-recipe.schema.json uses for the fixed
    command and health-check vectors: positions are checked here, the rest by the shared code."""

    def _validate(self, inst, schema, base, path, out):
        if isinstance(schema, dict) and "prefixItems" in schema:
            if isinstance(inst, list):
                for i, sub in enumerate(schema["prefixItems"]):
                    if i < len(inst):
                        self._validate(inst[i], sub, base, f"{path}[{i}]", out)
            schema = {k: v for k, v in schema.items() if k != "prefixItems"}
        super()._validate(inst, schema, base, path, out)


class PreviewContract:
    """Read access to docs/specs/workspace-preview/v3 (and, by name, to the files of terminal-workspace@v3)."""

    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.spec = self.repo / SPEC_REL
        self._c: dict[str, Any] = {}

    def path(self, rel: str) -> Path:
        p = self.spec / rel
        if not p.exists():
            raise MissingInput(f"{SPEC_REL}/{rel}")
        return p

    def text(self, rel: str) -> str:
        return self.path(rel).read_text(encoding="utf-8")

    def json(self, rel: str) -> Any:
        if rel not in self._c:
            try:
                self._c[rel] = json.loads(self.text(rel))
            except ValueError as exc:
                raise MissingInput(f"{SPEC_REL}/{rel}", f"not valid JSON: {exc}") from exc
        return self._c[rel]

    @property
    def interfaces(self) -> dict:
        return self.json("interfaces.json")

    def fixture(self, rel: str) -> Any:
        return self.json("fixtures/" + rel)

    def schema(self, name: str) -> dict:
        return self.json(f"schemas/{name}.schema.json")

    def validate(self, name: str, instance: Any, limit: int = 6) -> list[str]:
        return _PrefixValidator(self.schema(name), self.repo).errors(instance)[:limit]

    def tw(self, rel: str) -> Any:
        p = self.repo / TW_SPEC / rel
        if not p.exists():
            raise MissingInput(f"{TW_SPEC}/{rel}")
        return json.loads(p.read_text(encoding="utf-8"))

    def freeze_problems(self) -> dict[str, list[str]]:
        missing, changed = [], []
        if not (self.spec / "FREEZE.sha256").exists() and 'status = "draft"' in self.text("SPEC.toml"):
            # a draft is not frozen (the integration owner freezes it after its basis); nothing is compared, and the summary says so
            return {"missing": [], "changed": [], "draft": [f"{SPEC_REL} has status draft and no FREEZE.sha256"]}
        for line in self.text("FREEZE.sha256").splitlines():
            if line.strip():
                digest, name = line.split(None, 1)
                name = name.strip().lstrip("*")
                p = self.spec / name
                if not p.is_file():
                    missing.append(f"{SPEC_REL}/{name}")
                elif sha256_file(p) != digest:
                    changed.append(f"{SPEC_REL}/{name}")
        return {"missing": missing, "changed": changed}


REGISTRY: dict[str, Journey] = {}


def journey(jid: str, kind: str, covers: list[str]):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError(f"duplicate journey {jid}")
        def with_hardening(t, _func=func, _jid=jid):
            """The journey, then the permanent tests of verification round 1 that belong to it (pv13/hardening.py)."""
            _func(t)
            from . import hardening
            for hook in hardening.HOOKS.get(_jid, ()):
                hook(t)
        with_hardening.__name__ = func.__name__
        REGISTRY[jid] = Journey(jid, kind, list(covers), with_hardening)
        return func
    return wrap


@dataclass
class PvTools(Tools):
    """Tools of the V1-13 run: the executables under test (built with `-tags pvtest`) and the optional gate tools."""
    aibox_preview: str | None = None
    aibox_tex: str | None = None
    aibox_copy: str | None = None
    aibox_pdf_server: str | None = None
    vim: str | None = None
    lua: str | None = None
    strace: str | None = None
    pv: PreviewContract | None = None

    def __post_init__(self):
        super().__post_init__()
        if self.pv is None:
            self.pv = PreviewContract(self.repo)


def pv(t: T) -> PreviewContract:
    return t.tools.pv


def exe_of(t: T, key: str) -> str:
    p = getattr(t.tools, key, None)
    if not p:
        raise MissingInput("--" + key.replace("_", "-"), f"the {key.replace('_', '-')} executable under test (built with -tags {BUILD_TAG})")
    return p


# ------------------------------------------------------------------------------------------------ the sandbox of one case

class Box:
    """A scratch world for one case: home, workspace, cache, a directory of fake tools and the exact environment of a run."""

    def __init__(self, t: T, *, fakes: list[str] | tuple[str, ...] = (), label: str = "box", seccomp: str | None = "ok", canary: bool = True):
        self.t = t
        self.root = t.tmp(label)
        self.home = self.root / "home"
        self.ws = self.root / "ws"
        self.fake = self.root / "fakes"
        self.alias = self.root / "alias"
        self.cache_home = self.home / ".cache"
        self.cache = self.cache_home / "aibox" / "preview"
        for d in (self.home, self.ws, self.fake, self.alias, self.cache_home, self.home / ".config", self.home / ".local" / "state"):
            d.mkdir(parents=True, exist_ok=True)
        self.extra: dict[str, str | None] = {}
        self.seccomp = seccomp
        self.canary = t.tools.canaries[0] if (canary and t.tools.canaries) else None
        self.behavior: dict[str, dict] = {}
        self.install(list(fakes))

    # -- fakes -------------------------------------------------------------------------------------------------
    def install(self, names: list[str] | tuple[str, ...]) -> None:
        for n in names:
            p = self.fake / n
            if p.exists():
                continue
            p.write_text(f"#!{sys.executable or '/usr/bin/python3'}\n" + fakeprog.SOURCE)
            os.chmod(p, 0o755)

    def remove(self, name: str) -> None:
        (self.fake / name).unlink(missing_ok=True)

    def set(self, name: str, **kw) -> None:
        self.behavior.setdefault(name, {}).update(kw)
        (self.fake / ".behavior.json").write_text(json.dumps(self.behavior))

    def records(self, name: str | None = None, fn: str = ".log.jsonl") -> list[dict]:
        p = self.fake / fn
        if not p.exists():
            return []
        out = [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()]
        return [r for r in out if name is None or r["name"] == name]

    def violations(self) -> list[dict]:
        return self.records(fn=".violations.jsonl")

    # -- processes ---------------------------------------------------------------------------------------------
    def env(self, extra: dict[str, str | None] | None = None) -> dict[str, str]:
        e = {"PATH": str(self.fake), SEAM_PATH: str(self.fake), "HOME": str(self.home), "XDG_CACHE_HOME": str(self.cache_home),
             "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_STATE_HOME": str(self.home / ".local" / "state"),
             "LANG": "C.UTF-8", "TERM": "xterm-256color", "COLUMNS": "100", "LINES": "30"}
        if self.seccomp:
            e[SEAM_SECCOMP] = self.seccomp
        if self.canary:
            e[CANARY_ENV] = self.canary
        for k, v in {**self.extra, **(extra or {})}.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return e

    def run(self, key: str, args: list[str], *, extra: dict[str, str | None] | None = None, cwd=None, stdin: bytes | None = None,
            timeout: float = 60, argv0: str | None = None) -> Result:
        exe = exe_of(self.t, key)
        if argv0:
            link = self.alias / argv0
            if not link.exists():
                link.symlink_to(exe)
            exe = str(link)
        return run([exe, *args], env=self.env(extra), cwd=cwd or self.ws, stdin=stdin, timeout=timeout)

    def preview(self, args: list[str], **kw) -> Result:
        return self.run("aibox_preview", args, **kw)

    def tex(self, args: list[str], **kw) -> Result:
        return self.run("aibox_tex", args, **kw)

    def copy(self, args: list[str], **kw) -> Result:
        return self.run("aibox_copy", args, **kw)

    # -- files -------------------------------------------------------------------------------------------------
    def file(self, rel: str, data: bytes | str = b"", *, size: int | None = None, mtime_ns: int | None = 1_700_000_000_000_000_000, mode: int = 0o644) -> Path:
        p = self.ws / rel
        write(p, data, mode)
        if size is not None and size > len(data if isinstance(data, bytes) else data.encode()):
            os.truncate(p, size)        # sparse: the bytes after the head are zero, the file costs no disk
        if mtime_ns is not None:
            os.utime(p, ns=(mtime_ns, mtime_ns))
        return p

    def digest(self, *roots: Path) -> str:
        parts = {}
        for r in roots:
            parts[str(r)] = {k: list(v) for k, v in tree_files(r).items()}
        return sha256_bytes(canon(parts).encode())


def png_head(width: int = 10, height: int = 10) -> bytes:
    """A PNG signature and IHDR chunk that states the pixel size (the header the prechecks read, PV-041)."""
    import struct
    import zlib
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))


def cache_key(path: str, size: int, mtime_ns: int, fmt: str, mode: str, page: int, cols: int, rows: int) -> str:
    """The key formula of sandbox.cache.keyFormula, written out here from the specification text."""
    doc = {"path": path, "size": size, "mtimeNs": mtime_ns, "format": fmt, "mode": mode, "page": page, "cols": cols, "rows": rows, "matrix": "1"}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:32]


def pids_alive(pids: list[int]) -> list[int]:
    out = []
    for p in pids:
        try:
            os.kill(p, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            out.append(p)
            continue
        # a zombie is gone for this purpose
        try:
            st = open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()[0]
        except OSError:
            continue
        if st != "Z":
            out.append(p)
    return out


def kill_all(pids: list[int]) -> None:
    for p in pids:
        try:
            os.kill(p, 9)
        except OSError:
            pass


def wait_until(pred, limit: float, step: float = 0.1) -> bool:
    """Every external wait of the suite has a time limit (J-PV rule): poll `pred` until it is true or `limit` seconds passed."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return bool(pred())


def hexb(s: str) -> bytes:
    return bytes.fromhex(s)


def canary_leaks(t: T, texts: list[str], where: str, reqs) -> bool:
    c = t.tools.canaries
    bad = [x for x in texts if any(k in x for k in c)]
    return t.check(not bad, f"no canary string in {where}", reqs=reqs, actual=[b[:120] for b in bad[:2]])


def fix_paths(value: Any, root: str) -> Any:
    """The goldens use the virtual workspace `/w`; the run uses a real directory."""
    return _fix(value, root)


def _fix(v: Any, root: str) -> Any:
    if isinstance(v, str):
        return re.sub(r"(?<![\w.])/w(?=/|$)", root, v)
    if isinstance(v, list):
        return [_fix(x, root) for x in v]
    if isinstance(v, dict):
        return {k: _fix(x, root) for k, x in v.items()}
    return v


class Listener:
    """A loopback listener that records every connection (the hostile files name http://127.0.0.1:<port>/)."""

    def __init__(self):
        import socket
        import threading
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.hits = 0
        self._stop = False
        self._th = threading.Thread(target=self._loop, daemon=True)
        self._th.start()

    def _loop(self):
        import socket
        while not self._stop:
            try:
                c, _ = self.sock.accept()
                self.hits += 1
                c.close()
            except socket.timeout:
                continue
            except OSError:
                return

    def close(self):
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass


def free_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


ESC = b"\x1b"


def tex_project(box: Box, cfg: dict, *, sources: bool = True, extra_def: dict | None = None, project: Path | None = None) -> Path:
    """A project directory with `.devcontainer/devcontainer.json` (JSON with comments) that holds `customizations.aibox.latex = cfg`
    and one source file per document that has a `source`."""
    root = project or box.ws
    d = {"name": "pv-fixture", "image": "debian:13", "customizations": {"aibox": {"schemaVersion": "1", "latex": cfg}}}
    d.update(extra_def or {})
    write(root / ".devcontainer" / "devcontainer.json", "// workspace-preview@v3 test project: standard JSON with Comments\n" + json.dumps(d, indent=2) + "\n")
    if sources:
        for doc in cfg.get("documents", []) if isinstance(cfg, dict) else []:
            if isinstance(doc, dict) and isinstance(doc.get("source"), str) and ".." not in doc["source"] and not doc["source"].startswith("/"):
                write(root / doc["source"], "\\documentclass{article}\n\\begin{document}\n% " + (box.canary or "PV") + "\n" + doc.get("name", "x") + "\n\\end{document}\n")
    return root


def tree_files(root, content: bool = False) -> dict:
    """tw11's tree_files, except that a FIFO, a socket or a device is recorded by its type and mode and never opened (hashing a FIFO blocks)."""
    import stat as _st
    out: dict = {}
    for dirpath, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files + dirs):
            p = Path(dirpath) / name
            try:
                st = p.lstat()
            except OSError:
                continue
            rel = str(p.relative_to(root))
            if _st.S_ISLNK(st.st_mode):
                out[rel] = ("l", 0, 0, os.readlink(p))
            elif _st.S_ISDIR(st.st_mode):
                out[rel] = ("d", _st.S_IMODE(st.st_mode), 0, "")
            elif _st.S_ISREG(st.st_mode):
                out[rel] = ("f", _st.S_IMODE(st.st_mode), st.st_size, sha256_file(p) if content else "")
            else:
                out[rel] = ("s", _st.S_IMODE(st.st_mode), 0, str(_st.S_IFMT(st.st_mode)))
    return out


def tree_changes(before: dict, after: dict) -> list[str]:
    """The paths whose entry differs between two tree_files snapshots (added, removed or changed)."""
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
