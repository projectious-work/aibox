"""Reference model of v0-migration@v1 (roadmap V1-20).

A model of the preview (the plan), of the apply with its journal, of the interruption at every effect and of the rollback.
The plan is a pure function of the v0 project files, the decisions and injected facts; it reads files only (lstat, read),
starts no child process, uses no network and writes nothing. The apply model writes into a temporary directory that the
caller owns. The goldens of docs/specs/v0-migration/v1/fixtures are produced by this module
(scripts/spec/check-v0-migration-fixtures.py goldens). It holds no product-specific name beyond the contract.
"""
import copy
import hashlib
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
STEPS = ["lock", "revalidate", "record", "backup", "stage", "validate", "home", "activate", "verify", "commit"]
CATALOG = json.loads((V0_MIGRATION / "catalog/v0-mapping.json").read_text()) if (V0_MIGRATION / "catalog/v0-mapping.json").is_file() else K.build()
ROWS = {r["id"]: r for r in CATALOG["rows"]}
THEME_ROWS = {r["path"]: r["to"] for r in CATALOG["rows"] if r["kind"] == "theme"}
CUSTOM = json.loads((WORKSPACE_CUSTOMIZATION / "schemas/customization.schema.json").read_text())
CUSTOM_V = jsonschema.Draft202012Validator(CUSTOM)
SECRET_NAME = re.compile(r"(?i)(token|secret|passw(or)?d|passwd|api[_-]?key|credential|private[_-]?key|auth)")
SECRET_VALUE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,})")
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SAFE_ENV = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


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
    "source_symlink": ("blocker", "Replace the symbolic link by the regular file it points to; migration never follows links."),
    "source_special_file": ("blocker", "Replace the special file by a regular file or remove it."),
    "source_foreign_owner": ("blocker", "Run migration as the owner of the project files, or change the owner."),
    "source_too_large": ("blocker", "Reduce the named file to at most 1 MiB."),
    "unknown_key": ("blocker", "Remove or correct the key in aibox.toml, or move the setting to its v0 section; migration copies no unknown key."),
    "invalid_value": ("blocker", "Correct the value so that v0 and the v1 schema accept it."),
    "conflicting_alias": ("blocker", "Keep one spelling of the setting and remove the others, then preview again."),
    "unsupported_output_path": ("blocker", "Set the v0 path back to the standard v1 path or move the file by hand."),
    "tool_version_unsupported": ("blocker", "Choose a version that the v1 Feature offers or remove the explicit version."),
    "secret_in_versioned_config": ("blocker", "Move the value into .aibox-local.toml (v0) or an ignored file; migration never copies a secret into a versioned file."),
    "local_env_not_ignored": ("blocker", "Make .aibox-local.env exist and list it in .gitignore, then preview again."),
    "destination_exists": ("blocker", "The destination file exists and differs; move it away or choose another destination."),
    "destination_not_empty": ("blocker", "Choose the project itself or an empty directory as the destination."),
    "destination_unsafe": ("blocker", "A destination path is a symbolic link, a special file or leaves the destination root."),
    "environment_name_collision": ("blocker", "Rename one of the colliding environments in v0 so that their v1 names differ."),
    "environment_name_invalid": ("blocker", "Rename the environment in v0 to letters, digits, hyphen and underscore."),
    "home_unsafe": ("blocker", "The home source is missing, a link or not a directory; choose another source."),
    "home_too_large": ("blocker", "Use mode retain, or reduce the home below 4096 files and 1 GiB."),
    "runtime_unavailable": ("blocker", "Mode copy-with-consent needs the container engine to prove that the v0 container is stopped."),
    "v0_container_running": ("blocker", "Stop the v0 container, then preview again."),
    "decisions_invalid": ("blocker", "Correct the decisions file against its schema."),
    "managed_entries_invalid": ("blocker", "Correct the MCP server entry in v0 (name pattern, command, argument bounds)."),
    "unsupported_v0_version": ("blocker", "Run the v0 aibox of line 0.35 once (aibox apply) so that the project is on that line, then preview again."),
    "not_a_v0_project": ("blocker", "The source root has no aibox.toml."),
    "plan_too_large": ("blocker", "Reduce the project inputs below the limits of the plan."),
    "edited_after_migration": ("blocker", "Restore the file by hand, or list its path in decisions.rollback.overwrite to accept losing the edit (its bytes are saved first)."),
    "source_changed": ("blocker", "A source file changed since the plan; preview again."),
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
    "tool_version_defaulted": ("info", "The v0 default version is not offered; the Feature default applies."),
    "home_credentials_retained": ("acknowledge", "The retained home carries private keys and logins as in v0; use mode new-home and the transfer recipes to end that."),
    "home_shadow": ("acknowledge", "A v0-generated home file lies on a v1 native override path and would switch off the generated v1 file; remove it by hand or choose copy-with-consent."),
    "home_entry_skipped": ("info", "A link or special file was not copied."),
    "generated_file_replaced": ("info", "A v0-generated file is replaced after a backup; rollback restores it byte for byte."),
    "generated_file_edited": ("acknowledge", "The v0-generated file holds content that the generator never writes; it survives only in the backup."),
    "behaviour_changed": ("acknowledge", "The v0 behaviour differs in v1 as the message names; the confirmation acknowledges it."),
    "environment_stale": ("acknowledge", "The snapshot of the current environment differs from the live files; the live files win."),
    "environment_converted": ("info", "A named environment becomes a native definition."),
    "v0_files_kept": ("info", "The v0 files stay in place until you remove them."),
    "no_change": ("info", "Every output already equals the plan."),
}


def finding(code, reason, path=None, source="plan"):
    cls, rem = FINDINGS[code]
    sev, st = SEV[cls]
    f = {"code": code, "severity": sev, "status": st, "message": f"[{reason}] {code.replace('_', ' ')}", "source": source, "observedAt": OBSERVED_AT, "remediation": rem}
    if path:
        f["path"] = path
    return f


def klass(f):
    return {"error": "blocker", "warning": "acknowledge", "info": "info"}[f["severity"]]


# ------------------------------------------------------------------ source reading
class Src:
    def __init__(self, root, facts):
        self.root = Path(root)
        self.facts = facts
        self.uid = facts.get("uid", 1000)
        self.findings = []
        self.sources = {}

    def kind(self, rel):
        inj = self.facts.get("kinds", {}).get(rel)
        if inj:
            return inj
        try:
            st = os.lstat(self.root / rel)
        except FileNotFoundError:
            return "missing"
        m = st.st_mode
        return "symlink" if stat.S_ISLNK(m) else "dir" if stat.S_ISDIR(m) else "file" if stat.S_ISREG(m) else "special"

    def owner_ok(self, rel):
        return self.facts.get("owners", {}).get(rel, self.uid) == self.uid

    def read(self, rel, secret=False):
        k = self.kind(rel)
        if k == "missing":
            return None
        if k != "file" or not self.owner_ok(rel) or (self.root / rel).stat().st_size > LIMITS["sourceFileBytes"]:
            code = {"symlink": "source_symlink", "special": "source_special_file", "dir": "source_special_file"}.get(k)
            if code is None:
                code = "source_foreign_owner" if not self.owner_ok(rel) else "source_too_large"
            self.findings.append(finding(code, k if code != "source_too_large" else "size", rel, "v0:" + rel))
            self.sources[rel] = {"path": rel, "kind": k, "sha256": None, "digest": "unread"}
            return None
        data = (self.root / rel).read_bytes()
        self.sources[rel] = {"path": rel, "kind": "file", "mode": "0%o" % (os.lstat(self.root / rel).st_mode & 0o777), "size": len(data),
                             **({"sha256": None, "digest": "structure:" + self._structure(rel, data)} if secret else {"sha256": sha(data)})}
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
    return s if re.fullmatch(r"[A-Za-z0-9_.\[\]-]{1,128}", s) else "<invalid-name>"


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
        a = sel.setdefault(f"ai-{h}", {})
        d = e["harness_detail"].get(h, {})
        if d.get("install") is False and h in e["harness_detail"] and "install" in d and not d["install"] and False:
            pass
        if d.get("version"):
            a.setdefault("tools", {}).setdefault(h if h != "continue" else "continue", {"version": d["version"]})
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
                if explicit:
                    if pick_version(explicit, row["versionEnum"]):
                        opts["version"] = pick_version(explicit, row["versionEnum"])
                    else:
                        findings.append(finding("tool_version_unsupported", "not in enum", row["id"], "v1:tool-catalog@v1"))
                elif lockv and pick_version(lockv, row["versionEnum"]):
                    opts["version"] = pick_version(lockv, row["versionEnum"])
                elif row["versionDefault"] != dv:
                    findings.append(finding("tool_version_defaulted", "default differs", row["id"], "v1:tool-catalog@v1"))
            elif explicit and explicit != row["fixedOptions"].get("version"):
                findings.append(finding("tool_version_unsupported", "no version option", row["id"], "v1:tool-catalog@v1"))
    return features, sel


def workspace_section(e, findings):
    c = copy.deepcopy(e["customization"])
    ws = {}
    th = c.get("theme")
    derived = set()
    if th is not None:
        concrete = THEME_ROWS.get(th)
        if concrete:
            ws["theme"], ws["mode"] = concrete["theme"], concrete["mode"]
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
    if "session_name" in tm and not tm["session_name"]:
        del tm["session_name"]
    return ws


def mcp_entries(servers, findings, secret_ok_path):
    entries, pass_env = [], set()
    for s in servers:
        ent = {"name": s.get("name", ""), "command": s.get("command", "")}
        if s.get("args"):
            ent["args"] = list(s["args"])
        names = sorted((s.get("env") or {}).keys())
        if names:
            ent["envPassthrough"] = names
        pass_env.update(names)
        if len(names) > 32 or not all(re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", n) for n in names):
            findings.append(finding("managed_entries_invalid", "env names", secret_ok_path))
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", ent["name"]) or not ent["command"] or len(ent["command"]) > 512 or len(ent.get("args", [])) > 64:
            findings.append(finding("managed_entries_invalid", "entry", secret_ok_path))
        entries.append(ent)
    if len(entries) > LIMITS["managedEntries"]:
        findings.append(finding("managed_entries_invalid", "count", secret_ok_path))
    return {"schemaVersion": "aibox.managed-entries/v1", "owner": "migration", "mcpServers": sorted(entries, key=lambda x: x["name"])}


def home_path(user):
    return "/root" if user == "root" else f"/home/{user}"


def mount_string(vol):
    src = vol["source"]
    if src.startswith("~"):
        src = "${localEnv:HOME}" + src[1:]
    elif not src.startswith("/"):
        src = "${localWorkspaceFolder}/.devcontainer/" + src
    return f"source={src},target={vol['target']},type=bind" + (",readonly" if vol.get("read_only") else "")


def definition(e, features, ws, decisions, env_name=None, ctx=None):
    up = "../../" if env_name else ""
    d = {"name": e["name"], "build": {"dockerfile": up + "Dockerfile", "context": ".." if env_name else "."}, "containerUser": e["user"], "remoteUser": e["user"],
         "workspaceFolder": "/workspace", "workspaceMount": "source=${localWorkspaceFolder},target=/workspace,type=bind"}
    home = home_path(e["user"])
    mode = decisions["home"]["mode"]
    if mode == "retain":
        mounts = [f"source={ctx['homeSource']},target={home},type=bind"]
    elif mode == "copy-with-consent":
        mounts = [f"source={decisions['home']['destination']},target={home},type=bind"]
    else:
        mounts = [f"source=aibox-home-${{devcontainerId}},target={home},type=volume"]
    mounts += [mount_string(v) for v in e["volumes"]]
    a = e["audio"]
    run = []
    if e["hostname"] and e["hostname"] != "aibox" or e["hostname"] == "aibox" and ctx.get("hostnameExplicit"):
        run.append(f"--hostname={e['hostname']}")
    if ctx.get("localEnv"):
        run.append(f"--env-file=${{localWorkspaceFolder}}/{ctx['localEnv']}")
    cenv = {k: v for k, v in e["env"].items() if not is_secret(k, v)}
    ports = {}
    if a["enabled"]:
        cenv["PULSE_SERVER"] = a["pulse_server"]
        cenv["AUDIODRIVER"] = "pulseaudio"
        mounts.append("source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly")
        if re.fullmatch(r"tcp:[^:]+:(\d+)", a["pulse_server"]):
            ports[a["pulse_server"].rsplit(":", 1)[1]] = {"onAutoForward": "ignore"}
    d["mounts"] = mounts
    fe = {}
    for ref in sorted(features):
        fe[ref] = features[ref]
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
    if e["post_create"] is not None:
        d["postCreateCommand"] = e["post_create"]
    if e["keepalive"]:
        d["postStartCommand"] = {"keepalive": "nohup bash -c 'while true; do nslookup example.com > /dev/null 2>&1; sleep 120; done' > /dev/null 2>&1 &"}
    if ports:
        d["portsAttributes"] = ports
    aib = {"schemaVersion": "1"}
    if ws:
        aib["workspace"] = ws
    if e["harnesses"] or e["harness_order"]:
        launch = {h: {"enabled": True} for h in e["harnesses"] if h != "cursor"}
        for h, det in e["harness_detail"].items():
            if det.get("enabled") is False:
                launch[h] = {"enabled": False}
        hs = {"order": [h for h in e["harnesses"]]}
        if launch:
            hs["launch"] = dict(sorted(launch.items()))
        aib["harnesses"] = hs
    lx = {k: v for k, v in e["latex"].items() if k in ("cache_dir", "documents", "engine", "options")}
    if (e["latex"].get("preview") or {}).get("document"):
        lx["preview"] = {"document": e["latex"]["preview"]["document"]}
    if lx:
        aib["latex"] = lx
    if e["thresholds"]:
        aib["diagnostics"] = {k: v for k, v in e["thresholds"].items() if v is not None}
    d["customizations"] = {"aibox": aib}
    return d


def is_secret(name, value):
    return bool(SECRET_NAME.search(name) or (isinstance(value, str) and SECRET_VALUE.search(value)))


# ------------------------------------------------------------------ the plan
def load_decisions(raw, findings):
    d = {"home": {"mode": "retain"}, "processkitFeature": None, "rollback": {"overwrite": []}}
    if raw is None:
        return d
    try:
        j = json.loads(raw)
    except ValueError:
        findings.append(finding("decisions_invalid", "json", "decisions"))
        return d
    ok = isinstance(j, dict) and j.get("schemaVersion") == "aibox.migration-decisions/v1" and set(j) <= {"schemaVersion", "home", "processkitFeature", "rollback"}
    h = j.get("home", {}) if ok else {}
    ok = ok and isinstance(h, dict) and set(h) <= {"mode", "source", "destination"} and h.get("mode", "retain") in ("retain", "copy-with-consent", "new-home")
    if ok and h.get("mode") == "copy-with-consent":
        ok = bool(h.get("destination", "").startswith("/")) and ".." not in h.get("destination", "")
    if ok and h.get("source") is not None:
        ok = h["source"].startswith("/") and ".." not in h["source"]
    pk = j.get("processkitFeature") if ok else None
    ok = ok and (pk is None or bool(re.fullmatch(r"[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+([:@][A-Za-z0-9._:-]+)?", pk)))
    rb = j.get("rollback", {}) if ok else {}
    ok = ok and isinstance(rb, dict) and set(rb) <= {"overwrite"} and all(isinstance(x, str) and not x.startswith("/") and ".." not in x for x in rb.get("overwrite", []))
    if not ok:
        findings.append(finding("decisions_invalid", "schema", "decisions"))
        return d
    d["home"] = {"mode": h.get("mode", "retain"), **{k: h[k] for k in ("source", "destination") if k in h}}
    d["processkitFeature"] = pk
    d["rollback"] = {"overwrite": sorted(rb.get("overwrite", []))}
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
        findings.append(finding("source_unparsable", "toml", f"{rel}:{ex.lineno if hasattr(ex, 'lineno') else 0}", "v0:" + rel))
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


def home_scan(src, home_rel_abs, lock, facts, findings, decisions):
    """The v0 home: top-level entries, credential-bearing entries, v0-generated files and their state."""
    root = Path(home_rel_abs)
    info = {"present": False, "entries": [], "sensitive": [], "shadow": [], "generated": [], "files": 0, "bytes": 0, "skipped": []}
    if not root.is_dir() or root.is_symlink():
        return info
    info["present"] = True
    gen = ((lock or {}).get("runtime_home") or {}).get("files", {}) or {}
    shadow_paths = (".config/starship.toml", ".config/yazi", ".config/tmux/tmux.conf", ".config/lnav/config.json")
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            info["skipped"].append(rel)
            continue
        if p.is_file():
            info["files"] += 1
            info["bytes"] += p.stat().st_size
            if rel in gen:
                same = "sha256:" + gen[rel] == sha(p.read_bytes())
                info["generated"].append({"path": rel, "state": "unmodified" if same else "modified"})
    info["entries"] = sorted(c.name for c in root.iterdir())
    info["sensitive"] = [x for x in (".ssh", ".claude.json", ".claude", ".codex", ".gemini") if x in info["entries"]]
    for g in info["generated"]:
        if any(g["path"] == s or g["path"].startswith(s + "/") for s in shadow_paths):
            info["shadow"].append(g["path"])
    info["shadow"] = sorted(set(info["shadow"]))
    return info


def plan(root, case):
    """The plan of `aibox migrate preview`: returns {"plan": {...}} or {"error": {...}}."""
    facts = case.get("facts", {})
    src = Src(root, facts)
    findings = src.findings
    display = case.get("root", "/ROOT")
    dest_rel = case.get("destination", ".")
    in_place = dest_rel in (".", "")
    dest = Path(root) if in_place else Path(case["destinationDir"])
    decisions = load_decisions(case.get("decisions"), findings)
    toml_text = src.read("aibox.toml")
    if toml_text is None and "aibox.toml" not in src.sources:
        return {"error": {"code": "not_a_v0_project", "category": "invalid_input", "message": "The source root has no aibox.toml.", "retryable": False, "nextAction": "edit_configuration"}}
    cfg = {}
    if toml_text is not None:
        try:
            cfg = tomllib.loads(toml_text)
        except tomllib.TOMLDecodeError as ex:
            findings.append(finding("source_unparsable", "toml", f"aibox.toml:{getattr(ex, 'lineno', 0)}", "v0:aibox.toml"))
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
    for k in unknown_keys({"local": local}, TRIE, "") if False else []:
        pass
    allowed_local = {"container": {"environment", "extra_volumes"}, "mcp": {"servers", "gateway", "permissions"}}
    for k, v in local.items():
        if k not in allowed_local:
            findings.append(finding("unknown_key", "not in v0", _name(".aibox-local.toml:" + k), "v0:.aibox-local.toml"))
        elif isinstance(v, dict):
            for kk in v:
                if kk not in allowed_local[k]:
                    findings.append(finding("unknown_key", "not in v0", _name(f".aibox-local.toml:{k}.{kk}"), "v0:.aibox-local.toml"))
    e = resolve(cfg, lock, findings)
    # explicit values that v0 would also refuse
    lc = e["customization"]
    ws = workspace_section(e, findings)
    errs = list(CUSTOM_V.iter_errors({"schemaVersion": "1", "workspace": ws}))
    for er in errs[:8]:
        findings.append(finding("invalid_value", "schema", _name("customization." + ".".join(str(x) for x in list(er.path)[1:])), "v0:aibox.toml"))
    for p in ("devcontainer_json", "dockerfile"):
        want = {"devcontainer_json": ".devcontainer/devcontainer.json", "dockerfile": ".devcontainer/Dockerfile"}[p]
        if e["paths"][p] != want:
            findings.append(finding("unsupported_output_path", p, "container.paths." + p, "v0:aibox.toml"))
    # secrets in versioned config
    for k, v in e["env"].items():
        if is_secret(k, v):
            findings.append(finding("secret_in_versioned_config", "container.environment", _name("container.environment." + k), "v0:aibox.toml"))
    for s in e["mcp_servers"]:
        for k, v in (s.get("env") or {}).items():
            if v and not re.fullmatch(r"\$\{?[A-Z_][A-Z0-9_]*\}?", str(v)) and is_secret(k, v):
                findings.append(finding("secret_in_versioned_config", "mcp env", _name(f"mcp.servers.{s.get('name', '?')}.env.{k}"), "v0:aibox.toml"))
    # local env reference
    local_env = None
    lenv = (local.get("container") or {}).get("environment") or {}
    if lenv:
        lrel = e["paths"]["local_env"]
        gi = src.read(".gitignore") or ""
        if src.kind(lrel) == "file" and lrel in [x.strip() for x in gi.splitlines()]:
            local_env = lrel
            src.sources[lrel] = {"path": lrel, "kind": "file", "sha256": None, "digest": "structure:" + hashlib.sha256(canon(sorted(lenv)).encode()).hexdigest()[:32]}
        else:
            findings.append(finding("local_env_not_ignored", "missing or not ignored", lrel, "v0:.aibox-local.toml"))
    touched = []
    features, sel = tool_effective(e, lock, findings, touched)
    # processkit and other reports
    ai = cfg.get("ai", {})
    report = []
    for code, cond, path in (
        ("authority_request", any(get(cfg, p) is not None for p in ("ai.execution", "mcp.permissions", "ai.mcp.permissions", "security.acknowledge_seccomp_unconfined")) or any("execution" in (v or {}) for v in (ai.get("harness") or {}).values()), "ai.execution / mcp.permissions / security"),
        ("gateway_manual", any(get(cfg, p) is not None for p in ("mcp.gateway", "ai.mcp.gateway")), "mcp.gateway"),
        ("processkit_recommendation", any(k in cfg for k in ("processkit", "context", "skills", "agents", "process")) or "agents" in ai or (lock or {}).get("processkit"), "processkit"),
        ("latex_preview_manual", bool((e["latex"].get("preview") or {}).keys() - {"document"}), "latex.preview"),
        ("credential_helper_manual", get(cfg, "integrations.github.credential_helper") is not None, "integrations.github.credential_helper"),
        ("purge_not_carried", get(cfg, "apply.purge_disabled_harness_state") is True or get(cfg, "apply.preserve_disabled_harness_state") is False, "apply"),
        ("harness_mistral_manual", "mistral" in e["harnesses"] or "mistral" in (ai.get("harness") or {}) or any(isinstance(x, dict) and x.get("harness") == "mistral" for x in ai.get("harnesses", [])), "ai.harnesses")):
        if cond:
            report.append(finding(code, "v0 value reported", path, "v0:aibox.toml"))
    if src.kind(e["paths"]["docker_compose_override"]) == "file":
        report.append(finding("compose_override_manual", "file present", e["paths"]["docker_compose_override"], "v0:" + e["paths"]["docker_compose_override"]))
    local_mounts = (local.get("container") or {}).get("extra_volumes") or []
    if local_mounts:
        report.append(finding("local_mounts_manual", "personal mounts", ".aibox-local.toml", "v0:.aibox-local.toml"))
    local_servers = (local.get("mcp") or {}).get("servers") or []
    if local_servers:
        report.append(finding("local_mcp_manual", "personal servers", ".aibox-local.toml", "v0:.aibox-local.toml"))
    if e["audio"]["enabled"] is False and (cfg.get("audio") or {}).get("install") is True:
        pass
    report.append(finding("behaviour_changed", "profile and theme auto", "aibox.profile / customization.mode", "v1:workspace-theme@v1")) if (get(cfg, "customization.mode") == "auto" or get(cfg, "appearance.mode") == "auto") else None
    findings.extend(x for x in report if x)
    # home
    home_rel = ".aibox-home" if src.kind(".aibox-home") != "missing" or src.kind(".root") == "missing" else ".root"
    hs = decisions["home"].get("source") or str(Path(root) / home_rel)
    hs_display = hs.replace(str(root), display) if hs.startswith(str(root)) else hs
    hscan = home_scan(src, hs, lock, facts, findings, decisions)
    if decisions["home"]["mode"] == "retain" and not hscan["present"]:
        findings.append(finding("home_unsafe", "absent", ".aibox-home", "v0:.aibox-home"))
    if hscan["sensitive"] and decisions["home"]["mode"] != "new-home":
        findings.append(finding("home_credentials_retained", "personal state", ".aibox-home", "v0:.aibox-home"))
    for sp in hscan["shadow"]:
        if decisions["home"]["mode"] != "copy-with-consent" and any(g["path"] == sp and g["state"] == "unmodified" for g in hscan["generated"]) and decisions["home"]["mode"] == "retain":
            findings.append(finding("home_shadow", "v0 generated file on a v1 override path", ".aibox-home/" + sp, "v0:.aibox-home"))
    if decisions["home"]["mode"] == "copy-with-consent":
        if hscan["files"] > LIMITS["homeFiles"] or hscan["bytes"] > LIMITS["homeBytes"]:
            findings.append(finding("home_too_large", "limit", ".aibox-home", "v0:.aibox-home"))
        if Path(decisions["home"].get("destination", "/")).exists():
            findings.append(finding("destination_exists", "home copy target exists", "home.destination", "dest:home"))
        eng = facts.get("engine")
        if eng is None:
            findings.append(finding("runtime_unavailable", "no engine", ".aibox-home", "runtime"))
        elif eng.get("running"):
            findings.append(finding("v0_container_running", "running", ".aibox-home", "runtime"))
        for s in hscan["skipped"]:
            findings.append(finding("home_entry_skipped", "link or special file", ".aibox-home/" + s, "v0:.aibox-home"))
    # named environments
    envs = []
    names = []
    if src.kind(".aibox-env") == "dir":
        names = sorted(c.name for c in (Path(root) / ".aibox-env").iterdir() if c.is_dir() and not c.is_symlink() and c.name != "shared")
    cur = None
    st = src.read(".aibox-env/state.toml")
    if st is not None:
        try:
            cur = tomllib.loads(st).get("current")
        except tomllib.TOMLDecodeError:
            findings.append(finding("source_unparsable", "toml", ".aibox-env/state.toml", "v0:.aibox-env/state.toml"))
    if len(names) > LIMITS["environments"]:
        findings.append(finding("plan_too_large", "environments", ".aibox-env", "v0:.aibox-env"))
    safe = {}
    outputs = []
    env_defs = []
    for n in names:
        if not SAFE_ENV.fullmatch(n):
            findings.append(finding("environment_name_invalid", "pattern", _name(".aibox-env/" + n), "v0:.aibox-env"))
            continue
        sn = n.lower().replace("_", "-")
        safe.setdefault(sn, []).append(n)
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
        ef = []
        ee = resolve(ecfg, lock, ef)
        findings.extend(x for x in ef if x["code"] != "conflicting_alias" or True)
        efeat, _ = tool_effective(ee, lock, findings, touched)
        ews = workspace_section(ee, findings)
        env_ctx = {"homeSource": hs_display, "localEnv": local_env}
        d = definition(ee, efeat, ews, decisions, sn, env_ctx)
        text = pretty(d)
        stale = False
        if n == cur:
            stale = sha(src.read(f".aibox-env/{n}/aibox.toml") or "") != src.sources.get("aibox.toml", {}).get("sha256")
            if stale:
                findings.append(finding("environment_stale", "current snapshot differs from the live files", f".aibox-env/{n}", "v0:.aibox-env"))
        priv = []
        for sub in ("AGENTS.md", "CLAUDE.md"):
            if src.kind(f".aibox-env/{n}/{sub}") == "file":
                priv.append({"path": f".aibox-env/{n}/{sub}", "sha256": sha((Path(root) / f".aibox-env/{n}/{sub}").read_bytes()), "mode": "0%o" % ((Path(root) / f".aibox-env/{n}/{sub}").stat().st_mode & 0o777)})
        cdir = Path(root) / f".aibox-env/{n}/context"
        nfiles = 0
        if cdir.is_dir():
            for p in sorted(cdir.rglob("*")):
                if p.is_file() and not p.is_symlink():
                    nfiles += 1
                    priv.append({"path": p.relative_to(root).as_posix(), "sha256": sha(p.read_bytes()), "mode": "0%o" % (p.stat().st_mode & 0o777)})
        envs.append({"name": n, "safeName": sn, "current": n == cur, "stale": stale, "definition": f".devcontainer/environments/{sn}/devcontainer.json", "snapshotFiles": len(priv)})
        outputs.append({"path": f".devcontainer/environments/{sn}/devcontainer.json", "kind": "definition", "text": text, "rows": ["ENV:.aibox-env/<name>/aibox.toml"]})
        env_defs.append({"environment": n, "destination": f".devcontainer/environments/{sn}/devcontainer.json", "files": priv})
        findings.append(finding("environment_converted", "snapshot", f".aibox-env/{n}", "v0:.aibox-env"))
    # default definition and base files
    ctx = {"homeSource": hs_display if decisions["home"]["mode"] != "retain" or True else "", "localEnv": local_env, "hostnameExplicit": get(cfg, "container.hostname") is not None}
    d = definition(e, features, ws, decisions, None, ctx)
    ctx_home = "${localWorkspaceFolder}/" + home_rel if hs == str(Path(root) / home_rel) else hs
    d["mounts"][0] = d["mounts"][0].replace(hs_display, ctx_home) if decisions["home"]["mode"] == "retain" else d["mounts"][0]
    for env_out in outputs:
        env_out["text"] = env_out["text"].replace(hs_display, ctx_home)
    outputs.insert(0, {"path": ".devcontainer/devcontainer.json", "kind": "definition", "text": pretty(d), "rows": ["GEN:.devcontainer/devcontainer.json"]})
    dockerfile = starter_dockerfile(e["user"])
    dl = src.read(e["paths"]["dockerfile_local"])
    if dl and dl.strip():
        dockerfile += "\n# Project-specific layers (from Dockerfile.local, migrated verbatim)\n" + dl.rstrip("\n") + "\n"
    outputs.append({"path": ".devcontainer/Dockerfile", "kind": "dockerfile", "text": dockerfile, "rows": ["GEN:.devcontainer/Dockerfile"]})
    outputs.append({"path": ".devcontainer/install-tools.sh", "kind": "starter", "text": STARTER_INSTALL, "rows": []})
    outputs.append({"path": ".devcontainer/.gitignore", "kind": "starter", "text": "*.env\ncompose.local.yaml\n", "rows": []})
    if e["audio"]["enabled"]:
        outputs.append({"path": ".devcontainer/audio/asound.conf", "kind": "recipe", "text": (AUDIO_BRIDGE / "fixtures/recipes/asound.conf").read_text(), "rows": ["CFG:audio.enabled"]})
    mentries = mcp_entries(e["mcp_servers"], findings, "mcp.servers") if e["mcp_servers"] else None
    if mentries:
        outputs.append({"path": ".devcontainer/aibox-migration/managed-entries.json", "kind": "managed-entries", "text": pretty(mentries), "rows": ["CFG:mcp.servers[].name"]})
    private = []
    if local_servers:
        private.append({"path": "private/managed-entries.local.json", "text": pretty(mcp_entries(local_servers, findings, ".aibox-local.toml")), "rows": ["CFG:local.mcp.servers[].name"]})
    if local_mounts:
        private.append({"path": "private/local-mounts.json", "text": pretty({"schemaVersion": "aibox.migration-local-mounts/v1", "mounts": [mount_string(v) for v in local_mounts]}), "rows": ["CFG:local.container.extra_volumes[].source"]})
    for ed in env_defs:
        private.append({"path": f"private/export/{ed['environment']}.json", "text": pretty({"schemaVersion": "aibox.migration-export/v1", "environment": ed["environment"], "destination": ed["destination"], "files": ed["files"]}), "rows": ["ENV:.aibox-env/<name>/context"]})
    # destination state
    dstate = []
    for o in outputs:
        rel = o["path"]
        ds = Src(dest, facts)
        k = ds.kind(rel)
        parent = Path(rel).parent
        unsafe = any(ds.kind(str(Path(*Path(rel).parts[:i + 1]))) in ("symlink", "special") for i in range(len(Path(rel).parts) - 1))
        o["sha256"] = sha(o["text"])
        o["before"] = sha((dest / rel).read_bytes()) if k == "file" and not unsafe else None
        if unsafe or k in ("symlink", "special", "dir"):
            findings.append(finding("destination_unsafe", k if not unsafe else "parent", rel, "dest:" + rel))
            o["action"] = "blocked"
        elif k == "missing":
            o["action"] = "create"
        else:
            cur_text = (dest / rel).read_text(errors="replace")
            if sha(cur_text) == o["sha256"]:
                o["action"] = "unchanged"
            elif in_place and v0_generated(cur_text) and rel in (".devcontainer/devcontainer.json", ".devcontainer/Dockerfile"):
                o["action"] = "replace"
                findings.append(finding("generated_file_replaced", "v0 header", rel, "v0:" + rel))
                if rel.endswith("devcontainer.json") and edited_definition(cur_text):
                    findings.append(finding("generated_file_edited", "unknown top-level key", rel, "v0:" + rel))
            else:
                o["action"] = "blocked"
                findings.append(finding("destination_exists", "not v0-generated" if in_place else "not empty", rel, "dest:" + rel))
    if not in_place and dest.exists() and any(dest.iterdir()):
        findings.append(finding("destination_not_empty", "other content", ".", "dest:."))
    if len(outputs) > LIMITS["outputs"] or len(findings) > LIMITS["findings"]:
        findings[:] = findings[:LIMITS["findings"] - 1] + [finding("plan_too_large", "limit", None)]
    for o in outputs:
        o["mode"] = "0644"
    findings = dedupe(findings)
    present = sorted(present_ids(cfg, local)) + sorted(set(touched))
    rows = []
    for rid in present:
        r = ROWS[rid]
        rows.append({"id": rid, "disposition": r["disposition"]})
    blockers = [f for f in findings if klass(f) == "blocker"]
    ack = sorted({f["code"] for f in findings if klass(f) == "acknowledge"})
    body = {
        "schemaVersion": "aibox.migration-plan/v1", "contract": CONTRACT, "v0Commit": K.COMMIT,
        "v0": {"configSchema": get(cfg, "aibox.config_schema", "1.0.0"), "apiVersion": cfg.get("apiVersion", "aibox.projectious.work/v1"), "kind": cfg.get("kind", "AiboxProject"),
               "pinnedVersion": pinned, "imageVersion": e["image_version"], "lockShape": "absent" if lock is None else "flat" if "aibox" not in (lock or {}) else "sectioned"},
        "source": {"root": display, "files": sorted(src.sources.values(), key=lambda x: x["path"])},
        "destination": {"root": display if in_place else case.get("destinationDisplay", "/DEST"), "mode": "in_place" if in_place else "new_tree"},
        "decisions": {**decisions, "digest": sha(canon(decisions))},
        "home": {"mode": decisions["home"]["mode"], "source": hs_display if hs.startswith(str(root)) else hs, "target": home_path(e["user"]), "user": e["user"],
                 "present": hscan["present"], "entries": hscan["entries"], "sensitive": hscan["sensitive"], "generated": hscan["generated"], "shadow": hscan["shadow"],
                 "copy": ({"files": hscan["files"], "bytes": hscan["bytes"], "destination": decisions["home"].get("destination")} if decisions["home"]["mode"] == "copy-with-consent" else None)},
        "outputs": [{k: v for k, v in o.items() if k != "text"} for o in sorted(outputs, key=lambda x: x["path"])],
        "privateOutputs": [{"path": p["path"], "sha256": sha(p["text"]), "mode": "0600", "rows": p["rows"]} for p in sorted(private, key=lambda x: x["path"])],
        "environments": envs,
        "coverage": {"catalogRows": len(CATALOG["rows"]), "presentRows": len(rows), "byDisposition": {d: sum(1 for r in rows if r["disposition"] == d) for d in K.DISPOSITIONS}, "rows": rows},
        "findings": findings,
        "counts": {"blockers": len(blockers), "acknowledgements": len(ack), "create": sum(o["action"] == "create" for o in outputs), "replace": sum(o["action"] == "replace" for o in outputs),
                   "unchanged": sum(o["action"] == "unchanged" for o in outputs)},
        "rollback": {"pinnedV0": pinned, "restores": sorted(o["path"] for o in outputs if o["action"] == "replace"), "removes": sorted(o["path"] for o in outputs if o["action"] == "create")},
        "activation": {"mode": "in_place" if in_place else "new_tree", "steps": STEPS},
        "confirmation": {"acknowledges": ack},
    }
    digest = sha(canon(body))
    body["confirmation"]["digest"] = digest
    body["planId"] = "mg-" + digest[7:27]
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


STARTER_INSTALL = "#!/bin/sh\n# Native starter (minimal, harness none): the harness is a Feature in devcontainer.json.\nset -eu\nexit 0\n"


def starter_dockerfile(user):
    return ("# Native starter: this file is project-owned after migration.\n"
            "FROM debian:trixie-slim@sha256:a99cfc517144bc59b1978475ec53b46ecabec7e43635402ee5b77cc54cd1b20a\n"
            f"ARG USERNAME={user}\nARG HARNESS=none\n"
            "COPY install-tools.sh /tmp/install-tools.sh\n"
            "RUN sh /tmp/install-tools.sh \"$HARNESS\" && rm /tmp/install-tools.sh \\\n"
            "    && useradd --create-home --uid 1000 --shell /bin/bash \"$USERNAME\"\n"
            "ENV HOME=/home/${USERNAME}\nUSER ${USERNAME}\nCMD [\"sleep\", \"infinity\"]\n")


# ------------------------------------------------------------------ results
def envelope(op, outcome, plan_doc=None, error=None, request="req-1", activated=False, conflicts=None, manifest=None, evidence=None, effects=None):
    base = {"schemaVersion": "aibox.operation-result/v1", "operation": op, "requestId": request, "actors": {"initiator": "cli", "executor": "operator"},
            "outcome": outcome, "changedResources": [], "warnings": [], "evidence": evidence or []}
    if plan_doc:
        base["target"] = {"scope": "operator", "workspaceRoot": plan_doc["source"]["root"]}
        base["inputDigest"] = plan_doc["confirmation"]["digest"]
        base["data"] = {"planId": plan_doc["planId"], "manifest": manifest or f"/STATE/aibox/migrations/{plan_doc['planId']}/manifest.json",
                        "conflicts": conflicts if conflicts is not None else plan_doc["findings"], "activated": activated}
    if error:
        base["error"] = error
    if effects:
        base["completedEffects"], base["unknownEffects"] = effects
    return base


def preview_result(res, js="none"):
    if "error" in res:
        return envelope("migrate_preview", "failed", error=res["error"])
    p = res["plan"]
    ev = evidence_lines(p, js)
    if p["counts"]["blockers"]:
        err = {"code": "migration_conflict", "category": "incompatible", "message": f"The plan has {p['counts']['blockers']} blocking finding(s).", "retryable": False, "nextAction": "edit_configuration"}
        return envelope("migrate_preview", "refused", p, err, evidence=ev)
    return envelope("migrate_preview", "succeeded", p, evidence=ev)


def evidence_lines(p, js="none"):
    out = [f"output {o['action']} {o['path']} {o['sha256']}" for o in p["outputs"]]
    out += [f"private {o['path']} {o['sha256']}" for o in p["privateOutputs"]]
    out += [f"environment {e['name']} -> {e['definition']}" for e in p["environments"]]
    out.append(f"home {p['home']['mode']} {p['home']['source']} -> {p['home']['target']}")
    out.append("coverage " + canon(p["coverage"]["byDisposition"]))
    out.append("acknowledges " + ",".join(p["confirmation"]["acknowledges"]))
    out.append("digest " + p["confirmation"]["digest"])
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


# ------------------------------------------------------------------ apply, journal, interruption, rollback
def tree_hash(root, skip=()):
    h = hashlib.sha256()
    for p in sorted(Path(root).rglob("*")):
        rel = p.relative_to(root).as_posix()
        if any(rel == s or rel.startswith(s + "/") for s in skip):
            continue
        if p.is_symlink():
            h.update(b"L\0" + rel.encode() + b"\0" + os.readlink(p).encode())
        elif p.is_file():
            h.update(b"F\0" + rel.encode() + b"\0" + ("%o" % (p.stat().st_mode & 0o777)).encode() + b"\0" + p.read_bytes())
        elif p.is_dir():
            h.update(b"D\0" + rel.encode())
    return h.hexdigest()


class Crash(Exception):
    pass


class Run:
    """One apply/rollback over real directories. `crash_after` counts durable effects; the model dies after that many."""

    def __init__(self, dest, state, pl, texts, private, decisions, crash_after=None, torn=False, real_root=None):
        self.real_root = real_root
        self.dest, self.state, self.pl, self.texts, self.private = Path(dest), Path(state), pl, texts, private
        self.decisions = decisions
        self.crash_after, self.torn, self.n = crash_after, torn, 0
        self.mdir = self.state / "migrations" / pl["planId"]
        self.clock = 0

    def effect(self):
        if self.crash_after is not None and self.n >= self.crash_after:
            raise Crash()
        self.n += 1

    def now(self):
        self.clock += 1
        return f"2026-12-20T12:00:{self.clock:02d}Z"

    def write(self, path, data, mode=0o644):
        self.effect_pre = self.crash_after is not None and self.n >= self.crash_after
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".aibox-tmp")
        if self.effect_pre:
            if self.torn:
                tmp.write_bytes(data[: len(data) // 2])
            raise Crash()
        tmp.write_bytes(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        self.n += 1

    def journal(self, event, **kw):
        if self.crash_after is not None and self.n >= self.crash_after:
            if self.torn:
                fd = os.open(self.mdir / "journal.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                with os.fdopen(fd, "ab") as f:
                    f.write(b'{"seq":')
            raise Crash()
        rec = {"seq": len(read_journal(self.mdir / "journal.jsonl")) + 1, "event": event, "at": self.now(), **kw}
        self.mdir.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.mdir / "journal.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "ab") as f:
            f.write((canon(rec) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
        self.n += 1

    def records(self):
        return segment(read_journal(self.mdir / "journal.jsonl"))

    # the effects of apply, in order
    def apply(self):
        pl, d = self.pl, self.dest
        recs = self.records()
        if recs and recs[-1]["event"] == "rolled_back":
            recs = []
        if any(r["event"] == "committed" for r in recs):
            return "no_change"
        done = {(r["event"], r.get("path")) for r in recs}
        if not recs:
            self.write(self.mdir / "manifest.json", pretty(pl).encode(), 0o600)
            self.journal("begin", planDigest=pl["confirmation"]["digest"])
        stage = d / f".aibox-stage-{pl['planId']}"
        outs = [o for o in pl["outputs"] if o["action"] in ("create", "replace")]
        for o in outs:
            if o["action"] == "replace" and ("backup", o["path"]) not in done:
                data = (d / o["path"]).read_bytes()
                self.write(self.mdir / "backup" / o["path"], data, 0o600)
                self.journal("backup", path=o["path"], sha256=sha(data), mode="0%o" % ((d / o["path"]).stat().st_mode & 0o777))
        for p in pl["privateOutputs"]:
            if not (self.mdir / p["path"]).is_file():
                self.write(self.mdir / p["path"], self.private[p["path"]].encode(), 0o600)
        for o in outs:
            f = stage / o["path"]
            if not f.is_file() or sha(f.read_bytes()) != o["sha256"]:
                self.write(f, self.texts[o["path"]].encode())
        if ("validated", None) not in done:
            validate_staged(stage, outs, self.texts)
            self.journal("validated")
        if pl["home"]["copy"] and ("home", None) not in done:
            self.copy_home()
            self.journal("home", path=None)
        for o in outs:
            tgt = d / o["path"]
            if tgt.is_file() and sha(tgt.read_bytes()) == o["sha256"]:
                continue
            self.effect()
            tgt.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / o["path"], tgt)
            self.journal("activated", path=o["path"], sha256=o["sha256"])
        for o in outs:
            assert sha((d / o["path"]).read_bytes()) == o["sha256"]
        self.journal("verified")
        shutil.rmtree(stage, ignore_errors=True)
        self.journal("committed")
        return "succeeded"

    def copy_home(self):
        hm = self.pl["home"]
        src = Path(hm["source"].replace(self.pl["source"]["root"], str(self.real_root)))
        dst = Path(hm["copy"]["destination"])
        gen = {g["path"] for g in hm["generated"] if g["state"] == "unmodified"}
        for p in sorted(src.rglob("*")):
            rel = p.relative_to(src).as_posix()
            if p.is_symlink() or rel in gen or rel == ".ssh" or rel.startswith(".ssh/"):
                continue
            if p.is_dir():
                (dst / rel).mkdir(parents=True, exist_ok=True)
            elif p.is_file():
                self.write(dst / rel, p.read_bytes(), p.stat().st_mode & 0o777)
                assert sha((dst / rel).read_bytes()) == sha(p.read_bytes())

    def rollback(self):
        pl, d = self.pl, self.dest
        recs = self.records()
        if not recs:
            return {"outcome": "failed", "code": "plan_not_found", "conflicts": []}
        if any(r["event"] == "rolled_back" for r in recs):
            return {"outcome": "no_change", "conflicts": []}
        backups = {r["path"]: r for r in recs if r["event"] == "backup"}
        conflicts = []
        committed = any(r["event"] in ("activated", "committed") for r in recs)
        for o in pl["outputs"]:
            tgt = d / o["path"]
            if o["action"] not in ("create", "replace") or not tgt.exists():
                continue
            cur = sha(tgt.read_bytes())
            before = o["before"]
            if cur not in (o["sha256"], before) and o["path"] not in self.decisions["rollback"]["overwrite"]:
                conflicts.append(finding("edited_after_migration", "digest differs from plan and backup", o["path"], "dest:" + o["path"]))
        if conflicts:
            return {"outcome": "refused", "conflicts": conflicts}
        for o in pl["outputs"]:
            tgt = d / o["path"]
            if o["action"] == "create" and tgt.exists():
                if sha(tgt.read_bytes()) != o["sha256"]:
                    self.write(self.mdir / "rollback-saved" / o["path"], tgt.read_bytes(), 0o600)
                self.effect()
                tgt.unlink()
                prune_empty(tgt.parent, d)
            elif o["action"] == "replace" and o["path"] in backups:
                cur = sha(tgt.read_bytes())
                if cur == o["before"]:
                    continue
                if cur != o["sha256"]:
                    self.write(self.mdir / "rollback-saved" / o["path"], tgt.read_bytes(), 0o600)
                data = (self.mdir / "backup" / o["path"]).read_bytes()
                self.write(tgt, data, int(backups[o["path"]]["mode"], 8))
        if pl["home"]["copy"]:
            dst = Path(pl["home"]["copy"]["destination"])
            if dst.exists():
                self.effect()
                shutil.rmtree(dst)
        for p in d.glob(".aibox-stage-*"):
            self.effect()
            shutil.rmtree(p, ignore_errors=True)
        for p in list(d.rglob("*.aibox-tmp")):
            p.unlink()
        self.journal("rolled_back")
        return {"outcome": "succeeded", "conflicts": []}


def read_journal(path):
    """The records of a journal; a torn last line (a crash during the append) ends the list."""
    out = []
    if Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                break
    return out


def segment(recs):
    """Records since the last `begin`: a plan that was rolled back can be applied again."""
    idx = [i for i, r in enumerate(recs) if r["event"] == "begin"]
    return recs[idx[-1]:] if idx else []


def prune_empty(p, stop):
    while p != stop and p.is_dir() and not any(p.iterdir()):
        p.rmdir()
        p = p.parent


def validate_staged(stage, outs, texts):
    for o in outs:
        if o["kind"] in ("definition",):
            d = json.loads(texts[o["path"]])
            errs = list(CUSTOM_V.iter_errors(d["customizations"]["aibox"]))
            assert not errs, errs[0].message
            assert "build" in d and "image" not in d
            assert (stage / o["path"]).is_file()
    for o in outs:
        if o["kind"] == "definition":
            ref = json.loads(texts[o["path"]])["build"]["dockerfile"]
            base = (stage / o["path"]).parent
            target = (base / ref)
            names = {Path(x["path"]).as_posix() for x in outs}
            assert (target.resolve().relative_to(stage.resolve()).as_posix() in names), "dockerfile reference"


def recover_state(dest, state, planid):
    """The reconcile step before a resume or a rollback: remove torn temporary files; a torn journal line is ignored by records()."""
    for p in list(Path(dest).rglob("*.aibox-tmp")) + list((Path(state) / "migrations" / planid).rglob("*.aibox-tmp")):
        p.unlink()


# ------------------------------------------------------------------ the operations (apply and rollback requests)
def journal_state(state, planid):
    ev = [r["event"] for r in segment(read_journal(Path(state) / "migrations" / planid / "journal.jsonl"))]
    return "none" if not ev else "rolled_back" if "rolled_back" in ev else "committed" if "committed" in ev else "in_progress"


def other_in_progress(state, planid, dest_display):
    base = Path(state) / "migrations"
    for d in sorted(base.glob("mg-*")) if base.is_dir() else []:
        if d.name != planid and journal_state(state, d.name) == "in_progress":
            m = json.loads((d / "manifest.json").read_text()) if (d / "manifest.json").is_file() else {}
            if m.get("destination", {}).get("root") == dest_display:
                return d.name
    return None


def err(code, category, message, next_action, retryable=False):
    return {"code": code, "category": category, "message": message, "retryable": retryable, "nextAction": next_action}


def resume_conflicts(manifest, now, dest):
    """What a resume must hold: the sources and the content of every output are those of the confirmed plan, every file is in its before or after state."""
    out = []
    if manifest["source"]["files"] != now["source"]["files"] or manifest["decisions"] != now["decisions"]:
        out.append("source")
    if [(o["path"], o["sha256"]) for o in manifest["outputs"]] != [(o["path"], o["sha256"]) for o in now["outputs"]] or manifest["privateOutputs"] != now["privateOutputs"]:
        out.append("source")
    if out:
        return out
    for o in manifest["outputs"]:
        f = Path(dest) / o["path"]
        cur = sha(f.read_bytes()) if f.is_file() else None
        if o["action"] in ("create", "replace") and cur not in (o["sha256"], o["before"]):
            out.append(o["path"])
    return out


def apply_op(root, case, state, digest, planid=None, crash_after=None, torn=False, request="req-2"):
    """`migrate_apply`: returns (envelope, run or None). A crash raises Crash after the durable effects it counted."""
    res = plan(root, case)
    if "error" in res:
        return envelope("migrate_apply", "failed", error=res["error"], request=request), None
    p = res["plan"]
    pid = "mg-" + digest[7:27]
    if planid is not None and planid != pid:
        return envelope("migrate_apply", "failed", error=err("plan_not_found", "invalid_input", "No plan with that identifier is recorded for this project.", "inspect_operation"), request=request), None
    js = journal_state(state, pid)
    dest = Path(case["destinationDir"]) if p["destination"]["mode"] == "new_tree" else Path(root)
    if js in ("in_progress", "committed"):
        manifest = json.loads((Path(state) / "migrations" / pid / "manifest.json").read_text())
        if js == "committed":
            bad = [o["path"] for o in manifest["outputs"] if o["action"] in ("create", "replace") and not (dest / o["path"]).is_file() or
                   o["action"] in ("create", "replace") and sha((dest / o["path"]).read_bytes()) != o["sha256"]]
            if bad:
                return envelope("migrate_apply", "refused", manifest, err("migration_conflict", "incompatible", f"{len(bad)} migrated file(s) changed after the migration.", "edit_configuration"), conflicts=[finding("edited_after_migration", "digest differs from plan", x, "dest:" + x) for x in bad], request=request), None
            return envelope("migrate_apply", "no_change", manifest, activated=True, request=request), None
        bad = resume_conflicts(manifest, p, dest)
        if bad == ["source"]:
            return envelope("migrate_apply", "failed", error=err("input_changed", "invalid_input", "A source file changed since the plan; the plan cannot be resumed.", "retry_with_new_input"), request=request), None
        if bad:
            return envelope("migrate_apply", "refused", manifest, err("migration_conflict", "incompatible", f"{len(bad)} file(s) are neither in their before nor in their planned state.", "inspect_operation"), conflicts=[finding("edited_after_migration", "neither before nor planned", x, "dest:" + x) for x in bad], request=request), None
        run = Run(dest, state, manifest, res["_texts"], res["_private"], manifest["decisions"], crash_after, torn, real_root=root)
        recover_state(dest, state, pid)
        run.apply()
        return envelope("migrate_apply", "succeeded", manifest, activated=True, request=request), run
    if digest != p["confirmation"]["digest"]:
        return envelope("migrate_apply", "failed", error=err("input_changed", "invalid_input", "The confirmed digest differs from the plan of the current sources.", "retry_with_new_input"), request=request), None
    if p["counts"]["blockers"]:
        return envelope("migrate_apply", "refused", p, err("migration_conflict", "incompatible", f"The plan has {p['counts']['blockers']} blocking finding(s).", "edit_configuration"), request=request), None
    other = other_in_progress(state, p["planId"], p["destination"]["root"])
    if other:
        return envelope("migrate_apply", "refused", p, err("recovery_required", "incompatible", f"Plan {other} is in progress for this destination; resume or roll it back first.", "inspect_operation"), request=request), None
    if not p["counts"]["create"] and not p["counts"]["replace"] and not p["privateOutputs"] and not p["home"]["copy"]:
        return envelope("migrate_apply", "no_change", p, activated=True, request=request), None
    dest.mkdir(parents=True, exist_ok=True)
    run = Run(dest, state, p, res["_texts"], res["_private"], p["decisions"], crash_after, torn, real_root=root)
    recover_state(dest, state, p["planId"])
    run.apply()
    return envelope("migrate_apply", "succeeded", p, activated=True, request=request), run


def rollback_from_manifest(root, state, planid, dest, decisions, crash_after=None, torn=False, request="req-3", real_root=None):
    mp = Path(state) / "migrations" / planid / "manifest.json"
    if not mp.is_file():
        return envelope("migrate_rollback", "failed", error=err("plan_not_found", "invalid_input", "No plan with that identifier is recorded for this project.", "inspect_operation"), request=request), None
    pl = json.loads(mp.read_text())
    if journal_state(state, planid) == "none":
        return envelope("migrate_rollback", "no_change", pl, request=request), None
    recover_state(dest, state, planid)
    run = Run(dest, state, pl, {}, {}, decisions, crash_after, torn, real_root=root)
    r = run.rollback()
    if r["outcome"] == "refused":
        return envelope("migrate_rollback", "refused", pl, err("migration_conflict", "incompatible", f"{len(r['conflicts'])} file(s) changed after the migration; nothing was restored.", "edit_configuration"), conflicts=dedupe(r["conflicts"]), request=request), run
    if r["outcome"] == "no_change":
        return envelope("migrate_rollback", "no_change", pl, request=request), run
    return envelope("migrate_rollback", "succeeded", pl, request=request, activated=False), run
