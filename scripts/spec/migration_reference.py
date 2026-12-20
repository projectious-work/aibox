"""Reference model of v0-migration@v1 (roadmap V1-20).

A model of the preview (the plan), of the apply with its journal, of the interruption at every effect and of the rollback.
The plan is a pure function of the v0 project files, the decisions and injected facts; it reads files only (lstat, read),
starts no child process, uses no network and writes nothing. The apply model writes into a temporary directory that the
caller owns. The goldens of docs/specs/v0-migration/v1/fixtures are produced by this module
(scripts/spec/check-v0-migration-fixtures.py goldens). It holds no product-specific name beyond the contract.
"""
import copy
import errno
import hashlib
import zlib
import json
import os
import re
import shutil
import stat
import tomllib
from pathlib import Path

import jsonschema

import migration_catalog as K
from spec_paths import AUDIO_BRIDGE, REPO, V0_MIGRATION, WORKSPACE_CUSTOMIZATION

OBSERVED_AT = "2026-12-20T12:00:00Z"
CONTRACT = "v0-migration@v1"
REGISTRY = "ghcr.io/projectious-work/aibox-features"
UX_FEATURES = ["workspace/runtime", "workspace/terminal", "workspace/theme", "workspace/preview"]
SUPPORTED_V0 = "0.35"
LIMITS = {"sourceFileBytes": 1 << 20, "environments": 64, "findings": 1000, "outputs": 256, "managedEntries": 64, "homeFiles": 4096, "homeBytes": 1 << 30,
          "environmentFiles": 4096, "decisionsBytes": 65536}
STEPS = ["lock", "revalidate", "record", "backup", "stage", "validate", "activate", "verify", "commit"]
CATALOG = json.loads((V0_MIGRATION / "catalog/v0-mapping.json").read_text()) if (V0_MIGRATION / "catalog/v0-mapping.json").is_file() else K.build()
ROWS = {r["id"]: r for r in CATALOG["rows"]}
THEME_ROWS = {r["path"]: r["to"] for r in CATALOG["rows"] if r["kind"] == "theme"}
CUSTOM = json.loads((WORKSPACE_CUSTOMIZATION / "schemas/customization.schema.json").read_text())
CUSTOM_V = jsonschema.Draft202012Validator(CUSTOM)
SECRET_NAME = re.compile(r"(?i)(token|secret|passw(or)?d|passphrase|api[_-]?key|private[_-]?key|credential|auth[_-]?(token|key|secret)|authorization|(^|[_-])(pass|pwd|key|pat)$)")
SECRET_VALUE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{16,}|(AKIA|ASIA)[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,}"
                          r"|AIza[A-Za-z0-9_-]{30,}|hf_[A-Za-z0-9]{20,}|npm_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.|(?i:bearer\s+[A-Za-z0-9+/=_.-]{8,}|authorization:\s*\S+\s+[A-Za-z0-9+/=_.-]{8,})"
                          r"|://[^/\s:@$]*:[^/\s@$]+@|://[A-Za-z0-9_-]{12,}@|(?i:(password|passwd|token|secret|api[_-]?key))\s*[=:]\s*[^\s\"'$]+"
                          r"|(?i:--?[a-z-]*(password|passwd|token|secret|api-?key))(\",\"|\s+)[^\s\"'$-]"
                          r"|(?im:^\s*(ENV|ARG)\s+\S*(password|passwd|token|secret|api_?key)\S*\s+[^\s\"'$]))")
SAFE_ENV = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def toml_error_line(ex, text):
    """The line of a TOML syntax error. `lineno` exists from Python 3.14 on; before, the message names the line, or the end of the document."""
    m = re.search(r"\(at line (\d+), column \d+\)", str(ex))
    return int(m[1]) if m else text.count("\n") + 1


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(data):
    return "sha256:" + hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def pretty(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


# ------------------------------------------------------------------ findings
SEV = {"blocker": ("error", "failed"), "acknowledge": ("warning", "failed"), "info": ("info", "passed")}
FINDINGS = {  # code: (class, remediation)
    "source_unparsable": ("blocker", "Fix the TOML syntax of the named file in the v0 project, then preview again."),
    "source_unreadable": ("blocker", "Make the named file readable by the user who runs the migration."),
    "source_symlink": ("blocker", "Replace the symbolic link by the regular file it points to; migration never follows links."),
    "source_special_file": ("blocker", "Replace the special file by a regular file or remove it."),
    "source_foreign_owner": ("blocker", "Run migration as the owner of the project files, or change the owner."),
    "source_too_large": ("blocker", "Reduce the named file to at most 1 MiB."),
    "unknown_key": ("blocker", "Remove or correct the key in aibox.toml, or move the setting to its v0 section; migration copies no unknown key."),
    "invalid_value": ("blocker", "Correct the value so that v0 and the v1 schema accept it."),
    "conflicting_alias": ("blocker", "Keep one spelling of the setting and remove the others, then preview again."),
    "unsupported_output_path": ("blocker", "Set the v0 path back to the standard v1 path or move the file by hand."),
    "secret_in_versioned_config": ("blocker", "A converted value looks like a credential; move it to an ignored file in v0, then preview again."),
    "local_env_not_ignored": ("blocker", "Make the local env file exist and list it in .gitignore, then preview again."),
    "destination_exists": ("blocker", "The output file exists, is not a v0-generated file and differs; move it away, then preview again."),
    "destination_unsafe": ("blocker", "An output path is a symbolic link, a special file or leaves the project root."),
    "environment_name_collision": ("blocker", "Rename one of the colliding environments in v0 so that their v1 names differ."),
    "environment_name_invalid": ("blocker", "Rename the environment in v0 to letters, digits, hyphen and underscore."),
    "home_unsafe": ("blocker", "The v0 home is a link, a special file or not a directory; fix it, then preview again."),
    "decisions_invalid": ("blocker", "Correct the decisions file against its schema."),
    "managed_entries_invalid": ("blocker", "Correct the MCP server entry in v0 (name pattern, command, argument bounds)."),
    "plan_too_large": ("blocker", "Reduce the project inputs below the limits of the plan."),
    "migration_in_progress": ("blocker", "Another migration of this project is in progress; resume it with its digest or roll it back first."),
    "changed_during_apply": ("blocker", "A file changed after the plan; nothing was overwritten. Resume after you restore it, or roll back."),
    "v0_version_unknown": ("acknowledge", "No lock or .aibox-version names the v0 version; rollback restores the files but cannot name the version to run."),
    "authority_request": ("acknowledge", "Set the policy in the harness itself; v1 grants nothing from a project value."),
    "gateway_manual": ("acknowledge", "The publisher's Feature owns the launch arguments of its gateway."),
    "processkit_recommendation": ("acknowledge", "Add the publisher's Dev Container Feature by hand; aibox invents no reference."),
    "latex_preview_manual": ("acknowledge", "Choose a Compose recipe of workspace-preview@v3 for the read-only preview."),
    "credential_helper_manual": ("acknowledge", "Configure the Git credential helper in your own native Git configuration."),
    "purge_not_carried": ("acknowledge", "v1 never deletes harness state; delete it with native commands if you want that."),
    "compose_override_manual": ("acknowledge", "The v0 Compose override is not converted; port its content to your native definition if you need it."),
    "local_mounts_manual": ("acknowledge", "Add the personal mounts of the private note to your own definition."),
    "local_mcp_manual": ("acknowledge", "Run `aibox-harness merge --owner migration --source` with the private document inside the container."),
    "harness_mistral_manual": ("acknowledge", "Add the Python SDK to your project dependencies; vibe is not inferred."),
    "tool_group_atomic": ("acknowledge", "The group installs as a whole; per-tool switches of v0 are not preserved."),
    "tool_removed": ("acknowledge", "The tool has no v1 Feature by owner decision; install it by a native step if you need it."),
    "secret_not_written": ("acknowledge", "The value looks like a credential and is not written; put it in an ignored env file or your credential store."),
    "mcp_env_value_manual": ("acknowledge", "Only the variable name of the MCP server goes to the managed entries; set the value in your environment."),
    "input_not_read": ("acknowledge", "The path is absolute, leaves the project, is a link or a special file; it was not read and nothing of it is converted."),
    "volume_manual": ("acknowledge", "The mount cannot be converted exactly (named volume or an interpolation that devcontainer.json has no form for); add it by hand."),
    "env_interpolation_manual": ("acknowledge", "The value uses a Compose interpolation without an equivalent; it is not written, add it by hand."),
    "root_user_manual": ("acknowledge", "The Template cannot create the user root; the project runs as the Template user and the old home is not mounted."),
    "gitignore_changed": ("acknowledge", "The two lines that v0 added for the generated definition are removed from .gitignore so that the project can commit its definition."),
    "backup_may_hold_private_data": ("acknowledge", "The backups in the state directory hold the replaced files and can hold private data; remove them when you no longer need the rollback."),
    "home_credentials_retained": ("acknowledge", "The retained home mounts private keys (read-only) and harness logins as v0 did; use mode new-home to end that."),
    "home_shadow": ("acknowledge", "A v0-generated home file lies on a path that the v1 theme, prompt or terminal files use; with mode retain the v1 theme and prompt can stay without effect. Remove the file by hand."),
    "home_not_found": ("acknowledge", "No v0 home was found below the project; harness logins and history are lost with the container. Use mode new-home, or mount your home by hand."),
    "generated_file_replaced": ("info", "A v0-generated file is replaced after a backup; rollback restores it byte for byte."),
    "generated_file_edited": ("acknowledge", "The v0-generated file holds content that the generator never writes; it survives only in the backup."),
    "environment_stale": ("acknowledge", "The snapshot of the current environment differs from the live files; the live files win."),
    "environment_converted": ("info", "A named environment becomes a native definition."),
    "tool_version_mapped": ("info", "The v0 version is not offered by v1; the version in the message applies."),
    "harness_install_false": ("info", "v0 installed nothing for this harness; no Feature is added."),
    "profile_headless_runner": ("info", "v0 used the profile only for a warning; the project stays interactive in v1."),
    "personal_override_wins": ("info", "A personal value replaces the team value of the same variable, as in v0."),
    "v0_defaults_not_carried": ("info", "v0 set default variables, editor extensions, a diagnostics sidecar and an init process; none is carried."),
    "kept_in_rolled_back": ("info", "The file was moved with its content to the folder named in the message instead of being deleted or overwritten."),
}
NOTE_FIELDS = ("code", "severity", "status", "message", "source", "path", "remediation")


def finding(code, reason, path=None, source="plan", detail=None):
    cls, rem = FINDINGS[code]
    sev, st = SEV[cls]
    f = {"code": code, "severity": sev, "status": st, "message": f"[{reason}] {code.replace('_', ' ')}" + (f": {detail}" if detail else ""), "source": source, "remediation": rem}
    if path:
        f["path"] = path
    return f


def timed(f):
    """The envelope adds the time; the plan holds none, so that the digest is stable."""
    return {**f, "observedAt": OBSERVED_AT}


def klass(f):
    return {"error": "blocker", "warning": "acknowledge", "info": "info"}[f["severity"]]


# ------------------------------------------------------------------ source reading
class Src:
    """Reads below the project root only: every component is checked with lstat, the file is opened with O_NOFOLLOW."""

    def __init__(self, root, facts):
        self.root = Path(root)
        self.facts = facts
        self.uid = facts.get("uid", 1000)
        self.findings = []
        self.sources = {}

    def kind(self, rel):
        parts0 = Path(rel).parts
        for i in range(1, len(parts0) + 1):
            inj = self.facts.get("kinds", {}).get("/".join(parts0[:i]))
            if inj:
                return inj
        if rel.startswith("/") or ".." in Path(rel).parts:
            return "outside"
        cur = self.root
        parts = Path(rel).parts
        for i, part in enumerate(parts):
            cur = cur / part
            try:
                m = os.lstat(cur).st_mode
            except FileNotFoundError:
                return "missing"
            if stat.S_ISLNK(m):
                return "symlink"
            last = i == len(parts) - 1
            if not last and not stat.S_ISDIR(m):
                return "special"
            if last:
                return "dir" if stat.S_ISDIR(m) else "file" if stat.S_ISREG(m) else "special"
        return "dir"

    def owner_ok(self, rel):
        return self.facts.get("owners", {}).get(rel, self.uid) == self.uid

    def _open(self, rel):
        fd = os.open(self.root / rel, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            return f.read()

    def read_bytes(self, rel):
        """The bytes of an optional input (None when it is absent or not safe to read); the caller reports."""
        if self.kind(rel) != "file" or not self.owner_ok(rel):
            return None
        try:
            return self._open(rel)
        except OSError:
            return None

    def read(self, rel, secret=False):
        k = self.kind(rel)
        if k == "missing":
            return None
        unreadable = rel in self.facts.get("unreadable", [])
        if k != "file" or not self.owner_ok(rel) or unreadable or self.facts.get("sizes", {}).get(rel, (self.root / rel).stat().st_size) > LIMITS["sourceFileBytes"]:
            code = {"symlink": "source_symlink", "special": "source_special_file", "dir": "source_special_file", "outside": "source_special_file"}.get(k)
            if code is None:
                code = "source_unreadable" if unreadable else "source_foreign_owner" if not self.owner_ok(rel) else "source_too_large"
            self.findings.append(finding(code, k if code != "source_too_large" else "size", rel, "v0:" + rel))
            self.sources[rel] = {"path": rel, "kind": k, "sha256": None, "digest": "unread"}
            return None
        try:
            data = self._open(rel)
        except OSError:
            self.findings.append(finding("source_unreadable", "open", rel, "v0:" + rel))
            self.sources[rel] = {"path": rel, "kind": "file", "sha256": None, "digest": "unread"}
            return None
        self.sources[rel] = {"path": rel, "kind": "file", "size": len(data),
                             **({"sha256": None, "digest": "structure:" + self._structure(rel, data)} if secret else {"sha256": sha(data)})}
        return data.decode("utf-8", "replace")

    def read_optional(self, rel, key, findings):
        """An input that the configuration names (a path): absolute, `..`, link, special file or foreign owner are reported and never read."""
        k = self.kind(rel)
        if k == "missing":
            return None
        if k != "file" or not self.owner_ok(rel):
            findings.append(finding("input_not_read", k if k != "file" else "foreign owner", key, "v0:aibox.toml"))
            return None
        try:
            data = self._open(rel)
        except OSError:
            findings.append(finding("input_not_read", "unreadable", key, "v0:aibox.toml"))
            return None
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is None or max(len(data), self.facts.get("sizes", {}).get(rel, 0)) > LIMITS["sourceFileBytes"]:
            findings.append(finding("input_not_read", "not UTF-8" if text is None else "size", key, "v0:aibox.toml"))
            return None
        self.sources[rel] = {"path": rel, "kind": "file", "size": len(data), "sha256": sha(data)}
        return data.decode("utf-8", "replace")

    @staticmethod
    def _structure(rel, data):
        text = data.decode("utf-8", "replace")
        keys = sorted(re.findall(r"^\s*([A-Za-z_][\w.\-\[\]]*)\s*=", text, re.M))
        return hashlib.sha256(canon(keys).encode()).hexdigest()[:32]


# ------------------------------------------------------------------ the shape of aibox.toml
def _trie():
    root = {}
    for r in CATALOG["rows"]:
        if r["kind"] != "cfg":
            continue
        node = root
        for tok in r["path"].replace("{group...}", "{group}").split("."):
            tok = tok.replace("[]", "")
            key = "*" if tok.startswith("{") else tok
            node = node.setdefault(key, {})
        for a in r.get("aliases") or []:
            parent = root
            for tok in r["path"].split(".")[:-1]:
                parent = parent.setdefault("*" if tok.replace("[]", "").startswith("{") else tok.replace("[]", ""), {})
            parent.setdefault(a, {})
    h = root["ai"].get("harnesses", {})
    if "enabled" in h:
        h.setdefault("enable", h["enabled"])  # v0 `#[serde(alias = "enable")]`
    status = root["customization"]["tmux"]["status"]
    if "model_providers" in status:
        status.setdefault("model-providers", status["model_providers"])  # the key that v0 itself writes
    root.setdefault("appearance", root["customization"])
    root.setdefault("process", {"packages": {}})
    root["aibox"].setdefault("name", {})
    return root


TRIE = _trie()


def unknown_keys(table, node=None, prefix=""):
    node = TRIE if node is None else node
    out = []
    for k, v in table.items():
        nxt = node.get(k) if k in node else node.get("*")
        p = f"{prefix}.{k}" if prefix else k
        if nxt is None:
            out.append(p)
            continue
        if isinstance(v, dict) and nxt:
            out += unknown_keys(v, nxt, p)
        elif isinstance(v, list) and nxt:
            for item in v:
                if isinstance(item, dict):
                    out += unknown_keys(item, nxt, p)
    return out


def _name(s):
    return s if re.fullmatch(r"[A-Za-z0-9_.\[\]/:-]{1,128}", s) else "<invalid-name>"


def get(d, path, default=None):
    for p in path.split("."):
        if not isinstance(d, dict) or p not in d:
            return default
        d = d[p]
    return d


# ------------------------------------------------------------------ effective values (v0 semantics)
def alias_value(cfg, paths, default, findings, label):
    """v0 treats a value equal to its default as not set; two set spellings that differ are a conflict (chapter 19)."""
    vals = [(p, get(cfg, p)) for p in paths if get(cfg, p) is not None and get(cfg, p) != default]
    if len({canon(v) for _, v in vals}) > 1:
        findings.append(finding("conflicting_alias", label, vals[0][0] + " | " + " | ".join(p for p, _ in vals[1:])))
    return vals[0][1] if vals else default


def harness_state(cfg, findings):
    ai = cfg.get("ai", {})
    legacy = ai.get("providers", [])
    raw = ai.get("harnesses")
    if raw is not None and legacy and raw != legacy:
        findings.append(finding("conflicting_alias", "harness list", "ai.harnesses | ai.providers"))
    if raw is None and "ai" not in cfg:
        raw = ["claude"]
    elif raw is None:
        raw = list(legacy)
    harnesses, detail = [], {}
    for e in raw:
        if isinstance(e, str):
            h = {"openai": "codex"}.get(e, e)
            if h not in harnesses:
                harnesses.append(h)
        elif isinstance(e, dict):
            h = {"openai": "codex"}.get(e.get("harness"), e.get("harness"))
            en = e.get("enabled", e.get("enable")) or False
            detail[h] = {"enabled": en, "install": bool(e.get("install", False)), "version": e.get("version") or None}
            if en and h not in harnesses:
                harnesses.append(h)
    for k, v in (ai.get("harness") or {}).items():
        h = {"openai": "codex"}.get(k, k)
        d = detail.setdefault(h, {})
        for f in ("enabled", "install", "version"):
            if f in v:
                d[f] = v[f]
        d.setdefault("install", False)
        if v.get("enabled") is True and h not in harnesses:
            harnesses.append(h)
        elif v.get("enabled") is False and h in harnesses:
            harnesses.remove(h)
        elif v.get("enabled") is None and h not in harnesses and (v.get("install") is not None or v.get("version")):
            harnesses.append(h)
    order = [{"openai": "codex"}.get(h, h) for h in ai.get("harness_order", [])]
    if len(harnesses) > 1 and order:
        ordered = [h for h in order if h in harnesses]
        for h in [x for x, _ in K.HARNESSES]:
            if h in harnesses and h not in ordered:
                ordered.append(h)
        harnesses = ordered
    return harnesses, detail, order


def resolve(cfg, lock, findings):
    """The effective v0 configuration after the v0 loader: aliases, legacy sections, local-free."""
    e = {}
    e["name"] = alias_value(cfg, ["aibox.project_name", "aibox.name", "metadata.name", "metadata.project_name"], "", findings, "project name") or get(cfg, "container.name", "aibox")
    e["user"] = get(cfg, "container.user", "aibox")
    e["hostname"] = get(cfg, "container.hostname", "aibox")
    e["env"] = dict(get(cfg, "container.environment", {}) or {})
    e["volumes"] = list(get(cfg, "container.extra_volumes", []) or [])
    e["keepalive"] = bool(alias_value(cfg, ["container.lifecycle.keepalive", "container.keepalive"], False, findings, "keepalive"))
    e["post_create"] = alias_value(cfg, ["container.lifecycle.post_create_command", "container.post_create_command"], None, findings, "post create command")
    e["paths"] = {"devcontainer_json": get(cfg, "container.paths.devcontainer_json", ".devcontainer/devcontainer.json"),
                  "dockerfile": get(cfg, "container.paths.dockerfile", ".devcontainer/Dockerfile"),
                  "docker_compose_override": get(cfg, "container.paths.docker_compose_override", ".devcontainer/docker-compose.override.yml"),
                  "dockerfile_local": get(cfg, "container.paths.dockerfile_local", ".devcontainer/Dockerfile.local"),
                  "local_env": get(cfg, "container.paths.local_env", ".aibox-local.env")}
    e["thresholds"] = {k: v for k, v in (get(cfg, "container.resource_thresholds", {}) or {}).items()}
    cust_paths = [p for p in ("customization", "appearance") if p in cfg]
    if len(cust_paths) == 2 and cfg["customization"] != cfg["appearance"]:
        findings.append(finding("conflicting_alias", "customization", "customization | appearance"))
    e["customization"] = copy.deepcopy(cfg[cust_paths[0]]) if cust_paths else {}
    e["harnesses"], e["harness_detail"], e["harness_order"] = harness_state(cfg, findings)
    a1, a2 = get(cfg, "audio", {}) or {}, get(cfg, "container.audio", {}) or {}
    d = {"enabled": False, "backend": "pulseaudio", "install": True, "pulse_server": "tcp:host.docker.internal:4714"}
    s1, s2 = {**d, **a1}, {**d, **a2}
    if s1 != d and s2 != d and s1 != s2:
        findings.append(finding("conflicting_alias", "audio", "audio | container.audio"))
    e["audio"] = s1 if s1 != d else s2
    mcp = [("mcp.servers", get(cfg, "mcp.servers", []) or []), ("ai.mcp.servers", get(cfg, "ai.mcp.servers", []) or [])]
    sets = [(p, v) for p, v in mcp if v]
    if len(sets) == 2 and sets[0][1] != sets[1][1]:
        findings.append(finding("conflicting_alias", "mcp servers", "mcp.servers | ai.mcp.servers"))
    e["mcp_servers"] = sets[0][1] if sets else []
    base = [get(cfg, p) for p in ("aibox.version", "image.version", "container.image.version") if get(cfg, p) not in (None, "latest")]
    if len(set(base)) > 1:
        findings.append(finding("conflicting_alias", "image version", "aibox.version | image.version | container.image.version"))
    e["image_version"] = base[0] if base else "latest"
    e["addons"] = copy.deepcopy(cfg.get("addons", {}))
    e["latex"] = copy.deepcopy(cfg.get("latex", {}))
    e["cfg"] = cfg
    return e


def present_ids(cfg, local):
    """The ids of the CFG rows whose path is set in the files (arrays and dynamic maps expanded to the row path)."""
    out = set()

    def walk(node, toks):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, toks + [k])
            if not node and toks:
                out.add(toks)
        else:
            out.add(toks)
    flat = set()

    def collect(node, toks):
        if isinstance(node, dict):
            flat.add(tuple(toks))
            for k, v in node.items():
                collect(v, toks + [k])
        elif isinstance(node, list) and any(isinstance(x, dict) for x in node):
            flat.add(tuple(toks))
            for x in node:
                if isinstance(x, dict):
                    collect(x, toks + ["[]"])
        else:
            flat.add(tuple(toks))
    collect(cfg, [])
    collect({"local": local}, [])
    rows = [r for r in CATALOG["rows"] if r["kind"] == "cfg"]
    pats = []
    for r in rows:
        toks = []
        for t in r["path"].replace("{group...}", "{group}").split("."):
            if t.endswith("[]"):
                toks += [t[:-2], "[]"]
            else:
                toks.append(t)
        paths = [toks] + [toks[:-1] + [a] for a in (r.get("aliases") or [])]
        for pt in paths:
            pats.append((r["id"], pt))
    alias = {"appearance": "customization"}
    ids = set()
    for fl in flat:
        fl = [alias.get(fl[0], fl[0])] + list(fl[1:]) if fl else fl
        for rid, pt in pats:
            if len(pt) <= len(fl) and all(p == f or p.startswith("{") for p, f in zip(pt, fl)):
                if len(pt) == len(fl) or (rid.endswith("{enabled|version}") and pt[-1].startswith("{")):
                    ids.add(rid)
                elif len(pt) < len(fl) and pt[-1].startswith("{") and "customization" in rid:
                    ids.add(rid)
    return ids


# ------------------------------------------------------------------ conversion
def pick_version(v, enum):
    """A v0 version names a release line ("3.13"); it selects the highest Feature version that equals it or starts with it."""
    hit = [x for x in enum if x == v or x.startswith(v + ".")]
    return max(hit, key=lambda x: [int(t) if t.isdigit() else 0 for t in re.split(r"[.]", x)]) if hit else None


def tool_effective(e, lock, findings, owned):
    """Feature selection of the tool rows: (ref -> options), the version choices and the notes."""
    addons = K.parse_addons()
    rows = {r["id"]: r for r in CATALOG["rows"] if r["kind"] == "addon"}
    sel = {}
    for name, sect in (e["addons"] or {}).items():
        sel[{"ai-openai": "ai-codex"}.get(name, name)] = sect
    for h in e["harnesses"]:
        if h in ("cursor", "mistral"):
            continue
        d = e["harness_detail"].get(h)
        if d is not None and not d.get("install"):
            findings.append(finding("harness_install_false", "v0 installs nothing for this harness", _name(f"ai.harnesses.{h}.install"), "v0:aibox.toml"))
            continue
        a = sel.setdefault(f"ai-{h}", {})
        if d and d.get("version"):
            a.setdefault("tools", {}).setdefault({"continue": "cn"}.get(h, h), {"version": d["version"]})
    if e["audio"]["enabled"] and e["audio"]["install"]:
        sel.setdefault("audio-voice", {})
    queue = list(sel)
    while queue:
        n = queue.pop(0)
        for r in addons.get(n, {}).get("requires", []):
            if r not in sel:
                sel[r] = {}
                queue.append(r)
    for n, sect in list(sel.items()):  # nested group tables [addons.<lang>.<group>]
        for g, gs in list((sect or {}).items()):
            if g == "tools" or not isinstance(gs, dict):
                continue
            tgt = (addons.get(n, {}).get("groups") or {}).get(g)
            if tgt:
                t = sel.setdefault(tgt, {})
                for tn, te in (gs.get("tools") or {}).items():
                    t.setdefault("tools", {}).setdefault(tn, te)
    features, notes = {}, []
    for n in sorted(sel):
        if n not in addons:
            findings.append(finding("unknown_key", "unknown addon", _name("addons." + n), "v0:aibox.toml"))
            continue
        tools = (sel[n] or {}).get("tools", {}) or {}
        for tn in tools:
            if tn not in {t[0] for t in addons[n]["tools"]}:
                findings.append(finding("unknown_key", "unknown tool", _name(f"addons.{n}.tools.{tn}"), "v0:aibox.toml"))
        for tool, de, dv, sv in addons[n]["tools"]:
            ent = tools.get(tool, {})
            if ent.get("enabled") is False or (not de and ent.get("enabled") is not True and tool not in tools):
                continue
            row = rows[f"ADDON:{n}/{tool}"]
            if owned is not None:
                owned.append(row["id"])
            if row["disposition"] == "dropped":
                findings.append(finding("tool_removed", "owner decision", row["id"], "v1:tool-catalog@v1"))
                continue
            ref = row["featureRef"]
            opts = features.setdefault(ref, dict(row["fixedOptions"]))
            if row.get("compat") in ("COMPAT-ATOMIC", "COMPAT-GO-GROUP", "COMPAT-SUPPLY-CHAIN") and any(t.get("enabled") is False for t in tools.values()):
                findings.append(finding("tool_group_atomic", row["compat"], row["id"], "v1:tool-catalog@v1"))
            explicit = ent.get("version")
            lockv = (lock or {}).get("addons", {}).get("tools", {}).get(tool)
            if row["versionEnum"]:
                want = explicit or lockv
                if want:
                    new, old = pick_line(want, row["versionEnum"], row["versionDefault"])
                    opts["version"] = new
                    if old is not None:
                        findings.append(finding("tool_version_mapped", "not offered by v1", row["id"], "v1:tool-catalog@v1", f"{clean_text(str(old))} -> {clean_text(new)}"))
            elif explicit and explicit != row["fixedOptions"].get("version"):
                findings.append(finding("tool_version_mapped", "no version option", row["id"], "v1:tool-catalog@v1", f"{clean_text(str(explicit))} -> fixed by the Feature"))
    return features, sel


def workspace_section(e, findings):
    c = copy.deepcopy(e["customization"])
    ws = {}
    th = c.get("theme")
    derived = set()
    if th is not None:
        concrete = THEME_ROWS.get(th)
        if concrete:
            ws["theme"] = concrete["theme"]
            if concrete["mode"]:
                ws["mode"] = concrete["mode"]
                derived.add("mode")
            if concrete["variant"]:
                ws["variant"] = concrete["variant"]
                derived.add("variant")
        else:
            ws["theme"] = "vs-code" if th == "vscode" else th
    for k in ("mode", "variant", "emphasis", "emphasis_overrides", "layout", "prompt", "tmux"):
        if k in c and k not in derived:
            ws[k] = copy.deepcopy(c[k])
    if ws.get("prompt") == "pastel-powerline":
        ws["prompt"] = "powerline-pastel"
    tm = ws.get("tmux", {})
    st = (tm.get("status") or {}).get("mode")
    if st in ("powerline", "enabled", "shell", "sidecar", "native"):
        tm["status"]["mode"] = "extended"
    elif st == "hidden":
        tm["status"]["mode"] = "disabled"
    stt = tm.get("status")
    if isinstance(stt, dict) and "model-providers" in stt:
        stt.setdefault("model_providers", stt.pop("model-providers"))
    if "session_name" in tm and not tm["session_name"]:
        del tm["session_name"]
    return ws


TEMPLATE = REPO / "templates/src/minimal"
DIGEST_EXCLUDED = ["planId", "confirmation.digest"]  # the only members that the digest leaves out; the plan holds no time value
GITIGNORE_V0_LINES = [".devcontainer/Dockerfile", ".devcontainer/devcontainer.json"]
V0_HOME_ENTRIES = [(".ssh", True), (".vim", False), (".config", False), (".cache", False), (".inputrc", False), (".local", False), (".tmux", False)]
HARNESS_DIRS = {"claude": ".claude", "codex": ".codex", "gemini": ".gemini", "aider": ".aider", "continue": ".continue", "cursor": ".cursor", "copilot": ".copilot", "opencode": ".opencode", "hermes": ".hermes", "tau": ".tau"}


def template_file(rel):
    p = TEMPLATE / ".devcontainer" / rel
    return p.read_text(), ("0755" if os.access(p, os.X_OK) and (p.stat().st_mode & 0o111) else "0644")


def clean_text(s, n=40):
    return s if re.fullmatch(r"[A-Za-z0-9._+-]{1,%d}" % n, s) else "<unrepresentable>"


def compose_project(name):
    """v0 sanitize_compose_project_name: lower-case alphanumerics, runs of anything else become one hyphen, trimmed; empty gives `aibox`."""
    out = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")
    return out or "aibox"


def conv_interp(s):
    """Compose interpolation to Dev Container variables: `${VAR}` and `$VAR` become `${localEnv:VAR}`, `$$` a literal `$`; any other form is None."""
    if "$" not in s:
        return s
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c != "$":
            out.append(c)
            i += 1
            continue
        m = re.match(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", s[i:])
        m2 = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*)", s[i:])
        if s[i:i + 2] == "$$":
            out.append("$")
            i += 2
        elif m:
            out.append("${localEnv:%s}" % m.group(1))
            i += m.end()
        elif m2:
            out.append("${localEnv:%s}" % m2.group(1))
            i += m2.end()
        else:
            return None
    return "".join(out)


def pick_line(v, enum, default):
    """The v1 value for a v0 version: the exact line, else the highest of the same major, else the v1 default; `latest` is the default."""
    s = str(v).strip()
    if s in ("latest", ""):
        return default, "latest"
    stripped = s[1:] if s[:1] in "vV" and s[1:2].isdigit() else s
    hit = pick_version(stripped, enum)
    if hit:
        return hit, None if stripped == s else s
    line = pick_version(".".join(stripped.split(".")[:2]), enum) if stripped.count(".") >= 2 else None
    if line:
        return line, s
    major = stripped.split(".")[0]
    same = [x for x in enum if x.split(".")[0] == major]
    if same:
        return max(same, key=lambda x: [int(t) if t.isdigit() else 0 for t in x.split(".")]), s
    return default, s


def gitignored(gi, rel):
    """Does a .gitignore of simple patterns (names, globs, anchored paths, directory suffix) ignore the file `rel`? Negations and nested ignore files are not modelled."""
    import fnmatch
    hit = False
    for line in gi.splitlines():
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        neg = t.startswith("!")
        t = t.lstrip("!").rstrip("/")
        anchored = t.startswith("/") or "/" in t
        pat = t.lstrip("/")
        ok = fnmatch.fnmatchcase(rel, pat) if anchored else any(fnmatch.fnmatchcase(part, pat) for part in rel.split("/"))
        ok = ok or (anchored and fnmatch.fnmatchcase(rel, pat + "/*"))
        if ok:
            hit = not neg
    return hit


def mcp_entries(servers, findings, label, prefix=""):
    """Managed entries: the names of the environment variables only; a literal value, or any argument that looks like a credential, is never written."""
    entries, bad = [], False
    for s in servers:
        nm = str(s.get("name", ""))
        ent = {"name": nm, "command": s.get("command", "")}
        if s.get("args"):
            ent["args"] = list(s["args"])
        if SECRET_VALUE.search(canon([ent["command"], ent.get("args", [])])):
            findings.append(finding("secret_not_written", "mcp command or arguments", _name(f"{prefix}mcp.servers.{nm}"), "v0:aibox.toml"))
            continue
        env = s.get("env") or {}
        names = sorted(env)
        if names:
            ent["envPassthrough"] = names
        if any(str(v) not in ("$" + k, "${" + k + "}") for k, v in env.items() if v not in (None, "")):
            findings.append(finding("mcp_env_value_manual", "literal value", _name(f"{prefix}mcp.servers.{nm}.env"), "v0:aibox.toml"))
        if len(names) > 32 or not all(re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", n) for n in names):
            findings.append(finding("managed_entries_invalid", "env names", label))
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", nm) or not ent["command"] or len(ent["command"]) > 512 or len(ent.get("args", [])) > 64:
            findings.append(finding("managed_entries_invalid", "entry", label))
        entries.append(ent)
    if len(entries) > LIMITS["managedEntries"]:
        findings.append(finding("managed_entries_invalid", "count", label))
    return {"schemaVersion": "aibox.managed-entries/v1", "owner": "migration", "mcpServers": sorted(entries, key=lambda x: x["name"])}


def file_mode(p):
    """The export manifest records whether a file is executable, not the umask-dependent bits."""
    return "0755" if p.stat().st_mode & 0o111 else "0644"


def home_path(user):
    return "/root" if user == "root" else f"/home/{user}"


def convert_volume(v, project, findings, label):
    """A v0 extra volume to a mount string, or None (a manual finding): bind, named volume `<project>_<name>`, `${VAR}` to `${localEnv:VAR}`."""
    if not isinstance(v, dict) or not isinstance(v.get("source"), str) or not isinstance(v.get("target"), str):
        findings.append(finding("volume_manual", "not a source/target pair", label, "v0:aibox.toml"))
        return None
    src, tgt = conv_interp(v["source"]), conv_interp(v["target"])
    if src is None or tgt is None or "," in src + tgt or SECRET_VALUE.search(v["source"] + v["target"]):
        findings.append(finding("volume_manual", "interpolation or characters without an equivalent", label, "v0:aibox.toml"))
        return None
    ro = ",readonly" if v.get("read_only") else ""
    if src.startswith("~"):
        return f"source=${{localEnv:HOME}}{src[1:]},target={tgt},type=bind{ro}"
    if src.startswith("/") or src.startswith("${localEnv:"):
        return f"source={src},target={tgt},type=bind{ro}"
    if src.startswith("./") or src.startswith("../") or src in (".", ".."):
        rel = src[2:] if src.startswith("./") else src
        return f"source=${{localWorkspaceFolder}}/.devcontainer/{rel},target={tgt},type=bind{ro}"
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", src):
        return f"source={project}_{src},target={tgt},type=volume{ro}"
    findings.append(finding("volume_manual", "source form unknown", label, "v0:aibox.toml"))
    return None


def definition(e, features, ws, decisions, findings, env_name=None, ctx=None):
    ctx = ctx or {}
    lab = f"env.{env_name}." if env_name else ""
    root_user = e["user"] == "root"
    user = "aibox" if root_user else e["user"]
    d = {"name": e["name"] if not SECRET_VALUE.search(str(e["name"])) else "migrated-project",
         "build": {"dockerfile": "../../Dockerfile" if env_name else "Dockerfile", "context": "../.." if env_name else ".", "args": {"HARNESS": "none", "USERNAME": user}},
         "containerUser": user, "remoteUser": user, "workspaceFolder": "/workspace", "workspaceMount": "source=${localWorkspaceFolder},target=/workspace,type=bind"}
    home = home_path(user)
    mode = decisions["home"]["mode"]
    if mode == "retain" and not root_user:
        mounts = [f"source=${{localWorkspaceFolder}}/{ctx['homeDir']}/{ent},target={home}/{ent},type=bind" + (",readonly" if ro else "") for ent, ro in ctx.get("homeMounts", [])]
    elif mode == "new-home" and not root_user:
        mounts = [f"source=aibox-home-${{devcontainerId}},target={home},type=volume"]
    else:
        mounts = []
    project = compose_project(e["cfg"].get("container", {}).get("name", "aibox")) if isinstance(e.get("cfg"), dict) else "aibox"
    for i, v in enumerate(e["volumes"]):
        m = convert_volume(v, project, findings, _name(f"{lab}container.extra_volumes[{i}]"))
        if m:
            mounts.append(m)
    a = e["audio"]
    run = []
    if e["hostname"] and e["hostname"] != "aibox" or e["hostname"] == "aibox" and ctx.get("hostnameExplicit"):
        run.append(f"--hostname={e['hostname']}")
    if ctx.get("localEnv"):
        run.append(f"--env-file=${{localWorkspaceFolder}}/{ctx['localEnv']}")
    cenv = {}
    for k, v in e["env"].items():
        if not isinstance(v, str) or not SAFE_ENV.fullmatch(k):
            findings.append(finding("env_interpolation_manual", "not a string value or name", _name(f"{lab}container.environment.{k}"), "v0:aibox.toml"))
        elif is_secret(k, v):
            findings.append(finding("secret_not_written", "environment value", _name(f"{lab}container.environment.{k}"), "v0:aibox.toml"))
        elif k in ctx.get("localEnvNames", ()):
            findings.append(finding("personal_override_wins", "same variable in the private overlay", _name(f"{lab}container.environment.{k}"), "v0:.aibox-local.toml"))
        elif (c := conv_interp(v)) is None:
            findings.append(finding("env_interpolation_manual", "interpolation form", _name(f"{lab}container.environment.{k}"), "v0:aibox.toml"))
        else:
            cenv[k] = c
    ports = {}
    if a["enabled"]:
        cenv["PULSE_SERVER"] = a["pulse_server"]
        cenv["AUDIODRIVER"] = "pulseaudio"
        mounts.append("source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly")
        if re.fullmatch(r"tcp:[^:]+:(\d+)", a["pulse_server"]):
            ports[a["pulse_server"].rsplit(":", 1)[1]] = {"onAutoForward": "ignore"}
    d["mounts"] = mounts
    fe = {ref: features[ref] for ref in sorted(features)}
    for u in UX_FEATURES:
        opts = {}
        if u == "workspace/terminal" and env_name:
            opts["configPath"] = f"/workspace/.devcontainer/environments/{env_name}/devcontainer.json"
        fe[f"{REGISTRY}/{u}:1"] = opts
    if a["enabled"]:
        if a["install"]:
            fe[f"{REGISTRY}/audio/voice:1"] = {}
        fe[f"{REGISTRY}/audio/diagnostics:1"] = {}
    if decisions.get("processkitFeature"):
        fe[decisions["processkitFeature"]] = {}
    d["features"] = dict(sorted(fe.items()))
    if cenv:
        d["containerEnv"] = dict(sorted(cenv.items()))
    if run:
        d["runArgs"] = run
    pc = e["post_create"]
    if pc is not None:
        if isinstance(pc, str) and SECRET_VALUE.search(pc):
            findings.append(finding("secret_not_written", "post create command", _name(f"{lab}container.lifecycle.post_create_command"), "v0:aibox.toml"))
        else:
            d["postCreateCommand"] = pc
    if e["keepalive"]:
        d["postStartCommand"] = {"keepalive": "nohup bash -c 'while true; do nslookup example.com > /dev/null 2>&1; sleep 120; done' > /dev/null 2>&1 &"}
    if ports:
        d["portsAttributes"] = ports
    aib = {"schemaVersion": "1"}
    if ws:
        aib["workspace"] = ws
    if e["harnesses"] or e["harness_order"]:
        launch = {h: {"enabled": True} for h in e["harnesses"] if h not in ("cursor", "mistral")}
        for h, det in e["harness_detail"].items():
            if det.get("enabled") is False:
                launch[h] = {"enabled": False}
        hs = {"order": [h for h in e["harnesses"] if h != "mistral"]}
        if launch:
            hs["launch"] = dict(sorted(launch.items()))
        aib["harnesses"] = hs
    lx = {k: v for k, v in e["latex"].items() if k in ("cache_dir", "documents", "engine", "options")}
    pv = (e["latex"].get("preview") or {}).get("document")
    if pv:
        lx["preview"] = {"document": pv}
    if lx:
        aib["latex"] = lx
    if e["thresholds"]:
        aib["diagnostics"] = {k: v for k, v in e["thresholds"].items() if v is not None}
    d["customizations"] = {"aibox": aib}
    for er in list(CUSTOM_V.iter_errors(aib))[:8]:
        if list(er.path)[:1] != ["workspace"]:  # validate_ws reports the workspace
            findings.append(finding("invalid_value", "schema", _name(lab + ".".join(str(x) for x in er.path)), "v0:aibox.toml"))
    return d


def is_secret(name, value):
    if isinstance(value, str) and re.fullmatch(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?", value):
        return False  # a reference to a variable of the host, not a value
    return bool(value) and bool(SECRET_NAME.search(name) or (isinstance(value, str) and SECRET_VALUE.search(value)))


# ------------------------------------------------------------------ the plan
def load_decisions(raw, findings):
    d = {"home": {"mode": "retain"}, "processkitFeature": None}
    if raw is None:
        return d
    try:
        j = json.loads(raw)
    except ValueError:
        findings.append(finding("decisions_invalid", "json", "decisions"))
        return d
    ok = isinstance(j, dict) and j.get("schemaVersion") == "aibox.migration-decisions/v1" and set(j) <= {"schemaVersion", "home", "processkitFeature"}
    h = j.get("home", {}) if ok else {}
    ok = ok and isinstance(h, dict) and set(h) <= {"mode"} and h.get("mode", "retain") in ("retain", "new-home")
    pk = j.get("processkitFeature") if ok else None
    ok = ok and (pk is None or bool(re.fullmatch(r"[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+([:@][A-Za-z0-9._:-]+)?", pk)))
    if not ok:
        findings.append(finding("decisions_invalid", "schema", "decisions"))
        return d
    d["home"] = {"mode": h.get("mode", "retain")}
    d["processkitFeature"] = pk
    return d


def jsonc_load(text):
    return json.loads("\n".join(l for l in text.splitlines() if not l.lstrip().startswith("//")))


def snapshot_config(src, name, findings):
    rel = f".aibox-env/{name}/aibox.toml"
    text = src.read(rel)
    if text is None:
        return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as ex:
        findings.append(finding("source_unparsable", "toml", f"{rel}:{toml_error_line(ex, text)}", "v0:" + rel))
        return None


def parse_lock(src, findings):
    text = src.read("aibox.lock")
    if text is None:
        return None
    try:
        lock = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        findings.append(finding("source_unparsable", "toml", "aibox.lock", "v0:aibox.lock"))
        return None
    if "aibox" not in lock and {"source", "version"} <= set(lock):
        lock = {"aibox": {"cli_version": ""}, "processkit": dict(lock)}
    return lock


SHADOW_PATHS = (".config/starship.toml", ".config/yazi", ".config/tmux/tmux.conf", ".config/lnav/config.json")


def home_scan(src, home_dir, lock, findings):
    """The v0 home without walking it: the top-level names, the files that the lock lists as generated (looked at one by one, links never followed)
    and the kind of every entry that v0 could mount (runtime_home.rs)."""
    info = {"present": False, "entries": [], "sensitive": [], "shadow": [], "generated": [], "cand": {}}
    if src.kind(home_dir) != "dir":
        return info
    info["present"] = True
    info["entries"] = sorted(os.listdir(src.root / home_dir))
    gen = ((lock or {}).get("runtime_home") or {}).get("files", {}) or {}
    for rel in sorted(gen):
        if src.kind(f"{home_dir}/{rel}") == "file":
            same = "sha256:" + gen[rel] == sha(src._open(f"{home_dir}/{rel}"))
            info["generated"].append({"path": rel, "state": "unmodified" if same else "modified"})
    info["sensitive"] = [x for x in (".ssh", ".claude.json", ".claude", ".codex", ".gemini") if x in info["entries"]]
    for g in info["generated"]:
        if any(g["path"] == s or g["path"].startswith(s + "/") for s in SHADOW_PATHS):
            info["shadow"].append(g["path"])
    info["shadow"] = sorted(set(info["shadow"]))
    cands = [x for x, _ in V0_HOME_ENTRIES] + list(HARNESS_DIRS.values()) + [".claude.json", ".asoundrc", ".cargo/registry", ".cargo/git"]
    info["cand"] = {c: src.kind(f"{home_dir}/{c}") for c in cands}
    return info


def bounded_walk(src, rel, findings, limit):
    """The regular files below a directory of the project, without following links: [(relative path, bytes)]; links and special files become findings."""
    out = []
    stack = [rel]
    while stack:
        cur = stack.pop()
        try:
            names = sorted(os.listdir(src.root / cur))
        except OSError:
            findings.append(finding("input_not_read", "directory not listable", cur, "v0:" + cur))
            continue
        for n in names:
            r = f"{cur}/{n}"
            k = src.kind(r)
            if k == "dir":
                stack.append(r)
            elif k == "file" and src.owner_ok(r):
                if len(out) == limit:
                    findings.append(finding("plan_too_large", "snapshot files", rel, "v0:" + rel))
                    return sorted(out)
                out.append(r)
            else:
                findings.append(finding("input_not_read", "link, special file or foreign owner", r, "v0:" + rel))
    return sorted(out)


def validate_ws(ws, findings, label):
    for er in list(CUSTOM_V.iter_errors({"schemaVersion": "1", "workspace": ws}))[:8]:
        findings.append(finding("invalid_value", "schema", _name(label + "customization." + ".".join(str(x) for x in list(er.path)[1:])), "v0:aibox.toml"))


def home_mounts(e, sel, info, findings, home_dir):
    """The entries that v0 mounted for this configuration (runtime_home.rs), as `{entry, readOnly}`; only entries that exist and are not links."""
    want = list(V0_HOME_ENTRIES)
    want += [(HARNESS_DIRS[h], False) for h in e["harnesses"] if h in HARNESS_DIRS]
    if "claude" in e["harnesses"]:
        want.append((".claude.json", False))
    if e["audio"]["enabled"]:
        want.append((".asoundrc", False))
    if "rust" in sel:
        want += [(".cargo/registry", False), (".cargo/git", False)]
    out, seen = [], set()
    for ent, ro in want:
        if ent in seen:
            continue
        seen.add(ent)
        k = info["cand"].get(ent)
        if k in ("file", "dir"):
            out.append((ent, ro))
        elif k in ("symlink", "special", "outside"):
            findings.append(finding("input_not_read", "home entry is a link or special file; not mounted", f"{home_dir}/{ent}", "v0:" + home_dir))
    return out


def plan_root(state, planid):
    """The project root of a recorded plan, from its manifest."""
    return json.loads((Path(state) / "migrations" / planid / "manifest.json").read_text())["source"]["root"]


def foreign_open(state, planid, root):
    base = Path(state) / "migrations" if state else None
    return [d.name for d in sorted(base.glob("mg-*")) if d.name != planid and (d / "manifest.json").is_file() and plan_root(state, d.name) == root and journal_state(state, d.name) in ("in_progress", "rolling_back", "damaged")] if base and base.is_dir() else []


def plan(root, case, state=None):
    """The plan of `aibox migrate preview`: returns {"plan": {...}} or {"error": {...}}. In place only; `state` (read only) shows an open journal of another plan."""
    facts = case.get("facts", {})
    src = Src(root, facts)
    findings = src.findings
    display = case.get("root", "/ROOT")
    decisions = load_decisions(case.get("decisions"), findings)
    toml_text = src.read("aibox.toml")
    if toml_text is None and "aibox.toml" not in src.sources:
        return {"error": {"code": "not_a_v0_project", "category": "invalid_input", "message": "The project root has no aibox.toml.", "retryable": False, "nextAction": "edit_configuration"}}
    cfg = {}
    if toml_text is not None:
        try:
            cfg = tomllib.loads(toml_text)
        except tomllib.TOMLDecodeError as ex:
            findings.append(finding("source_unparsable", "toml", f"aibox.toml:{toml_error_line(ex, toml_text)}", "v0:aibox.toml"))
    lock = parse_lock(src, findings)
    pinned = (lock or {}).get("aibox", {}).get("cli_version")
    legacy_ver = src.read(".aibox-version")
    if not pinned and legacy_ver:
        pinned = legacy_ver.strip()
    local_text = src.read(".aibox-local.toml", secret=True)
    local = {}
    if local_text is not None:
        try:
            local = tomllib.loads(local_text)
        except tomllib.TOMLDecodeError:
            findings.append(finding("source_unparsable", "toml", ".aibox-local.toml", "v0:.aibox-local.toml"))
    if pinned and not pinned.startswith(SUPPORTED_V0 + "."):
        return {"error": {"code": "unsupported_v0_version", "category": "incompatible", "message": "The project is not on the v0 line 0.35.", "retryable": False, "nextAction": "read_guide"}}
    if not pinned:
        findings.append(finding("v0_version_unknown", "no lock", "aibox.lock", "v0:aibox.lock"))
    for k in unknown_keys(cfg):
        findings.append(finding("unknown_key", "not in v0", _name(k), "v0:aibox.toml"))
    allowed_local = {"container": {"environment", "extra_volumes"}, "mcp": {"servers", "gateway", "permissions"}}
    for k, v in local.items():
        if k not in allowed_local:
            findings.append(finding("unknown_key", "not in v0", _name(".aibox-local.toml:" + k), "v0:.aibox-local.toml"))
        elif isinstance(v, dict):
            for kk in v:
                if kk not in allowed_local[k]:
                    findings.append(finding("unknown_key", "not in v0", _name(f".aibox-local.toml:{k}.{kk}"), "v0:.aibox-local.toml"))
    e = resolve(cfg, lock, findings)
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", str(e["user"])):
        findings.append(finding("invalid_value", "user name", "container.user", "v0:aibox.toml"))
    ws = workspace_section(e, findings)
    validate_ws(ws, findings, "")
    for p in ("devcontainer_json", "dockerfile"):
        want = {"devcontainer_json": ".devcontainer/devcontainer.json", "dockerfile": ".devcontainer/Dockerfile"}[p]
        if e["paths"][p] != want:
            findings.append(finding("unsupported_output_path", p, "container.paths." + p, "v0:aibox.toml"))
    # personal overlay: the private env file is referenced, never copied
    local_env, lenv = None, (local.get("container") or {}).get("environment") or {}
    if lenv:
        lrel = e["paths"]["local_env"]
        k = src.kind(lrel)
        gi = src.read(".gitignore") or ""
        if k != "file":
            findings.append(finding("local_env_not_ignored" if k == "missing" else "input_not_read", "missing" if k == "missing" else k, "container.paths.local_env", "v0:.aibox-local.toml"))
        elif not gitignored(gi, lrel):
            findings.append(finding("local_env_not_ignored", "not ignored", lrel, "v0:.aibox-local.toml"))
        else:
            local_env = lrel
            src.sources[lrel] = {"path": lrel, "kind": "file", "sha256": None, "digest": "structure:" + hashlib.sha256(canon(sorted(lenv)).encode()).hexdigest()[:32]}
    touched = []
    features, sel = tool_effective(e, lock, findings, touched)
    ai = cfg.get("ai", {})
    report = []
    for code, cond, path in (
        ("authority_request", any(get(cfg, p) is not None for p in ("ai.execution", "mcp.permissions", "ai.mcp.permissions", "security.acknowledge_seccomp_unconfined")) or any("execution" in (v or {}) for v in (ai.get("harness") or {}).values()), "ai.execution / mcp.permissions / security"),
        ("gateway_manual", any(get(cfg, p) is not None for p in ("mcp.gateway", "ai.mcp.gateway")), "mcp.gateway"),
        ("processkit_recommendation", any(k in cfg for k in ("processkit", "context", "skills", "agents", "process")) or "agents" in ai or (lock or {}).get("processkit"), "processkit"),
        ("latex_preview_manual", bool((e["latex"].get("preview") or {}).keys() - {"document"}), "latex.preview"),
        ("credential_helper_manual", get(cfg, "integrations.github.credential_helper") is not None, "integrations.github.credential_helper"),
        ("purge_not_carried", get(cfg, "apply.purge_disabled_harness_state") is True or get(cfg, "apply.preserve_disabled_harness_state") is False, "apply"),
        ("harness_mistral_manual", "mistral" in e["harnesses"] or "mistral" in (ai.get("harness") or {}) or any(isinstance(x, dict) and x.get("harness") == "mistral" for x in ai.get("harnesses", [])), "ai.harnesses"),
        ("profile_headless_runner", get(cfg, "aibox.profile") == "headless-runner", "aibox.profile"),
        ("root_user_manual", e["user"] == "root", "container.user"),
        ("v0_defaults_not_carried", True, "container")):
        if cond:
            report.append(finding(code, "v0 value reported", path, "v0:aibox.toml"))
    cpath = e["paths"]["docker_compose_override"]
    kk = src.kind(cpath)
    if kk == "file":
        report.append(finding("compose_override_manual", "file present", "container.paths.docker_compose_override", "v0:" + cpath))
    elif kk != "missing":
        report.append(finding("input_not_read", kk, "container.paths.docker_compose_override", "v0:aibox.toml"))
    local_mounts = (local.get("container") or {}).get("extra_volumes") or []
    if local_mounts:
        report.append(finding("local_mounts_manual", "personal mounts", ".aibox-local.toml", "v0:.aibox-local.toml"))
    local_servers = (local.get("mcp") or {}).get("servers") or []
    if local_servers:
        report.append(finding("local_mcp_manual", "personal servers", ".aibox-local.toml", "v0:.aibox-local.toml"))
    findings.extend(report)
    # home (retained in place, or a new empty one)
    home_dir = ".aibox-home" if src.kind(".aibox-home") != "missing" or src.kind(".root") == "missing" else ".root"
    hk = src.kind(home_dir)
    if hk in ("symlink", "special", "file", "outside"):
        findings.append(finding("home_unsafe", hk, home_dir, "v0:" + home_dir))
        hscan = {"present": False, "entries": [], "sensitive": [], "shadow": [], "generated": [], "cand": {}}
    else:
        hscan = home_scan(src, home_dir, lock, findings)
    retain = decisions["home"]["mode"] == "retain"
    if retain and hk == "missing":
        findings.append(finding("home_not_found", "no home below the project", home_dir, "v0:" + home_dir))
    if retain and hscan["sensitive"]:
        findings.append(finding("home_credentials_retained", "personal state", home_dir, "v0:" + home_dir))
    if retain:
        for sp in hscan["shadow"]:
            if any(g["path"] == sp and g["state"] == "unmodified" for g in hscan["generated"]):
                findings.append(finding("home_shadow", "v0 generated file on a v1 override path", f"{home_dir}/{sp}", "v0:" + home_dir))
    mounts_default = home_mounts(e, sel, hscan, findings, home_dir) if retain else []
    hostname_explicit = get(cfg, "container.hostname") is not None
    ctx = {"homeDir": home_dir, "homeMounts": mounts_default, "localEnv": local_env, "hostnameExplicit": hostname_explicit, "localEnvNames": set(lenv)}
    # named environments
    envs, outputs, env_defs, safe = [], [], [], {}
    names = []
    if src.kind(".aibox-env") == "dir":
        for n in sorted(os.listdir(src.root / ".aibox-env")):
            k = src.kind(f".aibox-env/{n}")
            if k == "dir":
                names.append(n)
            elif k in ("symlink", "special"):
                findings.append(finding("input_not_read", k, _name(f".aibox-env/{n}"), "v0:.aibox-env"))
    elif src.kind(".aibox-env") in ("symlink", "special", "file"):
        findings.append(finding("input_not_read", src.kind(".aibox-env"), ".aibox-env", "v0:.aibox-env"))
    cur = None
    st = src.read(".aibox-env/state.toml")
    if st is not None:
        try:
            cur = tomllib.loads(st).get("current")
        except tomllib.TOMLDecodeError:
            findings.append(finding("source_unparsable", "toml", ".aibox-env/state.toml", "v0:.aibox-env/state.toml"))
    if len(names) > LIMITS["environments"]:
        findings.append(finding("plan_too_large", "environments", ".aibox-env", "v0:.aibox-env"))
        names = []
    for n in names:
        if not SAFE_ENV.fullmatch(n):
            findings.append(finding("environment_name_invalid", "pattern", _name(".aibox-env/" + n), "v0:.aibox-env"))
            continue
        safe.setdefault(n.lower().replace("_", "-"), []).append(n)
    audio_any = e["audio"]["enabled"]
    for sn, ns in sorted(safe.items()):
        if len(ns) > 1:
            findings.append(finding("environment_name_collision", "same v1 name", f".aibox-env/{ns[0]} | .aibox-env/{ns[1]}", "v0:.aibox-env"))
            continue
        n = ns[0]
        ecfg = snapshot_config(src, n, findings)
        if ecfg is None:
            continue
        for k in unknown_keys(ecfg):
            findings.append(finding("unknown_key", "not in v0", _name(f".aibox-env/{n}/aibox.toml:{k}"), f"v0:.aibox-env/{n}/aibox.toml"))
        ee = resolve(ecfg, lock, findings)
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", str(ee["user"])):
            findings.append(finding("invalid_value", "user name", _name(f".aibox-env/{n}/aibox.toml:container.user"), f"v0:.aibox-env/{n}/aibox.toml"))
        efeat, esel = tool_effective(ee, lock, findings, touched)
        ews = workspace_section(ee, findings)
        validate_ws(ews, findings, f"env.{n}.")
        if ee["user"] == "root":
            findings.append(finding("root_user_manual", "snapshot", _name(f".aibox-env/{n}"), "v0:aibox.toml"))
        ectx = {**ctx, "homeMounts": home_mounts(ee, esel, hscan, findings, home_dir) if retain else [], "hostnameExplicit": get(ecfg, "container.hostname") is not None}
        d = definition(ee, efeat, ews, decisions, findings, sn, ectx)
        audio_any = audio_any or ee["audio"]["enabled"]
        stale = False
        if n == cur:
            stale = sha(src.read(f".aibox-env/{n}/aibox.toml") or "") != src.sources.get("aibox.toml", {}).get("sha256")
            if stale:
                findings.append(finding("environment_stale", "current snapshot differs from the live files", f".aibox-env/{n}", "v0:.aibox-env"))
        priv = []
        for sub in ("AGENTS.md", "CLAUDE.md"):
            r = f".aibox-env/{n}/{sub}"
            if src.kind(r) == "file":
                priv.append({"path": r, "sha256": sha(src._open(r)), "mode": file_mode(src.root / r)})
            elif src.kind(r) != "missing":
                findings.append(finding("input_not_read", src.kind(r), _name(r), "v0:.aibox-env"))
        cdir = f".aibox-env/{n}/context"
        ck = src.kind(cdir)
        if ck == "dir":
            for r in bounded_walk(src, cdir, findings, LIMITS["environmentFiles"]):
                priv.append({"path": r, "sha256": sha(src._open(r)), "mode": file_mode(src.root / r)})
        elif ck != "missing":
            findings.append(finding("input_not_read", ck, _name(cdir), "v0:.aibox-env"))
        envs.append({"name": n, "safeName": sn, "current": n == cur, "stale": stale, "definition": f".devcontainer/environments/{sn}/devcontainer.json", "snapshotFiles": len(priv)})
        outputs.append({"path": f".devcontainer/environments/{sn}/devcontainer.json", "kind": "definition", "text": pretty(d), "rows": ["ENV:.aibox-env/<name>/aibox.toml"]})
        if ee["mcp_servers"]:
            outputs.append({"path": f".devcontainer/aibox-migration/managed-entries.{sn}.json", "kind": "managed-entries", "text": pretty(mcp_entries(ee["mcp_servers"], findings, "mcp.servers", f"env.{n}.")), "rows": ["CFG:mcp.servers[].name"]})
        env_defs.append({"environment": n, "destination": f".devcontainer/environments/{sn}/devcontainer.json", "files": priv})
        findings.append(finding("environment_converted", "snapshot", _name(f".aibox-env/{n}"), "v0:.aibox-env"))
    d = definition(e, features, ws, decisions, findings, None, ctx)
    outputs.insert(0, {"path": ".devcontainer/devcontainer.json", "kind": "definition", "text": pretty(d), "rows": ["GEN:.devcontainer/devcontainer.json"]})
    dockerfile, _ = template_file("Dockerfile")
    dl = src.read_optional(e["paths"]["dockerfile_local"], "container.paths.dockerfile_local", findings)
    if dl and dl.strip():
        if SECRET_VALUE.search(dl):
            findings.append(finding("secret_not_written", "Dockerfile.local", "container.paths.dockerfile_local", "v0:aibox.toml"))
        else:
            dockerfile += "\n# Project-specific layers (from Dockerfile.local, run as root as in v0)\nUSER root\n" + dl.rstrip("\n") + "\nUSER ${USERNAME}\n"
    outputs.append({"path": ".devcontainer/Dockerfile", "kind": "dockerfile", "text": dockerfile, "rows": ["GEN:.devcontainer/Dockerfile"]})
    for rel, kind in (("install-tools.sh", "starter"), (".gitignore", "starter")):
        text, mode = template_file(rel)
        outputs.append({"path": ".devcontainer/" + rel, "kind": kind, "text": text, "rows": [], "mode": mode})
    if audio_any:
        outputs.append({"path": ".devcontainer/audio/asound.conf", "kind": "recipe", "text": (AUDIO_BRIDGE / "fixtures/recipes/asound.conf").read_text(), "rows": ["CFG:audio.enabled"]})
    if e["mcp_servers"]:
        outputs.append({"path": ".devcontainer/aibox-migration/managed-entries.json", "kind": "managed-entries", "text": pretty(mcp_entries(e["mcp_servers"], findings, "mcp.servers")), "rows": ["CFG:mcp.servers[].name"]})
    gi_text = src.read_optional(".gitignore", ".gitignore", findings)
    gi_new = None
    if gi_text is not None:
        lines = gi_text.split("\n")
        kept = [l for l in lines if l.strip() not in GITIGNORE_V0_LINES]
        if kept != lines:
            gi_new = "\n".join(kept)
            findings.append(finding("gitignore_changed", "v0 generated-file lines", ".gitignore", "v0:.gitignore"))
            outputs.append({"path": ".gitignore", "kind": "gitignore", "text": gi_new, "rows": [], "mode": file_mode(src.root / ".gitignore")})
    private = []
    if local_servers:
        private.append({"path": "private/managed-entries.local.json", "text": pretty(mcp_entries(local_servers, findings, ".aibox-local.toml", "local.")), "rows": ["CFG:local.mcp.servers[].name"]})
    if local_mounts:
        pm = [convert_volume(v, compose_project(get(cfg, "container.name", "aibox")), findings, f"local.container.extra_volumes[{i}]") for i, v in enumerate(local_mounts)]
        private.append({"path": "private/local-mounts.json", "text": pretty({"schemaVersion": "aibox.migration-local-mounts/v1", "mounts": [m for m in pm if m]}), "rows": ["CFG:local.container.extra_volumes[].source"]})
    for ed in env_defs:
        private.append({"path": f"private/export/{ed['environment']}.json", "text": pretty({"schemaVersion": "aibox.migration-export/v1", "environment": ed["environment"], "destination": ed["destination"], "files": ed["files"]}), "rows": ["ENV:.aibox-env/<name>/context"]})
    # the state of every output in the project
    for o in outputs:
        rel = o["path"]
        k = src.kind(rel)
        o["sha256"] = sha(o["text"])
        o.setdefault("mode", "0644")
        o["before"] = sha(src._open(rel)) if k == "file" else None
        if k in ("symlink", "special", "dir", "outside"):
            findings.append(finding("destination_unsafe", k, rel, "dest:" + rel))
            o["action"] = "blocked"
        elif k == "missing":
            o["action"] = "create"
        else:
            cur_text = src._open(rel).decode("utf-8", "replace")
            if o["before"] == o["sha256"]:
                o["action"] = "unchanged"
            elif o["kind"] == "gitignore" or (v0_generated(cur_text) and rel in (".devcontainer/devcontainer.json", ".devcontainer/Dockerfile")):
                o["action"] = "replace"
                o["mode"] = "0%03o" % ((src.root / rel).stat().st_mode & 0o777)  # a replaced file keeps its permission bits (MG-083)
                if o["kind"] != "gitignore":
                    findings.append(finding("generated_file_replaced", "v0 header", rel, "v0:" + rel))
                if rel.endswith("devcontainer.json") and edited_definition(cur_text):
                    findings.append(finding("generated_file_edited", "unknown top-level key", rel, "v0:" + rel))
            else:
                o["action"] = "blocked"
                findings.append(finding("destination_exists", "not v0-generated", rel, "dest:" + rel))
    if any(o["action"] == "replace" for o in outputs) or private:
        findings.append(finding("backup_may_hold_private_data", "backups and private notes", "state", "plan"))
    for o in outputs + [{"path": p["path"], "text": p["text"]} for p in private]:
        if SECRET_VALUE.search(o["text"]):
            findings.append(finding("secret_in_versioned_config", "last-resort scan of an output", _name(o["path"]), "plan"))
    if len(outputs) > LIMITS["outputs"] or len(findings) > LIMITS["findings"]:
        findings[:] = findings[:LIMITS["findings"] - 1] + [finding("plan_too_large", "limit", None)]
    present = sorted(present_ids(cfg, local)) + sorted(set(touched))
    rows = [{"id": rid, "disposition": ROWS[rid]["disposition"]} for rid in present]

    def build(fs):
        fs = dedupe(fs)
        blockers = [f for f in fs if klass(f) == "blocker"]
        ack = sorted({f["code"] for f in fs if klass(f) == "acknowledge"})
        body = {
            "schemaVersion": "aibox.migration-plan/v1", "contract": CONTRACT, "v0Commit": K.COMMIT,
            "v0": {"configSchema": get(cfg, "aibox.config_schema", "1.0.0"), "apiVersion": cfg.get("apiVersion", "aibox.projectious.work/v1"), "kind": cfg.get("kind", "AiboxProject"),
                   "pinnedVersion": pinned, "imageVersion": e["image_version"], "lockShape": "absent" if lock is None else "flat" if "aibox" not in (lock or {}) else "sectioned"},
            "source": {"root": display, "files": sorted(src.sources.values(), key=lambda x: x["path"])},
            "decisions": {**decisions, "digest": sha(canon(decisions))},
            "home": {"mode": decisions["home"]["mode"], "directory": home_dir, "target": home_path("aibox" if e["user"] == "root" else e["user"]), "user": e["user"], "present": hscan["present"],
                     "sensitive": hscan["sensitive"], "generated": hscan["generated"], "shadow": hscan["shadow"],
                     "mounts": [{"entry": m, "readOnly": ro} for m, ro in mounts_default]},
            "outputs": [{k: v for k, v in o.items() if k != "text"} for o in sorted(outputs, key=lambda x: x["path"])],
            "privateOutputs": [{"path": p["path"], "sha256": sha(p["text"]), "mode": "0600", "rows": p["rows"]} for p in sorted(private, key=lambda x: x["path"])],
            "environments": envs,
            "coverage": {"catalogRows": len(CATALOG["rows"]), "presentRows": len(rows), "byDisposition": {x: sum(1 for r in rows if r["disposition"] == x) for x in K.DISPOSITIONS}, "rows": rows},
            "findings": fs,
            "counts": {"blockers": len(blockers), "acknowledgements": len(ack), "create": sum(o["action"] == "create" for o in outputs), "replace": sum(o["action"] == "replace" for o in outputs),
                       "unchanged": sum(o["action"] == "unchanged" for o in outputs)},
            "rollback": {"pinnedV0": pinned, "restores": sorted(o["path"] for o in outputs if o["action"] == "replace"), "movesAside": sorted(o["path"] for o in outputs if o["action"] == "create")},
            "activation": {"steps": STEPS},
            "confirmation": {"acknowledges": ack},
        }
        digest = sha(canon(body))  # `planId` and `confirmation.digest` are not yet members; they are the only two that the digest leaves out
        body["confirmation"]["digest"] = digest
        body["planId"] = "mg-" + digest[7:27]
        return body
    body = build(findings)
    other = foreign_open(state, body["planId"], display)
    if other:
        body = build(findings + [finding("migration_in_progress", "open journal of another plan", "state", "runtime")])
    return {"plan": body, "_texts": {o["path"]: o["text"] for o in outputs}, "_private": {p["path"]: p["text"] for p in private}}


def dedupe(fs):
    seen, out = set(), []
    for f in fs:
        k = canon(f)
        if k not in seen:
            seen.add(k)
            out.append(f)
    return sorted(out, key=lambda f: ({"error": 0, "warning": 1, "info": 2}[f["severity"]], f["code"], f.get("path", ""), f["message"]))


def v0_generated(text):
    return text.startswith("# Generated by aibox") or text.startswith("// Generated by aibox")


V0_KEYS = {"name", "dockerComposeFile", "service", "workspaceFolder", "overrideCommand", "remoteUser", "customizations", "postCreateCommand", "postStartCommand", "portsAttributes"}


def edited_definition(text):
    try:
        return bool(set(jsonc_load(text)) - V0_KEYS)
    except ValueError:
        return True


# ------------------------------------------------------------------ results
def envelope(op, outcome, plan_doc=None, error=None, request="req-1", activated=False, conflicts=None, manifest=None, evidence=None, changed=None, completed=None, unknown=None):
    base = {"schemaVersion": "aibox.operation-result/v1", "operation": op, "requestId": request, "actors": {"initiator": "cli", "executor": "operator"},
            "outcome": outcome, "changedResources": changed or [], "warnings": [], "evidence": evidence or []}
    if plan_doc:
        base["target"] = {"scope": "operator", "workspaceRoot": plan_doc["source"]["root"]}
        base["inputDigest"] = plan_doc["confirmation"]["digest"]
        base["data"] = {"planId": plan_doc["planId"], "manifest": manifest or f"/STATE/aibox/migrations/{plan_doc['planId']}/manifest.json",
                        "conflicts": [timed(f) for f in (conflicts if conflicts is not None else plan_doc["findings"])], "activated": activated}
    if error:
        base["error"] = error
    if completed is not None:
        base["completedEffects"] = completed
    if unknown is not None:
        base["unknownEffects"] = unknown
    return base


def preview_result(res, js="none"):
    if "error" in res:
        return envelope("migrate_preview", "failed", error=res["error"])
    p = res["plan"]
    ev = evidence_lines(p, js)
    if p["counts"]["blockers"]:
        code = "recovery_required" if any(f["code"] == "migration_in_progress" for f in p["findings"]) else "migration_conflict"
        err = {"code": code, "category": "partial_failure" if code == "recovery_required" else "incompatible", "message": f"The plan has {p['counts']['blockers']} blocking finding(s).", "retryable": False, "nextAction": "inspect_operation" if code == "recovery_required" else "edit_configuration"}
        return envelope("migrate_preview", "refused", p, err, evidence=ev)
    return envelope("migrate_preview", "succeeded", p, evidence=ev)


def evidence_lines(p, js="none"):
    out = [f"output {o['action']} {o['path']} {o['sha256']}" for o in p["outputs"]]
    out += [f"private {o['path']} {o['sha256']}" for o in p["privateOutputs"]]
    out += [f"environment {e['name']} -> {e['definition']}" for e in p["environments"]]
    out.append(f"home {p['home']['mode']} {p['home']['directory']} -> {p['home']['target']}")
    out.append("coverage " + canon(p["coverage"]["byDisposition"]))
    out.append("acknowledges " + ",".join(p["confirmation"]["acknowledges"]))
    out.append("digest " + p["confirmation"]["digest"])
    out.append("planId " + p["planId"])
    out.append("journal " + js)
    return out[:1000]


def exit_class(env):
    o, e = env["outcome"], env.get("error")
    if o in ("succeeded", "no_change"):
        return 0
    if e:
        if e["code"] == "operation_timeout":
            return 124
        if e["code"] == "operation_cancelled":
            return 130
        if e["code"] in ("migration_conflict", "recovery_required"):
            return 6
        return {"invalid_input": 2, "denied": 3, "missing_dependency": 4, "incompatible": 4}.get(e["category"], 5)
    return 5


# ------------------------------------------------------------------ the journal (shared by apply and rollback)
def jline(rec):
    body = canon(rec)
    return f"{len(body.encode())} {zlib.crc32(body.encode()):08x} {body}\n"


def parse_jline(line):
    """The record of one journal line, or None when the line is torn or damaged (length or checksum differ)."""
    try:
        n, crc, body = line.rstrip("\n").split(" ", 2)
        if len(body.encode()) != int(n) or f"{zlib.crc32(body.encode()):08x}" != crc:
            return None
        return json.loads(body)
    except ValueError:
        return None


def read_journal(path):
    """(records, valid_bytes, damaged): the valid prefix; a torn or damaged last line ends it (`damaged` is True only when a later valid line follows)."""
    recs, good, damaged = [], 0, False
    p = Path(path)
    if not p.is_file():
        return recs, 0, False
    data = p.read_bytes()
    pos = 0
    for raw in data.split(b"\n")[:-1] if data.endswith(b"\n") else data.split(b"\n"):
        end = pos + len(raw) + 1
        rec = parse_jline(raw.decode("utf-8", "replace") + "\n") if end <= len(data) else None
        if rec is None:
            if end < len(data) and any(parse_jline(x.decode("utf-8", "replace") + "\n") for x in data[end:].split(b"\n") if x):
                damaged = True
            break
        recs.append(rec)
        good = end
        pos = end
    return recs, good, damaged


def segment(recs):
    """Records since the last `begin`: a plan that was rolled back can be applied again."""
    idx = [i for i, r in enumerate(recs) if r["event"] == "begin"]
    return recs[idx[-1]:] if idx else []


def journal_state(state, planid):
    recs, _, damaged = read_journal(Path(state) / "migrations" / planid / "journal.jsonl")
    ev = [r["event"] for r in segment(recs)]
    if damaged:
        return "damaged"
    if not ev:
        return "none"
    last = ev[-1]
    return "rolled_back" if last == "rollback_done" else "committed" if last == "committed" else "rolling_back" if any(x.startswith("rollback_") for x in ev) else "in_progress"


# ------------------------------------------------------------------ evidence helpers
def tree_hash(root, skip=()):
    """Files (with their permission bits) and links of a tree; directories are not part of it (the migration never deletes one, so an empty one that it made may remain)."""
    h = hashlib.sha256()
    for p in sorted(Path(root).rglob("*")):
        rel = p.relative_to(root).as_posix()
        if any(rel == s or rel.startswith(s + "/") for s in skip):
            continue
        if p.is_symlink():
            h.update(b"L\0" + rel.encode() + b"\0" + os.readlink(p).encode())
        elif p.is_file():
            h.update(b"F\0" + rel.encode() + b"\0" + ("%o" % (p.stat().st_mode & 0o777)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()
