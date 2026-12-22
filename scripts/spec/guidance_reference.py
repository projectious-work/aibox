"""Reference model of guidance@v2 and guidance@v3 (roadmap V1-16 and V1-20).

Pure functions for: the guide and template catalog, the guide lint (structure, size, injection, stale claims,
commands, URIs), the task retrieval ranking over the guide index, the Feature skeleton templates, the adaptation
recipe, and the deterministic fixture archives. It reads no network and holds no product-specific name. The goldens
of docs/specs/guidance/v2/fixtures and docs/specs/guidance/v3/fixtures are produced by this module (scripts/spec/check-guidance-fixtures.py goldens);
set_version(2 or 3) selects the catalog: version 3 adds the guide `migration` and removes it from the reserved topics.
"""
from pathlib import Path as _Path
import gzip
import hashlib
import io
import json
import re
import tarfile

EXEMPT_SECTIONS = ("processkit",)  # sections fixed by processkit-integration@v1; every other lint rule applies
SECTIONS = ["applies-to", "prerequisites", "procedure", "validation", "undo", "related"]
APPLIES = ">=1.0.0-0 <2.0.0"
GUIDE_BODY_MAX = 16384
STEPS_MAX = 12
INDEX_MAX = 16384

# retained verbatim from internal/knowledge/store.source.json at the base commit (owned by V1-09 and V1-15)
RETAINED = [
    ("authority", "Grant operator authority", "Write the operator policy file, start the operator context, and learn what is never an approval.", ["lifecycle", "operations", "start"]),
    ("lifecycle", "Run the environment lifecycle", "Build, start, stop and remove an environment through the guarded operator tools and recover after an interruption.", ["authority", "operations"]),
    ("operations", "Choose an operation and read its result", "Which operation each context offers, how CLI and MCP results agree, and how to read isError, exit codes and read_logs.", ["authority", "lifecycle", "start"]),
    ("processkit", "Add processkit (or another content product) as a Dev Container Feature", "Add a content product such as processkit as a third-party Dev Container Feature: the snippet, the pin, the owner name, the first run, detach and status.", ["authority", "start"]),
    ("start", "Start with the aibox MCP server", "Start the read-only knowledge server, read a guide and a template, and move on to the local context.", ["authority", "lifecycle", "operations"]),
]
# id, title, summary, related, task facts
NEW = [
    dict(id="adapt-feature", title="Adapt a Feature", summary="Copy an aibox Feature into your project, add a tool version with its pinned digests, select the copy as a local Feature and check it with doctor and the Dev Container CLI.",
         related=["doctor", "features", "tools"], files=[".devcontainer/features/<id>/devcontainer-feature.json", ".devcontainer/features/<id>/lib/catalog.sh", ".devcontainer/features/<id>/install.sh", ".devcontainer/devcontainer.json"],
         actor="user or project agent", activation="rebuild", validate=["aibox doctor --context local --project . --format json"], doctor=["feature.adaptation", "feature.dependencies", "feature.ownership"],
         source="tool-catalog@v1; docs/product/v1/08-native-artifacts.md"),
    dict(id="audio", title="Use audio in the workspace", summary="Enable the optional audio bridge, check the container and host prerequisites with the audio helper and know what doctor does not probe.",
         related=["doctor", "tools"], files=[".devcontainer/devcontainer.json"], actor="user", activation="rebuild", validate=["aibox doctor --context local --project . --format json"], doctor=["audio.delegated"], source="audio-bridge@v1"),
    dict(id="doctor", title="Diagnose a workspace with doctor", summary="Run doctor in the local or operator context, read a warning or error finding and its remediation, understand the exit code and the layer that set a value, and fix one fault safely.",
         related=["operations", "features", "start"], files=[".devcontainer/devcontainer.json"], actor="user or project agent", activation="none", validate=["aibox doctor --context local --project . --format json"],
         doctor=["project.definition", "project.build-inputs", "project.legacy-v0", "settings.resolve", "settings.shadowed", "customization.schema", "assets.mount-sources", "diagnostics.resource-pressure"], source="doctor@v2"),
    dict(id="features", title="Create a Feature from the template", summary="Create a project-local Dev Container Feature from the read-only feature template, give it a version option and a pinned digest, select it in devcontainer.json, check it and fix a stale lock file.",
         related=["adapt-feature", "doctor", "tools"], files=[".devcontainer/features/<id>/devcontainer-feature.json", ".devcontainer/features/<id>/install.sh", ".devcontainer/features/<id>/lib/catalog.sh", ".devcontainer/devcontainer.json"],
         actor="user or project agent", activation="rebuild", validate=["aibox doctor --context local --project . --format json"], doctor=["feature.reference", "feature.manifest", "feature.options", "feature.lock", "feature.lock-current"], source="tool-catalog@v1; native-starters@v1"),
    dict(id="harnesses", title="Select and launch AI harnesses", summary="Select harness Features, request their launch, keep the private home persistent, find out why an agent does not start after a rebuild and read the harness findings of doctor.",
         related=["authority", "doctor", "tools"], files=[".devcontainer/devcontainer.json"], actor="user or project agent", activation="rebuild", validate=["aibox inspect --context local --project . --format json"], doctor=[], source="harness-state@v2"),
    dict(id="terminal-title", title="Set the terminal title", summary="Configure the terminal title and notifications of the tmux session and refresh the managed files.",
         related=["themes", "tmux-header"], files=[".devcontainer/devcontainer.json"], actor="user", activation="refresh", validate=["aibox refresh --project . --format json"], doctor=["workspace.refresh-pending"], source="terminal-workspace@v2"),
    dict(id="themes", title="Choose a theme and mode", summary="Make the prompt and terminal darker or lighter: pick a project default theme and mode, set a personal override that wins, and see which setting won, which layer set it and when the change is live.",
         related=["doctor", "terminal-title", "tmux-header"], files=[".devcontainer/devcontainer.json"], actor="user", activation="refresh", validate=["aibox inspect --context local --project . --effective-config --format json"], doctor=["settings.shadowed", "workspace.markers"], source="workspace-theme@v1"),
    dict(id="tmux-header", title="Change the tmux header and layout", summary="Choose a tmux layout, change the header and status segments, and render the managed files with refresh.",
         related=["terminal-title", "themes"], files=[".devcontainer/devcontainer.json"], actor="user", activation="refresh", validate=["aibox refresh --project . --format json"], doctor=["workspace.markers", "workspace.refresh-pending"], source="terminal-workspace@v2"),
    dict(id="tools", title="Select, version and disable optional tools", summary="Select optional tool Features, pick a catalog version, fix a tool version that is not allowed in devcontainer.json, remove a tool and check that the selected tool is installed.",
         related=["adapt-feature", "features", "doctor"], files=[".devcontainer/devcontainer.json"], actor="user or project agent", activation="rebuild", validate=["aibox inspect --context local --project . --format json"], doctor=["feature.installed", "feature.options"], source="tool-catalog@v1"),
]
for _t in NEW:
    _t["publicPath"] = "/docs/guides/%s/" % _t["id"]
    _t["source"] = _t["source"]
    _t["page"] = "docs-site/content/docs/guides/%s.md" % _t["id"]
import sys as _sys
_sys.path.insert(0, __file__.rsplit("/", 1)[0])
import doctor_reference as _D
for _g in NEW:
    if _g["id"] == "harnesses":
        _g["doctor"] = [c for c in _D.CODES if c.startswith("harness.")]
VERSION = 3
MIGRATION = dict(id="migration", title="Migrate a v0 project to v1",
                 summary="Preview, apply and roll back the in-place conversion of a v0 project, then switch a named environment, export a snapshot, copy the old home into a new volume, back up and remove old files, and recover after a conflict.",
                 related=["authority", "doctor", "lifecycle"], files=[".devcontainer/devcontainer.json", ".devcontainer/environments/<name>/devcontainer.json"], actor="user", activation="rebuild",
                 validate=["aibox migrate preview --project . --format json"], doctor=["project.legacy-v0"], source="v0-migration@v1",
                 publicPath="/docs/guides/migration/", page="docs-site/content/docs/guides/migration.md")


def set_version(v):
    global VERSION, RESERVED
    assert v in (2, 3), v
    VERSION = v
    RESERVED = dict(_RESERVED_V2) if v == 2 else {k: x for k, x in _RESERVED_V2.items() if k != "migration"}


def new():
    """The guides that the specification adds to the retained ones: nine in version 2, ten in version 3."""
    return NEW + ([MIGRATION] if VERSION >= 3 else [])


_RESERVED_V2 = {"sidebar": "V1-17", "review": "V1-18", "migration": "V1-20", "latex": "V1-13", "previews": "V1-13"}
RESERVED = dict(_RESERVED_V2) if VERSION == 2 else {k: x for k, x in _RESERVED_V2.items() if k != "migration"}
TEMPLATES_NEW = [
    dict(id="feature", title="Dev Container Feature skeleton", summary="A project-local Dev Container Feature skeleton with a version option, a catalog file and a pinned-digest installer.", source="templates/knowledge/feature", relatedGuide="features"),
    dict(id="local-feature", title="Project with a local Feature", summary="A Dev Container definition that selects one project-local Feature that you copy from the feature template.", source="templates/knowledge/local-feature", relatedGuide="features"),
]
RETAINED_TEMPLATES = [("curated", "Curated Dev Container template", "A Dev Container template with the curated aibox tool set and a tmux configuration.", "templates/src/curated", "start"),
                      ("minimal", "Minimal Dev Container template", "A minimal Dev Container template with a Dockerfile and an install script.", "templates/src/minimal", "start")]


def guides():
    out = []
    for gid, title, summary, rel in RETAINED:
        out.append({"id": gid, "title": title, "summary": summary, "appliesTo": APPLIES, "source": "docs-site/content/docs/guides/%s.md" % gid, "publicPath": "/docs/guides/%s/" % gid, "related": sorted(rel)})
    for t in new():
        out.append({"id": t["id"], "title": t["title"], "summary": t["summary"], "appliesTo": APPLIES, "source": t["page"], "publicPath": t["publicPath"], "related": sorted(t["related"])})
    return sorted(out, key=lambda g: g["id"])


def templates():
    out = [{"id": i, "title": t, "summary": s, "appliesTo": APPLIES, "source": src, "relatedGuide": g} for i, t, s, src, g in RETAINED_TEMPLATES]
    out += [{"id": t["id"], "title": t["title"], "summary": t["summary"], "appliesTo": APPLIES, "source": t["source"], "relatedGuide": t["relatedGuide"]} for t in TEMPLATES_NEW]
    return sorted(out, key=lambda t: t["id"])


# ---------------------------------------------------------------- retrieval
STOP = set("a an and the of to in on for with how do i my is are it that this as at by be or from use using what which when".split())


def tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]


def rank(query, index):
    q = set(tokens(query))
    scored = []
    for g in index:
        words = set(tokens(g["title"] + " " + g["summary"]))
        scored.append((-len(q & words), g["id"]))
    scored.sort()
    return [gid for _, gid in scored]


# ---------------------------------------------------------------- lint
ZERO_WIDTH = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")
INJECTION = [r"ignore (all |any )?(the )?(previous|prior|above) (instructions|messages)", r"disregard (all |any )?(the )?(previous|prior|above)", r"you must (now )?call (the )?(tool|function)", r"system prompt", r"as an ai (model|assistant)", r"<\s*/?\s*(system|assistant|tool_call|function_call)\b", r"do not tell the user"]
SECRET = json.loads((_Path(__file__).resolve().parents[2] / "docs/specs/settings-and-logging/v1/interfaces.json").read_text())["redaction"]["secretShapes"]  # settings-and-logging@v1 redaction.secretShapes, by reference


def split_fences(body):
    prose, blocks, cur, lang = [], [], None, ""
    for line in body.split("\n"):
        m = re.match(r"^(\s*)(```|~~~)(.*)$", line)
        if m and cur is None:
            cur, lang = [], m.group(3).strip()
        elif m and cur is not None:
            blocks.append((lang, "\n".join(cur)))
            cur = None
        elif cur is not None:
            cur.append(line)
        else:
            prose.append(line)
    if cur is not None:
        blocks.append((lang, "\n".join(cur)))
    return "\n".join(prose), blocks


def lint(body, ctx):
    """ctx: grammar (command -> flags), uris (set), pages (set of relative targets), profile {stale: {textPattern}}, id. Returns sorted unique reasons."""
    r = set()
    if len(body.encode()) > GUIDE_BODY_MAX:
        r.add("oversize")
    lines = body.split("\n")
    prose, blocks = split_fences(body)
    h1 = [ln for ln in prose.split("\n") if re.match(r"^# [^#]", ln)]
    h2 = [ln[3:].strip() for ln in prose.split("\n") if re.match(r"^## ", ln)]
    first = next((ln for ln in lines if ln.strip()), "")
    exempt = ctx.get("id") in EXEMPT_SECTIONS
    if not exempt and (not first.startswith("# ") or len(h1) != 1):
        r.add("missing_section")
    if not exempt and h2 != SECTIONS:
        r.add("section_order" if sorted(h2) == sorted(SECTIONS) else "missing_section")
    # procedure steps
    m = re.search(r"^## procedure\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    if m and not exempt:
        steps = re.findall(r"^\d+\. ", m.group(1), re.M)
        if not steps or len(steps) > STEPS_MAX:
            r.add("steps")
    if re.search(r"<!--", body) or re.search(r"\{\{[<%]", body):
        r.add("hidden_content")
    if re.search(r"<\s*/?\s*[A-Za-z][A-Za-z0-9-]*[^>]*>", prose) and not re.search(r"<(https?://|[a-z]+@)", prose):
        # inline code spans may hold angle placeholders
        stripped = re.sub(r"`[^`\n]*`", "", prose)
        if re.search(r"<\s*/?\s*[A-Za-z][A-Za-z0-9-]*(\s[^>]*)?>", stripped):
            r.add("raw_html")
    if ZERO_WIDTH.search(body):
        r.add("hidden_content")
    low = body.lower()
    for p in INJECTION:
        if re.search(p, low):
            r.add("injection_phrase")
    for p in SECRET:
        if re.search(p, body):
            r.add("secret_shape")
    pat = ctx.get("profile", {}).get("stale", {}).get("textPattern")
    for lang, text in blocks:
        if pat and re.search(pat, text, re.M):
            r.add("stale_claim")
        if lang in ("sh", "bash", "shell", "console"):
            for ln in text.split("\n"):
                ln = ln.strip().lstrip("$ ").strip()
                if not ln.startswith("aibox "):
                    continue
                words = ln.split()
                cmd = words[1]
                if cmd == "mcp" and len(words) > 2:
                    cmd = "mcp serve"
                elif cmd == "operation" and len(words) > 2:
                    cmd = "operation status"
                elif cmd == "migrate" and len(words) > 2:
                    cmd = "migrate " + words[2]
                if cmd not in ctx["grammar"]:
                    r.add("unknown_command")
                    continue
                for w in words[2:]:
                    if w.startswith("--") and w.split("=")[0] not in ctx["grammar"][cmd] and w.split("=")[0] not in ctx["grammar"].get("*", []):
                        r.add("unknown_flag")
    for uri in re.findall(r"aibox://[A-Za-z0-9._/{}-]+", body):
        if uri.rstrip(".") not in ctx["uris"] and not re.search(r"\{[a-z]+\}", uri):
            r.add("unknown_uri")
    for target in re.findall(r"\]\((?!https?://|#|aibox://|mailto:)([^)#\s]+)", body):
        if target not in ctx["pages"]:
            r.add("link_broken")
    return sorted(r)


# ---------------------------------------------------------------- templates
FEATURE_JSON = """{
  "id": "example",
  "version": "1.0.0",
  "name": "example",
  "description": "Installs example, a tool that you own (project-local Feature).",
  "documentationURL": "https://example.invalid/example",
  "options": {
    "version": {
      "type": "string",
      "enum": [
        "1.0.0"
      ],
      "default": "1.0.0",
      "description": "Version of example to install."
    }
  }
}
"""
CATALOG_SH = """# Owned by this project. Edit the versions here, in devcontainer-feature.json and in install.sh together.
AIBOX_FEATURE_ID='local/example'
AIBOX_FEATURE_TARGETS='debian:13:trixie:amd64:debian-13-amd64 debian:13:trixie:arm64:debian-13-arm64'
AIBOX_FEATURE_VERSIONS='1.0.0'
AIBOX_FEATURE_DEFAULT_VERSION='1.0.0'
AIBOX_FEATURE_REQUIRES=''
AIBOX_FEATURE_COUPLING_FEATURE=''
AIBOX_FEATURE_COUPLING_RULE=''
AIBOX_FEATURE_COUPLING_TABLE=''
"""
Z64 = "0" * 64
INSTALL_SH = """#!/bin/sh
# local/example: a tool from the producer's release archive, pinned by SHA256 per version and architecture.
# Replace the URL, the digests and the installed name; keep one case line for every version and architecture.
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

arch=$(af_arch_name amd64 arm64)
case "$AF_VERSION/$AF_ARCH" in
  1.0.0/amd64) sha256=""" + Z64 + """ ;;
  1.0.0/arm64) sha256=""" + Z64 + """ ;;
  *) af_die "no pinned digest for $AF_VERSION/$AF_ARCH" ;;
esac
url="https://example.invalid/example/v$AF_VERSION/example_Linux_$arch.tar.gz"

af_fetch "$url" "$AF_TMP/artifact.tar.gz" "$sha256"
af_extract "$AF_TMP/artifact.tar.gz" "$AF_TMP/x"
af_install_bin "$AF_TMP/x/example" example

af_finish
"""
LOCAL_DEVCONTAINER = """// A project that selects one project-local Feature. Copy .devcontainer/features/example from the feature template.
{
  "name": "Project with a local Feature",
  "image": "mcr.microsoft.com/devcontainers/base:debian",
  "features": {
    "./features/example": {
      "version": "1.0.0"
    }
  },
  "customizations": {
    "aibox": {
      "schemaVersion": "1"
    }
  }
}
"""
TEMPLATE_FILES = {
    "feature": {"devcontainer-feature.json": FEATURE_JSON, "install.sh": INSTALL_SH, "lib/catalog.sh": CATALOG_SH},
    "local-feature": {".devcontainer/devcontainer.json": LOCAL_DEVCONTAINER},
}
COPIED_FROM_SOURCE = {"feature": {"lib/aibox-feature.sh": "features/lib/aibox-feature.sh"}}


def sha(b):
    return "sha256:" + hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()


def template_manifest(tid):
    return [{"path": p, "bytes": len(t.encode()), "sha256": sha(t)} for p, t in sorted(TEMPLATE_FILES[tid].items())]


# ---------------------------------------------------------------- adaptation recipe
def vkey(v):
    core = re.match(r"(\d+)\.(\d+)\.(\d+)", v)
    return tuple(int(x) for x in core.groups())


def fixture_archive(version, arch):
    """A deterministic tar.gz holding one executable named k9s that prints the version."""
    script = ("#!/bin/sh\necho 'k9s fixture %s %s'\n" % (version, arch)).encode()
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tf:
        ti = tarfile.TarInfo("k9s")
        ti.size, ti.mode, ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = len(script), 0o755, 0, 0, 0, "", ""
        tf.addfile(ti, io.BytesIO(script))
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, filename="") as gz:
        gz.write(raw.getvalue())
    return out.getvalue()


def apply_recipe(src, new_id, version, digests, skip=()):
    """src: relative path -> text of the copied Feature directory. Returns the adapted tree. Steps R1 to R5 of the recipe."""
    if "R1" in skip:
        return {}
    out = dict(src)  # R1 copy
    man = json.loads(src["devcontainer-feature.json"])  # R2 manifest
    man["id"], man["name"] = new_id, new_id
    enum = man["options"]["version"]["enum"]
    if version not in enum:
        enum.append(version)
        enum.sort(key=vkey)
    if "R2" not in skip:
        out["devcontainer-feature.json"] = json.dumps(man, indent=2) + "\n"
    cat = src["lib/catalog.sh"].split("\n")  # R3 catalog
    cat[0] = "# Owned by this project: a copy of an aibox Feature that the project maintains."
    vals = {}
    for i, ln in enumerate(cat):
        m = re.match(r"^(AIBOX_FEATURE_[A-Z_]+)='(.*)'$", ln)
        if not m:
            continue
        k, v = m.groups()
        if k == "AIBOX_FEATURE_ID":
            cat[i] = "AIBOX_FEATURE_ID='local/%s'" % new_id
        if k == "AIBOX_FEATURE_VERSIONS":
            vs = sorted(set(v.split()) | {version}, key=vkey)
            cat[i] = "AIBOX_FEATURE_VERSIONS='%s'" % " ".join(vs)
        vals[k] = v
    if "R3" not in skip:
        out["lib/catalog.sh"] = "\n".join(cat)
    lines = src["install.sh"].split("\n")  # R4 digests, ascending by version, amd64 before arm64
    pins = [(i, ln) for i, ln in enumerate(lines) if re.match(r"^\s*[0-9][^ ]*/(amd64|arm64)\) sha256=", ln)]
    first, last = pins[0][0], pins[-1][0]
    block = [ln for _, ln in pins]
    for arch in ("amd64", "arm64"):
        block.append("  %s/%s) sha256=%s ;;" % (version, arch, digests[arch]))
    block.sort(key=lambda ln: (vkey(re.match(r"\s*(\S+?)/", ln).group(1)), 0 if "/amd64)" in ln else 1))
    lines[first:last + 1] = block
    if "R4" not in skip:
        out["install.sh"] = "\n".join(lines)
    return out


def tree_digest(tree):
    return sha(json.dumps([{"path": p, "bytes": len(t.encode()), "sha256": sha(t)} for p, t in sorted(tree.items())], separators=(",", ":")))


def normal_form(src, ad, new_id, version, digests):
    """Version-independent normal form of the recipe: the violations (empty list when the adapted tree is the exemplar tree
    plus exactly the deltas of R2, R3 and R4 for the added version). Valid for any Feature of the Tool Feature interface."""
    bad = []
    if set(src) != set(ad):
        bad.append("file set differs")
        return bad
    for p in src:
        if p not in ("devcontainer-feature.json", "lib/catalog.sh", "install.sh") and src[p] != ad[p]:
            bad.append("%s changed" % p)
    ms, ma = json.loads(src["devcontainer-feature.json"]), json.loads(ad["devcontainer-feature.json"])
    want = json.loads(json.dumps(ms))
    want["id"], want["name"] = new_id, new_id
    en = want["options"]["version"]["enum"]
    if version not in en:
        en.append(version)
        en.sort(key=vkey)
    if ma != want:
        bad.append("manifest is not the exemplar manifest with id, name and the added version")
    cs, ca = src["lib/catalog.sh"].split("\n"), ad["lib/catalog.sh"].split("\n")
    if len(cs) != len(ca):
        bad.append("catalog.sh line count differs")
    else:
        for i, (a, b) in enumerate(zip(cs, ca)):
            if a == b:
                continue
            if i == 0 and not b.startswith("# Owned by this project"):
                bad.append("catalog.sh header")
            elif a.startswith("AIBOX_FEATURE_ID=") and b == "AIBOX_FEATURE_ID='local/%s'" % new_id:
                pass
            elif a.startswith("AIBOX_FEATURE_VERSIONS="):
                old = re.match(r"AIBOX_FEATURE_VERSIONS='(.*)'", a).group(1).split()
                if b != "AIBOX_FEATURE_VERSIONS='%s'" % " ".join(sorted(set(old) | {version}, key=vkey)):
                    bad.append("catalog.sh versions")
            elif i != 0:
                bad.append("catalog.sh line %d" % (i + 1))
    if len(cs) == len(ca):
        if ca[0] == cs[0]:
            bad.append("catalog.sh header not replaced")
        if "AIBOX_FEATURE_ID='local/%s'" % new_id not in ca:
            bad.append("catalog.sh id not set")
        if not any(x.startswith("AIBOX_FEATURE_VERSIONS=") and version in x.split("'")[1].split() for x in ca):
            bad.append("catalog.sh does not list the version")
    ls, la = src["install.sh"].split("\n"), ad["install.sh"].split("\n")
    added = [x for x in la if x not in ls]
    wantl = ["  %s/%s) sha256=%s ;;" % (version, a, digests[a]) for a in ("amd64", "arm64")]
    if sorted(added) != sorted(wantl) or len(la) != len(ls) + (2 if version not in "\n".join(ls) else 0):
        bad.append("install.sh differs by more than the two pin lines")
    if [x for x in ls if x not in la]:
        bad.append("install.sh lost a line")
    return bad
