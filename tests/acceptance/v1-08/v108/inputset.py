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


def _compose_services(path: str) -> dict:
    """services -> {build: {context, dockerfile} | None, env_file: [..], extends_file: str | None}"""
    svcs: dict = {}
    cur = sect = None
    in_services = False
    for raw in open(path).read().splitlines():
        line = raw.split(" #")[0].rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        ind = len(line) - len(line.lstrip())
        t = line.strip()
        if ind == 0:
            in_services = t == "services:"
            cur = sect = None
        elif in_services and ind == 2 and t.endswith(":"):
            cur = svcs.setdefault(t[:-1], {"build": None, "env_file": [], "extends_file": None})
            sect = None
        elif cur is not None and ind == 4:
            k, _, v = t.partition(":")
            v = v.strip()
            sect = k
            if k == "build":
                cur["build"] = {"context": v or ".", "dockerfile": "Dockerfile"} if v else {"context": ".", "dockerfile": "Dockerfile"}
            elif k == "env_file" and v:
                cur["env_file"].append(v)
        elif cur is not None and ind >= 6:
            if sect == "build" and ":" in t:
                k, _, v = t.partition(":")
                if k in ("context", "dockerfile"):
                    cur["build"][k] = v.strip()
            elif sect == "env_file" and t.startswith("- "):
                cur["env_file"].append(t[2:].strip())
            elif sect == "extends" and t.startswith("file:"):
                cur["extends_file"] = t.split(":", 1)[1].strip()
    return svcs


def expected_input_files(root: str, config: str) -> list[str]:
    cfgdir = os.path.dirname(config)
    doc = _jsonc(open(config).read())
    files: list[str] = [config]
    if "dockerComposeFile" in doc:
        cf = doc["dockerComposeFile"]
        cfs = [os.path.normpath(os.path.join(cfgdir, f)) for f in ([cf] if isinstance(cf, str) else cf)]
        files += cfs
        svcs: dict = {}
        for f in cfs:
            for k, v in _compose_services(f).items():
                svcs.setdefault(k, v)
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
