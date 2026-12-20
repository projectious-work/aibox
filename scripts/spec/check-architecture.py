#!/usr/bin/env python3
"""Check the repository against the architecture contract architecture@v1.

Usage: check-architecture.py [--root DIR] [--self-test] [--quiet]

Reads docs/specs/architecture/v1/interfaces.json and checks, on the sources
of the repository (Go import statements, directory listings, go.mod and the
interface catalogues of the latest version of every specification), the
rules C01 to C17 that the catalogue lists under `checks`. Each rule cites
the requirement (AR-nnn) it verifies.

It needs Python 3.11 and no Go toolchain: imports are read from the source
files of the Linux release build (a file whose //go:build constraint needs a
test tag such as aibox_testseams is left out) and test files (*_test.go) are
left out. The
existing fitness functions of internal/architecture (rules A1 to A5 of
operator-interface@v4, which need `go list`) stay in force; this script
checks the same rules without Go and adds the rules of the product chapters.

--self-test runs the negative controls of fixtures/negative-controls.json:
each one plants a violation in a temporary copy of the sources and must make
the named rules fail; the unchanged copy must pass.

Exit status: 0 no failure, 1 a rule failed (or a negative control was not
caught), 2 usage or an unreadable input.
"""
import argparse
import json
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MODULE = "github.com/projectious-work/aibox"
SDK = "github.com/modelcontextprotocol/go-sdk"
SPEC_REL = "docs/specs/architecture/v1"
SPECS_REL = "docs/specs"
MAX_REQUIREMENTS = 60
MAINTAINER_PAGES = ["context", "building-blocks", "concepts", "decisions", "risks"]

IMPORT_BLOCK = re.compile(r"^import\s*\((.*?)^\)", re.S | re.M)
IMPORT_LINE = re.compile(r'^\s*(?:[\w.]+\s+)?"([^"]+)"', re.M)
IMPORT_ONE = re.compile(r'^import\s+(?:[\w.]+\s+)?"([^"]+)"', re.M)
PACKAGE_MAIN = re.compile(r"^package\s+main\b", re.M)
SHELL_C = re.compile(r'"(?:sh|bash|zsh|/bin/sh|/bin/bash)"\s*,\s*"-c"')
RUNTIME_SOCKET = re.compile(r"(?:docker|podman)\.sock")
EXE_NAME = re.compile(r"^aibox-[a-z]+(?:-[a-z]+)*$")
EXE_PATH = re.compile(r"^/usr/local/bin/(aibox-[a-z]+(?:-[a-z]+)*)$")


class Findings:
    def __init__(self):
        self.failed = {}  # rule id -> [message]
        self.seen = set()

    def run(self, rule):
        self.seen.add(rule)

    def fail(self, rule, message):
        self.seen.add(rule)
        self.failed.setdefault(rule, []).append(message)


def read(path):
    return Path(path).read_text(encoding="utf-8")


BUILD_LINE = re.compile(r"^//go:build\s+(.+)$", re.M)
RELEASE_TAGS = {"linux", "unix", "amd64"}  # the Linux release build; no test tag is set


def in_release_build(text):
    """True where the file's //go:build constraint holds for the Linux release
    build (os tags linux and unix, no test tag such as aibox_testseams)."""
    head = text.split("\npackage ", 1)[0]
    m = BUILD_LINE.search(head)
    if not m:
        return True
    expr = re.sub(r"[A-Za-z_][A-Za-z0-9_.]*", lambda t: str(t.group(0) in RELEASE_TAGS), m.group(1))
    expr = expr.replace("&&", " and ").replace("||", " or ").replace("!", " not ")
    return bool(eval(expr, {"__builtins__": {}}, {"True": True, "False": False}))  # noqa: S307  (tags only)


def go_imports(text):
    found = []
    for block in IMPORT_BLOCK.findall(text):
        found += IMPORT_LINE.findall(block)
    found += IMPORT_ONE.findall(text)
    return found


def scan_packages(root):
    """{relative dir: {imports, files}} for every directory below cmd/ and
    internal/ that holds a Go file. Test files add the directory but no
    import."""
    packages = {}
    for top in ("cmd", "internal"):
        base = root / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.go")):
            rel = path.parent.relative_to(root).as_posix()
            entry = packages.setdefault(rel, {"imports": set(), "files": {}})
            if path.name.endswith("_test.go"):
                continue
            text = read(path)
            if not in_release_build(text):
                continue
            entry["files"][path.relative_to(root).as_posix()] = text
            entry["imports"].update(go_imports(text))
    return packages


def internal_edges(packages):
    prefix = MODULE + "/"
    return {p: sorted(i[len(prefix):] for i in e["imports"] if i.startswith(prefix))
            for p, e in packages.items()}


def closure(edges, start):
    seen, todo = set(), [start]
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        todo += edges.get(p, [])
    return seen


def latest_versions(root):
    """{slug: (n, dir)} of the latest frozen version of each specification
    (SPL-041); a slug with no frozen version gives its highest draft."""
    out = {}
    base = root / SPECS_REL
    for sdir in sorted(base.iterdir()) if base.is_dir() else []:
        frozen, drafts = [], []
        for p in sdir.iterdir():
            if not (p.is_dir() and re.fullmatch(r"v[1-9][0-9]*", p.name)):
                continue
            status = "frozen"
            if (p / "SPEC.toml").is_file():
                status = tomllib.loads(read(p / "SPEC.toml")).get("status", "frozen")
            (frozen if status == "frozen" else drafts).append(int(p.name[1:]))
        pick = frozen or drafts
        if pick:
            out[sdir.name] = (max(pick), sdir / f"v{max(pick)}")
    return out


def load_json(path):
    return json.loads(read(path))


def declared_executables(catalog, keys):
    """Executable names that the blocks `keys` of a catalogue declare."""
    names = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if EXE_NAME.match(k):
                    names.add(k)
                if k == "name" and isinstance(v, str) and EXE_NAME.match(v):
                    names.add(v)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            if EXE_NAME.match(o):
                names.add(o)
            m = EXE_PATH.match(o)
            if m:
                names.add(m.group(1))

    for k in keys:
        if k in catalog:
            walk(catalog[k])
    return names


# ---------------------------------------------------------------- the rules


def check_packages(cat, packages, edges, f):
    """C01 to C04, C07."""
    f.run("C01")
    by_path = {p["path"]: p for p in cat["packages"]}
    if len(by_path) != len(cat["packages"]):
        f.fail("C01", "a package path is listed twice in `packages`")
    for path in sorted(packages):
        if path not in by_path:
            f.fail("C01", f"{path}: has Go files and is not in `packages`")
    for path, p in sorted(by_path.items()):
        if path not in packages:
            f.fail("C01", f"{path}: is in the catalogue and has no Go files")
        if p["role"] not in cat["roleMayImport"]:
            f.fail("C01", f"{path}: role {p['role']!r} is not a role of the specification (a new role needs a new architecture version)")
    f.run("C02")
    for path, p in sorted(by_path.items()):
        narrow = p.get("mayImport")
        for target in edges.get(path, []) if narrow is not None else []:
            if target not in narrow:
                f.fail("C02", f"{path} imports {target}, which its mayImport does not list")
        for target in narrow or []:
            if target not in by_path:
                f.fail("C02", f"{path}: mayImport names {target}, which is not a package of the catalogue")
    f.run("C03")
    roles = {path: p["role"] for path, p in by_path.items()}
    for path, targets in sorted(edges.items()):
        if path not in roles:
            continue
        allowed = cat["roleMayImport"].get(roles[path], [])
        for target in targets:
            if target in roles and roles[target] not in allowed:
                f.fail("C03", f"{path} ({roles[path]}) imports {target} ({roles[target]}); role {roles[path]} may import only {allowed}")
    f.run("C04")
    state, stack = {}, []

    def visit(node):
        state[node] = 1
        stack.append(node)
        for nxt in edges.get(node, []):
            if state.get(nxt) == 1:
                cycle = stack[stack.index(nxt):] + [nxt]
                f.fail("C04", "import cycle " + " -> ".join(cycle))
            elif nxt not in state and nxt in edges:
                visit(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(edges):
        if node not in state:
            visit(node)
    f.run("C07")
    for path, e in sorted(packages.items()):
        mains = [name for name, text in e["files"].items() if PACKAGE_MAIN.search(text)]
        if mains and roles.get(path) not in ("entry-root", "entry-helper", "tool"):
            f.fail("C07", f"{path}: declares package main ({mains[0]}) and its role is {roles.get(path)!r}")
    return by_path, roles


def check_adapters(cat, packages, edges, roles, f):
    """C05, C06."""
    f.run("C05")
    for path, e in sorted(packages.items()):
        sdk = sorted(i for i in e["imports"] if i == SDK or i.startswith(SDK + "/"))
        if sdk and roles.get(path) not in ("adapter-mcp", "test-support"):
            f.fail("C05", f"{path} ({roles.get(path)}) imports the MCP SDK ({sdk[0]})")
    f.run("C06")
    mcp = "internal/mcpserver"
    for target in edges.get(mcp, []):
        if target.startswith("cmd/") or target == "internal/output":
            f.fail("C06", f"{mcp} imports {target}")
    for path, targets in sorted(edges.items()):
        for target in targets:
            if target.startswith("cmd/"):
                f.fail("C06", f"{path} imports {target}")
            if target == mcp and path != "cmd/aibox":
                f.fail("C06", f"{path} imports {mcp}; only cmd/aibox starts the MCP adapter")


def check_helpers(cat, root, packages, edges, roles, f):
    """C08, C09."""
    f.run("C08")
    f.run("C09")
    forbidden = set(cat["containerHelperForbiddenClosure"])
    net = set(cat["networkPackages"])
    declared = {e["source"]: e for e in cat["executables"]}
    by_path = {p["path"]: p for p in cat["packages"]}
    for owner in [*cat["packages"], *cat["executables"]]:
        for n in owner.get("network", []):
            why = bad_requirement(root, n["allowedBy"])
            if why:
                f.fail("C09", f"{owner.get('path') or owner['name']}: network {n['package']}: {why}")
    for path, p in sorted(by_path.items()):
        used = sorted(i for i in packages.get(path, {"imports": set()})["imports"] if i in net)
        for i in used:
            if i not in {n["package"] for n in p.get("network", [])}:
                f.fail("C09", f"{path} imports {i}, which the catalogue does not declare for it")
    for path, e in sorted(declared.items()):
        if path not in packages:
            continue
        reach = closure(edges, path)
        if roles.get(path) == "entry-helper":
            hit = sorted(reach & forbidden)
            if hit:
                f.fail("C08", f"{path}: its import closure contains {hit}")
            for p in sorted(reach):
                sdk = [i for i in packages.get(p, {"imports": set()})["imports"] if i == SDK or i.startswith(SDK + "/")]
                if sdk:
                    f.fail("C08", f"{path}: {p} in its closure imports the MCP SDK")
        used = set()
        for p in reach:
            used |= {i for i in packages.get(p, {"imports": set()})["imports"] if i in net}
        extra = sorted(used - {n["package"] for n in e.get("network", [])})
        if extra:
            f.fail("C09", f"{e['name']} ({path}): network packages {extra} are in its closure; the catalogue declares {[n['package'] for n in e.get('network', [])]}")


def check_host_effects(cat, root, packages, edges, f):
    """C10."""
    f.run("C10")
    allowed_importers = {"cmd/aibox", "internal/mcpserver"}
    for path, targets in sorted(edges.items()):
        if "internal/lifecycle" in targets and path not in allowed_importers:
            f.fail("C10", f"{path} imports internal/lifecycle; only {sorted(allowed_importers)} may")
    lifecycle = packages.get("internal/lifecycle")
    net = set(cat["networkPackages"])
    if lifecycle:
        for bad in sorted(({"os/exec"} | net) & lifecycle["imports"]):
            f.fail("C10", f"internal/lifecycle imports {bad}; it starts children through internal/process only")
    mentions = {}
    for kind, entries in cat["hostEffects"].items():
        mentions[kind] = [e["file"] for e in entries]
        for e in entries:
            why = bad_requirement(root, e["allowedBy"])
            if why:
                f.fail("C10", f"hostEffects {kind} {e['file']}: {why}")
    for path, e in sorted(packages.items()):
        for name, text in e["files"].items():
            if SHELL_C.search(text) and name not in mentions["shellDashC"]:
                f.fail("C10", f"{name}: starts a shell with -c; allowed only where the catalogue lists it: {mentions['shellDashC']}")
            if RUNTIME_SOCKET.search(text) and name not in mentions["runtimeSocket"]:
                f.fail("C10", f"{name}: names a container runtime socket; allowed only where the catalogue lists it: {mentions['runtimeSocket']}")
    for adapter in ("cmd/aibox", "internal/mcpserver"):
        for name, text in packages.get(adapter, {"files": {}})["files"].items():
            if "os.Executable" in text and "exec.Command" in text:
                f.fail("C10", f"{name}: an adapter may run another aibox binary (os.Executable with exec.Command)")


def check_executables(cat, packages, roles, specs, f):
    """C11."""
    f.run("C11")
    cmd_dirs = {p for p in packages if p.startswith("cmd/")}
    declared = {e["source"]: e for e in cat["executables"]}
    for p in sorted(cmd_dirs - set(declared)):
        f.fail("C11", f"{p}: a cmd directory that is not in the catalogue `executables`")
    for p, e in sorted(declared.items()):
        if p not in cmd_dirs:
            f.fail("C11", f"{e['name']}: is in the catalogue and {p} does not exist")
    claims = {}
    for slug, (n, vdir) in specs.items():
        cfile = vdir / "interfaces.json"
        if slug == "architecture" or not cfile.is_file():
            continue
        for name in declared_executables(load_json(cfile), cat["executableOwnerKeys"]):
            claims.setdefault(name, set()).add(slug)
    for e in cat["executables"]:
        if e["name"] == "aibox":
            owner = specs.get(e["owner"])
            if not owner or "cli" not in load_json(owner[1] / "interfaces.json"):
                f.fail("C11", f"aibox: owner {e['owner']} has no `cli` member")
            continue
        owners = claims.get(e["name"], set())
        if owners != {e["owner"]}:
            f.fail("C11", f"{e['name']}: declared by {sorted(owners) or 'no specification'}; the catalogue names exactly {e['owner']}")


def declared_features(catalog):
    """Feature ids that a specification declares: values of `feature` and
    `id`, `ownedFeature.id`, and the keys of `ownedFeatures`."""
    out = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "ownedFeatures" and isinstance(v, dict):
                    out.update(v)
                if k in ("feature", "id") and isinstance(v, str):
                    out.add(v)
                if k == "ownedFeature" and isinstance(v, dict) and isinstance(v.get("id"), str):
                    out.add(v["id"])
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(catalog)
    return out


def check_features(cat, root, specs, f):
    """C12."""
    f.run("C12")
    feat = cat["features"]
    base = root / feat["root"]
    on_disk = {p.parent.relative_to(base).as_posix() for p in base.rglob("devcontainer-feature.json")} if base.is_dir() else set()
    catalog_file = root / feat["catalogFile"]
    if not catalog_file.is_file():
        f.fail("C12", f"{feat['catalogFile']}: missing")
        return
    owned = {x["id"] for x in load_json(catalog_file)["features"] if x.get("owner") == "aibox"}
    declared = {}
    for slug, (n, vdir) in specs.items():
        if slug in ("architecture", feat["catalogOwner"]) or not (vdir / "interfaces.json").is_file():
            continue
        for i in declared_features(load_json(vdir / "interfaces.json")):
            declared.setdefault(i, set()).add(slug)
    for i in sorted(on_disk):
        # an aibox-owned catalog entry belongs to tool-catalog; other specifications only use it
        owners = {feat["catalogOwner"]} if i in owned else set(declared.get(i, set()))
        if len(owners) != 1:
            f.fail("C12", f"Feature directory {i}: {len(owners)} owners {sorted(owners)}; it needs exactly one")
    for i in sorted(owned - on_disk):
        f.fail("C12", f"Feature {i} is an aibox-owned catalog entry and has no directory below {feat['root']}")
    if feat["catalogOwner"] not in specs:
        f.fail("C12", f"owner {feat['catalogOwner']} is not a specification")
    tmpl = cat["templates"]
    tbase = root / tmpl["root"]
    tdirs = {p.parent.name for p in tbase.rglob("devcontainer-template.json")} if tbase.is_dir() else set()
    owner = specs.get(tmpl["owner"])
    text = read(owner[1] / "interfaces.json") if owner else ""
    for t in sorted(tdirs):
        if f'"{t}"' not in text:
            f.fail("C12", f"Template directory {t}: its owner {tmpl['owner']} does not name it")
    if not owner:
        f.fail("C12", f"Template owner {tmpl['owner']} is not a specification")


def check_machine_interfaces(cat, specs, f):
    """C13."""
    f.run("C13")
    ids, pointers = set(), {}
    for mi in cat["machineInterfaces"]:
        if mi["id"] in ids:
            f.fail("C13", f"{mi['id']}: id used twice")
        ids.add(mi["id"])
        owner = mi["owner"]
        if mi["evidence"]["spec"] != owner:
            f.fail("C13", f"{mi['id']}: evidence names {mi['evidence']['spec']}, the owner is {owner}")
        if owner not in specs or owner == "architecture":
            f.fail("C13", f"{mi['id']}: owner {owner} is not a feature specification")
            continue
        n, vdir = specs[owner]
        cfile = vdir / "interfaces.json"
        if not cfile.is_file() or mi["evidence"]["key"] not in load_json(cfile):
            f.fail("C13", f"{mi['id']}: {owner}@v{n} has no member `{mi['evidence']['key']}` in interfaces.json")
        pointer = (owner, mi["evidence"]["key"])
        if pointer in pointers:
            f.fail("C13", f"{mi['id']} and {pointers[pointer]} claim the same member {pointer[1]} of {owner}")
        pointers[pointer] = mi["id"]
    owners = {mi["owner"] for mi in cat["machineInterfaces"]}
    for e in cat["executables"]:
        if e["owner"] not in owners:
            f.fail("C13", f"executable {e['name']}: its owner {e['owner']} has no machine interface")


def go_mod_requires(text):
    direct = set()
    in_block = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("require ("):
            in_block = True
            continue
        if in_block and s == ")":
            in_block = False
            continue
        entry = s[len("require "):] if s.startswith("require ") and "(" not in s else (s if in_block else "")
        if entry and "// indirect" not in entry:
            direct.add(entry.split()[0])
    return direct


def check_dependencies(cat, root, packages, f):
    """C14."""
    f.run("C14")
    listed = {d["module"]: d for d in cat["dependencies"]}
    direct = go_mod_requires(read(root / "go.mod"))
    for m in sorted(direct - set(listed)):
        f.fail("C14", f"go.mod requires {m}, which `dependencies` does not list")
    for m in sorted(set(listed) - direct):
        f.fail("C14", f"`dependencies` lists {m}, which go.mod does not require")
    for m, d in sorted(listed.items()):
        users = {p for p, e in packages.items() if any(i == m or i.startswith(m + "/") for i in e["imports"])}
        for p in sorted(users - set(d["usedBy"])):
            f.fail("C14", f"{p} imports {m}, which `dependencies.usedBy` does not list")
        for p in sorted(set(d["usedBy"]) - users):
            f.fail("C14", f"`dependencies` says {p} uses {m}; it does not")


def check_state(cat, root, specs, f):
    """C15."""
    f.run("C15")
    seen = set()
    for s in cat["state"]:
        if s["id"] in seen:
            f.fail("C15", f"{s['id']}: id used twice")
        seen.add(s["id"])
        if s["owner"] not in specs:
            f.fail("C15", f"{s['id']}: owner {s['owner']} is not a specification")
        for key in ("location", "writer", "class", "retention", "context"):
            if not s.get(key):
                f.fail("C15", f"{s['id']}: {key} is empty")
    for page in MAINTAINER_PAGES:
        if not (root / "docs-site/content/docs/architecture" / f"{page}.md").is_file():
            f.fail("C15", f"docs-site/content/docs/architecture/{page}.md is missing (AR-052)")


def check_decisions(cat, packages, f):
    """C17."""
    f.run("C17")
    for name, text in packages.get("cmd/aibox", {"files": {}})["files"].items():
        if '"flag"' in go_imports(text):
            f.fail("C17", f"{name} imports the standard flag package (ADR-0002)")
    for name, text in packages.get("internal/output", {"files": {}})["files"].items():
        for i in go_imports(text):
            if "yaml" in i.lower():
                f.fail("C17", f"{name} imports {i}; the YAML encoder is hand-written (ADR-0003)")


def check_spec_files(cat, root, f):
    """C16: the specification agrees with itself."""
    f.run("C16")
    sdir = root / SPEC_REL
    req = read(sdir / "requirements.md")
    journeys = read(sdir / "journeys.md")
    rows = {}
    for line in req.splitlines():
        m = re.match(r"^\|\s*(AR-\d{3})\s*\|(.*)\|\s*$", line)
        if not m:
            continue
        cells = [c.strip() for c in ("|" + m.group(2)).split("|")[1:]]
        if m.group(1) in rows:
            f.fail("C16", f"{m.group(1)}: ID used twice")
        if len(cells) != 3 or not all(cells):
            f.fail("C16", f"{m.group(1)}: needs requirement, source and verified-by cells")
            continue
        rows[m.group(1)] = cells
    if not rows:
        f.fail("C16", "requirements.md has no requirement rows")
    if len(rows) > MAX_REQUIREMENTS:
        f.fail("C16", f"{len(rows)} requirements; at most {MAX_REQUIREMENTS}")
    for heading in ("## Concept", "## Security and data"):
        if not re.search(rf"^{re.escape(heading)}\s*$", req, re.M):
            f.fail("C16", f"requirements.md has no section {heading}")
    covers = {}
    for m in re.finditer(r"^### (J-AR-\d{2}):.*?(?=^### |\Z)", journeys, re.S | re.M):
        line = re.search(r"^- \*\*Covers:\*\*(.*)$", m.group(0), re.M)
        covers[m.group(1)] = set(re.findall(r"AR-\d{3}", line.group(1))) if line else set()
        if not line:
            f.fail("C16", f"{m.group(1)}: no `Covers` line")
    for jid, ids in sorted(covers.items()):
        for i in sorted(ids - set(rows)):
            f.fail("C16", f"{jid} covers {i}, which does not exist")
    for i, cells in sorted(rows.items()):
        cited = set(re.findall(r"J-AR-\d{2}", cells[2]))
        listed = {j for j, ids in covers.items() if i in ids}
        if not cited:
            f.fail("C16", f"{i}: no journey in its verified-by cell")
        if cited != listed:
            f.fail("C16", f"{i}: verified-by says {sorted(cited)}, the journeys cover it in {sorted(listed)}")
    cited_ids = set(re.findall(r"AR-\d{3}", json.dumps(cat["qualityGoals"]) + json.dumps(cat["checks"])))
    for i in sorted(cited_ids - set(rows)):
        f.fail("C16", f"interfaces.json cites {i}, which requirements.md does not define")
    known = {p["path"] for p in cat["packages"]} | {e["source"] for e in cat["executables"]}
    overview = read(sdir / "overview.md")
    for block in re.findall(r"```mermaid\n(.*?)```", overview, re.S):
        for token in re.findall(r"\b((?:cmd|internal)/[A-Za-z0-9_./-]+)", block):
            if token.rstrip("/.") not in known:
                f.fail("C16", f"overview.md diagram names {token}, which is not in the catalogue")
    rule_ids = {r["id"] for r in cat["checks"]}
    for tb in cat["trustBoundaries"]:
        for c in tb["checks"]:
            if c not in rule_ids:
                f.fail("C16", f"{tb['id']}: names rule {c}, which does not exist")


def bad_requirement(root, ref):
    """None where `ref` ({spec: slug@vN, id}) names a requirement of that
    version, else the reason."""
    slug, _, n = ref["spec"].partition("@v")
    path = root / SPECS_REL / slug / f"v{n}" / "requirements.md"
    if not path.is_file():
        return f"allowedBy names {ref['spec']}, which has no requirements.md"
    if not re.search(rf"^\|\s*{re.escape(ref['id'])}\s*\|", read(path), re.M):
        return f"allowedBy names {ref['id']}, which {ref['spec']} does not define"
    return None


def run_all(root):
    f = Findings()
    cat = load_json(root / SPEC_REL / "interfaces.json")
    live = load_json(root / cat["liveCatalogue"]["file"])
    cat.update({k: live[k] for k in ("packages", "executables", "hostEffects", "dependencies", "state")})
    packages = scan_packages(root)
    edges = internal_edges(packages)
    specs = latest_versions(root)
    by_path, roles = check_packages(cat, packages, edges, f)
    check_adapters(cat, packages, edges, roles, f)
    check_helpers(cat, root, packages, edges, roles, f)
    check_host_effects(cat, root, packages, edges, f)
    check_executables(cat, packages, roles, specs, f)
    check_features(cat, root, specs, f)
    check_machine_interfaces(cat, specs, f)
    check_dependencies(cat, root, packages, f)
    check_state(cat, root, specs, f)
    check_spec_files(cat, root, f)
    check_decisions(cat, packages, f)
    return cat, f, len(packages)


def report(cat, f, quiet):
    rules = {r["id"]: r for r in cat["checks"]}
    for rid in sorted(rules):
        bad = f.failed.get(rid, [])
        if rid not in f.seen:
            print(f"SKIP {rid} {rules[rid]['requirement']}: not run")
        elif bad:
            print(f"FAIL {rid} {rules[rid]['requirement']}: {rules[rid]['text']}")
            for m in bad:
                print(f"       {m}")
        elif not quiet:
            print(f"ok   {rid} {rules[rid]['requirement']}")
    missing = sorted(set(f.failed) - set(rules))
    for rid in missing:
        print(f"FAIL {rid}: not in `checks` of the catalogue")
    return not f.failed


# ----------------------------------------------------------- negative controls


def copy_subset(root, dest):
    keep = (("docs/architecture", {".json"}), ("cmd", {".go"}), ("internal", {".go"}), ("features/src", {".json"}), ("templates/src", {".json"}),
            ("docs/specs", {".json", ".md", ".toml"}), ("docs-site/content/docs/architecture", {".md"}))
    for top, suffixes in keep:
        base = root / top
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in suffixes:
                continue
            rel = path.relative_to(root)
            if top == "docs/specs" and path.suffix == ".md" and path.name != "requirements.md" and rel.parts[2] != "architecture":
                continue
            if top == "docs/specs" and path.suffix == ".toml" and path.name != "SPEC.toml":
                continue
            if top == "docs/specs" and path.suffix == ".json" and path.name != "interfaces.json" and path.name != "v1-05-features.json":
                continue
            if top in ("features/src", "templates/src") and not path.name.startswith("devcontainer-"):
                continue
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    shutil.copyfile(root / "go.mod", dest / "go.mod")


# The frozen negative controls of architecture@v1 (N18, N19) address a catalogue package by its position on the day of the
# freeze. The catalogue is live and positions move, so these positions are resolved by the path they stood for.
FROZEN_PACKAGE_POSITIONS = {11: "internal/contract", 44: "internal/terminal/status"}


def resolve_pointer(doc, op):
    pointer = list(op["pointer"])
    if op["path"] == "docs/architecture/catalog.json" and pointer[0] == "packages" and pointer[1] in FROZEN_PACKAGE_POSITIONS:
        want = FROZEN_PACKAGE_POSITIONS[pointer[1]]
        paths = [p["path"] for p in doc["packages"]]
        if want not in paths:
            raise SystemExit(f"negative control: the catalogue has no package {want!r}")
        pointer[1] = paths.index(want)
    return pointer


def apply_ops(dest, ops):
    for op in ops:
        path = dest / op["path"]
        kind = op["op"]
        if kind == "write":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(op["text"], encoding="utf-8")
        elif kind == "append":
            path.write_text(read(path) + op["text"], encoding="utf-8")
        elif kind == "delete":
            path.unlink()
        elif kind == "replace":
            text = read(path)
            if op["old"] not in text:
                raise SystemExit(f"negative control: {op['old']!r} is not in {op['path']}")
            path.write_text(text.replace(op["old"], op["new"], 1), encoding="utf-8")
        elif kind == "json-set":
            doc = json.loads(read(path))
            node = doc
            pointer = resolve_pointer(doc, op)
            for k in pointer[:-1]:
                node = node[k]
            node[pointer[-1]] = op["value"]
            path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        else:
            raise SystemExit(f"negative control: unknown op {kind!r}")


def self_test(root):
    controls = load_json(root / SPEC_REL / "fixtures/negative-controls.json")["controls"]
    ok = True
    with tempfile.TemporaryDirectory(prefix="check-architecture-") as tmp:
        base = Path(tmp) / "base"
        base.mkdir()
        copy_subset(root, base)
        cat, f, _ = run_all(base)
        if f.failed:
            ok = False
            print("FAIL control N00 (unchanged copy): the copy of the sources fails")
            report(cat, f, True)
        else:
            print("ok   control N00: the unchanged copy passes all rules")
        for c in controls:
            work = Path(tmp) / c["id"]
            shutil.copytree(base, work)
            apply_ops(work, c["ops"])
            _, f, _ = run_all(work)
            missing = [r for r in c["expect"] if r not in f.failed]
            if missing:
                ok = False
                print(f"FAIL control {c['id']}: {c['what']}: rules {missing} did not fail (failed: {sorted(f.failed)})")
            else:
                first = f.failed[c["expect"][0]][0]
                print(f"ok   control {c['id']}: {c['what']}: caught by {', '.join(c['expect'])}; e.g. {first}")
    print("negative controls: " + ("all caught" if ok else "NOT ALL CAUGHT"))
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=REPO, help="repository root (default: this repository)")
    ap.add_argument("--self-test", action="store_true", help="run the negative controls")
    ap.add_argument("--quiet", action="store_true", help="print only failures")
    args = ap.parse_args()
    root = args.root.resolve()
    try:
        if args.self_test:
            return 0 if self_test(root) else 1
        cat, f, n = run_all(root)
    except (OSError, ValueError, KeyError) as e:
        print(f"check-architecture: cannot read the inputs: {e!r}", file=sys.stderr)
        return 2
    ok = report(cat, f, args.quiet)
    print(f"architecture@v1: {n} Go packages, {len(cat['executables'])} executables, "
          f"{len(cat['machineInterfaces'])} machine interfaces, {len(cat['checks'])} rules: "
          + ("no failure" if ok else f"{sum(len(v) for v in f.failed.values())} failure(s) in {len(f.failed)} rule(s)"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
