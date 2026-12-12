"""Reference model of processkit-integration@v1 (offline; standard library only).

It builds the fixtures of spec/processkit-integration/v1/fixtures byte-for-byte
reproducibly (`build`), re-derives them and compares (`check-built`), and holds
the model that produced the goldens: staging and verification of an archive
(stage), the install plan and apply with the three-way rule (apply), the
managed entries (entries), the static projection (inspect_state) and the
read-only verify. It is an oracle for the specification, not product code.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "spec/processkit-integration/v1"
FIX = SPEC / "fixtures"

SOURCE = "https://example.test/pkfix/pkfix"
FEATURE_KEY = "ghcr.io/projectious-work/aibox-features/process/processkit:1"
VERSION_RE = re.compile(r"^v?[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
SOURCE_RE = re.compile(r"^https://[a-z0-9.-]+(:[0-9]{1,5})?/[A-Za-z0-9._~/-]{1,200}$")
URL_RE = re.compile(r"^https://[a-z0-9.-]+(:[0-9]{1,5})?/[A-Za-z0-9._~%/+-]{1,300}\.(tar|tar\.gz|tgz)$")
ARCHIVE_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}\.(tar|tar\.gz|tgz)$")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SERVING_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
OWNED_RE = re.compile(r"^(context/[^/].*|AGENTS\.md|CLAUDE\.md|\.claude/skills/[a-z0-9][a-z0-9-]*/[^/].*|\.agents/skills/[a-z0-9][a-z0-9-]*/[^/].*|\.gemini/commands/[a-z0-9][a-z0-9-]*\.toml|\.opencode/commands/[a-z0-9][a-z0-9-]*\.md)$")
ROOT_FILES = ("AGENTS.md", "CLAUDE.md")
SERVING_ARG_RE = re.compile(r"^[A-Za-z0-9=._:/@-]{1,128}$")
MAN_REQUIRED = ("schemaVersion", "name", "version", "contextSchemaVersion", "installer", "payloadRoot", "packages", "skills", "defaultPackages", "requires", "mcp", "hooks", "files")
VARIANTS = ("misbehave", "misedit", "misdelete", "mismode", "agentsflag", "ignoreexclude", "noscript")
SOURCES = ("pkfix-1.0.0", "pkfix-1.1.0", "pkfix-fork-1.0.0", *[f"pkfix-{v}-1.0.0" for v in VARIANTS], "legacy-0.28.8")
SCRIPT_RE = re.compile(r"^[^-/][^\s]*/[^\s]*\.(py|js|mjs|cjs|ts|sh)$")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canon(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def pretty(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


class Refusal(Exception):
    def __init__(self, code, exit_code):
        super().__init__(code)
        self.code, self.exit_code = code, exit_code


# ---------------------------------------------------------------- fixture sources
INSTALLER = '''#!/usr/bin/env python3
"""pkfix: stand-in for the upstream installer (processkit.installer/v1). Test fixture, not product code."""
import hashlib, json, os, sys

KIND = "KINDVALUE"

def sha(b): return hashlib.sha256(b).hexdigest()

def main():
    cmd, req = sys.argv[1], json.load(open(sys.argv[3]))
    root = req["archiveRoot"]
    manifest = json.load(open(os.path.join(root, "integration.json")))
    payload = os.path.join(root, manifest["payloadRoot"])
    names = set(req["include"])
    for pkg in req["packages"]:
        names |= set(manifest["packages"].get(pkg, []))
    if KIND != "ignoreexclude":
        names -= set(req["exclude"])
    files, skills = {}, sorted(names)
    def add(rel, src=None, create_only=False, templated=False, data=None):
        if data is None:
            data = open(os.path.join(payload, src), "rb").read()
        if templated:
            text = data.decode()
            for k, v in req["variables"].items():
                text = text.replace("{{" + k + "}}", v)
            data = text.encode()
        files[rel] = (data, create_only)
    add("AGENTS.md", "AGENTS.md", create_only=(KIND != "agentsflag"), templated=True)
    add("context/INDEX.md", "context/INDEX.md")
    for base, _, fs in sorted(os.walk(os.path.join(payload, "context", "schemas"))):
        for f in sorted(fs):
            p = os.path.relpath(os.path.join(base, f), payload)
            add(p, p)
    for s in skills:
        for base, _, fs in sorted(os.walk(os.path.join(payload, "context", "skills", s))):
            for f in sorted(fs):
                p = os.path.relpath(os.path.join(base, f), payload)
                add(p, p)
        add(".claude/skills/" + s + "/SKILL.md", data=("# " + s + " (claude adapter)\\n").encode())
    if cmd == "plan":
        out = {"schemaVersion": "processkit.install-plan/v1", "skills": skills,
               "files": [{"path": p, "sha256": sha(files[p][0]), "mode": "0644", "createOnly": files[p][1]} for p in sorted(files)]}
    else:
        written = []
        for p in req["write"]:
            dest = os.path.join(req["projectRoot"], p)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            open(dest, "wb").write(files[p][0]); os.chmod(dest, 0o644); written.append(p)
        pr = req["projectRoot"]
        if KIND == "misbehave":
            open(os.path.join(pr, "context", "EXTRA.txt"), "w").write("outside the plan")
        if KIND == "misedit":
            open(os.path.join(pr, "context", "notes.md"), "a").write("edited by the installer\\n")
        if KIND == "misdelete":
            os.remove(os.path.join(pr, "context", "notes.md"))
        if KIND == "mismode" and written:
            os.chmod(os.path.join(pr, written[0]), 0o600)
        out = {"schemaVersion": "processkit.install-result/v1", "written": sorted(written)}
    print(json.dumps(out))

main()
'''


def make_manifest(version, skills, packages, granular_skills, doc_note):
    return {
        "schemaVersion": "processkit.integration/v1",
        "name": "pkfix", "version": version, "contextSchemaVersion": "1.0.0",
        "installer": {"path": "installer/install.py", "interface": "processkit.installer/v1"},
        "payloadRoot": "payload",
        "packages": packages,
        "defaultPackages": ["minimal"],
        "requires": ["python3"],
        "skills": skills,
        "mcp": {
            "defaultProfile": "granular",
            "profiles": {
                "granular": [{"name": f"pkfix-{s}", "skills": [s], "command": "python3",
                              "args": [f"context/skills/{s}/mcp/server.py"], "envPassthrough": []} for s in granular_skills],
                "aggregate": [{"name": "pkfix-aggregate", "skills": ["alpha"], "command": "python3",
                               "args": ["context/skills/alpha/mcp/aggregate.py"], "envPassthrough": ["PKFIX_TOKEN"], "acceptsServingArgs": True}],
            },
            "required": ["alpha"],
        },
        "hooks": [{"name": "pkfix-gate", "skills": ["skill-gate"], "event": "PreToolUse", "matcher": "Edit|Write",
                   "command": "python3 context/skills/skill-gate/scripts/gate.py", "timeoutSeconds": 10,
                   "harnesses": ["claude"]}],
    }


def payload_files(version, variant):
    """Return {path under payload/: bytes}. variant: base | v2 | fork."""
    f = {
        "AGENTS.md": b"# AGENTS.md - {{PROJECT_NAME}}\n\nProcess content pkfix {{PROCESSKIT_VERSION}} from {{PROCESSKIT_SOURCE}}.\n",
        "context/INDEX.md": f"# Index (pkfix {version})\n".encode(),
        "context/schemas/item.yaml": b"kind: item\nfields: [id, title]\n",
        "context/skills/alpha/SKILL.md": f"# alpha ({variant})\n".encode(),
        "context/skills/alpha/mcp/server.py": f"print('alpha {variant}')\n".encode(),
        "context/skills/alpha/mcp/aggregate.py": b"print('aggregate')\n",
        "context/skills/skill-gate/SKILL.md": b"# skill-gate\n",
        "context/skills/skill-gate/scripts/gate.py": b"print('gate')\n",
    }
    if variant != "v2":
        f["context/skills/beta/SKILL.md"] = b"# beta\n"
        f["context/skills/beta/mcp/server.py"] = b"print('beta')\n"
    else:
        f["context/skills/gamma/SKILL.md"] = b"# gamma\n"
        f["context/skills/gamma/mcp/server.py"] = b"print('gamma')\n"
    return f


def source_tree(name):
    """Return {path: (bytes, mode)} of one fixture source tree."""
    legacy = name == "legacy-0.28.8"
    if legacy:
        return {"PROVENANCE.toml": (b'[source]\nproject = "processkit"\ngenerated_for_tag = "v0.28.8"\n', 0o644),
                "src/AGENTS.md": (b"# AGENTS.md - {{PROJECT_NAME}}\n", 0o644),
                "src/context/skills/alpha/SKILL.md": (b"# alpha (legacy)\n", 0o644)}
    variant = "v2" if name == "pkfix-1.1.0" else "fork" if name == "pkfix-fork-1.0.0" else "base"
    version = "1.1.0" if variant == "v2" else "1.0.0"
    pf = payload_files(version, variant)
    skills = sorted({p.split("/")[2] for p in pf if p.startswith("context/skills/")})
    packages = {"minimal": ["alpha", "skill-gate"],
                "full": sorted(set(skills))}
    granular = ["alpha", "gamma"] if variant == "v2" else ["alpha", "beta"]
    kind = name.split("-")[1] if name.count("-") == 2 and name.split("-")[1] in VARIANTS else "none"
    installer = INSTALLER.replace("KINDVALUE", kind)
    if kind == "noscript":
        pf.pop("context/skills/beta/mcp/server.py")
    tree = {"installer/install.py": (installer.encode(), 0o755)}
    for p, b in pf.items():
        tree[f"payload/{p}"] = (b, 0o644)
    manifest = make_manifest(version, skills, packages, granular, name)
    manifest["files"] = [{"path": p, "sha256": sha(b)} for p, (b, _) in sorted(tree.items())]
    tree["integration.json"] = ((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(), 0o644)
    return tree


def tar_bytes(entries):
    """entries: list of (name, bytes|None, mode, kind[, linkname]). Deterministic ustar."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tf:
        for e in entries:
            name, data, mode, kind = e[:4]
            ti = tarfile.TarInfo(name)
            ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname, ti.mode = 0, 0, 0, "", "", mode
            if kind == "file":
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            elif kind in ("symlink", "hardlink"):
                ti.type, ti.linkname = (tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE), e[4]
                tf.addfile(ti)
    return buf.getvalue()


def archive_for(tree, extra=(), drop=(), override=None, modes=None):
    entries = []
    for p in sorted(tree):
        if p in drop:
            continue
        data, mode = tree[p]
        if override and p in override:
            data = override[p]
        if modes and p in modes:
            mode = modes[p]
        entries.append((p, data, mode, "file"))
    entries.extend(extra)
    return tar_bytes(entries)


def manifest_of(tree, change):
    man = json.loads(tree["integration.json"][0])
    change(man)
    return (json.dumps(man, indent=2, sort_keys=True) + "\n").encode()


def build_archives():
    out = {}
    for name in SOURCES:
        out[f"{name}.tar"] = archive_for(source_tree(name))
    base = source_tree("pkfix-1.0.0")
    out["pkfix-setuid-1.0.0.tar"] = archive_for(base, modes={"payload/context/skills/alpha/mcp/server.py": 0o4755})
    out["unsafe/traversal.tar"] = archive_for(base, extra=[("../evil.txt", b"x", 0o644, "file")])
    out["unsafe/absolute.tar"] = archive_for(base, extra=[("/tmp/evil.txt", b"x", 0o644, "file")])
    out["unsafe/backslash.tar"] = archive_for(base, extra=[("payload\\evil.txt", b"x", 0o644, "file")])
    out["unsafe/symlink.tar"] = archive_for(base, extra=[("payload/context/link", None, 0o777, "symlink", "INDEX.md")])
    out["unsafe/symlink-escape.tar"] = archive_for(base, extra=[("payload/context/link", None, 0o777, "symlink", "../../../outside")])
    out["unsafe/hardlink.tar"] = archive_for(base, extra=[("payload/context/hard", None, 0o644, "hardlink", "payload/context/INDEX.md")])
    out["unsafe/duplicate.tar"] = archive_for(base, extra=[("payload/context/INDEX.md", b"dup\n", 0o644, "file")])
    out["unsafe/no-manifest.tar"] = archive_for(base, drop=("integration.json",))
    out["unsafe/manifest-invalid.tar"] = archive_for(base, override={"integration.json": b'{"schemaVersion": "processkit.integration/v1"}\n'})
    def add_missing(m):
        m["files"].append({"path": "payload/context/missing.md", "sha256": "0" * 64})
    out["unsafe/payload-file-missing.tar"] = archive_for(base, override={"integration.json": manifest_of(base, add_missing)})
    def installer_dir(m):
        m["installer"]["path"] = "installer"
    out["unsafe/installer-directory.tar"] = archive_for(base, override={"integration.json": manifest_of(base, installer_dir)})
    out["unsafe/installer-symlink.tar"] = archive_for(base, drop=("installer/install.py",), extra=[("installer/install.py", None, 0o777, "symlink", "../payload/AGENTS.md")])
    out["unsafe/file-digest-mismatch.tar"] = archive_for(base, override={"payload/context/skills/alpha/SKILL.md": b"# alpha (tampered)\n"})
    out["unsafe/unlisted-file.tar"] = archive_for(base, extra=[("payload/context/skills/alpha/extra.md", b"x\n", 0o644, "file")])
    return out


def write_tree(root: Path, tree):
    for p, (b, mode) in tree.items():
        d = root / p
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_bytes(b)
        d.chmod(mode)


def build():
    """Write source trees, archives and DIGESTS.json."""
    for name in SOURCES:
        target = FIX / "source" / name
        if target.exists():
            shutil.rmtree(target)
        write_tree(target, source_tree(name))
    digests = {}
    for rel, data in sorted(build_archives().items()):
        p = FIX / "archives" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        digests[rel] = {"sha256": sha(data), "bytes": len(data)}
    (FIX / "archives" / "DIGESTS.json").write_text(pretty(digests))
    return digests


# ---------------------------------------------------------------- refusal documents
def refusal(command, code, exit_code):
    return {"schemaVersion": "aibox.processkit-refusal/v1", "command": command, "reason": code, "exit": exit_code}


# ---------------------------------------------------------------- stage
def safe_members(tf):
    seen = set()
    for m in tf.getmembers():
        n = m.name
        if n.startswith("/") or ".." in n.split("/") or "\\" in n or n in seen or m.issym() or m.islnk() or not (m.isfile() or m.isdir()):
            raise Refusal("unsafe_archive_entry", 3)
        seen.add(n)
    return tf.getmembers()


def stage(archive: bytes, version, want_sha, source=SOURCE, out: Path = None, vendored=True):
    """Verify an archive as `aibox-processkit stage` does; return the pin document."""
    if sha(archive) != want_sha:
        raise Refusal("archive_digest_mismatch", 3)
    tmp = Path(tempfile.mkdtemp())
    try:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tf:
            safe_members(tf)
            tf.extractall(tmp, filter="tar")
        man_path = tmp / "integration.json"
        if not man_path.is_file():
            raise Refusal("integration_interface_unavailable", 4)
        man_bytes = man_path.read_bytes()
        try:
            man = json.loads(man_bytes)
        except ValueError:
            raise Refusal("integration_manifest_invalid", 4)
        if man.get("schemaVersion") != "processkit.integration/v1" or any(k not in man for k in MAN_REQUIRED):
            raise Refusal("integration_manifest_invalid", 4)
        if man["version"] != version:
            raise Refusal("version_mismatch", 3)
        listed = {f["path"]: f["sha256"] for f in man["files"]}
        actual = {str(p.relative_to(tmp)): sha(p.read_bytes()) for p in sorted(tmp.rglob("*"))
                  if p.is_file() and str(p.relative_to(tmp)) != "integration.json"}
        for p in actual:
            if p not in listed:
                raise Refusal("payload_unlisted_file", 3)
        for p, h in listed.items():
            if p not in actual:
                raise Refusal("payload_file_missing", 3)
            if actual[p] != h:
                raise Refusal("payload_digest_mismatch", 3)
        inst = tmp / man["installer"]["path"]
        if inst.is_symlink() or not inst.is_file():
            raise Refusal("installer_not_regular_file", 4)
        tree = "".join(f"{h}  {p}\n" for p, h in sorted(listed.items()))
        return {"schemaVersion": "aibox.processkit-pin/v1", "source": source, "version": version,
                "archiveSha256": want_sha, "archiveFormat": "tar", "manifestSha256": sha(man_bytes),
                "name": man["name"], "contextSchemaVersion": man["contextSchemaVersion"],
                "payloadTreeSha256": sha(tree.encode()), "fileCount": len(listed), "vendored": vendored}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- inspect (static)
def inspect_state(definition_text: str):
    try:
        feats = json.loads(definition_text).get("features", {})
    except ValueError:
        feats = {}
    keys = [k for k in feats if re.match(r"^(?:(?:[a-z0-9.-]+(?::[0-9]+)?/)(?:[a-z0-9._/-]+/)?aibox-features/process/processkit(?:[:@].+)?|\./(?:[A-Za-z0-9._-]+/)*process/processkit)$", k)]
    state = {"schemaVersion": "aibox.processkit-state/v1", "optedIn": bool(keys), "status": "not_opted_in",
             "configured": None, "findings": []}
    if not keys:
        return state
    def finding(code, severity, option=None):
        item = {"code": code, "severity": severity}
        if option:
            item["option"] = option
        state["findings"].append(item)
    if len(keys) > 1:
        finding("processkit_duplicate_feature", "warning")
    opts = feats[keys[0]]
    opts = opts if isinstance(opts, dict) else {}
    opts = {k: v for k, v in opts.items() if v != ""}
    cfg = {"source": None, "version": None, "archiveSha256": None, "archiveSource": None,
           "packages": [], "include": [], "exclude": [], "serving": None, "servingArgs": []}
    invalid = False
    source = opts.get("source", "https://github.com/projectious-work/processkit")
    if isinstance(source, str) and SOURCE_RE.match(source):
        cfg["source"] = source
    else:
        finding("processkit_source_invalid", "error", "source"); invalid = True
    v = opts.get("version")
    if v is None:
        finding("processkit_option_missing", "error", "version"); invalid = True
    elif isinstance(v, str) and VERSION_RE.match(v):
        cfg["version"] = v
    elif v in ("latest", "unset", "main", "master"):
        finding("processkit_version_floating", "error", "version"); invalid = True
    else:
        finding("processkit_option_invalid", "error", "version"); invalid = True
    d = opts.get("archiveSha256")
    if d is None:
        finding("processkit_option_missing", "error", "archiveSha256"); invalid = True
    elif isinstance(d, str) and re.match(r"^[0-9a-f]{64}$", d):
        cfg["archiveSha256"] = d
    else:
        finding("processkit_digest_invalid", "error", "archiveSha256"); invalid = True
    url, arc = opts.get("archiveUrl"), opts.get("archive")
    if url is None and arc is None:
        finding("processkit_option_missing", "error", "archiveUrl"); invalid = True
    elif url is not None and arc is not None:
        finding("processkit_option_invalid", "error", "archive"); invalid = True
    elif url is not None:
        if isinstance(url, str) and URL_RE.match(url):
            cfg["archiveSource"] = "url"
        else:
            finding("processkit_archive_url_insecure", "error", "archiveUrl"); invalid = True
    else:
        if isinstance(arc, str) and ARCHIVE_RE.match(arc):
            cfg["archiveSource"] = "vendored"
        else:
            finding("processkit_option_invalid", "error", "archive"); invalid = True
    for opt in ("packages", "include", "exclude", "servingArgs"):
        raw = opts.get(opt, "")
        items = raw.split(",") if isinstance(raw, str) and raw else []
        pat, cap = (SERVING_ARG_RE, 16) if opt == "servingArgs" else (NAME_RE, 64)
        if isinstance(raw, str) and all(pat.match(x) for x in items) and len(items) <= cap:
            cfg[opt] = items
        else:
            finding("processkit_option_invalid", "error", opt); invalid = True
    sv = opts.get("serving")
    if sv is None:
        pass
    elif isinstance(sv, str) and SERVING_RE.match(sv):
        cfg["serving"] = sv
    else:
        finding("processkit_option_invalid", "error", "serving"); invalid = True
    state["configured"] = cfg
    state["status"] = "invalid" if invalid else "configured"
    state["findings"].sort(key=lambda f: (f["code"], f.get("option", "")))
    return state


# ---------------------------------------------------------------- entries
def entries_document(man, skills, serving=None, serving_args=()):
    profile = serving or man["mcp"]["defaultProfile"]
    if profile not in man["mcp"]["profiles"]:
        raise Refusal("serving_profile_unknown", 2)
    for req in man["mcp"]["required"]:
        if req not in skills:
            raise Refusal("required_skill_excluded", 2)
    servers = [s for s in man["mcp"]["profiles"][profile] if set(s["skills"]) <= set(skills)]
    def args(s):
        return s["args"] + (list(serving_args) if s.get("acceptsServingArgs") else [])
    doc = {"schemaVersion": "aibox.managed-entries/v1", "owner": "processkit",
           "mcpServers": [{"name": s["name"], "command": s["command"], "args": args(s),
                           **({"envPassthrough": s["envPassthrough"]} if s["envPassthrough"] else {})}
                          for s in sorted(servers, key=lambda s: s["name"])],
           "hooks": [{"name": h["name"], "event": h["event"], **({"matcher": h["matcher"]} if "matcher" in h else {}),
                      "command": h["command"], **({"timeoutSeconds": h["timeoutSeconds"]} if "timeoutSeconds" in h else {}),
                      "harnesses": [x for x in h.get("harnesses", ["claude", "codex", "gemini"]) if x != "cursor"]}
                     for h in sorted(man["hooks"], key=lambda h: h["name"]) if set(h["skills"]) <= set(skills)]}
    if not doc["hooks"]:
        del doc["hooks"]
    return doc


# ---------------------------------------------------------------- apply
def snapshot(project: Path):
    out = {}
    for p in sorted(project.rglob("*")):
        rel = str(p.relative_to(project))
        if rel == ".git" or rel.startswith(".git/"):
            continue
        if p.is_symlink():
            out[rel] = ("link", os.readlink(p), 0)
        elif p.is_file():
            out[rel] = ("file", sha(p.read_bytes()), p.stat().st_mode & 0o777)
        elif p.is_dir():
            out[rel] = ("dir", "", 0)
    return out


def run_installer(root: Path, man, cmd, req, project, home):
    rf = Path(tempfile.mkdtemp()) / "request.json"
    rf.write_text(json.dumps(req))
    inst = root / man["installer"]["path"]
    p = subprocess.run([str(inst), cmd, "--request", str(rf)], capture_output=True, text=True, cwd=project,
                       env={"PATH": os.environ["PATH"], "HOME": str(home), "LANG": "C.UTF-8"}, stdin=subprocess.DEVNULL, timeout=60)
    shutil.rmtree(rf.parent, ignore_errors=True)
    if p.returncode != 0:
        raise Refusal("installer_failed", 4)
    return json.loads(p.stdout)


def version_key(v):
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:-(.+))?$", v)
    return (int(m[1]), int(m[2]), int(m[3]), m[4] is None, m[4] or "")


SANDBOX = {"network": "denied", "filesystem": "restricted", "home": "private"}


def blocked(res, reason):
    res.update(status="blocked", reason=reason)
    return res


def apply(project: Path, archive: bytes, version, want_sha, selection, source=SOURCE, dry_run=False,
          accept_repin=False, overwrite=(), path_env=None):
    """Model of `aibox-processkit apply` without the harness merge. Returns (result, lock)."""
    pin = stage(archive, version, want_sha, source)
    root = Path(tempfile.mkdtemp())
    home = Path(tempfile.mkdtemp())
    with tarfile.open(fileobj=io.BytesIO(archive)) as tf:
        tf.extractall(root, filter="tar")
    try:
        man = json.loads((root / "integration.json").read_bytes())
        for cmd in man["requires"]:
            if not shutil.which(cmd, path=path_env if path_env is not None else os.environ["PATH"]):
                raise Refusal("installer_runtime_missing", 4)
        for opt, known in (("packages", man["packages"]), ("include", man["skills"]), ("exclude", man["skills"])):
            for n in selection[opt]:
                if n not in known:
                    raise Refusal("unknown_package" if opt == "packages" else "unknown_skill", 2)
        packages = selection["packages"] or man["defaultPackages"]
        lock_path = project / ".devcontainer" / "processkit.lock.json"
        lock = json.loads(lock_path.read_text()) if lock_path.exists() else None
        pin_change = "none"
        if lock:
            lp = lock["pin"]
            if lp["source"] != pin["source"]:
                pin_change = "source_change"
            elif version_key(lp["version"]) == version_key(pin["version"]):
                if lp["archiveSha256"] != pin["archiveSha256"]:
                    pin_change = "same_version_repin"
            elif version_key(pin["version"]) < version_key(lp["version"]):
                pin_change = "downgrade"
            else:
                pin_change = "upgrade"
        res = {"schemaVersion": "aibox.processkit-apply/v1", "dryRun": dry_run, "status": "unchanged", "reason": None,
               "pin": {"source": pin["source"], "version": pin["version"], "archiveSha256": pin["archiveSha256"]},
               "pinChange": pin_change, "installerSandbox": dict(SANDBOX), "files": [], "counts": {}, "entries": None}
        if pin_change in ("source_change", "same_version_repin", "downgrade") and not accept_repin:
            return blocked(res, pin_change), lock
        name = project.name
        req = {"schemaVersion": "processkit.installer-request/v1", "archiveRoot": str(root), "projectRoot": str(project),
               "packages": packages, "include": selection["include"], "exclude": selection["exclude"],
               "variables": {"PROJECT_NAME": name, "PROCESSKIT_SOURCE": pin["source"], "PROCESSKIT_VERSION": pin["version"]}}
        before = snapshot(project)
        plan = run_installer(root, man, "plan", req, project, home)
        if snapshot(project) != before:
            return blocked(res, "installer_contract_violation"), lock
        paths = [f["path"] for f in plan["files"]]
        bad = len(set(paths)) != len(paths)
        for f in plan["files"]:
            p = f["path"]
            if not OWNED_RE.match(p) or ".." in p.split("/") or p.endswith("/"):
                bad = True
            if p in ROOT_FILES and not f["createOnly"]:
                bad = True
            cur = project
            for part in p.split("/")[:-1]:
                cur = cur / part
                if cur.is_symlink() or (cur.exists() and not cur.is_dir()):
                    bad = True
            if (project / p).is_symlink():
                bad = True
        if set(plan["skills"]) & set(selection["exclude"]) or not set(selection["include"]) <= set(plan["skills"]):
            bad = True
        if bad:
            return blocked(res, "installer_contract_violation"), lock
        doc = entries_document(man, plan["skills"], selection.get("serving"), selection.get("servingArgs", ()))
        planned_paths = set(paths)
        dropped = []
        def has_scripts(tokens):
            return all(t in planned_paths or (project / t).is_file() for t in tokens if SCRIPT_RE.match(t))
        doc["mcpServers"] = [m for m in doc["mcpServers"] if has_scripts(m["args"]) or dropped.append({"name": m["name"], "reason": "script_missing"})]
        if "hooks" in doc:
            doc["hooks"] = [h for h in doc["hooks"] if has_scripts(h["command"].split()) or dropped.append({"name": h["name"], "reason": "script_missing"})]
            if not doc["hooks"]:
                del doc["hooks"]
        old = {f["path"]: f for f in (lock["files"] if lock else [])}
        new_lock_files, write, actions = {}, [], {}
        for f in plan["files"]:
            p, want = f["path"], f["sha256"]
            cur = project / p
            cur_sha = sha(cur.read_bytes()) if cur.is_file() else None
            l = old.get(p)
            if f["createOnly"]:
                actions[p] = "created" if cur_sha is None else "kept_create_only"
                if cur_sha is None:
                    write.append(p)
                continue
            if cur_sha is None and l is not None:
                if p in overwrite:
                    actions[p] = "recreated"; write.append(p); new_lock_files[p] = {"path": p, "sha256": want}
                else:
                    actions[p] = "kept_user_deleted"; new_lock_files[p] = {"path": p, "sha256": l["sha256"], "deleted": True}
            elif cur_sha is None:
                actions[p] = "create"; write.append(p); new_lock_files[p] = {"path": p, "sha256": want}
            elif cur_sha == want:
                actions[p] = "unchanged" if l is not None and l["sha256"] == want and not l.get("deleted") else "adopt"
                new_lock_files[p] = {"path": p, "sha256": want}
            elif l is not None and cur_sha == l["sha256"]:
                actions[p] = "update"; write.append(p); new_lock_files[p] = {"path": p, "sha256": want}
            elif p in overwrite:
                actions[p] = "overwritten"; write.append(p); new_lock_files[p] = {"path": p, "sha256": want}
            else:
                actions[p] = "kept_user_modified"
                if l is not None:
                    new_lock_files[p] = {"path": p, "sha256": l["sha256"]}
        for p in overwrite:
            if p not in actions or actions[p] in ("created", "kept_create_only") or p in ROOT_FILES:
                raise Refusal("invalid_configuration", 2)
        for p in old:
            if p not in planned_paths:
                actions[p] = "removed_upstream_kept"
        res["files"] = [{"path": p, "action": a, "sha256": (next((f["sha256"] for f in plan["files"] if f["path"] == p), None) or old[p]["sha256"])}
                        for p, a in sorted(actions.items())]
        c = {}
        for a in actions.values():
            c[a] = c.get(a, 0) + 1
        res["counts"] = dict(sorted(c.items()))
        changed = bool(write) or any(a in ("adopt", "removed_upstream_kept") for a in actions.values()) or pin_change != "none"
        new_lock = {"schemaVersion": "aibox.processkit-lock/v1",
                    "pin": {k: pin[k] for k in ("source", "version", "archiveSha256", "manifestSha256", "payloadTreeSha256")},
                    "selection": {"packages": packages, "include": selection["include"], "exclude": selection["exclude"],
                                  "serving": selection.get("serving") or man["mcp"]["defaultProfile"]},
                    "files": [new_lock_files[p] for p in sorted(new_lock_files)]}
        if lock is None or canon(lock) != canon(new_lock):
            changed = True
        res["status"] = ("planned" if dry_run else "applied") if changed else "unchanged"
        res["entries"] = {"merge": "not_run", "reason": "no_harness_helper", "document": doc, "dropped": sorted(dropped, key=lambda d: d["name"])}
        if not dry_run and write:
            before = snapshot(project)
            req["write"] = sorted(write)
            run_installer(root, man, "apply", req, project, home)
            after = snapshot(project)
            want_by = {f["path"]: f for f in plan["files"]}
            violation = False
            for rel in set(before) | set(after):
                if rel in write:
                    continue
                if before.get(rel) != after.get(rel) and not (rel not in before and after[rel][0] == "dir"):
                    violation = True
            for p in write:
                got = after.get(p)
                if not got or got[0] != "file" or got[1] != want_by[p]["sha256"] or got[2] != int(want_by[p]["mode"], 8):
                    violation = True
            if violation:
                res["status"] = "blocked"; res["reason"] = "installer_contract_violation"; res["entries"] = None
                return res, lock
        if not dry_run and changed:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock_path.write_text(pretty(new_lock))
        return res, new_lock
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


# ---------------------------------------------------------------- verify
def verify(project: Path, pin, definition_state, payload_ok=True):
    findings, files = [], {"match": 0, "modified": 0, "missing": 0, "deleted": 0}
    out = {"schemaVersion": "aibox.processkit-verify/v1", "status": "healthy", "findings": findings, "files": files}
    if not definition_state["optedIn"]:
        out["status"] = "not_opted_in"; return out
    if pin is None:
        out["status"] = "not_staged"; return out
    if not payload_ok:
        out["status"] = "payload_tampered"; return out
    cfg = definition_state["configured"] or {}
    if (cfg.get("version"), cfg.get("archiveSha256")) != (pin["version"], pin["archiveSha256"]) or cfg.get("source") != pin["source"]:
        out["status"] = "pin_mismatch"; return out
    lp = project / ".devcontainer" / "processkit.lock.json"
    if not lp.exists():
        out["status"] = "not_applied"; return out
    try:
        lock = json.loads(lp.read_text())
    except ValueError:
        out["status"] = "lock_invalid"; return out
    for f in lock["files"]:
        p = project / f["path"]
        if not p.is_file():
            if f.get("deleted"):
                files["deleted"] += 1; findings.append({"code": "file_deleted_by_user", "severity": "info", "path": f["path"]})
            else:
                files["missing"] += 1; findings.append({"code": "file_missing", "severity": "warning", "path": f["path"]})
        elif sha(p.read_bytes()) != f["sha256"]:
            files["modified"] += 1; findings.append({"code": "file_modified", "severity": "info", "path": f["path"]})
        else:
            files["match"] += 1
    if lock["pin"]["archiveSha256"] != pin["archiveSha256"] or lock["pin"]["version"] != pin["version"]:
        out["status"] = "lock_pin_differs"
    if files["missing"] and out["status"] == "healthy":
        out["status"] = "files_missing"
    findings.sort(key=lambda f: (f["code"], f["path"]))
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        for k, v in build().items():
            print(v["sha256"], k)
