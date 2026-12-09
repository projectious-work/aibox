"""The declared input files of a definition, computed from the contract (D4).

Native (interfaces.json inputSet.files, LC-070): the configuration file; build.dockerfile resolved against the
configuration directory; the lockfile where it exists; every regular file directly inside the build context
(build.context against the configuration directory, default that directory), where the definition has a
build member; sorted by path.
Compose (LC-332): the configuration file, then dockerComposeFile in order, extends.file, `.env` of the first
Compose file's directory, `.env` of the root, env_file of services (service-name then listed order), then for
every service with build its Dockerfile and context files; each file once, at its first position.
Paths are relative to the canonical root. The Compose reader is a small indentation parser that covers the
fixtures; it is not a YAML implementation.
"""

from __future__ import annotations

import json
import os
import re


def _jsonc(text: str):
    out, i, n, instr = [], 0, len(text), False
    while i < n:
        c = text[i]
        if instr:
            out.append(c)
            if c == "\\":
                out.append(text[i + 1]); i += 1
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True; out.append(c)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            i = text.index("*/", i) + 2
            continue
        else:
            out.append(c)
        i += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


def _regular_files(directory: str) -> list[str]:
    if not os.path.isdir(directory):
        return []
    return sorted(os.path.join(directory, f) for f in os.listdir(directory) if os.path.isfile(os.path.join(directory, f)))


def _scalar(v: str):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        return [x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip()]
    return v.strip("'\"")


def parse_yaml(text: str) -> dict:
    """Block-style YAML subset: mappings, sequences, scalars, flow lists, anchors (&), aliases (*) and
    merge keys (<<). It resolves what LC-334 requires before classification (T24); it is not full YAML."""
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if line.strip() and not line.strip().startswith("---"):
            lines.append((len(line) - len(line.lstrip()), line.strip()))
    anchors: dict = {}
    pos = [0]

    def block(indent: int):
        if pos[0] >= len(lines):
            return None
        if lines[pos[0]][1].startswith("- "):
            seq = []
            while pos[0] < len(lines) and lines[pos[0]][0] == indent and lines[pos[0]][1].startswith("- "):
                seq.append(_scalar(lines[pos[0]][1][2:]))
                pos[0] += 1
            return seq
        out: dict = {}
        while pos[0] < len(lines) and lines[pos[0]][0] == indent and not lines[pos[0]][1].startswith("- "):
            content = lines[pos[0]][1]
            key, _, rest = content.partition(":")
            rest = rest.strip()
            pos[0] += 1
            anchor = None
            m = re.match(r"&(\S+)\s*(.*)$", rest)
            if m:
                anchor, rest = m.group(1), m.group(2)
            if rest.startswith("*"):
                val = anchors.get(rest[1:].strip())
            elif rest:
                val = _scalar(rest)
            elif pos[0] < len(lines) and (lines[pos[0]][0] > indent or (lines[pos[0]][0] == indent and lines[pos[0]][1].startswith("- "))):
                val = block(lines[pos[0]][0])
            else:
                val = None
            if anchor:
                anchors[anchor] = val
            if key == "<<" and isinstance(val, dict):
                for k, v in val.items():
                    out.setdefault(k, v)
            else:
                out[key] = val
        return out

    return block(lines[0][0]) if lines else {}


def _compose_services(path: str) -> dict:
    """services -> {build: {context, dockerfile} | None, env_file: [..], extends_file: str | None}"""
    doc = parse_yaml(open(path).read()) or {}
    svcs: dict = {}
    for name, svc in (doc.get("services") or {}).items():
        svc = svc or {}
        b = svc.get("build")
        if isinstance(b, str):
            b = {"context": b}
        elif isinstance(b, dict):
            b = dict(b)
        ef = svc.get("env_file") or []
        ext = svc.get("extends")
        svcs[name] = {"build": ({"context": ".", "dockerfile": "Dockerfile", **b} if b is not None else None),
                      "env_file": [ef] if isinstance(ef, str) else list(ef),
                      "extends_file": ext.get("file") if isinstance(ext, dict) else None}
    return svcs


def expected_input_files(root: str, config: str) -> list[str]:
    cfgdir = os.path.dirname(config)
    doc = _jsonc(open(config).read())
    files: list[str] = [config]
    if "dockerComposeFile" in doc:
        cf = doc["dockerComposeFile"]
        cfs = [os.path.normpath(os.path.join(cfgdir, f)) for f in ([cf] if isinstance(cf, str) else cf)]
        lock = os.path.join(cfgdir, ".devcontainer-lock.json" if os.path.basename(config) == ".devcontainer.json" else "devcontainer-lock.json")
        files += cfs + ([lock] if os.path.isfile(lock) else [])
        svcs: dict = {}
        for f in cfs:
            for k, v in _compose_services(f).items():
                if k not in svcs:
                    svcs[k] = v
                    continue
                old = svcs[k]           # Compose merges files in order; the later value wins, env_file lists concatenate
                svcs[k] = {"build": v["build"] or old["build"], "env_file": old["env_file"] + v["env_file"],
                           "extends_file": v["extends_file"] or old["extends_file"]}
        for k in sorted(svcs):
            if svcs[k]["extends_file"]:
                files.append(os.path.normpath(os.path.join(os.path.dirname(cfs[0]), svcs[k]["extends_file"])))
        for e in (os.path.join(os.path.dirname(cfs[0]), ".env"), os.path.join(root, ".env")):
            if os.path.isfile(e):
                files.append(e)
        for k in sorted(svcs):
            files += [os.path.normpath(os.path.join(os.path.dirname(cfs[0]), x)) for x in svcs[k]["env_file"]]
        for k in sorted(svcs):
            b = svcs[k]["build"]
            if b:
                ctxdir = os.path.normpath(os.path.join(os.path.dirname(cfs[0]), b["context"]))
                files.append(os.path.normpath(os.path.join(ctxdir, b["dockerfile"])))
                files += _regular_files(ctxdir)
        seen, out = set(), []
        for f in files:
            if f not in seen:
                seen.add(f); out.append(f)
        return [os.path.relpath(f, root) for f in out]
    lock = os.path.join(cfgdir, ".devcontainer-lock.json" if os.path.basename(config) == ".devcontainer.json" else "devcontainer-lock.json")
    if os.path.isfile(lock):
        files.append(lock)
    b = doc.get("build")
    if isinstance(b, dict):
        files.append(os.path.normpath(os.path.join(cfgdir, b.get("dockerfile", "Dockerfile"))))
        files += _regular_files(os.path.normpath(os.path.join(cfgdir, b.get("context", "."))))
    return sorted({os.path.relpath(f, root) for f in files})


def input_files_errors(expected: list[str], got) -> list[str]:
    """Missing, extra and misordered entries; empty when got equals expected exactly."""
    if not isinstance(got, list):
        return ["inputFiles is not a list"]
    errs = [f"missing {x}" for x in expected if x not in got] + [f"extra {x}" for x in got if x not in expected]
    if not errs and got != expected:
        errs.append(f"order differs: {got} != {expected}")
    return errs
