"""The v0 mapping catalogue of v0-migration@v1 (roadmap V1-20) and its derivation from the v0 source.

Every v0 input that a migration can meet is one row with exactly one disposition: converted, kept, manual or dropped.
The rows come from two places only: the ledger of the v0 parity inventory (`ledger/v0-parity`, 265 configuration rows
and 98 tool rows) and the v0 source at the recorded commit (`v0_baseline.COMMIT`), read with `git show`, never from the
branch tip. `expected_from_v0()` derives the identifier sets that the source holds; `build()` derives the catalogue;
scripts/spec/check-v0-migration-fixtures.py proves that the two agree.
"""
import functools
import json
import re
import subprocess

import v0_baseline
from spec_paths import LEDGER, REPO, TOOL_CATALOG, V0_MIGRATION, WORKSPACE_THEME

COMMIT = v0_baseline.COMMIT
LEDGER_BASELINE = "9061bf76d2a1f6ac3c7093d8c605bcc4de7eddf6"
DISPOSITIONS = ("converted", "kept", "manual", "dropped")


COMPAT_TAG = "v0.35.7"
COMPAT_FILES = ["cli/src/config.rs", "cli/src/lock.rs", "cli/src/runtime_home.rs", "cli/src/env.rs"]
DERIVED_PATH = V0_MIGRATION / "catalog/v0-derived.json"


class V0Unavailable(RuntimeError):
    pass


def show(path, commit=COMMIT):
    try:
        r = subprocess.run(["git", "-C", str(REPO), "show", f"{commit}:{path}"], capture_output=True, text=True)
    except OSError as e:
        raise V0Unavailable(str(e))
    if r.returncode:
        raise V0Unavailable(f"{commit}:{path} not readable: {r.stderr.strip()[:120]}")
    return r.stdout


def ls_tree(prefix, commit=COMMIT):
    r = subprocess.run(["git", "-C", str(REPO), "ls-tree", "-r", "--name-only", commit, prefix], capture_output=True, text=True)
    if r.returncode:
        raise V0Unavailable(f"git ls-tree {commit} {prefix} failed: {r.stderr.strip()[:120]}")
    return [x for x in r.stdout.splitlines() if x]


def live_available():
    try:
        show("cli/src/lock.rs")
        return True
    except V0Unavailable:
        return False


# ------------------------------------------------------------------ configuration rows (ledger)
# (regex over the ledger path, disposition, v1 place, transform, reason, class)
CFG_RULES = [
    (r"^(apiVersion|kind|aibox\.config_schema)$", "dropped", "migration manifest `v0.apiVersion`, `v0.kind`, `v0.configSchema` (recorded, never emitted)", "record_discriminator",
     "v0 discriminator: validated against the supported values and recorded; no Dev Container property carries it", "cfg.meta"),
    (r"^aibox\.profile$", "dropped", "none", "none",
     "v0 reads it only for the addon compatibility warning (addon_loader.rs `addon_profile_compatibility_warnings`) and changes no generated file; chapter 19 assigns it a Template choice that v0 never made", "cfg.meta"),
    (r"^(aibox\.project_name|metadata\.name|container\.name)$", "converted", "`name` of the default definition (display name; the first non-empty of aibox.project_name, metadata.name, container.name)", "display_name",
     "chapter 19: the Dev Container name is a display name; a native container name is never derived from it", "cfg.identity"),
    (r"^(aibox\.base|image\.base|container\.image\.base)$", "converted", "the Template Dockerfile of `minimal` (Debian, pinned by digest), unchanged", "base_image",
     "the only v0 base is debian (BaseImage); the starter Dockerfile pins it", "cfg.image"),
    (r"^(aibox\.version|image\.version|container\.image\.version)$", "dropped", "migration manifest `v0.imageVersion` (recorded)", "record_image_version",
     "a v0 release tag cannot be reproduced; v1 pins the base image by digest in the Dockerfile (chapter 19: record the original value)", "cfg.image"),
    (r"^container\.user$", "converted", "`containerUser`, `remoteUser`, the home mount target and the build argument `USERNAME` of the Template Dockerfile (user `root`: manual finding `root_user_manual`)", "user_home",
     "chapter 19: preserve UID/GID semantics and the home path (/root for root, else /home/<user>)", "cfg.container"),
    (r"^container\.hostname$", "converted", "`runArgs` entry `--hostname=<value>`", "hostname", "chapter 19: single-container definition", "cfg.container"),
    (r"^container\.environment$", "converted", "`containerEnv` (non-secret values only; a secret-shaped value is a blocker)", "team_environment", "chapter 19; never a committed secret", "cfg.container"),
    (r"^container\.extra_volumes\[\]\.(source|target|read_only)$", "converted", "`mounts` entry of the default definition (bind; `readonly` when read_only)", "extra_volume", "chapter 19: source, target and read-only preserved; `~` becomes ${localEnv:HOME}", "cfg.container"),
    (r"^container\.(lifecycle\.)?keepalive$", "converted", "`postStartCommand.keepalive` (the v0 command, verbatim)", "keepalive", "chapter 19: merged with existing lifecycle commands, neither dropped", "cfg.container"),
    (r"^container\.(lifecycle\.)?post_create_command$", "converted", "`postCreateCommand` (string as in v0)", "post_create", "chapter 19: never run during migration", "cfg.container"),
    (r"^container\.paths\.devcontainer_json$", "converted", "output path of the default definition (must be `.devcontainer/devcontainer.json`)", "path_definition", "any other path is a blocker (unsupported_output_path)", "cfg.paths"),
    (r"^container\.paths\.dockerfile$", "converted", "`build.dockerfile` and the output path of the Dockerfile (must be `.devcontainer/Dockerfile`)", "path_dockerfile", "any other path is a blocker (unsupported_output_path)", "cfg.paths"),
    (r"^container\.paths\.docker_compose$", "dropped", "none (the v0-generated Compose file stays in place, unreferenced)", "none", "the v1 definition is a single container; the file is v0-generated and is needed for rollback", "cfg.paths"),
    (r"^container\.paths\.docker_compose_override$", "manual", "report `compose_override_manual` when the file exists", "report_compose_override", "user-owned content of a Compose topology that the converted definition does not use (chapter 19, no unimplemented include)", "cfg.paths"),
    (r"^container\.paths\.dockerfile_local$", "converted", "layers appended verbatim to the Template Dockerfile, between `USER root` and `USER ${USERNAME}`", "dockerfile_local", "chapter 19: an explicitly composed native Dockerfile input", "cfg.paths"),
    (r"^container\.paths\.local_env$", "converted", "`runArgs` entry `--env-file=${localWorkspaceFolder}/<path>`; the file and its values stay where they are", "local_env_reference", "chapter 19: private values stay in an ignored env file; nothing is copied", "cfg.paths"),
    (r"^container\.resource_thresholds\.", "converted", "`customizations.aibox.diagnostics.<leaf>`", "diagnostics", "chapter 19: units and absent/null semantics preserved", "cfg.diagnostics"),
    (r"^customization\.", "converted", "`customizations.aibox.workspace.<suffix>`", "workspace", "chapter 19: the closed vocabulary, after canonicalization of aliases", "cfg.workspace"),
    (r"^(ai\.harness_order|ai\.harnesses|ai\.providers|ai\.harnesses\[\]\.harness|ai\.harness\.\{key\}\.enabled|ai\.harnesses\[\]\.enabled)$", "converted", "`customizations.aibox.harnesses.order` and `launch.<id>.enabled`", "harness_launch", "harness-state@v2 v0Mapping.rowGroups.selection", "cfg.harness"),
    (r"^(ai\.harness\.\{key\}\.(install|version)|ai\.harnesses\[\]\.(install|version))$", "converted", "`features` entry of the harness Feature `ai/<id>` and its option `version` (`install = false`: no Feature, `harness_install_false`)", "harness_feature", "harness-state@v2 v0Mapping.rowGroups.selection; installation is independent of launch", "cfg.harness"),
    (r"^ai\.model_providers$", "dropped", "none", "none", "native harness provider choice; v1 has no aibox input (harness-state@v2 v0Mapping.rowGroups.selection)", "cfg.harness"),
    (r"^(ai\.execution\.|ai\.harness\.\{key\}\.execution\.|ai\.mcp\.permissions\.|mcp\.permissions\.|security\.acknowledge_seccomp_unconfined)", "manual", "report `authority_request` with the v0 value; no file is written", "report_authority", "harness-state@v2 v0Mapping.rowGroups.authorityRequests: a v0 value is a request, never a grant", "cfg.authority"),
    (r"^(ai\.mcp\.gateway\.|mcp\.gateway\.)", "manual", "report `gateway_manual` with the v0 value", "report_gateway", "launch arguments belong to the Feature that the publisher ships (processkit-integration@v1 v0Mapping)", "cfg.mcp"),
    (r"^(ai\.mcp\.servers\[\]|mcp\.servers\[\])\.(name|command|args|env)$", "converted", "entry of the managed-entries document `.devcontainer/aibox-migration/managed-entries.json` (owner `migration`); `env` becomes `envPassthrough`, the variable names only", "team_mcp_server", "harness-state@v2 v0Mapping.rowGroups.mcpServers", "cfg.mcp"),
    (r"^local\.mcp\.servers\[\]\.(name|command|args|env)$", "converted", "entry of the private managed-entries document in the migration state directory (owner `migration`); never a project file", "local_mcp_server", "harness-state@v2 v0Mapping.rowGroups.mcpServers: private entries never go into project files", "cfg.local"),
    (r"^local\.mcp\.(gateway|permissions)\.", "dropped", "none", "none", "v0 parses the table and never applies it (config.rs AiboxLocalConfig: only `servers` is read by `load_or_default`); ledger and harness-state@v2 class it as a request, the code ignores it", "cfg.local"),
    (r"^local\.container\.environment$", "converted", "`runArgs` entry `--env-file` of the existing ignored env file; values stay in that file", "local_env_reference", "chapter 19: private values stay in ignored native files", "cfg.local"),
    (r"^local\.container\.extra_volumes\[\]\.", "manual", "private note `local-mounts.json` in the migration state directory", "report_local_mounts", "chapter 19: personal paths are not promoted into committed defaults and a single-container definition has no ignored mount file", "cfg.local"),
    (r"^(audio|container\.audio)\.", "converted", "audio Feature selection and native members as the `converter` of audio-bridge@v1", "audio", "audio-bridge@v1 AU-111", "cfg.audio"),
    (r"^latex\.preview\.(enabled|engine|bind|port|allow_public)$", "manual", "report `latex_preview_manual` with the v0 values; the Compose recipe of workspace-preview@v3 is the destination", "report_latex_preview", "chapter 19: service presence, image, binding and port belong only to native Compose; the choice of a Compose topology is the operator's", "cfg.latex"),
    (r"^latex\.", "converted", "`customizations.aibox.latex.<suffix>`", "latex", "chapter 19: local build intent", "cfg.latex"),
    (r"^integrations\.github\.credential_helper$", "manual", "report `credential_helper_manual` with the v0 value", "report_credential_helper", "chapter 19: a Git credential helper is user-owned native configuration; migration never overrides it", "cfg.integrations"),
    (r"^apply\.(preserve|purge)_disabled_harness_state$", "manual", "report `purge_not_carried` (retention only)", "report_retention", "harness-state@v2 D12: state is always kept; the behaviour change needs acknowledgement", "cfg.retention"),
    (r"^addons\.", "converted", "`features` entries of the selected Features and their options (per ADDON rows)", "addons", "chapter 19 tool installation realization", "cfg.addons"),
    (r"^(agents\.|ai\.agents\.|context\.|processkit\.|process\.packages$|skills\.)", None, None, None, None, "cfg.processkit"),
]
PROCESSKIT_DROPPED = {"CFG:context.mode", "CFG:processkit.context.mode"}


def _processkit_row(cid):
    if cid in PROCESSKIT_DROPPED:
        return ("dropped", "none", "none", "aibox has no processkit mode; harness-only is the only aibox state (processkit-integration@v1 v0Mapping)")
    return ("manual", "report `processkit_recommendation` (the publisher Feature and its options)", "report_processkit",
            "processkit-integration@v1 migrationHandoff: a recommendation, never an installation; aibox invents no reference")


def cfg_rows():
    led = json.loads((LEDGER / "configuration.json").read_text())
    rows = []
    for r in led:
        path = r["path"]
        cid = r["id"]
        for rx, disp, target, tr, why, cls in CFG_RULES:
            if re.search(rx, path):
                if disp is None:
                    disp, target, tr, why = _processkit_row(cid)
                rows.append({"id": cid, "kind": "cfg", "class": cls, "path": path, "aliases": r.get("aliases") or [],
                             "source": {"file": "cli/src/config.rs", "line": int(r["source"].rsplit("#L", 1)[1])},
                             "disposition": disp, "target": target, "transform": tr, "reason": why})
                break
        else:
            raise RuntimeError(f"no rule for {cid}")
    return rows


# ------------------------------------------------------------------ lock rows
LOCK_FIELDS = [
    ("aibox.cli_version", "converted", "migration manifest `v0.pinnedVersion` (the version to roll back to)", "pin_version", "chapter 12: pinned-v0 rollback"),
    ("aibox.synced_at", "dropped", "none", "none", "timestamp of the last v0 sync"),
    ("processkit.source", "manual", "report `processkit_recommendation`", "report_processkit", "processkit-integration@v1 migrationHandoff"),
    ("processkit.version", "manual", "report `processkit_recommendation`", "report_processkit", "processkit-integration@v1 migrationHandoff"),
    ("processkit.src_path", "dropped", "none", "none", "aibox keeps no processkit lock (processkit-integration@v1 v0Mapping)"),
    ("processkit.branch", "dropped", "none", "none", "aibox keeps no processkit lock"),
    ("processkit.resolved_commit", "dropped", "none", "none", "aibox keeps no processkit lock"),
    ("processkit.release_asset_sha256", "dropped", "none", "none", "the digest of the Feature reference replaces it"),
    ("processkit.installed_at", "dropped", "none", "none", "aibox keeps no processkit lock"),
    ("processkit.processkit_install_hash", "dropped", "none", "none", "aibox keeps no processkit lock"),
    ("processkit.mcp_config_hash", "dropped", "none", "none", "deprecated since v0.19.3; aibox keeps no processkit lock"),
    ("addons.resolved_at", "dropped", "none", "none", "timestamp of the last tool resolution"),
    ("addons.tools.{tool}", "converted", "the effective version hint of an unversioned tool (used only when it is in the Feature option enum)", "lock_tool_version", "chapter 19: effective values, not upstream defaults"),
    ("addons.previous_selection.{addon}", "dropped", "none", "none", "v0 bookkeeping for the removal of deselected addons"),
    ("runtime_home.generated_at", "dropped", "none", "none", "timestamp of the last v0 home generation"),
    ("runtime_home.files.{path}", "dropped", "none (consumed by the plan to tell v0-generated home files from user files)", "classify_home_files", "bookkeeping of v0 regeneration"),
    ("harnesses.recorded_at", "dropped", "none", "none", "timestamp of v0 harness bookkeeping"),
    ("harnesses.previous_selection", "dropped", "none", "none", "v0 bookkeeping for the removal of deselected harnesses"),
    ("legacy.flat", "converted", "read as the sectioned shape (source, version, src_path, branch, resolved_commit, release_asset_sha256, installed_at)", "read_flat_lock", "lock.rs `migrate_legacy_lock`: the v0.16 flat shape"),
    ("legacy.aibox-version", "converted", "migration manifest `v0.pinnedVersion` when the lock has none", "pin_version", "lock.rs: the legacy `.aibox-version` file"),
]


def lock_rows():
    return [{"id": f"LOCK:{p}", "kind": "lock", "class": "lock", "path": p, "source": {"file": "cli/src/lock.rs"}, "disposition": d, "target": t, "transform": tr, "reason": why}
            for p, d, t, tr, why in LOCK_FIELDS]


def expected_lock_fields_live():
    """Fields of the lock structs of the v0 source (pub struct ... { pub name: ... })."""
    src = show("cli/src/lock.rs").split("#[cfg(test)]")[0]
    out = {}
    for m in re.finditer(r"pub struct (\w+) \{(.*?)\n\}", src, re.S):
        out[m.group(1)] = re.findall(r"^\s+pub (\w+):", m.group(2), re.M)
    return out


# ------------------------------------------------------------------ tool rows
def parse_addons_live(commit=COMMIT):
    """(recipe, [(tool, default_enabled, default_version, supported)]) of every addon YAML at the commit; block and flow style."""
    out = {}
    for path in ls_tree("addons", commit):
        if not path.endswith(".yaml"):
            continue
        text = show(path, commit)
        name = re.search(r"^name:\s*\"?([^\"\s]+)", text, re.M).group(1)
        body = re.search(r"^tools:\s*\n(.*?)(?=^\S)", text + "\nz", re.M | re.S)
        tools = []
        if body:
            chunks = re.split(r"^\s+-\s+(?=\{|name:)", body.group(1), flags=re.M)[1:]
            for c in chunks:
                c = c.strip().strip("{}").replace("\n", ",")
                nm = re.search(r"name:\s*\"?([^\",\s]+)", c).group(1)
                de = re.search(r"default_enabled:\s*(true|false)", c)
                dv = re.search(r"default_version:\s*\"([^\"]*)\"", c)
                sv = re.search(r"supported_versions:\s*\[([^\]]*)\]", c)
                tools.append((nm, (de.group(1) == "true") if de else True, dv.group(1) if dv else "", re.findall(r"\"([^\"]+)\"", sv.group(1)) if sv else []))
        req = re.search(r"^requires:\s*(\[[^\]]*\]|\n(?:\s+-\s+\S+\n?)+)", text, re.M)
        requires = re.findall(r"[A-Za-z][\w-]*", req.group(1)) if req else []
        groups = {}
        gm = re.search(r"^groups:\s*\n((?:\s+\S+:\s*\S+\n)+)", text, re.M)
        if gm:
            groups = dict(re.findall(r"^\s+(\S+):\s*(\S+)$", gm.group(1), re.M))
        out[name] = {"tools": tools, "requires": requires, "groups": groups, "file": path}
    return out


def parse_addons():
    """The recipes of the v0 addon YAML: the snapshot of the derivation (the same data in a `git archive` export)."""
    return {n: {**a, "tools": [tuple(t) for t in a["tools"]]} for n, a in derived()["addons"].items()}


def addon_rows():
    cat = json.loads((TOOL_CATALOG / "catalog/v1-05-features.json").read_text())
    by_row = {}
    for f in cat["features"]:
        for t in f["tools"]:
            for r in t["rows"]:
                by_row[r] = f
    removed = {x["row"]: x for x in cat["removed"]}
    compat = {}
    for n in cat["compatibilityNotes"]:
        for r in n["rows"]:
            compat[r] = n["id"]
    rows = []
    for recipe, a in sorted(parse_addons().items()):
        for tool, de, dv, sv in a["tools"]:
            rid = f"ADDON:{recipe}/{tool}"
            row = {"id": rid, "kind": "addon", "class": "addon", "path": f"addons.{recipe}.tools.{tool}", "source": {"file": a["file"]},
                   "v0": {"defaultEnabled": de, "defaultVersion": dv, "supportedVersions": sv}}
            if rid in removed:
                row.update({"disposition": "dropped", "target": "none", "transform": "none", "reason": removed[rid]["reason"], "decision": removed[rid]["decision"]})
            elif rid in by_row:
                f = by_row[rid]
                opt = f["options"].get("version")
                if "upstream" in f:
                    ref, fixed = f["upstream"]["ref"], f["upstream"]["options"]
                else:
                    ref, fixed = f"{cat['registry']}/{f['id']}:{f['featureVersion'].split('.')[0]}", {}
                row.update({"disposition": "converted", "target": f"`features` entry `{ref}`" + (" option `version`" if opt else ""),
                            "transform": "feature_selection", "reason": "tool-catalog@v1 owner decision for the row",
                            "feature": f["id"], "featureRef": ref, "fixedOptions": fixed, "shape": f["role"],
                            "versionEnum": opt["enum"] if opt else [], "versionDefault": opt["default"] if opt else None})
                if rid in compat:
                    row["compat"] = compat[rid]
            else:
                raise RuntimeError(f"{rid} has no feature and no removal in tool-catalog@v1")
            rows.append(row)
    return rows


# ------------------------------------------------------------------ themes, prompts, layouts, harnesses
def theme_rows():
    rows = []
    th = json.loads((WORKSPACE_THEME / "catalog/themes.json").read_text())["variants"]
    for t in th:
        rows.append({"id": f"THEME:{t['id']}", "kind": "theme", "class": "theme", "path": t["id"], "source": {"file": "cli/src/config.rs"},
                     "disposition": "converted", "target": "`customizations.aibox.workspace.theme` / `mode` / `variant`", "transform": "theme_name",
                     "reason": "workspace-theme@v1 TH-026: every concrete v0 name maps to one (family, mode, variant)",
                     "to": {"theme": t["family"], "mode": None if t["id"] == t["family"] else t["mode"], "variant": None if t["id"] == t["family"] else t["variant"]}})  # v0 reads a name that is also a family as the family: mode and variant stay the user's
    return rows


def expected_theme_names_live():
    t = show("cli/src/config.rs")
    block = t[t.index("impl std::fmt::Display for Theme {"):]
    block = block[:block.index("\n}\n")]
    return sorted(re.findall(r'write!\(f, "([^"]+)"\)', block))


PROMPTS = [("default", "default"), ("plain", "plain"), ("minimal", "minimal"), ("nerd-font", "nerd-font"), ("pastel", "pastel"),
           ("powerline-pastel", "powerline-pastel"), ("pastel-powerline", "powerline-pastel"), ("bracketed", "bracketed"), ("arrow", "arrow")]
LAYOUTS = ["dev", "focus", "cowork", "ai"]
HARNESSES = [("claude", "claude"), ("aider", "aider"), ("gemini", "gemini"), ("cursor", "cursor"), ("continue", "continue"), ("copilot", "copilot"),
             ("codex", "codex"), ("openai", "codex"), ("opencode", "opencode"), ("hermes", "hermes"), ("tau", "tau"), ("mistral", None)]


def style_rows():
    rows = []
    for name, to in PROMPTS:
        rows.append({"id": f"PROMPT:{name}", "kind": "prompt", "class": "prompt", "path": name, "source": {"file": "cli/src/config.rs"}, "disposition": "converted",
                     "target": "`customizations.aibox.workspace.prompt`", "transform": "prompt_name", "to": to,
                     "reason": "workspace-theme@v1 TH-053: `pastel-powerline` is a name for the converter only" if name != to else "the preset exists in v1 under the same name"})
    for name in LAYOUTS:
        rows.append({"id": f"LAYOUT:{name}", "kind": "layout", "class": "layout", "path": name, "source": {"file": "cli/src/config.rs"}, "disposition": "converted",
                     "target": "`customizations.aibox.workspace.layout` / `tmux.layout`", "transform": "layout_name", "to": name, "reason": "terminal-workspace@v3: the four layouts keep their names"})
    for name, to in HARNESSES:
        if to:
            rows.append({"id": f"HARNESS:{name}", "kind": "harness", "class": "harness", "path": name, "source": {"file": "cli/src/config.rs"}, "disposition": "converted",
                         "target": "the identity `" + to + "` of harness-state@v2" + (" (host-only, no Feature)" if to == "cursor" else ""), "transform": "harness_id", "to": to,
                         "reason": "harness-state@v2 v0Mapping.identityAliases" if name != to else "the identity exists in v1"})
        else:
            rows.append({"id": f"HARNESS:{name}", "kind": "harness", "class": "harness", "path": name, "source": {"file": "cli/src/config.rs"}, "disposition": "manual",
                         "target": "report `harness_mistral_manual`", "transform": "report_mistral", "to": None,
                         "reason": "harness-state@v2 D1: no CLI; the Python SDK belongs in project dependencies; vibe is a different product and is never inferred"})
    return rows


def expected_style_names_live():
    t = show("cli/src/config.rs")

    def enum_body(name):
        m = re.search(r"pub enum %s \{(.*?)\n\}" % name, t, re.S)
        return re.sub(r"//[^\n]*", "", m.group(1))
    kebab = lambda s: re.sub(r"(?<!^)(?=[A-Z])", "-", s).lower()
    layouts = [kebab(x) for x in re.findall(r"^\s+([A-Z]\w+),", enum_body("ConfigLayout"), re.M)]
    prompts = [kebab(x) for x in re.findall(r"^\s+([A-Z]\w+),", enum_body("StarshipPreset"), re.M)]
    harness = [kebab(x) for x in re.findall(r"^\s+([A-Z]\w+),", enum_body("AiHarness"), re.M)]
    return {"layouts": layouts, "prompts": prompts, "harnesses": harness, "aliases": re.findall(r'alias = "([^"]+)"', enum_body("AiHarness") + enum_body("StarshipPreset"))}


# ------------------------------------------------------------------ project files, home, named environments, generated files
FILE_ROWS = [
    ("LOCAL", ".aibox-local.toml", "converted", "`container.environment` -> private env reference; `container.extra_volumes` -> private note; `mcp.servers` -> private managed-entries document", "local_overlay",
     "config.rs `load_or_default`: the gitignored personal overlay; it is read, never copied and never changed", "local"),
    ("LOCAL", ".aibox-local.env", "kept", "referenced by `runArgs --env-file` and left in place, content never read", "local_env_reference", "generated by v0 from `.aibox-local.toml`; contains the private values", "local"),
    ("GEN", ".devcontainer/devcontainer.json", "converted", "replaced by the default definition after a backup", "replace_generated", "v0-generated (header `// Generated by aibox`)", "generated"),
    ("GEN", ".devcontainer/Dockerfile", "converted", "replaced by the starter Dockerfile (plus appended Dockerfile.local) after a backup", "replace_generated", "v0-generated (header `# Generated by aibox`)", "generated"),
    ("GEN", ".devcontainer/docker-compose.yml", "kept", "left in place, unreferenced", "none", "v0-generated; rollback and v0 `aibox apply` need it", "generated"),
    ("GEN", ".devcontainer/docker-compose.override.yml", "manual", "report `compose_override_manual`", "report_compose_override", "user-owned override of the v0 Compose topology", "generated"),
    ("GEN", ".devcontainer/Dockerfile.local", "converted", "appended to the Template Dockerfile as root layers", "dockerfile_local", "user-owned layers", "generated"),
    ("GEN", ".aibox-version", "kept", "left in place; read as a pin only when the lock has none", "pin_version", "legacy version marker", "generated"),
    ("GEN", ".mcp.json", "kept", "left in place (v0-generated MCP client file; the v1 merge owns its entries by marker)", "none", "harness-state@v2 mcp.supported.claude", "generated"),
    ("GEN", ".cursor/mcp.json", "kept", "left in place", "none", "harness-state@v2 mcp.supported.cursor", "generated"),
    ("GEN", ".gemini/settings.json", "kept", "left in place", "none", "harness-state@v2 mcp.supported.gemini", "generated"),
    ("GEN", ".codex/config.toml", "kept", "left in place", "none", "harness-state@v2 mcp.supported.codex", "generated"),
    ("GEN", ".codex/hooks.json", "kept", "left in place", "none", "v0-generated hook registration; the v1 merge owns hooks by marker", "generated"),
    ("GEN", ".continue/mcpServers", "kept", "left in place", "none", "harness-state@v2 mcp.supported.continue", "generated"),
    ("GEN", ".claude/settings.local.json", "kept", "left in place; its v0-generated permission entries are reported through the permission rows", "none", "v0 mcp_registration permission file", "generated"),
    ("GEN", "AGENTS.md", "kept", "untouched (processkit-integration@v1 PK-153)", "none", "project instruction file", "generated"),
    ("GEN", "CLAUDE.md", "kept", "untouched", "none", "provider pointer file", "generated"),
    ("GEN", "context", "kept", "untouched", "none", "processkit content tree", "generated"),
    ("ENV", ".aibox-env/state.toml", "converted", "names the current environment: the live files become the default definition", "env_current", "env.rs STATE_FILE", "environment"),
    ("ENV", ".aibox-env/<name>/aibox.toml", "converted", "`.devcontainer/environments/<safe-name>/devcontainer.json`", "env_definition", "env.rs ENV_FILES", "environment"),
    ("ENV", ".aibox-env/<name>/AGENTS.md", "kept", "left in place; listed in the private export manifest with hash and mode", "env_export", "env.rs ENV_FILES", "environment"),
    ("ENV", ".aibox-env/<name>/CLAUDE.md", "kept", "left in place; listed in the private export manifest", "env_export", "env.rs ENV_FILES", "environment"),
    ("ENV", ".aibox-env/<name>/context", "kept", "left in place; listed in the private export manifest", "env_export", "env.rs ENV_CONTEXT_DIR (without `shared/`)", "environment"),
    ("ENV", "context/shared", "kept", "never part of a snapshot; untouched", "none", "env.rs SHARED_DIR is the directory `context/shared`, excluded from snapshots", "environment"),
]
HOME_ENTRIES = [(".ssh", "manual", "mounted read-only as v0 did; never copied; `home_credentials_retained`", "report_home_credentials", "private keys: the v1 transfer recipes of credential-transfer@v2 replace the v0 mount"),
                (".claude.json", "kept", "personal account state; retained or copied by mode", "home_state", "Claude Code account state"),
                (".asoundrc", "dropped", "none", "none", "v0-generated; the audio recipe of audio-bridge@v1 supplies the ALSA bridge"),
                (".config", "kept", "personal XDG configuration (git, gh, user files); retained or copied by mode", "home_state", "XDG config home"),
                (".cache", "kept", "cache; retained or copied by mode", "home_state", "XDG cache home"),
                (".local", "kept", "XDG data and state; retained or copied by mode", "home_state", "XDG local data"),
                (".vim", "kept", "Vim configuration and undo history", "home_state", "Vim"),
                (".inputrc", "kept", "readline bindings", "home_state", "readline"),
                (".tmux", "kept", "tmux plugin state", "home_state", "tmux"),
                (".cargo/git", "kept", "Cargo cache", "home_state", "rust addon"),
                (".cargo/registry", "kept", "Cargo cache", "home_state", "rust addon")]
HARNESS_DIRS = [".claude", ".codex", ".gemini", ".aider", ".continue", ".cursor", ".copilot", ".opencode", ".hermes", ".tau"]


def file_rows():
    rows = []
    for kind, p, d, t, tr, why, cls in FILE_ROWS:
        rows.append({"id": f"{kind}:{p}", "kind": kind.lower(), "class": cls, "path": p, "source": {"file": "cli/src/" + {"LOCAL": "config.rs", "GEN": "generate.rs", "ENV": "env.rs"}[kind]},
                     "disposition": d, "target": t, "transform": tr, "reason": why})
    for p, d, t, tr, why in HOME_ENTRIES:
        rows.append({"id": f"HOME:{p}", "kind": "home", "class": "home", "path": p, "source": {"file": "cli/src/runtime_home.rs"}, "disposition": d, "target": t, "transform": tr, "reason": why})
    for p in HARNESS_DIRS:
        rows.append({"id": f"HOME:{p}", "kind": "home", "class": "home", "path": p, "source": {"file": "cli/src/config.rs", "symbol": "AiHarness::config_dir"}, "disposition": "kept",
                     "target": "personal harness login and configuration; retained or copied by mode", "transform": "home_state", "reason": "harness-state@v2 state.categories.login"})
    rows.append({"id": "HOME:.root", "kind": "home", "class": "home", "path": ".root", "source": {"file": "cli/src/config.rs", "symbol": "legacy home directory"}, "disposition": "kept", "target": "legacy name of the home directory, used when `.aibox-home` is absent; treated like `.aibox-home`", "transform": "home_state", "reason": "v0 resolves the home as `.aibox-home`, else the legacy `.root`; `AIBOX_HOST_ROOT` can move it and is not read (limit)"})
    rows.append({"id": "HOME:generated", "kind": "home", "class": "home", "path": "every path of lock [runtime_home.files]", "source": {"file": "cli/src/lock.rs"}, "disposition": "dropped",
                 "target": "left in the old home; reported as shadowing (`home_shadow`) when it is unmodified and lies on a path of the v1 theme, prompt or terminal files", "transform": "classify_home_files",
                 "reason": "v0-generated tmux, Yazi, Starship, lnav, Vim and helper files; the v1 generation lives under `$XDG_CONFIG_HOME/aibox/generated` (workspace-theme@v1, terminal-workspace@v3)"})
    return rows


def expected_home_entries_live():
    t = show("cli/src/runtime_home.rs").split("#[cfg(test)]")[0]
    lit = set(re.findall(r'RuntimeHomeMount::new\(\s*"([^"]+)"', t))
    c = show("cli/src/config.rs")
    dirs = set(re.findall(r'=> Some\("(\.[a-z]+)"\)', c[c.index("pub fn config_dir"):][:900]))
    return lit, dirs


def expected_env_literals_live():
    t = show("cli/src/env.rs")
    return {"dir": re.search(r'const ENV_DIR: &str = "([^"]+)"', t).group(1), "state": re.search(r'const STATE_FILE: &str = "([^"]+)"', t).group(1),
            "files": re.search(r"const ENV_FILES: &\[&str\] = &\[([^\]]*)\]", t).group(1), "shared": re.search(r'const SHARED_DIR: &str = "([^"]+)"', t).group(1)}


def blob(path, rev):
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", f"{rev}:{path}"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def derive_live():
    """Everything the catalogue and its check need from the v0 source, read at the recorded commit (and, for the compatibility check only, at the tag of 0.35.7)."""
    sources = "\n".join(show(p) for p in ls_tree("cli/src") if p.endswith(".rs"))
    lit, dirs = expected_home_entries_live()
    tag_commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", COMPAT_TAG + "^{commit}"], capture_output=True, text=True).stdout.strip()
    compat = {"tag": COMPAT_TAG, "commit": tag_commit, "files": {f: {"recorded": blob(f, COMMIT), "tag": blob(f, tag_commit) if tag_commit else None, "baseline": blob(f, LEDGER_BASELINE)} for f in COMPAT_FILES}}
    d = {"schemaVersion": "aibox.v0-derived/v1", "v0Commit": COMMIT, "addons": {n: {**a, "tools": [list(t) for t in a["tools"]]} for n, a in sorted(parse_addons_live().items())},
         "themes": expected_theme_names_live(), "styles": expected_style_names_live(), "lockFields": expected_lock_fields_live(), "home": {"lit": sorted(lit), "dirs": sorted(dirs)},
         "env": expected_env_literals_live(), "configLines": show("cli/src/config.rs").count("\n") + 1, "compat": compat}
    global _DERIVED
    keep, _DERIVED = _DERIVED, d
    try:
        rows = build()["rows"]
    finally:
        _DERIVED = keep
    d["pathsInSource"] = sorted({r["path"] for r in rows if r["kind"] in ("gen", "local") and (r["path"].split("/")[-1] in sources or r["path"] in sources)})
    return d


_DERIVED = None


def derived():
    global _DERIVED
    if _DERIVED is None:
        _DERIVED = json.loads(DERIVED_PATH.read_text()) if DERIVED_PATH.is_file() else derive_live()
    return _DERIVED


def reset_derived(d=None):
    global _DERIVED
    _DERIVED = d


def expected_theme_names():
    return derived()["themes"]


def expected_style_names():
    return derived()["styles"]


def expected_lock_fields():
    return derived()["lockFields"]


def expected_home_entries():
    h = derived()["home"]
    return set(h["lit"]), set(h["dirs"])


def expected_env_literals():
    return derived()["env"]


def build():
    rows = cfg_rows() + lock_rows() + addon_rows() + theme_rows() + style_rows() + file_rows()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)), "duplicate row id"
    assert all(r["disposition"] in DISPOSITIONS for r in rows)
    led = json.loads((LEDGER / "census.json").read_text())
    return {"schemaVersion": "aibox.v0-mapping/v1", "v0Commit": COMMIT, "ledgerBaseline": LEDGER_BASELINE, "ledgerConfigFields": led["config_fields"],
            "counts": {k: sum(1 for r in rows if r["kind"] == k) for k in sorted({r["kind"] for r in rows})}, "rows": rows}
