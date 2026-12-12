"""The fixture Feature pkfix, the offline merge driver and the stub-helper driver.

The merge driver is the frozen reference model of harness-state@v2
(`scripts/spec/harness_state_reference.py`, used with the owner `pkfix`), as the
specification names it. A second driver runs the real `aibox-harness merge`
over the same steps. The call driver runs `pkfix-merge.sh` against a stub
`aibox-harness` that writes its arguments to a file.
"""

from __future__ import annotations

import contextlib
import copy
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

from .core import Contract, MissingInput, T, run, sha256_bytes, strip_jsonc, tree_digests, write

PK_REL = "fixtures/project/.devcontainer/pkfix"
CLAUDE_CODEX = ["claude", "codex"]
CLAUDE_OPENCODE = ["claude", "opencode"]
MCP_FILE = {"claude": ".mcp.json", "codex": ".codex/config.toml"}
HOOK_FILE = {"claude": ".claude/settings.json", "codex": ".codex/hooks.json"}
STUB = "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$STUB_OUT\"\necho x >> \"$STUB_OUT.count\"\nexit \"${STUB_EXIT:-0}\"\n"
FEATURE_PREFIX = "ghcr.io/projectious-work/aibox-features"
TOKEN_VALUE = "PKFIX-TOKEN-VALUE-0f3a9c"  # the value of PKFIX_TOKEN in the environment of a real merge (must never be written)


# --------------------------------------------------------------------------- the reference model

def reference(c: Contract):
    """The frozen reference model of harness-state@v2, imported from the repository."""
    d = c.repo / "scripts" / "spec"
    if not (d / "harness_state_reference.py").is_file():
        raise MissingInput("scripts/spec/harness_state_reference.py", "the frozen reference model of harness-state@v2")
    key = str(d)
    if key not in sys.path:
        sys.path.insert(0, key)
    sys.modules.pop("harness_state_reference", None)
    return importlib.import_module("harness_state_reference")


def pk_path(c: Contract, name: str = "") -> Path:
    return c.path(f"{PK_REL}/{name}".rstrip("/"))


def source_doc(c: Contract, name: str = "managed-entries.json") -> dict:
    return c.json(f"{PK_REL}/{name}")


def project_files(c: Contract, H) -> dict[str, str]:
    """The user's starting files: personal entries, a personal permissions member, an aibox-owned entry named
    pkfix-gamma, a personal pkfix-alpha, a personal hook and the content files of the product."""
    alpha = {"command": "/usr/bin/personal-alpha"}
    gamma = {"command": "/usr/bin/aibox-gamma"}
    gamma_marked = dict(gamma, _aibox_managed=H.marker("aibox", "pkfix-gamma", gamma))
    return {
        ".mcp.json": H.dumps({"mcpServers": {"mine": {"command": "/usr/bin/mine"}, "pkfix-alpha": alpha, "pkfix-gamma": gamma_marked}}),
        ".claude/settings.json": H.dumps({"permissions": {"allow": ["Bash(ls)"]},
                                          "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "/usr/bin/personal-hook"}]}]}}),
        ".codex/config.toml": "# my codex settings\nmodel = \"personal\"\n\n[mcp_servers.mine]\ncommand = \"/usr/bin/mine\"\n",
        ".cursor/mcp.json": H.dumps({"mcpServers": {"mine": {"command": "/usr/bin/mine"}}}),
        "AGENTS.md": c.text("fixtures/project/AGENTS.md"),
        "context/NOTES.md": c.text("fixtures/project/context/NOTES.md"),
    }


def edit_beta(files: dict[str, str], H) -> dict[str, str]:
    """The user edits pkfix-beta in .mcp.json."""
    files = dict(files)
    doc = json.loads(files[".mcp.json"])
    doc["mcpServers"]["pkfix-beta"]["args"] = ["--stdio", "--edited-by-user"]
    files[".mcp.json"] = H.dumps(doc)
    return files


def model_merge(H, files: dict[str, str], source: dict, harnesses: list[str], kind: str = "all", dry_run: bool = False):
    """One merge by the reference model: (new files, per-file rows) in the shape of the goldens."""
    files = dict(files)
    rows = []
    for harness in harnesses:
        for k, table, fn in (("mcp", MCP_FILE, H.merge_mcp), ("hooks", HOOK_FILE, H.merge_hooks)):
            if kind not in ("all", k):
                continue
            if harness not in table:
                rows.append({"harness": harness, "kind": k, "path": "none", "action": "unsupported", "reason": "no_native_target", "entries": []})
                continue
            path = table[harness]
            before = files.get(path)
            try:
                text, res = fn(harness, before, source)
            except H.Refuse as e:
                rows.append({"harness": harness, "kind": k, "path": path, "action": "refused", "reason": e.reason, "entries": []})
                continue
            changed = text != before and any(a in ("added", "updated", "removed") for _, a, _ in res)
            action = ("created" if before is None else "updated") if changed else "unchanged"
            if changed and not dry_run:
                files[path] = text
            rows.append({"harness": harness, "kind": k, "path": path, "action": action, "reason": None,
                         "entries": [{"name": n, "action": a, "reason": r} for n, a, r in res]})
    return files, rows


def digests(files: dict[str, str]) -> dict[str, str]:
    return {p: sha256_bytes(t.encode()) for p, t in sorted(files.items())}


SCENARIOS = [
    ("register-and-rerun", ["register", "register"], CLAUDE_CODEX),
    ("edited-entry-kept", ["register", "edit-beta", "register"], CLAUDE_CODEX),
    ("detach-keeps-personal", ["register", "detach"], CLAUDE_CODEX),
    ("detach-keeps-edited", ["register", "edit-beta", "detach"], CLAUDE_CODEX),
    ("unselected-harness-untouched", ["register", "detach"], CLAUDE_OPENCODE),
    ("status-writes-nothing", ["status"], CLAUDE_CODEX),
]


def run_scenario_model(c: Contract, H, steps: list[str], harnesses: list[str]):
    """Run the steps with the reference model. Returns (start files, [(op, files after, rows or None)])."""
    full, empty = source_doc(c), source_doc(c, "empty-entries.json")
    files = project_files(c, H)
    start = dict(files)
    out = []
    for st in steps:
        if st == "edit-beta":
            files = edit_beta(files, H)
            out.append(("edit", dict(files), None))
            continue
        source = full if st in ("register", "status") else empty
        files, rows = model_merge(H, files, source, harnesses, "all", dry_run=(st == "status"))
        out.append((st, dict(files), rows))
    return start, out


# --------------------------------------------------------------------------- the real aibox-harness as a second driver

def definition_for(harnesses: list[str]) -> dict:
    """A devcontainer.json that includes `harnesses` (one aibox Feature each)."""
    return {"build": {"dockerfile": "Dockerfile", "context": "."}, "containerUser": "aibox", "remoteUser": "aibox",
            "mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"],
            "features": {f"{FEATURE_PREFIX}/ai/{h}:1": {} for h in harnesses}}


def put_definition(project: Path, doc: dict) -> None:
    write(project / ".devcontainer" / "devcontainer.json", json.dumps(doc, indent=2) + "\n")


def write_project(project: Path, files: dict[str, str], harnesses: list[str]) -> None:
    put_definition(project, definition_for(harnesses))
    for rel, text in files.items():
        write(project / rel, text)


def read_project(project: Path) -> dict[str, str]:
    """Every file of the project except the definition, as text."""
    out = {}
    for rel, data in tree_files_text(project).items():
        if rel.startswith(".devcontainer/"):
            continue
        out[rel] = data
    return out


def tree_files_text(root: Path) -> dict[str, str]:
    out = {}
    for dirpath, _dirs, names in os.walk(root):
        for n in names:
            p = Path(dirpath) / n
            if p.is_file() and not p.is_symlink():
                out[str(p.relative_to(root))] = p.read_bytes().decode("utf-8", errors="replace")
    return out


def real_merge(t: T, project: Path, home: Path, source: Path, dry_run: bool = False):
    args = ["merge", "--source", str(source), "--project", str(project), "--kind", "all", "--format", "json"]
    if dry_run:
        args.append("--dry-run")
    return t.harness(args, home=home, cwd=project, extra_env={"PKFIX_TOKEN": TOKEN_VALUE})


def semantic(path: str, text: str):
    """A file compared by meaning: parsed JSON or TOML (the fence comments of a TOML file are compared as a sorted list)."""
    if path.endswith(".json"):
        try:
            return json.loads(text)
        except ValueError:
            return ("unparsable", text)
    if path.endswith(".toml"):
        try:
            fences = sorted(ln.strip() for ln in text.splitlines() if ln.startswith("# aibox-managed:"))
            return (tomllib.loads(text), fences)
        except tomllib.TOMLDecodeError:
            return ("unparsable", text)
    return text


# --------------------------------------------------------------------------- calls (stub aibox-harness)

def run_script(c: Contract, mode: str, args=(), helper=True, stub_exit=0, runs=1, cwd_sub: str | None = None,
               tmp_root: Path | None = None, count: bool = False) -> dict:
    """Run pkfix-merge.sh with a stub aibox-harness. Returns {exit, argv, stderr, ...} with <project> and <pkfix-home> placeholders."""
    tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="pkfix-call-", dir=tmp_root)))
    try:
        home, proj, bindir = tmp / "home", tmp / "project", tmp / "bin"
        for d in (home, proj, bindir):
            d.mkdir()
        for n in ("managed-entries.json", "empty-entries.json", "pkfix-merge.sh"):
            shutil.copy2(pk_path(c, n), home / n)
        if helper:
            (bindir / "aibox-harness").write_text(STUB)
            (bindir / "aibox-harness").chmod(0o755)
        env = {"PATH": f"{bindir}:/usr/bin:/bin", "PKFIX_HOME": str(home), "STUB_OUT": str(tmp / "argv"), "STUB_EXIT": str(stub_exit)}
        cwd = proj / cwd_sub if cwd_sub else proj
        if cwd_sub:
            cwd.mkdir(parents=True)
        results = []
        for _ in range(runs):
            for stale in (tmp / "argv", tmp / "argv.count"):
                if stale.exists():
                    stale.unlink()
            res = run(["/bin/sh", str(home / "pkfix-merge.sh"), mode, *args], env=env, cwd=cwd, timeout=30)
            argv = None
            if (tmp / "argv").exists():
                argv = [a.replace(str(proj), "<project>").replace(str(home), "<pkfix-home>") for a in (tmp / "argv").read_text().splitlines()]
            n = len((tmp / "argv.count").read_text().split()) if (tmp / "argv.count").exists() else 0
            results.append({"exit": res.exit, "argv": argv, "calls": n, "stderr": res.err.replace(str(home), "<pkfix-home>").strip(), "stdout": res.out})
        out = {k: v for k, v in results[0].items() if k != "stdout"}
        out["stdout"] = results[0]["stdout"]
        out["runs"] = runs
        out["sameResultEveryRun"] = all(r == results[0] for r in results)
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def contract_problems(doc: dict, *, reserved=("aibox", "migration", "processkit")) -> list[str]:
    """CF-1 and CF-3 beyond the frozen schema: not a reserved owner, every entry has a non-empty harnesses list without cursor."""
    out = []
    if doc.get("owner") in reserved:
        out.append("owner is reserved")
    for kind in ("mcpServers", "hooks"):
        for e in doc.get(kind, []):
            h = e.get("harnesses")
            if not h:
                out.append(f"{kind} {e.get('name')}: no harnesses member")
            elif "cursor" in h:
                out.append(f"{kind} {e.get('name')}: names cursor")
    return out


def load_jsonc(path: Path):
    return json.loads(strip_jsonc(path.read_text()))
