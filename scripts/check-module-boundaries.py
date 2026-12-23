#!/usr/bin/env python3
"""Check that the code of cli/src keeps to the module tree in modules.toml.

Run from anywhere: `python3 -I scripts/check-module-boundaries.py`.

Fails when a module uses something that the map does not list in its `uses`,
uses a module that the map does not declare, lists a use that the code no
longer has, uses one of its ancestors, reaches into another module's submodules, or when
siblings depend on each other in a cycle. Code under `#[cfg(test)]` is not
checked. Modules listed outside the module trees (single files without
submodules that declare no `uses`) are only checked as targets, so a cycle
that runs through one of them is not seen. Privacy between modules is for the
compiler; this script covers what visibility cannot express.

A dependency is a path (`use` declaration or inline `crate::`, `super::`,
`self::` path) or a call of a method that another module adds to a type in an
`impl` block. Standard library only.
"""

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "cli" / "src"
# Method names that are too common to attribute to one module.
COMMON = {"new", "default", "from", "from_str", "load", "fmt", "next"}


def mask(src):
    """Blank comments and the contents of string and char literals."""
    pattern = re.compile(
        r"//[^\n]*"
        r"|/\*.*?\*/"
        r"|\bb?r(#*)\".*?\"\1"
        r"|\"(?:\\.|[^\"\\])*\""
        r"|'(?:\\u\{[0-9a-fA-F]+\}|\\x..|\\.|[^\\'])'",
        re.S,
    )
    return pattern.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), src)


def block_end(text, start):
    """Index just after the item that begins at `start` (`;` or a `{}` block)."""
    depth = 0
    for i in range(start, len(text)):
        char = text[i]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0 and char == "}":
                return i + 1
        elif char == ";" and depth == 0:
            return i + 1
    return len(text)


def strip_tests(text):
    """Remove every item marked `#[cfg(test)]`."""
    while match := re.search(r"#\[cfg\(test\)\]", text):
        end = block_end(text, match.end())
        text = text[: match.start()] + text[end:]
    return text


def test_only_files():
    """Files that are declared as `#[cfg(test)] mod name;`."""
    found = set()
    for path in SRC.rglob("*.rs"):
        for name in re.findall(r"#\[cfg\(test\)\]\s*mod (\w+);", mask(path.read_text())):
            base = path.parent if path.stem in ("mod", "main") else path.with_suffix("")
            found.add(base / f"{name}.rs")
    return found


def file_segments(path):
    """Module path of a source file, for example ('config', 'ai', 'harness')."""
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] in ("mod", "main"):
        parts.pop()
    return tuple(parts)


def expand_use(tree, prefix=()):
    """Flatten a use tree into path tuples."""
    tree = tree.strip()
    if "{" not in tree:
        parts = [p.strip() for p in tree.split(" as ")[0].split("::") if p.strip()]
        yield prefix + tuple(parts)
        return
    head, _, rest = tree.partition("{")
    prefix = prefix + tuple(p.strip() for p in head.split("::") if p.strip())
    rest = rest[: rest.rindex("}")]
    depth, last = 0, 0
    for i, char in enumerate(rest + ","):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == "," and depth == 0:
            if rest[last:i].strip():
                yield from expand_use(rest[last:i], prefix)
            last = i + 1


def paths_in(text, here):
    """Absolute module paths that the code refers to."""
    text = re.sub(r"\bpub\s*\(\s*in\s+[\w:]+\s*\)", "pub", text)  # visibility, not use
    uses = re.findall(r"\buse\s+([^;]+);", text)
    inline = re.sub(r"\buse\s+[^;]+;", " ", text)
    raw = [p for tree in uses for p in expand_use(tree)]
    raw += [
        tuple(m.split("::"))
        for m in re.findall(r"(?<![\w:])((?:crate|super|self)(?:::\w+)+)", inline)
    ]
    for path in raw:
        if not path or path[0] not in ("crate", "super", "self"):
            continue
        if path[0] == "crate":
            yield path[1:]
            continue
        base = here
        while path and path[0] in ("super", "self"):
            if path[0] == "super":
                base = base[:-1]
            path = path[1:]
        yield base + path


def extension_methods(files, owner):
    """Methods that one module adds to a type of another: name -> modules."""
    methods = {}
    for path, text in files.items():
        for match in re.finditer(r"^impl (\w+) \{", text, re.M):
            if re.search(rf"\b(struct|enum) {match.group(1)}\b", text):
                continue  # own type: whoever calls has imported it
            body = text[match.start() : block_end(text, match.start())]
            for name in re.findall(r"^    (?:pub(?:\([^)]*\))? )?fn (\w+)", body, re.M):
                methods.setdefault(name, set()).add(owner[path])
    return {n: m for n, m in methods.items() if n not in COMMON and len(m) == 1}


def public_face(source, target):
    """The module whose API `source` goes through to call a method of `target`."""
    mine, theirs = (source or "").split("/"), target.split("/")
    common = 0
    while common < min(len(mine), len(theirs)) and mine[common] == theirs[common]:
        common += 1
    return "/".join(theirs[: common + 1])


def load():
    """Read the map and the sources."""
    data = tomllib.loads((ROOT / "modules.toml").read_text())
    modules = {m["id"]: m for m in data["module"]}
    skipped = test_only_files()
    files = {
        p: strip_tests(mask(p.read_text()))
        for p in sorted(SRC.rglob("*.rs"))
        if p not in skipped
    }
    return modules, files


def analyse(modules, files):
    """Return (dependencies per module, problems found while reading them)."""
    problems = []
    segments = {}
    for ident, module in modules.items():
        path = ROOT / module["path"]
        if not path.exists():
            problems.append(f"{ident}: path {module['path']} does not exist")
            continue
        segments[file_segments(path) if path.is_file() else file_segments(path / "mod.rs")] = ident
        for api in module["api"]:
            if not (ROOT / api).is_file():
                problems.append(f"{ident}: api file {api} does not exist")

    def module_of(path):
        for end in range(len(path), 0, -1):
            if path[:end] in segments:
                return segments[path[:end]]
        return None

    trees = {i.split("/")[0] for i in modules if "/" in i}
    owner = {}
    for path in files:
        here = file_segments(path)
        owner[path] = module_of(here)
        if here and here[0] in trees and here not in segments:
            problems.append(f"{path.relative_to(ROOT)}: not declared in modules.toml")

    top = {p.stem for p in SRC.iterdir()} - {"main"}
    methods = extension_methods(files, owner)
    deps = {ident: {} for ident in modules}
    for path, text in files.items():
        source = owner[path]
        here = file_segments(path)
        where = path.relative_to(ROOT)
        targets = []
        for ref in paths_in(text, here):
            target = module_of(ref)
            if target:
                targets.append((target, "::".join(ref)))
            elif ref and ref[0] in top and here and here[0] in trees:
                problems.append(f"{where}: uses {ref[0]}, which modules.toml does not declare")
        for name, (target,) in ((n, tuple(m)) for n, m in methods.items()):
            if re.search(rf"(\.|AiboxConfig::|Self::){name}\b", text) and not re.search(
                rf"\bfn {name}\b", text
            ):
                face = public_face(source, target)
                if face != source and not (source or "").startswith(face + "/"):
                    targets.append((face, f"{name}()"))
        for target, what in targets:
            if target == source or (source and target.startswith(source + "/")):
                continue  # own items and own submodules
            parent = target.rpartition("/")[0]
            visible = not parent or source == parent or (source or "").startswith(parent + "/")
            if not visible:
                problems.append(f"{where}: reaches into the submodule {target} ({what})")
            if source:
                deps[source].setdefault(target, f"{where}: {what}")
    return deps, problems


def cycles(modules, deps):
    """Cycles between siblings, over the dependencies of their subtrees."""
    graph = {}
    for source, targets in deps.items():
        for target in targets:
            a, b = source.split("/"), target.split("/")
            common = 0
            while common < min(len(a), len(b)) and a[common] == b[common]:
                common += 1
            if common < min(len(a), len(b)):
                graph.setdefault("/".join(a[: common + 1]), set()).add("/".join(b[: common + 1]))
    state, found = {}, []

    def visit(node, stack):
        state[node] = "open"
        for nxt in sorted(graph.get(node, ())):
            if state.get(nxt) == "open":
                found.append(stack[stack.index(nxt) :] + [nxt] if nxt in stack else [node, nxt])
            elif nxt not in state:
                visit(nxt, stack + [nxt])
        state[node] = "done"

    for node in sorted(graph):
        if node not in state:
            visit(node, [node])
    return found


def main():
    modules, files = load()
    deps, problems = analyse(modules, files)
    trees = {i.split("/")[0] for i in modules if "/" in i}
    checked = {i: d for i, d in deps.items() if i.split("/")[0] in trees}
    for source, targets in sorted(checked.items()):
        allowed = set(modules[source].get("uses", []))
        for target, what in sorted(targets.items()):
            if source.startswith(target + "/"):
                problems.append(f"{source} uses its ancestor {target} ({what})")
            elif target not in allowed:
                problems.append(f"{source} uses {target}, which modules.toml does not list ({what})")
        for target in sorted(allowed - set(targets)):
            problems.append(f"{source}: modules.toml lists {target} in uses, but the code does not use it")
    for cycle in cycles(modules, checked):
        problems.append("cycle between siblings: " + " -> ".join(cycle))
    for problem in problems:
        print(f"module boundary: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"module boundaries hold: {len(checked)} modules in {len(trees)} trees")
    return 0


if __name__ == "__main__":
    sys.exit(main())
