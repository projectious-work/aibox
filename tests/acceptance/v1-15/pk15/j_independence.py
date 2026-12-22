"""J-PK-02: aibox holds no processkit code; a content Feature changes nothing in inspect."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from . import schema as js
from .core import MissingInput, T, journey, run
from .mcp import MCPError, MCPSession, structured

IDENT = "processkit_mcp_python_warn"
INSPECT = ["inspect", "--context", "local", "--format", "json"]
SKIP_DIRS = {".git", "node_modules"}
NAME_ONLY = ("aibox-processkit",)

# processkit-integration@v2 PK-150 exception (4) and interfaces.json independence: the v0 migration reads and
# reports the v0 configuration. The named files may name processkit but hold nothing to install, pin or download;
# the tests of internal/migrate hold v0 inputs.
MIGRATION_FILES = frozenset((
    "internal/migrate/definition.go",
    "internal/migrate/plan.go",
    "internal/migrate/data/interfaces.json",
    "internal/migrate/data/v0-derived.json",
    "internal/migrate/data/v0-mapping.json",
))
MIGRATION_FORBIDDEN = {
    "url": r"""(?i)(?:[a-z][a-z0-9+.-]*://|git@)[^\s"'`]*processkit""",
    "reference": r"""(?i)\b[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::[0-9]+)?/[a-z0-9._/-]*processkit""",
    "archive": r"""(?i)processkit[a-z0-9._-]*\.(?:tar|tgz|zip)""",
    "version": r"""(?i)processkit[a-z0-9_.-]*["'`]?\s*(?:==|:=|=|:|@)\s*["'`]?v?[0-9]+\.[0-9]+""",
    "constant": r"""(?i)processkit[a-z0-9_]*(?:version|source|url|digest|ref)[a-z0-9_]*\s*(?:string\s*)?:?=\s*["`]""",
    "digest": r"""(?i)processkit[^\n]*\b[0-9a-f]{64}\b""",
    "import": r'''(?m)^\s*(?:import\s+)?(?:[a-z_.]+\s+)?"(?:net|net/[a-z/]+|os/exec)"''',
}


def migration_test(rel: str) -> bool:
    return rel.startswith("internal/migrate/testdata/") or (rel.startswith("internal/migrate/") and rel.count("/") == 2 and rel.endswith("_test.go"))


def migration_hits(repo: Path) -> list[str]:
    """Patterns of `independence.forbiddenInMigrationFiles` in the files that exception (4) names."""
    out = []
    for rel in sorted(MIGRATION_FILES):
        p = repo / rel
        if not p.is_file():
            continue
        text = p.read_text(errors="replace").replace(IDENT, "")
        out += [f"{rel}: {kind}" for kind, rx in MIGRATION_FORBIDDEN.items() if re.search(rx, text)]
    return out


def code_hits(repo: Path) -> list[str]:
    """Names of processkit in cmd/, internal/ and features/ outside the exceptions of PK-150."""
    hits = []
    for d in ("cmd", "internal", "features"):
        for p, rel in walk(repo / d, repo):
            if rel.endswith("/"):
                if not rel.startswith("internal/knowledge/"):
                    hits.append(f"{rel}: the directory name names processkit")
                continue
            if migration_test(rel) or rel in MIGRATION_FILES:
                continue
            hits += hits_in(p, rel, allow_internal_knowledge=True)
    return hits


def hits_in(path: Path, rel: str, *, allow_internal_knowledge: bool) -> list[str]:
    """Matches of `processkit` (any case) in a file name or in the contents, after removing the frozen identifier."""
    out = []
    if re.search(r"processkit", rel, re.I) and not (allow_internal_knowledge and rel.startswith("internal/knowledge/")):
        out.append(f"{rel}: the file name names processkit")
    if allow_internal_knowledge and rel.startswith("internal/knowledge/"):
        return out
    try:
        data = path.read_bytes()
    except OSError:
        return out
    if re.search(rb"processkit", data.replace(IDENT.encode(), b""), re.I):
        out.append(f"{rel}: the contents name processkit")
    return out


def walk(root: Path, base: Path):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            p = Path(dirpath) / f
            yield p, str(p.relative_to(base))
        for d in dirs:  # a directory name is a file name for this purpose
            p = Path(dirpath) / d
            if re.search(r"processkit", d, re.I):
                yield p, str(p.relative_to(base)) + "/"


def example_prose_ok(lines: list[str], i: int) -> bool:
    """R-PK-3 (SPEC DEFECT SD-2): a `//` comment line that describes the option `processkit_mcp_python_warn`
    (the line before the commented option) is the documentation of the frozen identifier, not a mention of processkit."""
    if not lines[i].lstrip().startswith("//"):
        return False
    for nxt in lines[i + 1:i + 3]:
        if IDENT in nxt:
            return True
    return False


def search_examples(repo: Path) -> tuple[list[str], list[str]]:
    hits, allowed = [], []
    base = repo / "examples"
    for p, rel in walk(base, repo):
        if rel.endswith("/"):
            hits.append(f"{rel}: the directory name names processkit")
            continue
        if re.search(r"processkit", rel, re.I):
            hits.append(f"{rel}: the file name names processkit")
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            if re.search(r"processkit", ln.replace(IDENT, ""), re.I):
                if example_prose_ok(lines, i):
                    allowed.append(f"{rel}:{i + 1}")
                else:
                    hits.append(f"{rel}:{i + 1}: names processkit")
    return hits, allowed


def member_set(doc: dict) -> list[str]:
    return sorted((doc.get("data") or {}).keys())


def removed_items(repo: Path) -> list[str]:
    """interfaces.json scope.removedByRedesign: files, schemas, directories and executables that must not exist."""
    found = []
    dirs = ["examples/processkit", "features/src/process/processkit", "cmd/aibox-processkit", "internal/processkit", "internal/aibox-processkit"]
    for d in dirs:
        if (repo / d).exists():
            found.append(f"{d} exists")
    for base in ("cmd", "internal", "features", "examples", "templates", "scripts"):
        root = repo / base
        if not root.exists():
            continue
        for p, rel in walk(root, repo):
            name = Path(rel.rstrip("/")).name
            if name in ("integration.json", "pin.json", "processkit.lock.json") or name.startswith("aibox-processkit"):
                found.append(f"{rel} exists")
    for p, rel in walk(repo / "docs/specs", repo):
        if rel.startswith("docs/specs/processkit-integration/") or rel.endswith("/"):
            continue
        name = Path(rel).name
        if name.endswith(".schema.json") and (re.search(r"processkit", name, re.I) or name in ("pin.schema.json", "integration.schema.json", "lock.schema.json")):
            found.append(f"{rel}: a schema of a removed item exists")
        elif name.endswith(".schema.json") and "processkit.installer" in p.read_text(errors="replace"):
            found.append(f"{rel}: a schema holds the installer protocol")
    return found


def inspect_schema_has_processkit(repo: Path) -> list[str]:
    out = []
    for p in (repo / "docs/specs").rglob("*.schema.json"):
        rel = str(p.relative_to(repo))
        if rel.startswith("docs/specs/processkit-integration/"):
            continue
        try:
            doc = json.loads(p.read_text())
        except ValueError:
            continue

        def walk_props(n, path="$"):
            if isinstance(n, dict):
                props = n.get("properties")
                if isinstance(props, dict) and "processkit" in props:
                    out.append(f"{rel}: {path}.properties.processkit")
                for k, v in n.items():
                    walk_props(v, f"{path}.{k}")
            elif isinstance(n, list):
                for i, v in enumerate(n):
                    walk_props(v, f"{path}[{i}]")
        walk_props(doc)
    return out


@journey("J-PK-02", ["PK-002", "PK-150", "PK-151", "PK-152", "PK-168"])
def j_pk_02(t: T) -> None:
    c = t.c
    repo = c.repo
    # ---- (a) cmd, internal, features
    for d in ("cmd", "internal", "features"):
        if not (repo / d).is_dir():
            t.missing(d, "the directory of the product code", reqs="PK-150")
    t.eq(code_hits(repo), [], "(a) only internal/knowledge/, the identifier processkit_mcp_python_warn and the v0 migration paths of PK-150 (4) name processkit in cmd/, internal/ and features/", reqs=["PK-150", "PK-151"])
    t.eq(migration_hits(repo), [], "(e) the v0 migration files hold no processkit URL, reference, archive, version or digest and import no network or subprocess package", reqs=["PK-150", "PK-151"])
    # ---- (b) tool-catalog, examples
    tc = repo / "docs/specs/tool-catalog/v1/interfaces.json"
    if not tc.is_file():
        t.missing("docs/specs/tool-catalog/v1/interfaces.json", reqs="PK-150")
    else:
        t.eq(hits_in(tc, "docs/specs/tool-catalog/v1/interfaces.json", allow_internal_knowledge=False), [], "(b) tool-catalog@v1 holds no processkit Feature", reqs="PK-150")
    if not (repo / "examples").is_dir():
        t.missing("examples", reqs="PK-150")
    else:
        ex_hits, allowed = search_examples(repo)
        t.eq(ex_hits, [], "(b) no directory of examples/ names processkit, except the documentation of the identifier", reqs="PK-150")
        if allowed:
            t.note(f"SPEC DEFECT SD-2: {len(allowed)} comment lines of the examples (the description of {IDENT}, derived from the customization schema) name ProcessKit in prose; read as the identifier's documentation (R-PK-3): {allowed[:4]}")
    # ---- (d) removed by redesign (the independent file checks first; they need no binary)
    items = c.interfaces["scope"]["removedByRedesign"]
    t.check(len(items) == 7, "scope.removedByRedesign lists seven items", reqs="PK-150", actual=len(items))
    t.eq(removed_items(repo), [], "(d) none of the removed items exists as a file, directory, executable or schema", reqs=["PK-150", "PK-152"])
    t.eq(inspect_schema_has_processkit(repo), [], "(d) no schema in force has a processkit member (data.processkit)", reqs="PK-152")
    # ---- (c) the real aibox
    if not t.tools.aibox:
        t.missing("--aibox", "the built aibox executable (J-PK-02 step c)", reqs=["PK-002", "PK-168"])
        return
    ins = {x["id"]: x for x in c.json("fixtures/inspect/cases.json")}
    state: dict[str, dict] = {}
    data_members: dict[str, list[str]] = {}
    work = t.tmp("fixtures")
    for label, rel in (("with-content-feature", "project"), ("harness-only", "project-harness-only")):
        with t.case(f"(c) {label}"):
            proj = work / rel
            shutil.copytree(c.path(f"fixtures/{rel}"), proj)
            home = t.tmp("home")
            res = t.aibox([*INSPECT, "--project", str(proj)], home=home, cwd=proj)
            try:
                doc = res.json()
            except ValueError:
                doc = None
            if not t.check(res.exit == 0 and isinstance(doc, dict) and isinstance(doc.get("data"), dict) and "harnessState" in doc["data"],
                           "aibox inspect succeeds with data.harnessState", reqs="PK-168", result=res):
                continue
            state[label] = doc["data"]["harnessState"]
            data_members[label] = member_set(doc)
            t.eq(state[label], ins[label]["harnessState"], "data.harnessState equals the golden of fixtures/inspect/cases.json", reqs=["PK-168", "PK-002"], result=res)
            t.check("processkit" not in json.dumps(doc).lower().replace(IDENT, ""), "the inspect result names no processkit", reqs=["PK-150", "PK-152"], result=res)
            t.eq(res.err.strip().lower().count("processkit"), 0, "stderr names no processkit", reqs="PK-150")
            # MCP
            mhome = t.tmp("mhome")
            session = MCPSession([t.tools.aibox, "mcp", "serve", "--context", "local"], t.env(mhome), str(proj))
            try:
                session.initialize()
                tools = session.request("tools/list", {})
                names = sorted(x["name"] for x in (tools.get("result") or {}).get("tools", []))
                t.check("inspect_workspace" in names, "mcp serve offers inspect_workspace", reqs="PK-168", actual=names)
                t.check(not any("processkit" in json.dumps(x).lower() for x in (tools.get("result") or {}).get("tools", [])), "no MCP tool names or describes processkit", reqs="PK-152")
                resp = session.call_tool("inspect_workspace", {"requestId": f"j-pk-02-{label}", "projectRoot": str(proj), "effectiveConfig": False})
                mdoc = structured(resp)
            except MCPError as exc:
                mdoc = None
                t.check(False, f"mcp serve answered: {exc}", reqs="PK-168")
            finally:
                mres = session.close()
            if t.check(isinstance(mdoc, dict) and isinstance(mdoc.get("data"), dict), "inspect_workspace over mcp serve returns an operation result", reqs="PK-168", result=mres):
                t.eq(mdoc["data"].get("harnessState"), state[label], "MCP data.harnessState equals the CLI data.harnessState", reqs="PK-168")
                t.eq(member_set(mdoc), data_members[label], "MCP and CLI results have the same member set of data", reqs="PK-168")
                t.eq({k: v for k, v in mdoc["data"].items() if k != "observedAt"}, {k: v for k, v in doc["data"].items() if k != "observedAt"}, "MCP and CLI data are equivalent (observedAt is the per-call timestamp)", reqs="PK-168")
    if len(state) == 2:
        t.eq(state["with-content-feature"], state["harness-only"], "the two data.harnessState are equal to each other", reqs=["PK-168", "PK-002"])
        t.eq(data_members["with-content-feature"], data_members["harness-only"], "the member sets of data are equal", reqs=["PK-168", "PK-152"])
        # no member added by this version: the set equals that of a project of an earlier phase
        base_dir = repo / "examples" / "harnesses"
        if base_dir.is_dir():
            base = run([t.tools.aibox, *INSPECT, "--project", str(base_dir)], env=t.env(t.tmp("bhome")), cwd=str(t.tmp("bcwd")))
            try:
                bm = member_set(base.json())
            except ValueError:
                bm = None
            if bm is not None:
                t.eq(data_members["harness-only"], bm, "no inspect member was added: the member set equals that of examples/harnesses (R-PK-4)", reqs="PK-152")
        else:
            t.missing("examples/harnesses", "the baseline of the inspect member set", reqs="PK-152")
    # frozen contracts that define the inspect members, operations and error codes are unchanged
    for rel in ("docs/specs/workspace-customization/v1", "docs/specs/operation-core/v1", "docs/specs/harness-state/v2"):
        fp = c.freeze_problems(rel)
        t.eq(fp["changed"] + fp["missing"], [], f"{rel} is unchanged (no operation, error code, inspect member or customizations.aibox member added)", reqs="PK-152")
    # ---- (d) commands and options of the real binaries
    home = t.tmp("helphome")
    for args in (["--help"], ["inspect", "--help"], ["mcp", "serve", "--help"]):
        res = t.aibox(args, home=home)
        t.check("processkit" not in (res.out + res.err).lower(), f"(d) `aibox {' '.join(args)}` names no processkit", reqs=["PK-150", "PK-152"], result=res)
    res = t.aibox(["processkit"], home=home)
    t.check(res.exit not in (0, None), "(d) `aibox processkit` is not a command", reqs="PK-150", result=res)
    if t.tools.aibox_harness:
        res = t.harness(["--help"], home=home)
        t.check("processkit" not in (res.out + res.err).lower(), "(d) `aibox-harness --help` names no processkit", reqs="PK-150", result=res)
        res = t.harness(["processkit"], home=home)
        t.check(res.exit not in (0, None), "(d) `aibox-harness processkit` is not a command", reqs="PK-150", result=res)
    else:
        t.missing("--aibox-harness", "the executable of harness-state@v2 (J-PK-02 step d)", reqs="PK-150")
